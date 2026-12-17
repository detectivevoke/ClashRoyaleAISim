"""Longer predictions for the decision player (crsim.rl.decision_lookahead).

Run from src/crsim/tests: ``python -m unittest test_decision_lookahead``.
"""

import copy
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_lookahead as DL  # noqa: E402

from test_decision import _Recorder, _player  # noqa: E402
from test_search import _position  # noqa: E402

#: Everything switched on, kept short.
FULL = dict(horizon=20, follow="rules", score_every=20, score="strategic", deep=60, top=2,
            deep_guesses=2, ask_every=2)


class DeepLookaheadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env, _, cls.obs = _position()

    def _sent(self, **cfg):
        """What the selector is shown, and the options' outcomes."""
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, **cfg)
        p.decide(self.obs, ctx)
        return json.dumps(sel.seen[0][:3], sort_keys=True), \
            {o.action: o.outcome for o in sel.seen[0][3].values()}

    def _outcomes(self, fill):
        p, ctx = _player(_Recorder(), self.env, self.obs)
        view = D.B.View(self.obs, self.obs["action_mask"], ctx)
        opts = D.build_options(p.expert, self.obs, ctx, view, p.cfg)
        fill(p.expert, opts)
        return {o.action: o.outcome for o in opts}

    def test_default_is_unchanged_and_plain_settings_agree_with_it(self):
        cfg = D.DecisionConfig(horizon=35, guesses=2)
        self.assertFalse(DL.wanted(cfg))
        self.assertEqual(DL.explain(cfg), "")
        old = self._outcomes(lambda e, o: D.add_lookahead(self.env, 0, e, o, 35, 7, 2, 5))
        new = self._outcomes(lambda e, o: DL.add_deep_lookahead(self.env, 0, e, o, cfg, 7, 5))
        self.assertEqual(old, new)
        real, DL.add_deep_lookahead = DL.add_deep_lookahead, None        # must not be called
        try:
            self._sent(horizon=20)
        finally:
            DL.add_deep_lookahead = real

    def test_no_hidden_information(self):
        side = self.env.bridge.battle.sides[1]
        elixir, slots, queue = side.elixir, list(side.hand.slots), list(side.hand.queue)
        base = self._sent(**FULL)
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            # Other cards in hand, not only another order.
            side.hand.slots[:], side.hand.queue[:] = queue[:4], slots + queue[4:]
            self.assertNotEqual(slots, side.hand.slots)
            self.assertEqual(base, self._sent(**FULL))
        finally:
            side.elixir = elixir
            side.hand.slots[:], side.hand.queue[:] = slots, queue

    def test_live_battle_and_expert_are_untouched(self):
        battle = self.env.bridge.battle
        trackers = self.env._trackers[0]

        def state():
            return (battle.tick, list(battle.plays), [s.elixir for s in battle.sides],
                    [(list(s.hand.slots), list(s.hand.queue)) for s in battle.sides],
                    [(u.id, u.entity.x, u.entity.y, u.hp and u.hp.hit_points) for u in battle.units],
                    trackers.battle is battle, trackers.estimate, trackers.n_plays)
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, **FULL)
        tracker = copy.deepcopy(vars(p.expert.tracker))
        before = state()
        p.decide(self.obs, ctx)
        self.assertEqual(before, state())
        self.assertEqual(tracker, vars(p.expert.tracker))
        self.assertEqual(p.expert.events, [])

    def test_our_side_plays_on_only_with_rules(self):
        def plays(follow):
            p, _ = _player(_Recorder(), self.env, self.obs)
            cfg = D.DecisionConfig(follow=follow)
            run = DL._Run(self.env, 0, p.expert, 0, D._seeded_rng(1), cfg, D.S.SearchConfig(), 5, 20)
            run.to(160)
            return sum(1 for e in run.fork.battle.plays if e[1] == 0)
        self.assertGreater(plays("rules"), plays("idle"))

    def test_second_stage_continues_the_best_options(self):
        _, got = self._sent(horizon=20, deep=40, top=2)
        deep = {a: o for a, o in got.items() if o["seconds"] == 2.0}
        self.assertEqual(len(deep), 2)
        self.assertGreater(len(got), 2)
        # Running on equals running through, and the others cannot be picked.
        straight = self._sent(horizon=40)[1]
        for a, o in deep.items():
            self.assertEqual(o["score"], straight[a]["score"])
        rest = [o["score"] for a, o in got.items() if a not in deep]
        self.assertLess(max(rest), min(o["score"] for o in deep.values()))

    def test_average_over_time(self):
        _, avg = self._sent(horizon=40, score_every=20)
        _, a = self._sent(horizon=20)
        _, b = self._sent(horizon=40)
        for k in avg:
            self.assertAlmostEqual(avg[k]["score"], (a[k]["score"] + b[k]["score"]) / 2)

    def test_lead_charges_the_opponent_for_its_plays(self):
        """lead = basic, minus what the sampled opponent's elixir gained."""
        p, _ = _player(_Recorder(), self.env, self.obs)
        ends = {}
        for score in ("basic", "lead"):
            cfg = D.DecisionConfig(score=score)
            run = DL._Run(self.env, 0, p.expert, 0, D._seeded_rng(1), cfg, D.S.SearchConfig(score=score), 5, 20)
            start = run.model.elixir
            ends[score] = math.atanh(run.to(160)[2]) * 6.0
            change = run.model.elixir - start
        self.assertNotEqual(change, 0.0)
        self.assertAlmostEqual(ends["lead"], ends["basic"] - change, places=5)

    def test_specs(self):
        cfg = D.make_player("lookahead:horizon=60,deep=240,follow=rules,score=strategic").cfg
        self.assertEqual((cfg.deep, cfg.follow, cfg.score), (240, "rules", "strategic"))
        for bad in ("follow=x", "score=x", "horizon=60,deep=60", "score_every=7", "deep=90,top=0"):
            with self.assertRaises(ValueError):
                D.make_player("lookahead:" + bad)


if __name__ == "__main__":
    unittest.main()
