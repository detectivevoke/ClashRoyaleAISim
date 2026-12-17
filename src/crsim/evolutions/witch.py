"""Evo Witch: her first skeleton wave heals her as each one dies; later waves come on a timer.

Real-game rule (the development notes section 1.3.1; Supercell's final August balance note:
"Heal per Skeleton 53 -> 153 ... only heals from her first Skeleton wave", max HP with
overheal 1040 -> 1451):

* Cycles 1 (``DarkElixirCost`` of ``Witch_EV1`` in the 16.635.8 ``spells_evolved`` table).
* Stats are the base Witch's (``Witch_EV1`` is ``EXT`` of ``CHARACTER.Witch``; the resolved
  16.635.8 ``characters`` row has Hitpoints 328, HitSpeed 1100, the same as ``Witch``).
* Her own spawner makes one wave of 4 ``Witch_EV1_Healing_Skeleton`` (``SpawnStartTime`` 1000,
  ``SpawnPauseTime`` 300000, so no second wave in a battle). The healing skeleton is ``EXT`` of
  ``CHARACTER.Skeleton`` with only a tint buff, so the body is an ordinary Skeleton.
* ``Witch_EV1_Start_Action_Group`` starts at placement: the troop-destroyed listener at once and
  ``Witch_EV1_Interval`` 1000 ms later. The interval's counter starts at 8000 and loses half the
  spawn rate (50 at 100%) per tick, paused by ``NO_SUMMON``; at zero it re-arms by 7000 and
  spawns 4 ``Witch_EV1_Skeleton_Interval`` (r 2000, no deploy) on the next tick. Those do not
  heal her: ``MatchOnlyOwnSpawnedTroops`` counts only her spawner's children.
* Each counted death sends a soul (``ConstantFlightDuration`` 1000 ms = 20 ticks); its arrival
  gives ``Witch_EV1_Heal_Buff``, one 50 ms hit of ``HealPerSecond`` 1200 at her level
  (card-damage scaling, Common): 153 at level 11, overheal capped at 173% of her maximum.
  crforge ``BattleWitchEvoTest`` measures heal tick - death tick = 20 + 1.

crforge (implementation detail) @ 1f4243c4: battle/action/RunActionOnTroopDestroyed.java,
SoulDrain.java, Interval.java, unit/BuffComponent.java:813-840, pathfinding/combat/Healing.java.

The hooks are plain functions; a battle (or a test-local subclass) calls them:
``on_deploy`` as the evolved body is placed, ``on_child_spawned`` for each body her own
spawner makes, ``on_troop_destroyed`` as any body's death slot starts, ``on_tick`` once at the
end of every battle tick with that tick's number.
"""

from .. import state as S
from ..fixedmath import sine1024
from ..scaling import COMMON

CARD = "Witch"
EVOLVED_ROW = "Witch_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: per body after the step, with the step's tick

SPAWN_PAUSE_MS = 300000          # Witch_EV1 SpawnPauseTime: one healing wave only
INTERVAL_DELAY_TICKS = 20        # SubActionsDelay 1000 of the interval in the start group
INTERVAL_MS = 7000               # Witch_EV1_Interval Interval
# Witch_EV1_Interval StartCounterAt ships 8000, which puts the first ordinary wave at 9 s
# (1000 ms delay + 8000). The real game's first wave is at 8 s, then every 7 s (CR wiki
# Witch/Evolution, docs/REAL_EVOLUTIONS.md; medium): the counter starts one interval in.
INTERVAL_START_COUNTER = 7000
INTERVAL_COUNT = 4               # Witch_EV1_Interval_Spawn Count
INTERVAL_RADIUS = 2000           # Witch_EV1_Interval_Spawn SpawnRadius
INTERVAL_CHILD = "Skeleton"      # Witch_EV1_Skeleton_Interval is EXT of CHARACTER.Skeleton
SOUL_FLIGHT_TICKS = 1000 // 50   # Witch_Soul_Drain ConstantFlightDuration
HEAL_DELAY_TICKS = SOUL_FLIGHT_TICKS + 1
HEAL_PER_SECOND = 1200           # Witch_EV1_Heal_Buff HealPerSecond (level 1)
HEAL_HIT_MS = 50                 # Witch_EV1_Heal_Buff HitFrequency, one hit (SpawnTime 50)
OVERHEAL_PERCENT = 173           # Witch_EV1_Heal_Buff AllowedOverHealPerc
ARENA_W = 18000
ARENA_H = 32000


class WitchEvoState:
    """What the evolved Witch's actions keep between ticks."""

    __slots__ = ("placed_tick", "own_children", "heals_due", "counter", "spawns_due")

    def __init__(self, placed_tick):
        self.placed_tick = placed_tick
        self.own_children = []
        self.heals_due = []
        self.counter = INTERVAL_START_COUNTER
        self.spawns_due = []


def heal_amount(level):
    """One hit of the heal buff at a level: HealPerSecond at the level times 50 ms over 1000."""
    from ..battle import _stat
    return _stat(HEAL_PER_SECOND, level, COMMON, 1) * HEAL_HIT_MS // 1000


def on_deploy(battle, unit):
    """Makes a placed Witch body the evolved one: row, one healing wave, the start group."""
    unit.row = EVOLVED_ROW
    unit.spawn_pause = SPAWN_PAUSE_MS
    unit.evo_state = WitchEvoState(battle.tick)


def on_child_spawned(battle, unit, child):
    """Her spawner made a child: keep its id, as MatchOnlyOwnSpawnedTroops does."""
    state = getattr(unit, "evo_state", None)
    if state is not None:
        state.own_children.append(child.id)


def on_troop_destroyed(battle, unit, dead):
    """A body's death slot starts: one of her own children sends its soul to her."""
    state = getattr(unit, "evo_state", None)
    if state is None or unit.dead or dead.id not in state.own_children:
        return
    state.own_children.remove(dead.id)
    if dead.side != unit.side:
        return
    state.heals_due.append(battle.tick + HEAL_DELAY_TICKS)


def _ring_point(unit, index, count, radius):
    def toward_zero(value):
        return (value + 1023) >> 10 if value < 0 else value >> 10
    angle = (count - 1 - index) * 360 // count
    x = unit.entity.x + toward_zero(sine1024(angle + 90) * radius)
    y = unit.entity.y + toward_zero(sine1024(angle) * radius)
    return max(250, min(ARENA_W - 250, x)), max(250, min(ARENA_H - 250, y))


def _spawn_interval_wave(battle, unit):
    for index in range(INTERVAL_COUNT):
        x, y = _ring_point(unit, index, INTERVAL_COUNT, INTERVAL_RADIUS)
        before = len(battle.units)
        battle._spawn(unit.side, INTERVAL_CHILD, x, y, level=unit.level, deploy_ms=0)
        for made in battle.units[before:]:
            if made.deploy_countdown == 0 and made.speed_config.speed > 0:
                made.entity.state = S.MOVING


def on_tick(battle, unit, tick):
    """The end of battle tick ``tick``: the interval's step, its spawns and the souls' heals."""
    state = getattr(unit, "evo_state", None)
    if state is None or unit.dead:
        return
    if state.spawns_due and state.spawns_due[0] <= tick:
        state.spawns_due.pop(0)
        _spawn_interval_wave(battle, unit)
    if tick >= state.placed_tick + INTERVAL_DELAY_TICKS:
        from ..entity import has_flag
        if not has_flag(unit.entity, "NO_SUMMON"):
            # A freeze or stun is this engine's stun_until_ms, not a status buff; it leaves
            # the spawn rate below 1, which holds the counter (Interval.Run.update).
            stunned = unit.stun_until_ms > tick * 50
            rate = 0 if stunned else unit.spawn_rate_percent()
            if rate >= 1:
                state.counter -= rate // 2
                if state.counter <= 0:
                    state.counter += INTERVAL_MS
                    state.spawns_due.append(tick + 1)
    due = [t for t in state.heals_due if t <= tick]
    if due:
        state.heals_due = [t for t in state.heals_due if t > tick]
        for _ in due:
            unit.take_heal(heal_amount(unit.level), OVERHEAL_PERCENT)


def register(registry):
    """Registers the evolution with evolution-core's registry."""
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick,
                      on_child_spawned=on_child_spawned,
                      on_troop_destroyed=on_troop_destroyed)
