"""Standing where a Rocket pays, waking the king (crsim.rl.decision_exposed)."""

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as E  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_exposed as X  # noqa: E402
from crsim.rl import search as S  # noqa: E402

HOG = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log")
BAIT = ("GoblinBarrel", "Princess", "GoblinGang", "Knight", "InfernoTower", "IceSpirits", "Rocket", "Log")


def model(*hand, elixir=8.0):
    return types.SimpleNamespace(hand=list(hand), elixir=elixir)


class ExposedTest(unittest.TestCase):
    def setUp(self):
        self.env = E.CrsimEnv(decks=(HOG, BAIT), opponent=None, agent_team=0, max_ticks=7200)
        self.env.reset(seed=3)
        self.battle = self.env.bridge.battle

    def put(self, side, card, x, y):
        self.battle.sides[side].elixir = 100000
        self.battle._spawn(side, card, x, y, level=11)

    def test_the_spells_are_known(self):
        rocket, fireball = X.spell("Rocket"), X.spell("Fireball")
        self.assertGreater(rocket[1], 1200)
        self.assertTrue(600 < fireball[1] < 800)
        self.assertTrue(120 < fireball[2] < 200, fireball)
        self.assertIsNone(X.spell("Log"))
        self.assertIsNone(X.spell("Knight"))

    def test_a_musketeer_beside_the_tower_is_worse_than_one_in_the_open(self):
        rocket = model("Rocket")
        self.assertEqual(X.exposure(self.battle, 0, rocket), 0.0)
        self.put(0, "Musketeer", 9000, 12500)
        alone = X.exposure(self.battle, 0, rocket)
        self.put(0, "Musketeer", 3500, 7500)
        beside = X.exposure(self.battle, 0, rocket)
        self.assertGreater(beside, alone)
        self.assertEqual(X.exposure(self.battle, 0, model("Knight", "Log")), 0.0)
        self.assertEqual(X.exposure(self.battle, 0, model("Rocket", elixir=2.0)), 0.0)

    def test_waking_the_king_is_no_gain(self):
        cfg = D.config_from_spec("horizon=60,king=2")
        base = S.score_state(self.battle, 0)
        before = S.leaf_value(self.battle, 0, base, S.SearchConfig())
        X.note(base, self.battle, cfg)
        king = self.battle.find_king(1)
        king.hp.hit_points -= 159
        king.activation_delay_ms = 3300
        plain = {k: v for k, v in base.items() if k != "care"}
        self.assertGreater(S.leaf_value(self.battle, 0, plain, S.SearchConfig()), before)
        self.assertLess(S.leaf_value(self.battle, 0, base, S.SearchConfig()), before)
        ours = S.score_state(self.battle, 1)
        X.note(ours, self.battle, cfg)                   # awake already: nothing more to lose
        self.assertEqual(X.worth(self.battle, 0, ours, None), 0.0)


if __name__ == "__main__":
    unittest.main()
