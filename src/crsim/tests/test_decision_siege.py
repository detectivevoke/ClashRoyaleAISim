"""The siege setting (crsim.rl.decision_siege). Run from src/crsim/tests: python -m unittest test_decision_siege"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_siege as DG  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

THEIRS = ("Xbow", "Mortar", "Tesla", "Knight", "Archer", "Skeletons", "Log", "Fireball")
HOG = ("Cannon", "Knight", "Musketeer", "Skeletons", "HogRider", "IceSpirits", "Fireball", "Log")
BASE = "lookahead:horizon=60,ties=1,spots=1,incoming=1,hold=1"


def board(card=None, x=3500, y=18500, elixir=6, theirs=THEIRS):
    """We are side 0 with Cannon, Knight, Musketeer and Skeletons in hand; they have played ``card``."""
    env = _env.CrsimEnv(decks=(HOG, theirs), agent_team=0, strict=True)
    env.reset(seed=3)
    b = env.bridge.battle
    for side in b.sides:
        side.hand.slots[:] = range(4)
        side.hand.queue[:] = range(4, 8)
    for _ in range(100):
        b.step()
    if card:
        b.sides[1].elixir = 100000
        assert b.play_card(1, next(c.name for c in b.sides[1].deck if H.card_key(c.name) == card), x, y)
    for _ in range(5):
        b.step()
    b.sides[0].elixir = elixir * 10000
    env._last_masks.clear()
    obs = env._encode(env.bridge.snapshot(), 0)
    ctx = env._contexts[0]
    return obs, ctx, B.View(obs, obs["action_mask"], ctx)


def decide(spec, obs, ctx):
    me = D.make_player(spec)
    me.reset(5)
    me.expert._track(ctx)
    seen = {}
    ask = me._ask
    me._ask = lambda state, text, options: (seen.update(options), ask(state, text, options))[1]
    action = me.decide(obs, ctx)
    return action, {k: o.outcome for k, o in seen.items()}


class SiegeTest(unittest.TestCase):
    def test_what_counts_as_siege(self):
        for card, x, y, want in (("Xbow", 3500, 18500, 1), ("Mortar", 14500, 18500, 1), ("Xbow", 8500, 24500, 0),
                                 ("Tesla", 3500, 18500, 0), ("Knight", 3500, 18500, 0)):
            _, _, view = board(card, x, y)
            self.assertEqual(len(DG.standing(view)), want, (card, x, y))

    def test_off_and_without_siege_nothing_changes(self):
        for card, specs in ((None, ("", ",siege=160")), ("Tesla", ("", ",siege=160")), ("Xbow", ("", ",siege=0"))):
            obs, ctx, _ = board(card)
            self.assertEqual(*[decide(BASE + s, obs, ctx) for s in specs])

    def test_on_it_sees_the_damage_and_offers_more(self):
        obs, ctx, _ = board("Xbow")
        _, plain = decide(BASE, obs, ctx)
        _, siege = decide(BASE + ",siege=160", obs, ctx)
        self.assertLess(set(plain), set(siege))
        self.assertEqual(plain[(0, None)]["our_tower_damage"], 0)
        self.assertGreater(siege[(0, None)]["our_tower_damage"], 200)
        for action, _ in siege:
            self.assertTrue(action == 0 or obs["action_mask"][action])

    def test_it_answers_where_the_short_look_waits(self):
        obs, ctx, _ = board("Xbow")
        action, options = decide(BASE + ",siege=160", obs, ctx)
        self.assertNotEqual(action, 0)
        best = max(options.values(), key=lambda o: o["score"])
        self.assertLess(best["our_tower_damage"], options[(0, None)]["our_tower_damage"] / 2)

    def test_settings(self):
        for bad in ("siege=3", "siege=-5", "siege=100,horizon=0", "siege=100,score=lead"):
            with self.assertRaises(ValueError):
                D.config_from_spec(bad)


if __name__ == "__main__":
    unittest.main()
