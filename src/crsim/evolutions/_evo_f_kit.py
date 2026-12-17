"""Small shared helpers for the evolution modules built by evo-f.

Baby Dragon, Dart Goblin, Electro Dragon, Electro Giant, Executioner, Furnace and
Giant use these. Everything here takes the Battle and Unit objects it needs as
arguments, so nothing in battle.py has to change for the modules to be tested.

An evolved body keeps its base row in ``unit.row``. The generator does not yet
emit the ``*_EV1`` character rows, and several
battle.py paths read ``ALL_CARDS[unit.row]`` (ignore_pushback, death columns). So
the evolved row's name is kept in ``unit.evolved_row`` instead. For these seven
cards the 16.635.8 ``*_EV1`` rows publish the same stats as the base rows
(Hitpoints, Damage, HitSpeed, Range, Speed); only the actions differ.
"""

from ..battle import TICK_MS, Unit, UnitDamageQueries, _rarity, _stat
from ..combat import DamageApplication
from ..entity import has_flag
from ..fixedmath import guarded_sum_of_squares, isqrt, normalize
from ..evolution import add_kit_tick
from ..scaling import COMMON

__all__ = [
    "TICK_MS", "spawn_evolved", "card_damage", "card_hitpoints", "alive", "forward",
    "distance", "touches", "deal", "evo_state", "enemies", "allies", "is_tower",
    "is_character", "stunned", "direction_offset", "Unit", "_rarity", "add_effect",
    "tick_effects",
]


def spawn_evolved(battle, side, card, evolved_row, x, y, level=None, **kwargs):
    """Spawns ``card``'s body at (x, y) and marks it as ``evolved_row``.

    Returns the body. ``kwargs`` go to ``Battle._spawn`` (wait_ms, deploy_ms).
    """
    before = len(battle.units)
    battle._spawn(side, card, x, y, level=level, **kwargs)
    bodies = battle.units[before:]
    from ..evolution import registered
    evolution = registered(evolved_row) or registered(card)
    for body in bodies:
        body.evolved_row = evolved_row
        if evolution is not None:
            # evolution-core dispatches this body's hooks from now on.
            body.evolved = True
            body.evolution = evolution
    if evolution is not None:
        battle.evolution.activate()
    return bodies[0]


def card_damage(base, level, rarity=COMMON):
    """A damage value at a card level, scaled as a card's damage (mode 1)."""
    return _stat(base, level, rarity, 1)


def card_hitpoints(base, level, rarity=COMMON):
    """A hit-points value at a card level, scaled as a card's hit points (mode 2)."""
    return _stat(base, level, rarity, 2)


def alive(unit):
    return unit is not None and not unit.dead and not unit.removed and unit.hp is not None


def forward(side):
    """+1 for side 0 (it attacks toward larger y), -1 for side 1."""
    return 1 if side == 0 else -1


def distance(ax, ay, bx, by):
    return isqrt(guarded_sum_of_squares(bx - ax, by - ay))


def touches(unit, x, y, radius):
    """A circle of ``radius`` at (x, y) reaches the unit's body (centre plus its radius)."""
    reach = radius + unit.entity.collision_radius
    return guarded_sum_of_squares(unit.entity.x - x, unit.entity.y - y) <= reach * reach


def is_tower(unit):
    return unit.kind in ("king", "princess")


def is_character(unit):
    """A troop: not a placed building and not a crown tower."""
    return unit.kind == "troop" and not unit.entity.building


def enemies(battle, side):
    return [u for u in battle.units if alive(u) and u.side != side]


def allies(battle, side):
    return [u for u in battle.units if alive(u) and u.side == side]


def stunned(battle, unit):
    """COMBAT_DISABLED in the engine's terms: a stun or freeze is running."""
    return unit.stun_until_ms > battle.time_ms


def deal(battle, attacker, victim, amount, hit_id=None):
    """One direct damage event, through the engine's damage path. Returns the result."""
    if not alive(victim) or amount <= 0:
        return None
    if hit_id is None:
        hit_id = battle._new_id()
    queries = UnitDamageQueries(victim, attacker, hit_id)
    result = DamageApplication.damage(victim.hp, amount, 0, 0, 0, queries)
    if result.died:
        battle.on_death(victim)
    return result


def evo_state(unit, factory):
    """The unit's evolution state object, made by ``factory()`` on first use."""
    state = getattr(unit, "evo_state", None)
    if state is None:
        state = factory()
        unit.evo_state = state
    return state


def direction_offset(unit, length):
    """crforge direction_offset_x/_y: the unit's facing rescaled to ``length``.

    A negative length points behind the unit. With no facing yet, the side's
    forward direction is used (a freshly placed troop faces the enemy).
    """
    facing = [unit.entity.dir_x, unit.entity.dir_y]
    if facing == [0, 0]:
        facing = [0, 256 * forward(unit.side)]
    normalize(facing, length)
    return facing[0], facing[1]


def flagged(unit, name):
    return has_flag(unit.entity, name)


# -- effects that outlive their parent ------------------------------------------
#
# Area effects (rage areas, pulses, winds, poison clouds) and chain runs keep
# going after the unit that made them dies, and battle._cleanup takes a dead unit
# out of battle.units. So they live in one battle-level list, stepped once per
# tick by tick_effects. An effect is any object with tick(battle) -> bool (False
# once it has ended).

def add_effect(battle, effect):
    effects = getattr(battle, "evo_effects", None)
    if effects is None:
        effects = []
        battle.evo_effects = effects
    effects.append(effect)
    return effect


def tick_effects(battle):
    """Steps every effect once. One added during the pass starts on the next pass."""
    effects = getattr(battle, "evo_effects", None)
    if not effects:
        return
    battle.evo_effects = []
    kept = [e for e in effects if e.tick(battle)]
    battle.evo_effects = kept + battle.evo_effects


# evolution-core runs the effects pass once per step, after the step.
add_kit_tick("end", tick_effects)
