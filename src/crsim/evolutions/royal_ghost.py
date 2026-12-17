"""Evolved Royal Ghost (Ghost_EV1): its first hit after each invisibility summons two
souldiers beside the target and drops a small ground blast on it.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__ghost_ev1.toml):

- Cycles: 2. The Ghost's own stats are the base row's.
- ``OnStartingAction = Ghost_EV1_Start_Group`` -> ``Ghost_EV1_Spawn_Summons_Action``
  (``ActionGhostEvoAction``): ``SummonDistance = 2000``, ``DamageAEO =
  Ghost_EV1_Summon_Damage_Area`` after ``DamageAEOSpawnDelay = 200``, ``SummonSpawnDelay = 0``,
  left/right areas ``Ghost_EV1_Summon_Spawn_Area`` that spawn ``Ghost_EV1_Summon_Left`` /
  ``_Right`` with their deploy (``UseDeployForSummons = true``).
- Souldier (``Ghost_EV1_Summon_Base``, Base Ghost): Hitpoints 32, Damage 32, HitSpeed 1800,
  LoadTime 900, DeployTime 800, Mass 1, no attached overlay, its own not-attacking invisibility
  that it does NOT start with (``StartWithBuffWhenNotAttacking = false``).
- Damage area: radius 1000, damage 32 (ground only, ``CommonAreaDamageGround``), LifeDuration 250,
  HitSpeedOffset 150.
- At level 11 (Common table): souldier 81 HP / 81 damage, blast 81.

crforge GhostEvo.java (TRACED; held by evo_ghost_vs_musketeer): a latch set at the start and then
each step to "the Ghost is invisible"; a landed hit with the latch set takes the reference's
position as the point, puts the two areas at point -/+ (dy, dx) * 2000 / |d| where dx = point.x -
ghost.x and dy = ghost.y - point.y, each spawning its summon on the next tick (the area is admitted
at the hit tick's cleanup), and counts the damage area down 200 ms in 50 ms steps.

Real-game cross-check: Supercell "Card Evolution" release notes / fandom Royal Ghost/Evolution:
"when it attacks after being invisible, summons two Souldiers"; the row numbers win.
"""

from ..battle import ALL_CARDS
from ..shared_tables import install_row, remove_installed
from ..fixedmath import div_or_zero, isqrt
from ._evo_h_util import TICK_MS, alive, mark_evolved, scaled, scaled_common

CARD = "Ghost"
EVOLVED_ROW = "Ghost_EV1"
CYCLES = 2
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies
UNIT_TICK_PHASE = "end"  # evolution-core: evo-h: per body after the step

SUMMON_DISTANCE = 2000
SUMMON_SPAWN_DELAY_MS = TICK_MS  # the area runs its summon on the tick after the hit
DAMAGE_AREA_DELAY_MS = 200
DAMAGE_AREA_HIT_OFFSET_MS = 150
DAMAGE_AREA_RADIUS = 1000
DAMAGE_AREA_BASE = 32
SUMMON_ROWS = ("Ghost_EV1_Summon_Left", "Ghost_EV1_Summon_Right")
# The rows this module adds to the shared tables at run time: its battle's overlay
# (evolution.activate_rows, the development notes R4-9).
RUNTIME_ROWS = {"cards": SUMMON_ROWS}
SUMMON_OVERRIDES = {
    "mass": 1, "deploy_time": 800, "hit_speed": 1800, "load_time": 900, "damage": 32,
    "hitpoints": 32, "attached_character": "", "hitpoints_per_level": [],
    "damage_per_level": [],
}
SUMMON_INVISIBILITY_MS = 1800  # the base Ghost's BuffWhenNotAttackingTime, inherited


def ensure_summon_rows():
    """The two souldier rows, built from the shipped Ghost row with the summon base's
    overrides. The generator should emit them (needs another owner); until then they are
    added to the loaded table once, without touching any existing row."""
    base = ALL_CARDS["Ghost"]
    for name in SUMMON_ROWS:
        if name not in ALL_CARDS:
            row = dict(base)
            row.update(SUMMON_OVERRIDES)
            row.pop("summon_character", None)
            row.pop("summon_number", None)
            install_row(ALL_CARDS, name, row)


def remove_summon_rows():
    """Takes the added rows out again (for tests that must leave the table as shipped)."""
    remove_installed(ALL_CARDS, set(SUMMON_ROWS))


def _state(ghost):
    state = getattr(ghost, "ghost_evo", None)
    if state is None:
        state = ghost.ghost_evo = {"latch": True, "countdown_ms": 0, "point": None,
                                   "summons": [], "blasts": [], "made": []}
    return state


def invisible(ghost):
    return getattr(ghost, "invisibility_timer_ms", 0) == 0


def summon_points(ghost_x, ghost_y, point_x, point_y, distance=SUMMON_DISTANCE):
    """(left, right) spawn points across the line from the Ghost to the point."""
    dx = point_x - ghost_x
    dy = ghost_y - point_y
    length = isqrt(dx * dx + dy * dy)
    a = div_or_zero(dy * distance, length)
    b = div_or_zero(dx * distance, length)
    return (point_x - a, point_y - b), (point_x + a, point_y + b)


def on_deploy(battle, unit):
    mark_evolved(unit, EVOLVED_ROW)
    ensure_summon_rows()
    _state(unit)


def on_attack(battle, ghost, target):
    """A landed hit: summons only when the last step saw the Ghost invisible."""
    state = _state(ghost)
    if not state["latch"] or target is None:
        return
    px, py = target.entity.x, target.entity.y
    left, right = summon_points(ghost.entity.x, ghost.entity.y, px, py)
    due = battle.time_ms + SUMMON_SPAWN_DELAY_MS
    state["summons"].append((due, SUMMON_ROWS[0], left, target))
    state["summons"].append((due, SUMMON_ROWS[1], right, target))
    state["point"] = (px, py)
    state["countdown_ms"] = DAMAGE_AREA_DELAY_MS


def on_tick(battle, ghost):
    state = _state(ghost)
    now = battle.time_ms
    # The summons belong to their areas, not to the Ghost: they come even if it died.
    for summon in [s for s in state["summons"] if s[0] <= now]:
        state["summons"].remove(summon)
        _spawn_summon(battle, ghost, summon[1], summon[2], summon[3])
    if state["countdown_ms"] >= 1:
        state["countdown_ms"] -= TICK_MS
        if state["countdown_ms"] == 0:
            state["blasts"].append((now + DAMAGE_AREA_HIT_OFFSET_MS, state["point"]))
    for blast in [b for b in state["blasts"] if b[0] <= now]:
        state["blasts"].remove(blast)
        x, y = blast[1]
        damage = scaled_common(DAMAGE_AREA_BASE, ghost.level)
        battle.deal_area_damage(ghost, x, y, DAMAGE_AREA_RADIUS, damage, damage,
                                battle._new_id(), hits_air=False, hits_ground=True)
    if alive(ghost):
        state["latch"] = invisible(ghost)


def _spawn_summon(battle, ghost, row, point, reference):
    ensure_summon_rows()
    before = set(id(u) for u in battle.units)
    battle._spawn(ghost.side, row, point[0], point[1], level=ghost.level)
    for unit in battle.units:
        if id(unit) not in before:
            # Visible until it stops attacking: the summon does not start with the buff.
            unit.invisibility_timer_ms = SUMMON_INVISIBILITY_MS
            unit.ghost_evo_summon = True
            _state(ghost)["made"].append(unit)


def souldier_stats(level):
    """(hit points, damage) of a souldier at a level, by the Common table."""
    return scaled_common(32, level, 2), scaled_common(32, level, 1)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_attack=on_attack, on_tick=on_tick)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_attack", "on_tick", "register",
           "summon_points", "souldier_stats", "ensure_summon_rows", "scaled"]
