"""The strong test opponents (crsim.rl.experts.hard).

Run from src/crsim/tests: ``python -m unittest test_hard_bots``.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl.experts import hard as HB  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

FAST = dict(horizon=30, first=30, guesses=1, later=(10,), refine=1, every=6)


def _position(name, steps=100, **settings):
    """A game of ``name`` (side 1) against the rules expert, stopped with a choice to make."""
    bot = HB.make(name, **{**FAST, **settings})
    env = _env.CrsimEnv(decks=(H.HOG_DECK, bot.deck), opponent=bot, agent_team=0, strict=True)
    obs, _ = env.reset(seed=4)
    me = H.Hog28Expert()
    me.reset(0)
    for i in range(steps + 100):
        if i >= steps and env.bridge.battle.sides[1].elixir >= 60000 and not bot.pending:
            break
        obs = env.step(me.act(obs, obs["action_mask"], env._contexts[0]))[0]
    return env, bot


class HardBotTest(unittest.TestCase):
    def _choice(self, env, bot):
        ctx = env._contexts[1]
        obs = env._encode(env.bridge.snapshot(), 1)
        bot.rng = HB._seeded_rng(9)
        best = bot.decide(obs, obs["action_mask"], ctx)
        return [(o.action, o.wait, o.then, o.value) for o in [best] + bot.log[-1][2]]

    def test_no_hidden_information(self):
        """The Hog player's true elixir, hand and queue change nothing the bot thinks."""
        for name in HB.BOTS:
            env, bot = _position(name)
            side = env.bridge.battle.sides[0]
            base = self._choice(env, bot)
            elixir, slots, queue = side.elixir, list(side.hand.slots), list(side.hand.queue)
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:], side.hand.queue[:] = queue[:4], slots + queue[4:]
            self.assertNotEqual(slots, side.hand.slots)
            self.assertEqual(base, self._choice(env, bot), name)

    def test_thinking_leaves_the_battle_alone(self):
        env, bot = _position("hard_bait")

        def state():
            b = env.bridge.battle
            return (b.tick, list(b.plays), [s.elixir for s in b.sides], [list(s.hand.slots) for s in b.sides],
                    [(u.id, u.entity.x, u.entity.y, u.hp and u.hp.hit_points) for u in b.units])
        before = state()
        self._choice(env, bot)
        self.assertEqual(before, state())

    def test_options_are_legal_and_cover_the_deck(self):
        seen = set()
        for name in HB.BOTS:
            for steps in (60, 120):
                env, bot = _position(name, steps)
                obs = env._encode(env.bridge.snapshot(), 1)
                view = B.View(obs, obs["action_mask"], env._contexts[1])
                got = bot.options(view)
                self.assertTrue(all(obs["action_mask"][o.action] for o in got))
                self.assertEqual(len({o.action for o in got}), len(got))
                self.assertLessEqual({o.card for o in got}, {H.card_key(s.info.row) for s in view.playable})
                seen |= {o.card for o in got}
        self.assertGreater(len(seen), 4)

    def _view(self, cards, elixir, enemy=(), history=()):
        """A hand-made board for the bait bot: what it would consider."""
        env = _env.CrsimEnv(decks=(H.HOG_DECK, cards), agent_team=1, strict=True)
        env.reset(seed=1)
        battle = env.bridge.battle
        for _ in range(100):                                        # nobody can play at the start
            battle.step()
        battle.sides[0].elixir = 100000
        names = [c.name for c in battle.sides[1].deck]
        battle.sides[1].hand.slots[:] = range(4)
        battle.sides[1].hand.queue[:] = range(4, 8)
        self.assertEqual(len(names), 8)
        for name, x, y in enemy:
            have = [c.name for c in battle.sides[0].deck]
            i = next(i for i, n in enumerate(have) if H.card_key(n) == name)
            battle.sides[0].hand.slots[0] = i
            battle.sides[0].hand.queue[:] = [j for j in range(8) if j != i][:4]
            battle.sides[0].hand.slots[1:] = [j for j in range(8) if j != i][4:]
            self.assertTrue(battle.play_card(0, have[i], x, y))
        for _ in range(8):
            battle.step()
        battle.sides[1].elixir = int(elixir * 10000)
        env._last_masks.clear()
        bot = HB.make("hard_bait")
        bot.watch(env._contexts[1])
        bot.tracker.history = list(history)
        bot.tracker.elixir = 10.0
        obs = env._encode(env.bridge.snapshot(), 1)
        return bot, B.View(obs, obs["action_mask"], env._contexts[1])

    BAIT = ("InfernoTower", "GoblinGang", "Princess", "GoblinBarrel", "Knight", "IceSpirits", "Rocket", "Log")

    def test_inferno_waits_for_the_hog_and_is_paid_for(self):
        bot, view = self._view(self.BAIT, 7.0)
        self.assertEqual(bot.options(view, "full"), [])             # 7 - 3 < 5: nothing may be spent
        bot, view = self._view(self.BAIT, 10.0)
        self.assertNotIn("InfernoTower", {o.card for o in bot.options(view, "full")})
        self.assertIn("GoblinBarrel", {o.card for o in bot.options(view, "full")})
        bot, view = self._view(self.BAIT, 7.0, history=[(0, "HogRider", 0, 0)])
        self.assertTrue(bot.options(view, "full"))                  # the Hog is out of their hand
        bot, view = self._view(self.BAIT, 7.0, enemy=[("HogRider", 3500, 14500)])
        spots = [ctx for ctx in bot.options(view, bot._reason(view)) if ctx.card == "InfernoTower"]
        self.assertTrue(spots)
        wall = [o for o in bot.options(view, "threat") if o.card == "InfernoTower"]
        self.assertEqual(len(wall), 4)

    def test_it_plays_a_legal_game(self):
        for name in HB.BOTS:
            r = B.play_match(HB.make(name, **FAST), "hog28", seed=2, max_ticks=900)
            self.assertEqual(r["illegal"], (0, 0))
            self.assertGreater(r["plays"][0], 2)

    def test_names_and_settings(self):
        b = HB.make("hard_xbow:horizon=100+guesses=1+edge=0.5+opponent=pro")
        self.assertEqual((b.deck, b.horizon, b.guesses, b.edge, b.opponent), (HB.XBOW, 100, 1, 0.5, "pro"))
        with self.assertRaises(KeyError):
            HB.make("hard_golem")


if __name__ == "__main__":
    unittest.main()
