"""Vision mistakes and delay for the decision player (crsim.rl.decision_noise).

Run from src/crsim/tests: ``python -m unittest test_decision_noise``.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "tools")))

import numpy as np  # noqa: E402

from crsim import env as _env  # noqa: E402
from crsim.battle import resolve_card_row  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_noise as DN  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402




def _env_with(plays, steps=2, team=0):
    """A battle after the opponent's ``plays`` [(card, x, y)] and ``steps`` env steps."""
    env = _env.CrsimEnv(decks=(H.HOG_DECK, H.HOG_DECK), opponent="noop", agent_team=team)
    env.reset(seed=5)
    for _ in range(20):
        env.step(0)
    b = env.bridge.battle
    for card, x, y in plays:
        b._mirror_replay = True
        assert b.play_card(1 - team, card, x, y), card
        b._mirror_replay = False
        b.plays.append((b.time_ms, 1 - team, card, x, y))
    for _ in range(steps):
        env.step(0)
    return env


def _bodies(battle, side=1):
    return [(u.card, u.entity.x, u.entity.y) for u in battle.units
            if u.side == side and u.kind not in ("princess", "king")]


PUSH = [("Giant", 4500, 25000), ("SkeletonArmy", 13000, 25000), ("Cannon", 9000, 22000)]


class SightTest(unittest.TestCase):
    def _look(self, env, team=0, **rates):
        rates.setdefault("seed", 1)
        s = DN.Sight(D.make_player("random:horizon=0"), DN.N.VisionNoise(**rates))
        s.reset(0)
        obs, ctx = s.look(env._contexts[team])
        s.expert._track(ctx)
        return s, obs, ctx

    def test_no_noise_is_the_player_itself_and_a_clean_look_is_exact(self):
        p = D.make_player("random")
        self.assertIs(DN.harden(p), p)
        self.assertEqual(p.cfg.delay_steps, 1)
        env = _env_with(PUSH)
        _, obs, _ = self._look(env)
        true = env._encode(env.bridge.snapshot(), 0)
        for k in true:
            np.testing.assert_array_equal(obs[k], true[k], k)

    def test_a_missed_play_is_gone_from_board_log_and_every_fork(self):
        env = _env_with(PUSH, steps=12)
        before = _bodies(env.bridge.battle)
        s, obs, ctx = self._look(env, miss_play=1.0)
        seen = ctx._env.bridge
        self.assertIsNot(seen.battle, env.bridge.battle)
        self.assertEqual(int((obs["units"][:, 1] > 0).sum()), 0)
        self.assertEqual(s.expert.tracker.history, [])
        fork = seen.fork()
        for _ in range(60):
            fork.battle.step()
        self.assertEqual(_bodies(fork.battle), [])
        self.assertEqual(_bodies(env.bridge.battle), before)      # the real battle is untouched
        self.assertEqual(len(env.bridge.battle.plays), len(PUSH))

    def test_a_late_play_reaches_the_board_and_the_log_together(self):
        env = _env_with([("Giant", 4500, 25000)], steps=0)
        s = DN.Sight(D.make_player("random:horizon=0"), DN.N.VisionNoise(late_ticks=(20, 20)))
        s.reset(0)
        got = []
        for _ in range(6):
            _, ctx = s.look(env._contexts[0])
            s.expert._track(ctx)
            got.append((len(_bodies(ctx._env.bridge.battle)), len(s.expert.tracker.history)))
            env.step(0)
        self.assertEqual(got, [(0, 0)] * 4 + [(1, 1)] * 2)

    def test_a_shift_moves_every_body_of_a_play_alike_and_lasts(self):
        env = _env_with([("Giant", 4500, 25000)])
        s = DN.Sight(D.make_player("random:horizon=0"), DN.N.VisionNoise(tile_sigma=0.5))
        s.reset(0)
        offsets = set()
        for _ in range(3):
            _, ctx = s.look(env._contexts[0])
            (_, x, y), (_, tx, ty) = _bodies(ctx._env.bridge.battle)[0], _bodies(env.bridge.battle)[0]
            offsets.add((x - tx, y - ty))
            env.step(0)
        self.assertEqual(len(offsets), 1)
        self.assertNotEqual(offsets, {(0, 0)})

    def test_a_misnamed_play_is_another_card_on_board_and_in_log(self):
        env = _env_with([("Giant", 4500, 25000)], steps=6)
        s, _, ctx = self._look(env, wrong_card=1.0)
        bodies, log = _bodies(ctx._env.bridge.battle), s.expert.tracker.history
        self.assertEqual((len(bodies), len(log)), (1, 1))
        self.assertNotEqual(bodies[0][0], "Giant")
        self.assertEqual(resolve_card_row(log[0][1]), bodies[0][0])
        b = env.bridge.battle                                    # every stand-in can be built
        for key in S._meta_pool():
            if not S._is_spell(key):
                env.bridge.fork().battle._spawn(1, resolve_card_row(key), 9000, 24000, level=11, deploy_ms=0)
        self.assertEqual(len(_bodies(b)), 1)

    def test_a_missed_spell_is_not_seen_in_flight(self):
        env = _env_with([("Fireball", 3500, 6500)], steps=1)
        self.assertTrue(env.bridge.battle.projectiles)
        _, _, ctx = self._look(env, miss_play=1.0)
        self.assertEqual(ctx._env.bridge.battle.projectiles, [])
        _, _, ctx = self._look(env)
        self.assertTrue(ctx._env.bridge.battle.projectiles)

    def test_hud_misreads_reach_the_lookahead(self):
        env = _env_with([])
        side = env.bridge.battle.sides[0]
        _, obs, ctx = self._look(env, hand_misread=1.0, elixir_misread=1.0)
        seen = ctx._env.bridge.battle.sides[0]
        self.assertNotEqual(seen.hand.slots, side.hand.slots)
        self.assertEqual(sorted(seen.hand.slots + seen.hand.queue), sorted(side.hand.slots + side.hand.queue))
        self.assertEqual(abs(seen.elixir - side.elixir), 10000)
        self.assertEqual([int(c) for c in obs["hand"][:4]],
                         [_env.card_index(c) for c in ctx._env.bridge.get_hand(0)])

    def test_the_lookahead_only_meets_the_seen_battle(self):
        """Same seen board, different hidden truth: the same question, word for word."""
        asked = []
        for plays in ([], PUSH):
            env = _env_with(plays, steps=12)
            sel = D.RandomSelector()
            sel.choose = lambda st, ins, crit, opt, rng: (asked.append((st, crit)), (next(iter(crit)), None))[1]
            p = DN.Sight(D.DecisionPlayer(sel, D.DecisionConfig(horizon=20)), DN.N.VisionNoise(miss_play=1.0))
            p.reset(0)
            p.act(None, None, env._contexts[0])
        self.assertEqual(len(asked), 2)
        # The towers' own state is seen, so compare before any hit lands on them.
        self.assertEqual(asked[0], asked[1])

    def test_tracker_survives_the_new_battle_each_step(self):
        env = _env_with([("Giant", 4500, 25000)], steps=1)
        s = DN.Sight(D.make_player("random:horizon=0"), DN.N.VisionNoise(elixir_misread=1e-9))
        s.reset(0)
        ex = H.Hog28Expert()
        for _ in range(30):
            _, ctx = s.look(env._contexts[0])
            s.expert._track(ctx)
            ex._track(env._contexts[0])
            env.step(0)
        self.assertEqual(s.expert.tracker.history, ex.tracker.history)
        self.assertAlmostEqual(s.expert.tracker.elixir, ex.tracker.elixir)


class DelayTest(unittest.TestCase):
    def test_spec(self):
        n = DN.noise_from_spec("measured,scale=0.5")
        self.assertEqual((n.miss_play, n.late_ticks), (0.311 / 2, (5, 15)))
        self.assertEqual(DN.noise_from_spec("miss_play=0.2,late_ticks=10-30").late_ticks, (10, 30))
        self.assertFalse(DN.noise_from_spec(None).enabled)
        for bad in ("nope", "miss=1", "miss_play=2"):
            self.assertRaises(ValueError, DN.noise_from_spec, bad)
        self.assertEqual([DN.delay_steps(ms) for ms in (0, 1, 250, 251)], [0, 1, 1, 2])

    def test_decision_player_waits_longer(self):
        self.assertEqual(DN.harden(D.make_player("random"), None, 500).cfg.delay_steps, 3)

    def test_rules_play_lands_late_if_still_legal(self):
        class Always(_env.Policy):
            def act(self, obs, mask, ctx):
                return 1
        mask = np.ones(3)
        p = DN.harden(Always(), None, 500)
        p.reset(0)
        self.assertEqual([p.act(None, mask, None) for _ in range(6)], [0, 0, 1, 0, 0, 1])
        p.reset(0)
        self.assertEqual([p.act(None, mask, None), p.act(None, mask, None),
                          p.act(None, np.zeros(3), None)], [0, 0, 0])


class SuiteTest(unittest.TestCase):
    """The eval tool's new suites, on games cut short."""

    def _run(self, *args):
        import decision_eval as E
        jobs = []

        class Pool:
            def __init__(self, *_): pass
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def imap_unordered(self, fn, js):
                jobs.extend(js)
                return [{"player": j[0], "bot": j[2], "seed": j[3], "team": j[4], "score": 0.5, "asked": 0, "errors": 0,
                         "last_error": None, "model_ms": 0.0} for j in js]

        from unittest import mock
        import tempfile
        with tempfile.TemporaryDirectory() as d, mock.patch.object(E.mp, "get_context", lambda *_: mock.Mock(Pool=Pool)), \
                mock.patch("builtins.print"), \
                mock.patch.object(sys, "argv", ["x", *args, "--out", os.path.join(d, "o.jsonl")]):
            E.main()
        return E, jobs

    def test_self_swaps_sides_on_every_seed(self):
        E, jobs = self._run("a=random:horizon=0", "b=rules", "--suite", "self", "--per", "2")
        self.assertEqual(len(jobs), 4)
        seeds = {j[3] for j in jobs}
        self.assertEqual({(j[3], j[4]) for j in jobs}, {(s, t) for s in seeds for t in (0, 1)})
        self.assertEqual({(j[0], j[2], j[7]) for j in jobs}, {("a", "b", "rules")})

    def test_mirror_and_hardened_games_run(self):
        from unittest import mock
        E, jobs = self._run("a=random:horizon=0", "--suite", "mirror", "--per", "1",
                            "--search-budget", "2", "--noise", "measured", "--delay-ms", "250")
        self.assertEqual([j[2] for j in jobs], ["hog28", "hog28_mcts:2"])
        real = E.L._play_game
        with mock.patch.object(E.L, "play_game",
                               lambda *a, **k: real(*a, **dict(k, max_ticks=500))):
            rows = [E.game(j) for j in jobs[:1]]
        self.assertEqual((rows[0]["noise"], rows[0]["delay_ms"]), ("measured", 250))


if __name__ == "__main__":
    unittest.main()
