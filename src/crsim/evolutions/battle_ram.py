"""Evo Battle Ram: it survives its hits, recoils, charges again and side-pushes troops.

Real-game rule (the development notes §1.3.4; 16.635.8 rows in src/crsim/data/tables/
csv_logic__characters__battleram_ev1.toml; Supercell September 2026 balance notes,
"knockback 2.5 -> 2 tiles"; RoyaleAPI "Battle Ram Evolution - April 2024"):

* Cycles 2 (`spells_evolved.BattleRam_EV1.DarkElixirCost`), cost 4.
* Stats are the base row's (the EXT row sets none): HP 967, damage 286, charged
  damage 573 at level 11.
* `Kamikaze = false`, `KeepChargingAfterAttack = true`: the hit does not destroy the
  ram and the charge is kept, so the next hit is charged again.
* `AttackPushBack = 2000`: each direct hit recoils the ram 2000 away from its target.
* `OnStartChargingAction = BattleRam_EV1_PushBack` (ActionDamagingPushBack):
  825 ms after the charge completes, and while it stays charged
  (`ForceStopIfTrue CHARGING() == false`), every enemy ground non-building character
  within r 1000 of the point 800 ahead of the ram is pushed 2000 to the side it
  stands on (`PushToSide`) and hit once for `PushBackDamage` 83 base (212 at 11,
  `NoCounter`). One hit per victim per run (crforge BattleChargeTest
  theEvolvedRamPushesAndHitsOnce).
* `DeathSpawnCharacter = Barbarian_EV1` (count 2, r 600, deploy 1000 from the base row).

Pushes and the recoil use the engine's instantaneous `Battle._push_unit`, the model
every other pushback in this engine uses; crforge flies them over several ticks.
"""

from ..battle import TICK_MS, WIDTH, HEIGHT, Unit, _stat, UnitDamageQueries
from ..combat import CHARGE_COMPLETE, DamageApplication, within_circle_shape
from ..fixedmath import div_or_zero, guarded_distance, normalize, sine1024
from ..scaling import COMMON
from ..tilemap import CELL_UNITS

CARD = "BattleRam"
EVOLVED_ROW = "BattleRam_EV1"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its visit runs after the projectiles, before the decay
MANA_COST = 4

ATTACK_PUSH_BACK = 2000
PUSH_DELAY_MS = 825
PUSH_RADIUS = 1000
PUSH_OFFSET = 800
PUSH_STRENGTH = 2000
PUSH_DAMAGE_BASE = 83

DEATH_CHILD_CARD = "Barbarian"
DEATH_CHILD_ROW = "Barbarian_EV1"
DEATH_COUNT = 2
DEATH_RADIUS = 600
DEATH_DEPLOY_MS = 1000
SPAWN_ANGLE_SHIFT = 180          # the base BattleRam row's SpawnAngleShift


def is_evolved(unit):
    # ``unit.evolution`` is evolution-core's registered behaviour; this module's own
    # mark is ``evolved_card``.
    return getattr(unit, "evolved_card", None) == CARD


def push_damage(level):
    """PushBackDamage 83 on the Common curve: 212 at level 11, 100 at level 3."""
    return _stat(PUSH_DAMAGE_BASE, level, COMMON, 1)


def _state(battle):
    state = getattr(battle, "_evo_battle_ram", None)
    if state is None:
        state = {"rams": {}}
        battle._evo_battle_ram = state
    return state


# -- the body ------------------------------------------------------------------

def spawn(battle, side, x, y, level=None, deploy_ms=None):
    """Makes an evolved Battle Ram body (card BattleRam, row BattleRam_EV1)."""
    if level is None:
        level = battle._level(side, CARD)
    # Built from the base row: BattleRam_EV1 is not in the generated tables yet
    # and sets no stat column; a row_override would read as a hero form.
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, CARD, level=level,
                deploy_ms=deploy_ms)
    battle._register(unit)
    # evolution-core adopts the body (its hooks are dispatched) and runs on_deploy.
    battle.evolution.adopt(unit, CARD)
    return unit


def on_deploy(battle, unit):
    """Applies the EV1 row's columns to a Battle Ram body."""
    unit.evolved_card = CARD
    unit.row = EVOLVED_ROW
    # Kamikaze false: UnitHitQueries.hit_ended destroys only a kamikaze row.
    unit.kamikaze = False
    # KeepChargingAfterAttack: combat.hit_application_apply keeps the charge.
    unit.target.config.keep_charging_after_attack = True
    hit = unit.hit_queries

    def attack_recoil(x, y, _unit=unit):
        # AttackPushBack: the direct hit pushes the attacker away from where its
        # target stood (crforge theEvolvedRamRecoilsAfterItsHit).
        battle._push_unit(_unit, x, y, ATTACK_PUSH_BACK)

    hit.attack_recoil = attack_recoil
    _state(battle)["rams"][unit.id] = {
        "unit": unit, "run": None, "last": (unit.entity.x, unit.entity.y),
        "direction": (0, 1 if unit.side == 0 else -1)}


# -- the charge push -----------------------------------------------------------

def _charged(unit):
    return unit.movement.charge_progress >= CHARGE_COMPLETE


def _victims(battle, ram, cx, cy, pushed):
    found = []
    for unit in battle.units:
        if (unit.dead or unit.removed or unit.side == ram.side or unit.kind != "troop"
                or unit.entity.building or unit.entity.air or unit.hp is None
                or not unit.entity.targetable or unit.id in pushed):
            continue
        if within_circle_shape(unit.entity, cx, cy, PUSH_RADIUS):
            found.append(unit)
    return found


def _push_pass(battle, entry):
    ram = entry["unit"]
    run = entry["run"]
    dx, dy = entry["direction"]
    ahead = [dx, dy]
    normalize(ahead, PUSH_OFFSET)
    cx = ram.entity.x + ahead[0]
    cy = ram.entity.y + ahead[1]
    for victim in _victims(battle, ram, cx, cy, run["pushed"]):
        run["pushed"].add(victim.id)
        result = DamageApplication.damage(
            victim.hp, push_damage(ram.level), 0, 0, 0,
            UnitDamageQueries(victim, ram, battle._new_id()))
        if result.died:
            battle.on_death(victim)
            continue
        # PushToSide: away from the ram's line, to the side the victim is on
        # (the right-hand side of the heading when it stands on the line).
        rx = victim.entity.x - ram.entity.x
        ry = victim.entity.y - ram.entity.y
        cross = dx * ry - dy * rx
        sign = -1 if cross > 0 else 1
        side = [dy * sign, -dx * sign]
        normalize(side, 100)
        distance = reachable_push(battle, victim.entity.x, victim.entity.y,
                                  side[0], side[1], PUSH_STRENGTH)
        if distance > 0:
            battle._push_unit(victim, victim.entity.x - side[0],
                              victim.entity.y - side[1], distance)


def reachable_push(battle, x, y, ux, uy, strength, step=50):
    """How far a push along (ux, uy) gets before the first water or edge cell.

    crforge's pushback flies until the grid stops it (crforge BattleChargeTest
    pins a Knight beside the river carried more than 500 to the side). The
    engine's Battle._push_unit is all or nothing, refusing a whole push whose
    end lands in water, so the push is cut at the last free point first.
    """
    length = guarded_distance(ux, uy)
    if length == 0:
        return 0
    reached = 0
    move = step
    while move <= strength:
        nx = x + div_or_zero(ux * move, length)
        ny = y + div_or_zero(uy * move, length)
        col = div_or_zero(nx, CELL_UNITS)
        row = div_or_zero(ny, CELL_UNITS)
        if not (0 <= col < WIDTH and 0 <= row < HEIGHT) or battle.grid.water(col, row):
            break
        reached = move
        move += step
    return reached


def on_tick(battle):
    """One 50 ms visit after the projectile pass: track headings, run the push."""
    state = getattr(battle, "_evo_battle_ram", None)
    if state is None:
        return
    for key in list(state["rams"]):
        entry = state["rams"][key]
        ram = entry["unit"]
        if ram.dead or ram.removed:
            del state["rams"][key]
            continue
        x, y = ram.entity.x, ram.entity.y
        lx, ly = entry["last"]
        if guarded_distance(x - lx, y - ly) >= 1:
            entry["direction"] = (x - lx, y - ly)
        entry["last"] = (x, y)
        stunned = ram.stun_until_ms > battle.time_ms
        if not _charged(ram) or stunned:
            entry["run"] = None
            continue
        if entry["run"] is None:
            # The run starts on the tick the charge completes; its action waits
            # ActionDelay 825 ms, whole steps (crforge: completed + 16).
            entry["run"] = {"start_tick": battle.tick + PUSH_DELAY_MS // TICK_MS,
                            "pushed": set()}
            continue
        if battle.tick >= entry["run"]["start_tick"]:
            _push_pass(battle, entry)


# -- death ---------------------------------------------------------------------

def death_points(x, y):
    """The ring the two evolved Barbarians stand on (Battle._queue_children's ring)."""
    def toward_zero(value):
        return (value + 1023) >> 10 if value < 0 else value >> 10

    points = []
    for index in range(DEATH_COUNT):
        angle = (DEATH_COUNT - 1 - index) * 360 // DEATH_COUNT + SPAWN_ANGLE_SHIFT
        px = x + toward_zero(sine1024(angle + 90) * DEATH_RADIUS)
        py = y + toward_zero(sine1024(angle) * DEATH_RADIUS)
        points.append((max(250, min(WIDTH * CELL_UNITS - 250, px)),
                       max(250, min(HEIGHT * CELL_UNITS - 250, py))))
    return points


def on_death(battle, unit):
    """Drops the 2 evolved Barbarians in place of the base row's 2 Barbarians.

    Returns True when it handled the death spawn, so the caller skips the base
    row's DeathSpawnCharacter. The children are made on the death tick, deploy
    1000 ms and are death-spawn immune for their first tick, as the base path.
    """
    if not is_evolved(unit):
        return False
    _state(battle)["rams"].pop(unit.id, None)
    for x, y in death_points(unit.entity.x, unit.entity.y):
        # Evolved Barbarians, made by evolution-core so Evo Barbarians' rage is live.
        battle.evolution.spawn_unit(unit.side, DEATH_CHILD_ROW, x, y, level=unit.level,
                                    deploy_ms=DEATH_DEPLOY_MS, spawn_immune=True)
    return True


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, mana_cost=MANA_COST,
                      on_deploy=on_deploy, on_tick=on_tick, on_death=on_death)
