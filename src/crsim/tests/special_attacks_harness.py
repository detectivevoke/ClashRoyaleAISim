"""Test helpers for src/crsim/special_attacks.py.

The four hooks the development notes describes live in battle.py, so these
helpers drive a plain Battle.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle


def battle(cards0=("Knight",), cards1=("Knight",), seed=0x12345678):
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return Battle(decks=(deck0, deck1), seed=seed)


def spawn(b, side, card, x, y, frozen=False, level=None):
    before = len(b.units)
    b._spawn(side, card, x, y, wait_ms=200000 if frozen else 0, deploy_ms=0, level=level)
    return b.units[before]


def hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points
