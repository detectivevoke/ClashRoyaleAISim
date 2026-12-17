"""Regression tests for the bridge-tools review findings (G1..G5).

Each test fails on the code before its fix and passes after it.  G1's proof
lives in `test_bridge_hand_parity.py` (the recorded dealt queue survives
`set_hand`); the rest are here.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B


class CounterfactualComparesAtTheObservedTickTest(unittest.TestCase):
    """G2: every candidate is folded to `observed["tick"]`."""

    TRUE_PLAY = {"tick": 10, "team": 0, "card": "Knight", "tile": (3500, 14000)}

    def test_a_later_log_line_does_not_move_the_compared_board(self):
        # The vision log keeps growing after the frame being explained.
        log = [dict(self.TRUE_PLAY, tile=(9000, 14000)),
               {"tick": 400, "kind": "match_end", "team": 0, "side": "king"}]
        observed = B.replay_from_seed([self.TRUE_PLAY], seed=5, stop_tick=40).snapshot()
        self.assertEqual(observed["tick"], 40)
        alternatives = [(0, dict(self.TRUE_PLAY)),
                        (0, dict(self.TRUE_PLAY, tile=(15000, 14000)))]
        best, distance, results = B.counterfactual(observed, log, alternatives, seed=5)
        self.assertEqual(best, (0, alternatives[0][1]))
        # Folded to tick 40 the true edit reproduces the frame exactly; folded
        # to tick 400 the Knight had walked away and the distance was not 0.
        self.assertEqual(distance, 0.0)
        self.assertEqual(len(results), 2)

    def test_a_log_ending_before_the_frame_is_stepped_to_it(self):
        observed = B.replay_from_seed([self.TRUE_PLAY], seed=5, stop_tick=200).snapshot()
        best, distance, _ = B.counterfactual(
            observed, [dict(self.TRUE_PLAY, tile=(9000, 14000))],
            [(0, dict(self.TRUE_PLAY))], seed=5)
        self.assertEqual(distance, 0.0)

    def test_an_observation_without_a_tick_is_refused(self):
        with self.assertRaises(ValueError):
            B.counterfactual({"towers": {}, "units": []}, [], [], seed=5)


class HeroDeclarationIsPerTeamTest(unittest.TestCase):
    """G3: an ability line declares a hero for its own team only."""

    LOG = [
        {"tick": 5, "team": 0, "card": "MegaMinion", "tile": (9000, 12000)},
        {"tick": 5, "order": 1, "team": 1, "card": "MegaMinion", "tile": (9000, 20000)},
        # Re-pinned (was tick 30): the ability system refuses the warp until
        # the body has landed and its mark has a target (1500 ms after start).
        {"tick": 80, "kind": "ability", "team": 1, "card": "MegaMinion", "slot": 0},
    ]

    def bodies(self, bridge):
        return {unit.side: unit for unit in bridge.battle.units
                if unit.card == "MegaMinion"}

    def test_the_other_team_keeps_its_plain_body(self):
        bodies = self.bodies(B.replay_from_seed(self.LOG, stop_tick=80))
        self.assertTrue(bodies[1].hero_form)
        self.assertEqual(bodies[1].row, "MegaMinionHero")
        self.assertEqual(bodies[1].ability_charges, 0)
        # Before G3 team 0's play was retyped to MegaMinionHero as well.
        self.assertFalse(bodies[0].hero_form)
        self.assertEqual(bodies[0].row, "MegaMinion")

    def test_a_numeric_id_declares_the_same_hero(self):
        log = [dict(event) for event in self.LOG]
        log[2] = dict(log[2], card=B.card_id("MegaMinion"))
        bodies = self.bodies(B.replay_from_seed(log, stop_tick=80))
        self.assertTrue(bodies[1].hero_form)
        self.assertFalse(bodies[0].hero_form)


if __name__ == "__main__":
    unittest.main()
