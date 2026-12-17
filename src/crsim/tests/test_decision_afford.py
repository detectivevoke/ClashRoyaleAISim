"""The settings of crsim.rl.decision_afford. Run from src/crsim/tests: python -m unittest test_decision_afford"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_afford as DA  # noqa: E402
from test_decision_siege import BASE, board, decide  # noqa: E402

PUSH = ("MiniPekka", "HogRider", "Pekka", "Knight", "Archer", "Skeletons", "Log", "Fireball")


class AffordTest(unittest.TestCase):
    def test_quiet_board_changes_nothing(self):
        obs, ctx, _ = board(None)
        want = decide(BASE, obs, ctx)
        for spec in (",afford=0", ",afford=1", ",walls=1", ",crossing=110"):
            self.assertEqual(want, decide(BASE + spec, obs, ctx), spec)

    def test_an_attacker_on_its_way_makes_elixir_dear(self):
        def price(y, elixir):
            obs, ctx, view = board("MiniPekka", 3500, y, elixir, PUSH)
            ahead = DA.coming(view, None, 60)
            hand = [D.H.card_key(s.info.row) for s in view.slots]
            skeletons = D.Option(1, "Skeletons", 1.0, 14500.0, 1500.0, "cycle")
            musketeer = D.Option(2, "Musketeer", 4.0, 14500.0, 15500.0, "attack")
            return ahead, DA.price(skeletons, view, hand, ahead), DA.price(musketeer, view, hand, ahead)
        ahead, small, large = price(24500, 4)
        self.assertEqual(set(ahead), {"MiniPekka"})
        self.assertGreater(large, 0.5)                  # the Cannon or Knight could not be paid
        self.assertGreater(large, small)
        _, _, rich = price(24500, 10)
        self.assertLess(rich, large)                    # enough left: cheaper

    def test_it_waits_more_and_only_its_scores_change(self):
        obs, ctx, _ = board("MiniPekka", 3500, 24500, 4, PUSH)
        _, plain = decide(BASE, obs, ctx)
        _, priced = decide(BASE + ",afford=1", obs, ctx)
        self.assertEqual(set(plain), set(priced))
        self.assertEqual(plain[(0, None)], priced[(0, None)])
        self.assertTrue(all(priced[k]["score"] <= plain[k]["score"] + 1e-9 for k in plain))
        self.assertTrue(any(priced[k]["score"] < plain[k]["score"] - 0.01 for k in plain))

    def test_more_tiles_for_a_building(self):
        obs, ctx, _ = board("MiniPekka", 3500, 18500, 6, PUSH)
        _, plain = decide(BASE, obs, ctx)
        _, walls = decide(BASE + ",walls=1", obs, ctx)
        self.assertLess(set(plain), set(walls))
        self.assertTrue(all(a == 0 or obs["action_mask"][a] for a, _ in walls))

    def test_longer_look_only_while_something_crosses(self):
        cfg = D.config_from_spec("horizon=60,crossing=110")
        for y, want in ((18500, 110), (26500, 60)):
            _, _, view = board("MiniPekka", 3500, y, 6, PUSH)
            self.assertEqual(DA.look(cfg, view), want)
        for bad in ("crossing=7", "afford=-1", "horizon=0,afford=1"):
            with self.assertRaises(ValueError):
                D.config_from_spec(bad)

    def test_crossing_is_the_longer_look_under_every_score(self):
        for score in ("basic", "cost", "lead"):
            for y, look in ((18500, 110), (26500, 60)):
                obs, ctx, _ = board("MiniPekka", 3500, y, 6, PUSH)
                spec = "lookahead:ties=1,spots=1,incoming=1,hold=1,score=%s,horizon=" % score
                self.assertEqual(decide(spec + "60,crossing=110", obs, ctx), decide(spec + str(look), obs, ctx), (score, y))
        with self.assertRaises(ValueError):
            D.config_from_spec("horizon=60,crossing=110,deep=260")

    def test_no_hidden_information(self):
        obs, ctx, _ = board("MiniPekka", 3500, 24500, 4, PUSH)
        spec = BASE + ",afford=1,walls=1,crossing=110"
        want = decide(spec, obs, ctx)
        them = ctx._env.bridge.battle.sides[1]
        them.elixir = 0
        them.hand.slots[:], them.hand.queue[:4] = list(them.hand.queue[:4]), list(them.hand.slots)
        self.assertEqual(want, decide(spec, obs, ctx))


if __name__ == "__main__":
    unittest.main()
