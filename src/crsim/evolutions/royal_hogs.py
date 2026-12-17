"""Evolved Royal Hogs (RoyalHogs_EV1): the hogs fly in, then fall and land.

Real game (benchmark): "Flying Pigs" - the evolved hogs fly (only air-hitting
defences reach them) toward the nearest building, then fall to the ground,
dealing small landing damage around them, and carry on as ordinary hogs.
Two cycles. Landing damage at level 11: 115 at launch (November 2025), 84
after the March 2026 balance changes, 43 after the May 2026 balance changes
("it'll now take the landing of two Evolved Royal Hogs to take out
Skeletons"). Sources: Supercell "New Season: When Hogs Fly", "march balance
changes 2026", "may balance changes 2026"; RoyaleAPI "Royal Hogs Evolution
2025 November"; Clash Royale Wiki Royal_Hogs/Evolution. Confidence high: the
shipped 17 base is exactly 43 at level 11.

Shipped rows (src/crsim/data/tables/csv_logic__characters__royal_hog_ev1.toml,
16.635.8):
  [EXT.RoyalHog_EV1] Base RoyalHog, FlyingHeight 4000, OnStartingAction
    RoyalHog_EV1_Start_Group (the jump hack and RoyalHog_EV1_Health_Threshold:
    ActionRunActionAtHealth at 99%), OnAttackAction
    RoyalHog_EV1_Fall_To_Ground_Group.
  [ACTION.RoyalHog_EV1_Fall_To_Ground_Group] ExecuteIfTrue !UNIT_CUSTOM_TAG_1
    (it runs once): RoyalHog_EV1_To_Ground (ActionAirToGround,
    TransitionDuration 500, GameTagsToSet UNIT_CUSTOM_TAG_1, ActionOnGround
    RoyalHog_EV1_Landed_Group).
  [ACTION.RoyalHog_EV1_Landed_Group] the swap to RoyalHog_EV1_Grounded, the
    landing area, and ActionResetPath 100 ms later.
  [AEO.RoyalHog_EV1_Landing_Damage_Area] Radius 2000, BaseDamage 17,
    GroundCharacterTargets, LifeDuration 100.
  spells_evolved RoyalHogs_EV1: DarkElixirCost 2, ManaCost 5, 4 hogs.

crforge BattleRoyalHogEvoTest: a fall its hit runs lands on hit + ceil(500/50)
+ 1 steps as the grounded row; the landing area hits a step later; it stays
on the ground layer. Level 11: landing 43, HP 837, hit 74 (base row).
"""

import sys

from . import _evo_i_support as evo

CARD = "RoyalHogs"
EVOLVED_ROW = "RoyalHog_EV1"
GROUNDED_ROW = "RoyalHog_EV1_Grounded"
CYCLES = 2
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

FLYING_HEIGHT = 4000
FALL_AT_PERCENT = 99
TRANSITION_MS = 500
LANDING_RADIUS = 2000
LANDING_DAMAGE = 17


def landing_damage_at(level):
    return evo.scaled(LANDING_DAMAGE, level, evo.DAMAGE)


def fall_steps():
    """The fall's TransitionDuration in 50 ms steps, a part step counting as one."""
    return (TRANSITION_MS + evo.TICK_MS - 1) // evo.TICK_MS


def on_deploy(battle, unit):
    """A RoyalHog body becomes the flying evolved row."""
    evo.mark_evolved(unit, EVOLVED_ROW)
    unit._evo_i_ground_config = unit.movement_config
    unit._evo_i_fallen = False
    unit._evo_i_landed = False
    unit.entity.air = True
    unit.entity.z = FLYING_HEIGHT
    unit.movement_config = unit.movement_config.with_flight(FLYING_HEIGHT, False)
    evo.on_each_attack(unit, lambda: on_attack(battle, unit, None))


def start_fall(battle, unit):
    """RoyalHog_EV1_Fall_To_Ground_Group, gated on UNIT_CUSTOM_TAG_1."""
    if getattr(unit, "_evo_i_fallen", True) or unit.dead:
        return False
    unit._evo_i_fallen = True
    evo.add_flag(unit.entity, "UNIT_CUSTOM_TAG_1")
    unit._evo_i_fall_ms = battle.time_ms
    evo.schedule(battle, battle.time_ms + (fall_steps() + 1) * evo.TICK_MS,
                 lambda: land(battle, unit))
    return True


def land(battle, unit):
    """RoyalHog_EV1_Landed_Group: the grounded row, then the landing area."""
    if unit.dead or unit._evo_i_landed:
        return
    unit._evo_i_landed = True
    unit.row = GROUNDED_ROW
    unit.entity.air = False
    unit.entity.z = 0
    unit.movement_config = unit._evo_i_ground_config
    unit._evo_i_land_ms = battle.time_ms
    x, y = unit.entity.x, unit.entity.y
    level = unit.level
    # The landing area is in the filter form: its typed hit lands a step later
    # (crforge BattleRoyalHogEvoTest), at the point the hog landed on.
    evo.schedule(battle, battle.time_ms + evo.TICK_MS,
                 lambda: landing_area(battle, unit, x, y, level))


def landing_area(battle, unit, x, y, level):
    damage = landing_damage_at(level)
    return evo.area_hit(battle, unit, x, y, LANDING_RADIUS, damage, damage,
                        hits_air=False, hits_ground=True)


def on_attack(battle, unit, target):
    start_fall(battle, unit)


def on_tick(battle, unit):
    """RoyalHog_EV1_Health_Threshold: at or below 99% of its hit points."""
    if unit.dead or unit.hp is None or getattr(unit, "_evo_i_fallen", True):
        return
    if unit.hp.hit_points * 100 <= unit.hp.maximum * FALL_AT_PERCENT:
        start_fall(battle, unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
