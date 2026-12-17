"""The position bank (tools/decision_bank.py): the reference, the split, prompts, scoring.

Run from src/crsim/tests: ``python -m unittest test_decision_bank``.
"""

import json
import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path[:0] = [os.path.join(_ROOT, "src"), os.path.join(_ROOT, "tools")]

import numpy as np  # noqa: E402

import decision_bank as K  # noqa: E402
from crsim.rl import decision as D  # noqa: E402

from test_search import _position  # noqa: E402


def _row(game=0, values=(0.0, 0.5, 0.2)):
    """Option 1 waits; the prior likes option 3, the 3 s lookahead option 2."""
    opts = {}
    for i, v in enumerate(values):
        samples = [[v + 0.01 * (-1) ** s for s in range(8)]] * len(K.MARKS)
        opts["option_%d" % (i + 1)] = {
            "action": i, "card": "Knight" if i else None, "intent": "cycle" if i else "wait",
            "prior": float(i), "outcome": {"balance": v, "score": v}, "value": v, "se": 0.0, "samples": samples}
    return {"game": game, "seed": game, "tick": 5, "split": "tune", "options": opts,
            "state": {"briefing": {"a": 1}, "time_s": 3},
            "instructions": D.INSTRUCTIONS + D.LOOKAHEAD_INSTRUCTIONS % 3.0,
            "criteria": {k: json.dumps({"play": "x", "simulated": {"balance": 0}}) for k in opts}}


class ReferenceTest(unittest.TestCase):
    def test_request_and_reference_use_nothing_hidden_and_leave_the_game_alone(self):
        env, _, obs = _position()
        ctx, battle = env._contexts[0], env.bridge.battle

        def build():
            p = K.Sampler("random", D.DecisionConfig(horizon=20), [], [1], 2)
            p.reset(0)
            p.expert._track(ctx)
            req = p.request(obs, ctx, np.random.default_rng(1))
            acts = [o.action for o in req[3].values()][:2]
            return req, K.reference(env, 0, p.expert, acts, [1], samples=2, marks=(20, 40))

        def live():
            t = env._trackers[0]
            return (battle.tick, len(battle.plays), [s.elixir for s in battle.sides], t.battle is battle, t.estimate)

        side = battle.sides[1]
        before, (req, ref) = live(), build()
        self.assertEqual(before, live())
        self.assertEqual(ref.shape, (2, 2, 2))
        elixir, slots = side.elixir, list(side.hand.slots)
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:] = slots[::-1]
            req2, ref2 = build()
        finally:
            side.elixir = elixir
            side.hand.slots[:] = slots
        self.assertEqual(json.dumps(req[:3]), json.dumps(req2[:3]))
        np.testing.assert_array_equal(ref, ref2)

        # The same request a DecisionPlayer sends.
        cap = K._Capture()
        p = D.DecisionPlayer(cap, D.DecisionConfig(horizon=20))
        p.reset(0)
        p.expert._track(ctx)
        p.rng = np.random.default_rng(1)
        p.decide(obs, ctx)
        self.assertEqual(json.dumps(req[:3]), json.dumps(cap.request[:3]))

    def test_plan(self):
        plans = [K.plan(i, 6) for i in range(100)]
        self.assertEqual(plans[7], K.plan(7, 6))
        self.assertEqual(sum(p["split"] == "tune" for p in plans), 50)
        for split in ("tune", "test"):
            self.assertEqual(len({p["bot"] for p in plans if p["split"] == split}), 10)
        ladder = [tuple(p["deck"]) for p in plans if p["deck"]]
        self.assertEqual(len(ladder), len(set(ladder)))
        self.assertEqual(len({p["seed"] for p in plans}), 100)


class ScoreTest(unittest.TestCase):
    def test_regret_of_the_controls(self):
        rows = [_row(g) for g in range(6)]
        res = {n: [K.ask(D.SELECTORS[n](), r, {}, 400 if n == "random" else 1) for r in rows] for n in K.CONTROLS}
        text, regret = K.score_table(rows, res)
        self.assertAlmostEqual(regret["lookahead"].mean(), 0.0)
        self.assertAlmostEqual(regret["prior"].mean(), 0.3)
        self.assertAlmostEqual(regret["random"].mean(), 0.8 / 3, delta=0.03)
        self.assertIn("| lookahead | **0.000** |", text)

    def test_prompt_overrides(self):
        row = _row()
        self.assertEqual(K.prompt(row, {}), (row["state"], row["instructions"], row["criteria"]))
        state, text, criteria = K.prompt(row, {"instructions": "Win.", "briefing": {"b": 2}})
        self.assertEqual((state["briefing"], text), ({"b": 2}, "Win." + D.LOOKAHEAD_INSTRUCTIONS % 3.0))
        state, text, criteria = K.prompt(row, {"simulated": False, "briefing": None})
        self.assertEqual((text, "briefing" in state), (D.INSTRUCTIONS, False))
        self.assertNotIn("simulated", "".join(criteria.values()))
        with self.assertRaises(SystemExit):
            K.prompt(row, {"instruction": "typo"})

    def test_a_failed_request_is_a_counted_wait(self):
        class Broken:
            def choose(self, *a):
                raise D.DecisionError("down")
        got = K.ask(Broken(), _row(), {})
        self.assertEqual((got["picks"], got["failed"]), (["option_1"], "down"))


if __name__ == "__main__":
    unittest.main()
