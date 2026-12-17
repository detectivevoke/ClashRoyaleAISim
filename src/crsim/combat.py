# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/combat/
#   DamageApplication.java, DamageQueries.java, DamageResult.java, AreaDamage.java
# and core/src/main/java/org/crforge/core/pathfinding/target/
#   HitQueries.java, HitSink.java, DirectHit.java, HitApplication.java,
#   index/ShapeTests.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""One damage event reaching a hit-points object, and the hit application that chooses
and delivers it.

The chain is three steps of the standard game, kept apart as they are there: the entry
decides whether the damage may be dealt and settles the amount, the bookkeeping handles
the dedupe list and counts the hit, and the subtraction lowers the shield then the hit
points and reports what was actually lost.
"""

from .fixedmath import angle_of_vector, div_or_zero, guarded_sum_of_squares, i32
from .targeting import (
    AttackRange, RangeTest, STANDARD_VALIDATOR_QUERIES, shared_validate,
    shipped_row,
)
from .targeting_config import ROW_DAMAGE


# ----------------------------------------------------------------------------------
# Damage entry and result
# ----------------------------------------------------------------------------------

class DamageResult:
    """What one damage event did to a hit-points object."""

    __slots__ = ("landed", "applied", "died", "accepted")

    def __init__(self, landed, applied, died, accepted=None):
        self.landed = landed
        self.applied = applied
        self.died = died
        self.accepted = landed if accepted is None else accepted

    def __repr__(self):
        return "DamageResult(landed=%r, applied=%d, died=%r, accepted=%r)" % (
            self.landed, self.applied, self.died, self.accepted)


NOTHING = DamageResult(False, 0, False, False)
ENDED = DamageResult(False, 0, False, True)


class DamageQueries:
    """What the damage chain asks about the target, the attacker and the battle."""

    def damage_forbidden(self):
        return False

    def immune(self):
        return False

    def hidden(self):
        return False

    def target_entity(self):
        """The entity the damage reaches, when the queries know it (battle's
        UnitDamageQueries carries it as ``target_unit``)."""
        unit = getattr(self, "target_unit", None)
        return getattr(unit, "entity", None)

    def untouchable(self):
        # crforge WorldEntity's damage queries (WorldEntity.java:1265-1271):
        # tunnelling, or untouchable with the dash immunity counted.
        from .entity import untouchable
        return untouchable(self.target_entity(), True)

    def damage_held(self):
        return False

    def battle_ended(self):
        return False

    def target_has_buff_component(self):
        return True

    def modify_damage(self, damage):
        return damage

    def extra_damage(self):
        return 0

    def attacker_has_buff_component(self):
        return True

    def attacker_damage_percent(self):
        return 100

    def attacker_crown_tower_percent(self):
        return 100

    def crown_tower_target(self):
        return False

    def heard(self, amount):
        return amount

    def hit_counted(self):
        pass

    def before_subtraction(self):
        pass

    def hit_points_taken(self, amount):
        pass

    def unkillable(self):
        return False

    def battle_tick(self):
        return 0


STANDARD_DAMAGE_QUERIES = DamageQueries()


def _scale(damage, percent):
    """A percentage of the damage, truncated and floored at one."""
    return max(div_or_zero(i32(percent * damage), 100), 1)


def _entry_reduction(amount, queries):
    """The target's damage reduction as the entry every queued hit passes takes it off."""
    if amount < 1 or not queries.target_has_buff_component():
        return amount
    return max(queries.modify_damage(amount), 1)


def _bookkeeping(hit_points, damage, dedupe_id, direction_x, direction_y, queries):
    if queries.damage_held() or queries.untouchable():
        return NOTHING
    if dedupe_id != 0:
        if hit_points.is_dedupe_listed(dedupe_id):
            hit_points.refresh_dedupe(dedupe_id, queries.battle_tick())
            return NOTHING
        hit_points.list_dedupe(dedupe_id, queries.battle_tick())
    queries.hit_counted()
    return _subtract(hit_points, damage, direction_x, direction_y, queries, False, False)


def _subtract(hit_points, damage, direction_x, direction_y, queries,
              ignore_holds, pierces_immunity):
    if not ignore_holds and queries.battle_ended():
        return ENDED
    if hit_points.hit_points < 1:
        if damage >= 1:
            queries.hit_points_taken(damage)
        return DamageResult(True, 0, False)
    queries.before_subtraction()
    applied = damage
    shield = hit_points.shield
    if shield >= 1:
        applied = min(shield, damage)
        hit_points.shield = max(shield - damage, 0)
        damage = 0
    hit_points.hit_points -= damage
    if hit_points.hit_points < 0:
        applied += hit_points.hit_points
    if not pierces_immunity and queries.unkillable() and hit_points.hit_points < 1:
        hit_points.hit_points = 1
    died = hit_points.hit_points < 1
    if died:
        hit_points.last_hit_heading = angle_of_vector(direction_x, direction_y)
        if hit_points.hit_points < 0:
            hit_points.hit_points = 0
    if damage >= 1:
        queries.hit_points_taken(damage)
    return DamageResult(True, applied, died)


class DamageApplication:
    """Deals one damage event to a hit-points object."""

    @staticmethod
    def damage(hit_points, damage, dedupe_id, direction_x, direction_y, queries):
        if (queries.damage_forbidden() or queries.immune() or queries.hidden()
                or queries.untouchable() or damage < 1):
            return NOTHING
        if queries.target_has_buff_component():
            damage = max(queries.modify_damage(damage), 1)
            extra = queries.extra_damage()
            if extra > 0:
                damage += extra
            if queries.attacker_has_buff_component():
                damage = _scale(damage, queries.attacker_damage_percent())
                if queries.crown_tower_target():
                    damage = _scale(damage, queries.attacker_crown_tower_percent())
        damage = queries.heard(damage)
        if damage == 0:
            return NOTHING
        return _bookkeeping(hit_points, damage, dedupe_id, direction_x, direction_y, queries)

    @staticmethod
    def over_time(hit_points, damage, queries):
        if queries.damage_forbidden() or queries.hidden():
            return NOTHING
        return _bookkeeping(hit_points, _entry_reduction(damage, queries), 0, 0, 0, queries)

    @staticmethod
    def kill(hit_points, queries, amount=None):
        if amount is None:
            amount = hit_points.hit_points
        queries.hit_counted()
        return _subtract(hit_points, _entry_reduction(amount, queries), 0, 0, queries,
                         True, True)

    @staticmethod
    def drain(hit_points, damage, queries):
        if queries.untouchable():
            return NOTHING
        if queries.unkillable():
            raise NotImplementedError("a drain on an unkillable object is not modelled")
        queries.hit_counted()
        return _subtract(hit_points, damage, 0, 0, queries, True, False)

    @staticmethod
    def kamikaze_drain(hit_points, damage, queries):
        if queries.damage_forbidden():
            return NOTHING
        return DamageApplication.drain(hit_points, damage, queries)

    @staticmethod
    def typed_hit(hit_points, amount, damage_id, direction_x, direction_y, queries):
        if queries.damage_held() or queries.hidden() or queries.untouchable():
            return NOTHING
        if amount >= 1:
            amount = _entry_reduction(amount, queries)
            amount = queries.heard(amount)
            if amount == 0:
                return NOTHING
        if damage_id != 0 and hit_points.is_dedupe_listed(damage_id):
            return NOTHING
        shield_before = hit_points.shield
        hit_points_before = hit_points.hit_points
        if damage_id != 0:
            hit_points.list_dedupe(damage_id, queries.battle_tick())
        queries.hit_counted()
        result = _subtract(hit_points, amount, direction_x, direction_y, queries, False, False)
        lost = (shield_before - hit_points.shield if shield_before > 0
                else hit_points_before - hit_points.hit_points)
        return DamageResult(result.landed, lost, result.died, result.accepted)


# ----------------------------------------------------------------------------------
# Applying one hit of an attack
# ----------------------------------------------------------------------------------

NO_CHARGE = -1
CHARGE_COMPLETE = 10000


class HitQueries:
    """What applying a hit needs from outside the targeting component."""

    NO_CHARGE = NO_CHARGE
    CHARGE_COMPLETE = CHARGE_COMPLETE

    def damage(self):
        raise NotImplementedError

    def special_damage(self):
        return self.damage()

    def sequence_damage(self, base):
        """An attack-sequence entry's level-one damage at the owner's level.

        crforge WorldEntity.attackDamage scales the entry's Damage by LevelScaling.damage
        at the entity's packed level and rarity, as the row's own damage is. The base
        answers from the owner unit when the hit queries carry one (battle.UnitHitQueries
        does), with the same scaling battle.Unit applies to a character's Damage.
        """
        unit = getattr(self, "unit", None)
        if unit is None:
            return base
        from .battle import _rarity, _stat
        return _stat(base, unit.level, _rarity(unit.row), 1)

    def charge_progress(self):
        return NO_CHARGE

    def charged_damage(self):
        return self.damage()

    def reset_charge(self):
        pass

    def hit_allowed(self):
        pass

    def attack_counted(self):
        pass

    def step_pushback(self, target):
        pass

    def direct_hit_dealt(self):
        pass

    def owner_movement_on(self):
        return False

    def attack_recoil(self, x, y):
        pass

    def attack_forbidden(self):
        return False

    def next_hit_id(self):
        return 0

    def deal_damage(self, target, damage, hit_id, direction_x, direction_y):
        raise NotImplementedError

    def launch_projectiles(self, t, target, sequence_index, special):
        pass

    def projectile_overridden(self):
        return False

    def entry_decides_projectile(self):
        return False

    def entry_fires(self):
        return False

    def entry_action(self):
        return False

    def run_entry_action(self, target):
        pass

    def run_attack_action(self, target):
        pass

    def run_attack_self_action(self):
        pass

    def area_damage(self, x, y, radius, damage, tower_damage, hit_id):
        pass

    def buff_on_damage(self, target):
        """The row's BuffOnDamage on what a direct hit reached.

        crforge WorldEntity's hit queries apply the row's BuffOnDamage for
        BuffOnDamageTime to the target of every direct hit that is not missed
        (HitApplication.apply asks for it after DirectHit.resolve). The base answers
        from the owner unit when the hit queries carry one (battle.UnitHitQueries
        does): Electro Wizard and the Zappies stun for 500 ms (ZapFreeze), Witch
        Mother's and Super Mini P.E.K.K.A.'s curses mark the target.
        """
        unit = getattr(self, "unit", None)
        if unit is None or target is None:
            return
        apply_row_buff_on_damage(unit, target)

    def hit_ended(self):
        pass

    def skips_end_of_discarded_hit(self):
        return False

    def hit_listeners(self):
        return False

    def listened_damage(self, damage, hit_id, crown_tower):
        return damage

    def attack_ended(self):
        pass


_BUFF_ROWS = None


def buff_row(name):
    """A buff row's columns by its name, as the shipped spell and projectile rows embed it.

    The generated tables carry each buff only inside the rows that use it (a spell's
    ``buff_data``, a projectile's ``target_buff_data``); this indexes them once.
    """
    global _BUFF_ROWS
    if _BUFF_ROWS is None:
        rows = {}
        try:
            from .card_data_all import PROJECTILES, SPELLS
        except ImportError:
            PROJECTILES, SPELLS = {}, {}
        for table, column in ((SPELLS, "buff_data"), (PROJECTILES, "target_buff_data")):
            for row in table.values():
                data = row.get(column)
                if isinstance(data, dict) and data.get("name"):
                    rows.setdefault(data["name"], data)
        _BUFF_ROWS = rows
    return _BUFF_ROWS.get(name)


def buff_multiplier(percent):
    """A buff row's speed or hit-speed percent as a fraction of normal.

    The shipped rows write a slow as its change (-35 for 35% slower, 65%) and a
    boost as its total (135 for Rage); -100 is a stop. The recorded movement rule
    (movement.speed_modifier) reads the same way, so this mirrors it instead of
    inventing a single linear form.
    """
    if percent >= 1:
        return percent / 100.0
    if percent <= -1:
        return (100 + percent) / 100.0
    return 1.0


def apply_buff(victim, name, time_ms, source=None):
    """Puts a buff row on a battle unit for time_ms through its timed status.

    A -100 multiplier becomes the unit's stun (Unit.apply_status), any other slow or
    boost its movement and hit-speed multipliers. A row with neither (a curse, a
    charm) has nothing this engine models and is left out.
    """
    data = buff_row(name)
    if data is None or time_ms < 1 or victim is None or getattr(victim, "dead", True):
        return False
    if not hasattr(victim, "apply_status"):
        return False
    speed = buff_multiplier(data.get("speed_multiplier", 0) or 0)
    hit_speed = buff_multiplier(data.get("hit_speed_multiplier", 0) or 0)
    if speed == 1.0 and hit_speed == 1.0:
        return False
    victim.apply_status(name, victim.battle.time_ms + time_ms, speed, hit_speed,
                        bool(data.get("enable_stacking")), source)
    return True


def apply_row_buff_on_damage(attacker, target):
    """Applies an attacker row's BuffOnDamage to the unit behind a hit's target view."""
    row = shipped_row(getattr(attacker, "row", None) or attacker.entity.name) or {}
    name = row.get("buff_on_damage")
    if not name:
        return False
    battle = getattr(attacker, "battle", None)
    if battle is None:
        return False
    victim = battle.view_unit(target)
    return apply_buff(victim, name, row.get("buff_on_damage_time", 0) or 0, attacker)


def apply_projectile_buff(victim, projectile_name, source=None):
    """Applies a projectile row's TargetBuff for its BuffTime to a unit it reached.

    crforge applies a projectile's target buff as a buff (ProjectileFlight's hit),
    not as a stun: Ice Wizard's ice_wizardProjectile and Giant Snowball carry
    IceWizardSlowDown (-35% speed and hit speed for 2.5 s), Ram Rider's bola
    BolaSnare (-70% speed), and only the ZapFreeze / Freeze rows stop the target.
    Returns False when the row has no target buff this engine models.
    """
    try:
        from .card_data_all import PROJECTILES
    except ImportError:
        return False
    row = PROJECTILES.get(projectile_name) or {}
    name = row.get("target_buff")
    if not name:
        return False
    if buff_row(name) is None:
        # IceWizardHeroProjectile names IceWizardHeroSlow and embeds the
        # IceWizardSlowDown columns under that name.
        embedded = row.get("target_buff_data")
        if isinstance(embedded, dict) and embedded.get("name"):
            name = embedded["name"]
    return apply_buff(victim, name, row.get("buff_time", 0) or 0, source)


# Target buffs the shipped projectile rows name without embedding their columns.
# From src/crsim/data/tables: electro_dragon_ev1's electro_dragon_hit_buff is
# Base = "BUFF.ZapFreeze"; goblinstein's buff_goblinstein_doctor writes
# SpeedMultiplier = HitSpeedMultiplier = -100 (a ZapFreeze by its TID).
_BUFF_ALIASES = {"electro_dragon_hit_buff": "ZapFreeze", "buff_goblinstein_doctor": "ZapFreeze"}
_FREEZES = {}


def projectile_freezes(projectile_name):
    """Whether a projectile row's TargetBuff stops its target (a -100 multiplier).

    ZapFreeze and Freeze are stuns; IceWizardSlowDown, BolaSnare, curses and
    charms are not. Cached per row: it is read on every buffed impact.
    """
    known = _FREEZES.get(projectile_name)
    if known is not None:
        return known
    try:
        from .card_data_all import PROJECTILES
    except ImportError:
        PROJECTILES = {}
    row = PROJECTILES.get(projectile_name) or {}
    data = row.get("target_buff_data")
    if not isinstance(data, dict):
        name = row.get("target_buff")
        data = buff_row(_BUFF_ALIASES.get(name, name)) if name else None
    freezes = bool(data) and (
        (data.get("speed_multiplier", 0) or 0) <= -100
        or (data.get("hit_speed_multiplier", 0) or 0) <= -100)
    _FREEZES[projectile_name] = freezes
    return freezes


def _crown_share_scale(percent):
    """The percentage of the plain damage a crown tower takes (100 = full)."""
    return max(percent, -100) + 100


def crown_tower_damage(percent, damage):
    """The damage a crown tower takes: the plain damage scaled by the percentage, rounded up.

    The percent is a change to the plain damage for every sign, as crforge's
    ``crownTowerDamage`` reads it (core/src/main/java/org/crforge/core/pathfinding/
    target/DirectHit.java; BuffComponent.java:874 @
    1f4243c4aec474199ba83edc329b651686c350c6): ``max(percent, -100) + 100``.
    Fireball's -77 leaves 23%, -100 floors at zero, zero keeps the plain damage,
    and a positive percent is a raise - DirectHitTest.java:129 pins
    crownTowerDamage(50, 202) == 303.
    """
    return div_or_zero(i32(_crown_share_scale(percent) * damage) + 99, 100)


class DirectHit:
    """How a landed hit without a projectile reaches its target."""

    @staticmethod
    def resolve(t, target, damage, missed, queries):
        cfg = t.config
        # A row's own levelled crown-tower hit (battle.Unit: base x share, then
        # levelled) stands in for the share of the levelled hit.
        crown_tower = (cfg.crown_tower_damage if cfg.crown_tower_damage >= 1
                       else crown_tower_damage(cfg.crown_tower_damage_percent, damage))
        owner_moves = queries.owner_movement_on()
        hit_id = queries.next_hit_id()
        if queries.hit_listeners() and not missed:
            damage = queries.listened_damage(damage, hit_id, False)
            crown_tower = queries.listened_damage(crown_tower, hit_id, True)
        if cfg.area_damage_radius >= 1 and not missed:
            x = t.owner.x if cfg.self_as_aoe_center else t.last_reference_x
            y = t.owner.y if cfg.self_as_aoe_center else t.last_reference_y
            queries.area_damage(x, y, cfg.area_damage_radius, damage, crown_tower, hit_id)
            queries.step_pushback(None)
            return
        if target is None or missed:
            return
        direction_x = t.last_reference_x - t.owner.x
        direction_y = t.last_reference_y - t.owner.y
        queries.step_pushback(target)
        dealt = crown_tower if target.crown_tower_target else damage
        queries.deal_damage(target, dealt, hit_id, direction_x, direction_y)
        queries.direct_hit_dealt()
        if owner_moves:
            queries.attack_recoil(t.last_reference_x, t.last_reference_y)


def _cancelled_for_distance(t, target, cfg, globals_):
    if (not globals_.cancel_hit_from_long_distance or cfg.is_building
            or (cfg.dash_cooldown > 0 and cfg.dash_immune_to_damage_time > 0)
            or target is None):
        return False
    range_ = AttackRange.attack_range(t) + globals_.cancel_hit_from_long_distance_range
    return not RangeTest.range_test(target, t.owner.x, t.owner.y, range_, 0, False)


def _special_due(t, cfg):
    if t.special_load_pending:
        return True
    if cfg.special_charge_time < 1:
        return False
    return t.special_charge_timer_ms >= cfg.special_charge_time


def hit_application_apply(t, target, queries, sequence_index=-1, last=True):
    """Applies one hit of an attack; returns true when nothing landed."""
    cfg = t.config
    globals_ = t.globals
    t.hit_started = True
    if queries.attack_forbidden():
        return True
    missed = _cancelled_for_distance(t, target, cfg, globals_)
    if not missed:
        queries.hit_allowed()
    if not (cfg.load_first_hit and globals_.load_first_hit_keep_loaded_after_discard and missed):
        t.load_timer_ms = cfg.load_time
    special = _special_due(t, cfg)
    if special:
        t.special_charge_timer_ms = 0
    elif cfg.special_charge_time <= 0:
        t.special_charge_timer_ms += 1
    damage = queries.special_damage() if special else queries.damage()
    if not special:
        # crforge WorldEntity.attackDamage: in an order of two or more the entry at
        # the attack sequence index replaces the row's damage (the Inferno ramp).
        base = cfg.sequence_damage_base(t.attack_sequence_index)
        if base != ROW_DAMAGE:
            damage = queries.sequence_damage(base)
    if not missed:
        queries.attack_counted()
    if cfg.stop_time_after_attack >= 1:
        t.attack_block_timer_ms = cfg.stop_time_after_attack
    fires = (queries.entry_fires() if queries.entry_decides_projectile()
             else cfg.has_projectile or (special and cfg.has_special_projectile))
    entry_action = queries.entry_action()
    if queries.projectile_overridden() and (not fires or entry_action):
        raise NotImplementedError("a buff's projectile in place of a direct hit is not modelled")
    if entry_action:
        queries.run_entry_action(target)
        if not missed:
            queries.buff_on_damage(target)
    elif not fires:
        progress = queries.charge_progress()
        if progress != NO_CHARGE:
            dealt = queries.charged_damage() if progress >= CHARGE_COMPLETE else damage
            if not cfg.keep_charging_after_attack:
                queries.reset_charge()
            damage = dealt
        DirectHit.resolve(t, target, damage, missed, queries)
        if not missed:
            queries.buff_on_damage(target)
    elif not missed:
        queries.launch_projectiles(t, target, sequence_index, special)
    special_load = t.special_load_pending
    t.special_load_pending = False
    if not missed:
        queries.run_attack_action(target)
        queries.run_attack_self_action()
    if (not missed and not entry_action and not special_load and last
            and queries.hit_listeners()):
        queries.attack_ended()
    if not missed or not queries.skips_end_of_discarded_hit():
        queries.hit_ended()
    return missed


class HitApplication:
    """Applies one hit of an attack, handing the damage to the combat code."""

    @staticmethod
    def apply(t, target, queries, sequence_index=-1, last=True):
        return hit_application_apply(t, target, queries, sequence_index, last)


# ----------------------------------------------------------------------------------
# Area damage
# ----------------------------------------------------------------------------------

def _clamped_offset(value, low, size):
    clamped = min(value, low + size)
    clamped = clamped if clamped > low else low
    return clamped - value


def within_circle_shape(entity, x, y, radius):
    """Building-aware circle test: a building clamps the point into its square."""
    if not entity.building:
        r = entity.collision_radius
        return guarded_sum_of_squares(x - entity.x, y - entity.y) < i32((r + radius) * (r + radius))
    r = entity.collision_radius
    dx = _clamped_offset(x, entity.x - r, 2 * r)
    if dx > radius or dx < -radius:
        return False
    dy = _clamped_offset(y, entity.y - r, 2 * r)
    if dy > radius or dy < -radius:
        return False
    return i32(dx * dx + dy * dy) < i32(radius * radius)


class Area:
    """One area: where it is, how large, what it deals and whom it may reach."""

    __slots__ = ("x", "y", "radius", "damage", "tower_damage", "hit_id", "limit",
                 "own_side", "hits_air", "hits_ground", "split", "push", "push_x", "push_y")

    def __init__(self, x, y, radius, damage, tower_damage, hit_id, limit, own_side,
                 hits_air, hits_ground, split, push=0, push_x=0, push_y=0):
        self.x = x
        self.y = y
        self.radius = radius
        self.damage = damage
        self.tower_damage = tower_damage
        self.hit_id = hit_id
        self.limit = limit
        self.own_side = own_side
        self.hits_air = hits_air
        self.hits_ground = hits_ground
        self.split = split
        self.push = push
        self.push_x = push_x
        self.push_y = push_y


class AreaOutcome:
    __slots__ = ("in_circle", "validated", "victims", "damaged", "pushed")

    def __init__(self, in_circle, validated, victims, damaged, pushed):
        self.in_circle = in_circle
        self.validated = validated
        self.victims = victims
        self.damaged = damaged
        self.pushed = pushed


class AreaQueries:
    """What the area asks of the battle about a victim."""

    def untouchable(self, victim):
        return False

    def damage(self, victim, damage, hit_id):
        raise NotImplementedError

    def push(self, victim, x, y, distance):
        raise NotImplementedError


class AreaDamage:
    """Damage that lands on an area: which entities are hit, and what each takes."""

    @staticmethod
    def damage(owner, entities, area, queries, validator_queries=STANDARD_VALIDATOR_QUERIES,
               chain=None):
        victims = []
        in_circle = []
        validated = []
        tower_slot_taken = False
        for entity in entities:
            accepted = shared_validate(owner, entity, area.own_side, False, True, False,
                                       validator_queries)
            if within_circle_shape(entity.entity, area.x, area.y, area.radius):
                in_circle.append(entity)
                if accepted:
                    validated.append(entity)
            if not accepted:
                continue
            if entity.air() and not area.hits_air:
                continue
            if entity.ground() and not area.hits_ground:
                continue
            if queries.untouchable(entity):
                continue
            if not within_circle_shape(entity.entity, area.x, area.y, area.radius):
                continue
            if chain is not None:
                if (chain[2] >= 1
                        and not within_circle_shape(entity.entity, chain[0], chain[1], chain[2])):
                    continue
                if entity.id() in chain[3]:
                    continue
                chain[3].append(entity.id())
            if entity.tower_flag() and tower_slot_taken:
                continue
            victims.append(entity)
            tower_slot_taken |= entity.tower_flag()
            if area.limit >= 1 and len(victims) >= area.limit:
                break

        damage = area.damage
        tower_damage = area.tower_damage
        if area.split and victims:
            n = len(victims)
            damage = div_or_zero(damage + n - 1, n)
            tower_damage = div_or_zero(tower_damage + n - 1, n)
        damaged = []
        pushed = []
        for victim in victims:
            if not victim.hit_points_present:
                continue
            dealt = tower_damage if victim.crown_tower_target else damage
            if dealt >= 1:
                queries.damage(victim, dealt, area.hit_id)
                damaged.append(victim)
            if area.push >= 1 and queries.push(victim, area.push_x, area.push_y, area.push):
                pushed.append(victim)
        return AreaOutcome(in_circle, validated, victims, damaged, pushed)
