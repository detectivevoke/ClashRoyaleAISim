"""Evo Furnace (Furnace_EV1): the walking Furnace overheats and lobs Fire Spirits while it fights.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__furnace_ev1.toml, ~/.crforge/tables/16.635.8):

* Cycles: 2 (spells_evolved ``FirespiritHut_EV1`` DarkElixirCost 2, ManaCost 4,
  SummonCharacter Furnace_EV1; the card is spells_buildings ``FirespiritHut``,
  EvolvedSpells [FirespiritHut_EV1]).
* Base row: ``Furnace_rework`` (the troop Furnace: HP 284, a 70-damage shot every
  1700 ms, range 5500, speed 60). The shipped FirespiritHut card summons
  Furnace_rework, and so does the engine since 2026-12 (card_data_all
  REWORKED_ROWS: every Furnace spelling plays the reworked troop, 727 HP, 179
  damage every 1.7 s at level 11), so an evo-slot Furnace plays this module.
* ``Furnace_EV1_continuous_spawn`` (ActionInterval 5000 ms, StartCounterAt 1950,
  AffectedBySpawnSpeed): one Fire Spirit (``Furnace_rework_spawn_forward``,
  DeployTime 500) at the Furnace. Paused by NO_SUMMON, by the overheat tag
  (UNIT_CUSTOM_TAG_1) and for 400 ms after the overheat ends
  (FURNACE_DELAY_NORMAL_SPAWN). This is the base Furnace_rework spawner with the
  extra pause tag.
* ``OnStartingAttackAction = Furnace_EV1_Attack_Group``: when an attack starts the
  Furnace overheats (``Furnace_EV1_Pause_Normal_Spawn`` sets UNIT_CUSTOM_TAG_1 until
  FURNACE_STOP_QUICK_SPAWN) and, 400 ms later, ``Furnace_EV1_Quick_Spawn`` starts
  (ActionInterval 2400 ms, StartCounterAt 0 so it fires on its first step,
  AffectedBySpawnSpeed, Singleton, stops when the overheat tag goes).
* Each quick spawn, 200 ms after it fires, throws
  ``Furnace_EV1_Spawn_Spirit_Projectile`` (speed 200, SpawnCharacter FireSpirits)
  to a point behind the Furnace, alternating sides (``Furnace_EV1_Spawn_Side_Ticker``):
  first (x - d * 1500, y + d * 1000), then (x + d * 1500, y + d * 1000), with
  d = team_y_direction = -1 for side 0 and +1 for side 1 (crforge
  AreaEffectBinding: "-1 for 0 and 1 for 1"), so always 1000 behind it.
* ``Furnace_EV1_Check_Moving`` (ActionFlipFlop, is_moving, ActivationTime 1000):
  once the Furnace has been moving for 1000 ms the overheat ends
  (FURNACE_STOP_QUICK_SPAWN for 50 ms) and normal spawning waits 400 ms more.
"""

import sys

from ._evo_f_kit import (TICK_MS, add_effect, alive, distance, evo_state, flagged,
                         spawn_evolved)

CARD = "Furnace_rework"  # the body; the deck card is "Furnace" (FirespiritHut)
DECK_CARD = "Furnace"
EVOLVED_ROW = "Furnace_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects

SPIRIT = "FireSpirits"
NORMAL_START_COUNTER_MS = 1950
NORMAL_INTERVAL_MS = 5000
NORMAL_SPAWN_DEPLOY_MS = 500
QUICK_START_DELAY_MS = 400
QUICK_INTERVAL_MS = 2400
QUICK_LAUNCH_DELAY_MS = 200
QUICK_OFFSET_X = 1500
QUICK_OFFSET_Y = 1000
SPIRIT_PROJECTILE_SPEED = 200
MOVING_ACTIVATION_MS = 1000
DELAY_NORMAL_AFTER_STOP_MS = 400


def team_y_direction(side):
    return -1 if side == 0 else 1


class SpiritLob:
    """Furnace_EV1_Spawn_Spirit_Projectile: flies to its point, then makes a Fire Spirit."""

    def __init__(self, side, level, x, y, target_x, target_y, launch_at_ms):
        self.side = side
        self.level = level
        self.x = x
        self.y = y
        self.target_x = target_x
        self.target_y = target_y
        self.launch_at_ms = launch_at_ms
        self.landed_ms = None

    def tick(self, battle):
        if battle.time_ms < self.launch_at_ms:
            return True
        d = distance(self.x, self.y, self.target_x, self.target_y)
        if d <= SPIRIT_PROJECTILE_SPEED:
            self.x, self.y = self.target_x, self.target_y
            self.landed_ms = battle.time_ms
            battle._spawn(self.side, SPIRIT, self.x, self.y, level=self.level)
            return False
        self.x += (self.target_x - self.x) * SPIRIT_PROJECTILE_SPEED // d
        self.y += (self.target_y - self.y) * SPIRIT_PROJECTILE_SPEED // d
        return True


class FurnaceState:
    def __init__(self):
        self.normal_counter_ms = NORMAL_START_COUNTER_MS
        self.overheated = False
        self.quick_start_at_ms = None
        self.quick_counter_ms = None  # None while the quick interval is not running
        self.side_ticker = 0
        self.delay_normal_until_ms = 0
        self.moving_ms = 0
        self.last_pos = None
        self.normal_spawns_ms = []
        self.lobs = []


def _state(unit):
    return evo_state(unit, FurnaceState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    state = _state(unit)
    state.last_pos = (unit.entity.x, unit.entity.y)


def interval_step(unit):
    """Half the spawn-speed rate percent (crforge Interval, AffectedBySpawnSpeed)."""
    return unit.spawn_rate_percent() // 2


def on_attack_start(battle, unit, target=None):
    """OnStartingAttackAction: overheat now, quick spawns from +400 ms (singleton)."""
    state = _state(unit)
    state.overheated = True
    if state.quick_counter_ms is None and state.quick_start_at_ms is None:
        state.quick_start_at_ms = battle.time_ms + QUICK_START_DELAY_MS


def _quick_spawn(battle, unit, state):
    d = team_y_direction(unit.side)
    x, y = unit.entity.x, unit.entity.y
    if not state.side_ticker:
        tx = x - d * QUICK_OFFSET_X
    else:
        tx = x + d * QUICK_OFFSET_X
    ty = y + d * QUICK_OFFSET_Y
    state.side_ticker = 0 if state.side_ticker else 1
    lob = SpiritLob(unit.side, unit.level, x, y, tx, ty, battle.time_ms + QUICK_LAUNCH_DELAY_MS)
    state.lobs.append(lob)
    return add_effect(battle, lob)


def _stop_overheat(battle, state):
    state.overheated = False
    state.quick_start_at_ms = None
    state.quick_counter_ms = None
    state.delay_normal_until_ms = battle.time_ms + DELAY_NORMAL_AFTER_STOP_MS


def on_tick(battle, unit):
    if not alive(unit):
        return
    state = _state(unit)
    now = battle.time_ms
    no_summon = flagged(unit, "NO_SUMMON")

    # Furnace_EV1_Check_Moving: 1000 ms of moving ends the overheat.
    pos = (unit.entity.x, unit.entity.y)
    moving = state.last_pos is not None and pos != state.last_pos
    state.last_pos = pos
    state.moving_ms = state.moving_ms + TICK_MS if moving else 0
    if state.overheated and state.moving_ms >= MOVING_ACTIVATION_MS:
        _stop_overheat(battle, state)

    # The quick interval.
    if state.quick_start_at_ms is not None and now >= state.quick_start_at_ms:
        state.quick_start_at_ms = None
        state.quick_counter_ms = 0
    if state.quick_counter_ms is not None and not no_summon:
        step = interval_step(unit)
        if step >= 1:
            state.quick_counter_ms -= step
            if state.quick_counter_ms <= 0:
                state.quick_counter_ms += QUICK_INTERVAL_MS
                _quick_spawn(battle, unit, state)

    # The normal interval, paused while overheated, just after, or NO_SUMMON.
    paused = no_summon or state.overheated or now < state.delay_normal_until_ms
    if not paused:
        step = interval_step(unit)
        if step >= 1:
            state.normal_counter_ms -= step
            if state.normal_counter_ms <= 0:
                state.normal_counter_ms += NORMAL_INTERVAL_MS
                state.normal_spawns_ms.append(now)
                battle._spawn(unit.side, SPIRIT, unit.entity.x, unit.entity.y,
                              level=unit.level, deploy_ms=NORMAL_SPAWN_DEPLOY_MS)


def register(registry):
    registry.register(DECK_CARD, sys.modules[__name__])
