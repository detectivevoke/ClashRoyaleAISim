"""Variable vision (crsim.rl.decision_vision). Run from src/crsim/tests: python -m unittest test_decision_vision"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_vision as DV  # noqa: E402
from crsim.rl import push_prior as Q  # noqa: E402
from test_decision_siege import BASE, board, decide  # noqa: E402

PUSH = ("MiniPekka", "HogRider", "Pekka", "Knight", "Archer", "Skeletons", "Log", "Fireball")
WIDE = ",clock=240,breadth=3,foes=2,answers=4"


class VisionTest(unittest.TestCase):
    def test_the_clock_is_right(self):
        """Against the engine: when does it really first hurt the tower, unanswered?"""
        for card, y in (("MiniPekka", 18500), ("MiniPekka", 26500), ("Pekka", 18500), ("HogRider", 18500), ("Knight", 20500)):
            _, ctx, view = board(card, 3500, y, theirs=PUSH)
            battle, (seconds, _) = ctx._env.bridge.battle, DV.arrivals(view)[0]
            hp, t = D._tower_hp(battle, 0), 0
            while D._tower_hp(battle, 0) == hp and t < 800:
                battle.step()
                t += 1
            self.assertLess(abs(t / 20.0 - seconds), 2.0, (card, y, t / 20.0, seconds))

    def test_how_far(self):
        for y, want in ((18500, "coming"), (26500, "quiet")):
            _, _, view = board("MiniPekka", 3500, y, theirs=PUSH)
            mode, look, arrive, _ = DV.clock(D.config_from_spec("horizon=60,clock=240"), view)
            self.assertEqual(mode, want)
            self.assertEqual(look, arrive + 40 if arrive else 60)
        _, _, view = board(None)
        self.assertEqual(DV.clock(D.config_from_spec("horizon=60,clock=240"), view)[:3], ("quiet", 60, 0))

    def test_off_or_quiet_nothing_changes(self):
        for card, spec in ((None, ",clock=240,breadth=4"), ("MiniPekka", ",clock=0")):
            obs, ctx, _ = board(card, theirs=PUSH)
            self.assertEqual(decide(BASE, obs, ctx), decide(BASE + spec, obs, ctx))

    def test_the_clock_alone_is_a_longer_look(self):
        obs, ctx, view = board("MiniPekka", theirs=PUSH)
        look = DV.clock(D.config_from_spec("horizon=60,clock=240"), view)[1]
        self.assertEqual(decide(BASE + ",clock=240", obs, ctx),
                         decide(BASE.replace("=60", "=%d" % look), obs, ctx))

    def test_waiting_counts_with_the_answer_it_leaves(self):
        obs, ctx, _ = board("MiniPekka", theirs=PUSH)
        _, long = decide(BASE + ",clock=240", obs, ctx)
        _, wide = decide(BASE + WIDE, obs, ctx)
        self.assertEqual(set(long), set(wide))
        self.assertGreater(long[(0, None)]["our_tower_damage"], 500)
        self.assertLess(wide[(0, None)]["our_tower_damage"], long[(0, None)]["our_tower_damage"] / 2)
        self.assertEqual(sum(o["score"] > -1.5 for o in wide.values()), 3)

    def test_it_repeats_and_leaves_the_battle_alone(self):
        obs, ctx, _ = board("MiniPekka", theirs=PUSH)
        battle = ctx._env.bridge.battle
        before = battle.tick, [(u.card, u.entity.x, u.entity.y) for u in battle.units], len(battle.plays)
        self.assertEqual(decide(BASE + WIDE, obs, ctx), decide(BASE + WIDE, obs, ctx))
        self.assertEqual(before, (battle.tick, [(u.card, u.entity.x, u.entity.y) for u in battle.units], len(battle.plays)))

    def test_no_hidden_information(self):
        obs, ctx, _ = board("MiniPekka", theirs=PUSH)
        want = decide(BASE + WIDE, obs, ctx)
        them = ctx._env.bridge.battle.sides[1]
        them.elixir = 0
        them.hand.slots[:], them.hand.queue[:4] = list(them.hand.queue[:4]), list(them.hand.slots)
        self.assertEqual(want, decide(BASE + WIDE, obs, ctx))

    def test_their_futures(self):
        """Drawn from what was shown, they repeat, change the scores and read nothing hidden."""
        obs, ctx, _ = board("MiniPekka", theirs=PUSH)
        for spec in (WIDE + ",futures=6", WIDE.replace("answers=4", "answers=0") + ",futures=6"):
            want = decide(BASE + spec, obs, ctx)
            self.assertEqual(want, decide(BASE + spec, obs, ctx))
            with mock.patch.object(DV, "futures", return_value=[[(106, "HogRider", 14500.0, 18500.0)]] * 3):
                self.assertNotEqual(want, decide(BASE + spec, obs, ctx))     # a drawn push counts
            them = ctx._env.bridge.battle.sides[1]
            them.hand.slots[:], them.hand.queue[:4] = list(them.hand.queue[:4]), list(them.hand.slots)
            self.assertEqual(want, decide(BASE + spec, obs, ctx))

    def test_the_plan(self):
        obs, ctx, view = board("MiniPekka", theirs=PUSH)
        me = D.make_player(BASE + WIDE + ",keep=0.5")
        me.reset(5)
        me.expert._track(ctx)
        tracker = me.expert.tracker
        wait, play = D.Option(0), D.Option(7, "Knight", 3.0, 3500.0, 9500.0)
        plan = DV.planned(None, wait, {(0, None): (play, 40)}, view, tracker, 5)
        self.assertEqual((plan.action, plan.due), (7, view.tick + 40))
        self.assertIs(DV.planned(plan, wait, None, view, tracker, 5), plan)      # no new look: it stands
        self.assertIsNone(DV.planned(plan, play, {play.key: None}, view, tracker, 5))
        for due, want in ((view.tick + 40, 0), (view.tick, 7)):
            wait.outcome, play.outcome = {"score": 0.1}, {"score": 0.1}
            DV.prefer([wait, play], plan._replace(due=due), view, 0.5)
            self.assertEqual(max((wait, play), key=lambda o: o.outcome["score"]).action, want)
        tracker.history.append((105, "Knight", 1.0, 1.0))
        self.assertIsNone(DV.still(plan, view, tracker))
        action = me.decide(obs, ctx)
        self.assertTrue(action or me.plan)

    def test_the_futures_kept_are_those_that_matter(self):
        # Two options; futures 0-2 favour the first, 3 the second, whatever their level.
        (a, p), (b, q) = DV.telling([[.5, .6, .1, 0.], [.1, .2, -.3, .9]], 2)
        self.assertEqual((a < 3, p, b, q), (True, 0.75, 3, 0.25))
        self.assertEqual(len(DV.telling([[.5, .6, .1], [.1, .2, -.3]], 3)), 1)

    def test_the_counts_draw_sane_futures(self):
        rng = DV._seeded_rng(1)
        deck = [D.H.card_key(c) for c in PUSH]
        low, full = (sum(len(Q.sample(Q.Side([(1000, "MiniPekka", 3500, 2500)], e), 1040, None, rng, 100, deck))
                         for _ in range(60)) for e in (1.0, 10.0))
        self.assertGreater(full, 2 * low)                # no elixir, few plays
        for _ in range(20):
            plays = Q.sample(Q.Side([(1000, "MiniPekka", 3500, 2500)], 6.0), 1040, None, rng, 300, deck)
            self.assertNotIn("MiniPekka", [p[1] for p in plays[:4]])       # back after four others
            self.assertEqual([p[0] for p in plays], sorted(p[0] for p in plays))

    def test_specs(self):
        for bad in ("clock=7", "clock=240,horizon=0", "breadth=3", "clock=240,deep=260", "clock=240,breadth=2,quiet=100", "clock=240,keep=1"):
            with self.assertRaises(ValueError, msg=bad):
                D.config_from_spec("horizon=60," + bad)
        for name in ("think", "live"):
            with self.assertRaises(ValueError):
                D.make_player(name + ":clock=240,breadth=2,futures=8")


if __name__ == "__main__":
    unittest.main()
