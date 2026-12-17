"""Minimal self-play PPO over ``crsim.env``.

    cd src
    ..\\vision\\.venv\\Scripts\\python.exe -m crsim.rl.ppo --workers 14 --total-steps 2000000 --run ../runs/ppo1

- Learner: ``crsim.rl.policy.ActorCritic`` with action masking (illegal logits
  are -1e9, so the learner never picks a masked action). ``--head factored``
  (the default) picks no-op-or-card, then the tile given the card; ``--head
  flat`` is the pilot's single 2,305-way head. Checkpoints record the head.
- Warm start: ``--bc-games N`` first plays N games of the scripted teachers
  (``--bc-teachers``, default the ``mixed`` bot) and pretrains the policy and
  value on them (``crsim.rl.bc``); ``--bc-coef`` keeps a decaying behaviour-
  cloning term on those demos during PPO; ``--init`` starts from any saved
  weights instead.
- Envs: ``SubprocVecEnv``; each env has a fixed opponent kind (``--opponents``):
  ``external`` envs are self-play against the opponent pool, ``bots`` envs play
  a rule bot of ``crsim.rl.bots`` drawn per episode (``bots:defender+chip``
  restricts the draw; a single bot name pins it), ``cycle`` / ``random`` envs
  keep a scripted floor in the data.
- Opponent pool: the learner's weights are added every ``--pool-every`` updates
  (FIFO, ``--pool-size``); every rollout the external envs play the current
  weights with probability ``--latest-prob``, else a uniform pool member. The
  opponent's forward pass is batched on the same device as the learner's.
- Match setups: ``--decks`` / ``--levels`` / ``--tower-troops`` sample each
  episode's decks (with their evolution slots), levels and tower troops per
  side (``crsim.rl.decks.EpisodeSampler``); the defaults keep the fixed mirror.
- Eval: every ``--eval-every`` updates, ``--eval-episodes`` episodes against
  each of ``--eval-opponents`` (default ``random``, ``cycle`` and the four
  ladder bots of ``crsim.rl.bots``): win/draw/loss rates.
- Logs: ``<run>/metrics.csv`` always, TensorBoard under ``<run>/tb`` when the
  ``tensorboard`` package is installed. ``<run>/profile.json`` splits wall time
  into env (waiting on workers), inference and update.
- Checkpoints: ``<run>/ckpt_latest.pt`` every ``--ckpt-every`` updates and at the
  end (model, optimiser, pool, counters, RNG state); ``--resume`` continues one.
"""

import argparse
import csv
import json
import os
import time

import numpy as np
import torch

from crsim.rl.policy import HEADS, ActorCritic, load_state, to_tensors
from crsim.rl.vec_env import OPPONENTS, SubprocVecEnv, SyncVecEnv, valid_opponent
from crsim.rl.noise import VisionNoise
from crsim.rl.decks import DECK_MODES, LEVEL_MODES, EpisodeSampler
from crsim.seeding import rng as _seeded_rng


def default_opponents(n):
    if n < 3:
        return ["external"] * n
    k = max(1, n // 7)
    return ["bots"] * k + ["random"] * k + ["external"] * (n - 2 * k)


def _split_count(part):
    """``name[:count]``; a bot mix's own colon (``bots:defender+chip:2``) is kept."""
    head, sep, tail = part.rpartition(":")
    if sep and tail.isdigit():
        return head, int(tail)
    return part, 1


def parse_opponents(spec, n):
    if not spec:
        return default_opponents(n)
    out = []
    for part in spec.split(","):
        name, count = _split_count(part.strip())
        if not valid_opponent(name):
            raise SystemExit("unknown opponent %r (choose from %s, or bots:a+b)" % (name, OPPONENTS))
        out += [name] * count
    if len(out) != n:
        raise SystemExit("--opponents lists %d envs but there are %d (workers x envs-per-worker)"
                         % (len(out), n))
    return out


# Fixed deck pairs for ``--deck-pair`` (team 0's deck, team 1's deck). The learner's
# side is drawn per episode (agent_team="random"), so it learns both decks.
from crsim.rl.deck_presets import (  # noqa: E402,F401  (kept here for old imports)
    DECK_PRESETS, GIANT_BEATDOWN, HOG_2_6, HOG_2_8, decks_from)


def env_kwargs_from(args, train=True):
    """The env kwargs; ``train`` adds ``--obs-noise`` (evaluation stays exact)."""
    kwargs = {"frame_skip": args.frame_skip, "agent_team": "random", "max_ticks": args.max_ticks}
    reward = parse_reward(getattr(args, "reward", ""))
    if reward is not None:
        kwargs["reward"] = reward
    # --deck-pair / --level fix the env's own decks and levels; the sampler's
    # "fixed" modes keep them, its other modes draw per episode over them.
    decks = decks_from(getattr(args, "deck_pair", ""))
    if decks is not None:
        kwargs["decks"] = decks
    level = getattr(args, "level", 0)
    if level:
        kwargs["levels"] = (level, level)
        kwargs["king_levels"] = (level, level)
    sampler = sampler_from(args)
    if sampler is not None:
        kwargs["sampler"] = sampler
    noise = getattr(args, "obs_noise", "off")
    if train and noise not in (None, "", "off"):
        if isinstance(noise, str) and noise.lstrip().startswith("{"):
            noise = json.loads(noise)
        kwargs["obs_noise"] = VisionNoise.from_spec(noise, seed=args.seed)
    return kwargs


def sampler_from(args):
    """The ``EpisodeSampler`` the deck/level/tower flags ask for; None when every one
    is at its default (the fixed 2.8 Hog Cycle mirror at level 11, no evolutions)."""
    decks = getattr(args, "decks", "fixed")
    levels = getattr(args, "levels", "fixed")
    towers = getattr(args, "tower_troops", "fixed")
    opp_decks = getattr(args, "opponent_decks", "") or ""
    if (decks == "fixed" and levels == "fixed" and towers == "fixed"
            and opp_decks in ("", "fixed")):
        return None
    towers = towers if towers in ("fixed", "princess", "random") else tuple(towers.split(","))
    return EpisodeSampler(decks=decks, meta_prob=args.meta_prob,
                          opponent_decks=getattr(args, "opponent_decks", None) or None,
                          levels=levels, tower_troops=towers,
                          evolutions=not getattr(args, "no_evolutions", False),
                          opponent_weighting=getattr(args, "opponent_weighting", None) or None)


def make_venv(n, kwargs, opponents, seed, subprocess, workers=None, teacher=None):
    if subprocess and n > 1:
        return SubprocVecEnv(n, env_kwargs=kwargs, opponents=opponents, seed=seed,
                             workers=workers, teacher=teacher)
    return SyncVecEnv(n, env_kwargs=kwargs, opponents=opponents, seed=seed, teacher=teacher)


def evaluate(model, opponent, episodes, kwargs, seed, device, subprocess=True, greedy=False):
    """Play ``episodes`` episodes (one per env) against a worker-side opponent."""
    model.eval()
    results = [None] * episodes
    with make_venv(episodes, kwargs, opponent, seed, subprocess) as venv:
        obs = venv.reset()
        while any(r is None for r in results):
            a, _, _ = model.act(*to_tensors(obs["feat"], obs["cards"], obs["mask"], device),
                                greedy=greedy)
            obs, _, _, _, info = venv.step(a.cpu().numpy())
            for i, final in enumerate(info["final"]):
                if final is not None and results[i] is None:
                    results[i] = final
    model.train()
    outcomes = np.array([r["outcome"] or 0 for r in results])
    return {"win": float((outcomes == 1).mean()), "draw": float((outcomes == 0).mean()),
            "loss": float((outcomes == -1).mean()),
            "return": float(np.mean([r["episode_return"] for r in results])),
            "length": float(np.mean([r["length"] for r in results]))}


METRIC_FIELDS = ("update", "global_step", "wall_s", "sps", "pg_loss", "v_loss", "entropy",
                 "approx_kl", "episodes", "opp_id", "pool", "ep_return", "ep_length", "ep_win",
                 "illegal", "bc_coef", "teacher_coef", "teacher_nll", "teacher_acc", "shaping",
                 "play_frac", "shape_elixir")
EVAL_OPPONENTS = ("random", "cycle", "defender", "beatdown", "chip", "mixed")
EVAL_KEYS = ("win", "draw", "loss", "return", "length")


class Logger:
    def __init__(self, run_dir, fields, tensorboard=True):
        self.path = os.path.join(run_dir, "metrics.csv")
        self.fields = list(fields)
        self.file = None
        self.writer = None
        if tensorboard:
            try:
                from torch.utils.tensorboard import SummaryWriter
                self.writer = SummaryWriter(os.path.join(run_dir, "tb"))
            except Exception:  # tensorboard not installed: CSV only
                self.writer = None

    def log(self, row):
        if self.file is None:
            new = not os.path.exists(self.path)
            self.file = open(self.path, "a", newline="")
            self.csv = csv.DictWriter(self.file, fieldnames=self.fields, extrasaction="ignore")
            if new:
                self.csv.writeheader()
        self.csv.writerow({k: row.get(k, "") for k in self.fields})
        self.file.flush()
        if self.writer is not None:
            step = row["global_step"]
            for k, v in row.items():
                if isinstance(v, (int, float)) and k != "global_step":
                    self.writer.add_scalar(k, v, step)

    def close(self):
        if self.file is not None:
            self.file.close()
        if self.writer is not None:
            self.writer.close()


def _cpu_state(model):
    return {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}


def potential(feat, args, global_step, max_units):
    """The shaping potential of each row of ``feat``.

    ``Phi = shape_towers * (sum own crown-tower HP fraction - sum enemy's)
          + shape_elixir(t) * (own elixir - estimated opponent elixir) / 10``

    Both terms read only the learner's own observation (towers, the HUD elixir,
    the ``OpponentTracker`` estimate). ``shape_elixir`` decays linearly to 0 over
    ``--shape-elixir-decay-steps``.
    """
    from crsim.rl import obs as _obs
    _units, towers, _hand, scalars = _obs.unpack_feat(feat, max_units)
    phi = torch.zeros(feat.shape[0], device=feat.device)
    if args.shape_towers:
        hp = towers[..., 1]
        phi = phi + args.shape_towers * (hp[:, :3].sum(-1) - hp[:, 3:].sum(-1))
    w = shape_elixir_weight(args, global_step)
    if w:
        _info, opp_scalars = _obs.unpack_opp(feat, max_units)
        phi = phi + w * (scalars[:, 0] - opp_scalars[:, 0])
    return phi


def shape_elixir_weight(args, global_step):
    if not args.shape_elixir:
        return 0.0
    if not args.shape_elixir_decay_steps:
        return float(args.shape_elixir)
    return float(args.shape_elixir) * max(0.0, 1.0 - global_step / args.shape_elixir_decay_steps)


def teacher_weight(args, global_step):
    """``--teacher-coef`` decayed linearly to 0 over ``--teacher-decay-steps`` (0 = constant)."""
    if not args.teacher or not args.teacher_coef:
        return 0.0
    if not args.teacher_decay_steps:
        return float(args.teacher_coef)
    return float(args.teacher_coef) * max(0.0, 1.0 - global_step / args.teacher_decay_steps)


class OpponentPool:
    """Past snapshots of the learner for the self-play envs, with prioritised
    fictitious self-play (PFSP): each self-play episode draws its opponent at its
    start, the current weights with probability ``latest_prob``, else snapshot
    ``i`` with probability proportional to ``(1 - w_i) ** power`` where ``w_i`` is
    the learner's win rate against it (one virtual win and loss as a prior);
    ``power`` 0 is uniform. The first entry (the starting weights) is kept."""

    def __init__(self, first_state, size, power, latest_prob):
        self.size, self.power, self.latest_prob = size, power, latest_prob
        self.entries = [[0, first_state, 1.0, 2.0]]   # uid, state, wins (+prior), games
        self.next_uid = 1

    def add(self, state):
        self.entries.append([self.next_uid, state, 1.0, 2.0])
        self.next_uid += 1
        if len(self.entries) > self.size:
            self.entries.pop(1)

    def state(self, uid):
        for e in self.entries:
            if e[0] == uid:
                return e[1]
        return None

    def draw(self, rng):
        if rng.random() < self.latest_prob:
            return -1
        w = np.array([(1.0 - e[2] / e[3]) ** self.power for e in self.entries]) + 1e-6
        i = int(rng.choice(len(self.entries), p=w / w.sum()))
        return self.entries[i][0]

    def record(self, uid, outcome):
        for e in self.entries:
            if e[0] == uid:
                e[2] += 1.0 if outcome == 1 else 0.5 if outcome == 0 else 0.0
                e[3] += 1.0

    def win_rates(self):
        return {e[0]: round(e[2] / e[3], 3) for e in self.entries}

    def to_ckpt(self):
        return {"entries": self.entries, "next_uid": self.next_uid}

    @classmethod
    def from_ckpt(cls, data, size, power, latest_prob):
        pool = cls(None, size, power, latest_prob)
        if isinstance(data, dict):
            pool.entries, pool.next_uid = data["entries"], data["next_uid"]
        else:   # a pre-PFSP checkpoint: a list of states
            pool.entries = [[i, s, 1.0, 2.0] for i, s in enumerate(data)]
            pool.next_uid = len(data)
        return pool


class Rollout:
    """The rollout buffers (``T`` steps x ``n`` envs, on the learner's device) and
    the env state carried across rollouts."""

    def __init__(self, T, n, F, C, A, device):
        z = lambda *shape, dt=torch.float32: torch.zeros(shape, dtype=dt, device=device)  # noqa
        self.T, self.n = T, n
        self.feat, self.cards = z(T, n, F), z(T, n, C, dt=torch.long)
        self.mask = z(T, n, A, dt=torch.int8)
        self.act, self.teacher = z(T, n, dt=torch.long), z(T, n, dt=torch.long)
        self.logp, self.val, self.rew, self.done = z(T, n), z(T, n), z(T, n), z(T, n)
        self.shaping = z(T, n)
        self.obs = None
        self.next_done = z(n)
        self.ext_opp = None          # per env: the pool uid of its self-play opponent (-1 latest)


def collect_rollout(ro, venv, model, pool, opp_cache, args, device, rng, global_step, prof,
                    opponents):
    """Fill ``ro`` with ``ro.T`` vectorised steps. The single rollout-source entry
    point: a remote source (crsim.rl.remote) replaces this function and fills the
    same buffers. Returns (finished episodes, illegal plays, env steps)."""
    n = ro.n
    ext = venv.external
    if ro.ext_opp is None:
        ro.ext_opp = np.array([pool.draw(rng) if e else -1 for e in ext])
    episodes, illegal = [], 0
    obs = ro.obs
    for t in range(ro.T):
        t0 = time.perf_counter()
        feat, cards, mask = to_tensors(obs["feat"], obs["cards"], obs["mask"], device)
        opp_action = np.zeros(n, dtype=np.int64)
        latest = ext & (ro.ext_opp == -1)
        if latest.any():
            # Self-play rows against the current weights: one batched forward with
            # the learner's rows.
            k = int(latest.sum())
            a_all, lp_all, v_all = model.act(*to_tensors(
                np.concatenate([obs["feat"], obs["opp_feat"][latest]]),
                np.concatenate([obs["cards"], obs["opp_cards"][latest]]),
                np.concatenate([obs["mask"], obs["opp_mask"][latest]]), device))
            action, logp, value = a_all[:n], lp_all[:n], v_all[:n]
            opp_action[latest] = a_all[n:n + k].cpu().numpy()
        else:
            action, logp, value = model.act(feat, cards, mask)
        for uid in set(ro.ext_opp[ext & ~latest].tolist()):
            rows = ext & (ro.ext_opp == uid)
            om = opp_cache.get(uid)
            oa, _, _ = om.act(*to_tensors(obs["opp_feat"][rows], obs["opp_cards"][rows],
                                          obs["opp_mask"][rows], device))
            opp_action[rows] = oa.cpu().numpy()
        ro.feat[t], ro.cards[t], ro.mask[t] = feat, cards, mask
        ro.act[t], ro.logp[t], ro.val[t] = action, logp, value
        ro.teacher[t] = torch.as_tensor(obs["teacher"], device=device)
        ro.done[t] = ro.next_done
        act_np = action.cpu().numpy()
        t1 = time.perf_counter()
        obs, reward, term, trunc, info = venv.step(act_np, opp_action)
        t2 = time.perf_counter()
        prof["inference"] += t1 - t0
        prof["env"] += t2 - t1
        done = term | trunc
        ro.next_done = torch.as_tensor(done, dtype=torch.float32, device=device)
        rew = torch.as_tensor(reward, device=device)
        if args.shape_towers or args.shape_elixir:
            # Potential-based shaping F = gamma * Phi(s') - Phi(s), Phi = 0 at the end
            # of an episode (the obs after a done is the next episode's first).
            step = global_step + t * n
            phi = potential(feat, args, step, venv.max_units)
            phi_next = potential(torch.as_tensor(obs["feat"], device=device), args, step,
                                 venv.max_units) * (1.0 - ro.next_done)
            f = args.gamma * phi_next - phi
            ro.shaping[t] = f
            rew = rew + f
        ro.rew[t] = rew
        illegal += int(info["illegal"].sum())
        for i, final in enumerate(info["final"]):
            if final is not None:
                episodes.append(dict(final, opponent=opponents[i],
                                     pool_uid=int(ro.ext_opp[i]) if ext[i] else None))
                if ext[i]:
                    if ro.ext_opp[i] >= 0:
                        pool.record(int(ro.ext_opp[i]), final["outcome"])
                    ro.ext_opp[i] = pool.draw(rng)
        opp_cache.sync(set(ro.ext_opp[ext].tolist()))
    ro.obs = obs
    return episodes, illegal, ro.T * n


class OpponentCache:
    """Device copies of the pool snapshots the self-play envs currently play."""

    def __init__(self, pool, make_model, device):
        self.pool, self.make_model, self.device = pool, make_model, device
        self.models = {}

    def get(self, uid):
        m = self.models.get(uid)
        if m is None:
            m = self.models[uid] = self.make_model()
            m.load_state_dict(self.pool.state(uid))
            m.eval()
        return m

    def sync(self, uids):
        for uid in list(self.models):
            if uid not in uids:
                del self.models[uid]


def parse_reward(spec):
    """``--reward``: comma list of ``RewardConfig`` field=value (empty: the env default)."""
    from crsim.env import RewardConfig
    if not spec:
        return None
    kw = {}
    for part in spec.split(","):
        k, _, v = part.partition("=")
        kw[k.strip()] = float(v)
    return RewardConfig(**kw)


def train(args):
    os.makedirs(args.run, exist_ok=True)
    device = torch.device(args.device if args.device != "auto"
                          else ("cuda" if torch.cuda.is_available() else "cpu"))
    torch.manual_seed(args.seed)
    # The env workers own the cores; torch's default intra-op pool (one thread
    # per core) thrashes against them (measured 0.4 s vs 1.3 ms per CPU forward).
    torch.set_num_threads(args.torch_threads)
    rng = _seeded_rng(args.seed)
    n, T = args.workers * args.envs_per_worker, args.rollout
    opponents = parse_opponents(args.opponents, n)
    kwargs = env_kwargs_from(args)
    eval_kwargs = env_kwargs_from(args, train=False)
    venv = make_venv(n, kwargs, opponents, args.seed, not args.no_subprocess,
                     workers=args.workers, teacher=args.teacher or None)

    def make_model(noop_bias=0.0):
        return ActorCritic(venv.n_actions, venv.max_units, hidden=args.hidden,
                           noop_bias=noop_bias, head=args.head).to(device)

    model = make_model(noop_bias_for(args))
    demos = None
    if not args.resume:
        if getattr(args, "init", None):
            ck = torch.load(args.init, map_location=device, weights_only=False)
            if ck["config"].get("head", "flat") != args.head:
                raise SystemExit("--init %s has head %r, not --head %s"
                                 % (args.init, ck["config"].get("head", "flat"), args.head))
            load_state(model, ck["model"], ck["config"].get("vocab"))
        demos = warm_start(args, model, device)
    optim = torch.optim.Adam(model.parameters(), lr=args.lr, eps=1e-5)
    pool = OpponentPool(_cpu_state(model), args.pool_size, args.pfsp, args.latest_prob)
    start_update, global_step = 0, 0
    if args.resume:
        ck = torch.load(args.resume, map_location=device, weights_only=False)
        load_state(model, ck["model"], ck["config"].get("vocab"))
        optim.load_state_dict(ck["optim"])
        pool = OpponentPool.from_ckpt(ck["pool"], args.pool_size, args.pfsp, args.latest_prob)
        start_update, global_step = ck["update"], ck["global_step"]
        rng = _seeded_rng(ck["rng_seed"] + start_update)
        if args.bc_coef and os.path.exists(demo_path(args)):
            from crsim.rl import bc as _bc
            demos = _bc.Demos(_bc.load(demo_path(args))[0], device)
    opp_cache = OpponentCache(pool, make_model, device)
    with open(os.path.join(args.run, "args.json"), "w") as f:
        json.dump(vars(args) | {"opponent_layout": opponents, "device": str(device)}, f, indent=2)
    fields = list(METRIC_FIELDS)
    eval_opponents = parse_eval_opponents(args.eval_opponents)
    if args.eval_every:
        fields += ["eval_%s_%s" % (o, k) for o in eval_opponents for k in EVAL_KEYS]
    logger = Logger(args.run, fields, tensorboard=not args.no_tensorboard)

    F, C, A = venv.feat_size, venv.cards_size, venv.n_actions
    ro = Rollout(T, n, F, C, A, device)

    prof = {"env": 0.0, "inference": 0.0, "update": 0.0, "eval": 0.0}
    n_updates = max(1, args.total_steps // (n * T))
    ro.obs = venv.reset()
    episodes = []
    step0 = global_step
    t_start = time.perf_counter()
    learner_samples = 0
    snap_every = getattr(args, "snapshot_every_s", 0)
    next_snap = 0.0
    if snap_every:
        save_snapshot(args, model, start_update, global_step, 0.0)
        next_snap = snap_every
    try:
        for update in range(start_update, n_updates):
            new_eps, illegal_count, steps = collect_rollout(
                ro, venv, model, pool, opp_cache, args, device, rng, global_step, prof, opponents)
            episodes += new_eps
            global_step += steps

            t0 = time.perf_counter()
            with torch.no_grad():
                _, next_value = model(*to_tensors(ro.obs["feat"], ro.obs["cards"],
                                                  ro.obs["mask"], device))
                adv = torch.zeros((T, n), device=device)
                last = torch.zeros(n, device=device)
                for t in reversed(range(T)):
                    if t == T - 1:
                        nonterminal, nv = 1.0 - ro.next_done, next_value
                    else:
                        nonterminal, nv = 1.0 - ro.done[t + 1], ro.val[t + 1]
                    delta = ro.rew[t] + args.gamma * nv * nonterminal - ro.val[t]
                    last = delta + args.gamma * args.gae_lambda * nonterminal * last
                    adv[t] = last
                ret = adv + ro.val

            b = T * n
            bf, bc, bm = ro.feat.reshape(b, F), ro.cards.reshape(b, C), ro.mask.reshape(b, A)
            ba, blp, badv, bret = (ro.act.reshape(b), ro.logp.reshape(b), adv.reshape(b),
                                   ret.reshape(b))
            bt = ro.teacher.reshape(b)
            mb = max(1, b // args.minibatches)
            stats = []
            bc_w = bc_weight(args, global_step) if demos is not None else 0.0
            t_w = teacher_weight(args, global_step)
            for _ in range(args.epochs):
                perm = torch.randperm(b, device=device)
                for s in range(0, b, mb):
                    idx = perm[s:s + mb]
                    logits, v = model(bf[idx], bc[idx], bm[idx])
                    logp_all = torch.log_softmax(logits, -1)
                    newlogp = logp_all.gather(-1, ba[idx, None]).squeeze(-1)
                    probs = logp_all.exp()
                    entropy = -(probs * logp_all.masked_fill(bm[idx] == 0, 0.0)).sum(-1).mean()
                    ratio = (newlogp - blp[idx]).exp()
                    a = badv[idx]
                    a = (a - a.mean()) / (a.std() + 1e-8)
                    pg = torch.max(-a * ratio, -a * ratio.clamp(1 - args.clip, 1 + args.clip)).mean()
                    v_loss = 0.5 * ((v - bret[idx]) ** 2).mean()
                    if update < args.vf_warmup:
                        pg = pg * 0.0   # fit the value to the warm-started policy first
                    loss = pg + args.vf_coef * v_loss - args.ent_coef * entropy
                    if bc_w > 0:
                        bc_l, _ = _bc_loss(model, demos.sample(mb), vf_coef=0.0)
                        loss = loss + bc_w * bc_l
                    lab = bt[idx]
                    has = lab >= 0
                    t_nll = t_acc = float("nan")
                    if has.any():
                        nll = -logp_all[has].gather(-1, lab[has, None]).squeeze(-1).mean()
                        if t_w > 0:
                            loss = loss + t_w * nll
                        t_nll = nll.item()
                        t_acc = (logits[has].argmax(-1) == lab[has]).float().mean().item()
                    optim.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(model.parameters(), args.max_grad_norm)
                    optim.step()
                    with torch.no_grad():
                        kl = ((ratio - 1) - (newlogp - blp[idx])).mean()
                    stats.append((pg.item(), v_loss.item(), entropy.item(), kl.item(), t_nll, t_acc))
            if device.type == "cuda":
                torch.cuda.synchronize()
            prof["update"] += time.perf_counter() - t0
            learner_samples += args.epochs * b

            u = update + 1
            if u % args.pool_every == 0:
                pool.add(_cpu_state(model))
            wall = time.perf_counter() - t_start
            recent = episodes[-100:]
            st = np.nanmean(np.array(stats, dtype=float), axis=0)
            played = (ro.act != 0).float().mean().item()
            row = {"update": u, "global_step": global_step, "wall_s": round(wall, 2),
                   "sps": round((global_step - step0) / max(wall, 1e-9), 1),
                   "pg_loss": st[0], "v_loss": st[1], "entropy": st[2], "approx_kl": st[3],
                   "episodes": len(episodes), "opp_id": "pfsp", "pool": len(pool.entries),
                   "ep_return": float(np.mean([e["episode_return"] for e in recent])) if recent else "",
                   "ep_length": float(np.mean([e["length"] for e in recent])) if recent else "",
                   "ep_win": float(np.mean([e["outcome"] == 1 for e in recent])) if recent else "",
                   "illegal": illegal_count, "bc_coef": bc_w, "teacher_coef": t_w,
                   "teacher_nll": st[4], "teacher_acc": st[5],
                   "shaping": ro.shaping.mean().item(), "play_frac": played,
                   "shape_elixir": shape_elixir_weight(args, global_step)}
            if args.eval_every and u % args.eval_every == 0:
                te = time.perf_counter()
                for opp in eval_opponents:
                    ev = evaluate(model, opp, args.eval_episodes, eval_kwargs, args.seed + 7919 * u,
                                  device, subprocess=not args.no_subprocess)
                    for k, v in ev.items():
                        row["eval_%s_%s" % (opp, k)] = v
                prof["eval"] += time.perf_counter() - te
            logger.log(row)
            if not args.quiet:
                print(" ".join("%s=%s" % (k, ("%.4g" % v) if isinstance(v, float) else v)
                               for k, v in row.items()), flush=True)
            out_of_time = args.time_limit and time.perf_counter() - t_start > args.time_limit
            if u % args.ckpt_every == 0 or u == n_updates or out_of_time:
                save_checkpoint(args, model, optim, pool.to_ckpt(), u, global_step)
                with open(os.path.join(args.run, "pool.json"), "w") as f:
                    json.dump(pool.win_rates(), f)
            if snap_every and (wall >= next_snap or out_of_time or u == n_updates):
                save_snapshot(args, model, u, global_step, wall)
                while next_snap <= wall:
                    next_snap += snap_every
            if out_of_time:
                break
    finally:
        venv.close()
        logger.close()
    wall = time.perf_counter() - t_start
    profile = {k: round(v, 3) for k, v in prof.items()}
    steps = global_step - step0
    profile.update({"wall_s": round(wall, 3), "global_step": global_step,
                    "steps_per_s": round(steps / wall, 1) if wall else 0.0,
                    "train_steps_per_s_excl_eval": round(steps / max(wall - prof["eval"], 1e-9), 1),
                    "workers": args.workers, "envs": n, "device": str(device),
                    # PPO learner throughput: (sample x epoch) gradient passes per
                    # second of update time (forward + backward + Adam).
                    "learner_samples_per_s": round(learner_samples / max(prof["update"], 1e-9), 1),
                    "inference_ms_per_vec_step": round(
                        1000 * prof["inference"] / max(steps // max(n, 1), 1), 3)})
    with open(os.path.join(args.run, "profile.json"), "w") as f:
        json.dump(profile, f, indent=2)
    return profile


def noop_bias_for(args):
    """``--noop-bias``, defaulting per head: the flat head needs ~log(#plays) = 7 to
    wait at all; the factored head's no-op is one of five slot options."""
    if args.noop_bias is not None:
        return args.noop_bias
    return 7.0 if args.head == "flat" else 2.0


def demo_path(args):
    return args.bc_demos or os.path.join(args.run, "demos.npz")


def bc_weight(args, global_step):
    """The behaviour-cloning term's weight: ``--bc-coef`` decayed linearly to 0 over
    ``--bc-decay-steps`` env steps (0 = constant)."""
    if not args.bc_coef:
        return 0.0
    if not args.bc_decay_steps:
        return float(args.bc_coef)
    return float(args.bc_coef) * max(0.0, 1.0 - global_step / args.bc_decay_steps)


def _bc_loss(model, batch, vf_coef=0.0):
    from crsim.rl.bc import bc_loss
    return bc_loss(model, batch, vf_coef)


def warm_start(args, model, device):
    """``--bc-games``: collect (or reuse) teacher demos, pretrain ``model`` on them
    and save ``<run>/bc.pt``; the demos for ``--bc-coef`` (or None)."""
    if not args.bc_games and not args.bc_demos:
        return None
    from crsim.rl import bc as _bc
    path = demo_path(args)
    if os.path.exists(path):
        data, meta = _bc.load(path)
        print("bc: reusing %s (%s rows)" % (path, meta.get("rows")), flush=True)
    else:
        kwargs = env_kwargs_from(args, train=False)
        kwargs.pop("agent_team", None)
        data, meta = _bc.collect(args.bc_teachers.split(","), args.bc_opponents.split(","),
                                 args.bc_games, kwargs, seed=args.seed + 104729,
                                 jobs=args.workers, gamma=args.gamma)
        _bc.save(path, data, meta)
        print("bc: collected %s" % json.dumps(meta), flush=True)
    if int(data["n_actions"]) != model.n_actions:
        raise SystemExit("demos %s have %d actions, the env %d" % (path, int(data["n_actions"]),
                                                                  model.n_actions))
    hist = []
    if args.bc_epochs:
        hist = _bc.train_bc(model, data, device, epochs=args.bc_epochs, lr=args.bc_lr,
                            seed=args.seed)
    save_weights(os.path.join(args.run, "bc.pt"), model,
                 {"bc_history": hist, "demos": path, "demo_meta": meta})
    with open(os.path.join(args.run, "bc_history.json"), "w") as f:
        json.dump({"history": hist, "demo_meta": meta}, f, indent=2)
    return _bc.Demos(data, device) if args.bc_coef else None


def save_weights(path, model, extra=None):
    """Weights + config (``load_policy`` reads it; ``--init`` starts from it)."""
    ck = {"model": _cpu_state(model), "config": model.config, "update": 0, "global_step": 0,
          **(extra or {})}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    torch.save(ck, path + ".tmp")
    os.replace(path + ".tmp", path)
    return path


def save_checkpoint(args, model, optim, pool, update, global_step):
    ck = {"model": model.state_dict(), "optim": optim.state_dict(), "pool": pool,
          "update": update, "global_step": global_step, "config": model.config,
          "rng_seed": args.seed, "args": vars(args)}
    tmp = os.path.join(args.run, "ckpt_latest.pt.tmp")
    torch.save(ck, tmp)
    os.replace(tmp, os.path.join(args.run, "ckpt_latest.pt"))


def save_snapshot(args, model, update, global_step, wall):
    """A weights-only snapshot ``snap_u<update>.pt`` (about 3 MB) for offline evaluation."""
    ck = {"model": _cpu_state(model), "config": model.config, "update": update,
          "global_step": global_step, "wall_s": round(wall, 1), "args": vars(args)}
    path = os.path.join(args.run, "snap_u%06d.pt" % update)
    torch.save(ck, path + ".tmp")
    os.replace(path + ".tmp", path)
    return path


def load_policy(path, device="cpu"):
    """The trained ``ActorCritic`` of a checkpoint, in eval mode."""
    ck = torch.load(path, map_location=device, weights_only=False)
    config = dict(ck["config"])
    saved_vocab = config.pop("vocab", None)
    model = ActorCritic(**config).to(device)
    load_state(model, ck["model"], saved_vocab)
    return model.eval()


def parse_eval_opponents(spec):
    names = [s.strip() for s in (spec or "").split(",") if s.strip()] or list(EVAL_OPPONENTS)
    for name in names:
        if name == "external" or not valid_opponent(name):
            raise SystemExit("unknown eval opponent %r (choose from %s)" % (name, OPPONENTS))
    return names


def build_parser():
    ap = argparse.ArgumentParser(description="Self-play PPO baseline over crsim.env")
    ap.add_argument("--run", default="runs/ppo")
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument("--opponents", default="",
                    help='e.g. "external:10,bots:2,random:2"; bot names: %s, "bots" draws one '
                         'per episode, "bots:defender+chip" from a subset' % (", ".join(OPPONENTS),))
    ap.add_argument("--rollout", type=int, default=128, help="steps per env per update")
    ap.add_argument("--total-steps", type=int, default=1_000_000)
    ap.add_argument("--frame-skip", type=int, default=5)
    ap.add_argument("--max-ticks", type=int, default=7200)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--lr", type=float, default=2.5e-4)
    ap.add_argument("--gamma", type=float, default=0.995)
    ap.add_argument("--gae-lambda", type=float, default=0.95)
    ap.add_argument("--clip", type=float, default=0.2)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--minibatches", type=int, default=4)
    ap.add_argument("--ent-coef", type=float, default=0.01)
    ap.add_argument("--vf-coef", type=float, default=0.5)
    ap.add_argument("--max-grad-norm", type=float, default=0.5)
    ap.add_argument("--pool-every", type=int, default=10)
    ap.add_argument("--pool-size", type=int, default=20)
    ap.add_argument("--latest-prob", type=float, default=0.5)
    ap.add_argument("--eval-every", type=int, default=50)
    ap.add_argument("--eval-episodes", type=int, default=8)
    ap.add_argument("--eval-opponents", default=",".join(EVAL_OPPONENTS),
                    help="comma list of worker-side opponents to evaluate against")
    ap.add_argument("--ckpt-every", type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--torch-threads", type=int, default=1)
    ap.add_argument("--noop-bias", type=float, default=None,
                    help="initial logit of the no-op [flat head 7 (about log of the legal-play "
                         "count), factored head 2]")
    ap.add_argument("--head", default="factored", choices=HEADS,
                    help="policy head: factored (no-op/card, then tile given card; default) or "
                         "flat (one logit per card x tile, the pilot's baseline)")
    ap.add_argument("--init", default=None,
                    help="start from these weights (a snapshot, bc.pt or checkpoint; same head)")
    ap.add_argument("--bc-games", type=int, default=0,
                    help="behaviour-cloning warm start: teacher games to collect (0 = off)")
    ap.add_argument("--bc-demos", default="",
                    help="demo file to reuse or write [<run>/demos.npz]")
    ap.add_argument("--bc-teachers", default="mixed",
                    help="comma list of teacher bots (cycle or crsim.rl.bots names), one per game "
                         "in turn")
    ap.add_argument("--bc-opponents", default="cycle,random,beatdown,mixed,defender,chip",
                    help="comma list of the teachers' opponents, cycled per game")
    ap.add_argument("--bc-epochs", type=int, default=8)
    ap.add_argument("--bc-lr", type=float, default=1e-3)
    ap.add_argument("--bc-coef", type=float, default=0.0,
                    help="weight of a behaviour-cloning loss on the demos during PPO")
    ap.add_argument("--bc-decay-steps", type=int, default=0,
                    help="decay --bc-coef linearly to 0 over this many env steps (0 = constant)")
    ap.add_argument("--teacher", default="",
                    help="a scripted teacher (bot name, or expert:<name>) labelling the learner's "
                         "own states every step, for --teacher-coef")
    ap.add_argument("--teacher-coef", type=float, default=0.0,
                    help="weight of the on-policy teacher term (NLL of the teacher's action = KL "
                         "from the deterministic teacher)")
    ap.add_argument("--teacher-decay-steps", type=int, default=0,
                    help="decay --teacher-coef linearly to 0 over this many env steps")
    ap.add_argument("--reward", default="",
                    help="env reward terms, e.g. 'win=1,loss=-1,crown=0,tower_damage=0' "
                         "(crsim.env.RewardConfig fields; empty = its defaults)")
    ap.add_argument("--shape-towers", type=float, default=0.0,
                    help="potential-based shaping: weight of (own - enemy) crown-tower HP fractions")
    ap.add_argument("--shape-elixir", type=float, default=0.0,
                    help="potential-based shaping: weight of (own - estimated opponent elixir)/10")
    ap.add_argument("--shape-elixir-decay-steps", type=int, default=0,
                    help="anneal --shape-elixir linearly to 0 over this many env steps")
    ap.add_argument("--pfsp", type=float, default=0.0,
                    help="prioritised fictitious self-play power: pool snapshot weight "
                         "(1 - learner win rate)^p; 0 = uniform")
    ap.add_argument("--vf-warmup", type=int, default=0,
                    help="updates at the start that train only the value (no policy gradient)")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--resume", default=None)
    ap.add_argument("--time-limit", type=float, default=0,
                    help="stop (and checkpoint) after the update that crosses this many seconds")
    ap.add_argument("--envs-per-worker", type=int, default=1)
    ap.add_argument("--deck-pair", default="",
                    help="fixed deck pair: a preset (%s) or 'card,...;card,...'; "
                         "default the env's Hog 2.8 mirror" % ", ".join(DECK_PRESETS))
    ap.add_argument("--level", type=int, default=0,
                    help="card and king tower level of both sides (0 = engine default, 11)")
    ap.add_argument("--snapshot-every-s", type=float, default=0,
                    help="also write a weights-only snap_u<update>.pt every this many "
                         "wall-clock seconds (and at start and end), for crsim.rl.evaluate")
    ap.add_argument("--obs-noise", default="off",
                    help='vision-error augmentation of the training obs: off (default), '
                         'measured, or a JSON dict of crsim.rl.noise.VisionNoise fields '
                         '(add "profile": "measured" to override the measured profile)')
    ap.add_argument("--decks", default="fixed", choices=DECK_MODES,
                    help="per-episode decks (crsim.rl.decks): fixed (2.8 Hog Cycle mirror), "
                         "meta (the 30 META_DECKS with their evolutions), random (random "
                         "legal decks with 0-2 evolutions) or mixed")
    ap.add_argument("--opponent-decks", default="", choices=("",) + DECK_MODES,
                    help="the opponent's deck mode (default: --decks); always an independent draw")
    ap.add_argument("--opponent-weighting", default="", choices=("", "uniform", "hog_counters"),
                    help="the opponent's meta-deck draw: uniform (default) or hog_counters "
                         "(decks with buildings, Mini P.E.K.K.A., swarms, Witch/Wizard first)")
    ap.add_argument("--meta-prob", type=float, default=0.5,
                    help="mixed decks: the chance a side draws a meta deck")
    ap.add_argument("--levels", default="fixed", choices=LEVEL_MODES,
                    help="tournament (all 11), ladder (sampled king/card levels) or fixed")
    ap.add_argument("--tower-troops", default="fixed",
                    help="fixed, princess, random, or a comma list of tower-troop selections")
    ap.add_argument("--no-evolutions", action="store_true",
                    help="sampled decks carry no evolution slots")
    ap.add_argument("--no-subprocess", action="store_true")
    ap.add_argument("--no-tensorboard", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    profile = train(args)
    print("profile:", json.dumps(profile))
    return profile


if __name__ == "__main__":
    main()
