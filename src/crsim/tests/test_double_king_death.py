"""Both kings falling on the same tick is a draw, not side 1's win.

Ported from crforge core/src/main/java/org/crforge/core/battle/match/
LadderMatch.java @ 1f4243c4aec474199ba83edc329b651686c350c6:

* crowns(side) is 3 when the other side's king is dead (906-918);
* decided() is true once either king is dead (964-975);
* a decided match with equal crowns goes to the tiebreaker
  (tiebreakerArmed, 825-827), whose drain step sees a tower below 1 and sets
  tiebreakDone (627-633); the match then ends with
  winner = taken0 < taken1 ? 1 : taken0 > taken1 ? 0 : -1 (808-819), so a
  3-3 double king death has no winner.

The port returned winner 1 as soon as it saw side 0's king dead, before it
looked at side 1's.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle


def _fell(battle, side):
    king = battle.find_king(side)
    king.hp.hit_points = 0
    battle.on_death(king)


class DoubleKingDeathTest(unittest.TestCase):

    def test_both_kings_falling_together_is_a_draw(self):
        battle = Battle()
        _fell(battle, 0)
        _fell(battle, 1)
        self.assertEqual((battle.crowns(0), battle.crowns(1)), (3, 3))
        battle._check_win()
        self.assertTrue(battle.game_over)
        self.assertIsNone(battle.winner)

    def test_a_single_fallen_king_still_loses(self):
        for side in (0, 1):
            with self.subTest(side=side):
                battle = Battle()
                _fell(battle, side)
                battle._check_win()
                self.assertTrue(battle.game_over)
                self.assertEqual(battle.winner, 1 - side)


if __name__ == "__main__":
    unittest.main()
