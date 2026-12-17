"""Evo Giant (Giant_EV1): rage areas once the Giant drops to half health.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__giant_ev1.toml, ~/.crforge/tables/16.635.8 characters,
actions, area_effect_objects, character_buffs):

* Cycles: 1 (spells_evolved Giant_EV1 DarkElixirCost 1), cost 5.
* Stats: the base Giant's (HP 1550, damage 99 at level 1; 3968 HP at level 11).
* ``giant_evo_on_on_health`` (ActionRunActionAtHealth, HealthPercentages [50]):
  the first time HP <= 50% of the maximum, rage mode starts. It never re-arms.
* ``giant_evo_start_interval`` (ActionInterval 1500 ms, no StartCounterAt, so
  the counter starts at 0 and fires on the first step; PauseTag COMBAT_DISABLED):
  each firing places one rage area 2500 *behind* the Giant
  (``direction_offset(giant_rage_offset = -2500)``).
* The area's size grows with the punches landed since rage began
  (``giant_evo_register_hit``, counted only once rage has started):
  0 hits -> GiantEvoRage1 r 2000, 1 -> Rage2 r 2500, 2 -> Rage3 r 3000,
  3 or more -> Rage4 r 3500.
* Each area is ``AEO.Rage`` with LifeDuration 1500: every 300 ms it gives the
  ``Rage`` buff for 1000 ms to friendly troops (Filter all_friendly_troops). The
  Rage buff is SpeedMultiplier 130, HitSpeedMultiplier 130, SpawnSpeedMultiplier
  130 (+30%). The Giant's own body is a friendly troop, so it is raged too when it
  stands inside (2500 behind it, its 750 collision radius reaches r 2000).
* ``giant_evo_rage_wait_to_destroy``: an area is killed 150 ms after a newer
  area of the same Giant appears inside its circle.
* The attack sequence (rage punches, kill punch) changes only visuals: the four
  ``AttackSequenceList`` entries carry no damage columns.

The content plan's line "every 4th hit is a rage explosion" (CONTENT_PLAN 1.2 #42)
does not match the shipped rows; this module follows the rows.

crforge (implementation detail only): RunActionAtHealth.java (threshold rule:
"share of the maximum is at least the hit points, so 50 fires at exactly half"),
Interval.java (counter from its start value, 50 a step, fires at <= 0 and adds
the interval), BattleExpressionEnvironment.directionOffset (negative length =
behind the facing, each part truncated).
"""

import sys

from ._evo_f_kit import (TICK_MS, add_effect, alive, allies, direction_offset, evo_state, is_character,
                         spawn_evolved, stunned, touches)

CARD = "Giant"
EVOLVED_ROW = "Giant_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects

HEALTH_PERCENT = 50
INTERVAL_MS = 1500
RAGE_OFFSET = -2500
RAGE_RADII = (2000, 2500, 3000, 3500)
RAGE_LIFE_MS = 1500
RAGE_HIT_SPEED_MS = 300
RAGE_BUFF_MS = 1000
RAGE_MULTIPLIER = 1.30
DESTROY_DELAY_MS = 150
BUFF_NAME = "Rage"


class RageArea:
    def __init__(self, side, x, y, radius, now_ms):
        self.side = side
        self.x = x
        self.y = y
        self.radius = radius
        self.born_ms = now_ms
        self.ends_ms = now_ms + RAGE_LIFE_MS
        self.next_hit_ms = now_ms
        self.kill_at_ms = None

    def live(self, now_ms):
        if self.kill_at_ms is not None and now_ms >= self.kill_at_ms:
            return False
        return now_ms < self.ends_ms

    def tick(self, battle):
        """One 50 ms step: Rage to friendly troops every 300 ms while live."""
        now = battle.time_ms
        if not self.live(now):
            return False
        if now >= self.next_hit_ms:
            self.next_hit_ms += RAGE_HIT_SPEED_MS
            for ally in allies(battle, self.side):
                if is_character(ally) and touches(ally, self.x, self.y, self.radius):
                    ally.apply_status(BUFF_NAME, now + RAGE_BUFF_MS,
                                      speed_multiplier=RAGE_MULTIPLIER,
                                      hit_speed_multiplier=RAGE_MULTIPLIER)
        return True


class GiantState:
    def __init__(self):
        self.rage_started = False
        self.attack_amount = 0
        self.counter_ms = 0
        self.areas = []
        # Every area placed, as (born_ms, x, y, radius), for inspection.
        self.placed = []


def _state(unit):
    return evo_state(unit, GiantState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    _state(unit)


def rage_radius(attack_amount):
    """The area row giant_evo_choose_rage_to_spawn picks for the hits landed."""
    return RAGE_RADII[min(max(attack_amount, 0), 3)]


def on_hit(battle, unit, target):
    """giant_evo_register_hit: a landed hit counts only once rage has started."""
    state = _state(unit)
    if state.rage_started:
        state.attack_amount += 1


def _place_area(battle, unit, state):
    dx, dy = direction_offset(unit, RAGE_OFFSET)
    area = RageArea(unit.side, unit.entity.x + dx, unit.entity.y + dy,
                    rage_radius(state.attack_amount), battle.time_ms)
    for older in state.areas:
        if older.kill_at_ms is None and touches_point(older, area.x, area.y):
            older.kill_at_ms = battle.time_ms + DESTROY_DELAY_MS
    state.areas.append(add_effect(battle, area))
    state.placed.append((area.born_ms, area.x, area.y, area.radius))
    return area


def touches_point(area, x, y):
    dx = x - area.x
    dy = y - area.y
    return dx * dx + dy * dy <= area.radius * area.radius


def on_tick(battle, unit):
    """One 50 ms step of the evolved Giant's actions and its rage areas."""
    state = _state(unit)
    if alive(unit):
        hp = unit.hp
        if not state.rage_started and hp.hit_points * 100 <= hp.maximum * HEALTH_PERCENT:
            state.rage_started = True
            state.counter_ms = 0
        if state.rage_started and not stunned(battle, unit):
            state.counter_ms -= TICK_MS
            if state.counter_ms <= 0:
                state.counter_ms += INTERVAL_MS
                _place_area(battle, unit, state)
    # The areas are battle effects (_evo_f_kit.tick_effects): they outlive the Giant.
    state.areas = [a for a in state.areas if a.live(battle.time_ms)]


def register(registry):
    registry.register(CARD, sys.modules[__name__])
