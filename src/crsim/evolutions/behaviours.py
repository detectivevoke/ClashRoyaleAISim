"""Generic column behaviours evolutions are built from.

Each class is an ``Evolution`` mixin that reads its columns from the evolved row (the
shipped ``[EXT.*]`` row resolved by ``crsim.evolution.evolved_row``) and the rows it names
(``[BUFF.*]``, ``[ACTION.*]``, ``[AEO.*]``, ``[VARIABLE.*]``), so one class serves every
row that sets the column. Each is ported from the crforge class named in its docstring
(@ 1f4243c4aec474199ba83edc329b651686c350c6); where the engine has no matching structure
the approximation is stated.
"""

from .. import state as S
from ..evolution import (PROTECTION_CAP_PERCENT, TICK_MS, Evolution, buff_row,
                         evolved_projectile, evolved_row, table_section)
from ..fixedmath import guarded_sum_of_squares, normalize, rotate1024
from ..scaling import CHAMPION, COMMON, EPIC, LEGENDARY, RARE

_RARITIES = {"Common": COMMON, "Rare": RARE, "Epic": EPIC, "Legendary": LEGENDARY,
             "Champion": CHAMPION}


def _row(unit):
    return evolved_row(unit.evolved_row) or {}


def _stat(base, level, rarity_name, mode=1):
    from ..battle import _stat as stat
    return stat(base, level, _RARITIES.get(rarity_name, COMMON), mode)


def _multiplier(percent):
    from ..combat import buff_multiplier
    return buff_multiplier(percent or 0)


# -- listed buffs ------------------------------------------------------------------

class _Instance:
    """One listed buff instance (crforge BuffInstance): its time left, its visit count
    toward the next heal, and its spawner."""

    __slots__ = ("name", "row", "remaining", "counter", "level", "spawns_left",
                 "spawn_timer", "wave_made")

    def __init__(self, name, row, time_ms, level):
        self.name = name
        self.row = row
        self.remaining = time_ms
        self.counter = 0
        self.level = level
        self.spawns_left = row.get("SpawnLimit", 0) or 0
        self.spawn_timer = row.get("SpawnStartTime", 0) or 0
        self.wave_made = 0


def apply_buff(rt, unit, name, time_ms, level=None):
    """Applies a buff row to a unit for ``time_ms`` (crforge BuffComponent.apply).

    Speed and hit-speed multipliers go to the engine's own timed status (the unit's
    ``apply_status``), which already refreshes a buff of the same name to the later end.
    A heal over time or a spawner is listed on the unit and visited by ``visit_buffs``;
    a re-application refreshes the time when it is longer and keeps the visit count and
    the spawner (BuffInstance.refresh).
    """
    row = buff_row(name)
    level = unit.level if level is None else level
    battle = rt.battle
    speed = row.get("SpeedMultiplier", 0) or 0
    hit_speed = row.get("HitSpeedMultiplier", 0) or 0
    if speed or hit_speed:
        unit.apply_status(name, battle.time_ms + time_ms, _multiplier(speed),
                          _multiplier(hit_speed))
    if not (row.get("HealPerSecond") or row.get("SpawnObject")):
        return
    listed = rt.state(unit).setdefault("buffs", {})
    instance = listed.get(name)
    if instance is None:
        listed[name] = _Instance(name, row, time_ms, level)
    else:
        if time_ms > instance.remaining:
            instance.remaining = time_ms
        instance.level = max(instance.level, level)


def visit_buffs(rt, unit):
    """The buff visit, first in the unit's visit (crforge BuffComponent.visit): each listed
    instance, last first, loses 50 ms, fires its spawner when due, heals when its hit
    frequency comes round, and is removed once its time is spent."""
    listed = rt.state(unit).get("buffs")
    if not listed:
        return
    for name in list(listed)[::-1]:
        instance = listed[name]
        instance.remaining = max(instance.remaining, TICK_MS) - TICK_MS
        row = instance.row
        interval = row.get("SpawnInterval", 0) or 0
        if row.get("SpawnObject") and interval >= 1 and instance.spawns_left >= 1:
            instance.spawn_timer -= unit.spawn_rate_percent() // 2
            if instance.spawn_timer <= 0:
                buff_spawn(rt, unit, instance)
                instance.wave_made += 1
                if (row.get("SpawnLimit", 0) or 0) >= 1:
                    instance.spawns_left -= 1
                if instance.wave_made < (row.get("SpawnNumber", 0) or 0):
                    following = interval
                else:
                    instance.wave_made = 0
                    following = row.get("SpawnPauseTime", 0) or 0
                total = instance.spawn_timer + following
                instance.spawn_timer = total if total > 1 else 1
        frequency = row.get("HitFrequency", 0) or 0
        if frequency >= 1 and row.get("HealPerSecond"):
            instance.counter += 1
            if instance.counter >= frequency // TICK_MS:
                instance.counter = 0
                heal = (_stat(row["HealPerSecond"], instance.level, row.get("Rarity"))
                        * frequency // 1000)
                if not unit.dead:
                    unit.take_heal(heal, row.get("AllowedOverHealPerc", 0) or 0)
        if instance.remaining == 0:
            del listed[name]


# crforge SpawnPlacement.TURNS: the quarter turns the in-front test tries, in order.
_TURNS = (0, 90, 180, 270)


def buff_spawn(rt, carrier, instance):
    """One firing of a buff's spawner (crforge CharacterSpawns.buffSpawn): one child of the
    SpawnObject in front of the carrier - the two collision radii away toward the enemy, at
    the first quarter turn whose point is in the arena and not water, mirrored right of the
    middle - at the carrier's level, walking at once with no deploy. A child of the
    carrier's own row joins its group, and nothing is made once the group holds the row's
    GroupMaxSize (the firing is spent all the same). With SpawnerAliveRequired a carrier
    that died makes nothing (the game releases such a child at the fold)."""
    battle = rt.battle
    row = instance.row
    child_name = row["SpawnObject"]
    child = evolved_row(child_name)
    if child is None:
        raise KeyError("buff %s spawns %r, which has no row" % (instance.name, child_name))
    if row.get("SpawnerAliveRequired") and carrier.dead:
        return None
    group = rt.state(carrier).get("group")
    grouped = (group is not None and (child.get("group_max_size") or 0) >= 1
               and getattr(carrier, "evolved_row", None) == child_name)
    if grouped and rt.group_size(carrier) >= child["group_max_size"]:
        return None
    from ..battle import HEIGHT, WIDTH
    from ..tilemap import CELL_UNITS
    reach = carrier.entity.collision_radius + (child.get("collision_radius", 0) or 0)
    x0, y0 = carrier.entity.x, carrier.entity.y
    half = (WIDTH * CELL_UNITS) >> 1
    at = (x0 + 1, y0)
    for degrees in _TURNS:
        offset = [0, reach]
        rotate1024(offset, degrees)
        if x0 > half:
            offset[0] = -offset[0]
        if carrier.side == 1:
            offset[1] = -offset[1]
        px, py = x0 + offset[0], y0 + offset[1]
        col, row_ = px // CELL_UNITS, py // CELL_UNITS
        if (0 < px < WIDTH * CELL_UNITS and 0 < py < HEIGHT * CELL_UNITS
                and not battle.grid.water(col, row_)):
            at = (px, py)
            break
    x = min(max(at[0], 250), WIDTH * CELL_UNITS - 250)
    y = min(max(at[1], 250), HEIGHT * CELL_UNITS - 250)
    unit = rt.spawn_unit(carrier.side, child_name, x, y, level=carrier.level, deploy_ms=0,
                         group=group if grouped else None)
    if unit.speed_config.speed > 0 and unit.entity.state == S.STANDING:
        unit.entity.state = S.MOVING
    return unit


# -- behaviours ----------------------------------------------------------------------

class BuffAfterHits(Evolution):
    """BuffAfterHits / BuffAfterHitsCount / BuffAfterHitsTime (crforge WorldEntity.countHit).

    Every hit the unit deals that the target's hit points let through adds one to its
    counter; the entries are walked in order and the one whose count the counter just
    reached is applied to the unit itself for its time; the last entry sets the counter
    back to 0. With a single entry of count 1 every hit applies the buff.
    """

    def hit_counted(self, rt, unit, target):
        row = _row(unit)
        buffs = row.get("buff_after_hits") or []
        counts = row.get("buff_after_hits_count") or []
        times = row.get("buff_after_hits_time") or []
        if not counts:
            return
        if not (len(buffs) == len(counts) == len(times)):
            raise NotImplementedError("%s lists BuffAfterHits of different lengths" % unit.row)
        st = rt.state(unit)
        old = st.get("hit_counter", 0)
        st["hit_counter"] = old + 1
        picked = None
        for i, count in enumerate(counts):
            if count <= old:
                continue
            if count > st["hit_counter"]:
                break
            picked = (buffs[i], times[i])
            if i == len(counts) - 1:
                st["hit_counter"] = 0
        if picked is not None:
            apply_buff(rt, unit, picked[0], picked[1])

    def before_visit(self, rt, unit):
        visit_buffs(rt, unit)


# crforge CharacterEntity: the countdown a landed hit sets, one tick.
HIT_NOT_ATTACKING_MS = 50


class NotAttackingBuff(Evolution):
    """BuffWhenNotAttacking for a buff that is not Invisibility (crforge CharacterEntity
    startNotAttacking / notAttackingSection / hitAllowed / the attacking exit).

    The buff is on from creation (StartWithBuffWhenNotAttacking, absent, loads true). While
    the unit is ATTACKING, a landed hit sets a one-tick countdown that takes the buff off in
    the same tick's state visit, so the wind-up before the first hit is still covered.
    Leaving ATTACKING sets the countdown to BuffWhenNotAttackingTime; out of combat, and
    unless the reference is within the attack range (BuffWhenNotAttackingUseAttackRange),
    the countdown runs and at 0 the buff is on again. Only the buff's DamageReduction is
    modelled: the hit-point entry takes that percent off, truncated, at most the protection
    cap (BuffComponent.damageReduction), and DamageApplication floors the rest at 1.
    """

    def on_spawn(self, rt, unit):
        row = _row(unit)
        st = rt.state(unit)
        st["nab_buff"] = row.get("buff_when_not_attacking")
        st["nab_time"] = row.get("buff_when_not_attacking_time", 0) or 0
        st["nab_range"] = row.get("buff_when_not_attacking_use_attack_range", True)
        start = row.get("start_with_buff_when_not_attacking", True)
        st["nab_on"] = bool(start)
        st["nab_timer"] = 0 if start else st["nab_time"]
        st["nab_attacking"] = False

    def fortified(self, rt, unit):
        return bool(rt.state(unit).get("nab_on"))

    def hit_allowed(self, rt, unit):
        rt.state(unit)["nab_timer"] = HIT_NOT_ATTACKING_MS

    def after_visit(self, rt, unit):
        st = rt.state(unit)
        entity = unit.entity
        attacking = entity.state == S.ATTACKING
        if st["nab_attacking"] and not attacking:
            st["nab_timer"] = st["nab_time"]
        st["nab_attacking"] = attacking
        if attacking:
            if st["nab_on"] and st["nab_timer"] >= 1:
                st["nab_timer"] -= HIT_NOT_ATTACKING_MS
                if st["nab_timer"] <= 0:
                    st["nab_timer"] = 0
                    st["nab_on"] = False
            return
        reference = unit.target.reference
        if reference is not None:
            from ..targeting import RangeTest
            if (RangeTest.reference_in_range(unit.target, reference, 0) if st["nab_range"]
                    else RangeTest.touch(unit.target, reference)):
                return
        if st["nab_on"]:
            return
        if st["nab_timer"] > 0 or getattr(entity, "delay", 0) == 0:
            st["nab_timer"] -= HIT_NOT_ATTACKING_MS
            if st["nab_timer"] <= 0:
                st["nab_timer"] = 0
                st["nab_on"] = True

    def damage_taken(self, rt, unit, amount):
        st = rt.state(unit)
        if not st.get("nab_on"):
            return amount
        percent = buff_row(st["nab_buff"]).get("DamageReduction", 0) or 0
        percent = max(min(percent, PROTECTION_CAP_PERCENT), -PROTECTION_CAP_PERCENT)
        if percent == 0:
            return amount
        return (100 - percent) * amount // 100


class ImpactSpawns(Evolution):
    """A projectile's impact character and its spawned projectile chain (crforge
    ProjectileFlight.impact, CharacterSpawns.impactSpawn, BattleWorld.impactProjectile,
    ProjectileEntity.launchSpawned/aim).

    - SpawnCharacter: the impact makes the row's children around the point it landed on,
      through the engine's own ``Battle._queue_impact_children`` (the spell path already
      uses it; a unit's shot did not), at the shooter's level.
    - SpawnProjectile with SpawnChain n: the impact launches the spawned row from the
      landing point, aimed ProjectileRange beyond it along the line the shot came, with a
      chain one shorter; a shot whose chain is 0 spawns none. A chain of 2 lands 3 times.
    The engine admits the new projectile at once and moves it from the next tick; crforge
    also runs its registration pass on the impact tick (one step earlier).
    """

    def launch(self, rt, unit, target):
        battle = rt.battle
        count = len(battle.projectiles)
        battle.launch_projectile(unit, target)
        for projectile in battle.projectiles[count:]:
            projectile.evo_start = (projectile.x, projectile.y)
            projectile.evo_level = unit.level
        return True

    def projectile_impact(self, rt, unit, projectile):
        battle = rt.battle
        row = getattr(projectile, "evolved_row", None) or evolved_projectile(projectile.name) or {}
        level = getattr(projectile, "evo_level", None)
        if level is None:
            level = unit.level if unit is not None else 11
        if row.get("spawn_character") and not getattr(projectile, "spell_card", None):
            projectile.side = unit.side
            projectile.spell_level = level
            battle._queue_impact_children(projectile, projectile.x, projectile.y)
        spawned = row.get("spawn_projectile")
        chain = getattr(projectile, "evo_spawn_chain", None)
        if chain is None:
            chain = max(row.get("spawn_chain", 0) or 0, 1) if spawned else 0
        if not spawned or chain < 1:
            return
        start = getattr(projectile, "evo_start", None)
        if start is None:
            return
        from ..battle import Projectile
        aim = [projectile.x - start[0], projectile.y - start[1]]
        spawned_row = evolved_projectile(spawned)
        reach = spawned_row.get("projectile_range", 0) or 0
        if reach >= 1:
            normalize(aim, reach)
        bounce = Projectile(battle._new_id(), unit, spawned, projectile.x, projectile.y,
                            projectile.x + aim[0], projectile.y + aim[1], target=None,
                            level=level)
        rt.dress_projectile(bounce, spawned, level)
        bounce.homing = False
        bounce.evo_spawn_chain = chain - 1
        bounce.evo_start = (projectile.x, projectile.y)
        bounce.evo_level = level
        bounce.evolution = self
        battle.projectiles.append(bounce)


class AttackSequenceByRange(Evolution):
    """An OnStartingAttackAction that picks the attack sequence entry by the target's range
    (the Archer_EV1 ActionFilter ``!target_in_range(var)``: true -> entry 1, the row's
    Projectile2; false -> entry 0, its Projectile).

    target_in_range measures the centre distance against the target's collision radius
    plus the argument plus the unit's own (BattleExpressionEnvironment, TARGET_IN_RANGE),
    and is 0 with no reference. The game asks on the first attack step, on a new reference
    already in range and on each step that completes a hit; here: on entering ATTACKING or
    changing reference (after the unit's visit), and right after each launch.
    """

    variable = None

    def range_argument(self):
        return (table_section("VARIABLE", self.variable) or {}).get("DefaultValue", 0) or 0

    def on_spawn(self, rt, unit):
        st = rt.state(unit)
        st["seq_index"] = None
        st["seq_attacking"] = False
        st["seq_reference"] = None

    def _choose(self, rt, unit):
        reference = unit.target.reference
        in_range = False
        if reference is not None:
            reach = (reference.entity.collision_radius + self.range_argument()
                     + unit.entity.collision_radius)
            in_range = guarded_sum_of_squares(reference.entity.x - unit.entity.x,
                                              reference.entity.y - unit.entity.y) <= reach * reach
        rt.state(unit)["seq_index"] = 0 if in_range else 1

    def after_visit(self, rt, unit):
        st = rt.state(unit)
        attacking = unit.entity.state == S.ATTACKING
        reference = unit.target.reference
        if attacking and (not st["seq_attacking"] or reference is not st["seq_reference"]):
            self._choose(rt, unit)
        st["seq_attacking"] = attacking
        st["seq_reference"] = reference

    def launch(self, rt, unit, target):
        st = rt.state(unit)
        if st.get("seq_index") is None:
            self._choose(rt, unit)
        row = _row(unit)
        name = row.get("projectile2") if st["seq_index"] == 1 else row.get("projectile")
        rt.launch_as(unit, target, name)
        self._choose(rt, unit)
        return True


class AttackActionArea(Evolution):
    """An OnAttackAction that spawns a one-shot area effect at the unit (ActionSpawn,
    SpawnType AreaEffectType, ParentGOAsSource), as RoyalGiant_EV1_PushBack does.

    The action runs once for each hit not cancelled for distance, after the launch
    (crforge HitApplication.apply -> runAttackAction). The area effect is made at the
    unit's position and joins at the tick's closing cleanup, so it acts on the next tick:
    each victim its Filter admits within its Radius takes Damage.BaseDamage at the unit's
    level (TowerDamage to a crown tower) and is pushed Pushback away from the centre.
    Only the GroundCharacterTargets filter is modelled (enemy characters, not buildings,
    not flying, hidden, untargetable or jumping; game_object_filters.json).
    """

    def attack_action(self, rt, unit, target):
        if target is None:
            return
        action = table_section("ACTION", _row(unit).get("on_attack_action") or "") or {}
        if action.get("ClassType") != "ActionSpawn" or action.get("SpawnType") != "AreaEffectType":
            raise NotImplementedError("%s's attack action %r is not modelled"
                                      % (unit.row, _row(unit).get("on_attack_action")))
        area = table_section("AEO", action["SpawnData"])
        x, y, level = unit.entity.x, unit.entity.y, unit.level
        rt.schedule(TICK_MS, lambda: one_shot_area(rt, unit, area, x, y, level))


def one_shot_area(rt, source, area, x, y, level):
    """One update of a LifeDuration-1 area effect: damage and push on what it filters."""
    from ..battle import UnitDamageQueries
    from ..combat import DamageApplication, within_circle_shape
    from ..entity import has_flag
    battle = rt.battle
    if area.get("Filter") != "GroundCharacterTargets":
        raise NotImplementedError("area filter %r is not modelled" % (area.get("Filter"),))
    radius = area.get("Radius", 0) or 0
    push = area.get("Pushback", 0) or 0
    damage_row = area.get("Damage") or {}
    rarity = area.get("Rarity", "Common")
    damage = _stat(damage_row.get("BaseDamage", 0) or 0, level, rarity)
    hit_id = battle._new_id()
    for victim in list(battle.units):
        entity = victim.entity
        if (victim.side == source.side or victim.dead or victim.removed or victim.hp is None
                or entity.building or entity.air or entity.state == S.JUMPING
                or has_flag(entity, "HIDDEN") or has_flag(entity, "UNTARGETABLE")):
            continue
        if not within_circle_shape(entity, x, y, radius):
            continue
        if damage >= 1:
            queries = UnitDamageQueries(victim, source, hit_id)
            result = DamageApplication.damage(victim.hp, damage, 0, 0, 0, queries)
            if result.died:
                battle.on_death(victim)
        if push and not victim.dead:
            battle._push_unit(victim, x, y, push)
