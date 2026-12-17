# Ported from crforge core/src/main/java/org/crforge/core/
#   battle/unit/CharacterSpawns.java (attachRiders, :329-406),
#   battle/unit/CharacterEntity.java (attachTo :3378-3384, parentRemoved :3414-3426,
#     the attached movement visit :5927-5950),
#   battle/unit/EntityDeaths.java (parentLeft :331-347),
#   pathfinding/move/MovementVisit.java (attachedPlacement :149-200),
#   battle/spawn/SpawnPlacement.java (ring)
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Attached riders: the children a ``SpawnAttach`` row carries on its back.

Real-game behaviour (the benchmark, the development notes section 4):

* Goblin Giant carries two Spear Goblins. They ride on the Giant, cannot be
  targeted or damaged while they ride, and throw their own spears at anything in
  range (air and ground, 81 damage at level 11, every 1.6 s). When the Giant dies
  they drop off as ordinary Spear Goblins (133 HP at level 11) that deploy for
  0.7 s and then fight on (Fandom wiki, Goblin_Giant).
* Ram Rider: the rider throws a bola at troops only (104 damage at level 11,
  range 5.5, every 1.1 s) that snares its target, -70% movement speed for 2 s; it
  does not stun (Fandom wiki, Ram_Rider). The rider has no hit points of her own
  in play: she cannot be targeted and leaves with the Ram, whose row names no
  death spawn for her.

Shipped rows (src/crsim/data/tables): ``GoblinGiant`` SpawnAttach,
SpawnCharacter SpearGoblinGiant x2, SpawnRadius 900; ``SpearGoblinGiant``
DeathSpawnCharacter SpearGoblin x1, DeathSpawnDeployTime 700;
``SpearGoblinGiantProjectile`` Damage 32 (81 at level 11). ``Ram`` SpawnAttach,
RamRider x1; ``RamRider`` TargetOnlyTroops, Range 5500, HitSpeed 1100;
``RamRiderBola`` Damage 41 (104 at level 11), TargetBuff BolaSnare, BuffTime 2000;
``BolaSnare`` SpeedMultiplier -70.

Everything here is a pure function over the battle's own objects, so the battle
needs only small hooks:

* ``make_riders`` before the parent body is created in ``Battle._spawn`` and
  ``attach`` right after it is registered (riders take the lower ids, as in
  crforge's card play);
* ``follow_parent`` in place of the movement visit of an attached rider;
* ``release_riders`` in the parent's death slot (``Battle.on_death``);
* ``rider_projectile_impact`` in ``Battle._impact`` so a rider projectile's
  TargetBuff is applied as a buff, not as the stun ``Projectile.stun_ms`` makes
  of every BuffTime today.
"""

import functools

from . import state as S
from .fixedmath import angle_of_vector, div, sine1024

FULL_TURN = 360
SINE_SCALE = 1024
DIRECTION_SCALE = 256


# --- rows -----------------------------------------------------------------------------

def _row(name):
    """The shipped characters-table row of a body row name, or an empty dict."""
    from .card_data import CARDS
    from .card_data_all import CARDS as ALL_CARDS
    from .card_data_all import resolve
    if not name:
        return {}
    return ALL_CARDS.get(name) or CARDS.get(name) or ALL_CARDS.get(resolve(name)) or {}


@functools.lru_cache(maxsize=None)
def rider_spec(body_row):
    """``(child_row, count, spawn_radius)`` for a row that attaches riders, else None.

    A row attaches its spawner's children when it sets SpawnAttach and names a
    SpawnCharacter (crforge UnitData.spawnAttach, CharacterSpawns.attachRiders).
    The hero Ice Wizard carries its IceWizardHeroFloatingCube this way
    (SpawnAttach, SpawnNumber 1; a 0-damage body whose row is a hero form).
    """
    data = _row(body_row)
    if not data.get("spawn_attach"):
        return None
    child = data.get("spawn_character")
    count = data.get("spawn_number", 0) or 0
    if not child or count < 1:
        return None
    child_data = _row(child)
    if not child_data or (child_data.get("hitpoints", 0) or 0) <= 0:
        # crforge refuses a rider without hit points (attachRiders :347-360).
        return None
    if child_data.get("spawn_attach") or child_data.get("is_building"):
        return None
    return child, count, data.get("spawn_radius", 0) or 0


def rider_projectiles():
    """The projectile rows the shipped riders throw (SpearGoblinGiantProjectile, RamRiderBola)."""
    from .card_data_all import CARDS as ALL_CARDS
    names = set()
    for name, data in ALL_CARDS.items():
        spec = rider_spec(name)
        if spec is None:
            continue
        projectile = _row(spec[0]).get("projectile")
        if projectile:
            names.add(projectile)
    return frozenset(names)


_RIDER_PROJECTILES = None


def is_rider_projectile(name):
    """Whether a projectile row is thrown by a shipped rider (cached rider_projectiles)."""
    global _RIDER_PROJECTILES
    if _RIDER_PROJECTILES is None:
        _RIDER_PROJECTILES = rider_projectiles()
    return name in _RIDER_PROJECTILES


# --- geometry -------------------------------------------------------------------------

def share_angle(index, count):
    """A rider's angle on its parent's ring before any turn: ``(count-1-i)*360/count``."""
    return (count - 1 - index) * FULL_TURN // count


def ring_point(x, y, index, count, turn, radius):
    """SpawnPlacement.ring: where a rider is made, on the parent's spawn-radius ring."""
    if radius == 0:
        return x, y
    angle = (count - 1 - index) * FULL_TURN // count + turn

    def toward_zero(value):
        return (value + 1023 if value < 0 else value) >> 10

    return (x + toward_zero(sine1024(angle + 90) * radius),
            y + toward_zero(sine1024(angle) * radius))


def _facing(entity):
    """The entity's facing, seeded to its side's forward direction when never set."""
    if entity.dir_x == 0 and entity.dir_y == 0:
        return 0, (DIRECTION_SCALE if entity.side == 0 else -DIRECTION_SCALE)
    return entity.dir_x, entity.dir_y


def attached_offset(parent_entity, share, spawn_angle_shift, spawn_max_angle, radius):
    """MovementVisit.attachedPlacement's offset of a rider from its parent.

    The rider sits on the circle of the parent's SpawnRadius at the parent's
    heading plus the rider row's SpawnAngleShift plus its share of the rider row's
    SpawnMaxAngle arc; the sine terms put that point behind the parent.
    """
    dir_x, dir_y = _facing(parent_entity)
    heading = angle_of_vector(dir_x, dir_y)
    base = heading + spawn_angle_shift + div(share * spawn_max_angle, FULL_TURN)
    offset_x = div(sine1024(base + 270) * radius, SINE_SCALE)
    offset_y = div(sine1024(base + 180) * radius, SINE_SCALE)
    return offset_x, offset_y


# --- creation and attachment ----------------------------------------------------------

def make_riders(battle, side, body_row, x, y, level, deploy_ms=None):
    """Creates and registers the riders of a body about to be made at (x, y).

    Called before the parent's Unit is created, so the riders take the lower ids
    (crforge attachRiders in a card play). Each is made on the parent's ring at
    the parent's level (the shipped riders share their parent's Common rarity),
    deploying for the parent row's DeployTime, untargetable and untouchable. The
    list it returns goes to ``attach`` once the parent exists. Returns [] for a
    row without riders.
    """
    spec = rider_spec(body_row)
    if spec is None:
        return []
    from .battle import Unit
    child, count, radius = spec
    parent_data = _row(body_row)
    turn = parent_data.get("spawn_angle_shift", 0) or 0
    if deploy_ms is None:
        deploy_ms = parent_data.get("deploy_time", 0) or 0
    made = []
    for index in range(count):
        rx, ry = ring_point(x, y, index, count, turn, radius)
        rider = Unit(battle, battle._new_id(), side, "troop", rx, ry, child,
                     level=level, row_override=child, deploy_ms=deploy_ms)
        # A rider is never a hero body, even when its row is a hero form
        # (IceWizardHeroFloatingCube is HERO_BY_BASE's form of IceWizardHero):
        # it carries no ability charge and the ability system must not follow it.
        rider.hero_form = False
        rider.ability_charges = 0
        rider.rider_share = share_angle(index, count)
        rider.rider_parent = None
        _ride(rider, True)
        battle._register(rider)
        made.append(rider)
    return made


def attach(parent, riders):
    """Attaches made riders to their parent (CharacterEntity.attachTo)."""
    parent.riders = list(getattr(parent, "riders", ())) + list(riders)
    for rider in riders:
        rider.rider_parent = parent
        rider.entity.dir_x, rider.entity.dir_y = _facing(parent.entity)
        _ride(rider, True)


def _ride(rider, on):
    """Sets or clears what riding means for the entity: no damage, no targeting, no contact.

    ``entity.attached`` is read by entity.untouchable (damage refused) and by the
    contact rules (no collision, avoidance or push); UNTARGETABLE keeps every
    target selection off it (targeting.py rejects the tag), set on ``flags`` so
    the first selection after creation already sees it.
    """
    entity = rider.entity
    entity.attached = on
    bit = getattr(entity.flag_bits, "untargetable", 0)
    if on:
        entity.flags |= bit
    else:
        entity.flags &= ~bit


def is_attached(unit):
    return getattr(unit, "rider_parent", None) is not None and unit.entity.attached


def follow_parent(rider):
    """The attached rider's movement visit: placed around its parent, nothing else.

    Ports MovementVisit.attachedPlacement. Outside an attack the rider copies the
    parent's facing; while attacking it turns toward the parent's facing by at
    most its row's SpawnAttachMaxRotation (RamRider 90), or keeps its own facing
    when the row sets none (SpearGoblinGiant).
    """
    parent = getattr(rider, "rider_parent", None)
    if parent is None:
        return
    data = _row(rider.row)
    parent_entity = parent.entity
    radius = _row(parent.row).get("spawn_radius", 0) or 0
    offset_x, offset_y = attached_offset(
        parent_entity, rider.rider_share, data.get("spawn_angle_shift", 0) or 0,
        data.get("spawn_max_angle", 0) or 0, radius)
    entity = rider.entity
    entity.prev_x, entity.prev_y, entity.prev_z = entity.x, entity.y, entity.z
    entity.x = parent_entity.x + offset_x
    entity.y = parent_entity.y + offset_y
    entity.z = data.get("flying_height", 0) or 0
    parent_dir_x, parent_dir_y = _facing(parent_entity)
    if entity.state != S.ATTACKING:
        entity.dir_x, entity.dir_y = parent_dir_x, parent_dir_y
        return
    limit = data.get("spawn_attach_max_rotation", 0) or 0
    if limit == 0:
        return
    parent_angle = angle_of_vector(parent_dir_x, parent_dir_y)
    owner_angle = angle_of_vector(entity.dir_x, entity.dir_y)
    distance = abs(owner_angle - parent_angle)
    candidate = owner_angle
    if abs(owner_angle - FULL_TURN - parent_angle) < distance:
        candidate = owner_angle - FULL_TURN
    if abs(owner_angle + FULL_TURN - parent_angle) < distance:
        candidate = owner_angle + FULL_TURN
    delta = candidate - parent_angle
    sign = 1 if delta >= 1 else (-1 if delta < 0 else 0)
    heading = parent_angle + sign * min(limit, distance)
    entity.dir_x = div(sine1024(heading + 90), 4)
    entity.dir_y = div(sine1024(heading), 4)


def share_parent_buffs(rider):
    """Copies the parent's live buffs onto the rider (crforge hands an apply on to riders).

    A freeze or stun on the Goblin Giant holds its Spear Goblins too, a Rage on it
    speeds their throws. Each copied entry keeps the parent's expiry.
    """
    parent = getattr(rider, "rider_parent", None)
    if parent is None:
        return
    if parent.stun_until_ms > rider.stun_until_ms:
        rider.stun_until_ms = parent.stun_until_ms
    changed = False
    for key, entry in parent.status_buffs.items():
        mine = rider.status_buffs.get(key)
        if mine is None or mine[0] < entry[0]:
            rider.status_buffs[key] = entry
            changed = True
    if changed:
        rider._refresh_status()


# --- leaving --------------------------------------------------------------------------

def release_riders(battle, parent):
    """Lets the riders of a parent that left go (CharacterEntity.parentRemoved).

    Each live rider forgets its parent and runs its death slot where it rode: the
    Goblin Giant's Spear Goblins each leave a SpearGoblin (DeathSpawnDeployTime
    700), the Ram's rider leaves nothing. The rider is removed in the same
    cleanup. Returns the riders released.
    """
    released = []
    for rider in getattr(parent, "riders", ()):
        if rider.dead or rider.removed:
            continue
        rider.rider_parent = None
        _ride(rider, False)
        battle.on_death(rider)
        released.append(rider)
    parent.riders = []
    return released


# --- the bola -------------------------------------------------------------------------

def rider_projectile_impact(battle, projectile, victim):
    """A rider projectile's TargetBuff, applied as the buff its row names.

    Battle._impact turns every projectile BuffTime into a stun; the bola's
    BolaSnare is a -70% speed snare for 2000 ms (real game: snare, not stun). The
    battle's hook zeroes the stun for the rider projectiles and calls this after
    the hit. Returns True when a buff was applied.
    """
    from .combat import apply_projectile_buff
    if victim is None or victim.dead:
        return False
    return apply_projectile_buff(victim, projectile.name, source=projectile.owner)
