"""Special attacks the shipped rows describe and the engine did not model: the Hunter's
ten-bullet volley, the Fisherman's hook and the Phoenix's death fireball, egg and rebirth.

the development notes items 9, 10 and 11 (sections 5.1-5.3). The engine reads none of the
columns involved (``multiple_projectiles``, ``scatter``, ``projectile_special``,
``drag_*``, ``death_spawn_projectile``), so this module carries all of it and the engine
reaches it through four small hooks:

* ``on_register(battle, unit)`` - every unit as it joins the battle: arms the Fisherman's
  special attack (SpecialRange / SpecialMinRange / SpecialLoadTime) on its targeting.
* ``on_launch(battle, unit, target, sequence_index, special)`` - every projectile hit;
  answers True when this module launched the hit (the volley, the hook) and the engine's
  single projectile must not be made.
* ``on_death(battle, unit)`` - every death slot: the Phoenix's death fireball.
* ``end_of_tick(battle)`` - once a tick, after the unit loop and the tick's first cleanup:
  the projectile pass of this module's projectiles, the egg's hatch timer.

Every number is read from the shipped 16.635.8 rows (src/crsim/data/tables/*.toml), never
from the generated ``card_data_all`` (which still carries an older FishermanProjectile
slow and the PhoenixEgg 4300 ms spawn start). Real-game sources:

* Hunter: 10 bullets a hit, 84 a bullet at level 11 (33 base), 2.2 s hit speed, range 4,
  projectile range 6.5, projectile speed 550 (Fandom wiki "Hunter", rev 2026-11-17, and the
  wiki cards table rev 2026-11-29; src/crsim/data/real_game/real_game_stats.json).
* Fisherman: "Hook Time 1.3 sec, Hook Range 3.5-7, Hook Projectile Speed 800", ground
  targets only (wiki "Fisherman", rev 2026-11-14). The wiki intro's 35 % slow is not in the
  shipped FishermanProjectile row (no TargetBuff), so no slow is applied.
* Phoenix: 163 death damage at level 11, egg 317 HP for 3.8 s, the reborn Phoenix 1052 HP
  (wiki "Phoenix" rev 2026-11-01 and the cards table). The real ladder recording
  src/crsim/tests/data/replays/real_ladder.jsonl.gz (level-16 Phoenix, id 5000018) shows
  the timeline: last frame 883, egg (507 HP) in frame 885 at the death point, the reborn
  PhoenixNoRespawn (1680 HP) in frame 961 at +1100 along the length, the egg gone in frame
  962, the reborn body walking from frame 976.

Implementation detail follows crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
(ProjectileLauncher.launch/launchOne/lineOffset, ProjectileEntity.place/aim,
ProjectileFlight.fly/hook/dragOwner/arrive, BattleWorld.cellPass/registrationPass,
HitQueue.travellingHit, EntityDeaths.deathProjectiles, CharacterSpawns.liveSpawn,
SpawnPlacement.position, SpawnPassable.passable).
"""

import glob
import os
import tomllib

from . import state as S
from .entity import SpatialQuery, has_flag
from .fixedmath import div, div_or_zero, guarded_distance, normalize, rotate1024

TICK_MS = 50
TABLES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tables")

# crforge BattleWorld.HOOK_PULL_SPEED_FLOOR / MIN_HOOK_SPEED_FLOOR: the least speed column a
# hooked troop's pull and a hook's own drag scale the drag speed by, as a percentage.
HOOK_PULL_SPEED_FLOOR = 60
MIN_HOOK_SPEED_FLOOR = 30
# CharacterEntity.startSpawnImmunity: a spawned child refuses character askers until its
# state visit has counted past the attack-finish time, the sixth visit.
SPAWN_IMMUNE_VISITS = 6

# --- the shipped rows ------------------------------------------------------------------

_ROWS = None


def _load_rows():
    rows = {}
    for path in sorted(glob.glob(os.path.join(TABLES_DIR, "*.toml"))):
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        for kind, entries in data.items():
            if not isinstance(entries, dict):
                continue
            for name, columns in entries.items():
                if isinstance(columns, dict):
                    rows.setdefault("%s.%s" % (kind, name), columns)
    return rows


def row(kind, name):
    """The shipped row ``[KIND.name]`` as its columns, or an empty dict."""
    global _ROWS
    if _ROWS is None:
        _ROWS = _load_rows()
    if not name:
        return {}
    return _ROWS.get("%s.%s" % (kind, name), {})


def character(name):
    return row("CHARACTER", name)


# The rows each battle.py hook acts on, so a battle without them pays one set lookup per
# registration, projectile hit and death, and never loads the tables.
# test_special_attacks.TestShippedRows.test_hook_row_sets_match_the_tables derives them
# from the shipped rows:
# * REGISTER_ROWS - a ProjectileSpecial with a SpecialRange (the Fisherman);
# * LAUNCH_ROWS - those, and MultipleProjectiles >= 2 with a colliding projectile that has
#   a ProjectileRadius (the Hunter; the Princess's five arrows do not collide);
# * DEATH_ROWS - a DeathSpawnProjectile whose projectile is a plain area impact
#   (SuperLavaHound's FireWallProjectile chains moving projectiles, not modelled here).
REGISTER_ROWS = frozenset({"Fisherman"})
LAUNCH_ROWS = frozenset({"Fisherman", "Hunter"})
DEATH_ROWS = frozenset({"GoblinDemolisher", "GoblinDemolisher_kamikaze_form", "Phoenix"})


def hook_rows_from_tables():
    """(REGISTER_ROWS, LAUNCH_ROWS, DEATH_ROWS) as the shipped tables define them."""
    if _ROWS is None:
        row("CHARACTER", "Knight")
    register, launch, death = set(), set(), set()
    for key, data in _ROWS.items():
        kind, _, name = key.partition(".")
        if kind != "CHARACTER":
            continue
        if data.get("ProjectileSpecial") and data.get("SpecialRange"):
            register.add(name)
            if projectile(data["ProjectileSpecial"]).get("DragBackSpeed", 0) >= 1:
                launch.add(name)
        regular = projectile(data.get("Projectile"))
        if ((data.get("MultipleProjectiles", 0) or 0) >= 2 and regular.get("CheckCollisions")
                and (regular.get("ProjectileRadius", 0) or 0) >= 1):
            launch.add(name)
        dying = projectile(data.get("DeathSpawnProjectile"))
        if (data.get("DeathSpawnProjectile") and not dying.get("SpawnProjectile")
                and not dying.get("SpawnChain")):
            death.add(name)
    return frozenset(register), frozenset(launch), frozenset(death)


def projectile(name):
    return row("PROJECTILE", name)


def _stat(base, level, rarity_name, mode):
    from .battle import _rarity, _stat as stat  # lazy: battle imports this module
    return stat(base, level, _rarity(rarity_name), mode)


# --- per-battle state --------------------------------------------------------------------

class _State:
    __slots__ = ("bullets", "hooks", "fireballs", "eggs", "halves", "log")

    def __init__(self):
        self.bullets = []
        self.hooks = []
        self.fireballs = []
        self.eggs = []
        self.halves = []     # [a HALF_HEALTH_FORMS body, when it changes or None]
        # What happened, in order, for tests and the event fold: (tick, kind, payload).
        self.log = []


def state(battle):
    found = getattr(battle, "special_attacks_state", None)
    if found is None:
        found = _State()
        battle.special_attacks_state = found
    return found


def _alive(unit):
    return (unit is not None and not unit.dead and not unit.removed
            and (unit.hp is None or unit.hp.hit_points > 0))


def _unit_of(battle, view):
    return None if view is None else battle.view_unit(view)


# --- hook 1: registration ----------------------------------------------------------------

def on_register(battle, unit):
    """Arms a row's special attack on its targeting: the Fisherman's hook.

    The targeting visit already ports crforge's special load (targeting.py, the
    ``special_load_pending`` block); it only needs the row's columns, which
    ``TargetingConfig.for_unit`` does not read.
    """
    data = character(unit.row)
    special = data.get("ProjectileSpecial")
    if not special or not data.get("SpecialRange"):
        return
    config = unit.config.copy(
        special_range=data.get("SpecialRange", 0),
        special_min_range=data.get("SpecialMinRange", 0),
        special_load_time=data.get("SpecialLoadTime", 0),
        has_special_projectile=True)
    unit.config = config
    unit.target.config = config
    unit.view.config = config


# --- hook 2: a hit's projectiles ---------------------------------------------------------

def on_launch(battle, unit, target, sequence_index=-1, special=False):
    """Launches the hit's projectiles when this module models them; True when it did."""
    data = character(unit.row)
    if special and data.get("ProjectileSpecial"):
        hook_row = projectile(data["ProjectileSpecial"])
        if hook_row.get("DragBackSpeed", 0) >= 1:
            _launch_hook(battle, unit, target, data, hook_row)
            return True
    count = data.get("MultipleProjectiles", 0) or 0
    regular = projectile(data.get("Projectile"))
    if count >= 2 and regular.get("CheckCollisions") and regular.get("ProjectileRadius", 0) >= 1:
        _launch_volley(battle, unit, target, sequence_index, data)
        return True
    return False


class Bullet:
    """One projectile of a volley that flies to a point and stops at its first collision."""

    __slots__ = ("id", "name", "owner", "side", "x", "y", "aim_x", "aim_y", "start_x",
                 "start_y", "speed", "radius", "extra_radius", "delay_ms", "damage",
                 "tower_damage", "hits_air", "hits_ground", "only_enemies", "hit_ids",
                 "group", "born_tick", "done", "pushback")

    def to_dict(self):
        return {"id": self.id, "kind": "projectile", "card": self.name,
                "player": self.side, "x": self.x, "y": self.y}


class _Group:
    """A volley's group: an entity its queued damage dooms is passed by the rest of it."""

    __slots__ = ("doomed",)

    def __init__(self):
        self.doomed = set()


def _launch_volley(battle, unit, target, sequence_index, data):
    """crforge ProjectileLauncher.launch for a MultipleProjectiles row (the Hunter).

    Projectile k > 0 first draws a distance in [spread/4, spread) and turns it by k shares
    of the circle; a custom first projectile without a radius and a Line scatter then
    throws that point away and fans bullet k about the line to the target, (k+1)/2 steps
    of spread/count degrees, alternately to each side. Every bullet starts the row's
    ProjectileStartRadius along the line to the target's centre and aims ProjectileRange
    from the shooter; each draws its RandomDelay; each runs its registration pass at once,
    its body widened by ProjectileStartExtraRadius.
    """
    s = state(battle)
    rng = battle.random
    regular_name = data.get("Projectile")
    first_name = data.get("CustomFirstProjectile")
    regular = projectile(regular_name)
    first = projectile(first_name) if first_name else None
    count = max(data.get("MultipleProjectiles", 0) or 0, 1)
    spread = data.get("AreaDamageRadius", 0) or 0
    step = 360 // count
    quarter = spread >> 2
    angle_base = 0 if sequence_index == -1 else sequence_index * 90 - 45
    t = unit.target
    target_unit = _unit_of(battle, target)
    group = _Group() if data.get("GroupProjectiles") else None
    for k in range(count):
        name = first_name if (first is not None and k == 0) else regular_name
        prow = first if (first is not None and k == 0) else regular
        offset = [0, 0]
        if k != 0:
            offset[0] = rng.next(spread - quarter) + quarter
            rotate1024(offset, step * k)
            if first is not None and (first.get("Radius", 0) or 0) == 0:
                scatter = first.get("Scatter")
                if scatter == "Circle":
                    rotate1024(offset, rng.next(step))
                elif scatter == "Line":
                    fan = (k + 1) >> 1 if (k & 1) else -((k + 1) >> 1)
                    offset = _line_offset(unit, t, target_unit, div(fan * spread, count))
        hx = t.last_reference_x + offset[0]
        hy = t.last_reference_y + offset[1]
        bullet = _make_bullet(battle, unit, name, prow, target_unit, hx, hy, angle_base)
        bullet.group = group
        # ProjectileEntity.launch: a row with a random delay draws it below its bound.
        delay = prow.get("RandomDelay", 0) or 0
        bullet.delay_ms = rng.next(delay) if delay >= 1 else 0
        s.bullets.append(bullet)
        s.log.append((battle.tick, "bullet_launched", bullet.id))
        # BattleWorld.registrationPass: the body hits what it covers where it starts, widened
        # by the start radius, whatever delay it then waits.
        _cell_pass(battle, bullet, bullet.x, bullet.y, bullet.extra_radius)


def _line_offset(unit, t, target_unit, degrees):
    """crforge ProjectileLauncher.lineOffset."""
    own = unit.entity
    if target_unit is None:
        ahead = [own.dir_x, own.dir_y]
        normalize(ahead, unit.config.range)
        t.last_reference_x = own.x + ahead[0]
        t.last_reference_y = own.y + ahead[1]
        vec = [own.dir_x, own.dir_y]
        rotate1024(vec, degrees)
        return [own.x - t.last_reference_x + vec[0], own.y - t.last_reference_y + vec[1]]
    aimed = target_unit.entity
    vec = [aimed.x - own.x, aimed.y - own.y]
    rotate1024(vec, degrees)
    return [vec[0] + own.x - aimed.x, vec[1] + own.y - aimed.y]


def _make_bullet(battle, unit, name, prow, target_unit, hx, hy, angle_base):
    """launchOne then ProjectileEntity.place/aim for a body that flies to a point."""
    data = character(unit.row)
    ox, oy = unit.entity.x, unit.entity.y
    radius = data.get("ProjectileStartRadius", 0) or 0
    dx, dy = hx - ox, hy - oy
    if (data.get("MultipleProjectiles", 0) or 0) >= 1 and target_unit is not None \
            and prow.get("CheckCollisions"):
        dx = target_unit.entity.x - ox
        dy = target_unit.entity.y - oy
    length = guarded_distance(dx, dy)
    if length != 0:
        dx = div(dx * radius, length)
        dy = div(dy * radius, length)
    if angle_base != 0:
        a = -dy if angle_base < 0 else dy
        b = -dx if angle_base >= 0 else dx
        dx += (a + (1 if a < 0 else 0)) >> 1
        dy += (b + (1 if b < 0 else 0)) >> 1
    y_offset = data.get("ProjectileYOffset", 0) or 0
    if unit.side != 0:
        y_offset = -y_offset
    b = Bullet()
    b.id = battle._new_id()
    b.name = name
    b.owner = unit
    b.side = unit.side
    b.x = ox + dx
    b.y = y_offset + dy + oy
    b.start_x, b.start_y = b.x, b.y
    # aim(): a body that flies to a point aims its range from the shooter toward the hit
    # position and forgets its target.
    vec = [hx - ox, hy - oy]
    normalize(vec, prow.get("ProjectileRange", 0) or 0)
    b.aim_x = ox + vec[0]
    b.aim_y = oy + vec[1]
    b.speed = prow.get("Speed", 0) or 0
    b.radius = prow.get("ProjectileRadius", 0) or 0
    b.extra_radius = prow.get("ProjectileStartExtraRadius", 0) or 0
    b.damage = _stat(prow.get("Damage", 0) or 0, unit.level, name, 1)
    percent = prow.get("CrownTowerDamagePercent", 0) or 0
    b.tower_damage = ((max(percent, -100) + 100) * b.damage + 99) // 100
    b.hits_air = bool(prow.get("AoeToAir"))
    b.hits_ground = bool(prow.get("AoeToGround"))
    b.only_enemies = bool(prow.get("OnlyEnemies"))
    b.pushback = prow.get("Pushback", 0) or 0
    b.hit_ids = set()
    b.group = None
    b.born_tick = battle.tick
    b.done = False
    b.delay_ms = 0
    return b


def _found(battle, x, y, radius):
    """The index's entities in reach, in its order; the live units when the pool is spent."""
    index = battle.index
    result = index.query(SpatialQuery(x, y, radius, 0, False, True))
    if result is None:
        return [u.entity for u in battle.units]
    found = list(result)
    index.release(result)
    return found


def _cell_pass(battle, bullet, x, y, extra):
    """BattleWorld.cellPass: the travelling hit on each entity the body covers, until a hit
    finishes a projectile that stops at collisions."""
    from .battle import UnitDamageQueries
    from .combat import DamageApplication
    from .entity import untouchable
    radius = bullet.radius + extra
    for entity in _found(battle, x, y, radius):
        victim = battle.views.get(id(entity))
        if victim is None or victim.dead or victim.removed:
            continue
        # The index lists by bucket; its circle is the entity's radius plus the body's.
        reach = entity.collision_radius + radius
        if (entity.x - x) ** 2 + (entity.y - y) ** 2 >= reach * reach:
            continue
        # HitQueue.travellingHit
        if bullet.only_enemies and (victim.side & 1) == (bullet.side & 1):
            continue
        if victim.id in bullet.hit_ids:
            continue
        if bullet.group is not None and victim.id in bullet.group.doomed:
            continue
        if victim.kind == "troop" and (has_flag(entity, "NO_CHECKCOLLISIONS") or entity.attached):
            continue
        if entity.state == S.DASHING and entity.dash_immune_to_damage_time > 0:
            continue
        if untouchable(entity) and entity.state != S.SPAWN_PATHFIND:
            bullet.hit_ids.add(victim.id)
            continue
        if not bullet.hits_air and entity.air:
            continue
        if not bullet.hits_ground and not entity.air:
            continue
        if not bullet.hits_air and entity.state == S.JUMPING:
            continue
        if victim.hp is None:
            continue
        crown = victim.kind in ("king", "princess")
        damage = bullet.tower_damage if crown else bullet.damage
        standing = victim.hp.hit_points >= 1
        bullet.hit_ids.add(victim.id)
        battle.hit_id += 1
        queries = UnitDamageQueries(victim, bullet.owner, battle.hit_id)
        result = DamageApplication.damage(victim.hp, damage, 0, entity.x - x, entity.y - y,
                                          queries)
        state(battle).log.append((battle.tick, "bullet_hit", (bullet.id, victim.id, damage)))
        if result.died:
            battle.on_death(victim)
        if bullet.group is not None and victim.hp.hit_points <= 0:
            bullet.group.doomed.add(victim.id)
        if bullet.pushback >= 1:
            battle._push_unit(victim, bullet.x, bullet.y, bullet.pushback)
        if standing:
            bullet.done = True
            return True
    return False


def _fly_bullet(battle, bullet):
    """ProjectileFlight.fly for a body that flies to a point and stops at collisions."""
    if bullet.delay_ms >= 1:
        bullet.delay_ms = max(bullet.delay_ms, TICK_MS) - TICK_MS
        return
    remaining = guarded_distance(bullet.x - bullet.aim_x, bullet.y - bullet.aim_y)
    if remaining <= bullet.speed:
        # arrive(): a projectile that stops at collisions and reached its aim without one is
        # released where it stands, without an impact.
        bullet.done = True
        return
    bullet.x = div_or_zero((bullet.aim_x - bullet.x) * bullet.speed, remaining) + bullet.x
    bullet.y = div_or_zero((bullet.aim_y - bullet.y) * bullet.speed, remaining) + bullet.y
    _cell_pass(battle, bullet, bullet.x, bullet.y, 0)


# --- the Fisherman's hook ----------------------------------------------------------------

class Hook:
    """A hooking projectile: out to its target, then back with it, or dragging its owner."""

    __slots__ = ("id", "name", "owner", "target", "side", "x", "y", "aim_x", "aim_y",
                 "start_x", "start_y", "speed", "drag_back_speed", "drag_self_speed",
                 "drag_margin", "attractor", "homing", "homing_target", "homing_time_ms",
                 "hooked", "drags_owner", "born_tick", "done", "owner_hold",
                 "target_hold", "launch_tick", "hook_tick", "end_tick")

    def to_dict(self):
        return {"id": self.id, "kind": "projectile", "card": self.name,
                "player": self.side, "x": self.x, "y": self.y}


def _launch_hook(battle, unit, target, data, hook_row):
    """launchOne + place for the special projectile (one, no volley), and the owner's hold."""
    target_unit = _unit_of(battle, target)
    if target_unit is None:
        return
    t = unit.target
    ox, oy = unit.entity.x, unit.entity.y
    hx, hy = t.last_reference_x, t.last_reference_y
    radius = data.get("ProjectileStartRadius", 0) or 0
    dx, dy = hx - ox, hy - oy
    length = guarded_distance(dx, dy)
    if length != 0:
        dx = div(dx * radius, length)
        dy = div(dy * radius, length)
    h = Hook()
    h.id = battle._new_id()
    h.name = data["ProjectileSpecial"]
    h.owner = unit
    h.target = target_unit
    h.side = unit.side
    h.x, h.y = ox + dx, oy + dy
    h.start_x, h.start_y = h.x, h.y
    h.aim_x, h.aim_y = hx, hy
    h.speed = hook_row.get("Speed", 0) or 0
    h.drag_back_speed = hook_row.get("DragBackSpeed", 0) or 0
    h.drag_self_speed = hook_row.get("DragSelfSpeed", 0) or 0
    h.drag_margin = hook_row.get("DragMargin", 0) or 0
    h.attractor = bool(hook_row.get("DragBackAsAttractor"))
    h.homing = bool(hook_row.get("Homing"))
    h.homing_target = None
    h.homing_time_ms = 0
    homing_time = hook_row.get("HomingTime", 0) or 0
    if homing_time >= 1:
        far = guarded_distance(target_unit.entity.x - h.start_x, target_unit.entity.y - h.start_y)
        if far > (hook_row.get("HomingMinDistance", 0) or 0):
            h.homing_target = target_unit
            h.homing_time_ms = homing_time
            # A limited-time homing projectile measures its flight from the launcher.
            h.start_x, h.start_y = ox, oy
    h.hooked = False
    h.drags_owner = False
    h.born_tick = battle.tick
    h.launch_tick = battle.tick
    h.hook_tick = None
    h.end_tick = None
    h.done = False
    h.target_hold = None
    # WorldEntity.hold: the owner's targeting visit returns early until the hook has left.
    h.owner_hold = unit.target.visit_suspended
    unit.target.visit_suspended = True
    s = state(battle)
    s.hooks.append(h)
    s.log.append((battle.tick, "hook_launched", (h.id, unit.id, target_unit.id)))


def _release_hook(battle, h):
    """The hook leaves the battle: its owner's hold ends, what it pulled stands, a waiting
    owner walks again (CharacterEntity/WorldEntity.entityRemoved, BattleWorld.hookEnded)."""
    if h.done:
        return
    h.done = True
    h.end_tick = battle.tick
    owner = h.owner
    if owner is not None and not owner.dead:
        owner.target.visit_suspended = h.owner_hold
        if owner.entity.state in (S.COMPONENTS_DISABLED, S.FOLLOWING_REMOVED_BUILDING):
            owner.entity.state = S.MOVING
    target = h.target
    if target is not None and not target.dead and h.target_hold is not None:
        target.target.visit_suspended = h.target_hold
        if target.entity.state == S.FOLLOWING_REMOVED:
            target.entity.state = S.STANDING
    state(battle).log.append((battle.tick, "hook_released", h.id))


def _owner_lost(battle, h):
    owner = h.owner
    return (owner is None or not _alive(owner)
            or owner.stun_until_ms > battle.time_ms
            or not owner.target.targeting_component_active)


def _do_hook(battle, h):
    """ProjectileFlight.hook: turn around at the target, pull it back or drag the owner."""
    owner, target = h.owner, h.target
    h.aim_x, h.aim_y = owner.entity.x, owner.entity.y
    h.start_x, h.start_y = h.x, h.y
    h.hooked = True
    h.hook_tick = battle.tick
    if target.view.building():
        owner.entity.state = S.FOLLOWING_REMOVED_BUILDING
    else:
        if target.entity.state == S.JUMPING:
            target.entity.z = 0
        h.target_hold = target.target.visit_suspended
        target.target.visit_suspended = True
        target.entity.state = S.FOLLOWING_REMOVED
        # Its components off, the owner waits where it stands for the pull: movement.py
        # skips the movement visit in the hook's states.
        owner.entity.state = S.COMPONENTS_DISABLED
    vec = [h.aim_x - h.start_x, h.aim_y - h.start_y]
    radii = target.view.radius() + owner.view.radius()
    length = guarded_distance(vec[0], vec[1])
    normalize(vec, length - h.drag_margin - radii)
    h.aim_x, h.aim_y = vec[0] + h.start_x, vec[1] + h.start_y
    state(battle).log.append((battle.tick, "hooked", (h.id, target.id)))
    # impact(): FishermanProjectile has no damage, radius, buff or spawn.


def _drag_owner(battle, h):
    """ProjectileFlight.dragOwner: the hook on a building stands and moves its owner."""
    owner, target = h.owner, h.target
    ox, oy = owner.entity.x, owner.entity.y
    gap = guarded_distance(h.x - ox, h.y - oy)
    reach = owner.view.radius() + (target.view.radius() if target is not None else 0)
    if gap <= reach:
        _release_hook(battle, h)
        return
    step = h.drag_back_speed
    if target is not None and h.attractor:
        step = (h.drag_self_speed if target.view.building()
                else max(target.speed_config.speed, MIN_HOOK_SPEED_FLOOR) * step // 100)
    owner.entity.x = div_or_zero(step * (h.x - ox), gap) + ox
    owner.entity.y = div_or_zero(step * (h.y - oy), gap) + oy
    owner.entity.z = 0


def _fly_hook(battle, h):
    """ProjectileFlight.fly for a hooking projectile."""
    if h.homing_time_ms >= 1:
        if not _alive(h.homing_target):
            h.homing_time_ms = 0
        else:
            h.aim_x, h.aim_y = h.homing_target.entity.x, h.homing_target.entity.y
            h.homing_time_ms -= TICK_MS
    if _owner_lost(battle, h) or not _alive(h.target):
        _release_hook(battle, h)
        return
    if not h.hooked and h.homing:
        h.aim_x, h.aim_y = h.target.entity.x, h.target.entity.y
    remaining = guarded_distance(h.x - h.aim_x, h.y - h.aim_y)
    speed = h.drag_back_speed if h.hooked else h.speed
    drags_owner = False
    if h.hooked:
        if h.owner.entity.state == S.FOLLOWING_REMOVED_BUILDING:
            speed = 0
            drags_owner = True
        elif h.attractor:
            speed = max(h.target.speed_config.speed, HOOK_PULL_SPEED_FLOOR) * speed // 100
    if remaining <= speed:
        if h.hooked:
            # Back short of its owner: released where it stands.
            _release_hook(battle, h)
        else:
            h.x, h.y = h.aim_x, h.aim_y
            _do_hook(battle, h)
    elif drags_owner:
        _drag_owner(battle, h)
    else:
        h.x = div_or_zero((h.aim_x - h.x) * speed, remaining) + h.x
        h.y = div_or_zero((h.aim_y - h.y) * speed, remaining) + h.y


def _follow(battle, h):
    """The pulled target's state visit puts it where the hook is (before the hook's step)."""
    if not h.hooked or h.done:
        return
    target = h.target
    if (target is not None and _alive(target)
            and target.entity.state == S.FOLLOWING_REMOVED):
        target.entity.x, target.entity.y = h.x, h.y
        target.entity.z = 0


# --- hook 3: the death slot --------------------------------------------------------------

class Fireball:
    __slots__ = ("id", "name", "owner", "side", "x", "y", "level", "launch_tick",
                 "is_clone")

    def to_dict(self):
        return {"id": self.id, "kind": "projectile", "card": self.name,
                "player": self.side, "x": self.x, "y": self.y}


def on_death(battle, unit):
    """EntityDeaths.deathProjectiles: a row with a DeathSpawnProjectile launches it from its
    point and height, aimed (with no spawn radius - the Phoenix) at its own start."""
    data = character(unit.row)
    name = data.get("DeathSpawnProjectile")
    if not name:
        return
    count = max(data.get("DeathSpawnCount", 0) or 0, 1)
    radius = data.get("SpawnRadius", 0) or 0
    if radius:
        # A ring of death projectiles; no shipped live row carries one.
        raise NotImplementedError("%s launches %s on a ring, not modelled" % (unit.row, name))
    s = state(battle)
    for _ in range(count):
        f = Fireball()
        f.id = battle._new_id()
        f.name = name
        f.owner = unit
        f.side = unit.side
        f.x, f.y = unit.entity.x, unit.entity.y
        f.level = unit.level
        f.launch_tick = battle.tick
        f.is_clone = bool(getattr(unit, "is_clone", False))
        s.fireballs.append(f)
        s.log.append((battle.tick, "death_projectile", (f.id, unit.id, name)))


def _land_fireball(battle, f):
    """The arrival at its own start on its first flight step, its area impact and pushback,
    then the impact's character spawn on the point (CharacterSpawns.impactSpawn)."""
    from .combat import crown_tower_damage
    prow = projectile(f.name)
    damage = _stat(prow.get("Damage", 0) or 0, f.level, f.name, 1)
    tower = crown_tower_damage(prow.get("CrownTowerDamagePercent", 0) or 0, damage)
    radius = prow.get("Radius", 0) or 0
    if radius >= 1:
        outcome = battle.deal_area_damage(
            f.owner, f.x, f.y, radius, damage, tower, battle._new_id(),
            bool(prow.get("AoeToAir")), bool(prow.get("AoeToGround", True)))
        push = prow.get("Pushback", 0) or 0
        if push and outcome is not None:
            for victim in outcome.victims:
                hit = battle.view_unit(victim)
                if hit is not None and not hit.dead:
                    battle._push_unit(hit, f.x, f.y, push)
    child_name = prow.get("SpawnCharacter")
    if not child_name:
        return
    from .tilemap import CELL_UNITS
    from .battle import HEIGHT, WIDTH
    count = max(prow.get("SpawnCharacterCount", 0) or 0, 1)
    if count != 1:
        raise NotImplementedError("%s spawns %d characters, not modelled" % (f.name, count))
    x = max(250, min(WIDTH * CELL_UNITS - 250, f.x))
    y = max(250, min(HEIGHT * CELL_UNITS - 250, f.y))
    deploy = prow.get("SpawnCharacterDeployTime", 0) or 0
    before = len(battle.units)
    battle._spawn(f.side, child_name, x, y, level=f.level, deploy_ms=deploy)
    for egg in battle.units[before:]:
        if f.is_clone:
            battle._mark_clone(egg)
        _adopt_egg(battle, egg)
    state(battle).log.append((battle.tick, "fireball_landed", (f.id, damage)))


def _adopt_egg(battle, egg):
    """A spawner row with a limit (the PhoenixEgg): this module runs its timer from the shipped
    SpawnStartTime and places its child as CharacterSpawns.liveSpawn does."""
    data = character(egg.row)
    if not data.get("SpawnCharacter") or not data.get("SpawnLimit"):
        return
    # The engine's own spawner block (battle.py) places the child on a 500-unit ring, not
    # in front; this module owns the egg instead. The block runs only for a unit with a
    # spawn_child, so clearing it keeps the engine from hatching the egg a second time.
    egg.spawn_child = None
    entity = egg.entity
    for tag in str(data.get("GameTagsToSet", "")).split(","):
        bit = getattr(entity.flag_bits, tag.strip().lower(), 0) if tag.strip() else 0
        entity.flags |= bit
    if data.get("UntargetableWhenSpawned"):
        egg.view.acceptance = _EggAcceptance(egg)
    egg.special_immune_visits = 0
    egg.special_spawn_elapsed = 0
    egg.special_spawns_left = data.get("SpawnLimit", 0) or 0
    egg.special_born_tick = battle.tick
    egg.special_destroy_pending = False
    state(battle).eggs.append(egg)
    state(battle).log.append((battle.tick, "egg", egg.id))


class _EggAcceptance:
    """CharacterEntity.startSpawnImmunity / accepts: until its sixth state visit the egg
    refuses every character asker (and an asker-less query). An object, not a closure,
    so a deep-copied battle (Bridge.fork) asks its own egg."""

    __slots__ = ("egg",)

    def __init__(self, egg):
        self.egg = egg

    def __call__(self, asker, area_query):
        from .targeting import TYPE_CHARACTER
        if self.egg.special_immune_visits < SPAWN_IMMUNE_VISITS:
            return not (asker is None or asker.type == TYPE_CHARACTER)
        return True


def live_projectiles(battle):
    """This module's bullets, hooks and fireballs in flight, for observers (each has
    ``id``, ``name``, ``owner``, ``side``, ``x``, ``y``, ``to_dict()``)."""
    s = battle.special_attacks_state
    if s is None:
        return ()
    return [p for p in s.bullets + s.hooks if not p.done] + list(s.fireballs)


def _passable(battle, x, y, radius):
    """SpawnPassable.passable: the unit square below-left of the point, inside the arena and
    off the water."""
    from .tilemap import CELL_UNITS
    from .battle import HEIGHT, WIDTH
    r = radius if radius < 1 else 1
    low_x, low_y = x - r, y - r
    if low_x < 0 or low_y < 0:
        return False
    high_x, high_y = r + x, r + y
    if high_x >= WIDTH * CELL_UNITS or high_y >= HEIGHT * CELL_UNITS:
        return False
    for column in range(low_x // CELL_UNITS, (high_x - 1) // CELL_UNITS + 1):
        for row_ in range(low_y // CELL_UNITS, (high_y - 1) // CELL_UNITS + 1):
            if column >= WIDTH or row_ >= HEIGHT or battle.grid.water(column, row_):
                return False
    return True


def in_front(battle, x, y, reach, team, child_radius):
    """SpawnPlacement.position with no ring: the parent's and child's radii toward the
    enemy, mirrored right of the middle, at the first quarter turn the test accepts."""
    from .tilemap import CELL_UNITS
    from .battle import WIDTH
    half = (WIDTH * CELL_UNITS) >> 1
    for degrees in (0, 90, 180, 270):
        offset = [0, reach]
        rotate1024(offset, degrees)
        if x > half:
            offset[0] = -offset[0]
        if team == 1:
            offset[1] = -offset[1]
        px, py = offset[0] + x, offset[1] + y
        if _passable(battle, px, py, child_radius):
            return px, py
    return x + 1, y


def _tick_egg(battle, egg):
    """CharacterEntity.spawner for a limited row: the timer runs spawnRate/2 a visit from
    the visit after the egg is made; at SpawnStartTime it makes its child in front of it,
    deploying for its own DeployTime; past its limit DestroyAtLimit removes it at the next
    visit, with no death slot."""
    from .tilemap import CELL_UNITS
    from .battle import HEIGHT, WIDTH
    if egg.dead or egg.removed:
        return False
    if egg.special_destroy_pending:
        egg.dead = True
        egg.entity.alive = False
        state(battle).log.append((battle.tick, "egg_destroyed_at_limit", egg.id))
        return False
    if battle.tick <= egg.special_born_tick:
        return True
    egg.special_immune_visits += 1
    data = character(egg.row)
    if egg.stun_until_ms <= battle.time_ms:
        egg.special_spawn_elapsed += egg.spawn_rate_percent() // 2
    if egg.special_spawn_elapsed < (data.get("SpawnStartTime", 0) or 0):
        return True
    child_name = data["SpawnCharacter"]
    child = character(child_name)
    reach = egg.entity.collision_radius + (child.get("CollisionRadius", 0) or 0)
    radius = data.get("SpawnRadius", 0) or 0
    if radius:
        raise NotImplementedError("%s spawns on a ring, not modelled" % egg.row)
    x, y = in_front(battle, egg.entity.x, egg.entity.y, reach, egg.side & 1,
                    child.get("CollisionRadius", 0) or 0)
    x = max(250, min(WIDTH * CELL_UNITS - 250, x))
    y = max(250, min(HEIGHT * CELL_UNITS - 250, y))
    deploy = (child.get("DeployTime", 0) or 0) if data.get("SpawnCharacterWithDeploy") else 0
    before = len(battle.units)
    battle._spawn(egg.side, child_name, x, y, level=egg.level, deploy_ms=deploy)
    for made in battle.units[before:]:
        if egg.is_clone:
            battle._mark_clone(made)
        state(battle).log.append((battle.tick, "hatched", (egg.id, made.id)))
    egg.special_spawns_left -= 1
    if egg.special_spawns_left <= 0 and data.get("DestroyAtLimit"):
        egg.special_destroy_pending = True
        return True
    egg.special_spawn_elapsed = 0
    return egg.special_spawns_left > 0


# --- hook 4: the tick ---------------------------------------------------------------------

def end_of_tick(battle):
    """This module's projectile pass and spawner visits, after the unit loop: a projectile
    joins the battle at the closing cleanup of the tick it is launched in and takes its
    first step on the next tick, as crforge's holder admits it."""
    s = getattr(battle, "special_attacks_state", None)
    if s is None:
        return
    now = battle.tick
    for f in list(s.fireballs):
        if f.launch_tick < now:
            s.fireballs.remove(f)
            _land_fireball(battle, f)
    for h in s.hooks:
        if h.born_tick < now and not h.done:
            _follow(battle, h)
            _fly_hook(battle, h)
    s.hooks = [h for h in s.hooks if not h.done]
    for b in s.bullets:
        if b.born_tick < now and not b.done:
            _fly_bullet(battle, b)
    s.bullets = [b for b in s.bullets if not b.done]
    s.eggs = [egg for egg in s.eggs if _tick_egg(battle, egg)]
    if s.halves:
        s.halves = [half for half in s.halves if _tick_half(battle, half)]


# Rows whose OnStartingAction is an ActionRunActionAtHealth at 50% that runs
# ActionChangeGameObjectData (cannon_cart.toml MovingCannon_trigger_at_health,
# goblin_demolisher.toml GoblinDemolisher_trigger_at_health): the new row and the delay
# in ms (the Demolisher's SubActionsDelay 100).
HALF_HEALTH_FORMS = {"MovingCannon": ("BrokenCannon", 0),
                     "GoblinDemolisher": ("GoblinDemolisher_kamikaze_form", 100)}


def _tick_half(battle, half):
    """Changes a body that has reached half its hit points; False when it is done with."""
    unit, due = half
    if not _alive(unit):
        return False
    if due is None:
        if (unit.entity.state in (S.DEPLOYING, S.WAITING_TO_DEPLOY)
                or unit.hp.hit_points * 100 > 50 * unit.hp.maximum):
            return True
        due = half[1] = battle.time_ms + HALF_HEALTH_FORMS[unit.row][1]
    if battle.time_ms < due:
        return True
    _change_form(battle, unit)
    return False


def _change_form(battle, unit):
    """A body at half its hit points becomes its HALF_HEALTH_FORMS row.

    The shipped ActionChangeGameObjectData keeps the object, so the new form keeps the
    point, the hit points and whoever aims at it. The broken cannon's LifeTime 30000
    runs on the full maximum, so from half it lasts 15 s, the wiki's "Activation 50%,
    Lifetime 15 sec".
    """
    from .battle import ALL_CARDS, Unit
    entity = unit.entity
    row = HALF_HEALTH_FORMS[unit.row][0]
    kind = "building" if ALL_CARDS[row].get("is_building") else "troop"
    made = Unit(battle, battle._new_id(), unit.side, kind, entity.x, entity.y,
                row, level=unit.level, deploy_ms=0)
    made.hp.hit_points = min(unit.hp.hit_points, made.hp.maximum)
    made.entity.pending_damage_amount = entity.pending_damage_amount
    made.entity.pending_damage_duration_ms = entity.pending_damage_duration_ms
    made.entity.dir_x, made.entity.dir_y = entity.dir_x, entity.dir_y
    made.is_clone = unit.is_clone
    battle._register(made)
    unit.dead = True
    entity.alive = False
    unit.view.hit_points_present = False
    for chain in battle._all_chains():
        if chain.state.reference is unit.view:
            chain.state.reference = made.view
    for projectile in battle.projectiles:
        if projectile.target is unit.view:
            projectile.target = made.view
    return made
