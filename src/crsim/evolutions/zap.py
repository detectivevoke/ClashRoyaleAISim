"""Evolved Zap (Zap_EV1): a second, wider zap 1.45 s after the first.

Real game (benchmark): Evo Zap launched (March 2024) zapping three times;
Supercell's October 2024 balance changes cut it to two zaps, "the second Zap
will do full Damage, and the spell will take less time to deal its total
Damage". Sources: RoyaleAPI "Zap Evolution - March 2024 (Season 57)" (first
zap 192 at level 11), Supercell "October balance changes" / RoyaleAPI
"Final Balance Changes for October 2024 (Season 64)". Confidence: high for
two full-damage zaps, medium for the delay (no official number; the shipped
row's 1450 ms is used).

Shipped rows (src/crsim/data/tables/csv_logic__characters__zap_ev1.toml,
16.635.8, and the base [AEO.Zap] in csv_logic__characters__zap.toml):
  [EXT.Zap_EV1] Base AEO.Zap (Radius 2500, BaseDamage 75, TowerDamage 19,
    Buff ZapFreeze for 500 ms: -100 speed and hit speed), LifeDuration 5000,
    OnStartingAction Zap_EV1_AfterStun_V2.
  [ACTION.Zap_EV1_AfterStun_V2] ActionGroup, SubActions [visual, second
    zap], SubActionsDelay [50, 1450]. crforge battle/action/Group.java: each
    part is scheduled at the group's delay plus its own entry, so the second
    zap is 1450 ms after the cast (not 1500).
  [EXT.Zap_EV1_SpawnAOE_medium] Base AEO.Zap, Radius +500 (3000).
  spells_evolved Zap_EV1: DarkElixirCost 2, ManaCost 2.

Level 11: 192 per zap to troops, 48 to crown towers (the row's explicit
TowerDamage 19 scaled), stun 500 ms each, radii 2500 then 3000.
Note: the engine's base Zap reads crown_tower_damage_percent -70 (22 at
level 11 -> 57); the shipped AEO publishes TowerDamage 19 (-> 48). This
module follows the shipped AEO.
"""

import sys

from . import _evo_i_support as evo

CARD = "Zap"
EVOLVED_ROW = "Zap_EV1"
CYCLES = 2

DAMAGE = 75
TOWER_DAMAGE = 19
FIRST_RADIUS = 2500
SECOND_RADIUS = 3000
SECOND_DELAY_MS = 1450
STUN_MS = 500


def damage_at(level):
    return evo.scaled(DAMAGE, level, evo.DAMAGE)


def tower_damage_at(level):
    return evo.scaled(TOWER_DAMAGE, level, evo.DAMAGE)


def zap(battle, side, x, y, radius, level):
    """One Zap area: damage, the crown-tower number, and a 500 ms stun."""
    attacker = battle.find_king(side)
    if attacker is None:
        return []
    victims = evo.area_hit(battle, attacker, x, y, radius, damage_at(level),
                           tower_damage_at(level))
    until = battle.time_ms + STUN_MS
    for unit in victims:
        unit.stun_until_ms = max(unit.stun_until_ms, until)
    return victims


def cast(battle, side, x, y, level):
    """The evolved cast: the first zap now and the wider one 1450 ms later.

    Returns the first zap's victims. In battle.py this replaces the instant
    Zap branch of _tick_spells for an evolved play.
    """
    first = zap(battle, side, x, y, FIRST_RADIUS, level)
    evo.schedule(battle, battle.time_ms + SECOND_DELAY_MS,
                 lambda: zap(battle, side, x, y, SECOND_RADIUS, level))
    return first


def on_cast(battle, spell):
    """evolution-core's instant-spell cast (Battle._tick_spells, an evolved Zap play):
    replaces the plain Zap with the two zaps. ``spell`` carries side, x, y and level."""
    return cast(battle, spell.side, spell.x, spell.y, spell.level)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
