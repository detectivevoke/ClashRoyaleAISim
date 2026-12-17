"""Conformance: crforge battle/match LadderMatchTest behaviours ported onto the port's Battle.

Mirrors crforge core/src/test/java/org/crforge/core/battle/match/LadderMatchTest.java
@ 1f4243c4. crforge's Standard1v1Battle seeds its world with BattleWorld.DEFAULT_SEED = 1 and
adds player word 0 to each shuffle draw; the port's Battle(seed=1) deals side 0 the same way
(word = side), so side 0's opening hand is comparable.

Where crforge pins a refusal code or a step count the port does not model, the test keeps the
part the port can express and says so ("partial").
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.combat import DamageApplication, DamageQueries

DECK = ["Knight", "Archer", "Giant", "MiniPekka", "Musketeer", "Valkyrie", "Barbarians", "Minions"]


def towers(battle, side, kind):
    return [u for u in battle.units if u.side == side and u.kind == kind]


def kill(battle, unit):
    """Take a tower's last hit point through the damage path, then the engine's death path."""
    unit.hp.hit_points = 1
    if not DamageApplication.damage(unit.hp, 109, 0, 0, 0, DamageQueries()).died:
        raise AssertionError("the killing hit did not kill")
    battle.on_death(unit)


def step_until_over(battle, limit=400):
    for n in range(1, limit + 1):
        battle.step()
        if battle.game_over:
            return n
    return None


class LadderMatchConformanceTest(unittest.TestCase):
    # LadderMatchTest.java:62 theGatesRefuse
    # (partial: crforge's refusal codes 9 / 0xd collapse to the port's can_play boolean)
    # real-game: verified (only the four cards in hand can be played, and a card needs its full
    # elixir cost: CR wiki "Elixir"); starting elixir 6 is unverified, see docs/CONFORMANCE.md
    def test_the_gates_refuse(self):
        b = Battle(decks=(DECK, DECK), seed=1)
        self.assertEqual([DECK[i] for i in b.sides[0].hand.slots], ["Valkyrie", "Giant", "Archer", "Minions"])
        self.assertFalse(b.can_play(0, "Knight"))
        self.assertTrue(b.can_play(0, "Archer"))
        self.assertTrue(b.play_card(0, "Archer", 3500, 10000))
        self.assertEqual(b.whole_elixir(0), 3)
        self.assertFalse(b.can_play(0, "Giant"))

    # LadderMatchTest.java:79 aFallenKingEndsTheMatch
    # (partial: winner and crowns; crforge's end-screen timer of 51 and the 79 steps to isOver
    #  are not modelled by the port, whose kill path here is direct)
    # real-game: verified (destroying the King Tower wins with three crowns, CR wiki "Crowns")
    def test_a_fallen_king_ends_the_match(self):
        b = Battle(decks=(DECK, DECK), seed=1)
        b.step()
        kill(b, towers(b, 1, "king")[0])
        self.assertIsNotNone(step_until_over(b))
        self.assertEqual(b.winner, 0)
        self.assertEqual(b.crowns(0), 3)

    # LadderMatchTest.java:118 aPrincessTowerCountsFromItsRemoval
    # (partial: the crown count before and after; the observer timing inside the step is not ported)
    # real-game: verified (each Princess Tower is one crown, CR wiki "Crowns")
    def test_a_princess_tower_counts_as_a_crown(self):
        b = Battle(decks=(DECK, DECK), seed=1)
        b.step()
        self.assertEqual((b.crowns(0), b.crowns(1)), (0, 0))
        kill(b, towers(b, 1, "princess")[0])
        b.step()
        self.assertEqual((b.crowns(0), b.crowns(1)), (1, 0))

    # LadderMatchTest.java:173 bothKingsFallingTogetherEndInADraw
    # engine divergence: Battle._check_win scans side 0 first and awards side 1 the win as soon as
    # one king is down; crforge leaves the crowns 3-3, runs the tiebreaker (3300 ms) and ends a draw
    # (winner -1). The port has no draw winner value at all.
    # real-game: verified (both King Towers destroyed at once is a draw, CR wiki "Battle")
    def test_both_kings_falling_together_end_in_a_draw(self):
        b = Battle(decks=(DECK, DECK), seed=1)
        b.step()
        kill(b, towers(b, 0, "king")[0])
        kill(b, towers(b, 1, "king")[0])
        step_until_over(b)
        self.assertEqual((b.crowns(0), b.crowns(1)), (3, 3))
        self.assertNotIn(b.winner, (0, 1))

    # LadderMatchTest.java:449 theDrainSteps
    # real-game: unverified (tiebreaker tower drain rates are not publicly documented; the
    # real game does drain towers after overtime, CR wiki "Tiebreaker")
    def test_the_drain_steps(self):
        for lowest, step in [(1, 1), (20, 1), (21, 10), (199, 10), (200, 20), (499, 20), (500, 40),
                             (999, 40), (1000, 50), (4824, 50)]:
            self.assertEqual(Battle.drain_step(lowest), step, lowest)


if __name__ == "__main__":
    unittest.main()
