"""Evo Skeleton Barrel (``SkeletonBalloon_EV1``): two containers instead of one.

Real-game rule:

* Cycles 2 (``spells_evolved.SkeletonBalloon_EV1.DarkElixirCost``), mana cost 3, as the base card.
* Hit points: base 260, so **665** at level 11 (the base barrel has 208, so 532).
* The row's starting action runs ``SkeletonBalloon_trigger_at_health``
  (``ActionRunActionAtHealth``, ``HealthPercentages = [75]``, ``ForceStopIfTrue = "is_kamikazing"``):
  the first time ``75 * max >= hp * 100`` (665 -> 498) the pop action drops the first container.
  Once the barrel starts its kamikaze the trigger is stopped for good.
* ``OnDeathAction = "skeleton_balloon_evo_pop_balloon"``: on death (shot down or kamikaze) every
  balloon still held drops in turn - the second container, or both when the 75% one never dropped
  (crforge ``PopBalloons`` re-trigger with the owner dead, held by its ``tv_replay_008`` and
  ``evo_skeletonballoon_vs_musketeer`` reference battles).
* ``DeathSpawnCharacter = ""``: the base ``SkeletonContainerNew`` is NOT dropped.
* Container *i* is ``ContainerAeoList[i]`` at the barrel's point moved by ``OffsetXList[i]`` /
  ``OffsetYList[i]`` (along the length toward the enemy side): (-350, +450) then (+350, 0).
* Each container is ``SkeletonBalloonEvoDummyAeO``: ``LifeDuration`` 600, ``HitSpeedOffset`` 600,
  ``Radius`` 2000, ``Pushback`` 1000, ``Damage`` base 64 -> **163** at level 11 (crown towers take
  the same, the row has no crown-tower percentage), ``CommonAreaDamageFilter`` (enemies, air and
  ground). Its ``OnLifeTimeEndAction`` is ``SkeletonBalloonDeathSpawn``: 7 ``Skeleton``, ring 1480,
  deploy 500, pushed out from the point.
* Timing: the container's hit and its life-end spawn both run on its 13th update, i.e. 13 ticks
  (650 ms) after the tick it is made (crforge ``AreaEffectEntity.postHook`` filter form: the hit on
  the step its 600 ms offset falls in, life end when the countdown drops below 0; the crforge test
  ``BattleSkeletonBalloonEvoTest.lifeSteps`` = LifeDuration / 50 + 1).

Sources: Supercell evolution release notes (Evo Skeleton Barrel "drops an extra barrel at 75% HP");
the shipped rows ``src/crsim/data/tables/csv_logic__characters__skeleton_balloon_ev1.toml`` and
``~/.crforge/tables/16.635.8`` (characters, area_effect_objects, actions, spells_evolved); crforge
``battle/action/PopBalloons.java``, ``RunActionAtHealth.java``, ``unit/CharacterEntity.dropContainer``.

The engine hooks are in `the development notes`: ``on_deploy`` where the evolved body
is made, ``on_tick`` at the start of each ``Battle.step`` (before ``_tick_spawns``), and ``on_death``
at the top of ``Battle.on_death`` (its True return suppresses the base death spawn).
"""

from types import SimpleNamespace

from ._evo_g_common import units_having
from ..battle import _stat
from ..scaling import COMMON

CARD = "SkeletonBalloon"
EVOLVED_ROW = "SkeletonBalloon_EV1"
CYCLES = 2
MANA_COST = 3

BASE_HITPOINTS = 260
HEALTH_PERCENT = 75

# (area effect row, offset along the width, offset along the length toward the enemy side)
CONTAINERS = (
    ("SkeletonBalloonEvoDummyAeO_EXTRA", -350, 450),
    ("SkeletonBalloonEvoDummyAeO_DEATH", 350, 0),
)
CONTAINER_RADIUS = 2000
CONTAINER_BASE_DAMAGE = 64
CONTAINER_PUSHBACK = 1000
# The hit and the life-end spawn run on the container's 13th update: LifeDuration 600 / 50 + 1.
CONTAINER_FIRE_TICKS = 600 // 50 + 1

SKELETON = "Skeleton"
SKELETON_COUNT = 7
SKELETON_RING = 1480
SKELETON_DEPLOY_MS = 500

_STATE = "evo_skeleton_barrel"
_PENDING = "_evo_skeleton_barrel_containers"


def evolved_hitpoints(level):
    """The evolved barrel's hit points at a level (Common curve): 665 at level 11."""
    return _stat(BASE_HITPOINTS, level, COMMON, 2)


def container_damage(level):
    """One container's damage at a level: 163 at level 11."""
    return _stat(CONTAINER_BASE_DAMAGE, level, COMMON, 1)


def container_point(side, x, y, index):
    """Where container ``index`` lands for a barrel of ``side`` standing at (x, y)."""
    _, dx, dy = CONTAINERS[index]
    return x + dx, (y + dy) if side == 0 else (y - dy)


def is_evolved(unit):
    return getattr(unit, _STATE, None) is not None


def _pending(battle):
    pending = getattr(battle, _PENDING, None)
    if pending is None:
        pending = []
        setattr(battle, _PENDING, pending)
    return pending


def on_deploy(battle, unit):
    """Marks a freshly made barrel as evolved: its two balloons, its health trigger, its HP.

    While the generator does not yet emit the ``SkeletonBalloon_EV1`` row the body is built from the
    base row, so its hit points are raised to the evolved row's here (a full body stays full).
    """
    setattr(unit, _STATE, {"balloons_left": len(CONTAINERS), "trigger_armed": True})
    if unit.hp is not None and unit.row != EVOLVED_ROW:
        hp = evolved_hitpoints(unit.level)
        unit.hp.maximum = hp
        unit.hp.hit_points = hp
        unit.hp.team_pools = [hp, hp]
        unit.view.hit_points = hp
        unit.last_hp_seen = hp


def is_kamikazing(unit):
    """The ``is_kamikazing`` variable: the barrel has started its kamikaze hit or drain."""
    if not getattr(unit, "kamikaze", False):
        return False
    return bool(getattr(unit.target, "hit_started", False)) or getattr(unit, "decay_step", 0) > 0


def _drop(battle, unit, state):
    """Drops the container of the balloons left, at its offsets, and counts one balloon off."""
    index = len(CONTAINERS) - state["balloons_left"]
    x, y = container_point(unit.side, unit.entity.x, unit.entity.y, index)
    _pending(battle).append({
        "fire_tick": battle.tick + CONTAINER_FIRE_TICKS,
        "row": CONTAINERS[index][0],
        "x": x,
        "y": y,
        "side": unit.side,
        "level": unit.level,
        "owner": unit,
        "dropped_tick": battle.tick,
        "owner_alive": not unit.dead,
    })
    state["balloons_left"] -= 1


def check_health(battle, unit):
    """The 75% trigger: drops the first container once, unless the kamikaze stopped it."""
    state = getattr(unit, _STATE, None)
    if state is None or not state["trigger_armed"] or unit.dead or unit.hp is None:
        return
    if is_kamikazing(unit):
        state["trigger_armed"] = False  # ForceStopIfTrue: the run ends for good.
        return
    if unit.hp.hit_points <= 0:
        return
    if HEALTH_PERCENT * unit.hp.maximum >= unit.hp.hit_points * 100:
        state["trigger_armed"] = False
        if state["balloons_left"] > 0:
            _drop(battle, unit, state)


def on_death(battle, unit):
    """The death action: every balloon left drops in turn. True: the base death spawn is replaced."""
    state = getattr(unit, _STATE, None)
    if state is None:
        return False
    state["trigger_armed"] = False
    while state["balloons_left"] > 0:
        _drop(battle, unit, state)
    return True


def _area_owner(battle, side, fallback):
    """Who the area's victims are validated against: the side's king tower, as the engine owns a
    spell's projectile (``Battle._spawn``), since the area hits air and ground whatever its maker
    attacks (the barrel and the Cannon attack ground only)."""
    king = battle.find_king(side)
    return king if king is not None else fallback


def _fire(battle, container):
    x, y = container["x"], container["y"]
    owner = container["owner"]
    damage = container_damage(container["level"])
    area_owner = _area_owner(battle, container["side"], owner)
    outcome = battle.deal_area_damage(area_owner, x, y, CONTAINER_RADIUS, damage, damage,
                                      battle._new_id(), True, True)
    for victim in outcome.victims:
        target = battle.view_unit(victim)
        if target is not None and not target.dead and not target.entity.building:
            battle._push_unit(target, x, y, CONTAINER_PUSHBACK)
    # SkeletonBalloonDeathSpawn from the container's point, on the engine's own ring.
    source = SimpleNamespace(card="SkeletonContainer", row="SkeletonContainer",
                             entity=SimpleNamespace(x=x, y=y), side=container["side"],
                             level=container["level"], is_clone=False)
    battle._queue_children(source, SKELETON, SKELETON_COUNT, SKELETON_RING,
                           SKELETON_DEPLOY_MS, push_back=True, immune=False)
    container["fired_tick"] = battle.tick
    fired = getattr(battle, "evo_skeleton_barrel_fired", None)
    if fired is None:
        fired = []
        battle.evo_skeleton_barrel_fired = fired
    fired.append(container)


def on_tick(battle):
    """Runs at the start of a step: each live evolved barrel's health trigger, then due containers."""
    for unit in units_having(battle.units, _STATE):
        if not unit.dead and not unit.removed:
            check_health(battle, unit)
    pending = _pending(battle)
    if not pending:
        return
    due = [c for c in pending if c["fire_tick"] <= battle.tick]
    if not due:
        return
    pending[:] = [c for c in pending if c["fire_tick"] > battle.tick]
    for container in due:
        _fire(battle, container)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_tick=on_tick, on_death=on_death)
