# The two air disagreements pinned by test_air_semantics.py, now closed against
# crforge @ 1f4243c4aec474199ba83edc329b651686c350c6:
#
#   * GridMovementQueries.java:357-365 - a direct-path flyer's waypoint is its
#     reference plus normalize(owner - reference) * attackRange, not the raw
#     reference. A SkeletonBalloon at (9000, 16450) chasing the Tesla at
#     (9000, 18000) with attack range 850 now asks for (9000, 17150).
#   * BuffPush.java:117 - pushStuck is cleared for an air or hovering victim,
#     so the Tornado pull is not water-clamped for them (BuffPushTest.java:62-69
#     pins the flyer crossing). A ground victim still stops at the river.
#
# Measured on the shipped level-11 rows, 50 ms ticks, victim at (1500, 17500)
# cast toward (1500, 12500), 21 ticks. (Was victim (1750, 17500), cast
# (1750, 12000): play_card places through deploy_mask, which lands a spell on
# its tile centre, (1500, 12500); the probe now aims there directly.) Before the fix Minion stopped at 17176,
# LavaHound at 17014 and Knight at 17068. After it:
#
#   victim      air   final y   water (rows 30-33, y 15000-17000)
#   ----------  ----  --------  --------------------------------
#   Minion      yes   12500     crossed, reaches the centre
#   LavaHound   yes   14098     crossed
#   Knight      no    17068     clamped at the river's edge
#
# Measured 2026-11-30.

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim.battle import Battle  # noqa: E402
from crsim.targeting import AttackRange  # noqa: E402

FREEZE_MS = 200000


def _spawn(battle, side, card, x, y, wait_ms=0):
    before = len(battle.units)
    battle._spawn(side, card, x, y, wait_ms=wait_ms)
    for unit in battle.units[before:]:
        if unit.card == card:
            return unit
    raise AssertionError("_spawn(%r) created no unit" % (card,))


def _arm(battle, card):
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)


def _tornado(card, sx, sy, cx, cy, ticks=21):
    battle = Battle(decks=(("Tornado",) * 8, ("Tornado",) * 8))
    _arm(battle, "Tornado")
    victim = _spawn(battle, 1, card, sx, sy, wait_ms=FREEZE_MS)
    battle.play_card(0, "Tornado", cx, cy)
    for _ in range(ticks):
        battle.step()
    return victim.entity.x, victim.entity.y


class DirectWaypointTest(unittest.TestCase):
    def test_the_direct_path_flyer_stops_its_attack_range_short_of_the_reference(self):
        battle = Battle()
        _spawn(battle, 1, "Tesla", 9000, 18000, wait_ms=FREEZE_MS)
        balloon = _spawn(battle, 0, "SkeletonBalloon", 9000, 16000)
        for _ in range(25):
            battle.step()
        reference = balloon.target.reference
        self.assertIsNotNone(reference)
        self.assertEqual((balloon.entity.x, balloon.entity.y), (9000, 16450))
        self.assertEqual((reference.x(), reference.y()), (9000, 18000))
        self.assertEqual(AttackRange.attack_range(balloon.target), 850)
        self.assertEqual(balloon.movement_queries.special_waypoint(),
                         [9000, 17150])
        print("\nDIRECT WAYPOINT: %s"
              % (balloon.movement_queries.special_waypoint(),))


class TornadoWaterTest(unittest.TestCase):
    def test_air_crosses_the_river_while_ground_still_clamps(self):
        measured = {card: _tornado(card, 1500, 17500, 1500, 12500)[1]
                    for card in ("Minion", "LavaHound", "Knight")}
        self.assertEqual(measured, {"Minion": 12500,
                                    "LavaHound": 14098,
                                    "Knight": 17068})
        for card in ("Minion", "LavaHound"):
            self.assertLess(measured[card], 15000, card)
        self.assertGreaterEqual(measured["Knight"], 17000)
        print("\nTORNADO WATER: %s" % measured)


if __name__ == "__main__":
    unittest.main()
