"""Evolved Royal Recruits (RoyalRecruits_EV1): charge once the shield breaks.

Real game (benchmark): the evolved Recruits "charge once their shields are
gone", dealing about double damage on the charged hit; Supercell (January
balance changes) lowered the charge damage "to align it with other troops
that deal double their regular damage as Charge Damage". One cycle.
Sources: RoyaleAPI "Royal Recruits Evolution - Season 51 (September 2023)",
Sportskeeda evolution guide ("charges once its shields are gone"), Supercell
"january balance changes 2", "balance changes nov 2023". Confidence: high for
the mechanic and the 2x charge (the shipped DamageSpecial 104 is exactly 2 x
52), medium for the charge distance (Sportskeeda says 1.5 tiles; the shipped
buff's OverrideChargeRange 250 gives 10 x 250 = 2500 units of walking).

Shipped rows (src/crsim/data/tables/csv_logic__characters__recruit_ev1.toml,
16.635.8):
  [EXT.Recruit_EV1] Base Recruit (ShieldHitpoints 94), ChargeSpeedMultiplier
    200, DamageSpecial 104, ShieldLostAction Recruit_EV1_StartCharge.
  [ACTION.Recruit_EV1_StartCharge] ActionSpawn BuffType RecruitsCharge_EV1,
    SpawnTime 999999 (for the rest of its life), ParentGOAsSource.
  [BUFF.RecruitsCharge_EV1] OverrideChargeRange 250.
  spells_evolved RoyalRecruits_EV1: DarkElixirCost 1, ManaCost 7, 6 recruits.

The charge itself is the engine's Prince charge (movement.charge_post_move,
combat's charged hit): progress grows step * 1000 / 250 while walking,
completes at 10000, doubles the walk speed and turns the next hit into the
DamageSpecial; the hit spends the charge, which re-arms by walking again.
crforge BattleShieldLostTest: listing the buff resets the charge from none
to 0. Level 11: shield 240, hit 133, charged hit 266.
"""

import sys

from ..movement import MovementState, _install_charge_queries, apply_row_columns
from . import _evo_i_support as evo

CARD = "RoyalRecruits"
EVOLVED_ROW = "Recruit_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

CHARGE_RANGE = 250
CHARGE_SPEED_MULTIPLIER = 200
DAMAGE_SPECIAL = 104


def charged_damage_at(level):
    return evo.scaled(DAMAGE_SPECIAL, level, evo.DAMAGE)


def on_deploy(battle, unit):
    evo.mark_evolved(unit, EVOLVED_ROW)
    evo.watch_shield(unit)


def start_charge(battle, unit):
    """Recruit_EV1_StartCharge: the RecruitsCharge_EV1 buff's charge range.

    The row columns are filled on a body's first movement visit; fill them now
    if that visit has not happened, so it cannot later clear the buff's range.
    """
    if unit.dead:
        return
    config = unit.movement_config
    if getattr(config, "row_columns", False):
        apply_row_columns(unit.movement, unit.entity, config, unit.movement_queries)
    config.charge_range = CHARGE_RANGE
    unit.speed_config.charge_speed_multiplier = CHARGE_SPEED_MULTIPLIER
    if unit.movement.charge_progress == MovementState.CHARGE_INACTIVE:
        unit.movement.charge_progress = 0
    _install_charge_queries(unit, {"damage_special": DAMAGE_SPECIAL})

    def set_charge_strike(value, _unit=unit):
        _unit.target.charge_strike = bool(value)

    def charge_progress(_unit=unit):
        return _unit.movement.charge_progress

    unit.movement_queries.set_charge_strike = set_charge_strike
    unit.movement_queries.charge_progress = charge_progress
    unit._evo_i_charging = True


def on_shield_lost(battle, unit):
    start_charge(battle, unit)


def on_tick(battle, unit):
    if evo.shield_broke(unit):
        on_shield_lost(battle, unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
