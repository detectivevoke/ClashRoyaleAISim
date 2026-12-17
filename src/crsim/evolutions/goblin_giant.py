"""Evolved Goblin Giant: at half health it starts dropping Goblins behind it,
one every 2.2 s, for the rest of its life.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__goblin_giant_ev1.toml; spells_evolved.json
GoblinGiant_EV1):

* Cycles: DarkElixirCost 1 (every 2nd play is evolved). Cost 6, as the base.
* Body: the base GoblinGiant row (1215 HP base, 3110 at level 11). Its riders
  become SpearGoblinGiant_EV1, whose Base is SpearGoblinGiant with only the
  prestige skins blanked: the same riders (CONTENT_PLAN section 4 models them).
* OnStartingAction GoblinGiant_EV1_trigger_at_health (ActionRunActionAtHealth,
  HealthPercentages [50, 50, 50]): once 50 * max >= 100 * hit points, it runs
  GoblinGiant_EV1_continuous_spawn (and two effects). crforge RunActionAtHealth
  @ 1f4243c4aec474199ba83edc329b651686c350c6: the index only moves forward, so a
  heal never re-arms it.
* GoblinGiant_EV1_continuous_spawn: ActionInterval, Interval 2200,
  StartCounterAt 0, AffectedBySpawnSpeed, PauseTag NO_SUMMON. crforge Interval:
  each step takes rate/2 off the counter (50 ms at rate 100), a rate below 1 (a
  freeze) holds it, the NO_SUMMON tag pauses it; at 0 or below it adds the
  interval and fires. StartCounterAt 0 fires on its first update.
* GoblinGiant_EV1_spawn_forward: ActionSpawnToLocation, one Goblin, MirroredX 0,
  MirroredY -5: 5 half tiles (2500) behind the Giant for its side
  (crforge SpawnPerform.locationY: side 0 steps +500, side 1 -500). DeployTime
  is left out, so the Goblin deploys for its own row's 1000 ms.

Community description: "Once the Evolved Goblin Giant drops below half health,
Goblins jump out of his backpack" (Supercell evolution reveal / wiki Goblin
Giant evolution section, via search snippet; medium confidence on wording, the
numbers are the game's rows).
"""

from . import _evo_g_common as common

CARD = "GoblinGiant"
EVOLVED_ROW = "GoblinGiant_EV1"
CYCLES = 1
TICK_PHASE = "after_projectiles"  # evolution-core: its pass runs after the projectiles
RIDER_ROW = "SpearGoblinGiant_EV1"

HEALTH_PERCENT = 50
INTERVAL_MS = 2200
START_COUNTER_MS = 0
SPAWN_CHARACTER = "Goblin"
MIRRORED_Y_HALF_TILES = -5


class SpawnRun:
    """The at-health trigger and, once fired, the interval spawner."""

    def __init__(self):
        self.triggered_ms = None
        self.counter_ms = None
        self.spawned = []


def on_deploy(battle, unit):
    unit.evo_row = EVOLVED_ROW
    unit.evo_goblin_giant = SpawnRun()


def spawn_point(unit):
    step = common.HALF_TILE if (unit.side & 1) == 0 else -common.HALF_TILE
    return unit.entity.x, unit.entity.y + MIRRORED_Y_HALF_TILES * step


def _no_summon(unit):
    return (unit.entity.flags & getattr(unit.entity.flag_bits, "no_summon", 0)) != 0


def step_giant(battle, unit):
    run = getattr(unit, "evo_goblin_giant", None)
    if run is None or not common.alive(unit) or unit.hp is None:
        return
    if run.triggered_ms is None:
        if HEALTH_PERCENT * unit.hp.maximum >= unit.hp.hit_points * 100:
            # The scheduled interval starts on the next update.
            run.triggered_ms = battle.time_ms
            run.counter_ms = START_COUNTER_MS
        return
    if battle.time_ms <= run.triggered_ms:
        return
    if _no_summon(unit):
        return
    rate = 0 if unit.stun_until_ms > battle.time_ms else unit.spawn_rate_percent()
    if rate < 1:
        return
    run.counter_ms -= rate // 2
    if run.counter_ms <= 0:
        run.counter_ms += INTERVAL_MS
        x, y = spawn_point(unit)
        goblin = common.spawn_character(battle, unit.side, SPAWN_CHARACTER, x, y,
                                        unit.level)
        run.spawned.append((battle.time_ms, goblin))


def on_tick(battle):
    for unit in common.units_having(battle.units, "evo_goblin_giant"):
        step_giant(battle, unit)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick)
