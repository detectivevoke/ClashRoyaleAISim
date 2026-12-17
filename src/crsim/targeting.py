# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/target/, the files
#   TargetView.java, TargetingState.java, TargetingOutcome.java, RangeTest.java,
#   AttackRange.java, SightRange.java, AttackTimerAdvance.java, TargetPriority.java,
#   ValidatorQueries.java, ReferenceValidator.java, DefaultSelectionQueries.java,
#   DefaultTargetSelection.java, ReferenceSetter.java, CandidateSelector.java,
#   MultiTargetLookup.java, SelectionQueries.java, TargetingQueries.java,
#   SelectionChain.java, TargetingVisit.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The per-tick targeting pass of one entity and everything it asks of the battle.

The visit runs before the movement pass: it steps the two leading countdowns, applies a
dash's hits, steps the remaining timers, decides whether the reference it has is still
worth keeping and re-selects one when it is not, and finally decides whether an attack
happens this tick. A hit lands whenever the attack timer crosses a multiple of the hit
speed, and is handed to a hit sink.
"""

from . import globals as G
from ._cext import default_target_xpos as _c_default_target
from ._cext import index_views as _c_index_views
from ._cext import reference_in_range as _c_in_range
from ._cext import target_scan as _c_scan
from ._cext import target_validate as _c_validate
from ._cext import targeting_setup as _c_targeting_setup
from . import card_data_all as _card_data_all
from . import state as S
from .entity import DEFAULT_FLAGS, SpatialQuery, has_flag, team
from .fixedmath import approx_distance as _approx_distance_raw, div_or_zero, i32, squared_distance
from .targeting_config import (
    DEFAULT_HIT_SPEED_MULTIPLIER, NONE_ENTRY, NO_OVERRIDE, NO_SEQUENCE_STEP, ROW_DAMAGE,
    SEQUENCE_MODE_HITTIME, STANDARD_1V1,
)

TICK_MS = 50

TYPE_CHARACTER = 5
TYPE_CONTACT = 3
MODE_RECHECK = 0
MODE_TAKE = 1

STATE_DASHING = S.DASHING
STATE_JUMPING = S.JUMPING
STATE_ATTACKING = S.ATTACKING
STATE_CASTING = S.CASTING
STATE_MOVING = S.MOVING
STATE_SPAWN_PATHFIND = S.SPAWN_PATHFIND
STATE_INGAME_PATHFIND = S.INGAME_PATHFIND
STATE_MORPHING = S.MORPHING

# Extra range a dash keeps its reference over, and the projectile attack's keep extension.
DASH_KEEP_RANGE_MARGIN = 1000
PROJECTILE_KEEP_EXTENSION = 500
# How far beyond its attack range a dash's single landing hit still reaches its reference.
# crforge CharacterEntity.java:348-349 @ 1f4243c4aec474199ba83edc329b651686c350c6.
DASH_HIT_EXTENSION = 500
# Where a reference of the contact type is fought.
CONTACT_RANGE = 250
# Priority a remembered candidate ranks above its own.
REMEMBERED_PRIORITY = 1000
# Default target selection's constants.
NO_SCORE = 0x7FFFFFFF
LANE_RESTRICTION_TIME_MS = 500
LANE_BONUS_AT_BACK_LINE = 1000
LANE_BONUS_IN_THE_FIELD = 125
BACK_LINE_BAND_CELLS = 3


def _ucmp(a, b):
    """Java's ``Integer.compareUnsigned`` for two int words."""
    a &= 0xFFFFFFFF
    b &= 0xFFFFFFFF
    return (a > b) - (a < b)


# ----------------------------------------------------------------------------------
# Views and component state
# ----------------------------------------------------------------------------------

class TargetView:
    """One entity as the target selector, the validator and the range test see it."""

    __slots__ = (
        "entity", "config", "hit_points", "hit_points_present", "acceptance",
        "buff_component_present", "pending_damage_key", "hidden_countdown_ms",
        "crown_tower_target", "summoner_tower_entity",
    )

    def __init__(self, entity, config):
        self.entity = entity
        self.config = config
        self.hit_points = 0
        self.hit_points_present = True
        self.acceptance = None  # None means "accept every asker"
        self.buff_component_present = False
        self.pending_damage_key = 0
        self.hidden_countdown_ms = 0
        self.crown_tower_target = False
        self.summoner_tower_entity = config is not None and bool(config.is_summoner_tower)

    def x(self):
        return self.entity.x

    def y(self):
        return self.entity.y

    def z(self):
        return self.entity.z_total

    def radius(self):
        return self.entity.collision_radius

    def id(self):
        return self.entity.id

    def name(self):
        return self.entity.name

    def alive(self):
        return self.entity.alive

    def building(self):
        return self.entity.building

    def crown_tower(self):
        return self.entity.crown_tower

    def air(self):
        return self.entity.air

    def ground(self):
        return not self.entity.air

    def tower_flag(self):
        return (self.entity.king_candidate & 1) != 0

    def presence_flag(self):
        return (self.entity.targetable & 1) != 0

    def squared_distance_reduction(self):
        return self.entity.squared_distance_reduction

    def summoner_tower_column(self):
        return self.config is not None and bool(self.config.is_summoner_tower)

    def accepts_attacker(self, asker, acceptance_flag):
        if self.acceptance is None:
            return True
        return self.acceptance(asker, acceptance_flag)

    def pending_damage_amount(self):
        return self.entity.pending_damage_amount

    def pending_damage_duration(self):
        return self.entity.pending_damage_duration_ms


class TargetingState:
    """The working state of one entity's targeting component."""

    __slots__ = (
        "owner", "config", "globals", "targeting_component_active", "movement_component_active",
        "route_leads_away", "target_locking_buffs", "reference", "reference_listener",
        "previous_reference", "kept_by_pending_damage_check", "hit_started", "last_reference_x",
        "last_reference_y", "last_reference_z", "retarget_cooldown_ms",
        "attack_sequence_index", "attack_timer_ms", "load_timer_ms", "charge_strike",
        "instant_hit", "attack_time_rounded_up", "attack_resume_flag", "hit_in_progress",
        "hit_in_progress_without_reference", "attack_block_timer_ms", "visit_suspended",
        "resume_delay_elapsed_ms", "resume_delay_ms", "visit_hold_ms", "target_lost_timer_ms",
        "special_load_pending", "special_load_timer_ms", "special_charge_timer_ms",
        "dash_windup_ms", "burst_progress_ms", "burst_origin_x", "burst_origin_y",
        "burst_delay_timer_ms", "hit_target_ids", "remembered_target_ids", "attack_start_delay_ms",
        "dash_chain_count", "dash_first_x", "dash_first_y", "alive_check_bypass",
        "skip_selection_next_visit", "hit_bookkeeping_count", "hit_bookkeeping_flag",
    )

    def __init__(self):
        self.owner = None
        self.config = None
        self.globals = STANDARD_1V1
        self.targeting_component_active = True
        self.movement_component_active = False
        self.route_leads_away = False
        self.target_locking_buffs = 0
        self.reference = None
        self.reference_listener = None
        self.previous_reference = None
        self.kept_by_pending_damage_check = False
        self.hit_started = False
        self.last_reference_x = 0
        self.last_reference_y = 0
        self.last_reference_z = 0
        self.retarget_cooldown_ms = 0
        self.attack_sequence_index = 0
        self.attack_timer_ms = 0
        self.load_timer_ms = 0
        self.charge_strike = False
        self.instant_hit = False
        self.attack_time_rounded_up = False
        self.attack_resume_flag = False
        self.hit_in_progress = False
        self.hit_in_progress_without_reference = False
        self.attack_block_timer_ms = 0
        self.visit_suspended = False
        self.resume_delay_elapsed_ms = 0
        self.resume_delay_ms = 0
        self.visit_hold_ms = 0
        self.target_lost_timer_ms = 0
        self.special_load_pending = False
        self.special_load_timer_ms = 0
        self.special_charge_timer_ms = 0
        self.dash_windup_ms = 0
        self.burst_progress_ms = 0
        self.burst_origin_x = 0
        self.burst_origin_y = 0
        self.burst_delay_timer_ms = 0
        self.hit_target_ids = []
        self.remembered_target_ids = []
        self.attack_start_delay_ms = 0
        self.dash_chain_count = 0
        self.dash_first_x = 0
        self.dash_first_y = 0
        self.alive_check_bypass = False
        self.skip_selection_next_visit = False
        self.hit_bookkeeping_count = 0
        self.hit_bookkeeping_flag = 0

    def clear_attack(self):
        """Clears the fields that describe an attack in progress."""
        self.attack_timer_ms = 0
        self.hit_in_progress = False
        self.hit_in_progress_without_reference = False
        self.burst_progress_ms = 0
        self.attack_resume_flag = False
        self.target_lost_timer_ms = 0
        self.resume_delay_elapsed_ms = 0
        self.resume_delay_ms = 0

    def store_reference_position(self):
        """Remembers the current reference's position, or leaves the last one in place."""
        if self.reference is not None:
            self.last_reference_x = self.reference.x()
            self.last_reference_y = self.reference.y()


class TargetingOutcome:
    """What one targeting visit asks the rest of the tick to do."""

    __slots__ = ("resume_requested", "route_preparation_requested", "route_preparer")

    def __init__(self):
        self.resume_requested = False
        self.route_preparation_requested = False
        self.route_preparer = None

    def request_route_preparation(self):
        self.route_preparation_requested = True
        if self.route_preparer is not None:
            self.route_preparer()

    def clear(self):
        self.resume_requested = False
        self.route_preparation_requested = False


class StateSetter:
    """How a requested state change is applied; the guarded rule by default."""

    __slots__ = ("_guarded",)

    def __init__(self, guarded=True):
        self._guarded = guarded

    @staticmethod
    def direct():
        return StateSetter(False)

    @staticmethod
    def guarded():
        return StateSetter(True)

    def set_state(self, entity, new_state):
        if self._guarded and entity.deploy_countdown > 0 and new_state not in (
                S.CLONE_SETUP, S.FOLLOWING_REMOVED, S.FOLLOWING_REMOVED_BUILDING):
            return
        entity.state = new_state


# ----------------------------------------------------------------------------------
# Geometry, ranges and timers
# ----------------------------------------------------------------------------------

class RangeTest:
    """The geometric test that decides whether an attacker may hit a target."""

    @staticmethod
    def squared_distance(px, py, x, y):
        return squared_distance(px, py, x, y)

    @staticmethod
    def range_test(target, x, y, range_, minimum_range, inner_only):
        radius = target.radius()
        outer = i32((radius + range_) * (radius + range_))
        squared = squared_distance(target.x(), target.y(), x, y)
        if minimum_range >= 1:
            inner = i32((radius + minimum_range) * (radius + minimum_range))
            beyond_inner = squared >= inner
            return beyond_inner if inner_only else squared <= outer and beyond_inner
        return squared <= outer or inner_only

    @staticmethod
    def reference_in_range(t, target, extension):
        if _c_in_range is not None:
            # The optional C build of the three lines below (crsim/_cext); None when an
            # input is outside the range it handles.
            inside = _c_in_range(t, target, extension, G.ADD_CHARACTER_RANGE_TO_RADIUS,
                                 G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER,
                                 STATE_MOVING)
            if inside is not None:
                return inside
        range_ = AttackRange.attack_range(t)
        minimum = AttackRange.min_range(t)
        return RangeTest.range_test(target, t.owner.x, t.owner.y, range_ + extension,
                                    minimum, False)

    @staticmethod
    def touch(t, target):
        bound = target.radius() + SightRange.sight_range(t) // 2
        squared = squared_distance(t.owner.x, t.owner.y, target.x(), target.y())
        return squared <= i32(bound * bound)


class AttackRange:
    """The attack range and minimum range of a targeting component."""

    CONTACT_RANGE = 250
    CONTACT_RANGE_TYPE = 3

    @staticmethod
    def sequence_entry(t, cfg):
        index = t.attack_sequence_index
        if index == NO_SEQUENCE_STEP:
            return None
        return cfg.entry(cfg.step_id(index))

    @staticmethod
    def attack_range(t):
        reference = t.reference
        if reference is not None and reference.entity.type == AttackRange.CONTACT_RANGE_TYPE:
            return AttackRange.CONTACT_RANGE
        cfg = t.config
        if t.special_load_pending:
            range_ = cfg.special_range
        else:
            range_ = cfg.range
            entry = AttackRange.sequence_entry(t, cfg)
            if entry is not None and entry.range_override != NO_OVERRIDE:
                range_ = entry.range_override
        if G.ADD_CHARACTER_RANGE_TO_RADIUS:
            range_ += cfg.collision_radius
        if G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER == 0:
            return range_
        if not t.movement_component_active:
            return range_
        if cfg.attack_sequence_mode == 0:
            return range_
        if t.owner.state != STATE_MOVING:
            return range_
        return range_ - G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER

    @staticmethod
    def min_range(t):
        cfg = t.config
        minimum = cfg.minimum_range
        entry = AttackRange.sequence_entry(t, cfg)
        if entry is not None and entry.minimum_range_override != NO_OVERRIDE:
            minimum = entry.minimum_range_override
        if minimum >= 1 and G.ADD_CHARACTER_RANGE_TO_RADIUS:
            minimum += cfg.collision_radius
        return minimum

    @staticmethod
    def attack_range_with_radius(t):
        if t is None or not t.targeting_component_active:
            return 0
        return AttackRange.attack_range(t)


class SightRange:
    """How far a unit notices candidates."""

    OVERRIDING_SEQUENCE_LENGTH = 2

    @staticmethod
    def sight_range(t):
        cfg = t.config
        range_ = cfg.sight_range
        if cfg.attack_sequence_length >= SightRange.OVERRIDING_SEQUENCE_LENGTH:
            entry = cfg.entry(cfg.step_id(t.attack_sequence_index))
            if entry is not None and entry.sight_range_override != NO_OVERRIDE:
                range_ = entry.sight_range_override
        return range_


class AttackTimerAdvance:
    """Advances a unit's attack time and burst timer on one attack tick."""

    @staticmethod
    def advance(t, cfg, queries):
        if queries.attack_timers_held():
            t.attack_timer_ms = 0
            t.hit_in_progress_without_reference = False
            t.attack_time_rounded_up = False
            return

        base = TICK_MS
        index = t.attack_sequence_index
        if index != NO_SEQUENCE_STEP:
            entry = cfg.entry(cfg.step_id(index))
            multiplier = (DEFAULT_HIT_SPEED_MULTIPLIER if entry is None
                          else entry.hit_speed_multiplier)
            base = multiplier // 2  # halved toward zero
        step = queries.scale_time_step(base)
        hit_speed = cfg.hit_speed
        if step < 1:
            t.hit_in_progress_without_reference = False
            return

        attack_time = t.attack_timer_ms
        round_up = t.charge_strike or t.instant_hit
        if attack_time == 0 and not round_up and t.attack_start_delay_ms >= 1:
            t.attack_timer_ms = 0
            t.hit_in_progress_without_reference = False
            t.attack_start_delay_ms = max(t.attack_start_delay_ms, TICK_MS) - TICK_MS
            return
        if attack_time == 0 and not round_up:
            load_time = cfg.load_time
            countdown = t.load_timer_ms
            if load_time <= hit_speed:
                attack_time = load_time - countdown
                t.attack_timer_ms = attack_time
                t.load_timer_ms = load_time
                into_the_hit = attack_time - div_or_zero(attack_time, hit_speed) * hit_speed
                if into_the_hit >= load_time:
                    if t.reference is not None:
                        t.hit_in_progress_without_reference = True
                else:
                    t.hit_in_progress_without_reference = False
            elif countdown <= hit_speed:
                if t.reference is not None:
                    t.hit_in_progress_without_reference = True
                t.load_timer_ms = 0
            else:
                t.attack_timer_ms = 0
                t.hit_in_progress_without_reference = False
                return

        if round_up:
            t.charge_strike = False
            t.instant_hit = False
            t.attack_time_rounded_up = True
            whole_hits = div_or_zero(attack_time, hit_speed) * hit_speed
            t.attack_timer_ms = attack_time + hit_speed + (whole_hits - attack_time)
            return

        burst = t.burst_progress_ms
        if burst >= 1:
            t.burst_progress_ms = burst + step
        if burst != 0 and cfg.burst_affect_animation:
            t.attack_time_rounded_up = False
            return
        t.attack_timer_ms = attack_time + step
        t.attack_time_rounded_up = False


class TargetPriority:
    """Whether a candidate is one the owner prefers."""

    PREFERRED = 1
    ORDINARY = 0

    @staticmethod
    def priority(t, candidate, queries):
        if t.owner.type != TYPE_CHARACTER:
            return TargetPriority.ORDINARY
        cfg = t.config
        if cfg.target_only_buildings:
            if candidate.building():
                return TargetPriority.PREFERRED
            candidate_config = candidate.config
            if (candidate.presence_flag() and candidate_config is not None
                    and candidate_config.building_target):
                return TargetPriority.PREFERRED
        if not cfg.ignore_targets_with_buff:
            return TargetPriority.ORDINARY
        if not candidate.presence_flag():
            return TargetPriority.ORDINARY
        if not cfg.deprioritize_targets_with_buff:
            return TargetPriority.ORDINARY
        if not candidate.buff_component_present:
            return TargetPriority.PREFERRED
        return (TargetPriority.ORDINARY if queries.carries_deprioritizing_buff(candidate)
                else TargetPriority.PREFERRED)


# ----------------------------------------------------------------------------------
# The external answers the passes ask for
# ----------------------------------------------------------------------------------

class ValidatorQueries:
    """The answers the reference validator needs from outside the targeting pass."""

    def avatar_count(self):
        return 2

    def excluded_config_key(self):
        return "HeistStorage3"

    def owner_ignores(self, target_id):
        return False

    def maps_to_tower_slot(self, target):
        return False

    def non_character_owner_accepts(self, target):
        return False

    def attack_sequence_rejects(self, target):
        # crforge BattleValidatorQueries.attackSequenceRejects (:92-103): an
        # attack-sequence attacker (Inferno) neither takes nor keeps an
        # untouchable target, the immunity left after a dash counted.
        from .entity import untouchable
        return untouchable(target.entity, True)

    def carries_ignored_buff(self, target):
        return False

    def pending_damage_buff_holds(self, target):
        return False

    def pending_damage_is_recent(self, target, duration):
        return False

    def committed_damage(self, target, key):
        return 0

    def pending_damage_accepted(self, target, amount):
        return False

    def unkillable(self, target):
        return False


STANDARD_VALIDATOR_QUERIES = ValidatorQueries()

# The answers the C validator (crsim/_cext target_validate) assumes are ValidatorQueries'
# own; a queries class that overrides one of them always runs the Python validator.
# The others (attack_sequence_rejects, unkillable, the pending-damage queries) are only
# asked on paths where the C validator hands the candidate back to Python.
_C_ASSUMED_ANSWERS = ("avatar_count", "excluded_config_key", "owner_ignores",
                      "maps_to_tower_slot", "non_character_owner_accepts",
                      "carries_ignored_buff")
_C_VALIDATOR_CLASSES = {}


def _c_validator_ok(validator_queries):
    """Whether the C validator may answer for this queries object's class."""
    kind = type(validator_queries)
    ok = _C_VALIDATOR_CLASSES.get(kind)
    if ok is None:
        ok = _C_VALIDATOR_CLASSES[kind] = all(
            getattr(kind, name, None) is getattr(ValidatorQueries, name)
            for name in _C_ASSUMED_ANSWERS)
    return ok


class SelectionQueries:
    """What the candidate selector needs from outside the targeting pass."""

    def candidates(self, x, y, radius):
        return []

    def all_candidates(self):
        return []

    def release_candidates(self, candidates):
        pass

    def validate(self, candidate, mode):
        return False

    def carries_deprioritizing_buff(self, candidate):
        return False

    def default_target(self):
        return None

    def touchdown_mode(self):
        return False

    def on_starting_attack(self):
        pass


class TargetingQueries:
    """What the targeting visit needs from outside the targeting pass."""

    def scale_time_step(self, base_ms):
        return base_ms

    def time_step_ms(self):
        return self.scale_time_step(TICK_MS)

    def attack_timers_held(self):
        return False

    def state_setter(self):
        return StateSetter.guarded()

    def has_buff_component(self):
        return False

    def extra_target_count(self):
        return 0

    def ability_in_progress(self):
        return False

    def dash_range_reached(self, reference):
        return False

    def stops_without_target(self):
        return False

    def building_keeps_attacking(self):
        return False

    def null_target_id(self):
        return 0

    def next_attack_sequence_step(self, attack_timer_ms):
        return 0

    def run_selection(self):
        raise NotImplementedError

    def validate_reference(self, mode):
        raise NotImplementedError

    def hit_sink(self):
        raise NotImplementedError

    def on_starting_attack(self):
        pass

    def turn_toward(self, reference):
        pass

    def start_dash(self, target, x, y, radius):
        pass

    def set_dash_context(self, movement):
        pass

    def dash_damage_index(self, slot):
        return 0

    def dash_candidates(self, x, y, radius):
        return []

    def release_dash_candidates(self, candidates):
        pass

    def apply_dash_hit(self, target, damage_index, vector_x, vector_y):
        return False

    def apply_dash_pushback(self, target, from_x, from_y, pushback):
        pass

    def multi_target(self, index, unique):
        return None

    def unique_multi_targets(self):
        return []


# ----------------------------------------------------------------------------------
# The validator
# ----------------------------------------------------------------------------------

def _contains_id(ids, id_):
    return id_ in ids


def reference_validator_validate(t, target, mode, queries=STANDARD_VALIDATOR_QUERIES):
    """Whether the component may keep or take the target."""
    cfg = t.config
    only_buildings = bool(cfg.target_only_buildings)
    if ((cfg.special_range > 0 or cfg.dash_count > 0) and target is not None
            and _contains_id(t.hit_target_ids, target.id())):
        return False
    if not t.alive_check_bypass and (target is None or not target.alive()):
        return False
    return shared_validate(t, target, False, only_buildings, False,
                           (mode & 1) != 0, queries)


def shared_validate(t, target, skip_team_check, only_buildings, acceptance_flag, mode, queries):
    """The rules every attacker shares, in order; the first refusal ends the answer."""
    owner = t.owner
    if target is None or target.entity is owner:
        return False
    if not skip_team_check and team(target.entity) == team(owner):
        return False
    if target.entity.flags & target.entity.flag_bits.untargetable != 0:
        return False
    if queries.owner_ignores(target.id()):
        return False

    cfg = t.config
    if owner.type == TYPE_CHARACTER:
        if target.entity.type == TYPE_CONTACT and target.accepts_attacker(owner, acceptance_flag):
            return True
    else:
        if owner.type == TYPE_CONTACT and not queries.non_character_owner_accepts(target):
            return False
        return _accepted(t, target, acceptance_flag)

    target_config = target.config
    if (target_config is not None and target_config.config_key is not None
            and target_config.config_key == queries.excluded_config_key()):
        return False
    if only_buildings:
        if cfg.target_only_buildings and not target.building() and not _air_only_gate(cfg, target):
            return False
        if not target.building() and not target.tower_flag():
            if not target.presence_flag():
                return False
            if target_config is None or not target_config.building_target:
                return False
        if cfg.suck_elixir_speed >= 1 and not target.tower_flag() and not target.summoner_tower_column():
            return False
    if cfg.target_only_troops and target.building():
        return False
    if cfg.do_not_target_towers and (target.summoner_tower_entity or target.tower_flag()):
        return False
    if (cfg.target_only_towers and not target.tower_flag() and not target.summoner_tower_entity
            and not _air_only_gate(cfg, target)):
        return False
    if cfg.target_only_king_tower and not target.tower_flag() and not _air_only_gate(cfg, target):
        return False
    if target.air() and not cfg.attacks_air:
        return False
    if target.tower_flag():
        if queries.avatar_count() == 4:
            if not target.alive() and queries.maps_to_tower_slot(target):
                return False
        elif queries.avatar_count() == 6 and not target.alive():
            return False
    if target.ground() and not cfg.attacks_ground and cfg.attacks_air:
        return False
    if cfg.attack_sequence_mode != 0 and target.presence_flag() and queries.attack_sequence_rejects(target):
        return False
    if (cfg.ignore_targets_with_buff and target.presence_flag()
            and not cfg.deprioritize_targets_with_buff and target.buff_component_present
            and queries.carries_ignored_buff(target)):
        return False
    if target.presence_flag():
        if target.entity.state == 5 and not cfg.attacks_air:
            return False
        if target.entity.state == 7:
            return False
        # Ported from crforge's ReferenceValidator. GridEntity has a
        # deploy_countdown field, but Battle.Unit never mirrors its own countdown
        # onto it, so this check is currently inert. Syncing it makes troops
        # ignore deploying units, which regresses the recorded LavaHound walk:
        # the recording's staggered spawns are in crforge's WAITING state (11),
        # which this battle engine does not model yet. Leave it inert until the
        # WAITING state and the spell-area validation path are ported together.
        if target.entity.state == 4 and target.entity.deploy_countdown > 0:
            return False
    if cfg.has_projectile and mode and not queries.unkillable(target):
        return _pending_damage_rule(t, target, queries, acceptance_flag)
    return _accepted(t, target, acceptance_flag)


def _pending_damage_rule(t, target, queries, acceptance_flag):
    amount = target.pending_damage_amount()
    duration = target.pending_damage_duration()
    if amount == 0:
        return _accepted(t, target, acceptance_flag)
    hit_points_object = target.hit_points_present
    not_buffed = True
    if target.buff_component_present:
        not_buffed = not queries.pending_damage_buff_holds(target)
    recent = False
    keeps_attacker = False
    already_committed = False
    if target.presence_flag():
        target_config = target.config
        keeps_attacker = target_config is not None and bool(target_config.morph_keep_target)
        if (target_config is not None and target_config.life_time >= 1
                and not target.building()):
            keeps_attacker = True
        recent = queries.pending_damage_is_recent(target, duration)
        already_committed = queries.committed_damage(target, target.pending_damage_key) <= amount
    if not hit_points_object:
        return _accepted(t, target, acceptance_flag)
    if not queries.pending_damage_accepted(target, amount):
        return _accepted(t, target, acceptance_flag)
    if duration > t.globals.pending_damage_ignore_if_duration_less:
        return _accepted(t, target, acceptance_flag)
    keep = recent or keeps_attacker or not (not_buffed or already_committed)
    if not keep:
        return False
    return _accepted(t, target, acceptance_flag)


def _accepted(t, target, acceptance_flag):
    return target.hit_points_present and target.accepts_attacker(t.owner, acceptance_flag)


def _air_only_gate(cfg, target):
    if not cfg.attacks_air:
        return False
    if cfg.attacks_ground:
        return False
    if not target.presence_flag():
        return False
    return target.air()


class ReferenceValidator:
    """Whether a targeting component may keep or take a given target."""

    MODE_RECHECK = MODE_RECHECK
    MODE_TAKE = MODE_TAKE
    TYPE_CHARACTER = TYPE_CHARACTER
    TYPE_CONTACT = TYPE_CONTACT

    @staticmethod
    def validate(t, target, mode, queries=STANDARD_VALIDATOR_QUERIES):
        return reference_validator_validate(t, target, mode, queries)


# ----------------------------------------------------------------------------------
# Default target selection
# ----------------------------------------------------------------------------------

class DefaultSelectionQueries:
    """The game-mode answers the default target selection asks before it ranks anything."""

    __slots__ = (
        "alternate_seed_active", "alternate_seed", "suppress_tower_seed", "alternate_goal_mode",
        "special_objects_active", "special_objects", "registered_object_count",
        "plugin_override", "unit_side", "excluded_config_key",
    )

    def __init__(self, alternate_seed_active=False, alternate_seed=None, suppress_tower_seed=False,
                 alternate_goal_mode=False, special_objects_active=False, special_objects=None,
                 registered_object_count=4, plugin_override=False, unit_side=-1,
                 excluded_config_key="HeistStorage3"):
        self.alternate_seed_active = alternate_seed_active
        self.alternate_seed = alternate_seed
        self.suppress_tower_seed = suppress_tower_seed
        self.alternate_goal_mode = alternate_goal_mode
        self.special_objects_active = special_objects_active
        self.special_objects = special_objects if special_objects is not None else []
        self.registered_object_count = registered_object_count
        self.plugin_override = plugin_override
        self.unit_side = unit_side
        self.excluded_config_key = excluded_config_key

    @staticmethod
    def standard1v1():
        return DefaultSelectionQueries()

    def expected_candidate_count(self):
        return self.registered_object_count // 2


class DefaultTargetSelection:
    """The target a unit walks toward when nothing nearer is worth attacking."""

    class Rules:
        __slots__ = ("disable_path_lane_id", "princess_towers_always_default",
                     "x_position_based_tower_targeting", "use_lane_id")

        def __init__(self, disable_path_lane_id=None, princess_towers_always_default=None,
                     x_position_based_tower_targeting=None, use_lane_id=None):
            self.disable_path_lane_id = (G.DISABLE_PATH_LINEID if disable_path_lane_id is None
                                         else disable_path_lane_id)
            self.princess_towers_always_default = (
                G.LOGIC_PRINCESS_TOWERS_ALWAYS_AS_DEFAULT_TARGET
                if princess_towers_always_default is None else princess_towers_always_default)
            self.x_position_based_tower_targeting = (
                G.LOGIC_XPOS_BASED_TOWER_TARGETING if x_position_based_tower_targeting is None
                else x_position_based_tower_targeting)
            self.use_lane_id = (G.LOGIC_DEFAULT_TARGET_USE_LANE_ID if use_lane_id is None
                                else use_lane_id)

        @staticmethod
        def standard():
            return DefaultTargetSelection.Rules()

    class Ranking:
        __slots__ = ("selected", "threshold")

        def __init__(self, selected, threshold):
            self.selected = selected
            self.threshold = threshold

    @staticmethod
    def approx_distance(dx, dy):
        return _approx_distance_raw(dx, dy)

    @staticmethod
    def rank_candidates(unit_x, unit_y, unit_lane, arena_height_cells, candidates,
                        incumbent, threshold, use_lane_id, require_matching_lane, validate):
        selected = incumbent
        running = threshold
        for candidate in candidates:
            lane = candidate.entity.lane
            distance = DefaultTargetSelection.approx_distance(candidate.x() - unit_x,
                                                              candidate.y() - unit_y)
            score = i32(distance * distance)
            if use_lane_id:
                unit_row = unit_y // 500
                bonus = 0
                if unit_lane == lane:
                    bonus = (LANE_BONUS_AT_BACK_LINE
                             if unit_row < BACK_LINE_BAND_CELLS
                             or unit_row >= arena_height_cells - BACK_LINE_BAND_CELLS
                             else LANE_BONUS_IN_THE_FIELD)
                score -= bonus * (bonus + 2 * distance)
            if require_matching_lane and unit_lane != lane:
                continue
            if score >= running:
                continue
            if validate(candidate):
                selected = candidate
            running = score
        return DefaultTargetSelection.Ranking(selected, running)

    @staticmethod
    def _seed_distance_score(seed, unit_x, unit_y):
        if seed is None:
            return NO_SCORE
        return squared_distance(unit_x, unit_y, seed.x(), seed.y())

    @staticmethod
    def _config_key_matches(candidate, key):
        return (candidate.config is not None and candidate.config.config_key is not None
                and candidate.config.config_key == key)

    @staticmethod
    def select_default_target(unit_x, unit_y, unit_lane, elapsed_ms, arena_height_cells,
                              seed, candidates, rules, queries, validate):
        initial_seed = seed
        current = seed
        if queries.alternate_seed_active:
            alternate = queries.alternate_seed
            if current is not None and current.alive():
                if (alternate is not None and alternate.alive()
                        and (rules.disable_path_lane_id or alternate.entity.lane == unit_lane)):
                    current = alternate
            elif alternate is not None and alternate.alive():
                current = alternate
        if current is not None and current.tower_flag() and queries.suppress_tower_seed:
            current = None
        if queries.alternate_goal_mode and not queries.special_objects_active:
            return initial_seed
        if queries.special_objects_active:
            threshold = DefaultTargetSelection._seed_distance_score(current, unit_x, unit_y)
            for obj in queries.special_objects:
                if (not obj.alive() or team(obj.entity) == queries.unit_side
                        or DefaultTargetSelection._config_key_matches(obj,
                                                                      queries.excluded_config_key)):
                    continue
                distance = DefaultTargetSelection.approx_distance(obj.x() - unit_x,
                                                                  obj.y() - unit_y)
                score = i32(distance * distance)
                if score < threshold:
                    current = obj
                    threshold = score
            return current

        expected = queries.expected_candidate_count()
        if (len(candidates) != expected and not rules.princess_towers_always_default
                and queries.alternate_seed_active):
            return current
        threshold = NO_SCORE
        if not queries.suppress_tower_seed and not queries.plugin_override and current is not None:
            threshold = DefaultTargetSelection._seed_distance_score(current, unit_x, unit_y)
        if rules.x_position_based_tower_targeting:
            if not candidates:
                return current
            restrict_to_lane = not queries.suppress_tower_seed and not queries.plugin_override
            chosen = None
            smallest_dx = NO_SCORE
            for candidate in candidates:
                same_lane = candidate.entity.lane == unit_lane
                if restrict_to_lane and not same_lane:
                    if elapsed_ms < LANE_RESTRICTION_TIME_MS:
                        continue
                    if len(candidates) == 1:
                        continue
                dx = abs(candidate.x() - unit_x)
                if dx < smallest_dx:
                    chosen = candidate
                    smallest_dx = dx
            if chosen is not None:
                distance = DefaultTargetSelection.approx_distance(chosen.x() - unit_x,
                                                                  chosen.y() - unit_y)
                score = i32(distance * distance)
                if score < threshold and validate(chosen):
                    current = chosen
            return current
        require_matching_lane = rules.princess_towers_always_default and len(candidates) < expected
        return DefaultTargetSelection.rank_candidates(
            unit_x, unit_y, unit_lane, arena_height_cells, candidates, current, threshold,
            rules.use_lane_id, require_matching_lane, validate).selected


# ----------------------------------------------------------------------------------
# Storing and picking references
# ----------------------------------------------------------------------------------

def reference_setter_set(t, reference, force_refresh=False, suppress_wind_up_reload=False,
                         skip_recheck=False, queries=None, outcome=None):
    """Stores a new reference on a targeting component and prepares it for it."""
    if t.reference is reference and not force_refresh:
        t.store_reference_position()
        return
    cfg = t.config
    t.previous_reference = t.reference
    t.reference = reference
    t.kept_by_pending_damage_check = False
    t.hit_started = False

    if reference is not None:
        range_ = AttackRange.attack_range(t)
        minimum = AttackRange.min_range(t)
        in_range = RangeTest.range_test(reference, t.owner.x, t.owner.y, range_, minimum, False)
        if in_range:
            if cfg.attack_sequence_mode != 0 or cfg.load_after_retarget:
                t.clear_attack()
            elif t.attack_timer_ms >= 1 and cfg.has_on_starting_attack_action and queries is not None:
                queries.on_starting_attack()
        else:
            winds_up_before_hitting = cfg.load_first_hit or cfg.load_after_retarget
            if winds_up_before_hitting and t.attack_timer_ms != 0:
                hit_speed = cfg.hit_speed
                into_the_hit = (t.attack_timer_ms if hit_speed == 0 else
                                t.attack_timer_ms - (t.attack_timer_ms // hit_speed) * hit_speed)
                t.load_timer_ms = cfg.load_time - into_the_hit
                t.attack_timer_ms = 0
                t.hit_in_progress = False
                t.hit_in_progress_without_reference = False
            elif not winds_up_before_hitting:
                t.clear_attack()
        if not skip_recheck and queries is not None:
            queries.validate(reference, MODE_RECHECK)
    else:
        if cfg.load_first_hit or cfg.load_after_retarget:
            if t.globals.load_first_hit_reset_timer_when_zapped and not suppress_wind_up_reload:
                t.clear_attack()
                t.load_timer_ms = cfg.load_time
        elif cfg.attack_sequence_mode != 0 or cfg.reset_hit_timer_when_no_target:
            t.clear_attack()
        elif cfg.dash_cooldown > 0 and (cfg.dash_min_range > 0 or cfg.dash_max_range >= 1):
            jumping_dash = t.owner.state == STATE_DASHING and cfg.jump_height > 0
            if not jumping_dash:
                if not (t.dash_windup_ms >= 1 and cfg.jump_height >= 1):
                    t.dash_windup_ms = 0
                if outcome is not None:
                    outcome.resume_requested = True
    t.special_load_pending = False
    t.special_load_timer_ms = 0
    if t.target_lost_timer_ms == 0 and t.movement_component_active and outcome is not None:
        outcome.request_route_preparation()
    if t.reference_listener is not None:
        t.reference_listener(reference)
    t.store_reference_position()


def clear_reference(t, e, outcome):
    reference_setter_set(t, None, False, False, False, None, outcome)


def candidate_selector_select(t, use_all=False, buildings_only=False, queries=None, outcome=None):
    """Chooses a reference for the component and stores it."""
    if t.reference is not None and t.target_locking_buffs > 0:
        return
    state_ = t.owner.state
    if state_ == STATE_DASHING or state_ == STATE_JUMPING:
        return
    if t.owner.flags & t.owner.flag_bits.lock_target != 0:
        return

    cfg = t.config
    sight = SightRange.sight_range(t)
    if G.ADD_CHARACTER_RANGE_TO_RADIUS:
        sight += cfg.collision_radius
    minimum = AttackRange.min_range(t)
    building_extra = G.EXTRA_SIGHT_RANGE_TO_BUILDING
    crown_extra = G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS

    if use_all:
        candidates = queries.all_candidates()
    else:
        candidates = queries.candidates(t.owner.x, t.owner.y,
                                        max(crown_extra, building_extra) + sight)

    best = NotImplemented
    if (_c_scan is not None and type(queries).validate is SelectionChain.validate
            and _c_validator_ok(queries.validator_queries) and type(candidates) is list):
        # The optional C build of the loop below (crsim/_cext); NotImplemented when an
        # input is outside the range it handles.
        best = _c_scan(t, candidates, sight, minimum, building_extra, crown_extra, use_all,
                       buildings_only, reference_validator_validate, queries.validator_queries,
                       queries.carries_deprioritizing_buff)
    if best is NotImplemented:
        best = _select_python(t, candidates, sight, minimum, building_extra, crown_extra,
                              use_all, buildings_only, queries)
    queries.release_candidates(candidates)

    if best is not None:
        reference_setter_set(t, best, False, True, False, queries, outcome)
        return
    chosen = None
    if (t.reference is not None and t.movement_component_active and t.route_leads_away
            and G.LOGIC_PATHFIND_BACKWARDS_TRY_KEEP_TARGET
            and queries.validate(t.reference, MODE_TAKE)):
        chosen = t.reference
    if chosen is None:
        chosen = queries.default_target()
    if chosen is not None and queries.validate(chosen, MODE_TAKE):
        reference_setter_set(t, chosen, False, True, False, queries, outcome)
        return
    if queries.touchdown_mode():
        reference_setter_set(t, None, False, True, False, queries, outcome)


def _select_python(t, candidates, sight, minimum, building_extra, crown_extra, use_all,
                   buildings_only, queries):
    """The candidate selector's loop: the best candidate, or None."""
    cfg = t.config
    best = None
    best_distance = 0x7FFFFFFF
    best_priority = TargetPriority.ORDINARY
    best_hit_points = 0x7FFFFFFF

    for candidate in candidates:
        if not queries.validate(candidate, MODE_TAKE):
            continue
        if not candidate.alive():
            continue
        if buildings_only and not candidate.building():
            continue
        if candidate.hidden_countdown_ms > 0:
            continue
        if (minimum >= 1 and not RangeTest.range_test(candidate, t.owner.x, t.owner.y, 0,
                                                      minimum, True)):
            continue
        squared = squared_distance(t.owner.x, t.owner.y, candidate.x(), candidate.y())
        reduction = candidate.squared_distance_reduction()
        reach = candidate.radius() + sight
        tower_like = False
        if not cfg.is_building:
            candidate_config = candidate.config
            if (candidate.presence_flag() and candidate_config is not None
                    and candidate_config.sight_range_for_characters >= 1):
                reach = max(candidate_config.sight_range_for_characters, cfg.range)
                reach += candidate.radius()
                if cfg.dash_cooldown > 0:
                    reach = max(reach, cfg.dash_max_range)
                    reach += candidate.radius()
                tower_like = True
        extra = crown_extra if candidate.crown_tower() else (building_extra if candidate.building() else 0)
        total = extra + reach
        reduced = max(squared - reduction, 0)
        if _ucmp(reduced, i32(total * total)) > 0 and not use_all:
            continue
        clip = cfg.sight_clip
        if not (clip < 1 or use_all or tower_like or t.owner.building):
            behind = max(total - clip, 0)
            dy = candidate.y() - t.owner.y
            if team(t.owner) == 0:
                if dy < -behind:
                    continue
            elif dy > behind:
                continue
        clip_side = cfg.sight_clip_side
        if not (tower_like or use_all or clip_side < 1):
            sideways = max(total - clip_side, 0)
            if _ucmp(abs(candidate.x() - t.owner.x), sideways) > 0:
                continue
        priority = TargetPriority.priority(t, candidate, queries)
        if cfg.target_lowest_hp:
            hit_points = candidate.hit_points if candidate.hit_points_present else 0x7FFFFFFF
            if hit_points < best_hit_points:
                best_hit_points = hit_points
                best = candidate
            continue
        if priority > best_priority:
            best = candidate
            best_distance = reduced
            best_priority = priority
        elif reduced < best_distance and priority >= best_priority:
            best = candidate
            best_distance = reduced
            best_priority = priority
    return best


def multi_target_lookup(t, index, queries):
    """The extra target at an index, or None when there is none."""
    cfg = t.config
    owner_x = t.owner.x
    owner_y = t.owner.y
    sight = SightRange.sight_range(t)
    if G.ADD_CHARACTER_RANGE_TO_RADIUS:
        sight += cfg.collision_radius
    minimum = cfg.minimum_range
    building_extra = G.EXTRA_SIGHT_RANGE_TO_BUILDING
    crown_extra = G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS
    candidates = queries.lookup_candidates(owner_x, owner_y,
                                           sight + max(crown_extra, building_extra))
    remembers = cfg.remembers_targets_at(t.attack_sequence_index)
    best = None
    best_priority = TargetPriority.ORDINARY
    best_distance = 0x7FFFFFFF
    for candidate in candidates:
        if index > 0 and multi_target_lookup(t, index - 1, queries) is candidate:
            continue
        if candidate is t.reference:
            continue
        if not queries.validate(candidate, MODE_TAKE):
            continue
        if candidate.hidden_countdown_ms > 0:
            continue
        squared = squared_distance(owner_x, owner_y, candidate.x(), candidate.y())
        if minimum >= 1:
            floor = i32(minimum * minimum)
            if G.ADD_CHARACTER_RANGE_TO_RADIUS:
                edge = cfg.collision_radius + minimum - candidate.radius()
                floor = i32(edge * edge)
            if squared < floor:
                continue
        priority = TargetPriority.priority(t, candidate, queries)
        if remembers and candidate.id() in t.remembered_target_ids:
            priority += REMEMBERED_PRIORITY
        extra = crown_extra if candidate.crown_tower() else (building_extra if candidate.building() else 0)
        reach = candidate.radius() + sight + extra
        if squared > i32(reach * reach):
            continue
        clip = cfg.sight_clip
        if clip >= 1 and not t.owner.building:
            behind = max(reach - clip, 0)
            dy = candidate.y() - owner_y
            if team(t.owner) == 0:
                if dy < -behind:
                    continue
            elif dy > behind:
                continue
        clip_side = cfg.sight_clip_side
        if clip_side >= 1:
            sideways = max(reach - clip_side, 0)
            if _ucmp(abs(candidate.x() - owner_x), sideways) > 0:
                continue
        if priority > best_priority:
            best = candidate
            best_priority = priority
            best_distance = squared
        elif squared < best_distance and priority >= best_priority:
            best = candidate
            best_priority = priority
            best_distance = squared
    queries.release_candidates(candidates)
    if best is None or not queries.validate(best, MODE_TAKE):
        return None
    return (best if RangeTest.range_test(best, owner_x, owner_y, AttackRange.attack_range(t),
                                         AttackRange.min_range(t), False) else None)


# ----------------------------------------------------------------------------------
# The chain that wires everything together
# ----------------------------------------------------------------------------------

class SelectionChain(SelectionQueries, TargetingQueries):
    """Wires the index, validator, default selection and candidate selector into one answer."""

    def __init__(self, index, state_, arena_height_cells,
                 validator_queries=None, default_selection_queries=None, rules=None):
        self.index = index
        self.state = state_
        self.arena_height_cells = arena_height_cells
        self.validator_queries = validator_queries or STANDARD_VALIDATOR_QUERIES
        self.default_selection_queries = (default_selection_queries
                                          or DefaultSelectionQueries.standard1v1())
        self.rules = rules or DefaultTargetSelection.Rules.standard()
        self.views = {}
        self.registered_towers = []
        self.seed = None
        # The battle roster version this chain was last wired against (battle.py
        # _wire_chain); -1 means never.
        self.wired_roster = -1
        self.hit_sink_value = lambda target, sequence_index, extra, last: False
        self._attack_timers_held = lambda: False
        self._time_scaler = lambda base: base
        self._window_walk = None
        self._deprioritizing_buff_carrier = lambda candidate: False
        self.state_setter_value = StateSetter.guarded()
        self.building_keeps_attacking_value = False
        self._stops_without_target = lambda: False
        self.outcome = TargetingOutcome()
        self.selection_done = False
        self.selection_result = None
        self._starting_attack = None
        self._turn = None
        self._dasher = None
        self._dash_movement = None

    def __deepcopy__(self, memo):
        """A plain deep copy, except ``views``: it is keyed by ``id(entity)``, so
        each key moves to the id of that entity's copy (Bridge.fork)."""
        import copy
        clone = SelectionChain.__new__(type(self))
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            if key == "views":
                value = {id(copy.deepcopy(view.entity, memo)): copy.deepcopy(view, memo)
                         for view in value.values()}
            else:
                value = copy.deepcopy(value, memo)
            clone.__dict__[key] = value
        return clone

    # -- registration ---------------------------------------------------------

    def register(self, view):
        self.views[id(view.entity)] = view

    def register_tower(self, view):
        self.register(view)
        self.registered_towers.append(view)

    def view(self, entity):
        return self.views.get(id(entity))

    def unregister(self, entity):
        view = self.views.pop(id(entity), None)
        if view is None:
            return
        if view in self.registered_towers:
            self.registered_towers.remove(view)
        if self.seed is view:
            self.seed = None
        if self.state.reference is view:
            self.state.reference = None

    def begin_tick(self):
        self.selection_done = False
        self.selection_result = None
        self.outcome.clear()

    # -- setters --------------------------------------------------------------

    def set_hit_sink(self, sink):
        self.hit_sink_value = sink

    def set_attack_timers_held(self, value):
        self._attack_timers_held = value

    def set_time_scaler(self, value):
        self._time_scaler = value

    def set_deprioritizing_buff_carrier(self, value):
        # crforge SelectionChain.setDeprioritizingBuffCarrier: wired by battle.Unit for
        # a row with DeprioritizeTargetsWithBuff (Ram Rider's BolaSnare).
        self._deprioritizing_buff_carrier = value

    def set_state_setter(self, value):
        self.state_setter_value = value

    def set_dasher(self, dasher):
        self._dasher = dasher

    def set_dash_context(self, movement):
        self._dash_movement = movement

    # -- TargetingQueries -----------------------------------------------------

    def run_selection(self):
        if self.selection_done:
            return self.selection_result
        candidate_selector_select(self.state, False, False, self, self.outcome)
        self.selection_result = self.state.reference
        self.selection_done = True
        return self.selection_result

    def validate_reference(self, mode):
        return self.validate(self.state.reference, mode)

    def hit_sink(self):
        return self.hit_sink_value

    def state_setter(self):
        return self.state_setter_value

    def attack_timers_held(self):
        return self._attack_timers_held()

    def scale_time_step(self, base_ms):
        return self._time_scaler(base_ms)

    def next_attack_sequence_step(self, attack_timer_ms):
        # crforge WorldEntity.java:327 sets every entity's window walk to its row's
        # AttackSequence.windowAt; the config carries the entries' times.
        if self._window_walk is not None:
            return self._window_walk(attack_timer_ms)
        return self.state.config.window_at(attack_timer_ms)

    def building_keeps_attacking(self):
        return self.building_keeps_attacking_value

    def stops_without_target(self):
        return self._stops_without_target()

    def on_starting_attack(self):
        if self._starting_attack is not None:
            self._starting_attack()

    def turn_toward(self, reference):
        if self._turn is not None:
            self._turn(reference)

    def _row_dash_data(self):
        # The entity carries its card's name: a body spawned as "Bandit" stands
        # for the Assassin row, and CARDS keys only the row, so a by-name lookup
        # left that Bandit with no dash at all (troop-mech-c).
        return shipped_row(self.state.owner.name)

    def dash_range_reached(self, reference):
        if self._dasher is not None:
            return self._dasher.in_dash_range(reference)
        cfg = self.state.config
        if cfg.dash_cooldown <= 0:
            # crforge SelectionChain.dashRangeReached answers no without a dasher,
            # and CharacterEntity.java:790-791 gives one only to a DashCooldown row:
            # the Golden Knight's and Terry's dashes are their actions', not a
            # side effect of every attack.
            return False
        data = self._row_dash_data()
        if not data or (data.get("dash_damage", 0) or 0) < 1:
            return False
        if self.state.dash_windup_ms > 0:
            return True
        if self.state.owner.state == STATE_DASHING:
            return False
        if self._dash_movement is not None and self._dash_movement.block_countdown > 0:
            return False
        reach = cfg.dash_max_range
        minimum = self.state.owner.collision_radius + cfg.dash_min_range
        if reach < 1:
            # A row with no published dash range (GoldenKnight) dashes from its ordinary
            # attack range; its collision radius already covers the near side.
            reach = AttackRange.attack_range(self.state) + DASH_HIT_EXTENSION
            minimum = cfg.dash_min_range
        return RangeTest.range_test(reference, self.state.owner.x, self.state.owner.y,
                                    reach, minimum, False)

    def start_dash(self, target, x, y, radius):
        if self._dasher is not None:
            self._dasher.start_dash(x, y, radius)
            return
        data = self._row_dash_data()
        if not data or self._dash_movement is None:
            return
        from .battle import HEIGHT, WIDTH
        from .movement import DashStart, MovementConfig
        DashStart.start(self.state.owner, self._dash_movement,
                        MovementConfig.for_row(data), x, y, radius, 1,
                        WIDTH, HEIGHT, self)

    def multi_target(self, index, unique):
        if unique:
            raise NotImplementedError("a list of unique extra targets is not modelled")
        return multi_target_lookup(self.state, index, self)

    # -- SelectionQueries -----------------------------------------------------

    def _views_of(self, found):
        if found is None:
            return []
        result = []
        for entity in found:
            view = self.views.get(id(entity))
            if view is not None:
                result.append(view)
        self.index.release(found)
        return result

    def lookup_candidates(self, x, y, radius):
        return self._views_of(self.index.query(SpatialQuery.multi_target_candidates(x, y, radius)))

    def candidates(self, x, y, radius):
        # candidate_selector_select (the only caller) drops every candidate its
        # validate refuses, and reference_validator_validate refuses a candidate
        # of the owner's own team without side effects (shared_validate's team
        # test; every earlier test only refuses too). Excluding that team in the
        # index query leaves the surviving candidates in the same relative order
        # (kings_last only moves crown towers among themselves), so the choice is
        # unchanged. A subclass that overrides validate keeps the full list.
        if type(self).validate is SelectionChain.validate:
            exclude = team(self.state.owner)
        else:
            exclude = -1
        if _c_index_views is not None and type(self.views) is dict:
            # The optional C build of the query and _views_of below (crsim/_cext);
            # NotImplemented when an input is outside the range it handles.
            found = _c_index_views(self.index, self.views, x, y, radius, exclude)
            if found is not NotImplemented:
                return found
        return self._views_of(self.index.query(
            SpatialQuery(x, y, radius, 0, True, False, 0, exclude)))

    def all_candidates(self):
        return self._views_of(self.index.list_query(True))

    def validate(self, candidate, mode):
        validator_queries = self.validator_queries
        if _c_validate is not None and (_C_VALIDATOR_CLASSES.get(type(validator_queries))
                                        or _c_validator_ok(validator_queries)):
            # The optional C build of the validator (crsim/_cext); None when the answer
            # needs a Python query or an input is outside the range it handles.
            answer = _c_validate(self.state, candidate, mode)
            if answer is not None:
                return answer
        return reference_validator_validate(self.state, candidate, mode, validator_queries)

    def carries_deprioritizing_buff(self, candidate):
        return self._deprioritizing_buff_carrier(candidate)

    def default_target(self):
        queries = self.default_selection_queries
        if (_c_default_target is not None and self.rules.x_position_based_tower_targeting
                and not (queries.alternate_seed_active or queries.suppress_tower_seed
                         or queries.alternate_goal_mode or queries.special_objects_active
                         or queries.plugin_override)
                and type(self).validate is SelectionChain.validate
                and _c_validator_ok(self.validator_queries)
                and type(self.registered_towers) is list):
            # The optional C build of select_default_target's x-position path for the
            # standard queries (crsim/_cext); NotImplemented when an input is outside
            # the range it handles.
            owner = self.state.owner
            chosen = _c_default_target(self.state, self.seed, self.registered_towers, owner.x,
                                       owner.y, owner.lane, owner.delay,
                                       reference_validator_validate, self.validator_queries)
            if chosen is not NotImplemented:
                return chosen
        return DefaultTargetSelection.select_default_target(
            self.state.owner.x, self.state.owner.y, self.state.owner.lane,
            self.state.owner.delay, self.arena_height_cells, self.seed, self.registered_towers,
            self.rules, self.default_selection_queries,
            lambda candidate: self.validate(candidate, MODE_TAKE))


# ----------------------------------------------------------------------------------
# The visit itself
# ----------------------------------------------------------------------------------

# For the C targeting visit: what ensure_dash_row_config writes for a name, filled by it.
_JUMP_HEIGHTS = {}


def _plain_jump_height(data):
    """The jump height a row without dash columns gives, -1 without a row, else None."""
    if not data:
        return -1
    if any((data.get(column, 0) or 0) >= 1
           for column in ("dash_damage", "dash_cooldown", "dash_count")):
        return None
    return data.get("jump_height", 0) or 0


def ensure_dash_row_config(t, owner):
    """Fills a targeting config's dash columns from the owner's shipped row once.

    A row whose dash starts without ever walking (GoldenKnight, whose dash is driven by
    its action chain in crforge) never reaches movement.apply_row_columns, so its
    targeting config would stay all zero and the dash could not start. This reads the
    same columns at the first targeting visit. A config with any dash column already
    set is left alone.
    """
    cfg = t.config
    if (cfg.dash_cooldown or cfg.dash_min_range or cfg.dash_max_range or cfg.dash_count
            or cfg.dash_landing_time or cfg.dash_immune_to_damage_time
            or cfg.dashing_pushback):
        return
    data = shipped_row(owner.name)
    if owner.name not in _JUMP_HEIGHTS:
        _JUMP_HEIGHTS[owner.name] = _plain_jump_height(data)
    if not data:
        return
    # CharacterEntity.targetingConfig fills .jumpHeight(data.jumpHeight()) for every
    # character (CharacterEntity.java:2329 @ 1f4243c4aec474199ba83edc329b651686c350c6).
    cfg.jump_height = data.get("jump_height", 0) or 0
    if ((data.get("dash_damage", 0) or 0) < 1 and (data.get("dash_cooldown", 0) or 0) < 1
            and (data.get("dash_count", 0) or 0) < 1):
        return
    cfg.dash_cooldown = data.get("dash_cooldown", 0) or 0
    cfg.dash_min_range = data.get("dash_min_range", 0) or 0
    cfg.dash_max_range = data.get("dash_max_range", 0) or 0
    cfg.dash_distance = data.get("dash_distance", 0) or 0
    cfg.dash_landing_time = data.get("dash_landing_time", 0) or 0
    cfg.dash_count = data.get("dash_count", 0) or 0
    cfg.dashing_pushback = data.get("dashing_pushback", 0) or 0
    cfg.dash_immune_to_damage_time = data.get("dash_immune_to_damage_time", 0) or 0
    cfg.dash_stops_at_contact = bool(data.get("dash_stops_at_contact"))


_SEQUENCE_ROWS = {}
_ROW_FLAGS = {}


def shipped_row(name):
    """The shipped character row an entity's name stands for, or None.

    An entity carries its card's name (``Sparky``, ``Bandit``), which the generated
    table keys by the row it resolves to (``ZapMachine``, ``Assassin``).
    """
    # The module import at the top, not a function-local one: this runs on every
    # targeting visit (ensure_dash_row_config) and a local import cost more than the
    # lookup.
    cards = _card_data_all.CARDS
    data = cards.get(name)
    if data is None:
        data = cards.get(_card_data_all.resolve(name))
    return data


def _row_flag(name, column):
    """A boolean column of the owner's shipped row, cached by (name, column)."""
    key = (name, column)
    if key not in _ROW_FLAGS:
        data = shipped_row(name) or {}
        _ROW_FLAGS[key] = bool(data.get(column))
    return _ROW_FLAGS[key]


def _row_attack_sequence(name):
    """The (times, damages) of a row's numbered variable-damage entries, or None.

    crforge UnitRecords.attackSequence @ 1f4243c4aec474199ba83edc329b651686c350c6
    (UnitRecords.java:860-905): without an AttackSequence order or list, entry 0 is
    the row's own Damage with VariableDamageTime1; while the last entry has a variable
    damage time the next numbered entry (VariableDamage2 / VariableDamageTime2, then
    VariableDamage3 with no time) joins it and the order, the first of them making
    the mode HITTIME (3). This is the Inferno Tower / Inferno Dragon / Mighty Miner
    ramp. Rows with an AttackSequence order or list are not built here.
    """
    if name in _SEQUENCE_ROWS:
        return _SEQUENCE_ROWS[name]
    found = None
    data = shipped_row(name)
    if data and not data.get("attack_sequence") and (data.get("variable_damage_time1") or 0) >= 1:
        times = [data.get("variable_damage_time1") or 0]
        damages = [ROW_DAMAGE]
        for n in (2, 3):
            if times[-1] < 1:
                break
            damages.append(data.get("variable_damage%d" % n) or 0)
            times.append((data.get("variable_damage_time%d" % n) or 0) if n < 3 else 0)
        if len(times) >= 2:
            found = (times, damages)
    _SEQUENCE_ROWS[name] = found
    return found


def ensure_attack_sequence_config(t, owner):
    """Fills a targeting config's attack sequence from the owner's shipped row once.

    battle.Unit builds TargetingConfig.for_unit/.tower with a one-entry sequence, so the
    ramp columns (VariableDamageTime1/2, VariableDamage2/3) were never read and an
    Inferno Tower stayed at its first-stage damage. Real game: the Inferno Tower and
    Inferno Dragon ramp through three damage stages while they keep one target, and
    start over on a new target (clashroyale.fandom.com/wiki/Inferno_Tower). Only a
    config still holding the loader's one-entry sequence is filled.
    """
    cfg = t.config
    if cfg.attack_sequence_mode != 0 or cfg.attack_sequence_times:
        return
    sequence = _row_attack_sequence(owner.name)
    if sequence is None:
        return
    times, damages = sequence
    cfg.attack_sequence_mode = SEQUENCE_MODE_HITTIME
    cfg.attack_sequence_length = len(times)
    cfg.attack_sequence_step_ids = list(range(len(times)))
    cfg.attack_sequence_entries = [NONE_ENTRY] * len(times)
    cfg.attack_sequence_times = list(times)
    cfg.attack_sequence_damages = list(damages)


def apply_dash_landing(movement, owner, config, queries, x, y):
    """Deals a dash's landing hit at the point it stopped on.

    Ported from crforge core/src/main/java/org/crforge/core/battle/unit/
    CharacterEntity.java (``landDash``, lines 3304-3368) and EntityDeaths.java
    (``dashLandingArea``/``pushingArea``, lines 599-672) @
    1f4243c4aec474199ba83edc329b651686c350c6. A row with a dash radius deals an
    area around the dasher (the same damage to troops and towers, at most a
    thousand victims, air when the row attacks air and ground unless it attacks air
    alone), collecting past a hidden or untouchable victim, and pushes each victim
    the area reached away from its centre by DashPushBack. Without a radius it hits
    the reference alone - when the shared validator accepts it and it is within the
    attack range widened by 500 - pushes nothing, and resets the attack and reloads
    the wind-up. The dash timers and state are ended by the movement visit that
    called this.
    """
    unit = getattr(queries, "unit", None)
    if unit is None:
        return
    data = shipped_row(owner.name)
    if not data:
        return
    base = data.get("dash_damage", 0) or 0
    if base < 1:
        return
    from .battle import _rarity, _stat
    damage = _stat(base, unit.level, _rarity(unit.row), 1)
    hit = unit.hit_queries
    hit_id = hit.next_hit_id()
    radius = data.get("dash_radius", 0) or 0
    battle = getattr(unit, "battle", None)
    if radius >= 1:
        if battle is None:
            return
        _dash_landing_area(battle, unit, data, radius, damage, hit_id)
        return
    t = unit.target
    reference = t.reference if t.targeting_component_active else None
    # landDash asks the standard validator (ValidatorQueries.standard1v1()).
    if (reference is not None
            and shared_validate(t, reference, False, bool(t.config.target_only_buildings),
                                False, False, STANDARD_VALIDATOR_QUERIES)
            and RangeTest.reference_in_range(t, reference, DASH_HIT_EXTENSION)):
        hit.deal_damage(reference, damage, hit_id, owner.dir_x, owner.dir_y)
        t.clear_attack()
        t.load_timer_ms = t.config.load_time


DASH_LANDING_AREA_LIMIT = 1000


def _dash_landing_area(battle, unit, data, radius, damage, hit_id):
    from .combat import Area, AreaDamage, AreaQueries
    from .entity import untouchable
    owner = unit.entity
    attacks_air = bool(data.get("attacks_air", False))
    attacks_ground = bool(data.get("attacks_ground", True))
    push = data.get("dash_push_back", 0) or 0
    area = Area(owner.x, owner.y, radius, damage, damage, hit_id, DASH_LANDING_AREA_LIMIT,
                False, attacks_air, not attacks_air or attacks_ground, False,
                push, owner.x, owner.y)
    from .battle import BattleAreaQueries
    inner = BattleAreaQueries(battle, unit)

    class _LandingQueries(AreaQueries):
        def untouchable(self, victim):
            # passedByAreaCollection: hidden, or untouchable with the dash
            # immunity counted (WorldEntity.java:1428-1433).
            return inner.untouchable(victim) or untouchable(victim.entity, True)

        def damage(self, victim, dealt, id_):
            inner.damage(victim, dealt, id_)

        def push(self, victim, from_x, from_y, distance):
            # CharacterEntity.pushedByAreaDamage: a character that moves.
            target = battle.view_unit(victim)
            if (target is None or target.dead or target.kind in ("king", "princess")
                    or not target.entity.movement_component):
                return False
            battle._push_unit(target, from_x, from_y, distance)
            return True

    views = [u.view for u in battle.units if not u.removed and not u.dead]
    AreaDamage.damage(unit.target, views, area, _LandingQueries())


class TargetingVisit:
    """The per-tick targeting pass of one entity."""

    @staticmethod
    def clear_reference(t, e, outcome):
        """Drops the reference and prepares the component for having none."""
        clear_reference(t, e, outcome)

    @staticmethod
    def stunned_gate(t, e, queries, outcome):
        """The combat gate under a stun: the reference dropped, the component off.

        Ported from crforge CombatGate.targetingOn (CombatGate.java:66-128) and
        WorldEntity/CharacterEntity.targetingSwitchedOff @
        1f4243c4aec474199ba83edc329b651686c350c6: an entity whose hit-speed step
        scales to 0 (a stun: Zap, Electro Wizard, Freeze, Electro Spirit) has its
        reference dropped through the setter's null path at every gate while the stun
        lasts, and its targeting component switched off, so no targeting visit runs.
        The null path is what resets an attack: a continuous-damage attacker (the
        Inferno ramp) and a load-first-hit row (Sparky's charge) clear the attack, the
        latter reloading its full load time (ReferenceSetter's zapped rule); an
        ordinary row keeps its held attack time. The switch-off ends a dash chain and
        drops the strike-now byte. Real game: a stun resets Sparky's charge and the
        Inferno's ramp (clashroyale.fandom.com/wiki/Sparky, /wiki/Inferno_Tower).

        Returns True while the stun holds the component off.
        """
        if queries.scale_time_step(TICK_MS) != 0:
            return False
        if t.reference is not None:
            # A dash in flight is ended by the movement visit's stun cancel
            # (movement.cancel_dash), which clears the dashing state and tag; the
            # null path's resume request is kept off the battle's outcome then, so
            # the battle does not move the unit out of DASHING before that cancel.
            clear_reference(t, e, TargetingOutcome() if e.state == STATE_DASHING else outcome)
            cfg = t.config
            if (not (cfg.load_first_hit or cfg.load_after_retarget)
                    and _row_flag(e.name, "load_first_hit")
                    and t.globals.load_first_hit_reset_timer_when_zapped):
                # The setter's zapped rule for a LoadFirstHit row (ReferenceSetter's
                # null path, LOAD_FIRST_HIT_RESET_TIMER_WHEN_ZAPPED): the attack is
                # cleared and the full load time reloaded. battle.Unit's config does
                # not carry the row's LoadFirstHit (Sparky's), and loading it would
                # also move the port's hit cadence to 79 ticks against the real
                # game's 4.0 s (test_sparky_fires_every_4_seconds), so the rule is
                # read from the row here.
                t.clear_attack()
                t.load_timer_ms = cfg.load_time
        t.charge_strike = False
        if t.config.dash_count >= 1:
            t.dash_chain_count = 0
            t.dash_first_x = 0
            t.dash_first_y = 0
            del t.hit_target_ids[:]
        return True

    @staticmethod
    def targeting_visit(t, e, movement, queries, outcome):
        cfg = t.config
        globals_ = t.globals
        step = TICK_MS

        ensure_attack_sequence_config(t, e)
        if TargetingVisit.stunned_gate(t, e, queries, outcome):
            return
        skip_selection = t.skip_selection_next_visit
        t.skip_selection_next_visit = False
        t.load_timer_ms = max(t.load_timer_ms, step) - step
        t.retarget_cooldown_ms = max(t.retarget_cooldown_ms, step) - step

        state_ = e.state
        if state_ in (STATE_SPAWN_PATHFIND, STATE_INGAME_PATHFIND, STATE_MORPHING):
            return
        ensure_dash_row_config(t, e)
        if hasattr(queries, "set_dash_context"):
            queries.set_dash_context(movement)
        if movement is not None and movement.dash_immune_ms > 0 and state_ != STATE_DASHING:
            # EntityStateVisit.java:193-209: the immunity counts down once the dash
            # is over; entity.untouchable reads what is left.
            movement.dash_immune_ms = max(movement.dash_immune_ms - step, 0)
            e.dash_immunity_remaining_ms = movement.dash_immune_ms
            if movement.dash_immune_ms == 0 and movement.dash_immune_active:
                movement.dash_immune_active = False
        if t.reference is not None:
            t.last_reference_x = t.reference.x()
            t.last_reference_y = t.reference.y()
            t.last_reference_z = t.reference.z()
        if state_ == STATE_DASHING:
            # A dash whose reference dies (or is dropped) still runs to its point and
            # lands there (RouteFollower.dashVisit, CharacterEntity.landDash): an
            # area landing deals its splash and push around the stop, a single-target
            # one finds no reference and hits nothing.
            TargetingVisit._apply_dash_hits(t, e, movement, cfg, queries)
        elif t.reference is None and t.charge_strike and movement is not None:
            # No reference: a completed charge's strike-now byte is dropped. The
            # progress itself restarts at 0 for a charge row (crforge's reset path).
            t.charge_strike = False
            # Only a charge row ever raises the byte, so zeroing the progress here
            # cannot start a charge on any other row. This is the whole of
            # ChargeBookkeeping.resetCharge for a charge row: progress 0, strike byte
            # cleared and the CHARGING tag dropped (movement.reset_charge).
            from .movement import set_flag_now
            movement.charge_progress = 0
            set_flag_now(e, "CHARGING", False)

        pushback_blocks = False
        attack_pushback_runs = False
        if movement is not None:
            pushback_blocks = movement.pushback_in_flight != 0 or movement.block_countdown > 0
            attack_pushback_runs = movement.attack_pushback != 0
        if cfg.special_charge_time >= 1:
            t.special_charge_timer_ms += step
        attack_block_on_entry = t.attack_block_timer_ms
        if attack_block_on_entry >= 1:
            t.attack_block_timer_ms = max(attack_block_on_entry, step) - step
            if t.attack_block_timer_ms == 0:
                t.clear_attack()
        if t.resume_delay_ms >= 1:
            t.resume_delay_elapsed_ms += step
            if t.resume_delay_elapsed_ms < t.resume_delay_ms:
                return
            t.resume_delay_elapsed_ms = 0
            t.resume_delay_ms = 0
            if t.visit_suspended:
                return
            t.attack_timer_ms = 1
            t.attack_resume_flag = True
        elif t.visit_suspended:
            return
        if t.visit_hold_ms >= 1:
            t.visit_hold_ms = max(t.visit_hold_ms, step) - step
            return

        reference_in_range = TargetingVisit._check_reference_still_reachable(
            t, e, cfg, globals_, queries)
        if cfg.reselects_every_visit and t.retarget_cooldown_ms == 0:
            clear_reference(t, e, outcome)
        t.kept_by_pending_damage_check = False
        may_attack = TargetingVisit._decide_whether_to_keep(
            t, queries, cfg, globals_, reference_in_range)
        if not may_attack:
            TargetingVisit._reselect(t, e, cfg, attack_block_on_entry, skip_selection,
                                     queries, outcome)
        TargetingVisit._keep_dash_windup_consistent(t, e, cfg, queries)

        if attack_block_on_entry > 0:
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return
        if state_ in (STATE_DASHING, STATE_JUMPING):
            t.dash_windup_ms = 0
            t.clear_attack()
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return
        TargetingVisit._run_attack_logic(t, e, movement, cfg, globals_, queries, outcome,
                                         pushback_blocks, attack_pushback_runs)

    @staticmethod
    def _apply_dash_hits(t, e, movement, cfg, queries):
        from .movement import set_flag_now
        set_flag_now(e, "DASHING", True)
        if queries.dash_damage_index(0) < 1:
            return
        found = queries.dash_candidates(e.x, e.y, e.collision_radius)
        for other in found:
            vector_x = other.x() - e.x
            vector_y = other.y() - e.y
            damage_index = queries.dash_damage_index(0)
            if other.entity.side == e.side:
                continue
            if other.id() in t.hit_target_ids:
                continue
            if not cfg.attacks_air and other.air():
                continue
            if not cfg.attacks_ground and cfg.attacks_air and not other.air():
                continue
            t.hit_target_ids.append(other.id())
            queries.apply_dash_hit(other, damage_index, vector_x, vector_y)
            if other.building() and movement is not None:
                movement.dash_time_ms = 0
            if cfg.dashing_pushback >= 1:
                queries.apply_dash_pushback(other, e.x, e.y, cfg.dashing_pushback)
        queries.release_dash_candidates(found)

    @staticmethod
    def _check_reference_still_reachable(t, e, cfg, globals_, queries):
        reference = t.reference
        if reference is None:
            return False
        no_extension = cfg.is_building or (e.flags & e.flag_bits.ignore_range_extension_to_keep_target != 0)
        extension = 0 if no_extension else globals_.range_extension_to_keep_target
        in_range = RangeTest.reference_in_range(t, reference, extension)
        if (not in_range and globals_.preserve_target_if_hit_started and cfg.has_projectile):
            if (RangeTest.reference_in_range(t, reference, PROJECTILE_KEEP_EXTENSION)
                    and cfg.hit_speed != 0):
                in_range = t.attack_timer_ms % cfg.hit_speed > TICK_MS
        return in_range

    @staticmethod
    def _decide_whether_to_keep(t, queries, cfg, globals_, reference_in_range):
        reference = t.reference
        if reference is None:
            return reference_in_range
        if not reference_in_range:
            return False
        if queries.validate_reference(MODE_TAKE):
            return True
        if (t.hit_started and cfg.keep_target_with_pending_damage
                and globals_.current_target_ignores_pending_damage):
            kept = queries.validate_reference(MODE_RECHECK)
            t.kept_by_pending_damage_check = kept
            return kept
        return False

    @staticmethod
    def _reselect(t, e, cfg, attack_block_on_entry, skip_selection, queries, outcome):
        if cfg.attack_sequence_mode != 0 and t.reference is not None:
            if (queries.validate_reference(MODE_TAKE)
                    and not RangeTest.reference_in_range(t, t.reference, 0)
                    and t.attack_timer_ms >= 1):
                clear_reference(t, e, outcome)
                t.target_lost_timer_ms = 1
        if t.retarget_cooldown_ms == 0:
            idle = not (attack_block_on_entry > 0 or t.target_lost_timer_ms != 0
                        or t.burst_progress_ms >= 1)
            if idle:
                if not skip_selection:
                    t.reference = queries.run_selection()
            elif not skip_selection and cfg.reselects_every_visit:
                t.reference = queries.run_selection()
        if t.reference is None:
            return
        if t.reference.entity.state == STATE_INGAME_PATHFIND:
            clear_reference(t, e, outcome)
        if t.reference is None:
            return
        if (t.dash_windup_ms >= 1
                and not RangeTest.range_test(t.reference, e.x, e.y,
                                             cfg.dash_max_range + DASH_KEEP_RANGE_MARGIN,
                                             0, False)):
            clear_reference(t, e, outcome)
        if t.reference is not None:
            if t.reference.entity.flags & t.reference.entity.flag_bits.untargetable != 0:
                clear_reference(t, e, outcome)

    @staticmethod
    def _keep_dash_windup_consistent(t, e, cfg, queries):
        if cfg.dash_cooldown <= 0:
            return
        if t.dash_windup_ms >= 1 and (e.flags & e.flag_bits.no_dash != 0):
            t.dash_windup_ms = 0
        keep = t.reference is not None and queries.dash_range_reached(t.reference)
        if keep:
            return
        if queries.has_buff_component():
            if queries.time_step_ms() != 0:
                t.dash_windup_ms = 0
        else:
            t.dash_windup_ms = 0

    @staticmethod
    def _run_attack_logic(t, e, movement, cfg, globals_, queries, outcome,
                          pushback_blocks, attack_pushback_runs):
        hit_speed = cfg.hit_speed
        if t.reference is None:
            idle_attack = (t.hit_in_progress_without_reference or t.attack_block_timer_ms < 0
                           or t.burst_progress_ms >= 1)
            if idle_attack and not queries.stops_without_target():
                if hit_speed == 0:
                    return
                burst_delay = cfg.burst_delay
                bursts_before = t.burst_progress_ms // burst_delay if burst_delay != 0 else 0
                TargetingVisit._attack(t, e, movement, cfg, globals_, queries, outcome, hit_speed,
                                       burst_delay, bursts_before, pushback_blocks,
                                       attack_pushback_runs)
                return
            if t.target_lost_timer_ms >= 1:
                t.target_lost_timer_ms += TICK_MS
                limit = (cfg.attack_finish_time if cfg.override_attack_finish_time
                         else globals_.attack_finish_time_ms)
                if t.target_lost_timer_ms < limit:
                    TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
                    return
                t.clear_attack()
                TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
                return
            if not cfg.is_building or queries.building_keeps_attacking():
                TargetingVisit._attack_reset(t, outcome)
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return
        if hit_speed == 0:
            return
        burst_delay = cfg.burst_delay
        bursts_before = t.burst_progress_ms // burst_delay if burst_delay != 0 else 0
        TargetingVisit._attack(t, e, movement, cfg, globals_, queries, outcome, hit_speed,
                               burst_delay, bursts_before, pushback_blocks, attack_pushback_runs)

    @staticmethod
    def _attack_reset(t, outcome):
        if t.burst_delay_timer_ms != 0:
            return
        t.clear_attack()
        outcome.resume_requested = True

    @staticmethod
    def _attack(t, e, movement, cfg, globals_, queries, outcome, hit_speed, burst_delay,
                bursts_before, pushback_blocks, attack_pushback_runs):
        reference = t.reference
        attack_timer_on_entry = t.attack_timer_ms
        within_plain_range = (reference is not None
                              and RangeTest.reference_in_range(t, reference, 0))
        may_not_attack = (e.flags & e.flag_bits.no_attack != 0)
        if may_not_attack:
            t.clear_attack()
            t.special_charge_timer_ms = 0

        if globals_.compare_using_hit_started:
            mid_hit = t.hit_in_progress
        else:
            mid_hit = t.attack_timer_ms % hit_speed > TICK_MS
        timing_ready = mid_hit if t.burst_progress_ms <= 0 else True

        if (cfg.special_range >= 1 and not t.special_load_pending
                and not (e.flags & e.flag_bits.no_special_attack != 0) and reference is not None
                and RangeTest.range_test(reference, e.x, e.y, cfg.special_range,
                                         cfg.special_min_range, False)
                and reference.id() not in t.hit_target_ids
                and not (reference.building() and cfg.special_ignore_buildings)):
            t.special_load_timer_ms = cfg.special_load_time
            t.special_load_pending = True
            queries.turn_toward(reference)
        special_ready = t.special_load_pending and t.special_load_timer_ms < 1
        if t.special_load_pending and reference is not None and t.special_load_timer_ms >= 1:
            t.special_load_timer_ms = max(t.special_load_timer_ms - queries.time_step_ms(), 0)
            queries.turn_toward(reference)
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return
        if reference is not None and (not t.special_load_pending or t.special_load_timer_ms < 1):
            in_dash_range = queries.dash_range_reached(reference)
            if not may_not_attack and in_dash_range and not timing_ready:
                if t.dash_windup_ms <= 0:
                    t.dash_windup_ms = cfg.dash_cooldown
                t.dash_windup_ms = max(t.dash_windup_ms - queries.time_step_ms(), 0)
                queries.turn_toward(reference)
                if t.dash_windup_ms > 0:
                    TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
                    return
                t.dash_windup_ms = 0 if cfg.dash_landing_time > 0 else cfg.dash_cooldown
                aim_x = reference.x()
                aim_y = reference.y()
                if cfg.dash_stops_at_contact and cfg.dash_distance == 0:
                    back = [e.x - aim_x, e.y - aim_y]
                    from .fixedmath import normalize
                    normalize(back, reference.radius() + e.collision_radius)
                    aim_x += back[0]
                    aim_y += back[1]
                queries.start_dash(reference, aim_x, aim_y, reference.radius())
                TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
                return

        if may_not_attack:
            proceed = timing_ready and not pushback_blocks
        else:
            proceed = not pushback_blocks and (within_plain_range or special_ready or timing_ready)
        if proceed and e.state == STATE_CASTING and not queries.ability_in_progress():
            proceed = False
        if not proceed:
            if cfg.load_first_hit:
                ready = pushback_blocks and timing_ready
            else:
                ready = pushback_blocks and timing_ready and cfg.load_after_retarget
            if not ready or attack_pushback_runs:
                TargetingVisit._attack_reset(t, outcome)
            else:
                outcome.resume_requested = True
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return

        special_hit = special_ready
        if cfg.dash_cooldown > 0:
            t.dash_windup_ms = 0
        if e.state != STATE_ATTACKING and t.attack_timer_ms == 0:
            t.attack_start_delay_ms = cfg.attack_start_delay_at(t.attack_sequence_index)
        queries.state_setter().set_state(e, STATE_ATTACKING)
        if t.reference is not None:
            queries.turn_toward(t.reference)
        hits_before = attack_timer_on_entry // hit_speed
        AttackTimerAdvance.advance(t, cfg, queries)
        t.hit_in_progress = t.attack_timer_ms % hit_speed > TICK_MS
        if attack_timer_on_entry == 0 or t.attack_timer_ms // hit_speed > hits_before:
            queries.on_starting_attack()
        if (cfg.attack_sequence_mode & ~1) == 2:
            t.attack_sequence_index = queries.next_attack_sequence_step(t.attack_timer_ms)
        hit_pending = t.attack_timer_ms // hit_speed > hits_before
        hit_ready = False
        if hit_pending:
            if reference is not None:
                hit_ready = t.special_load_timer_ms == 0
            elif t.hit_in_progress_without_reference and not queries.stops_without_target():
                hit_ready = t.special_load_timer_ms == 0
        bursts_now = t.burst_progress_ms // burst_delay if burst_delay >= 1 else 0
        if bursts_now > bursts_before:
            if bursts_now == cfg.burst - 1:
                t.burst_progress_ms = 0
                t.burst_delay_timer_ms = TICK_MS
            hit_ready = True
        dash_time = cfg.attack_dash_time
        if ((dash_time + t.attack_timer_ms) // hit_speed
                > (dash_time + attack_timer_on_entry) // hit_speed):
            if t.reference is not None:
                queries.turn_toward(t.reference)
            elif t.hit_in_progress_without_reference and not queries.stops_without_target():
                queries.turn_toward(None)
        if not (special_hit or hit_ready):
            TargetingVisit._tail(t, e, cfg, globals_, outcome, False)
            return

        if burst_delay >= 1 and (t.burst_progress_ms | bursts_now) == 0:
            t.burst_origin_x = t.last_reference_x
            t.burst_origin_y = t.last_reference_y
            t.burst_progress_ms = TICK_MS
            keeps_attacking = False
            if cfg.burst_keep_target:
                t.reference = None
        else:
            keeps_attacking = True
            t.hit_in_progress = False
            t.hit_in_progress_without_reference = False
        if special_hit:
            list_it = cfg.special_attacks_to_ignore_list or cfg.special_range <= 0
            if list_it:
                t.hit_target_ids.append(t.reference.id() if t.reference is not None
                                        else queries.null_target_id())
        TargetingVisit._apply_hits(t, cfg, globals_, queries, burst_delay, bursts_now)
        if cfg.attack_sequence_mode == 1 and cfg.attack_sequence_length != 0:
            t.attack_sequence_index = (t.attack_sequence_index + 1) % cfg.attack_sequence_length
        TargetingVisit._tail(t, e, cfg, globals_, outcome, keeps_attacking)

    @staticmethod
    def _apply_hits(t, cfg, globals_, queries, burst_delay, bursts_now):
        target = t.reference
        multiple = cfg.multiple_targets_at(t.attack_sequence_index)
        index = bursts_now
        if burst_delay >= 1:
            if bursts_now - 1 >= 0 and multiple >= 2:
                found = queries.multi_target(bursts_now - 1, False)
                target = found if found is not None else (t.reference if cfg.all_targets_hit else None)
        else:
            index = -1 if multiple < 2 else 0
        extra = queries.extra_target_count() if queries.has_buff_component() else 0
        nothing_landed = queries.hit_sink()(target, index, extra, index == -1)
        if cfg.load_first_hit and globals_.load_first_hit_reset_timer_after_attack:
            if nothing_landed and globals_.load_first_hit_keep_loaded_after_discard:
                t.attack_timer_ms = 0
                t.load_timer_ms = 0
            else:
                t.hit_in_progress = False
                t.hit_in_progress_without_reference = False
                t.burst_progress_ms = 0
                t.attack_timer_ms = 0
                t.load_timer_ms = cfg.load_time
                t.attack_resume_flag = False
                t.target_lost_timer_ms = 0
                t.resume_delay_ms = 0
                t.resume_delay_elapsed_ms = 0
        if multiple >= 2 and cfg.burst == 0:
            remembers = cfg.remembers_targets_at(t.attack_sequence_index)
            reached = []
            if remembers and target is not None:
                reached.append(target.id())
            unique = bool(cfg.unique_multiple_targets)
            remaining = list(queries.unique_multi_targets()) if unique else None
            last = multiple - 1
            i = 0
            while True:
                i += 1
                found = queries.multi_target(i - 1, remaining is not None)
                hit_target = found
                if found is None:
                    hit_target = t.reference if cfg.all_targets_hit else None
                if hit_target is not None:
                    queries.hit_sink()(hit_target, i, extra, i == last)
                    if remembers and hit_target.id() not in reached:
                        reached.append(hit_target.id())
                    if remaining:
                        k = next((k for k, v in enumerate(remaining) if v is hit_target), -1)
                        if k >= 0:
                            remaining[k] = remaining[-1]
                            remaining.pop()
                if i == last:
                    break
            if remembers:
                t.remembered_target_ids = reached

    @staticmethod
    def _tail(t, e, cfg, globals_, outcome, just_attacked):
        if t.burst_delay_timer_ms >= 1:
            next_ = t.burst_delay_timer_ms + TICK_MS
            t.burst_delay_timer_ms = next_ if next_ < cfg.burst_delay else 0
        if just_attacked and cfg.drops_reference_after_attack:
            clear_reference(t, e, outcome)
        if (globals_.clear_special_load_on_reference_loss and t.reference is None
                and t.movement_component_active and t.special_load_pending):
            t.special_load_pending = False
            t.special_load_timer_ms = 0


if _c_targeting_setup is not None:
    _c_targeting_setup(reference_validator_validate, _C_VALIDATOR_CLASSES, _SEQUENCE_ROWS,
                       _JUMP_HEIGHTS, SelectionChain, DEFAULT_FLAGS)
