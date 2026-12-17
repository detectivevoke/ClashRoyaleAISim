# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/target/
#   AttackSequenceEntry.java, TargetingConfig.java, TargetingGlobals.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The per-character columns the targeting code reads about one entity, the steps of its
attack sequence, and the match's targeting switches.

Distances and radii are integer game units (500 per routing cell); times are milliseconds.
"""

# --- Attack sequence ----------------------------------------------------------------

NO_OVERRIDE = -1
DEFAULT_HIT_SPEED_MULTIPLIER = 100
NO_SEQUENCE_STEP = -1


class AttackSequenceEntry:
    """One step of a unit's attack sequence, as the range and timing helpers read it."""

    __slots__ = ("range_override", "minimum_range_override", "sight_range_override",
                 "hit_speed_multiplier", "multiple_targets_override",
                 "remember_multiple_targets", "attack_start_delay")

    def __init__(self, range_override=NO_OVERRIDE, minimum_range_override=NO_OVERRIDE,
                 sight_range_override=NO_OVERRIDE,
                 hit_speed_multiplier=DEFAULT_HIT_SPEED_MULTIPLIER,
                 multiple_targets_override=NO_OVERRIDE, remember_multiple_targets=NO_OVERRIDE,
                 attack_start_delay=0):
        self.range_override = range_override
        self.minimum_range_override = minimum_range_override
        self.sight_range_override = sight_range_override
        self.hit_speed_multiplier = hit_speed_multiplier
        self.multiple_targets_override = multiple_targets_override
        self.remember_multiple_targets = remember_multiple_targets
        self.attack_start_delay = attack_start_delay


NONE_ENTRY = AttackSequenceEntry()


# --- Targeting config ---------------------------------------------------------------

CONFIG_FIELDS = (
    "config_key", "range", "minimum_range", "special_range", "collision_radius",
    "sight_range", "sight_range_for_characters", "sight_clip", "sight_clip_side",
    "attack_sequence_mode", "attack_sequence_length", "attack_sequence_step_ids",
    "attack_sequence_step_before_start", "attack_sequence_entries", "target_lowest_hp",
    "is_building", "is_summoner_tower", "building_target", "target_only_buildings",
    "target_only_troops", "target_only_towers", "target_only_king_tower",
    "do_not_target_towers", "attacks_ground", "attacks_air", "suck_elixir_speed",
    "dash_count", "ignore_targets_with_buff", "deprioritize_targets_with_buff",
    "morph_keep_target", "life_time", "has_projectile", "has_special_projectile",
    "hit_speed", "load_time", "load_first_hit", "load_after_retarget",
    "reset_hit_timer_when_no_target", "reselects_every_visit", "drops_reference_after_attack",
    "dash_cooldown", "dash_min_range", "dash_max_range", "dash_distance",
    "dash_landing_time", "dashing_pushback", "dash_stops_at_contact", "has_dash_start_effect",
    "special_min_range", "special_load_time", "special_charge_time", "special_ignore_buildings",
    "special_attacks_to_ignore_list", "burst", "burst_delay", "burst_keep_target",
    "multiple_targets", "unique_multiple_targets", "all_targets_hit", "remember_multiple_targets",
    "attack_dash_time", "attack_finish_time", "override_attack_finish_time",
    "keep_target_with_pending_damage", "jump_height", "has_on_starting_attack_action",
    "has_hit_effect", "hit_effect_variant", "burst_affect_animation", "stop_time_after_attack",
    "crown_tower_damage_percent", "crown_tower_damage", "area_damage_radius", "self_as_aoe_center",
    "keep_charging_after_attack", "dash_immune_to_damage_time",
    "attack_sequence_damages", "attack_sequence_times",
)

STANDARD_SIGHT_CLIP = 1000

# KeepTargetWithPendingDamage as the loader leaves it for every shipped row: crforge
# UnitRecords.java:675-676 reads ``!row.has(...) || row.bool(...)`` and UnitData.java:
# 248-250 notes "the loader's default is true, and no row sets it false"
# @ 1f4243c4aec474199ba83edc329b651686c350c6. The bare builder default (a config
# made with TargetingConfig(...)) stays False, as Lombok's is. Real game: a tower or
# troop keeps the target its own in-flight shot will kill instead of turning away.
LOADED_KEEP_TARGET_WITH_PENDING_DAMAGE = True


# Lombok's builder leaves an unset int at 0, a boolean at false, and a list empty.
_INT_FIELDS = {
    "range", "minimum_range", "special_range", "collision_radius", "sight_range",
    "sight_range_for_characters", "sight_clip", "sight_clip_side", "attack_sequence_mode",
    "attack_sequence_length", "attack_sequence_step_before_start", "suck_elixir_speed",
    "dash_count", "life_time", "hit_speed", "load_time", "dash_cooldown", "dash_min_range",
    "dash_max_range", "dash_distance", "dash_landing_time", "dashing_pushback",
    "special_min_range", "special_load_time", "special_charge_time", "burst", "burst_delay",
    "multiple_targets", "attack_dash_time", "attack_finish_time", "jump_height",
    "hit_effect_variant", "stop_time_after_attack", "crown_tower_damage_percent",
    "crown_tower_damage", "area_damage_radius", "dash_immune_to_damage_time",
}
_LIST_FIELDS = {"attack_sequence_step_ids", "attack_sequence_entries",
                "attack_sequence_damages", "attack_sequence_times"}

# AttackSequence.Mode HITTIME: the attack timer carries a ramp, and every attack step
# stores the window its timer has reached into the index (crforge AttackSequence.java).
SEQUENCE_MODE_HITTIME = 3
# AttackSequence.Entry.ROW_DAMAGE: an entry that leaves its damage to the row's own.
ROW_DAMAGE = -1


class TargetingConfig:
    """The per-character columns the targeting code reads."""

    __slots__ = CONFIG_FIELDS

    def __init__(self, **values):
        for name in CONFIG_FIELDS:
            if name == "config_key":
                value = values.get(name)
            elif name in values:
                value = values[name]
            elif name in _LIST_FIELDS:
                value = []
            elif name in _INT_FIELDS:
                value = 0
            else:
                value = False
            setattr(self, name, value)

    def copy(self, **overrides):
        """The builder's ``toBuilder``: a copy with the given columns changed."""
        values = {name: getattr(self, name) for name in CONFIG_FIELDS}
        values.update(overrides)
        return TargetingConfig(**values)

    @staticmethod
    def for_unit(raw_range, sight_range, collision_radius, hit_speed_ms, load_time_ms,
                 attacks_ground, attacks_air, minimum_range=0):
        """The configuration of an ordinary attacking troop.

        ``minimum_range`` is the row's MinimumRange column: the closest distance to
        a target's edge at which the unit will take it (Mortar and the other
        long-range buildings publish 3500). AttackRange.min_range adds the owner's
        collision radius to it, and the candidate selector passes over a candidate
        inside that ring without rejecting the whole selection.
        """
        return TargetingConfig(
            config_key="unit", range=raw_range, sight_range=sight_range,
            collision_radius=collision_radius, hit_speed=hit_speed_ms, load_time=load_time_ms,
            attacks_ground=attacks_ground, attacks_air=attacks_air,
            minimum_range=minimum_range,
            sight_clip=STANDARD_SIGHT_CLIP, attack_sequence_length=1,
            attack_sequence_step_ids=[0], attack_sequence_entries=[NONE_ENTRY],
            keep_target_with_pending_damage=LOADED_KEEP_TARGET_WITH_PENDING_DAMAGE,
        )

    @staticmethod
    def tower(config_key, raw_range, sight_range, collision_radius, hit_speed_ms,
              load_time_ms, summoner_tower):
        """The configuration of a crown tower: a building that attacks both layers."""
        return TargetingConfig(
            config_key=config_key, range=raw_range, sight_range=sight_range,
            collision_radius=collision_radius, hit_speed=hit_speed_ms, load_time=load_time_ms,
            attacks_ground=True, attacks_air=True, is_building=True,
            is_summoner_tower=summoner_tower, sight_clip=STANDARD_SIGHT_CLIP,
            attack_sequence_length=1, attack_sequence_step_ids=[0],
            attack_sequence_entries=[NONE_ENTRY],
            keep_target_with_pending_damage=LOADED_KEEP_TARGET_WITH_PENDING_DAMAGE,
        )

    def entry(self, step_id):
        """The attack sequence step with the given id, or None when there is no such step."""
        if step_id < 0 or step_id >= len(self.attack_sequence_entries):
            return None
        return self.attack_sequence_entries[step_id]

    def step_id(self, index):
        """The step id stored at the given index of the attack sequence."""
        if index < 0 or index >= len(self.attack_sequence_step_ids):
            return self.attack_sequence_step_before_start
        return self.attack_sequence_step_ids[index]

    def multiple_targets_at(self, index):
        """How many targets a hit reaches at an index of the attack sequence."""
        if index != NO_SEQUENCE_STEP:
            step = self.entry(self.step_id(index))
            if step is not None and step.multiple_targets_override != NO_OVERRIDE:
                return step.multiple_targets_override
        return self.multiple_targets or 0

    def remembers_targets_at(self, index):
        """Whether a hit at an index of the attack sequence remembers the targets it reached."""
        if 0 <= index < self.attack_sequence_length:
            step = self.entry(self.step_id(index))
            if step is not None and step.remember_multiple_targets != NO_OVERRIDE:
                return step.remember_multiple_targets != 0
        return bool(self.remember_multiple_targets)

    def window_at(self, attack_timer_ms):
        """The window walk of an attack timer (crforge AttackSequence.windowAt).

        The first index in the order whose window the timer has not used up, taking
        each entry's variable damage time off it in turn, else the order's last index.
        A config without the entries' times walks nothing and answers 0.
        """
        times = self.attack_sequence_times
        if not times:
            return 0
        left = attack_timer_ms
        length = len(self.attack_sequence_step_ids)
        for index in range(length):
            step = self.step_id(index)
            left -= times[step] if 0 <= step < len(times) else 0
            if left < 0:
                return index
        return length - 1

    def sequence_damage_base(self, index):
        """The level-one damage of the entry at an index, or ROW_DAMAGE for the row's own.

        crforge WorldEntity.attackDamage: only an order of two or more replaces the
        row's damage, and an entry that leaves its Damage out keeps the row's.
        """
        damages = self.attack_sequence_damages
        if not damages or len(self.attack_sequence_step_ids) < 2:
            return ROW_DAMAGE
        step = self.step_id(index)
        if step < 0 or step >= len(damages):
            return ROW_DAMAGE
        return damages[step]

    def attack_start_delay_at(self, index):
        """The start delay of the step at an index of the attack sequence, in milliseconds."""
        if index < 0 or index >= self.attack_sequence_length:
            return 0
        step = self.entry(self.step_id(index))
        return 0 if step is None else step.attack_start_delay


# --- Targeting globals --------------------------------------------------------------

class TargetingGlobals:
    """The balance switches the targeting visit and the validator read."""

    __slots__ = (
        "range_extension_to_keep_target", "attack_finish_time_ms",
        "preserve_target_if_hit_started", "current_target_ignores_pending_damage",
        "compare_using_hit_started", "clear_special_load_on_reference_loss",
        "load_first_hit_reset_timer_when_zapped", "load_first_hit_reset_timer_after_attack",
        "load_first_hit_keep_loaded_after_discard", "pending_damage_ignore_if_duration_less",
        "cancel_hit_from_long_distance", "cancel_hit_from_long_distance_range",
    )

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values[name])


# The switches of the standard 1v1 mode. LOGIC_RANGE_EXTENSION_TO_KEEP_TARGET is 25.
STANDARD_1V1 = TargetingGlobals(
    range_extension_to_keep_target=25,
    attack_finish_time_ms=250,
    preserve_target_if_hit_started=True,
    current_target_ignores_pending_damage=True,
    compare_using_hit_started=True,
    clear_special_load_on_reference_loss=True,
    load_first_hit_reset_timer_when_zapped=True,
    load_first_hit_reset_timer_after_attack=True,
    load_first_hit_keep_loaded_after_discard=True,
    pending_damage_ignore_if_duration_less=600,
    cancel_hit_from_long_distance=True,
    cancel_hit_from_long_distance_range=1500,
)


def standard1v1():
    return STANDARD_1V1
