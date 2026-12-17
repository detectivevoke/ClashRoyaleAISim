"""Small shared helpers for the evo-g evolution modules (Giant Snowball, Goblin
Cage, Goblin Drill, Goblin Giant, Hunter, Ice Spirit).

Every function here is pure engine plumbing: it reads or writes the Battle and
Unit objects the caller passes, and never edits battle.py. The modules that use
it are listed in docs/hooks/evo_*.md with the hook that wires them in.
"""

from .._cext import units_having as _c_units_having
from ..battle import TICK_MS, Unit, UnitDamageQueries, _rarity, _stat
from ..combat import DamageApplication, within_circle_shape
from ..fixedmath import div_or_zero, guarded_sum_of_squares, isqrt

STEP_MS = TICK_MS
HALF_TILE = 500


def level_stat(base, level, rarity_row, mode=1):
    """A row value at a card level, scaled by the row's own rarity table.

    mode 1 is the damage curve, mode 2 the hit-point curve (battle._stat).
    """
    return _stat(base, level, _rarity(rarity_row), mode)


def effects(battle, key):
    """One module's list of world effects (rolls, crystals, nets) on a battle."""
    table = getattr(battle, "evo_g_effects", None)
    if table is None:
        table = {}
        battle.evo_g_effects = table
    return table.setdefault(key, [])


def tick_effects(battle, key):
    """Steps one module's world effects once; finished effects are dropped."""
    current = effects(battle, key)
    if not current:
        return
    for effect in list(current):
        if not effect.done:
            effect.tick(battle)
    # An effect a tick made (a net's grounding) joined ``current`` and waits
    # for the next tick, as an action scheduled from a run pass does.
    battle.evo_g_effects[key] = [effect for effect in current if not effect.done]


def units_having(units, name):
    """The units that carry a module's state under the attribute ``name``."""
    return [unit for unit in units if getattr(unit, name, None) is not None]


if _c_units_having is not None:
    units_having = _c_units_having          # noqa: F811 - the same, in C


def alive(unit):
    return unit is not None and not unit.dead and not unit.removed


def enemies_in_circle(battle, side, x, y, radius, ground=True, air=True,
                      buildings=True, troops=True, towers=True):
    """Live enemy bodies the circle reaches, in the battle's unit order.

    A building is reached when its square comes within the radius, anything
    else when its centre lies strictly within the radius plus its collision
    radius (combat.within_circle_shape, the area test crforge's circle hits use,
    AreaEffectEntity.filterListed @ 1f4243c4aec474199ba83edc329b651686c350c6).
    """
    found = []
    for unit in battle.units:
        if not alive(unit) or unit.side == side or unit.hp is None:
            continue
        tower = unit.kind in ("king", "princess")
        if tower and not towers:
            continue
        if not tower:
            if unit.entity.building and not buildings:
                continue
            if not unit.entity.building and not troops:
                continue
        if unit.entity.air and not air:
            continue
        if not unit.entity.air and not ground:
            continue
        if within_circle_shape(unit.entity, x, y, radius):
            found.append(unit)
    return found


class _PassHidden(UnitDamageQueries):
    """Damage queries that let a hit through on a hidden or held unit, as a
    capture's hits pass the unit they hold (CaptureHost.hit)."""

    def untouchable(self):
        return False

    def hidden(self):
        return False


def hit(battle, attacker, unit, damage, tower_damage=None, pass_hidden=False):
    """One direct hit; a crown tower takes ``tower_damage`` when given.

    Returns True when the hit killed the unit (its death slot has run).
    """
    if not alive(unit) or unit.hp is None:
        return False
    if unit.kind in ("king", "princess") and tower_damage is not None:
        damage = tower_damage
    queries_class = _PassHidden if pass_hidden else UnitDamageQueries
    queries = queries_class(unit, attacker, battle._new_id())
    result = DamageApplication.damage(unit.hp, damage, 0, 0, 0, queries)
    if result.died:
        battle.on_death(unit)
        return True
    return False


def freeze(battle, unit, name, duration_ms):
    """A -100 speed and hit-speed buff: the engine's stun window."""
    unit.apply_status(name, battle.time_ms + duration_ms, 0.0, 0.0)


def slow(battle, unit, name, duration_ms, percent):
    """A speed and hit-speed slow of ``percent`` (35 for a -35 row)."""
    multiplier = (100 - percent) / 100.0
    unit.apply_status(name, battle.time_ms + duration_ms, multiplier, multiplier)


def distance(ax, ay, bx, by):
    return isqrt(guarded_sum_of_squares(ax - bx, ay - by))


def step_toward(x, y, tx, ty, speed):
    """One move of ``speed`` toward a point, truncated; lands on it when near."""
    dx = tx - x
    dy = ty - y
    length = isqrt(guarded_sum_of_squares(dx, dy))
    if length <= speed:
        return tx, ty, True
    return x + div_or_zero(dx * speed, length), y + div_or_zero(dy * speed, length), False


def spawn_row_unit(battle, side, kind, x, y, card, row, level, deploy_ms=0):
    """Registers one body built straight from a shipped row (no card alias).

    Used where the evolved form stands on a base row the card alias does not
    resolve to (the surfaced Goblin Drill building, whose card resolves to the
    digging GoblinDrillDig). The row must be in card_data_all.CARDS.
    """
    unit = Unit(battle, battle._new_id(), side, kind, x, y, card, level,
                row_override=row, deploy_ms=deploy_ms)
    battle._register(unit)
    battle._rebuild_index()
    return unit


def spawn_character(battle, side, card, x, y, level, deploy_ms=None):
    """Makes one character through the engine's own spawn and returns it."""
    before = len(battle.units)
    battle._spawn(side, card, x, y, level=level, deploy_ms=deploy_ms)
    made = battle.units[before:]
    return made[0] if made else None


def set_untargetable(unit, on):
    bit = getattr(unit.entity.flag_bits, "untargetable", 0)
    if on:
        unit.entity.flags |= bit
    else:
        unit.entity.flags &= ~bit
