"""Evolved Valkyrie (Valkyrie_EV1): every swing makes a mini tornado on her.

Real game (benchmark): the evolved Valkyrie "draws all enemies towards her
with each swing" (a tornado around her on every attack), which is what lets
her pull Royal Giant / Goblin Giant back into her. Two cycles. Sources:
Clash Royale Wiki "Valkyrie/Evolution", Sportskeeda / GamingOnPhone Valkyrie
evolution guides, RoyaleAPI card page valkyrie-ev1. Confidence: high for the
mechanic, the numbers are the shipped rows'.

Shipped rows (src/crsim/data/tables/csv_logic__characters__valkyrie_ev1.toml,
16.635.8; Tornado parents in csv_logic__characters__tornado.toml):
  [EXT.Valkyrie_EV1] Base Valkyrie, OnAttackAction Valkyrie_EV1_Tornado.
  [ACTION.Valkyrie_EV1_Tornado] ActionSpawn AreaEffectType
    Valkyrie_MiniTornado_EV1, ParentGOAsSource; NextAction: a 500 ms
    Valkyrie_NotPushed_BUF (GameTagsToSet NO_PUSHED_BY_ENEMY) on her.
  [EXT.Valkyrie_MiniTornado_EV1] Base AEO.Tornado: Radius 5000,
    LifeDuration 500, FollowBehaviour FollowParent, BuffTime 500,
    CommonAreaDamageFilter.
  [EXT.Valkyrie_MiniTornado_EV1_BUFF] Base BUFF.Tornado: AttractPercentage
    300 (Tornado 360), DamagePerSecond 42, HitFrequency 400; inherited
    CrownTowerDamagePercent -70, PushSpeedFactor 100, EnableStacking.
  spells_evolved Valkyrie_EV1: DarkElixirCost 2, ManaCost 4.

Level 11: 107 damage per second -> 42 per 400 ms hit (107 * 400 // 1000),
a mini tornado that lives 500 ms, so one damage hit and ~10 ticks of pull a
swing. The pull is the engine's existing Zone pull (crforge BuffPush.push).
"""

import sys

from ..battle import Zone
from . import _evo_i_support as evo

CARD = "Valkyrie"
EVOLVED_ROW = "Valkyrie_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

TORNADO_ROW = "Valkyrie_MiniTornado_EV1"
RADIUS = 5000
LIFE_MS = 500
BUFF_TIME_MS = 500
DAMAGE_PER_SECOND = 42
HIT_FREQUENCY_MS = 400
ATTRACT_PERCENTAGE = 300
CROWN_TOWER_PERCENT = -70
NOT_PUSHED_MS = 500


def tornado_row():
    """The mini tornado as the Zone reads a spell row."""
    return {
        "radius": RADIUS,
        "life_duration": LIFE_MS,
        "buff": "Valkyrie_MiniTornado_EV1_BUFF",
        "buff_time": BUFF_TIME_MS,
        "hit_speed": 50,
        "hits_air": True,
        "hits_ground": True,
        "buff_data": {
            "damage_per_second": DAMAGE_PER_SECOND,
            "hit_frequency": HIT_FREQUENCY_MS,
            "crown_tower_damage_percent": CROWN_TOWER_PERCENT,
            "attract_percentage": ATTRACT_PERCENTAGE,
            "push_speed_factor": 100,
            "enable_stacking": True,
            "controlled_by_parent": True,
        },
    }


def on_deploy(battle, unit):
    evo.mark_evolved(unit, EVOLVED_ROW)
    unit._evo_i_tornadoes = []
    evo.on_each_attack(unit, lambda: on_attack(battle, unit, None))


def on_attack(battle, unit, target):
    """Valkyrie_EV1_Tornado: a mini tornado on her, and 500 ms unpushable."""
    zone = Zone(unit.side, TORNADO_ROW, unit.entity.x, unit.entity.y, tornado_row(),
                unit.level, evo.RARITY, unit, battle.time_ms)
    zone.follow = unit
    battle.zones.append(zone)
    unit.__dict__.setdefault("_evo_i_tornadoes", []).append(zone)
    evo.add_flag(unit.entity, "NO_PUSHED_BY_ENEMY")
    until = battle.time_ms + NOT_PUSHED_MS
    unit._evo_i_not_pushed_until = until

    def lift():
        if getattr(unit, "_evo_i_not_pushed_until", 0) <= battle.time_ms:
            evo.clear_flag(unit.entity, "NO_PUSHED_BY_ENEMY")

    evo.schedule(battle, until, lift)
    return zone


def on_tick(battle, unit):
    """FollowBehaviour FollowParent: each live tornado stands on her."""
    live = []
    for zone in getattr(unit, "_evo_i_tornadoes", ()):
        if battle.time_ms > zone.until_ms:
            continue
        zone.x, zone.y = unit.entity.x, unit.entity.y
        live.append(zone)
    unit._evo_i_tornadoes = live


def register(registry):
    registry.register(CARD, sys.modules[__name__])
