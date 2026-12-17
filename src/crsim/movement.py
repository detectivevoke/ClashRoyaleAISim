# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/, the files
#   MovementState.java, MovementConfig.java, SpeedConfig.java, SpeedGlobals.java,
#   MovementGlobals.java, MovementQueries.java, MovementRequests.java, MovementOutcome.java,
#   NeighbourQuery.java, ContactRule.java, AlignedStaticCheck.java, SpeedBudget.java,
#   GridMove.java, GridMoveEntity.java, DirectionInitializer.java, SingleNodeRoute.java,
#   RoutePreparation.java, RouteRetention.java, RouteBeyondReference.java,
#   WaypointSelector.java, Displacement.java, AvoidanceHandler.java, PushPass.java,
#   RouteFollower.java, MovementChain.java, MovementVisit.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""One visit of an entity's movement component: route preparation, steering, pushing,
walking along the route, displacement and in-flight pushbacks.

Distances and offsets are integer game units (500 per routing cell), timers are
milliseconds advancing 50 per tick at 20 ticks per second, and the direction pair is a
vector scaled to length 256.
"""

from . import globals as G
from . import state as S
from .entity import has_flag, set_flag
from .fixedmath import (
    div, div_or_zero, guarded_distance, guarded_sum_of_squares, i32, isqrt, normalize,
)
from .route import Route
from .tilemap import CELL_UNITS

TICK_MS = 50
UNSET_POSITION = 0x7FFFFFFF
PUSHBACK_DECAY = 25
SUBSTEP = 250
MIN_SPEED = -249
BLEND_DECAY = 10
JUMP_SAMPLES = 32
MIN_ARC_HEIGHT = 16
MAX_STEP = 250
REACHED_THRESHOLD = 1000
PUSH_CLAMP_LENGTH = 150
PUSH_CLAMP_SQUARED = 22501
RIVER_NUDGE = 256
QUERY_RADIUS_CLAMP = 500
INITIAL_BLEND = 200
BLEND_STEP = 20
STATIC_RADIUS_CLAMP = 500
MAX_OVERLAP = 300
EDGE_SEPARATION = 256
QUERY_MARGIN = 20
BESIDE_BUILDING_SEARCH = 2000
BESIDE_BUILDING_GAP = 500
# Charge progress is expressed in thousandths of the row's ChargeRange: a step of the
# full range adds CHARGE_SCALE, and MovementState.CHARGE_COMPLETE is 10000.
CHARGE_SCALE = 1000


# ----------------------------------------------------------------------------------
# Configurations and working state
# ----------------------------------------------------------------------------------

class MovementConfig:
    """The card configuration columns the movement pass reads."""

    __slots__ = (
        "spawn_angle_shift", "spawn_max_angle", "spawn_attach_max_rotation", "spawn_radius",
        "flying_height", "fly_direct_paths", "charge_range", "on_start_charging_action",
        "attack_pushback_end_action", "jump_enabled", "jump_height", "dash_constant_time",
        "dash_immune_to_damage_time", "dash_landing_time",
        "stop_movement_after_ms", "wait_ms", "spawn_pathfind_speed", "ingame_pathfind_speed",
        "enters_water_while_spawn_pathfinding", "hovering", "row_columns",
    )

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values.get(name, False if name in (
                "fly_direct_paths", "jump_enabled", "enters_water_while_spawn_pathfinding",
                "hovering", "row_columns") else 0))

    def copy(self, **overrides):
        values = {name: getattr(self, name) for name in self.__slots__}
        values.update(overrides)
        return MovementConfig(**values)

    @staticmethod
    def for_ground_unit(stop_movement_after_ms=0, wait_ms=0):
        # The battle builds this config before it has the row's charge and dash columns
        # (battle.Unit reads only the jump and flight columns). The first movement visit
        # fills them from the shipped row through apply_row_columns(), then clears the
        # marker; a config built with explicit columns (for_row) never re-reads them.
        return MovementConfig(stop_movement_after_ms=stop_movement_after_ms, wait_ms=wait_ms,
                              row_columns=True)

    @classmethod
    def for_row(cls, data):
        """The movement columns of one characters-table row, ready to move.

        Ported from crforge core/src/main/java/org/crforge/core/battle/unit/
        CharacterEntity.java:671-679 and .../pathfinding/move/MovementConfig.java @
        1f4243c4aec474199ba83edc329b651686c350c6.
        """
        config = cls(stop_movement_after_ms=data.get("stop_movement_after_ms", 0) or 0,
                     wait_ms=data.get("wait_ms", 0) or 0)
        config.charge_range = data.get("charge_range", 0) or 0
        height = data.get("jump_height", 0) or 0
        config.jump_enabled = bool(data.get("jump_enabled")) and height > 0
        config.jump_height = height
        config.dash_constant_time = data.get("dash_constant_time", 0) or 0
        config.dash_immune_to_damage_time = data.get("dash_immune_to_damage_time", 0) or 0
        config.dash_landing_time = data.get("dash_landing_time", 0) or 0
        config.flying_height = data.get("flying_height", 0) or 0
        config.fly_direct_paths = bool(data.get("fly_direct_paths"))
        config.spawn_pathfind_speed = data.get("spawn_pathfind_speed", 0) or 0
        config.ingame_pathfind_speed = data.get("ingame_pathfind_speed", 0) or 0
        config.hovering = bool(data.get("hovering"))
        return config

    @staticmethod
    def for_parent(spawn_radius):
        return MovementConfig(spawn_radius=spawn_radius)

    @staticmethod
    def for_rider(spawn_angle_shift, spawn_max_angle, spawn_attach_max_rotation, flying_height):
        return MovementConfig(spawn_angle_shift=spawn_angle_shift,
                              spawn_max_angle=spawn_max_angle,
                              spawn_attach_max_rotation=spawn_attach_max_rotation,
                              flying_height=flying_height)

    def with_charge(self, range_):
        return self.copy(charge_range=range_)

    def with_jump(self, enabled, height):
        return self.copy(jump_enabled=enabled, jump_height=height)

    def with_flight(self, height, direct_paths):
        return self.copy(flying_height=height, fly_direct_paths=direct_paths)


class SpeedConfig:
    """The speed columns the budget reads."""

    __slots__ = ("speed", "jump_speed", "spawn_pathfind_speed", "ingame_pathfind_speed",
                 "charge_speed_multiplier", "ingame_pathfind_visible")

    def __init__(self, speed=0, jump_speed=0, spawn_pathfind_speed=0,
                 ingame_pathfind_speed=0, charge_speed_multiplier=100,
                 ingame_pathfind_visible=False):
        self.speed = speed
        self.jump_speed = jump_speed
        self.spawn_pathfind_speed = spawn_pathfind_speed
        self.ingame_pathfind_speed = ingame_pathfind_speed
        self.charge_speed_multiplier = charge_speed_multiplier
        self.ingame_pathfind_visible = ingame_pathfind_visible

    @staticmethod
    def for_ground_unit(speed):
        return SpeedConfig(speed=speed)

    @classmethod
    def for_row(cls, data, speed=None):
        """The speed columns of one characters-table row.

        ChargeSpeedMultiplier is the percent the budget applies once the charge is
        complete; JumpSpeed doubles as the dash speed, as crforge's SpeedBudget does.
        """
        return cls(speed=(data.get("speed", 0) or 0) if speed is None else speed,
                   jump_speed=data.get("jump_speed", 0) or 0,
                   spawn_pathfind_speed=data.get("spawn_pathfind_speed", 0) or 0,
                   ingame_pathfind_speed=data.get("ingame_pathfind_speed", 0) or 0,
                   charge_speed_multiplier=data.get("charge_speed_multiplier", 100) or 100,
                   ingame_pathfind_visible=bool(data.get("ingame_pathfind_visible")))


class SpeedGlobals:
    __slots__ = ("clone_distance_x", "clone_distance_y")

    def __init__(self, clone_distance_x=0, clone_distance_y=0):
        self.clone_distance_x = clone_distance_x
        self.clone_distance_y = clone_distance_y

    @staticmethod
    def standard():
        return SpeedGlobals()


class MovementGates:
    """The three yes-or-no questions the follower asks before turning, steering or pushing."""

    @staticmethod
    def facing_gate(entity, queries):
        if S.in_mask(entity.state, S.FACING_GATE_MASK):
            return 0
        if queries.has_targeting_component() and queries.dash_windup() > 0:
            return 0
        return 1 if entity.block_countdown_ms < 1 else 0

    @staticmethod
    def avoidance_gate(entity, queries):
        if entity.flags & entity.flag_bits.no_checkavoidance != 0:
            return 0
        if S.in_mask(entity.state, S.AVOIDANCE_GATE_MASK):
            return 0
        if queries.has_targeting_component():
            if queries.special_load_pending() != 0:
                return 0
            if queries.dash_windup() > 0:
                return 0
        return 1 if entity.block_countdown_ms < 1 else 0

    @staticmethod
    def push_gate(entity, config, queries):
        if queries.has_targeting_component() and queries.dash_windup() > 0:
            return 0
        if entity.flags & entity.flag_bits.no_checkcollisions != 0:
            return 0
        if entity.block_countdown_ms > 0:
            return 0
        state = entity.state
        if 0 <= state <= S.FOLLOWING_REMOVED_BUILDING:
            if S.in_mask(state, S.PUSH_GATE_MASK):
                return 0
            if state == S.INGAME_PATHFIND:
                return 1 if config.ingame_pathfind_visible else 0
        return 1


class MovementGlobals:
    """The match-wide settings the movement pass reads."""

    __slots__ = (
        "width", "touchdown_restricted_side_movement", "same_path_epsilon",
        "friendly_only_occlusions", "spawn_pathfind_reached_radius_from_speed",
        "pushback_end_drops_route", "reset_charge_during_pushback_when_movement_disabled",
    )

    def __init__(self, width, touchdown_restricted_side_movement=None, same_path_epsilon=None,
                 friendly_only_occlusions=None, spawn_pathfind_reached_radius_from_speed=None,
                 pushback_end_drops_route=False,
                 reset_charge_during_pushback_when_movement_disabled=False):
        self.width = width
        self.touchdown_restricted_side_movement = (
            G.LOGIC_TOUCHDOWN_RESTRICTED_SIDE_MOVEMENT
            if touchdown_restricted_side_movement is None else touchdown_restricted_side_movement)
        self.same_path_epsilon = (G.PATHFINDING_SAMEPATH_EPSILON if same_path_epsilon is None
                                  else same_path_epsilon)
        self.friendly_only_occlusions = (
            G.PATHFINDING_FRIENDLYONLY_OCCLUSIONS if friendly_only_occlusions is None
            else friendly_only_occlusions)
        self.spawn_pathfind_reached_radius_from_speed = (
            G.LOGIC_SPAWN_PATHFIND_REACHED_RADIUS_FROM_SPEED
            if spawn_pathfind_reached_radius_from_speed is None
            else spawn_pathfind_reached_radius_from_speed)
        self.pushback_end_drops_route = pushback_end_drops_route
        self.reset_charge_during_pushback_when_movement_disabled = (
            reset_charge_during_pushback_when_movement_disabled)

    @staticmethod
    def for_standard_arena(width):
        return MovementGlobals(width)


class MovementState:
    """Working state of one entity's movement component."""

    CHARGE_INACTIVE = -1
    CHARGE_COMPLETE = 10000
    DIRECTION_SCALE = 256

    __slots__ = (
        "target_x", "target_y", "pushback_budget", "block_countdown", "pushback_in_flight",
        "attack_pushback", "explicit_x", "explicit_y", "route", "route_leads_away",
        "charge_progress", "move_time_ms", "move_time_ms_copy", "avoidance_blend",
        "dash_stops_in_range", "waypoint_reached", "jump_total_distance", "dash_time_ms",
        "dash_immune_ms", "dash_immune_active", "dash_landed_pending", "dash_landing_x",
        "dash_landing_y",
        "jump_heights", "jump_absolute_heights", "push_x", "push_y", "push_count",
        "work_vector", "push_stuck", "push_unclamped", "route_dir_x", "route_dir_y",
    )

    def __init__(self):
        self.target_x = 0
        self.target_y = 0
        self.pushback_budget = 0
        self.block_countdown = 0
        self.pushback_in_flight = 0
        self.attack_pushback = 0
        self.explicit_x = -1
        self.explicit_y = -1
        self.route = Route()
        self.route_leads_away = 0
        self.charge_progress = MovementState.CHARGE_INACTIVE
        self.move_time_ms = 0
        self.move_time_ms_copy = 0
        self.avoidance_blend = 0
        self.dash_stops_in_range = 1
        self.waypoint_reached = 0
        self.jump_total_distance = 0
        self.dash_time_ms = 0
        self.dash_immune_ms = 0
        self.dash_immune_active = False
        self.dash_landed_pending = False
        self.dash_landing_x = 0
        self.dash_landing_y = 0
        self.jump_heights = []
        self.jump_absolute_heights = []
        self.push_x = 0
        self.push_y = 0
        self.push_count = 0
        self.work_vector = [0, 0]
        self.push_stuck = 0
        self.push_unclamped = 0
        self.route_dir_x = 0
        self.route_dir_y = 0

    @staticmethod
    def for_side(side, x, y):
        state_ = MovementState()
        state_.target_x = x
        state_.target_y = y
        state_.route_dir_y = MovementState.DIRECTION_SCALE if side == 0 else -MovementState.DIRECTION_SCALE
        return state_

    def set_work_vector(self, x, y):
        self.work_vector[0] = x
        self.work_vector[1] = y

    def clear_push(self):
        self.push_x = 0
        self.push_y = 0
        self.push_count = 0
        self.push_stuck = 0
        self.push_unclamped = 0


class ReferencePoint:
    """The position an entity is heading for, or None when it has no reference."""

    __slots__ = ("x", "y")

    def __init__(self, x, y):
        self.x = x
        self.y = y


class MovementOutcome:
    def __init__(self, x, y, reached):
        self.x = x
        self.y = y
        self.reached = reached


class MovementRequests:
    """Where the chain hands its state requests, charge completion and dash landing."""

    def request_state(self, state_):
        pass

    def dash_landed(self):
        pass

    def charge_completed(self):
        pass


class NeighbourQuery:
    """The neighbour lists the push pass, avoidance handler and aligned static check use."""

    def __init__(self, near_fn, release_fn=lambda found: None):
        self._near = near_fn
        self._release = release_fn

    @staticmethod
    def fixed(others):
        return NeighbourQuery(lambda x, y, radius: list(others))

    def near(self, x, y, radius):
        return self._near(x, y, radius)

    def release(self, found):
        self._release(found)


# ----------------------------------------------------------------------------------
# Contact, static alignment and speed
# ----------------------------------------------------------------------------------

def beside_another_building(entity, entities):
    """Whether a building of the characters table stands beside another building.

    Ported from crforge core/src/main/java/org/crforge/core/battle/unit/
    CharacterSpawns.java:1045-1077 (``besideAnotherBuilding``) @
    1f4243c4aec474199ba83edc329b651686c350c6. The nearest building other than
    itself - a crown tower or another building, in the live list's order - is
    taken when its squared distance is below the best so far and below its own
    radius plus 2000; the building is beside it when their distance, less both
    collision radii, is below 500. ContactRule.collides then answers 0 for it.
    """
    if not (entity.building or entity.crown_tower):
        return False
    x = entity.x
    y = entity.y
    nearest = None
    best = 0x7FFFFFFF
    for other in entities:
        if other is entity or not (other.building or other.crown_tower):
            continue
        dx = x - other.x
        dy = y - other.y
        # Squared in 32 bits as the reference search takes it; the reach is
        # compared without a sign.
        squared = i32(dx * dx + dy * dy)
        if squared >= best:
            continue
        reach = i32(other.collision_radius + BESIDE_BUILDING_SEARCH)
        if (squared & 0xFFFFFFFF) < (i32(reach * reach) & 0xFFFFFFFF):
            best = squared
            nearest = other
    if nearest is None:
        return False
    distance = guarded_distance(x - nearest.x, y - nearest.y)
    return (distance - entity.collision_radius - nearest.collision_radius
            < BESIDE_BUILDING_GAP)


def collides(entity, entities=None):
    if (entity.flags & entity.flag_bits.no_checkcollisions != 0) or entity.attached:
        return 0
    state_ = entity.state
    if (state_ <= S.FOLLOWING_REMOVED
            and (1 << state_) & ((1 << S.DASHING) | (1 << S.JUMPING)
                                  | (1 << S.FOLLOWING_REMOVED))):
        return 0
    if state_ == S.DEPLOYING and entity.clone:
        return 0
    if entity.beside_another_building:
        return 0
    if entities is not None and beside_another_building(entity, entities):
        return 0
    return 1


def collides_in_any_state(entity, entities=None):
    if (entity.flags & entity.flag_bits.no_checkcollisions != 0) or entity.attached:
        return 0
    if entity.beside_another_building:
        return 0
    return 0 if entities is not None and beside_another_building(entity, entities) else 1


def avoidable(entity, entities=None):
    if entity.state in (S.FOLLOWING_REMOVED, S.FOLLOWING_REMOVED_BUILDING):
        return 0
    if entity.flags & entity.flag_bits.no_checkavoidance != 0:
        return 0
    return collides(entity, entities)


class ContactRule:
    collides = staticmethod(collides)
    collides_in_any_state = staticmethod(collides_in_any_state)
    avoidable = staticmethod(avoidable)


class AlignedStaticCheck:
    QUERY_RADIUS = 1000

    @staticmethod
    def answer(owner, listed):
        owner_height = owner.z_total
        matches = 0
        for other in listed:
            if other is owner:
                continue
            if (owner_height > 0) == (other.z_total < 1):
                continue
            if other.movement_component:
                continue
            if other.x == owner.x or other.y == owner.y:
                if matches > 0:
                    return 1
                matches += 1
        return 0


def speed_modifier(percents, base):
    """Applies the largest boost and the largest slow to a base speed."""
    boost = 100
    slow = 0
    for percent in percents:
        if percent >= 1:
            boost = max(percent, boost)
        elif percent < 0:
            slow = max(slow, -percent)
    remaining = max(min(100 - slow, 100), 0)
    return div_or_zero(div_or_zero(boost * base, 100) * remaining, 100)


class SpeedBudget:
    """How many game units an entity may move during one visit."""

    @staticmethod
    def speed_budget(entity, config, globals_, queries):
        if entity.flags & (entity.flag_bits.no_move | entity.flag_bits.no_move_allow_attract) != 0:
            return 0
        if queries.targeting_present():
            if queries.has_targeting_component() and queries.dash_windup() > 0:
                return 0
            if queries.has_targeting_component() and queries.resume_delay_ms() > 0:
                return 0
        if entity.block_countdown_ms > 0:
            return 0
        state_ = entity.state
        if S.in_mask(state_, S.SPEED_ZERO_STATES):
            return 0
        if state_ == S.DASHING or state_ == S.JUMPING:
            return config.jump_speed
        if state_ == S.SPAWN_PATHFIND:
            return config.spawn_pathfind_speed
        if state_ == S.INGAME_PATHFIND:
            return config.ingame_pathfind_speed
        if state_ == S.CLONE_SETUP:
            x = div_or_zero(globals_.clone_distance_x * 250, 500)
            y = div_or_zero(globals_.clone_distance_y * 250, 500)
            return max(x, y)
        if queries.has_targeting_component() and queries.special_load_pending() != 0:
            return 0
        speed = speed_modifier(queries.modifier_percents(), config.speed)
        if (not queries.has_movement_component()
                or queries.charge_progress() < MovementState.CHARGE_COMPLETE):
            return speed
        return div_or_zero(config.charge_speed_multiplier * speed, 100)


# ----------------------------------------------------------------------------------
# Charge, dash and the row columns the battle does not hand the movement pass
# ----------------------------------------------------------------------------------

def set_flag_now(entity, name, on=True):
    """Sets or clears a game tag on the entity's live flags as well as its pending ones.

    The battle only clears pending DASHING each tick and never folds pending flags into
    live flags, so a flag this port raises for its own state machine (DASHING, CHARGING,
    a game tag) has to be written live to be seen by has_flag().
    """
    bit = getattr(entity.flag_bits, name.lower(), 0)
    if on:
        entity.flags |= bit
    else:
        entity.flags &= ~bit
    set_flag(entity, name, on)


def reset_charge(component, owner, config, queries, chain=None):
    """Drops a charge to zero (or to inactive) and clears the strike-now byte.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    ChargeBookkeeping.java (``resetCharge``) and GridStateSetter.java (``resetCharge``)
    @ 1f4243c4aec474199ba83edc329b651686c350c6. A row with a charge range, or whose
    modifiers give one, restarts at 0; any other row holds no charge at all.
    """
    range_ = config.charge_range
    if range_ == 0:
        if chain is not None:
            chain.mark("modifier_component")
        if queries.has_modifier_component():
            range_ = queries.charge_range_from_modifiers()
    component.charge_progress = 0 if range_ != 0 else MovementState.CHARGE_INACTIVE
    if chain is not None:
        chain.mark("movement_byte")
    if queries.targeting_present():
        queries.set_charge_strike(False)
    set_flag_now(owner, "CHARGING", False)


def charge_post_move(component, owner, config, queries, chain, step, attack_flag):
    """Grows a charge over the distance a moving step actually covered.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    ChargeBookkeeping.java (``postMove``) @
    1f4243c4aec474199ba83edc329b651686c350c6. The step counts, not the distance: a
    moving step of at least one unit adds ``step * 1000 / charge_range``. At 10000 the
    charge is complete, the row's OnStartCharging action runs and the charging flag is
    raised; the next moving step sets the targeting component's strike-now byte. A step
    of zero resets the charge, except an attack pushback, a jump and clone setup, which
    leave it as it was.
    """
    if step >= 1 and owner.state == S.MOVING:
        if component.charge_progress > MovementState.CHARGE_COMPLETE - 1:
            chain.mark("targeting_lookup")
            if queries.targeting_lookup():
                chain.mark("targeting_lookup")
                queries.set_charge_strike(True)
        else:
            range_ = config.charge_range
            if range_ == 0:
                chain.mark("modifier_component")
                range_ = queries.charge_range_from_modifiers() if queries.has_modifier_component() else 0
            if range_ != 0:
                component.charge_progress += div_or_zero(max(step, 0) * CHARGE_SCALE, range_)
            else:
                chain.mark("modifier_component")
                component.charge_progress = MovementState.CHARGE_INACTIVE
                if queries.targeting_present():
                    queries.set_charge_strike(False)
            if component.charge_progress >= MovementState.CHARGE_COMPLETE:
                chain.start_charging()
    elif (attack_flag & 1) != 0 or owner.state in (S.JUMPING, S.CLONE_SETUP):
        pass
    else:
        reset_charge(component, owner, config, queries, chain)
    if component.charge_progress >= MovementState.CHARGE_COMPLETE:
        set_flag_now(owner, "CHARGING", True)


def enter_dash(component, owner, config, queries=None):
    """Applies the dashing state's entry: flag, charge reset, timer and immunity.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/
    GridStateSetter.java (``enterDash``, lines 751-766) @
    1f4243c4aec474199ba83edc329b651686c350c6.
    """
    set_flag_now(owner, "DASHING", True)
    if queries is not None and hasattr(queries, "has_modifier_component"):
        reset_charge(component, owner, config, queries)
    else:
        component.charge_progress = (0 if config.charge_range
                                     else MovementState.CHARGE_INACTIVE)
        set_flag_now(owner, "CHARGING", False)
    component.dash_time_ms = config.dash_constant_time
    component.block_countdown = 0
    immune = config.dash_immune_to_damage_time
    unit = getattr(queries, "unit", None) if queries is not None else None
    if unit is not None:
        # The targeting config carries the row's immunity/landing columns too; a dash
        # that starts before the unit's first movement visit (GoldenKnight) only has
        # them there.
        immune = max(immune, getattr(unit.target.config, "dash_immune_to_damage_time", 0) or 0)
    component.dash_immune_ms = immune
    component.dash_immune_active = immune >= 1
    # The immunity is the damage side's untouchable test (entity.untouchable,
    # CharacterEntity.java:3228-3234), not the UNTARGETABLE tag: an ordinary
    # attacker keeps a dasher as its reference, only damage and an
    # attack-sequence attacker (BattleValidatorQueries.attackSequenceRejects)
    # pass it by.
    owner.dash_immune_to_damage_time = immune
    owner.dash_immunity_remaining_ms = immune


def dash_reset(unit):
    """The dash's end for a unit whose dashes chain.

    Ported from crforge core/src/main/java/org/crforge/core/battle/unit/
    CharacterEntity.java (``dashReset``, lines 4352-4362) @
    1f4243c4aec474199ba83edc329b651686c350c6, which the setter's DashExit.end
    runs as a dash_count row leaves the dashing state (:705-718): the chain's
    count and first vector cleared and, for a dash_count row, the hit list
    emptied and the reference given up through the setter.
    """
    if unit is None or getattr(unit, "target", None) is None:
        return
    t = unit.target
    if t.config.dash_count < 1:
        return
    t.dash_chain_count = 0
    t.dash_first_x = 0
    t.dash_first_y = 0
    del t.hit_target_ids[:]
    from .targeting import reference_setter_set
    selection = getattr(unit, "selection", None)
    reference_setter_set(t, None, False, False, False, selection,
                         getattr(selection, "outcome", None))


def _row_of(unit):
    from .targeting import shipped_row
    return shipped_row(getattr(unit, "row", None) or unit.entity.name) or {}


def chained_dash_start(unit, x, y, radius):
    """A dash's start for a unit whose dashes chain.

    Ported from crforge CharacterEntity.chainedDashStart (CharacterEntity.java:
    4315-4345 @ 1f4243c4aec474199ba83edc329b651686c350c6): unless the unit may not
    dash, the chain's count goes up, its reference joins the hit list and the first
    dash's vector is kept; then the dash starts toward the point, stopping short of it
    by the radius and in reach of the reference.
    """
    owner = unit.entity
    if owner.flags & owner.flag_bits.no_dash != 0:
        return
    t = unit.target
    reference = t.reference
    if t.config.dash_count >= 1:
        t.dash_chain_count += 1
        if reference is not None:
            t.hit_target_ids.append(reference.id())
        if (t.dash_first_x | t.dash_first_y) == 0:
            t.dash_first_x = x - owner.x
            t.dash_first_y = y - owner.y
    grid = unit.battle.grid
    DashStart.start(owner, unit.movement, unit.movement_config, x, y, radius, 1,
                    grid.width, grid.height, unit.movement_queries)


def dash_onto(unit, target):
    """The unit's dash onto a target view, as a dashing attack chain begins it.

    Ported from crforge CharacterEntity.dashOnto (CharacterEntity.java:4293-4307):
    the movement switched on, the dash ended (its chain reset), the target taken as
    the reference through the setter's re-check, and the chained dash started at the
    target's point, stopping short of it by the target's collision radius.
    """
    from .targeting import reference_setter_set
    unit.entity.movement_active = True
    unit.target.movement_component_active = True
    dash_reset(unit)
    selection = unit.selection
    reference_setter_set(unit.target, target, False, False, False, selection,
                         selection.outcome)
    chained_dash_start(unit, target.x(), target.y(), target.radius())


def chain_dash(unit):
    """A chain's next dash, as the unit leaves the dashing state for the moving state.

    Ported from crforge CharacterEntity.chainDash (CharacterEntity.java:4376-4434):
    the chain ends once its count reaches the row's DashCount; otherwise the nearest
    object around the landing point (within DashSecondaryRange, else DashMaxRange)
    other than the current reference that the validator takes - and the validator
    refuses every target the chain has hit (ReferenceValidator.java:78-82) - becomes
    the reference and the next dash starts at its point. Beyond the back-dash radius
    a candidate must lie ahead along the side's direction once a first dash is made.
    A crown tower as the current reference stops the chain.

    Returns True when a next dash started.
    """
    from .targeting import MODE_TAKE, reference_setter_set
    t = unit.target
    cfg = t.config
    count = t.dash_chain_count
    if count < 1 or count >= cfg.dash_count:
        return False
    data = _row_of(unit)
    owner = unit.entity
    x = owner.x
    y = owner.y
    secondary = data.get("dash_secondary_range", 0) or 0
    radius = secondary if secondary > 0 else (data.get("dash_max_range", 0) or 0)
    back = data.get("back_dash_radius", 0) or 0
    back_squared = back * back
    reference = t.reference
    selection = unit.selection
    best = None
    best_squared = None
    for other in selection.candidates(x, y, radius):
        if other is reference:
            continue
        if not selection.validate(other, MODE_TAKE):
            continue
        squared = (x - other.x()) ** 2 + (y - other.y()) ** 2
        if best_squared is not None and squared > best_squared:
            continue
        if squared > back_squared:
            # Only forward, and the chain stops at a crown tower (CharacterEntity.java:4263-4266
            # @ 1f4243c4aec474199ba83edc329b651686c350c6).
            dy = other.y() - y
            if (t.dash_first_x | t.dash_first_y) != 0:
                sign = 1 if (owner.side & 1) == 0 else -1
                if sign * dy < 0:
                    continue
        best = other
        best_squared = squared
    if best is None or (reference is not None and reference.crown_tower()):
        return False
    reference_setter_set(t, best, False, False, False, selection, selection.outcome)
    chained_dash_start(unit, best.x(), best.y(), 0)
    return True


def start_dashing_attack_chain(unit):
    """Starts a dash chain on the nearest enemy the unit may take (Golden Knight's ability).

    crforge DashingAttackChainRun.start picks the first ranked object the targeting
    would take and dashes onto it; the setter's DashExit (chain_dash) carries the
    chain on from each landing until DashCount dashes are made. The ranking here is
    the nearest candidate within the chain's range (DashSecondaryRange, else
    DashMaxRange), the same measure chain_dash ranks by. Returns True when a dash
    started; with nothing to take nothing happens.
    """
    from .targeting import MODE_TAKE
    data = _row_of(unit)
    t = unit.target
    if t.config.dash_count < 1:
        ensure_chain_columns(unit, data)
    if t.config.dash_count < 1:
        return False
    owner = unit.entity
    secondary = data.get("dash_secondary_range", 0) or 0
    radius = secondary if secondary > 0 else (data.get("dash_max_range", 0) or 0)
    selection = unit.selection
    best = None
    best_squared = None
    for other in selection.candidates(owner.x, owner.y, radius):
        if not selection.validate(other, MODE_TAKE):
            continue
        squared = (owner.x - other.x()) ** 2 + (owner.y - other.y()) ** 2
        if squared > radius * radius:
            continue
        if best_squared is None or squared < best_squared:
            best = other
            best_squared = squared
    if best is None:
        return False
    dash_onto(unit, best)
    return True


def ensure_chain_columns(unit, data):
    """Copies a chain row's dash columns onto the targeting config if not loaded yet."""
    cfg = unit.target.config
    cfg.dash_count = data.get("dash_count", 0) or 0
    cfg.dash_landing_time = data.get("dash_landing_time", 0) or 0
    cfg.dash_immune_to_damage_time = data.get("dash_immune_to_damage_time", 0) or 0


def cancel_dash(component, owner, queries=None, chain=None):
    """Ends a dash early, as a stun or a dead reference does."""
    component.route = Route()
    component.route_leads_away = 0
    component.dash_time_ms = 0
    component.dash_landed_pending = False
    set_flag_now(owner, "DASHING", False)
    dash_reset(getattr(queries, "unit", None))
    if queries is not None:
        if chain is not None:
            chain.request_state("cancel_dash", S.MOVING)
        else:
            owner.state = S.MOVING


class DashStart:
    """Puts an entity into a dash toward a point.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    DashStart.java @ 1f4243c4aec474199ba83edc329b651686c350c6: the point is pulled
    back toward the entity until the collision radius plus the given radius separate
    them, the route becomes that point's single cell, the entity faces it and asks for
    the dashing state.
    """

    @staticmethod
    def start(owner, movement, config, x, y, radius, stops_in_range, width, height,
              queries=None):
        if owner.flags & owner.flag_bits.no_dash != 0:
            return
        if movement is not None:
            back = [owner.x - x, owner.y - y]
            reach = owner.collision_radius + radius
            if guarded_distance(back[0], back[1]) > reach:
                normalize(back, reach)
            target_x = min(max(back[0] + x, 0), width * CELL_UNITS - 1)
            target_y = min(max(back[1] + y, 0), height * CELL_UNITS - 1)
            single_node_route(movement, owner, config, target_x, target_y,
                              stops_in_range & 1, width, height)
        if owner.x != x and owner.y != y:
            facing = [x - owner.x, y - owner.y]
            normalize(facing, MovementState.DIRECTION_SCALE)
            owner.dir_x = facing[0]
            owner.dir_y = facing[1]
        owner.state = S.DASHING
        enter_dash(movement, owner, config, queries)


class RowDasher:
    """The published dash range check and start of one battle unit."""

    def __init__(self, unit):
        self.unit = unit

    def in_dash_range(self, reference):
        from .targeting import AttackRange, DASH_HIT_EXTENSION, RangeTest
        cfg = self.unit.target.config
        # crforge CharacterEntity.dasher.inDashRange (:555-572 @
        # 1f4243c4aec474199ba83edc329b651686c350c6): a pulling buff (Tornado) answers
        # no before the running wind-up's yes, and a speed slowed below 1 answers no
        # before the range test.
        if self._pulled():
            return False
        if self.unit.target.dash_windup_ms > 0:
            return True
        if self._speed_below_one():
            return False
        if self.unit.entity.state == S.DASHING or self.unit.movement.block_countdown > 0:
            return False
        reach = cfg.dash_max_range
        minimum = self.unit.entity.collision_radius + cfg.dash_min_range
        if reach < 1:
            # A dash row that publishes no range (GoldenKnight, SuperHogRider_Terry)
            # starts at the ordinary attack range; crforge's action chain drives those
            # rows, which this engine has no action system for.
            reach = AttackRange.attack_range(self.unit.target) + DASH_HIT_EXTENSION
            minimum = cfg.dash_min_range
        return RangeTest.range_test(reference, self.unit.entity.x, self.unit.entity.y,
                                    reach, minimum, False)

    def _pulled(self):
        # BuffComponent.pulls: a buff that attracts. The port keeps a Tornado as a
        # zone rather than a buff on its victims, so a victim inside a pulling
        # zone is the carrier.
        battle = getattr(self.unit, "battle", None)
        if battle is None:
            return False
        for zone in getattr(battle, "zones", ()):
            if getattr(zone, "pulls", False) and self.unit in battle._zone_targets(zone):
                return True
        return False

    def _speed_below_one(self):
        # SpeedBudget.speedModifier(speedPercents, data.speed()) < 1: a freeze or
        # stun (-100) or a slow that rounds the speed to 0.
        unit = self.unit
        battle = getattr(unit, "battle", None)
        if battle is not None and getattr(unit, "stun_until_ms", 0) > battle.time_ms:
            return True
        speed = unit.speed_config.speed
        multiplier = unit.status_multiplier() if hasattr(unit, "status_multiplier") else 1.0
        if multiplier != 1.0:
            speed = speed * int(round(multiplier * 100)) // 100
        return speed < 1

    def start_dash(self, x, y, radius):
        unit = self.unit
        grid = unit.battle.grid
        DashStart.start(unit.entity, unit.movement, unit.movement_config, x, y, radius, 1,
                        grid.width, grid.height, unit.movement_queries)


def _scaled_row_damage(unit, data, base_key):
    if not base_key:
        return unit.damage
    from .battle import _rarity, _stat
    return _stat(data.get(base_key, 0) or 0, unit.level, _rarity(unit.row), 1)


def _install_charge_queries(unit, data):
    """Gives the unit's hit queries the charge answers combat.py asks for.

    battle.UnitHitQueries inherits HitQueries' neutral answers (no charge, base damage,
    no reset), so a completed charge would still pay its ordinary hit. The two battle
    files are out of this change's ownership; installing the three answers on the one
    unit keeps the charge state machine in movement/targeting without touching them.
    """
    hit = getattr(unit, "hit_queries", None)
    if hit is None:
        return

    def charge_progress():
        return unit.movement.charge_progress

    def charged_damage():
        return _scaled_row_damage(unit, data, "damage_special")

    def reset_charge_query():
        reset_charge(unit.movement, unit.entity, unit.movement_config,
                     unit.movement_queries)

    hit.charge_progress = charge_progress
    hit.charged_damage = charged_damage
    hit.reset_charge = reset_charge_query


def apply_row_columns(component, owner, config, queries):
    """Fills the charge and dash columns from the entity's shipped row once.

    The battle constructs MovementConfig.for_ground_unit() and TargetingConfig.for_unit()
    without the row's ChargeRange, ChargeSpeedMultiplier or Dash* columns. Rather than
    leave them inert, the first movement visit reads them from card_data_all.CARDS under
    the entity's card name and applies them here. A config built from explicit columns
    (MovementConfig.for_row) carries row_columns False and is left alone.
    """
    config.row_columns = False
    unit = getattr(queries, "unit", None)
    try:
        from .card_data_all import CARDS
    except ImportError:
        return
    # Read the body's own character row first: entity.name is the card, and a
    # rider card's row (RamRider) publishes no movement columns at all, so the
    # Ram lost its JumpEnabled and ChargeRange and walked the bridge
    # (real game: the Ram Rider jumps the river, test_real_engagements_2.RiverTest).
    row = getattr(unit, "row", None) if unit is not None else None
    data = (CARDS.get(row) if row else None) or CARDS.get(owner.name)
    if not data:
        return

    # The row's JumpEnabled is its own column. battle.Unit reads the curated
    # card_data.CARDS first, and that table's HogRider has the height but no flag, so
    # the full shipped row restores the jump (MegaKnight and SuperHogRider_Terry stay
    # false, the reference rows that publish their flag false).
    # CharacterEntity.java:676-677: the movement config carries the row's
    # SpawnPathfindSpeed and IngamePathfindSpeed; Displacement reads them as the
    # reached threshold of the two pathfinding states (Displacement.java:220-227).
    config.spawn_pathfind_speed = data.get("spawn_pathfind_speed", 0) or 0
    config.ingame_pathfind_speed = data.get("ingame_pathfind_speed", 0) or 0
    jump_height = data.get("jump_height", 0) or 0
    config.jump_height = jump_height
    config.jump_enabled = bool(data.get("jump_enabled")) and jump_height > 0
    if unit is not None:
        # crforge CharacterEntity.targetingConfig (CharacterEntity.java:2329 @
        # 1f4243c4aec474199ba83edc329b651686c350c6) builds every character's
        # targeting config with .jumpHeight(data.jumpHeight()): the reference
        # setter's jumping-dash guards read it (ReferenceSetter.java:114-116).
        unit.target.config.jump_height = jump_height

    charge_range = data.get("charge_range", 0) or 0
    config.charge_range = charge_range
    if charge_range:
        if component.charge_progress == MovementState.CHARGE_INACTIVE:
            component.charge_progress = 0
        if unit is not None:
            unit.speed_config.charge_speed_multiplier = (
                data.get("charge_speed_multiplier", 100) or 100)
            _install_charge_queries(unit, data)

            def set_charge_strike(value, _unit=unit):
                _unit.target.charge_strike = bool(value)

            def charge_progress(_unit=unit):
                return _unit.movement.charge_progress

            unit.movement_queries.set_charge_strike = set_charge_strike
            # SpeedBudget asks the movement queries for the progress; battle.Unit's
            # UnitMovementQueries inherits the -1 default, so without this the charge
            # speed multiplier never applies.
            unit.movement_queries.charge_progress = charge_progress

    dash_damage = data.get("dash_damage", 0) or 0
    dash_cooldown = data.get("dash_cooldown", 0) or 0
    dash_count = data.get("dash_count", 0) or 0
    if dash_damage < 1 and dash_cooldown < 1 and dash_count < 1:
        return

    config.dash_constant_time = data.get("dash_constant_time", 0) or 0
    config.dash_immune_to_damage_time = data.get("dash_immune_to_damage_time", 0) or 0
    config.dash_landing_time = data.get("dash_landing_time", 0) or 0
    if unit is None:
        return
    cfg = unit.target.config
    cfg.dash_cooldown = dash_cooldown
    cfg.dash_min_range = data.get("dash_min_range", 0) or 0
    cfg.dash_max_range = data.get("dash_max_range", 0) or 0
    cfg.dash_distance = data.get("dash_distance", 0) or 0
    cfg.dash_landing_time = data.get("dash_landing_time", 0) or 0
    cfg.dash_count = dash_count
    cfg.dashing_pushback = data.get("dashing_pushback", 0) or 0
    cfg.dash_immune_to_damage_time = data.get("dash_immune_to_damage_time", 0) or 0
    cfg.dash_stops_at_contact = bool(data.get("dash_stops_at_contact"))
    if "keep_charging_after_attack" in data:
        cfg.keep_charging_after_attack = bool(data.get("keep_charging_after_attack"))
    if dash_cooldown > 0:
        # crforge CharacterEntity.java:790-791 gives a unit its dasher only when
        # its row has a DashCooldown. A dash row without one (GoldenKnight,
        # SuperHogRider_Terry) dashes only through its action (the Golden Knight's
        # Dashing Dash ability, start_dashing_attack_chain); its ordinary attack is
        # a plain hit. Real game: the Golden Knight's normal attack does not dash.
        unit.selection.set_dasher(RowDasher(unit))


# ----------------------------------------------------------------------------------
# Grid move and route helpers
# ----------------------------------------------------------------------------------

def grid_move(grid, position, dx, dy, entity=None, flag=0):
    """Applies an offset and clamps it at cell edges the entity may not cross."""
    width = grid.width
    height = grid.height
    x = position[0]
    y = position[1]
    cell_x = div_or_zero(x, CELL_UNITS)
    cell_y = div_or_zero(y, CELL_UNITS)
    offset_x = x - cell_x * CELL_UNITS
    offset_y = y - cell_y * CELL_UNITS
    position[0] = x + dx
    position[1] = y + dy

    water_applies = flag & 1
    if entity is not None and entity.type == 5 and (flag & 1) == 0:
        water_applies = 1 if entity.state == S.DEPLOYING and not entity.air else 0

    def tiles_block(col, row):
        if (entity is not None and entity.type == 5
                and entity.state == S.SPAWN_PATHFIND):
            if entity.water_permission or water_applies == 0:
                return False
            return (grid.water(col, row) & 1) != 0
        return water_applies != 0 and (grid.water(col, row) & 1) != 0

    if dx > 0 and offset_x + dx >= CELL_UNITS:
        next_x = cell_x + 1
        if (next_x < 0 or cell_y < 0 or width <= next_x or height <= cell_y
                or tiles_block(next_x, cell_y)):
            position[0] = cell_x * CELL_UNITS + CELL_UNITS - 1
    elif dx < 0 and offset_x + dx < 0:
        next_x = cell_x - 1
        if (next_x < 0 or cell_y < 0 or width < cell_x or height <= cell_y
                or tiles_block(next_x, cell_y)):
            position[0] = cell_x * CELL_UNITS

    if dy > 0 and offset_y + dy >= CELL_UNITS:
        next_y = cell_y + 1
        if (next_y < 0 or cell_x < 0 or width <= cell_x or height <= next_y
                or tiles_block(cell_x, next_y)):
            position[1] = cell_y * CELL_UNITS + CELL_UNITS - 1
    elif dy < 0 and offset_y + dy < 0:
        next_y = cell_y - 1
        if (next_y < 0 or cell_x < 0 or width <= cell_x or height < cell_y
                or tiles_block(cell_x, next_y)):
            position[1] = cell_y * CELL_UNITS


def direction_init(component, owner, width):
    """Recomputes the route direction pair from the route's next waypoint."""
    route = component.route
    if route.size() < 1:
        component.route_dir_x = 0
        component.route_dir_y = 0
        return
    node = route.last()
    row = div(node, width)
    col = node - row * width
    vector = [col * CELL_UNITS + CELL_UNITS // 2 - owner.x,
              row * CELL_UNITS + CELL_UNITS // 2 - owner.y]
    normalize(vector, MovementState.DIRECTION_SCALE)
    component.route_dir_x = vector[0]
    component.route_dir_y = vector[1]


def route_retention_affects(current, previous, saved, found):
    """Whether an overlay change makes the freshly searched route replace the saved one.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    RouteRetention.java:49-77 @ 1f4243c4aec474199ba83edc329b651686c350c6. Only
    two changes touch a route: a cell the old route crosses was free and is now
    occupied, or a cell the new route uses was occupied and is now free. An empty
    route on either side always replaces, so a failed search drops the held route.
    Node ids outside either overlay are ignored rather than treated as a change.
    """
    if saved.is_empty() or found.is_empty():
        return True
    for node in saved.to_array():
        if node < 0 or node >= len(previous) or node >= len(current):
            continue
        if previous[node] != 0:
            continue
        if current[node] > 0:
            return True
    for node in found.to_array():
        if node < 0 or node >= len(previous) or node >= len(current):
            continue
        if previous[node] < 1 or current[node] != 0:
            continue
        return True
    return False


def single_node_route(component, owner, config, x, y, stops_in_range, width, height):
    """Replaces the route with the single cell of a point."""
    def clamped_cell(coordinate, size):
        cell = (coordinate & 0xFFFFFFFF) // CELL_UNITS
        cell = min(cell, size - 1)
        return cell if coordinate > CELL_UNITS - 1 else 0

    column = clamped_cell(x, width)
    row = clamped_cell(y, height)
    component.route = Route.of(row * width + column)
    direction_init(component, owner, width)
    component.dash_stops_in_range = 0 if config.jump_height != 0 else (stops_in_range & 1)


def cross_water_by_jumping(component, owner, config, globals_, grid, chain):
    """Jumps the contiguous run of water at the head of the route.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    RouteFollower.java:265-306 @ 1f4243c4aec474199ba83edc329b651686c350c6: when the
    route's next node is water the unit jumps to the first node below the run that is
    not, or to the route's goal (index 0) when water runs to the end. The reference has
    no distance-to-bank guard and no refusal of a route that ends in water.
    """
    route = component.route
    count = route.size()
    if count < 2:
        return
    width = globals_.width

    def is_water(node):
        return (grid.water(node % width, node // width) & 1) != 0

    if not is_water(route.get(count - 1)):
        return
    index = count - 2
    while index > 0 and is_water(route.get(index)):
        index -= 1
    node = route.get(index)
    target_x = (node % width) * CELL_UNITS + CELL_UNITS // 2
    target_y = (node // width) * CELL_UNITS + CELL_UNITS // 2
    chain.mark("set_jump_target")
    single_node_route(component, owner, config, target_x, target_y, 1,
                      grid.width, grid.height)
    squared = guarded_sum_of_squares(target_x - owner.x, target_y - owner.y)
    component.jump_total_distance = 65535 if squared == 0x7FFFFFFF else isqrt(squared)
    chain.request_state("set_state_jumping", S.JUMPING)


def prepare_route(component, owner, grid, globals_, reference, queries, chain):
    """Chooses a destination and stores a route to it on the movement component."""
    width = grid.width
    if component.explicit_x >= 0 and component.explicit_y >= 0:
        goal_col = component.explicit_x // CELL_UNITS
        goal_row = component.explicit_y // CELL_UNITS
    elif reference is not None:
        chain.mark("endpoint")
        packed = queries.endpoint(reference.x // CELL_UNITS, reference.y // CELL_UNITS,
                                  queries.attack_range())
        if packed < 0:
            goal_col = reference.x
            goal_row = reference.y
        else:
            goal_col = packed >> 16
            goal_row = packed & 0xFFFF
    else:
        chain.mark("game_mode_goal")
        packed = queries.game_mode_goal()
        if packed < 0:
            return
        goal_col = packed >> 16
        goal_row = packed & 0xFFFF

    if globals_.friendly_only_occlusions:
        chain.mark("owner_side")
        side = queries.owner_side()
        overlay_changed = side >= 0 and side <= 1 and bool(grid.change_flags[side])
    else:
        overlay_changed = bool(grid.change_flags[0]) or bool(grid.change_flags[1])
    chain.mark("ground")
    ground = queries.ground() & 1

    route = component.route
    goal_changed = True
    if route.size() >= 1:
        goal_node = route.get(0)
        if goal_col == goal_node % width and goal_row == goal_node // width:
            if not (overlay_changed and ground != 0):
                return
            goal_changed = False
    component.route_leads_away = 0
    if ground == 0:
        component.route = Route.of(goal_row * width + goal_col)
        chain.direction_init()
        return

    compare = not goal_changed and globals_.same_path_epsilon >= 1
    saved = route.copy() if compare else Route()
    start_col = div(owner.x, CELL_UNITS)
    start_row = div(owner.y, CELL_UNITS)
    chain.mark("search")
    found = queries.search(start_col, start_row, goal_col, goal_row, 1)
    chain.mark("search_notify")
    chain.mark("search_stats")
    queries.search_counter()

    deduplicated = Route(max(found.size(), 1))
    previous = -1
    for node in found.to_array():
        if node == previous:
            continue
        previous = node
        deduplicated.add(node)
    component.route = deduplicated
    if (saved.size() > 0
            and not route_retention_affects(grid.current, grid.previous, saved, deduplicated)):
        component.route = saved
    if reference is not None:
        chain.mark("farther")
        component.route_leads_away = queries.farther() & 1
    if component.route.size() >= 1:
        chain.direction_init()


# ----------------------------------------------------------------------------------
# The passes
# ----------------------------------------------------------------------------------

def select_waypoint(component, owner, config, globals_, queries, chain):
    """The world point the next displacement should aim at."""
    if config.flying_height > 0 and config.fly_direct_paths:
        chain.mark("reference_available")
        if queries.reference_available() != 0:
            chain.mark("special_waypoint")
            return list(queries.special_waypoint())
    route = component.route
    if route.size() == 0:
        chain.mark("reference_available")
        if queries.reference_available() != 0:
            chain.mark("reference_in_range")
            if (queries.reference_in_range() & 1) == 0:
                chain.mark("special_waypoint")
                return list(queries.special_waypoint())
        return [owner.x, owner.y]
    node = route.last()
    width = globals_.width
    row = div_or_zero(node, width)
    col = node - row * width
    chain.mark("reference_available")
    x = col * CELL_UNITS + CELL_UNITS // 2
    if (queries.reference_available() == 0
            and globals_.touchdown_restricted_side_movement):
        chain.mark("touchdown_mode")
        if (queries.touchdown_mode_active() & 1) != 0 and owner.state == S.MOVING:
            x = owner.x
    return [x, row * CELL_UNITS + CELL_UNITS // 2]


def displacement(component, owner, grid, config, globals_, queries, chain,
                 target_x, target_y, budget, update_facing, attack_flag):
    """Moves the entity one step toward a point and returns the step size."""
    start_x = owner.x
    start_y = owner.y
    distance = guarded_distance(target_x - start_x, target_y - start_y)
    safe_distance = max(distance, 1)
    step = min(min(budget, safe_distance), MAX_STEP)
    delta_x = target_x - start_x
    delta_y = target_y - start_y
    scaled_x = div_or_zero(delta_x << 8, safe_distance) * step
    scaled_y = div_or_zero(delta_y << 8, safe_distance) * step

    chain.mark("modifier_component")
    skip_facing = False
    if queries.has_modifier_component():
        chain.mark("modifier_component")
        skip_facing = (queries.facing_update_suppressed() & 1) != 0
    if not skip_facing and component.pushback_in_flight == 0 and (update_facing & 1) != 0:
        old_x = owner.dir_x
        old_y = owner.dir_y
        facing = [delta_x, delta_y]
        if normalize(facing, 256) == 0:
            owner.dir_x = old_x
            owner.dir_y = old_y
        else:
            owner.dir_x = facing[0]
            owner.dir_y = facing[1]

    ground_pushed = False
    if component.push_count > 0 or component.avoidance_blend >= 1:
        chain.mark("push_displacement_enabled")
        if (queries.push_displacement_enabled() & 1) != 0:
            chain.mark("air")
            if (queries.air() & 1) == 0:
                chain.mark("hovering")
                ground_pushed = (queries.hovering() & 1) == 0

    proposal = [div_or_zero(scaled_x, 256), div_or_zero(scaled_y, 256)]
    if component.avoidance_blend != 0:
        blend = max(min(component.avoidance_blend, 256), -256)
        forward = 256 - abs(blend)
        component.set_work_vector(((forward * proposal[0]) >> 8) + ((blend * proposal[1]) >> 8),
                                  ((forward * proposal[1]) >> 8) + ((-(proposal[0] * blend)) >> 8))
        normalize(component.work_vector, step)
        proposal[0] = component.work_vector[0]
        proposal[1] = component.work_vector[1]

    stuck = 0
    if component.push_count >= 1:
        count = component.push_count
        component.set_work_vector(div_or_zero(component.push_x, count),
                                  div_or_zero(component.push_y, count))
        if (component.push_unclamped == 0
                and guarded_sum_of_squares(component.work_vector[0], component.work_vector[1])
                >= PUSH_CLAMP_SQUARED):
            normalize(component.work_vector, PUSH_CLAMP_LENGTH)
        stuck = 1 if component.push_stuck != 0 else 0
        proposal[0] += component.work_vector[0]
        proposal[1] += component.work_vector[1]
        component.clear_push()
    elif component.push_stuck != 0:
        # The port applies an attracting buff's pull (Battle._zone_pull_tick) as a direct
        # move instead of a push in the accumulators, so the pull adds no count here; it
        # still leaves BuffPush.push's stuck mark (BuffPush.java:117 @
        # 1f4243c4aec474199ba83edc329b651686c350c6), which keeps this whole step - walk and
        # collision pushes - off the water, as crforge's pulled step is.
        stuck = 1
        component.push_stuck = 0

    if stuck == 0 and ground_pushed:
        cell_x = div_or_zero(start_x, CELL_UNITS)
        cell_y = div_or_zero(start_y, CELL_UNITS)
        inside = 0 <= cell_x < grid.width and 0 <= cell_y < grid.height
        stuck = 0 if inside and (grid.water(cell_x, cell_y) & 1) == 0 else 1
    if (ground_pushed and start_x >= 0 and start_y >= 0
            and start_x < grid.width * CELL_UNITS and start_y < grid.height * CELL_UNITS
            and (grid.water(start_x // CELL_UNITS, start_y // CELL_UNITS) & 1) != 0):
        middle = grid.height * (CELL_UNITS // 2)
        proposal[1] += RIVER_NUDGE if start_y >= middle else -RIVER_NUDGE

    position = [start_x, start_y]
    grid_move(grid, position, proposal[0], proposal[1], queries.entity_view(), stuck & 1)
    owner.x = position[0]
    owner.y = position[1]

    remaining_x = target_x - owner.x
    remaining_y = target_y - owner.y
    projection = (div_or_zero(component.route_dir_x * remaining_x, 256)
                  + div_or_zero(component.route_dir_y * remaining_y, 256))
    threshold = REACHED_THRESHOLD
    if globals_.spawn_pathfind_reached_radius_from_speed:
        if owner.state == S.SPAWN_PATHFIND:
            threshold = config.spawn_pathfind_speed
        elif owner.state == S.INGAME_PATHFIND:
            threshold = config.ingame_pathfind_speed
    component.waypoint_reached = 1 if projection <= threshold else 0

    # Ported from crforge .../pathfinding/move/Displacement.java:231-235 @
    # 1f4243c4aec474199ba83edc329b651686c350c6.
    if component.charge_progress != MovementState.CHARGE_INACTIVE:
        charge_post_move(component, owner, config, queries, chain, step, attack_flag)
    return step


def avoidance(component, owner, others, queries, chain):
    """Steers a unit sideways around whatever stands in front of it."""
    if owner.flags & (owner.flag_bits.disable_physical_interactions_with_objects | owner.flag_bits.avoidance_as_obstacle) != 0:
        return
    dir_x = owner.dir_x
    dir_y = owner.dir_y
    if guarded_sum_of_squares(dir_x, dir_y) < 0:
        return
    owner_x = owner.x
    owner_y = owner.y
    chain.mark("owner_radius")
    owner_mass = owner.mass
    owner_height = owner.z_total
    chain.mark("neighbour_query")

    entities = queries.entities()
    last_obstacle_side = 1
    obstacles = 0
    blockers = 0
    blocker_side = 1
    route = component.route
    for other in others:
        if other is owner:
            continue
        if (owner_height > 0) == (other.z_total < 1):
            continue
        chain.mark("neighbour_contact")
        if (queries.neighbour_accepts_contact(other, entities) & 1) == 0:
            continue
        if other.flags & other.flag_bits.disable_physical_interactions_with_objects != 0:
            continue
        cross = dir_x * (owner_y - other.y) + dir_y * (other.x - owner_x)
        moving = other.movement_active and not (other.flags & other.flag_bits.avoidance_as_obstacle != 0)
        if moving:
            dot = other.dir_x * dir_x + other.dir_y * dir_y
            chain.mark("neighbour_state_override")
            if (other.targetable & 1) != 0:
                if other.state in (S.CLONE_SETUP, S.STANDING, S.ATTACKING, S.CASTING):
                    dot = 0
                chain.mark("neighbour_targeting")
                if queries.neighbour_special_load_pending(other) != 0:
                    dot = 0
            if component.charge_progress >= MovementState.CHARGE_COMPLETE:
                chain.mark("neighbour_mass")
                if owner_mass > other.mass:
                    continue
            if dot > 0:
                continue
            blockers += 1
            other_blend = queries.neighbour_avoidance_blend(other)
            blocker_side = (1 if other_blend > 0 else 0) if other_blend != 0 else (1 if cross < 0 else 0)
            continue
        if route.size() >= 2:
            node = route.last()
            width = queries.grid_width()
            row = div(node, width)
            waypoint_x = (node - row * width) * CELL_UNITS + CELL_UNITS // 2
            waypoint_y = row * CELL_UNITS + CELL_UNITS // 2
            squared = guarded_sum_of_squares(waypoint_x - other.x, waypoint_y - other.y)
            chain.mark("neighbour_radius")
            if squared < other.collision_radius * other.collision_radius:
                route.pop()
        obstacles += 1
        last_obstacle_side = 1 if cross < 0 else 0

    chosen_side = last_obstacle_side if obstacles > 0 else blocker_side
    if obstacles + blockers <= 0:
        chain.mark("release")
        return
    blend = component.avoidance_blend
    if blend == 0:
        component.avoidance_blend = INITIAL_BLEND if (chosen_side & 1) else -INITIAL_BLEND
    elif obstacles >= 1:
        blend += BLEND_STEP if (last_obstacle_side & 1) else -BLEND_STEP
        blend = min(blend, INITIAL_BLEND)
        component.avoidance_blend = max(blend, -INITIAL_BLEND)
    chain.mark("release")


def push_pass(component, owner, others, queries, chain):
    """Sums the pushes a unit takes from its neighbours into its movement component."""
    chain.mark("owner_radius")
    radius = owner.collision_radius
    if radius == 0:
        return
    chain.mark("owner_collides")
    entities = queries.entities()
    if (collides(owner, entities) & 1) == 0:
        return
    if owner.flags & (owner.flag_bits.disable_physical_interactions_with_objects | owner.flag_bits.avoidance_as_obstacle) != 0:
        return
    owner_x = owner.x
    owner_y = owner.y
    owner_height = owner.z_total
    chain.mark("neighbour_query")
    chain.mark("owner_side")
    side = owner.side
    if not others:
        chain.mark("release")
        return
    static_radius_term = min(radius, STATIC_RADIUS_CLAMP)
    no_enemy_push = (owner.flags & owner.flag_bits.no_pushed_by_enemy != 0)
    no_ally_push = (owner.flags & owner.flag_bits.no_pushed_by_ally != 0)
    static_neighbours = 0

    for other in others:
        if other is owner:
            continue
        if (owner_height > 0) == (other.z_total < 1):
            continue
        chain.mark("neighbour_collides")
        if (collides(other, entities) & 1) == 0:
            continue
        if other.flags & other.flag_bits.disable_physical_interactions_with_objects != 0:
            continue
        chain.mark("neighbour_alive")
        if not other.alive:
            continue
        chain.mark("neighbour_mass")
        other_mass = other.mass
        chain.mark("neighbour_side")
        if other.side != side:
            if no_enemy_push:
                continue
            mask_name = "NO_PUSHED_BY_ENEMY"
        else:
            if no_ally_push:
                continue
            mask_name = "NO_PUSHED_BY_ALLY"
        mass_term = -1 if has_flag(other, mask_name) else other_mass
        neighbour_moves = other.movement_component
        radius_term = radius if neighbour_moves else static_radius_term
        if not neighbour_moves:
            static_neighbours += 1
        chain.mark("neighbour_radius")
        other_radius = other.collision_radius
        other_x = other.x
        other_y = other.y
        chain.mark("touchdown_mode")
        if ((queries.touchdown_mode_active() & 1) != 0 and not neighbour_moves
                and queries.touchdown_edge_separate() != 0):
            other_cell_x = div_or_zero(other_x, CELL_UNITS)
            if other_cell_x == 0:
                component.push_x += EDGE_SEPARATION
                component.push_count += 1
            if other_cell_x == queries.grid_width() - 1:
                component.push_x -= EDGE_SEPARATION
                component.push_count += 1
        dx = owner_x - other_x
        dy = owner_y - other_y
        reach = other_radius + radius_term
        if abs(dx) > reach or abs(dy) > reach:
            continue
        squared = dx * dx + dy * dy
        if squared == 0:
            chain.mark("owner_side_zero")
            dy = -1 if (queries.owner_side_zero() & 1) != 0 else 1
            squared = 1
        if squared > reach * reach:
            continue
        distance = isqrt(squared)
        safe_distance = max(distance, 1)
        chain.mark("owner_mass")
        own_mass = owner.mass
        magnitude = max(min(reach - distance, MAX_OVERLAP), 0)
        if mass_term != -1:
            magnitude = div_or_zero(magnitude * mass_term, own_mass)
        magnitude = min(magnitude, MAX_OVERLAP - 1) + 1
        component.push_y += div_or_zero(magnitude * dy, safe_distance)
        component.push_count += 1
        component.push_x += div_or_zero(magnitude * dx, safe_distance)

    chain.mark("release")
    if static_neighbours > 0:
        chain.mark("aligned_static_check")
        if (chain.aligned_static_neighbours() & 1) != 0:
            push_x = component.push_x
            push_y = component.push_y
            if push_x != 0 and push_y != 0:
                return
            if push_x != 0:
                component.push_y = push_x
            else:
                component.push_x = push_y


class MovementChain:
    """The wiring between the movement visit and the passes it drives."""

    def __init__(self, component, owner, grid, config, globals_, reference, others, queries,
                 neighbours=None, with_markers=True):
        self.component = component
        self.owner = owner
        self.grid = grid
        self.config = config
        self.globals_ = globals_
        self.reference = reference
        self.queries = queries
        self.neighbours = neighbours or NeighbourQuery.fixed(others)
        self.markers = [] if with_markers else None
        self.requests = None

    def with_requests(self, requests):
        self.requests = requests
        return self

    def globals(self):
        return self.globals_

    def mark(self, name):
        if self.markers is not None:
            self.markers.append(name)

    def request_state(self, name, state_):
        self.mark(name)
        if state_ == S.DASHING:
            enter_dash(self.component, self.owner, self.config, self.queries)
        if self.requests is not None:
            self.requests.request_state(state_)

    def dash_landed(self):
        self.mark("on_stop")
        if self.requests is not None:
            self.requests.dash_landed()

    def start_charging(self):
        self.mark("start_charging")
        if self.requests is not None:
            self.requests.charge_completed()

    def prepare_route(self):
        prepare_route(self.component, self.owner, self.grid, self.globals_, self.reference,
                      self.queries, self)

    def direction_init(self):
        direction_init(self.component, self.owner, self.grid.width)
        self.mark("direction_init")

    def avoidance(self):
        radius = min(self.owner.collision_radius, QUERY_RADIUS_CLAMP)
        near = self.neighbours.near(self.owner.x + self.owner.dir_x,
                                    self.owner.y + self.owner.dir_y, radius)
        try:
            avoidance(self.component, self.owner, near, self.queries, self)
        finally:
            self.neighbours.release(near)

    def push_pass(self):
        near = self.neighbours.near(self.owner.x, self.owner.y,
                                    self.owner.collision_radius + QUERY_MARGIN)
        try:
            push_pass(self.component, self.owner, near, self.queries, self)
        finally:
            self.neighbours.release(near)

    def aligned_static_neighbours(self):
        near = self.neighbours.near(self.owner.x, self.owner.y, AlignedStaticCheck.QUERY_RADIUS)
        try:
            return AlignedStaticCheck.answer(self.owner, near)
        finally:
            self.neighbours.release(near)

    def displace(self, target_x, target_y, budget, update_facing, attack_flag):
        displacement(self.component, self.owner, self.grid, self.config, self.globals_,
                     self.queries, self, target_x, target_y, budget, update_facing, attack_flag)
        return MovementOutcome(self.owner.x, self.owner.y, self.component.waypoint_reached)

    def follow(self):
        route_follow(self.component, self.owner, self.config, self.globals_, self.grid,
                     self.queries, self)


def _stunned(queries):
    unit = getattr(queries, "unit", None)
    battle = getattr(unit, "battle", None)
    return battle is not None and getattr(unit, "stun_until_ms", 0) > battle.time_ms


def route_follow(component, owner, config, globals_, grid, queries, chain):
    """Spends one visit's movement budget: steers, pushes and walks the route."""
    if owner.flags & (owner.flag_bits.no_move | owner.flag_bits.no_move_allow_attract) != 0:
        if component.charge_progress != MovementState.CHARGE_INACTIVE:
            reset_charge(component, owner, config, queries, chain)
        component.route = Route()
        component.route_leads_away = 0
        if owner.state in (S.MOVING, S.DASHING, S.JUMPING, S.ROUTE_FOLLOWING_ALTERNATE):
            chain.request_state("set_state_standing", S.STANDING)
        if owner.flags & owner.flag_bits.no_move != 0:
            return

    chain.mark("avoidance_gate")
    if (queries.avoidance_gate() & 1) != 0:
        chain.avoidance()
    blend = component.avoidance_blend
    component.avoidance_blend = (max(blend, BLEND_DECAY) - BLEND_DECAY if blend >= 1
                                 else min(blend, -BLEND_DECAY) + BLEND_DECAY)
    chain.mark("push_gate")
    if (queries.push_gate() & 1) != 0:
        chain.push_pass()
    chain.mark("speed_budget")
    speed = queries.speed_budget()

    if owner.state == S.JUMPING:
        return _jump_visit(component, owner, config, globals_, queries, chain, speed)
    if owner.state == S.DASHING:
        if speed == 0 and _stunned(queries):
            # A stun holds the speed budget at zero. crforge's dash visit returns and
            # leaves the state for the stun to end; a cancelled dash is what this engine
            # asks for instead (the row's immunity still runs its window). Any other
            # zero budget - the wind-up crforge leaves running on the dash's first
            # tick (TargetingVisit.java:543, SpeedBudget.java:66-69) - only holds it.
            cancel_dash(component, owner, queries, chain)
            return
        return _dash_visit(component, owner, config, globals_, grid, queries, chain, speed)

    component.move_time_ms_copy = component.move_time_ms
    if speed >= 1:
        chain.mark("modifier_component")
        if queries.has_modifier_component():
            chain.mark("scaled_time_step")
            increment = div_or_zero(queries.scaled_time_step(), 2)
        else:
            increment = TICK_MS
        component.move_time_ms += increment
        limit = config.stop_movement_after_ms
        if limit >= 1 and component.move_time_ms > limit:
            wait = config.wait_ms
            if component.move_time_ms - (limit + wait) < 0:
                if component.route.size() == 0:
                    return _tail_displace(component, owner, config, globals_, queries, chain, 0)
                return _substep_loop(component, owner, config, globals_, grid, queries, chain,
                                     0, 0)
            component.move_time_ms -= limit + wait
            component.move_time_ms_copy = component.move_time_ms
    if component.route.size() == 0:
        return _tail_displace(component, owner, config, globals_, queries, chain, speed)
    if speed < MIN_SPEED:
        return
    _substep_loop(component, owner, config, globals_, grid, queries, chain,
                  speed, div_or_zero(speed, SUBSTEP))


def _tail_displace(component, owner, config, globals_, queries, chain, speed):
    waypoint = select_waypoint(component, owner, config, globals_, queries, chain)
    component.set_work_vector(waypoint[0], waypoint[1])
    chain.mark("facing_gate")
    outcome = chain.displace(waypoint[0], waypoint[1], speed, queries.facing_gate() & 1, 0)
    owner.x = outcome.x
    owner.y = outcome.y
    component.waypoint_reached = outcome.reached


def _substep_loop(component, owner, config, globals_, grid, queries, chain, speed, substep_limit):
    iteration = 0
    remaining = speed
    while True:
        waypoint = select_waypoint(component, owner, config, globals_, queries, chain)
        component.set_work_vector(waypoint[0], waypoint[1])
        step_size = min(remaining, SUBSTEP) if speed > SUBSTEP - 1 else remaining
        chain.mark("facing_gate")
        outcome = chain.displace(waypoint[0], waypoint[1], step_size, queries.facing_gate() & 1, 0)
        owner.x = outcome.x
        owner.y = outcome.y
        component.waypoint_reached = outcome.reached
        # Check the bank after every step, not only when a waypoint is consumed: the
        # 1000-unit reached threshold pops a waypoint from ~1000 units out, which would
        # otherwise start the arc while the unit is still short of the water.
        if config.jump_enabled:
            cross_water_by_jumping(component, owner, config, globals_, grid, chain)
            if owner.state == S.JUMPING:
                return
        if component.waypoint_reached != 0:
            # The water check runs before the waypoint is consumed: the last node is
            # still the water cell the unit is walking into, which is what its
            # distance is measured against. A jump replaces the route with one node,
            # so that node must not be popped afterwards.
            jumped = False
            if config.jump_enabled:
                cross_water_by_jumping(component, owner, config, globals_, grid, chain)
                jumped = owner.state == S.JUMPING
            if not jumped:
                component.route.pop()
                chain.direction_init()
        next_remaining = remaining - SUBSTEP
        if iteration < substep_limit and component.route.size() > 0:
            iteration += 1
            remaining = next_remaining
            continue
        return


def _jump_visit(component, owner, config, globals_, queries, chain, speed):
    if speed == 0:
        return
    waypoint = select_waypoint(component, owner, config, globals_, queries, chain)
    outcome = chain.displace(waypoint[0], waypoint[1], speed, 1, 0)
    owner.x = outcome.x
    owner.y = outcome.y
    component.waypoint_reached = outcome.reached
    total = component.jump_total_distance
    if component.pushback_budget != 0:
        squared = guarded_sum_of_squares(owner.x - waypoint[0], owner.y - waypoint[1])
        if squared > total * total:
            total = 65535 if squared == 0x7FFFFFFF else isqrt(squared)
            component.jump_total_distance = total
    steps = div_or_zero(total, speed)
    distance = guarded_distance(owner.x - waypoint[0], owner.y - waypoint[1])
    done = div_or_zero(distance, speed)
    position = min(min(done, steps - done) * 2, JUMP_SAMPLES)
    if done <= 1:
        chain.request_state("set_state_moving", S.MOVING)
        return
    position = max(position, 0)
    height = (position - ((position * position) >> 6)) * config.jump_height
    if i32(height) < MIN_ARC_HEIGHT:
        return
    sample = height >> 4
    component.jump_heights.append(sample)
    component.jump_absolute_heights.append(owner.z + sample)


def _dash_arc_height(peak, constant_time, dash_time_ms):
    """The height of a constant-time dash at this point of it.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    RouteFollower.java (``dashVisit``, lines 412-440) @
    1f4243c4aec474199ba83edc329b651686c350c6: up to two thirds of the jump height
    over the first quarter, on to the peak by the half, back to two thirds by three
    quarters, then down to 0 at the end.
    """
    two_thirds = div_or_zero(peak * 2, 3)
    progress = constant_time - dash_time_ms
    quarter = div_or_zero(constant_time, 4)
    half = int(constant_time / 2)
    three_quarters = div_or_zero(constant_time * 3, 4)
    if progress - quarter < 0:
        return div_or_zero(progress * two_thirds, quarter)
    if progress - half < 0:
        return div_or_zero((progress - quarter) * (peak - two_thirds), half - quarter) + two_thirds
    if three_quarters - progress > 0:
        return div_or_zero((progress - half) * (two_thirds - peak), three_quarters - half) + peak
    if progress < constant_time:
        return (div_or_zero((three_quarters - progress) * two_thirds,
                            constant_time - three_quarters) + two_thirds)
    return 0


def _dash_visit(component, owner, config, globals_, grid, queries, chain, speed):
    if speed == 0:
        return
    chain.mark("reference_available")
    has_reference = queries.reference_available() != 0
    if speed >= MIN_SPEED:
        substeps = div_or_zero(speed, SUBSTEP) + 1
        denominator = speed if speed > 0 else 1
        remaining = speed
        constant_time = config.dash_constant_time
        while True:
            waypoint = select_waypoint(component, owner, config, globals_, queries, chain)
            next_remaining = remaining - SUBSTEP
            step_size = min(remaining, SUBSTEP) if speed > SUBSTEP - 1 else remaining
            chain.mark("facing_gate")
            outcome = chain.displace(waypoint[0], waypoint[1], step_size,
                                     queries.facing_gate() & 1, 0)
            owner.x = outcome.x
            owner.y = outcome.y
            component.waypoint_reached = outcome.reached
            if constant_time >= 1:
                component.waypoint_reached = 1 if component.dash_time_ms < 1 else 0
            x = owner.x
            y = owner.y
            z = owner.z_total
            distance = guarded_distance(x - waypoint[0], y - waypoint[1])
            if constant_time >= 1:
                guard = div_or_zero(component.dash_time_ms, TICK_MS)
                z = _dash_arc_height(config.jump_height, constant_time,
                                     component.dash_time_ms)
            else:
                guard = div_or_zero(distance, denominator)
            stop = False
            if has_reference and component.dash_stops_in_range != 0:
                chain.mark("targeting_active")
                if queries.targeting_active():
                    chain.mark("targeting_active")
                    chain.mark("reference_in_range")
                    if (queries.reference_in_range() & 1) != 0:
                        stop = True
            if not stop and guard < 1:
                stop = True
            if stop:
                component.route = Route()
                component.route_leads_away = 0
                component.dash_landed_pending = True
                component.dash_landing_x = x
                component.dash_landing_y = y
                chain.dash_landed()
                from .targeting import apply_dash_landing
                apply_dash_landing(component, owner, config, queries, x, y)
                if (0 <= x < grid.width * CELL_UNITS and 0 <= y < grid.height * CELL_UNITS
                        and (grid.water(x // CELL_UNITS, y // CELL_UNITS) & 1) != 0):
                    chain.mark("relocate")
                    packed = queries.relocate(x, y)
                    x = packed & 0xFFFF
                    y = packed >> 16
                owner.x = x
                owner.y = y
                owner.z = 0
                unit = getattr(queries, "unit", None)
                # GridStateSetter.setState (GridStateSetter.java:405-408): leaving
                # the dashing state, a chain row's DashExit.chain starts the next
                # dash first and the unit stays dashing; only without one does the
                # exit run DashExit.end (dash_reset).
                if unit is not None and unit.target.config.dash_count >= 1 and chain_dash(unit):
                    break
                # The landing hold: crforge starts a block countdown for a row with a
                # landing time and asks for the moving state only without one.
                owner.state = S.MOVING
                set_flag_now(owner, "DASHING", False)
                dash_reset(unit)
                hold = config.dash_landing_time
                unit = getattr(queries, "unit", None)
                if unit is not None:
                    hold = max(hold, getattr(unit.target.config, "dash_landing_time", 0) or 0)
                component.block_countdown = (max(1, hold // TICK_MS) if hold >= 1 else 0)
                break
            owner.x = x
            owner.y = y
            owner.z = z
            remaining = next_remaining
            substeps -= 1
            if substeps == 0:
                break
    if config.dash_constant_time >= 1:
        component.dash_time_ms -= TICK_MS


def set_position(entity, x, y, z):
    """Writes an entity's position, seeding its previous position the first time."""
    if entity.x == UNSET_POSITION:
        entity.prev_x = x
        entity.prev_y = y
        entity.prev_z = z
    entity.x = x
    entity.y = y
    entity.z = z


def movement_visit(component, owner, parent, config, parent_config, queries,
                   no_check_collisions, chain):
    """Runs one movement visit."""
    # Ported from crforge core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java
    # createView, which seeds a new unit's facing to its side's forward direction (side 0 walks
    # toward +y, side 1 toward -y) @ 1f4243c4aec474199ba83edc329b651686c350c6. The port carried
    # that direction in MovementState.route_dir_y only, so an entity that has never displaced still
    # held the zero pair. The avoidance pass reads the facing twice: it places its neighbour query
    # one facing vector ahead of the owner, and it compares a moving neighbour's heading against
    # it. With a zero pair, a co-moving neighbour never has dot > 0 and is counted as a blocker on
    # the wrong side, so the unit steers away from a unit walking the same way.
    if owner.dir_x == 0 and owner.dir_y == 0:
        owner.dir_y = (MovementState.DIRECTION_SCALE if owner.side == 0
                       else -MovementState.DIRECTION_SCALE)
    if config.row_columns:
        apply_row_columns(component, owner, config, queries)
    if parent is not None:
        chain.mark("attached")
        return
    if owner.state == S.MORPHING:
        return
    # The hook's three states switch the movement component off (crforge
    # GridStateSetter.enter: FOLLOWING_REMOVED / FOLLOWING_REMOVED_BUILDING /
    # COMPONENTS_DISABLED -> components(false), CharacterEntity.HookStates @
    # 1f4243c4aec474199ba83edc329b651686c350c6): a Fisherman waiting for his pull and
    # the troop he pulls have no movement visit; the hook places them.
    if S.FOLLOWING_REMOVED <= owner.state <= S.COMPONENTS_DISABLED:
        return
    if component.block_countdown >= 1:
        if component.pushback_budget >= 1:
            chain.push_pass()
        chain.displace(component.target_x, component.target_y, component.pushback_budget, 0, 0)
        component.block_countdown -= 1
        if component.block_countdown == 0:
            component.pushback_budget = 0
        return
    if component.pushback_in_flight != 0:
        pushback_visit(component, owner, config, queries, no_check_collisions, chain)
        # MovementVisit.java:111-121: under the global, a unit whose movement is
        # disabled loses its charge after the flight's step.
        if (chain.globals().reset_charge_during_pushback_when_movement_disabled
                and component.charge_progress != MovementState.CHARGE_INACTIVE
                and _movement_disabled(owner, queries)):
            reset_charge(component, owner, config, queries, chain)
        return
    chain.mark("route_query")
    if (queries.route_request() & 1) != 0:
        chain.prepare_route()
    chain.follow()


def _movement_disabled(owner, queries):
    """MovementVisit.movementDisabled (MovementVisit.java:136-146)."""
    if owner.flags & (owner.flag_bits.no_move | owner.flag_bits.no_move_allow_attract) != 0:
        return True
    speed = queries.row_speed()
    if speed < 1 or not queries.has_modifier_component():
        return False
    return queries.speed_through_modifiers(speed) == 0


def pushback_visit(component, owner, config, queries, no_check_collisions, chain):
    """One visit of an in-flight pushback.

    Ported from crforge core/src/main/java/org/crforge/core/pathfinding/move/
    MovementVisit.java (``pushbackVisit``, lines 212-268) @
    1f4243c4aec474199ba83edc329b651686c350c6: with collisions checked and a budget
    left, the push pass runs and a ground, non-hovering body on water is relocated
    off it; then the budget falls by 25 and the body is displaced toward the target.
    The visit that ends the flight runs an attack pushback's end action and, under
    the global, drops the route.
    """
    if not no_check_collisions and component.pushback_budget >= 1:
        chain.push_pass()
        chain.mark("cell_test")
        if (queries.cell_test(owner.x, owner.y) & 1) != 0:
            chain.mark("air")
            if (queries.air() & 1) == 0:
                chain.mark("hovering")
                if (queries.hovering() & 1) == 0:
                    chain.mark("relocate")
                    packed = queries.relocate(owner.x, owner.y)
                    set_position(owner, packed & 0xFFFF, packed >> 16, owner.z)
    component.pushback_budget -= PUSHBACK_DECAY
    budget = component.pushback_budget
    was_in_flight = component.pushback_in_flight
    chain.displace(component.target_x, component.target_y, budget, 1, component.attack_pushback)
    component.pushback_in_flight = 1 if budget >= 0 else 0
    if was_in_flight == 0 or budget >= 0:
        return
    if component.attack_pushback != 0:
        chain.mark("attack_pushback_end")
        if config.attack_pushback_end_action:
            chain.mark(config.attack_pushback_end_action)
    if chain.globals().pushback_end_drops_route:
        component.route = Route()
        component.route_leads_away = 0


class MovementQueries:
    """Everything the movement pass asks of the rest of the simulation.

    The methods without a default are the ones a real match must answer. The defaults
    are the answers a lone ground unit walking to a tower gets.
    """

    def search(self, start_col, start_row, goal_col, goal_row, adjust):
        raise NotImplementedError

    def endpoint(self, reference_col, reference_row, radius):
        raise NotImplementedError

    def relocate(self, x, y):
        raise NotImplementedError

    def cell_test(self, world_x, world_y):
        raise NotImplementedError

    def speed_budget(self):
        raise NotImplementedError

    def facing_gate(self):
        raise NotImplementedError

    def avoidance_gate(self):
        raise NotImplementedError

    def push_gate(self):
        raise NotImplementedError

    def route_request(self):
        raise NotImplementedError

    def attack_range(self):
        raise NotImplementedError

    def farther(self):
        raise NotImplementedError

    def owner_side(self):
        raise NotImplementedError

    def air(self):
        raise NotImplementedError

    def ground(self):
        raise NotImplementedError

    def reference_available(self):
        raise NotImplementedError

    def grid_width(self):
        raise NotImplementedError

    def entity_view(self):
        raise NotImplementedError

    def entities(self):
        """Every entity the battle still lists, for the building contact rule.

        crforge asks the battle for the live list each time a building's contact is
        checked (CharacterSpawns.besideAnotherBuilding). A query source with no
        battle behind it - a lone unit walking a test map - answers None, which
        leaves every building in contact.
        """
        battle = getattr(self, "battle", None)
        units = getattr(battle, "units", None)
        if units is None:
            return None
        return [unit.entity for unit in units]

    def game_mode_goal(self):
        return -1

    def hovering(self):
        return 0

    def has_modifier_component(self):
        return False

    def targeting_present(self):
        return True

    def targeting_lookup(self):
        return True

    def set_charge_strike(self, set_):
        pass

    def targeting_active(self):
        return True

    def touchdown_edge_separate(self):
        return 0

    def special_waypoint(self):
        return [0, 0]

    def touchdown_mode_active(self):
        return 0

    def push_displacement_enabled(self):
        return 0

    def facing_update_suppressed(self):
        return 0

    def charge_range_from_modifiers(self):
        return 0

    def row_speed(self):
        return 0

    def speed_through_modifiers(self, base):
        return base

    def search_counter(self):
        return 0

    def scaled_time_step(self):
        return 100

    def reference_in_range(self):
        return 0

    def owner_side_zero(self):
        return 1 if self.owner_side() == 0 else 0

    def has_targeting_component(self):
        return True

    def dash_windup(self):
        return 0

    def resume_delay_ms(self):
        return 0

    def special_load_pending(self):
        return 0

    def has_movement_component(self):
        return True

    def modifier_percents(self):
        return ()

    def charge_progress(self):
        return MovementState.CHARGE_INACTIVE

    def neighbour_accepts_contact(self, other, entities=None):
        return avoidable(other, entities)

    def neighbour_avoidance_blend(self, other):
        return 0

    def neighbour_special_load_pending(self, other):
        return 0


class MovementVisit:
    """The per-tick entry point of an entity's movement component."""

    UNSET_POSITION = UNSET_POSITION

    @staticmethod
    def movement_visit(component, owner, parent, config, parent_config, queries,
                       no_check_collisions, chain):
        movement_visit(component, owner, parent, config, parent_config, queries,
                       no_check_collisions, chain)
