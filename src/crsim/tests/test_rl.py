"""Tests and CI smoke for the training stack (``crsim.rl``, the development notes).

The env-side tests need only numpy (any Python that runs the engine). The PPO
smoke needs torch and is skipped without it; run it with the vision venv:

    cd src\\crsim\\tests
    ..\\..\\..\\vision\\.venv\\Scripts\\python.exe -m unittest test_rl
"""

import os
import shutil
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim.bridge import Bridge  # noqa: E402
from crsim.rl import obs as _obs  # noqa: E402
from crsim.rl.vec_env import SubprocVecEnv, SyncVecEnv, masked_random_actions  # noqa: E402

try:
    import torch  # noqa: F401
    HAVE_TORCH = True
except Exception:  # pragma: no cover - depends on the interpreter
    HAVE_TORCH = False

SHORT = {"frame_skip": 5, "agent_team": "random", "max_ticks": 200}


def _run(venv, steps, seed=0):
    rng = np.random.default_rng(seed)
    obs = venv.reset()
    trace = [obs["feat"].copy()]
    rewards, finals, illegal = [], [], []
    for _ in range(steps):
        opp_mask = obs["opp_mask"].copy()
        opp_mask[:, 0] = 1  # worker-side opponents send an all-zero mask
        opp = masked_random_actions(opp_mask, rng)
        obs, r, term, trunc, info = venv.step(masked_random_actions(obs["mask"], rng), opp)
        trace.append(obs["feat"].copy())
        rewards.append(r)
        finals += [f for f in info["final"] if f is not None]
        # A masked-legal play the engine refuses is a flagged no-op. The env's
        # mask owner tracks that gap (docs/ENV.md); here it must only be
        # deterministic, so it is compared, not asserted zero.
        illegal.append(info["illegal"].copy())
    return np.stack(trace), np.stack(rewards), finals, np.stack(illegal)


class PackTest(unittest.TestCase):
    def test_pack_round_trips_the_dict_observation(self):
        env = _env.CrsimEnv(opponent="cycle")
        obs, _ = env.reset(seed=3)
        for _ in range(10):
            obs, *_ = env.step(0)
        feat, cards, mask = _obs.pack(obs)
        self.assertEqual(feat.shape, (_obs.feat_size(),))
        self.assertEqual(cards.shape, (_obs.cards_size(),))
        units, towers, hand_info, scalars = _obs.unpack_feat(feat)
        np.testing.assert_array_equal(units, obs["units"])
        np.testing.assert_array_equal(towers, obs["towers"])
        np.testing.assert_array_equal(hand_info, obs["hand_info"])
        np.testing.assert_array_equal(scalars, obs["scalars"])
        np.testing.assert_array_equal(cards[64:69], obs["hand"])
        np.testing.assert_array_equal(cards[69:], obs["opp_cards"])
        opp_info, opp_scalars = _obs.unpack_opp(feat)
        np.testing.assert_array_equal(opp_info, obs["opp_info"])
        np.testing.assert_array_equal(opp_scalars, obs["opp_scalars"])
        np.testing.assert_array_equal(mask, obs["action_mask"])


class OpponentTrackerTest(unittest.TestCase):
    """The opponent model in the obs comes from visible plays only (R2) and tracks
    the opponent's cycle and elixir."""

    def test_cards_seen_cycle_and_elixir_estimate(self):
        env = _env.CrsimEnv(opponent="cycle", agent_team=0)
        obs, _ = env.reset(seed=3)
        self.assertFalse(obs["opp_info"][:, 0].any())
        start = float(obs["opp_scalars"][0])
        self.assertAlmostEqual(start, 0.6, places=5)   # the starting elixir, 6
        battle = env.bridge.battle
        for _ in range(1200):
            obs, _r, term, trunc, info = env.step(0)
            if term or trunc:
                break
        opp = [p for p in battle.plays if p[1] == 1]
        self.assertGreater(len(opp), 4)
        tracker = env._trackers[0]
        self.assertEqual(tracker.count, len(opp))
        distinct = list(dict.fromkeys(p[2] for p in opp))[:_env.OPP_DECK]
        self.assertEqual([int(c) for c in obs["opp_cards"][:len(distinct)]],
                         [_env.card_index(c) for c in distinct])
        self.assertTrue(obs["opp_info"][:len(distinct), 0].all())
        # The last card played has 0 plays since and cannot be in hand.
        last = distinct.index(opp[-1][2])
        self.assertEqual(obs["opp_info"][last, 1], 0.0)
        self.assertEqual(obs["opp_info"][last, 2], 0.0)
        # The estimate never reads the true elixir: changing it changes nothing.
        before = env._encode(env.bridge.snapshot(), 0)
        battle.sides[1].elixir = 0
        after = env._encode(env.bridge.snapshot(), 0)
        for k in ("opp_cards", "opp_info", "opp_scalars"):
            np.testing.assert_array_equal(before[k], after[k])
        self.assertTrue(0.0 <= float(obs["opp_scalars"][0]) <= 1.0)


class BridgeEncoderTest(unittest.TestCase):
    """The vision adapter: any live Bridge encodes to the env's arrays."""

    def test_a_bridge_encodes_like_the_env(self):
        env = _env.CrsimEnv(opponent="random", agent_team=0)
        obs, _ = env.reset(seed=11)
        for _ in range(40):
            obs, *_ = env.step(env.action_space.sample(env.action_masks()))
        enc = _obs.BridgeEncoder()
        for team in (0, 1):
            want = _obs.pack(env._encode(env.bridge.snapshot(), team))
            got = enc.encode(env.bridge, team=team)
            for a, b in zip(want, got):
                np.testing.assert_array_equal(a, b)

    def test_hud_elixir_masks_unaffordable_slots_and_never_mutates(self):
        bridge = Bridge(seed=5)
        bridge.battle.step()
        tick = bridge.battle.tick
        enc = _obs.BridgeEncoder()
        full = enc.encode_dict(bridge, team=0)
        low = enc.encode_dict(bridge, team=0, elixir=2.0)
        self.assertEqual(bridge.battle.tick, tick)
        self.assertAlmostEqual(float(low["scalars"][0]), 0.2, places=6)
        n = enc.env.n_tiles
        for slot in range(4):
            block = low["action_mask"][1 + slot * n:1 + (slot + 1) * n]
            if full["hand_info"][slot, 0] * 10 > 2.0:
                self.assertFalse(block.any())
            else:
                np.testing.assert_array_equal(block, full["action_mask"][1 + slot * n:1 + (slot + 1) * n])

    def test_a_vision_event_fold_encodes(self):
        # The vision path: event lines -> replay_from_seed (what CrsimBridge's
        # cursor is) -> the policy's arrays. Team 0 is the camera owner.
        from crsim.bridge import replay_from_seed
        events = [{"t": "play", "tick": 100, "team": 0, "card": "hog-rider", "tile": [3500, 10000]},
                  {"t": "play", "tick": 120, "team": 1, "card": "knight", "tile": [14500, 22000]}]
        bridge = replay_from_seed(events, stop_tick=140)
        feat, cards, mask = _obs.BridgeEncoder().encode(bridge, team=0, elixir=4.0)
        units, _, _, scalars = _obs.unpack_feat(feat)
        self.assertEqual(int(units[:, 0].sum()), 2)
        self.assertEqual(list(units[:2, 1]), [0.0, 1.0])           # ally, enemy
        self.assertAlmostEqual(float(units[0, 2]), 3500 / 18000, delta=0.02)
        self.assertEqual(cards[0], _env.card_index("HogRider"))
        self.assertAlmostEqual(float(scalars[0]), 0.4, places=6)
        self.assertTrue(mask[0])

    def test_hud_hand_overrides_a_slot(self):
        bridge = Bridge(seed=5)
        enc = _obs.BridgeEncoder()
        hand = list(bridge.get_hand(0))
        held = set(hand) | set(bridge.snapshot()["queue"][0])
        hand[0] = "fireball" if "Fireball" not in held else "knight"  # a vision card key
        # Inside the 4.5 s battle-start lock nothing is playable, HUD card or not.
        locked = enc.encode_dict(bridge, team=0, hand=hand, elixir=10.0)
        self.assertEqual(int(locked["action_mask"].sum()), 1)
        self.assertEqual(locked["hand_info"][0, 1], 0.0)
        while bridge.battle.tick < _env.START_LOCK_TICKS:
            bridge.battle.step()
        obs = enc.encode_dict(bridge, team=0, hand=hand, elixir=10.0)
        self.assertEqual(int(obs["hand"][0]), _env.card_index(hand[0]))
        self.assertGreater(obs["hand"][0], 1)  # resolved, not <unknown>
        self.assertGreater(obs["hand_info"][0, 0], 0)
        self.assertEqual(obs["hand_info"][0, 1], 1.0)  # playable somewhere at 10 elixir

    def test_hud_hand_troop_override_uses_the_strict_landing_tiles(self):
        # A HUD troop the engine does not hold: the slot's tiles are the env's
        # own strict deploy rule for that card (this path used to call a
        # missing CrsimEnv._troop_mask and raised AttributeError).
        bridge = Bridge(seed=5)
        while bridge.battle.tick < _env.START_LOCK_TICKS:
            bridge.battle.step()
        enc = _obs.BridgeEncoder()
        hand = list(bridge.get_hand(0))
        held = set(hand) | set(bridge.snapshot()["queue"][0])
        self.assertNotIn("Giant", held)
        hand[1] = "giant"
        obs = enc.encode_dict(bridge, team=0, hand=hand, elixir=10.0)
        n = enc.env.n_tiles
        block = obs["action_mask"][1 + n:1 + 2 * n]
        enc.env.bridge = bridge
        try:
            want = enc.env._card_tiles(0, "Giant")
        finally:
            enc.env.bridge = None
        np.testing.assert_array_equal(block.astype(bool), want)
        self.assertTrue(block.any())
        self.assertFalse(block[16 * enc.env.cols:].any(), "own half only")
        self.assertEqual(obs["hand_info"][1, 1], 1.0)


class VecEnvDeterminismTest(unittest.TestCase):
    def test_subprocess_matches_in_process_and_is_seeded(self):
        opps = ["external", "cycle", "random"]
        a = _run(SyncVecEnv(3, SHORT, opps, seed=7), 60)
        with SubprocVecEnv(3, SHORT, opps, seed=7, workers=2) as venv:  # 2 + 1 envs
            b = _run(venv, 60)
        np.testing.assert_array_equal(a[0], b[0])
        np.testing.assert_array_equal(a[1], b[1])
        self.assertEqual(a[2], b[2])
        np.testing.assert_array_equal(a[3], b[3])
        self.assertTrue(a[2], "200-tick episodes must finish inside 60 steps")
        # The arrays through pickled pipe messages instead of shared memory: the same.
        with SubprocVecEnv(3, SHORT, opps, seed=7, workers=2, shared_memory=False) as venv:
            p = _run(venv, 60)
        for x, y in zip(a, p):
            if isinstance(x, np.ndarray):
                np.testing.assert_array_equal(x, y)
            else:
                self.assertEqual(x, y)
        c = _run(SyncVecEnv(3, SHORT, opps, seed=8), 60)
        self.assertFalse(np.array_equal(a[0], c[0]))

    def test_external_opponent_actions_reach_the_engine(self):
        venv = SyncVecEnv(1, {"frame_skip": 5, "agent_team": 0}, "external", seed=1)
        obs = venv.reset()
        # The 4.5 s battle-start lock: the no-op only, for the opponent too.
        for _ in range(_env.START_LOCK_TICKS // 5):
            self.assertFalse(obs["opp_mask"][0][1:].any())
            self.assertFalse(obs["mask"][0][1:].any())
            obs, *_ = venv.step([0], [0])
        legal = np.flatnonzero(obs["opp_mask"][0][1:]) + 1
        self.assertTrue(legal.size)
        before = len(venv.slots[0].env.bridge.battle.units)
        venv.step([0], [int(legal[0])])
        self.assertGreater(len(venv.slots[0].env.bridge.battle.units), before)


try:
    import gymnasium  # noqa: F401
    HAVE_GYMNASIUM = True
except Exception:  # pragma: no cover - depends on the interpreter
    HAVE_GYMNASIUM = False




@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class PPOSmokeTest(unittest.TestCase):
    """A few hundred env steps of the full loop: rollout, self-play opponent,
    update, pool, eval, CSV, checkpoint and resume. CPU only, ~30-60 s."""

    def test_ppo_smoke(self):
        from crsim.rl import ppo
        run = tempfile.mkdtemp(prefix="crsim_ppo_")
        try:
            argv = ["--run", run, "--workers", "3", "--opponents", "external:1,cycle:1,random:1",
                    "--rollout", "32", "--total-steps", "288", "--max-ticks", "200",
                    "--eval-every", "3", "--eval-episodes", "2", "--ckpt-every", "3",
                    "--pool-every", "1", "--device", "cpu", "--no-tensorboard", "--quiet",
                    "--no-subprocess"]
            prof = ppo.main(argv)
            self.assertEqual(prof["global_step"], 288)
            with open(os.path.join(run, "metrics.csv")) as f:
                lines = f.read().splitlines()
            self.assertEqual(len(lines), 4)  # header + 3 updates
            self.assertIn("eval_cycle_win", lines[0])
            ck = os.path.join(run, "ckpt_latest.pt")
            self.assertTrue(os.path.exists(ck))
            model = ppo.load_policy(ck)
            env = _env.CrsimEnv(opponent="cycle", max_ticks=100)
            obs, _ = env.reset(seed=0)
            import torch as _t
            feat, cards, mask = _obs.pack(obs)
            a, _, _ = model.act(_t.as_tensor(feat[None]), _t.as_tensor(cards[None]),
                                _t.as_tensor(mask[None]))
            self.assertTrue(mask[int(a[0])])
            # Resume continues the counters.
            prof2 = ppo.main(argv[:9] + ["384"] + argv[10:] + ["--resume", ck])
            self.assertEqual(prof2["global_step"], 384)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_deck_pair_and_level_reach_the_env_beside_the_sampler(self):
        # --deck-pair / --level fix the env's decks and levels (the pilot's
        # hog26_mirror); --decks keeps its sampler meaning on top of them.
        from crsim.rl import ppo
        args = ppo.build_parser().parse_args(["--deck-pair", "hog26_mirror", "--level", "11"])
        kw = ppo.env_kwargs_from(args)
        self.assertEqual(kw["decks"], (ppo.HOG_2_6, ppo.HOG_2_6))
        self.assertEqual(kw["levels"], (11, 11))
        self.assertNotIn("sampler", kw)
        args = ppo.build_parser().parse_args(["--deck-pair", "hog26_vs_giant", "--decks", "meta"])
        kw = ppo.env_kwargs_from(args)
        self.assertEqual(kw["decks"], (ppo.HOG_2_6, ppo.GIANT_BEATDOWN))
        self.assertIn("sampler", kw)
        self.assertEqual(ppo.decks_from("a,b;c,d"), (("a", "b"), ("c", "d")))
        env = _env.CrsimEnv(**ppo.env_kwargs_from(
            ppo.build_parser().parse_args(["--deck-pair", "hog26_mirror"])))
        obs, _ = env.reset(seed=3)
        self.assertTrue(obs["action_mask"].any())


@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class FactoredHeadTest(unittest.TestCase):
    """The factored (slot, then tile) head: an exact distribution over the env's
    flat action space, zero exactly where the env mask is zero."""

    def test_joint_is_normalised_and_masked_exactly(self):
        import torch as _t
        from crsim.rl.policy import ActorCritic
        _t.manual_seed(0)
        venv = SyncVecEnv(2, {"frame_skip": 5, "agent_team": "random"}, "cycle", seed=4)
        model = ActorCritic(venv.n_actions, venv.max_units, head="factored", noop_bias=0.0)
        obs = venv.reset()
        seen_play = False
        for _ in range(60):
            logits, _v = model(*(_t.as_tensor(obs[k]) for k in ("feat", "cards", "mask")))
            p = logits.exp()
            self.assertTrue(_t.allclose(p.sum(-1), _t.ones(2), atol=1e-5))
            legal = _t.as_tensor(obs["mask"]) > 0
            self.assertTrue(((p > 0) == legal).all())
            a, lp, _ = model.act(*(_t.as_tensor(obs[k]) for k in ("feat", "cards", "mask")))
            self.assertTrue(legal.gather(1, a[:, None]).all())
            seen_play |= bool((a > 0).any())
            obs, _r, _te, _tr, info = venv.step(a.numpy())
            self.assertFalse(info["illegal"].any())
        self.assertTrue(seen_play)

    def test_checkpoints_record_the_head(self):
        import torch as _t
        from crsim.rl import ppo
        from crsim.rl.policy import ActorCritic
        run = tempfile.mkdtemp(prefix="crsim_head_")
        try:
            for head in ("flat", "factored"):
                m = ActorCritic(2305, head=head)
                path = ppo.save_weights(os.path.join(run, head + ".pt"), m)
                self.assertEqual(_t.load(path, weights_only=False)["config"]["head"], head)
                self.assertEqual(ppo.load_policy(path).head, head)
            # A pilot-era checkpoint (no "head" in its config) loads as the flat head.
            ck = _t.load(os.path.join(run, "flat.pt"), weights_only=False)
            del ck["config"]["head"]
            _t.save(ck, os.path.join(run, "old.pt"))
            self.assertEqual(ppo.load_policy(os.path.join(run, "old.pt")).head, "flat")
            # A checkpoint saved with another card vocabulary is remapped by name.
            m = ActorCritic(2305, head="factored")
            ck = _t.load(ppo.save_weights(os.path.join(run, "v.pt"), m), weights_only=False)
            vocab = list(ck["config"]["vocab"])
            perm = vocab[:2] + list(reversed(vocab[2:]))[:-3]   # reordered, 3 names missing
            old_rows = [vocab.index(n) for n in perm]
            ck["config"]["vocab"] = perm
            ck["model"]["card_emb.weight"] = ck["model"]["card_emb.weight"][old_rows]
            _t.save(ck, os.path.join(run, "v2.pt"))
            back = ppo.load_policy(os.path.join(run, "v2.pt"))
            got, want = back.card_emb.weight.detach(), m.card_emb.weight.detach()
            kept = [i for i, n in enumerate(vocab) if n in perm]
            self.assertTrue(_t.equal(got[kept], want[kept]))
            missing = [i for i, n in enumerate(vocab) if n not in perm]
            self.assertTrue(_t.equal(got[missing[0]], want[1]))   # the <unknown> row
        finally:
            shutil.rmtree(run, ignore_errors=True)


@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class BehaviourCloningTest(unittest.TestCase):
    """Teacher demos (crsim.rl.bc) carry the env's exact masks and legal labels, and
    ``ppo --bc-demos`` pretrains, then runs PPO with the BC term."""

    def test_demos_then_warm_started_ppo(self):
        from crsim.rl import bc, ppo
        kw = bc.demo_kwargs("hog26_mirror", 11, max_ticks=1200)
        rows, summary = bc.demo_game("mixed", "cycle", 5, 1, kw, noop_keep=0.3)
        again, _ = bc.demo_game("mixed", "cycle", 5, 1, kw, noop_keep=0.3)
        for k in rows:
            self.assertTrue(np.array_equal(rows[k], again[k]), k)   # pure function of its args
        self.assertGreater(summary["plays"], 0)
        masks = np.unpackbits(rows["mask"], axis=1)[:, :2305]
        acts = rows["action"].astype(np.int64)
        self.assertTrue(masks[np.arange(acts.size), acts].all())    # every label is legal
        self.assertTrue(masks[:, 0].all())
        run = tempfile.mkdtemp(prefix="crsim_bc_")
        try:
            data = {**rows, "n_actions": np.array(2305)}
            bc.save(os.path.join(run, "demos.npz"), data, {"rows": int(acts.size)})
            loaded, _ = bc.load(os.path.join(run, "demos.npz"))
            demos = bc.Demos(loaded, "cpu")
            self.assertTrue(np.array_equal(demos.mask(_np_arange(demos.n)).numpy(), masks))
            argv = ["--run", run, "--workers", "2", "--opponents", "mixed:1,external:1",
                    "--rollout", "16", "--total-steps", "64", "--max-ticks", "200",
                    "--eval-every", "0", "--device", "cpu", "--no-tensorboard", "--quiet",
                    "--no-subprocess", "--deck-pair", "hog26_mirror", "--bc-epochs", "1",
                    "--bc-demos", os.path.join(run, "demos.npz"), "--bc-coef", "0.1", "--vf-warmup", "1",
                    "--teacher", "mixed", "--teacher-coef", "0.5", "--shape-towers", "0.5",
                    "--shape-elixir", "0.1", "--reward", "crown=0,tower_damage=0", "--pfsp", "2",
                    "--latest-prob", "0", "--pool-every", "1"]
            prof = ppo.main(argv)
            self.assertEqual(prof["global_step"], 64)
            self.assertTrue(os.path.exists(os.path.join(run, "bc.pt")))
            self.assertEqual(ppo.load_policy(os.path.join(run, "bc.pt")).head, "factored")
            import csv as _csv
            with open(os.path.join(run, "metrics.csv")) as f:
                rows = list(_csv.DictReader(f))
            self.assertTrue(all(float(r["teacher_coef"]) == 0.5 for r in rows))
            self.assertTrue(any(r["teacher_nll"] not in ("", "nan") for r in rows))
            self.assertTrue(all(int(r["illegal"]) == 0 for r in rows))
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_potential_shaping_telescopes(self):
        # F = gamma * Phi(s') - Phi(s) with Phi = 0 after the end: over an episode the
        # shaping sums to -Phi(s0) (+ the gamma discount terms), so it cannot change
        # which policy is optimal (Ng et al. 1999).
        import torch as _t
        from crsim.rl import ppo
        args = ppo.build_parser().parse_args(["--shape-towers", "0.5", "--shape-elixir", "0.2",
                                              "--shape-elixir-decay-steps", "100"])
        env = _env.CrsimEnv(opponent="cycle", agent_team=0, max_ticks=600)
        obs, _ = env.reset(seed=1)
        feats = [_obs.pack(obs)[0]]
        rng = np.random.default_rng(0)
        done = False
        while not done:
            obs, _r, te, tr, _i = env.step(int(rng.choice(np.flatnonzero(obs["action_mask"]))))
            feats.append(_obs.pack(obs)[0])
            done = te or tr
        phi = ppo.potential(_t.as_tensor(np.stack(feats)), args, 0, 64).numpy()
        f = args.gamma * np.append(phi[1:-1], 0.0) - phi[:-1]
        disc = sum(args.gamma ** k * f[k] for k in range(len(f)))
        self.assertAlmostEqual(disc, -phi[0], places=4)
        self.assertEqual(ppo.shape_elixir_weight(args, 100), 0.0)
        self.assertAlmostEqual(ppo.shape_elixir_weight(args, 50), 0.1)

    def test_pfsp_prefers_the_snapshots_it_loses_to(self):
        from crsim.rl import ppo
        pool = ppo.OpponentPool("s0", size=5, power=2.0, latest_prob=0.0)
        pool.add("s1")
        for _ in range(20):
            pool.record(0, 1)    # the learner beats snapshot 0
            pool.record(1, -1)   # and loses to snapshot 1
        rng = np.random.default_rng(0)
        draws = [pool.draw(rng) for _ in range(400)]
        self.assertGreater(draws.count(1), 0.9 * len(draws))


@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class AlphaZeroPiecesTest(unittest.TestCase):
    """crsim.rl.az: the search evaluator, replay shards and the visit-target step."""

    def test_evaluator_shards_and_train_step(self):
        import torch as _t
        from crsim.rl import az
        from crsim.rl.policy import ActorCritic
        _t.manual_seed(0)
        model = ActorCritic(2305, head="factored")
        ev = az.NetEvaluator(model)
        env = _env.CrsimEnv(opponent="cycle", agent_team=0)
        obs, _ = env.reset(seed=2)
        while not obs["action_mask"][1:].any():
            obs, *_ = env.step(0)
        legal = np.flatnonzero(obs["action_mask"])
        cand = np.concatenate([[0], legal[1:6]])
        (p, v), = ev.evaluate([(obs, cand)])
        self.assertEqual(p.shape, cand.shape)
        self.assertAlmostEqual(float(p.sum()), 1.0, places=5)
        self.assertTrue(-1.0 <= v <= 1.0)
        bad = np.flatnonzero(obs["action_mask"] == 0)[:1]
        with self.assertRaises(ValueError):
            ev.evaluate([(obs, bad)])
        run = tempfile.mkdtemp(prefix="crsim_az_")
        try:
            w = az.ShardWriter(run, "t", flush_every=10 ** 6)
            w.add(obs, cand, np.arange(len(cand), dtype=np.float32), team=0)
            w.add(obs, cand[:3], np.array([5, 1, 0], np.float32), team=1)
            w.finish(winner=1, tower_diff_team0=-0.5)
            w.flush()
            rb = az.ReplayBuffer(run)
            self.assertEqual(rb.refresh(), 2)
            np.testing.assert_array_equal(rb.data["z"], [-1.0, 1.0])
            np.testing.assert_array_equal(rb.data["tower_diff"], [-0.5, 0.5])
            batch = rb.sample(8, np.random.default_rng(0), "cpu")
            opt = _t.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
            first = az.train_step(model, opt, batch)
            for _ in range(30):
                last = az.train_step(model, opt, batch)
            self.assertLess(last["ce"], first["ce"])
        finally:
            shutil.rmtree(run, ignore_errors=True)


@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class AlphaZeroTargetsTest(unittest.TestCase):
    """The search root value rides in the shards and mixes into the value target; the
    bot sampler favours the bots the AI loses to."""

    def test_q_is_stored_and_mixed(self):
        import torch as _t
        from crsim.rl import az
        run = tempfile.mkdtemp(prefix="crsim_azq_")
        try:
            w = az.ShardWriter(run, "t", flush_every=10 ** 6)
            f = (np.zeros(10, np.float32), np.zeros(3, np.int64), np.ones(2305, bool))
            w.add(f, [0, 1], np.array([1.0, 3.0], np.float32), team=0, q=0.4)
            w.add(f, [0, 1], np.array([1.0, 3.0], np.float32), team=0)
            w.finish(winner=0, tower_diff_team0=0.0)
            w.flush()
            rb = az.ReplayBuffer(run)
            rb.refresh()
            self.assertAlmostEqual(float(rb.data["q"][0]), 0.4, places=5)
            self.assertTrue(np.isnan(rb.data["q"][1]))
            z = _t.tensor([1.0, 1.0]); q = _t.tensor([0.4, float("nan")])
            target = (z + 0.25 * _t.zeros(2)).clamp(-1, 1)
            mixed = _t.where(_t.isnan(q), target, 0.5 * target + 0.5 * q.clamp(-1, 1))
            np.testing.assert_allclose(mixed.numpy(), [0.7, 1.0], rtol=1e-6)
        finally:
            shutil.rmtree(run, ignore_errors=True)

    def test_bot_weights_follow_losses(self):
        from crsim.rl import az_loop
        run = tempfile.mkdtemp(prefix="crsim_azw_")
        try:
            os.makedirs(os.path.join(run, "actors"))
            with open(os.path.join(run, "actors", "x.jsonl"), "w") as fh:
                for _ in range(10):
                    fh.write('{"opp": "a", "outcome": 1}\n{"opp": "b", "outcome": -1}\n')
            w = az_loop._bot_weights(run, ["a", "b", "c"])
            self.assertLess(w[0], w[2])     # a: always won -> least
            self.assertGreater(w[1], w[2])  # b: always lost -> most; c unknown -> middle
            self.assertAlmostEqual(float(w.sum()), 1.0)
        finally:
            shutil.rmtree(run, ignore_errors=True)


class _StubSearch:
    """Stands in for crsim.rl.search where it is not installed: the root candidates are
    wait + the first legal plays, the visits the evaluator's priors x budget."""

    class Result:
        def __init__(self, actions, visits, chosen):
            self.actions, self.visits, self.chosen, self.root_value = actions, visits, chosen, 0.0

    @staticmethod
    def run(env, team, evaluator=None, budget=64, config=None, seed=None):
        obs = env._encode(env.bridge.snapshot(), team)
        legal = np.flatnonzero(obs["action_mask"])
        cand = np.concatenate([[0], legal[legal > 0][:6]]).astype(np.int64)
        if evaluator is None:
            pri = np.full(len(cand), 1.0 / len(cand))
        else:
            pri = evaluator.evaluate([(obs, cand)])[0][0]
        visits = np.round(pri * budget)
        return _StubSearch.Result(cand, visits, int(cand[int(np.argmax(visits))]))


@unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
class AlphaZeroLoopTest(unittest.TestCase):
    """az_loop: an actor game writes shards the learner's buffer reads; a gate runs."""

    def test_actor_game_and_gate(self):
        from crsim.rl import az, az_loop, ppo
        from crsim.rl.policy import ActorCritic
        real = az_loop._search_module
        try:
            az_loop._search_module()
        except ImportError:
            az_loop._search_module = lambda: _StubSearch
        run = tempfile.mkdtemp(prefix="crsim_azl_")
        try:
            net = ppo.save_weights(os.path.join(run, "net_best.pt"), ActorCritic(2305, head="factored"))
            os.makedirs(os.path.join(run, "pool"))
            cfg = {"dir": run, "seed": 1, "tag": "t", "device": "cpu", "games": 2, "budget": 8,
                   "search_every": 4, "temp_moves": 2, "p_bot": 0.5, "pool_recent": 3,
                   "flush_every": 10 ** 6, "max_ticks": 400, "gate_games": 1, "gate_budget": 4,
                   "gate_threshold": 0.55, "gate_margin": 0.1, "gate_device": "cpu"}
            az_loop.actor_main(cfg, 0)
            rb = az.ReplayBuffer(os.path.join(run, "replay"))
            self.assertGreater(rb.refresh(), 0)
            self.assertTrue(set(np.unique(rb.data["z"])) <= {-1.0, 0.0, 1.0})
            res = az_loop.gate(cfg, net, net, 1)
            self.assertIn("passed", res)
        finally:
            az_loop._search_module = real
            shutil.rmtree(run, ignore_errors=True)


def _np_arange(n):
    import torch as _t
    return _t.arange(n)


# -- vision -> policy wiring (crsim.rl.noise, crsim.rl.live, latency_bench) ---------

from crsim.rl import live as _live  # noqa: E402
from crsim.rl import noise as _noise  # noqa: E402

_VISION = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "vision"))


def _noisy_trace(noise, seed=3, steps=120, act_seed=0):
    env = _noise.wrap(_env.CrsimEnv(opponent="random"), noise)
    obs, _ = env.reset(seed=seed)
    rng = np.random.default_rng(act_seed)
    trace = [_obs.pack(obs)]
    for _ in range(steps):
        mask = env.action_masks()
        obs, _r, term, trunc, _i = env.step(int(rng.choice(np.flatnonzero(mask))))
        trace.append(_obs.pack(obs))
        if term or trunc:
            break
    return env, trace


def _same(a, b):
    return len(a) == len(b) and all(
        np.array_equal(x, y) for p, q in zip(a, b) for x, y in zip(p, q))


class VisionNoiseTest(unittest.TestCase):
    """Training-time vision-error augmentation: off by default, seeded, persistent per play."""

    def test_off_is_the_identity(self):
        env = _env.CrsimEnv()
        self.assertIs(_noise.wrap(env, None), env)
        self.assertIs(_noise.wrap(env, "off"), env)
        _, plain = _noisy_trace("off")
        # A wrapper built with every rate 0 is bit-identical too.
        wrapped = _noise.VisionNoiseWrapper(_env.CrsimEnv(opponent="random"), _noise.VisionNoise())
        obs, _ = wrapped.reset(seed=3)
        np.testing.assert_array_equal(_obs.pack(obs)[0], plain[0][0])

    def test_measured_noise_is_deterministic_per_seed_and_changes_the_obs(self):
        env_a, a = _noisy_trace("measured")
        _, b = _noisy_trace("measured")
        _, plain = _noisy_trace("off")
        _, other = _noisy_trace(_noise.VisionNoise.measured(seed=99))
        self.assertTrue(_same(a, b))
        self.assertFalse(_same(a, plain))
        self.assertFalse(_same(a, other))
        self.assertGreater(env_a.stats["noise_hidden_units"], 0)
        # The masks are the engine's except where a low elixir read removes slots.
        for (_, _, m_noisy), (_, _, m_exact) in zip(a, plain):
            self.assertFalse(np.any(m_noisy > m_exact))

    def test_a_missed_play_stays_missed_and_own_units_are_kept(self):
        env, trace = _noisy_trace(_noise.VisionNoise(miss_play=1.0), steps=200)
        saw_own = False
        for feat, _c, _m in trace:
            units = _obs.unpack_feat(feat)[0]
            present = units[:, 0] > 0
            self.assertFalse(np.any(present & (units[:, 1] > 0)), "an enemy unit leaked")
            saw_own |= bool(np.any(present & (units[:, 1] == 0)))
        self.assertTrue(saw_own)
        snap = env.bridge.snapshot()
        exact = env._exact_encode(snap, 1 - env.agent_team)
        noisy_opp = env.env._encode(snap, 1 - env.agent_team)
        np.testing.assert_array_equal(exact["units"], noisy_opp["units"])  # opponent untouched

    def test_late_detection_hides_new_enemy_units(self):
        env = _noise.VisionNoiseWrapper(_env.CrsimEnv(opponent="noop"),
                                        _noise.VisionNoise(late_ticks=(30, 30)))
        env.reset(seed=1)
        br = env.bridge
        br.battle.step()
        br.inject(1, "Knight", 9000, 20000)
        enemy_rows = lambda o: int(((o["units"][:, 0] > 0) & (o["units"][:, 1] > 0)).sum())  # noqa: E731
        seen = []
        for _ in range(10):
            obs, *_ = env.step(0)
            seen.append(enemy_rows(obs))
        # Hidden for its first 30 ticks (6 decisions at frame_skip 5), then seen.
        self.assertEqual(seen[:5], [0] * 5)
        self.assertGreater(seen[-1], 0)

    def test_tile_offset_is_one_per_play_and_bounded(self):
        noise = _noise.VisionNoise(tile_sigma=0.5, tile_clip=1.0, seed=4)
        env = _noise.VisionNoiseWrapper(_env.CrsimEnv(opponent="noop"), noise)
        env.reset(seed=2)
        env.bridge.battle.step()
        for x in (8000, 9000, 10000):   # three bodies of one play (one tick, one card)
            env.bridge.inject(1, "Knight", x, 20000)
        obs, *_ = env.step(0)
        exact = env._exact_encode(env.bridge.snapshot(), env.agent_team)
        sel = (obs["units"][:, 0] > 0) & (obs["units"][:, 1] > 0)
        dx = (obs["units"][sel, 2] - exact["units"][sel, 2]) * 18.0
        dy = (obs["units"][sel, 3] - exact["units"][sel, 3]) * 32.0
        self.assertGreaterEqual(sel.sum(), 3)
        self.assertTrue(np.allclose(dx, dx[0], atol=2e-3) and np.allclose(dy, dy[0], atol=2e-3))
        self.assertLessEqual(float(np.abs(dx).max()), 1.0 + 1e-3)
        self.assertLessEqual(float(np.abs(dy).max()), 1.0 + 1e-3)

    def test_wrong_card_uses_the_confusion_partner(self):
        env = _noise.VisionNoiseWrapper(_env.CrsimEnv(opponent="noop"),
                                        _noise.VisionNoise(wrong_card=1.0))
        env.reset(seed=2)
        env.bridge.battle.step()
        env.bridge.inject(1, "Wizard", 9000, 20000)
        obs, *_ = env.step(0)
        sel = (obs["units"][:, 0] > 0) & (obs["units"][:, 1] > 0)
        self.assertEqual(set(obs["unit_cards"][sel].tolist()), {_env.card_index("Witch")})

    def test_hud_misreads(self):
        # Each noisy read is compared with the exact encoding of the same state
        # (a separate exact rollout diverges once a low read masks a slot).
        env = _noise.wrap(_env.CrsimEnv(opponent="random"),
                          _noise.VisionNoise(elixir_misread=1.0, hand_misread=1.0))
        env.reset(seed=3)
        rng = np.random.default_rng(0)
        diffs = []
        for _ in range(60):
            obs, _r, term, trunc, _i = env.step(int(rng.choice(np.flatnonzero(env.action_masks()))))
            if term or trunc:
                break
            exact = env._exact_encode(env.bridge.snapshot(), env.agent_team)
            el_n = float(obs["scalars"][0]) * 10
            el_e = float(exact["scalars"][0]) * 10
            diffs.append(round(abs(el_n - np.floor(el_e + 1e-6)), 4))
        # +-1 whole elixir, clipped to the bar (a 10 read +1 stays 10).
        self.assertTrue(set(diffs) <= {0.0, 1.0} and diffs.count(1.0) > len(diffs) // 2, diffs)
        self.assertGreater(env.stats["noise_hand_misreads"], 0)

    @unittest.skipUnless(HAVE_TORCH, "torch not installed (use the vision venv)")
    def test_the_cli_flag_reaches_training_but_not_evaluation(self):
        import argparse
        from crsim.rl import ppo
        args = argparse.Namespace(frame_skip=5, max_ticks=200, seed=3, obs_noise="off")
        self.assertNotIn("obs_noise", ppo.env_kwargs_from(args))
        args.obs_noise = "measured"
        self.assertEqual(ppo.env_kwargs_from(args)["obs_noise"], _noise.VisionNoise.measured(seed=3))
        self.assertNotIn("obs_noise", ppo.env_kwargs_from(args, train=False))
        args.obs_noise = '{"profile": "measured", "miss_play": 0.5}'
        self.assertEqual(ppo.env_kwargs_from(args)["obs_noise"].miss_play, 0.5)

    def test_vec_env_obs_noise_matches_across_layouts(self):
        kw = dict(SHORT, obs_noise=_noise.VisionNoise.measured(seed=5))
        a = SyncVecEnv(2, env_kwargs=kw, opponents="random", seed=7)
        b = SubprocVecEnv(2, env_kwargs=kw, opponents="random", seed=7, workers=2)
        try:
            ta = _run(a, 30)
            tb = _run(b, 30)
        finally:
            a.close()
            b.close()
        for x, y in zip(ta[0], tb[0]):
            np.testing.assert_array_equal(x, y)


def _bridge_with_tower(fraction=1.0):
    bridge = Bridge(seed=3)
    bridge.battle.step()
    if fraction < 1.0:
        bridge.set_tower_hp(1, "left", fraction)
    return bridge


class TowerHpReconcilerTest(unittest.TestCase):
    """The HUD tower HP into the fold: debounce, never heal, the screen wins past the tolerance."""

    def test_a_single_misread_frame_is_not_pushed(self):
        rec = _live.TowerHpReconciler()
        bridge = _bridge_with_tower()
        rec.observe({"enemy L": 3052})
        rec.observe({"enemy L": 3052})          # confirmed full HP: the learned maximum
        rec.observe({"enemy L": 1500})          # one frame only
        self.assertEqual(rec.push(bridge), [])
        self.assertEqual(rec.fractions()[(1, "left")], 1.0)

    def test_confirmed_damage_the_fold_missed_is_written(self):
        rec = _live.TowerHpReconciler()
        bridge = _bridge_with_tower()
        for hp in (3052, 3052, 2000, 2000):
            rec.observe({"enemy L": hp})
        writes = rec.push(bridge)
        self.assertEqual(len(writes), 1)
        tower = bridge._tower(1, "left")
        self.assertAlmostEqual(tower.hp.hit_points / tower.hp.maximum, 2000 / 3052, places=3)
        self.assertEqual(rec.push(bridge), [])   # now inside the tolerance

    def test_the_screen_also_wins_when_the_fold_overestimates_damage(self):
        rec = _live.TowerHpReconciler(max_hp={(1, "left"): 3052})
        bridge = _bridge_with_tower(0.4)
        rec.observe({(1, "left"): 2900})
        rec.observe({(1, "left"): 2900})
        rec.push(bridge)
        tower = bridge._tower(1, "left")
        self.assertAlmostEqual(tower.hp.hit_points / tower.hp.maximum, 2900 / 3052, places=3)

    def test_a_rise_is_rejected_and_small_gaps_are_kept(self):
        rec = _live.TowerHpReconciler(max_hp={(1, "left"): 3052})
        bridge = _bridge_with_tower()
        for hp in (2000, 2000, 2600, 2600):
            rec.observe({"enemy L": hp})
        self.assertEqual(rec.stats["rejected_rise"], 1)
        self.assertAlmostEqual(rec.fractions()[(1, "left")], 2000 / 3052)
        rec2 = _live.TowerHpReconciler(max_hp={(1, "left"): 3052})
        rec2.observe({"enemy L": 3020})
        rec2.observe({"enemy L": 3020})
        self.assertEqual(rec2.push(_bridge_with_tower()), [])   # 1% gap < 2% tolerance

    def test_unreadable_and_fallen_towers(self):
        rec = _live.TowerHpReconciler(max_hp={(0, "right"): 3052})
        rec.observe({"ally R": None})
        rec.observe({"ally R": 0})
        self.assertEqual(rec.fractions(), {})
        bridge = _bridge_with_tower()
        bridge.destroy_tower(0, "right")
        rec.observe({"ally R": 1000})
        rec.observe({"ally R": 1000})
        self.assertEqual(rec.push(bridge), [])
        self.assertEqual(rec.stats["dead_in_engine"], 1)
        with self.assertRaises(KeyError):
            rec.observe({"enemy X": 5})


class LiveObserverTest(unittest.TestCase):
    """fold -> towers at the frame tick -> predict(frame + latency) -> obs."""

    def setUp(self):
        if not os.path.isdir(os.path.join(_VISION, "harness")):
            self.skipTest("the screen-reading package (vision/harness) is not in this tree")
        if _VISION not in sys.path:
            sys.path.insert(0, _VISION)
        from harness.sim_bridge import CrsimBridge
        self.CrsimBridge = CrsimBridge
        self.events = [{"t": "play", "tick": 100, "team": 1, "card": "knight", "tile": [14.5, 22.0]},
                       {"t": "play", "tick": 130, "team": 0, "card": "hog-rider", "tile": [3.5, 10.0]}]

    def test_the_obs_is_the_board_latency_ticks_ahead(self):
        self.assertEqual(_live.latency_ticks(100), 2)
        self.assertEqual(_live.latency_ticks(90), 2)
        self.assertEqual(_live.latency_ticks(0), 0)
        live = _live.LiveObserver(self.CrsimBridge(), latency_ms=150)
        feat, cards, mask = live.observe(self.events, frame_tick=160)
        self.assertEqual(live.last["target_tick"], 163)
        self.assertEqual(live.fold._cursor.battle.tick, 163)
        reference = self.CrsimBridge()
        reference.fold(self.events)
        reference.predict(163)
        want = _obs.BridgeEncoder().encode(reference._cursor, team=0)
        for x, y in zip((feat, cards, mask), want):
            np.testing.assert_array_equal(x, y)
        self.assertGreaterEqual(live.last["predict_ms"], 0.0)
        self.assertFalse(live.last["forked"])

    def test_a_projection_past_the_decision_step_forks_and_keeps_the_cursor(self):
        live = _live.LiveObserver(self.CrsimBridge(), latency_ms=300)
        feat, cards, mask = live.observe(self.events, frame_tick=160)
        self.assertTrue(live.last["forked"])
        self.assertEqual(live.fold._cursor.battle.tick, 160)
        reference = self.CrsimBridge()
        reference.fold(self.events)
        reference.predict(166)
        want = _obs.BridgeEncoder().encode(reference._cursor, team=0)
        for x, y in zip((feat, cards, mask), want):
            np.testing.assert_array_equal(x, y)

    def test_screen_tower_hp_reaches_the_obs_and_the_projection(self):
        live = _live.LiveObserver(self.CrsimBridge(), latency_ms=100)
        hud = {"enemy L": 3052, "enemy R": 3052}
        live.observe(self.events, 150, tower_hp=hud)
        live.observe(self.events, 155, tower_hp=hud)
        hud = {"enemy L": 1200, "enemy R": 3052}
        live.observe(self.events, 160, tower_hp=hud)
        feat, _, _ = live.observe(self.events, 165, tower_hp=hud)
        self.assertEqual([w[:2] for w in live.last["tower_writes"]], [(1, "left")])
        towers = _obs.unpack_feat(feat)[1]
        # Row 3 is the enemy's left tower from team 0's side (env TOWER_FEATURES).
        self.assertAlmostEqual(float(towers[3, 1]), 1200 / 3052, places=3)

    def test_an_accepted_correction_is_a_tower_hp_line_a_restore_keeps(self):
        """The reconciler's write is a ``tower_hp`` log line (CONTRACT §1.1),
        so a backfill that restores a checkpoint before it replays it; the
        bare ``set_tower_hp`` on the cursor was lost until the next reading."""
        fold = self.CrsimBridge()
        live = _live.LiveObserver(fold, latency_ms=100)
        hud = {"enemy L": 3052, "enemy R": 3052}
        live.observe(self.events, 150, tower_hp=hud)
        live.observe(self.events, 155, tower_hp=hud)
        hud = {"enemy L": 1200, "enemy R": 3052}
        live.observe(self.events, 160, tower_hp=hud)
        live.observe(self.events, 165, tower_hp=hud)
        [line] = live.tower_events
        self.assertEqual(live.last["tower_events"], [line])
        self.assertEqual({k: line[k] for k in ("t", "kind", "tick", "team", "side")},
                         {"t": "tower_hp", "kind": "tower_hp", "tick": 165,
                          "team": 1, "side": "left"})
        self.assertAlmostEqual(line["fraction"], 1200 / 3052)
        restores = fold.stats["restores"]
        backfilled = self.events + [{"t": "play", "tick": 150, "team": 1,
                                     "card": "musketeer", "tile": [14.5, 24.0]}]
        live.observe(backfilled, 170)                 # no HUD reading this frame
        self.assertGreater(fold.stats["restores"], restores)
        tower = fold._cursor._tower(1, "left")
        self.assertAlmostEqual(tower.hp.hit_points / tower.hp.maximum, 1200 / 3052,
                               places=3)
        # Bit-identical to a full fold of the vision log plus the line.
        reference = self.CrsimBridge(incremental=False)
        reference.fold(backfilled + [line])
        want = reference._module.replay_from_seed(reference._prepared,
                                                  seed=reference.seed, stop_tick=172)
        self.assertEqual(fold._cursor.snapshot(), want.snapshot())
        live.reset()
        self.assertEqual(live.tower_events, [])

    def test_hud_elixir_is_carried_over_the_latency(self):
        exact = _live.LiveObserver(self.CrsimBridge(), latency_ms=100, elixir_obs="exact")
        feat, _, _ = exact.observe(self.events, 160, elixir=4)
        scalars = _obs.unpack_feat(feat)[3]
        self.assertAlmostEqual(float(scalars[0]) * 10, 4 + 2 * 50 / 2800, places=4)
        # The default observation is the HUD numeral: the projection shows only
        # once it crosses a whole elixir.
        hud = _live.LiveObserver(self.CrsimBridge(), latency_ms=100)
        low, _, _ = hud.observe(self.events, 160, elixir=4)
        high, _, _ = hud.observe(self.events, 170, elixir=4.99)
        self.assertAlmostEqual(float(_obs.unpack_feat(low)[3][0]) * 10, 4.0, places=5)
        self.assertAlmostEqual(float(_obs.unpack_feat(high)[3][0]) * 10, 5.0, places=5)


class LatencyBenchTest(unittest.TestCase):
    """The projection on real_ladder: cheaper than a decision and closer than the stale board."""

    def test_projection_beats_the_stale_board_on_real_ladder(self):
        from crsim.rl import latency_bench
        out = latency_bench.measure(latencies=(4,), every=10, start=300, stop=420)
        row = out["latencies"]["4"]
        self.assertGreater(row["projected"]["matched_units"], 10)
        self.assertLess(row["projected"]["pos_err_mean_tiles"],
                        row["stale"]["pos_err_mean_tiles"])


if __name__ == "__main__":
    unittest.main()
