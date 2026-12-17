"""PUCT search over exact forks (crsim.rl.search): interface, determinism, hidden info.

Run from src/crsim/tests: ``python -m unittest test_search``.
"""

import copy
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np  # noqa: E402

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402


def _position(seed=3, steps=400, team=0, opponent="cb_minipekka"):
    """A mid-game position with a playable hand and the expert's tracker."""
    opp = B.make_bot(opponent)
    decks = [None, None]
    decks[team], decks[1 - team] = H.HOG_DECK, opp.deck
    env = _env.CrsimEnv(decks=tuple(decks), opponent=opp, agent_team=team, strict=True)
    obs, _ = env.reset(seed=seed)
    ex = H.Hog28Expert()
    ex.reset(0)
    for i in range(steps):
        a = ex.act(obs, obs["action_mask"], env._contexts[team])
        if i > steps // 2 and obs["scalars"][0] * 10 >= 6 and obs["action_mask"][1:].any():
            break
        obs, _, term, trunc, _ = env.step(a)
        if term or trunc:
            break
    return env, ex, obs


class _CountingEvaluator(S.RolloutEvaluator):
    def __init__(self):
        super().__init__()
        self.calls, self.items = 0, 0

    def evaluate(self, batch):
        self.calls += 1
        self.items += len(batch)
        for obs, cands in batch:
            assert set(obs) >= {"units", "hand", "action_mask"}
            assert cands[0] == 0 and np.all(obs["action_mask"][cands] == 1)
        return super().evaluate(batch)


class SearchTest(unittest.TestCase):
    def test_result_contract_and_batching(self):
        env, ex, obs = _position()
        ev = _CountingEvaluator()
        cfg = S.SearchConfig(leaf_batch=4)
        r = S.run(env, 0, ev, budget=12, config=cfg, seed=1, expert=ex)
        self.assertEqual(r.sims, 12)
        self.assertEqual(len(r.actions), len(r.visits))
        self.assertEqual(int(r.visits.sum()), 12)
        self.assertIn(r.chosen, r.actions.tolist())
        self.assertEqual(r.actions[0], 0)                       # wait is a root candidate
        self.assertTrue(obs["action_mask"][r.chosen])
        self.assertAlmostEqual(float(r.priors.sum()), 1.0, places=4)
        self.assertTrue(-1.0 <= r.root_value <= 1.0)
        self.assertEqual(ev.items, 1 + 12)                     # root + one per simulation
        self.assertLessEqual(ev.calls, 1 + 3)                   # batched by 4
        r0 = S.run(env, 0, None, budget=0, seed=1, expert=ex)  # rules only
        self.assertEqual(r0.sims, 0)
        self.assertEqual(int(r0.visits.sum()), 1)

    def test_deterministic(self):
        env, ex, _ = _position(seed=5)
        a = S.run(env, 0, None, budget=8, seed=3, expert=ex)
        b = S.run(env, 0, None, budget=8, seed=3, expert=ex)
        self.assertEqual(a.actions.tolist(), b.actions.tolist())
        self.assertEqual(a.visits.tolist(), b.visits.tolist())
        self.assertEqual(a.chosen, b.chosen)

    def test_search_does_not_touch_the_live_env(self):
        env, ex, _ = _position(seed=6)
        before = (env.bridge.battle.tick, len(env.bridge.battle.plays),
                  S._replica_key(env.bridge.battle))
        S.run(env, 0, None, budget=6, seed=1, expert=ex)
        self.assertEqual(before, (env.bridge.battle.tick, len(env.bridge.battle.plays),
                                  S._replica_key(env.bridge.battle)))

    def test_no_hidden_information(self):
        """The opponent's true hand and elixir do not change the search."""
        for team in (0, 1):
            env, ex, _ = _position(seed=7, team=team)
            base = S.run(env, team, None, budget=8, seed=2, expert=ex)
            fake = copy.copy(env)
            fake.bridge = env.bridge.fork()
            side = fake.bridge.battle.sides[1 - team]
            side.elixir = 0 if side.elixir > 50000 else 100000
            deck = [m.name for m in side.deck]
            hand = [c for c in deck if c not in fake.bridge.get_hand(1 - team)][:4]
            self.assertTrue(fake.bridge.set_hand(1 - team, hand))
            other = S.run(fake, team, None, budget=8, seed=2, expert=ex)
            self.assertEqual(base.visits.tolist(), other.visits.tolist(), team)
            self.assertEqual(base.chosen, other.chosen)

    def test_policy_plays_a_legal_game(self):
        p = B.make_bot("hog28_mcts:4")
        r = B.play_match(p, "cb_swarm", seed=2, max_ticks=900)
        self.assertEqual(r["illegal"], (0, 0))
        self.assertGreater(len(p.results), 3)
        self.assertTrue(all(int(x.visits.sum()) == x.sims for x in p.results))


class ParallelTest(unittest.TestCase):
    def test_workers_follow_the_game_and_sum_visits(self):
        env, ex, _ = _position(seed=4, team=1)
        pool = S.ParallelSearch(2)
        try:
            r = pool.run(env, 1, ex, 8, seed=5)
            self.assertEqual(r.sims, 8)                 # no desync fallback needed
            self.assertEqual(int(r.visits.sum()), 8)
            for _ in range(40):                         # the game moves on; replicas follow
                a = ex.act(*(lambda o: (o, o["action_mask"], env._contexts[1]))(
                    env._encode(env.bridge.snapshot(), 1)))
                _, _, term, trunc, _ = env.step(a)
                if term or trunc:
                    break
            r = pool.run(env, 1, ex, 8, seed=6)
            self.assertEqual(r.sims, 8)
        finally:
            pool.close()


class RootNoiseTest(unittest.TestCase):
    def test_config_spec_and_default_off(self):
        from crsim.rl import search
        self.assertEqual(search.SearchConfig().root_noise, 0.0)
        cfg = search.config_from_spec("root_noise=0.25,noise_alpha=0.5")
        self.assertEqual((cfg.root_noise, cfg.noise_alpha), (0.25, 0.5))


if __name__ == "__main__":
    unittest.main()


class DeckInferenceTest(unittest.TestCase):
    """Deck inference: seen cards point at the known meta decks; the opponent model
    fills unseen hand slots from the inferred deck, not the whole card pool."""

    def test_hog_musketeer_ice_golem_reads_as_hog_26(self):
        from crsim.rl.experts import hog28 as H
        seen = [H.card_key(c) for c in ("HogRider", "Musketeer", "IceGolemite")]
        name, p, keys = S.infer_decks(seen)[0]
        self.assertEqual(name, "Hog 2.6 Cycle")
        self.assertGreater(p, 0.9)
        self.assertIn(H.card_key("Cannon"), keys)

    def test_nothing_seen_or_unknown_deck_gives_no_guess(self):
        self.assertEqual(S.infer_decks([]), [])
        self.assertEqual(S.infer_decks(["NotACard1", "NotACard2"]), [])

    def test_the_opponent_model_fills_the_hand_from_the_inferred_deck(self):
        from types import SimpleNamespace as NS
        from crsim.rl.experts import hog28 as H
        seen = [H.card_key(c) for c in ("HogRider", "Musketeer", "IceGolemite")]
        history = [(i, k, 0, 0) for i, k in enumerate(seen)]
        tracker = NS(history=history, seen=lambda: list(seen), elixir=5.0)
        deck = S.infer_decks(seen)[0][2]
        for s in range(20):
            m = S.OpponentModel(tracker, 0, np.random.default_rng(s), S.SearchConfig())
            self.assertEqual(len(m.hand), 4)
            for k in m.hand:
                self.assertIn(k, deck)

