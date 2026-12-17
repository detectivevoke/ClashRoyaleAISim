"""Small helpers shared by the evo-h evolution modules (Inferno Dragon, Minion Horde,
Musketeer, P.E.K.K.A, Princess, Royal Ghost).

Every helper takes the Battle / Unit it needs as an argument and never edits engine
state beyond what its caller asks, so the modules stay pure and testable without a
battle.py hook.
"""

from ..battle import ALL_CARDS, CARDS, COMMON, TICK_MS, _rarity, _stat


def scaled(base, unit, mode=1, rarity=None):
    """A base stat at the unit's level, by its (crforge-declared) rarity: card damage
    mode 1 unless told otherwise."""
    return _stat(base, unit.level, rarity if rarity is not None else _rarity(unit.card), mode)


def scaled_common(base, level, mode=1):
    """A buff or area row's stat at a level: the rows these evos use all say Rarity Common."""
    return _stat(base, level, COMMON, mode)


def row_of(unit):
    return CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}


def mark_evolved(unit, evolved_row):
    """Records the evolved row on a body built from its base card, the pattern §1.1 of
    the development notes sets: ``unit.card`` stays the base card, the evolved row is
    remembered beside it."""
    unit.evolved_row = evolved_row
    return unit


def alive(unit):
    return unit is not None and not unit.dead and not unit.removed


__all__ = ["scaled", "scaled_common", "row_of", "mark_evolved", "alive", "TICK_MS"]
