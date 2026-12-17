"""Evo Baby Dragon (BabyDragon_EV1): a tailwind ahead of the dragon on every attack.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__baby_dragon_ev1.toml, ~/.crforge/tables/16.635.8):

* Cycles: 2 (spells_evolved BabyDragon_EV1 DarkElixirCost 2), cost 4.
* Stats: the base Baby Dragon's (HP 450, splash 66 r 1500, hit speed 1500,
  range 3500, flying). The evolved projectile only changes effects.
* ``OnAttackAction = baby_dragon_evo_wind_action`` (ActionSpawnResetableAeO,
  Singleton): each attack places ``BabyDragon_EV1_wind_aeo`` 1500 ahead of the
  dragon toward the enemy side (OffsetY 1500; the top side's wind sits below its
  dragon), or, while that wind is still live, gives it its whole life back.
* The wind: Shape Rectangle Width 8000 x Height 9000, LifeDuration 6000,
  FollowBehaviour FollowParent, HitSpeed 50, Filter all_characters_from_both_teams.
  ``StayAliveAfterParentDiesDuration`` 2000: when the dragon dies the wind's life
  is cut to at most 2000 ms and it stays where it was.
* Each hit (every 50 ms) gives, for 100 ms (SpawnTime 100):
  enemies ``BabyDragon_EV1_wind_buff_negative`` SpeedMultiplier -30 (70% speed);
  allies ``BabyDragon_EV1_wind_buff_positive`` SpeedMultiplier 130 (+30%).
  The evolved Baby Dragon's own row lists the positive buff in IgnoreBuff.
* Characters only: placed buildings and crown towers are not characters.

crforge BattleUppercutWindTest pins the offset (top side below its dragon), the
re-trigger (whole life back), and the 2000 ms stay when the dragon leaves.
Shape test: the engine's box_overlap (crforge ShapeTests.boxOverlap), the victim
a square of its collision radius.
"""

import sys

from ._evo_f_kit import (TICK_MS, add_effect, alive, evo_state, forward, is_character,
                         spawn_evolved)
from ..battle import box_overlap

CARD = "BabyDragon"
EVOLVED_ROW = "BabyDragon_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects

WIND_OFFSET_Y = 1500
WIND_HALF_WIDTH = 8000 // 2
WIND_HALF_HEIGHT = 9000 // 2
WIND_LIFE_MS = 6000
WIND_STAY_AFTER_DEATH_MS = 2000
BUFF_MS = 100
ENEMY_BUFF = "BabyDragon_EV1_wind_buff_negative"
ALLY_BUFF = "BabyDragon_EV1_wind_buff_positive"
ENEMY_MULTIPLIER = 0.70   # SpeedMultiplier -30
ALLY_MULTIPLIER = 1.30    # SpeedMultiplier 130


class Wind:
    """The wind area: follows its dragon, outlives it by at most 2000 ms."""

    def __init__(self, parent):
        self.parent = parent
        self.side = parent.side
        self.x, self.y = wind_point(parent)
        self.countdown_ms = WIND_LIFE_MS
        self.parent_gone = False
        self.ended = False

    def tick(self, battle):
        if self.ended:
            return False
        if alive(self.parent):
            self.x, self.y = wind_point(self.parent)
        elif not self.parent_gone:
            self.parent_gone = True
            self.countdown_ms = min(self.countdown_ms, WIND_STAY_AFTER_DEATH_MS)
        if self.countdown_ms < 0:
            # Cut to 0 the wind has one more update, its countdown going below 0,
            # and ends there (crforge BattleUppercutWindTest).
            self.ended = True
            return False
        _blow(battle, self)
        self.countdown_ms -= TICK_MS
        return True


class BabyDragonState:
    def __init__(self):
        self.wind = None
        self.winds_made = 0


def _state(unit):
    return evo_state(unit, BabyDragonState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    _state(unit)


def wind_point(unit):
    return unit.entity.x, unit.entity.y + forward(unit.side) * WIND_OFFSET_Y


def on_attack(battle, unit, target):
    """OnAttackAction: a new wind, or the live one's whole life back."""
    state = _state(unit)
    wind = state.wind
    if wind is not None and not wind.ended:
        wind.countdown_ms = WIND_LIFE_MS
        return wind
    state.wind = add_effect(battle, Wind(unit))
    state.winds_made += 1
    return state.wind


def ignores_ally_buff(unit):
    return getattr(unit, "evolved_row", None) == EVOLVED_ROW


def _blow(battle, wind):
    until = battle.time_ms + BUFF_MS
    for unit in battle.units:
        if not alive(unit) or not is_character(unit):
            continue
        if not box_overlap(unit.entity, wind.x, wind.y, WIND_HALF_WIDTH, WIND_HALF_HEIGHT):
            continue
        if unit.side == wind.side:
            if ignores_ally_buff(unit):
                continue
            unit.apply_status(ALLY_BUFF, until, speed_multiplier=ALLY_MULTIPLIER)
        else:
            unit.apply_status(ENEMY_BUFF, until, speed_multiplier=ENEMY_MULTIPLIER)


def on_tick(battle, unit):
    """Nothing per unit: the wind is a battle effect (_evo_f_kit.tick_effects)."""
    _state(unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
