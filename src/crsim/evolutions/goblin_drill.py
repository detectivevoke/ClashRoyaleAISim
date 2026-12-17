"""Evolved Goblin Drill: at 66% and 33% health it digs under, drops Goblins,
and comes up again five tiles further round the enemy princess tower.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__goblin_drill_ev1.toml; spells_evolved.json
GoblinDrill_EV1):

* Cycles: DarkElixirCost 2. Cost 4, as the base. The play summons
  GoblinDrill_EV1_Dig, which morphs into the GoblinDrill_EV1 building; both are
  the base rows (513 HP base, 1313 at level 11, LifeTime 10000, a Goblin every
  3000 ms, 2 Goblins on death) with new art and the starting action below.
* GoblinDrill_EV1_start -> GoblinDrill_EV1_relocate
  (ActionGoblinDrillEvoRelocate): HideTime 1000, HideHpThresholds [66, 33],
  UseDistanceBasedPositioning, StepsToMove left out (the loader's 5),
  FirstAppearAction GoblinDrill_EV1_reappearDamage (GoblinDrillDamageArea:
  33 base / 8 to crown towers, 84 / 20 at level 11, radius 2000, pushback 1000),
  HideActions [Hide_Group (2 Goblins at RelativeX -1 and +1, 50 ms in, deploy
  500 ms), Hide_Group2 (1 Goblin at RelativeX -1)], no ReappearActions.
* The run is crforge GoblinDrillRelocateRun
  @ 1f4243c4aec474199ba83edc329b651686c350c6: the ring is the square of ten half
  tiles a side around an enemy princess tower still standing, walked a tile a
  step; the direction is chosen once, toward the end point farther from the
  enemy king. A threshold reached hides the drill (SPAWN_PATHFIND, untargetable,
  spawner held) for 1000 ms; it moves to the new point with 100 ms of the hide
  left and deploys again when the hide is over. A drill on no ring point comes
  up where it stood.

Community description: "the Evolved Goblin Drill burrows ... when its health
drops, spawning Goblins, and resurfaces at a new location" (Clash Royale wiki,
Goblin Drill evolution section, via search snippet; medium confidence on the
wording, numbers are the rows'). Whether the resurfacing deals damage again is
not in the rows (no ReappearActions): this module follows the rows.
"""

from . import _evo_g_common as common
from .. import state as S

CARD = "GoblinDrill"
EVOLVED_ROW = "GoblinDrill_EV1"
DIG_ROW = "GoblinDrill_EV1_Dig"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its pass runs after the projectiles

HIDE_TIME_MS = 1000
MOVE_AT_MS = 100
THRESHOLDS = (66, 33)
STEPS_TO_MOVE = 5
APPEAR_DAMAGE_BASE = 33
# The shipped row's TowerDamage 8 (20 at level 11) is gone in the live game: Supercell
# balance notes, 4 Aug 2026, Goblin Drill "Tower Spawn Damage Removed" (the evolution's
# first-appear hit is the same GoblinDrillDamageArea as the base surfacing hit).
APPEAR_TOWER_DAMAGE_BASE = 0
APPEAR_RADIUS = 2000
APPEAR_PUSHBACK = 1000
GOBLIN_DEPLOY_MS = 500
GOBLIN_DELAY_MS = 50
# RelativeX of each hide group's Goblins, in half tiles.
HIDE_GOBLINS = ((-1, 1), (-1,))

RING = ((-5, 5), (-5, 3), (-5, 1), (-5, -1), (-5, -3), (-5, -5), (-3, -5), (-1, -5),
        (1, -5), (3, -5), (5, -5), (5, -3), (5, -1), (5, 1), (5, 3), (5, 5), (3, 5),
        (1, 5), (-1, 5), (-3, 5))
STEP_X = (0, 0, 0, 0, 0, 2, 2, 2, 2, 2, 0, 0, 0, 0, 0, -2, -2, -2, -2, -2)
STEP_Y = (-2, -2, -2, -2, -2, 0, 0, 0, 0, 0, 2, 2, 2, 2, 2, 0, 0, 0, 0, 0)
LAST = len(RING) - 1


class RelocateRun:
    def __init__(self, battle, unit):
        self.phase = 1
        self.timer_ms = 0
        self.x = unit.entity.x // common.HALF_TILE
        self.y = unit.entity.y // common.HALF_TILE
        enemy = 1 - (unit.side & 1)
        towers = [u for u in battle.units
                  if u.kind == "princess" and u.side == enemy and not u.removed]
        self.index = ring_index(towers, self.x, self.y)
        self.backward = False
        if self.index >= 0:
            king = next((u for u in battle.units if u.kind == "king" and u.side == enemy), None)
            self.backward = choose_backward(self.x, self.y, self.index, king)
        self.moving = False
        self.hides = []
        self.appears = []
        self.held_spawn_elapsed = None
        self.immune_until_ms = None


def ring_index(towers, x, y):
    for tower in towers:
        tx = tower.entity.x // common.HALF_TILE
        ty = tower.entity.y // common.HALF_TILE
        for i, (rx, ry) in enumerate(RING):
            if tx + rx == x and ty + ry == y:
                return i
    return -1


def choose_backward(x, y, index, king):
    kx = king.entity.x // common.HALF_TILE
    ky = king.entity.y // common.HALF_TILE
    fx, fy, fi = x, y, index
    bx, by, bi = x, y, index
    for _ in range(STEPS_TO_MOVE):
        fx += STEP_X[fi]
        fy += STEP_Y[fi]
        fi = fi - LAST if fi > LAST - 1 else fi + 1
        bi = LAST if bi < 1 else bi - 1
        bx -= STEP_X[bi]
        by -= STEP_Y[bi]
    forward = max(0, (fx - kx) ** 2 + (fy - ky) ** 2)
    return (bx - kx) ** 2 + (by - ky) ** 2 > forward


def advance(run):
    """The next ring point, STEPS_TO_MOVE tiles along the chosen direction."""
    if run.index < 0:
        return
    for _ in range(STEPS_TO_MOVE):
        if run.backward:
            run.index = LAST if run.index < 1 else run.index - 1
            run.x -= STEP_X[run.index]
            run.y -= STEP_Y[run.index]
        else:
            run.x += STEP_X[run.index]
            run.y += STEP_Y[run.index]
            run.index = run.index - LAST if run.index > LAST - 1 else run.index + 1


def first_appear(battle, unit):
    """GoblinDrill_EV1_reappearDamage: GoblinDrillDamageArea on the drill."""
    damage = common.level_stat(APPEAR_DAMAGE_BASE, unit.level, "GoblinDrill")
    tower = common.level_stat(APPEAR_TOWER_DAMAGE_BASE, unit.level, "GoblinDrill")
    victims = common.enemies_in_circle(battle, unit.side, unit.entity.x, unit.entity.y,
                                       APPEAR_RADIUS)
    for victim in victims:
        common.hit(battle, unit, victim, damage, tower_damage=tower)
        if common.alive(victim):
            battle._push_unit(victim, unit.entity.x, unit.entity.y, APPEAR_PUSHBACK)
    return victims


def on_deploy(battle, unit):
    """On the surfaced GoblinDrill_EV1 building: start the relocation run."""
    unit.evo_row = EVOLVED_ROW
    run = RelocateRun(battle, unit)
    unit.evo_goblin_drill = run
    run.appears.append((battle.time_ms, [v.id for v in first_appear(battle, unit)]))
    return run


def _goblins(battle, unit, hide):
    if hide >= len(HIDE_GOBLINS):
        return
    step = -common.HALF_TILE if (unit.side & 1) == 0 else common.HALF_TILE
    for relative in HIDE_GOBLINS[hide]:
        x = relative * step + unit.entity.x
        battle.pending_spawns.append((battle.time_ms + GOBLIN_DELAY_MS, unit.side, "Goblin",
                                      x, unit.entity.y, unit.level, 0, GOBLIN_DEPLOY_MS,
                                      None, False, unit.is_clone))


def _threshold(at):
    return THRESHOLDS[at] if at < len(THRESHOLDS) else -1


def step_drill(battle, unit):
    run = getattr(unit, "evo_goblin_drill", None)
    if run is None or not common.alive(unit) or unit.hp is None:
        return
    entity = unit.entity
    if run.immune_until_ms is not None and battle.time_ms >= run.immune_until_ms:
        run.immune_until_ms = None
        if entity.state != S.SPAWN_PATHFIND:
            common.set_untargetable(unit, False)
    if run.phase > 0 and run.phase & 1 == 1:
        share = unit.hp.hit_points * 100 // unit.hp.maximum
        threshold = _threshold((run.phase - 1) // 2)
        if share > threshold:
            left = (unit.hp.hit_points - entity.pending_damage_amount) * 100 // unit.hp.maximum
            if left <= threshold:
                common.set_untargetable(unit, True)
                run.immune_until_ms = battle.time_ms + common.STEP_MS
            return
        run.phase += 1
        run.timer_ms = 0
    hidden = entity.state == S.SPAWN_PATHFIND
    if hidden:
        run.timer_ms -= common.STEP_MS
        if run.held_spawn_elapsed is not None:
            unit.spawn_elapsed = run.held_spawn_elapsed
        if run.moving and run.timer_ms <= MOVE_AT_MS:
            entity.x = run.x * common.HALF_TILE
            entity.y = run.y * common.HALF_TILE
            run.moving = False
        if run.timer_ms > 0:
            return
        run.phase += 1
        entity.state = S.DEPLOYING
        unit.deploy_countdown = unit_deploy_time(unit)
        common.set_untargetable(unit, False)
        run.held_spawn_elapsed = None
        run.appears.append((battle.time_ms, []))
        return
    if run.timer_ms != 0:
        return
    if entity.state == S.DEPLOYING and unit.deploy_countdown > 0:
        # A deploy countdown still running refuses the state: wait an update.
        return
    entity.state = S.SPAWN_PATHFIND
    common.set_untargetable(unit, True)
    run.held_spawn_elapsed = unit.spawn_elapsed
    run.timer_ms = HIDE_TIME_MS
    hide = (run.phase - 1) // 2
    run.hides.append((battle.time_ms, (entity.x, entity.y)))
    _goblins(battle, unit, hide)
    advance(run)
    run.moving = True


def unit_deploy_time(unit):
    from ..card_data_all import CARDS
    return (CARDS.get("GoblinDrill") or {}).get("deploy_time", 1000) or 1000


def on_tick(battle):
    for unit in common.units_having(battle.units, "evo_goblin_drill"):
        step_drill(battle, unit)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick)
