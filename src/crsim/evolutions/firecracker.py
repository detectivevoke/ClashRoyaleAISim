"""Evo Firecracker: the shot leaves firework areas that burn and slow.

Real-game rule (the development notes Â§1.3.3; Supercell May 2023 and August 2023
balance notes; RoyaleAPI "Evolved Firecracker - 2023 Q2"):

* Cycles 2 (`spells_evolved.Firecracker_EV1.DarkElixirCost`, 16.635.8), cost 3.
* The body is the base Firecracker (`EXT.Firecracker_EV1` sets no stat column);
  only its projectile changes, to `FirecrackerProjectile_EV1`.
* The shell's impact makes `FirecrackerFireworksBig_EV1` (r 2500, 3000 ms) at the
  impact point. Each of its 5 sparks (`FirecrackerExplosion_EV1`, fanned at
  -32/-16/0/16/32 degrees, flown 5000 at 550 a step) makes
  `FirecrackerFireworksSmall_EV1` (r 1200, 2500 ms) where it lands.
* Every area applies `FirecrackerFireworks_EV1` for 400 ms (BuffTime) on its
  250 ms cadence (HitSpeed, HitSpeedOffset 250) to the enemies in it. The buff
  burns 20 dps base (51 at level 11) on a 250 ms hit frequency, so 12 a hit,
  slows movement by 15%, and a crown tower takes -70% (4 a hit).
* `CastIdSpecificBuff`: one instance per carrier per cast. Every object one play
  makes carries the play's cast id, so all the areas of one evolved Firecracker
  refresh a single instance - the overlapping-spark stacking Supercell removed
  in August 2023. Here the cast id is the evolved body's unit id.

Cadence ported from crforge @ 1f4243c4: AreaEffectEntity.filterHitDue (applies
on the offset step and every HitSpeed after), BuffInstance.refresh (a longer
time replaces the remaining one), BuffInstance.countHit (a hit every
frequency/50 visits), BattleWorld.impactAreaEffect / impactProjectile (spark
fan, insets, impact-tick creation, admission at the closing cleanup).

The spark projectiles' own travelling damage (25 base, r 400) belongs to the
base Firecracker, whose `SpawnProjectile` the engine does not model yet; this
module adds only the evolution's areas and buff.
"""

from ..battle import TICK_MS, WIDTH, HEIGHT, Unit, _stat, UnitDamageQueries
from ..combat import DamageApplication, crown_tower_damage, within_circle_shape
from ..fixedmath import guarded_distance, normalize, rotate1024
from ..scaling import COMMON
from ..tilemap import CELL_UNITS

CARD = "Firecracker"
EVOLVED_ROW = "Firecracker_EV1"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its visit runs after the projectiles, before the decay
MANA_COST = 3
PROJECTILE = "FirecrackerProjectile_EV1"

BIG_AREA = {"name": "FirecrackerFireworksBig_EV1", "radius": 2500, "life_ms": 3000}
SMALL_AREA = {"name": "FirecrackerFireworksSmall_EV1", "radius": 1200, "life_ms": 2500}
AREA_HIT_SPEED_MS = 250
AREA_HIT_OFFSET_MS = 250

BUFF = "FirecrackerFireworks_EV1"
BUFF_TIME_MS = 400
# The row's DamagePerSecond (20) is the damage of each 250 ms hit, not per second: the
# real game's spark is about 192 dps at level 11 (Theria Games; CR wiki 76 dps at level 1
# = 20 x 4 hits; medium), the per-second reading gave 51 (docs/REAL_EVOLUTIONS.md).
BUFF_HIT_DAMAGE_BASE = 20
BUFF_DPS_BASE = BUFF_HIT_DAMAGE_BASE * 1000 // 250
BUFF_HIT_FREQUENCY_MS = 250
BUFF_SPEED_MULTIPLIER = 0.85          # SpeedMultiplier -15
BUFF_CROWN_PERCENT = -70

SPARK_COUNT = 5                        # FirecrackerExplosion_EV1.SpawnCount
SPARK_SPREAD = 80                      # SpawnRadius, read as degrees over the fan
SPARK_RANGE = 5000                     # ProjectileRange (MinDistance 5000 too)
SPARK_SPEED = 550
INSET = 250                            # CharacterSpawns.inset


def _state(battle):
    state = getattr(battle, "_evo_firecracker", None)
    if state is None:
        state = {"areas": [], "sparks": [], "instances": {}}
        battle._evo_firecracker = state
    return state


def is_evolved(unit):
    return getattr(unit, "evolved_card", None) == CARD


# -- the body ------------------------------------------------------------------

def spawn(battle, side, x, y, level=None, deploy_ms=None):
    """Makes an evolved Firecracker body (card Firecracker, row Firecracker_EV1)."""
    if level is None:
        level = battle._level(side, CARD)
    # Built from the base row: the generated tables carry no Firecracker_EV1
    # character yet (CONTENT_PLAN Â§1.1 step 1), and the EXT row sets no stat.
    # A row_override would also make Unit read it as a hero form.
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, CARD, level=level,
                deploy_ms=deploy_ms)
    battle._register(unit)
    # evolution-core adopts the body (its hooks are dispatched) and runs on_deploy.
    battle.evolution.adopt(unit, CARD)
    return unit


def on_deploy(battle, unit):
    """Turns a Firecracker body into the evolved one: its shot becomes the EV1 shell.

    The launch is wrapped on the unit's own hit queries (as movement.py installs
    the charge answers) so each shell remembers where it started: the spark fan
    is turned from the shell's start-to-aim line.
    """
    unit.evolved_card = CARD
    unit.row = EVOLVED_ROW
    unit.projectile = PROJECTILE
    unit.evo_cast_id = unit.id
    hit = unit.hit_queries

    def launch_projectiles(t, target, sequence_index, special, _unit=unit):
        before = len(battle.projectiles)
        battle.launch_projectile(_unit, target)
        for projectile in battle.projectiles[before:]:
            projectile.evo_start = (projectile.x, projectile.y)
            projectile.evo_cast_id = _unit.evo_cast_id

    hit.launch_projectiles = launch_projectiles


# -- impact --------------------------------------------------------------------

def spark_points(start_x, start_y, aim_x, aim_y):
    """Where the 5 sparks land, in fan order (BattleWorld.impactProjectile).

    Each aims along the shell's start-to-aim line turned by
    SpawnRadius * step / SpawnCount degrees (steps -2..2, Java division), and
    flies its ProjectileRange from the aim.
    """
    points = []
    step = -(SPARK_COUNT >> 1)
    for _ in range(SPARK_COUNT):
        vec = [aim_x - start_x, aim_y - start_y]
        if guarded_distance(vec[0], vec[1]) == 0:
            vec = [0, 1]
        degrees = int(SPARK_SPREAD * step / SPARK_COUNT)
        rotate1024(vec, degrees)
        normalize(vec, SPARK_RANGE)
        points.append((aim_x + vec[0], aim_y + vec[1]))
        step += 1
    return points


def spark_flight_ticks(distance=SPARK_RANGE, speed=SPARK_SPEED):
    """Steps a point-flying projectile takes: it arrives on the step whose
    remaining distance is at most its speed (ProjectileFlight.java:255)."""
    steps = 1
    remaining = distance
    while remaining > speed:
        remaining -= speed
        steps += 1
    return steps


def _inset(x, y):
    return (max(INSET, min(WIDTH * CELL_UNITS - INSET, x)),
            max(INSET, min(HEIGHT * CELL_UNITS - INSET, y)))


def _add_area(battle, spec, x, y, owner, side, level, cast_id, created_tick):
    x, y = _inset(x, y)
    area = {"name": spec["name"], "x": x, "y": y, "radius": spec["radius"],
            "life_ms": spec["life_ms"], "side": side, "level": level,
            "owner": owner, "cast_id": cast_id,
            # Admitted at the closing cleanup of the tick it is made in, so its
            # first update is the next tick (BattleWorld.impactAreaEffect).
            "start_tick": created_tick + 1}
    _state(battle)["areas"].append(area)
    return area


def on_projectile_impact(battle, projectile):
    """The shell landed: the big area here now, a small one per spark later."""
    if projectile.name != PROJECTILE:
        return
    owner = projectile.owner
    side = owner.side if owner is not None else getattr(projectile, "side", 0)
    level = owner.level if owner is not None else 11
    cast_id = getattr(projectile, "evo_cast_id", owner.id if owner is not None else 0)
    aim_x, aim_y = projectile.x, projectile.y
    start_x, start_y = getattr(projectile, "evo_start",
                               (owner.entity.x, owner.entity.y) if owner is not None
                               else (aim_x, aim_y))
    _add_area(battle, BIG_AREA, aim_x, aim_y, owner, side, level, cast_id, battle.tick)
    land_tick = battle.tick + spark_flight_ticks()
    for x, y in spark_points(start_x, start_y, aim_x, aim_y):
        _state(battle)["sparks"].append((land_tick, x, y, owner, side, level, cast_id))


# -- the tick --------------------------------------------------------------------

def _hit_due(age_ms):
    """AreaEffectEntity.filterHitDue: the offset step, then every HitSpeed."""
    step = age_ms // TICK_MS
    offset = AREA_HIT_OFFSET_MS // TICK_MS
    if step == offset:
        return True
    every = AREA_HIT_SPEED_MS // TICK_MS
    return every >= 1 and step - offset > 0 and (step - offset) % every == 0


def _targets(battle, area):
    found = []
    for unit in battle.units:
        if unit.dead or unit.removed or unit.hp is None or unit.side == area["side"]:
            continue
        if not unit.entity.targetable:
            continue
        if within_circle_shape(unit.entity, area["x"], area["y"], area["radius"]):
            found.append(unit)
    return found


def hit_damage(level):
    """One buff hit: the row's damage per 250 ms hit at the level (51 at 11, 204 dps)."""
    return _stat(BUFF_HIT_DAMAGE_BASE, level, COMMON, 1)


def _visit_instances(battle):
    instances = _state(battle)["instances"]
    now = battle.time_ms
    every = BUFF_HIT_FREQUENCY_MS // TICK_MS
    for key in list(instances):
        inst = instances[key]
        unit = inst["unit"]
        if unit.dead or unit.removed:
            del instances[key]
            continue
        inst["remaining"] = max(inst["remaining"], TICK_MS) - TICK_MS
        inst["counter"] += 1
        if inst["counter"] >= every:
            inst["counter"] = 0
            amount = hit_damage(inst["level"])
            if unit.kind in ("king", "princess"):
                amount = crown_tower_damage(BUFF_CROWN_PERCENT, amount)
            attacker = inst["owner"] if inst["owner"] is not None else unit
            result = DamageApplication.damage(
                unit.hp, amount, 0, 0, 0,
                UnitDamageQueries(unit, attacker, battle._new_id()))
            if result.died:
                battle.on_death(unit)
        if inst["remaining"] <= 0:
            del instances[key]
            continue
        if not unit.dead:
            unit.apply_status(BUFF, now + inst["remaining"], BUFF_SPEED_MULTIPLIER)


def _update_areas(battle):
    state = _state(battle)
    live = []
    for area in state["areas"]:
        if battle.tick < area["start_tick"]:
            live.append(area)
            continue
        age = (battle.tick - area["start_tick"]) * TICK_MS
        if age >= area["life_ms"]:
            continue
        if _hit_due(age):
            for unit in _targets(battle, area):
                key = (unit.id, area["cast_id"])
                inst = state["instances"].get(key)
                if inst is None:
                    # BuffInstance.followSource: the visits already counted
                    # toward the next hit are the source's age modulo the
                    # frequency.
                    state["instances"][key] = {
                        "unit": unit, "remaining": BUFF_TIME_MS,
                        "counter": (age % BUFF_HIT_FREQUENCY_MS) // TICK_MS,
                        "level": area["level"], "owner": area["owner"]}
                else:
                    inst["remaining"] = max(inst["remaining"], BUFF_TIME_MS)
                    inst["level"] = max(inst["level"], area["level"])
        live.append(area)
    state["areas"] = live


def _land_sparks(battle):
    state = _state(battle)
    waiting = []
    for spark in state["sparks"]:
        land_tick, x, y, owner, side, level, cast_id = spark
        if battle.tick >= land_tick:
            _add_area(battle, SMALL_AREA, x, y, owner, side, level, cast_id, land_tick)
        else:
            waiting.append(spark)
    state["sparks"] = waiting


def on_tick(battle):
    """One 50 ms visit: buff instances, then the areas, then spark landings."""
    state = getattr(battle, "_evo_firecracker", None)
    if state is None:
        return
    _visit_instances(battle)
    _update_areas(battle)
    _land_sparks(battle)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, mana_cost=MANA_COST,
                      on_deploy=on_deploy, on_tick=on_tick,
                      on_projectile_impact=on_projectile_impact)
