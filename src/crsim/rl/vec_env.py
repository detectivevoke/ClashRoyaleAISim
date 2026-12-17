"""Vectorised ``CrsimEnv``: N envs stepped as one batch.

``SubprocVecEnv`` runs the envs over worker processes (``multiprocessing``
spawn, a ``Pipe`` per worker, one or more envs per worker); ``SyncVecEnv`` runs the same code in-process (tests,
debugging, N=1). Both return identical arrays for the same seeds.

Per env, ``opponents[i]`` is one of:

- ``"random"`` / ``"cycle"`` / ``"noop"``: the env's own policy, run in the worker;
- a rule bot of ``crsim.rl.bots`` (``"defender"``, ``"beatdown"``, ``"chip"``,
  ``"mixed"``) or ``"bots"`` / ``"bots:defender+chip"`` (one ladder bot drawn per
  episode), also run in the worker;
- ``"external"``: the caller picks the opponent's action. Each step returns the
  opponent's packed observation (``opp_*``); the next ``step`` takes the
  opponent action beside the learner's. This is how self-play batches the
  frozen opponents' forward pass on the GPU next to the learner's.

Seeding: env ``i`` is reset once with ``SeedSequence(seed).spawn(n)[i]`` and then
auto-resets from its own generator, so a run is a pure function of ``seed``, the
opponent specs and the actions (``test_rl.VecEnvDeterminismTest``).

``env_kwargs["obs_noise"]`` (``"off"`` default, ``"measured"``, a dict or a
``crsim.rl.noise.VisionNoise``) wraps each env in ``VisionNoiseWrapper``: the
learner's observation gets the vision pipeline's measured errors.

``env_kwargs["sampler"]`` (a ``crsim.rl.decks.EpisodeSampler`` or its spec)
draws each episode's decks, evolution slots, levels and tower troops; an
episode's ``final`` names the two decks (``deck_names``, learner's first).

Every array is packed by ``crsim.rl.obs.pack``: ``feat``/``cards``/``mask``.

``teacher`` (a bot name, e.g. ``"mixed"`` or a ``crsim.rl.experts`` name): every
env also runs that scripted player on the *learner's* observation and returns
its action as ``obs["teacher"]`` (-1 without a teacher). PPO's teacher term
(``--teacher-coef``) is the negative log-likelihood of that label under the
policy on the states the policy itself visits (on-policy distillation, DAgger
style): for a deterministic teacher it is the KL from the teacher's
distribution to the policy's. The teacher reads the same observation, mask and
context as the learner, so its labels use no hidden state.
"""

import multiprocessing as mp
import time

import numpy as np

from crsim import env as _env
from crsim.rl import bots as _bots
from crsim.rl import noise as _noise
from crsim.rl import obs as _obs
from crsim.seeding import spawn_seeds as _spawn_seeds

OPPONENTS = ("random", "cycle", "noop", "external") + _bots.BOT_NAMES + ("bots",)


def valid_opponent(name):
    """Whether ``name`` is an opponent spec (``OPPONENTS`` or a ``bots:a+b`` mix)."""
    return name in OPPONENTS or _bots.is_bot_spec(name)


class ExternalOpponent(_env.Policy):
    """An opponent whose action is set from outside before each ``env.step``."""

    def __init__(self):
        self.action = 0

    def act(self, obs, mask, ctx):
        action, self.action = self.action, 0
        return action


def _seeds(seed, n):
    return _spawn_seeds(seed, n)


class _Slot:
    """One env plus the bookkeeping both vec envs share."""

    def __init__(self, env_kwargs, opponent, seed, teacher=None):
        if not valid_opponent(opponent):
            raise ValueError("opponent must be one of %s, got %r" % (OPPONENTS, opponent))
        self.external = opponent == "external"
        self.ext = ExternalOpponent() if self.external else None
        kwargs = dict(env_kwargs)
        noise = kwargs.pop("obs_noise", None)
        if self.external:
            kwargs["opponent"] = self.ext
        elif _bots.is_bot_spec(opponent):
            kwargs["opponent"] = _bots.make_bot(opponent)
        else:
            kwargs["opponent"] = opponent
        kwargs["flat_obs"] = False
        # Vision-error augmentation of the learner's obs (crsim.rl.noise); off by default.
        self.env = _noise.wrap(_env.CrsimEnv(**kwargs), noise)
        self.seed = seed
        self.first = True
        self.length = 0
        self.env_time = 0.0
        self.env_cpu = 0.0
        self.steps = 0
        self.zero_opp = None
        self.teacher = make_teacher(teacher) if teacher else None
        self.last_obs = None

    def _opp(self):
        env = self.env
        if not self.external:
            if self.zero_opp is None:
                self.zero_opp = (np.zeros(_obs.feat_size(env.max_units), np.float32),
                                 np.zeros(_obs.cards_size(env.max_units), np.int64),
                                 np.zeros(env.n_actions, np.int8))
            return self.zero_opp
        them = 1 - env.agent_team
        return _obs.pack(env._encode(env.bridge.snapshot(), them))

    def stats(self):
        return {"env_time": self.env_time, "env_cpu": self.env_cpu, "steps": self.steps}

    def _label(self, obs):
        """The teacher's action on the learner's observation (-1 without a teacher)."""
        if self.teacher is None:
            return np.int64(-1)
        env = self.env
        inner = getattr(env, "env", env)       # under VisionNoiseWrapper: the true obs's env
        ctx = inner._contexts[inner.agent_team]
        return np.int64(self.teacher.act(obs, obs["action_mask"], ctx))

    def reset(self):
        t0, c0 = time.perf_counter(), time.thread_time()
        obs, info = self.env.reset(seed=self.seed if self.first else None)
        self.first = False
        self.length = 0
        if self.teacher is not None:
            self.teacher.reset(int(getattr(self.env, "_episode_seed", 0) or 0) + 7)
        out = _obs.pack(obs) + self._opp() + (self._label(obs),)
        self.env_time += time.perf_counter() - t0
        self.env_cpu += time.thread_time() - c0
        return out

    def step(self, action, opp_action=0):
        t0, c0 = time.perf_counter(), time.thread_time()
        if self.external:
            self.ext.action = int(opp_action)
        obs, reward, terminated, truncated, info = self.env.step(int(action))
        self.length += 1
        self.steps += 1
        done = terminated or truncated
        final = None
        if done:
            final = {"outcome": info["outcome"], "crowns": info["crowns"],
                     "episode_return": info["episode_return"], "length": self.length,
                     "agent_team": info["agent_team"], "truncated": bool(truncated),
                     "tick": info["tick"], "deck_names": info.get("deck_names")}
            obs, _ = self.env.reset()
            self.length = 0
            if self.teacher is not None:
                self.teacher.reset(int(getattr(self.env, "_episode_seed", 0) or 0) + 7)
        out = _obs.pack(obs) + self._opp() + (self._label(obs),)
        self.env_time += time.perf_counter() - t0
        self.env_cpu += time.thread_time() - c0
        return out, float(reward), bool(terminated), bool(truncated), bool(info["illegal_action"]), final


def make_teacher(name):
    """A teacher policy by name: a ``crsim.rl.bots`` name (or cycle), or
    ``expert:<name>`` for ``crsim.rl.experts.make_expert`` when that package exists."""
    if name.startswith("expert:"):
        from crsim.rl.experts import hog28 as _hog28
        return _hog28.make_expert(name.partition(":")[2] or "cheap")
    return _bots.make_bot(name)


class _SharedObs:
    """The six packed arrays of all ``n`` envs in shared memory (``RawArray``).

    A worker writes its envs' rows and sends only the small per-env results
    through its pipe; the parent copies the arrays out after the gather. This
    replaces pickling ~12 KB of arrays per env per step on both sides with one
    ``memcpy`` per array; the arrays the parent returns are identical.
    """

    def __init__(self, ctx, n, feat_size, cards_size, n_actions):
        self.n = n
        self.specs = [(np.dtype(dt).str, width) for dt, width in
                      ((np.float32, feat_size), (np.int64, cards_size), (np.int8, n_actions))] * 2
        self.raw = [ctx.RawArray("b", n * width * np.dtype(dt).itemsize)
                    for dt, width in self.specs]
        self._attach()

    def _attach(self):
        self.arrays = [np.frombuffer(raw, dtype=dt).reshape(self.n, width)
                       for raw, (dt, width) in zip(self.raw, self.specs)]

    def __getstate__(self):   # pickled only as a spawn argument
        return {"n": self.n, "specs": self.specs, "raw": self.raw}

    def __setstate__(self, state):
        self.__dict__.update(state)
        self._attach()

    def write(self, row, out, opp=True):
        """Env ``row``'s ``_Slot`` output; ``opp=False`` leaves its (all-zero) opp rows."""
        arrays = self.arrays
        for k in range(6 if opp else 3):
            arrays[k][row] = out[k]

    def read(self):
        return {k: a.copy() for k, a in zip(_STACK_KEYS, self.arrays)}


_STACK_KEYS = ("feat", "cards", "mask", "opp_feat", "opp_cards", "opp_mask")


def _worker(remote, parent_remote, env_kwargs, specs, shared=None, offset=0, teacher=None):
    """Hosts ``len(specs)`` envs, stepped one after the other on each command.

    With ``shared`` (a ``_SharedObs``) the observations go into its rows
    ``offset + i`` and each reply carries the teacher label (``_Slot`` output's
    last item) in place of the arrays, then the rest of ``_Slot.step``.
    """
    parent_remote.close()
    slots = [_Slot(env_kwargs, opponent, seed, teacher) for opponent, seed in specs]

    def put(i, slot, out):
        shared.write(offset + i, out, opp=slot.external)
        return out[6]

    try:
        while True:
            cmd, data = remote.recv()
            if cmd == "step":
                if shared is None:
                    remote.send([s.step(a, o) for s, (a, o) in zip(slots, data)])
                    continue
                replies = []
                for i, (s, (a, o)) in enumerate(zip(slots, data)):
                    out, *rest = s.step(a, o)
                    replies.append((put(i, s, out), *rest))
                remote.send(replies)
            elif cmd == "reset":
                if shared is None:
                    remote.send([s.reset() for s in slots])
                    continue
                remote.send([put(i, s, s.reset()) for i, s in enumerate(slots)])
            elif cmd == "stats":
                remote.send([s.stats() for s in slots])
            elif cmd == "close":
                remote.close()
                break
            else:
                raise ValueError(cmd)
    except (KeyboardInterrupt, EOFError, BrokenPipeError):
        pass


class _VecBase:
    def __init__(self, n, env_kwargs, opponents, seed, teacher=None):
        self.teacher = teacher
        if isinstance(opponents, str):
            opponents = [opponents] * n
        if len(opponents) != n:
            raise ValueError("need one opponent spec per env")
        self.n = n
        self.env_kwargs = dict(env_kwargs or {})
        self.opponents = list(opponents)
        self.external = np.array([o == "external" for o in self.opponents])
        self.seeds = _seeds(seed, n)
        probe = _env.CrsimEnv(**{k: v for k, v in self.env_kwargs.items()
                                 if k not in ("opponent", "obs_noise")})
        if teacher:
            make_teacher(teacher)   # fail here, not in a worker
        self.n_actions = probe.n_actions
        self.n_tiles = probe.n_tiles
        self.max_units = probe.max_units
        self.feat_size = _obs.feat_size(self.max_units)
        self.cards_size = _obs.cards_size(self.max_units)

    @staticmethod
    def _stack(outs):
        return {k: np.stack([o[i] for o in outs])
                for i, k in enumerate(_STACK_KEYS + ("teacher",))}

    def _collect(self, results, obs=None):
        if obs is None:
            obs = self._stack([r[0] for r in results])
        else:   # shared memory: the replies carry the teacher labels
            obs["teacher"] = np.array([r[0] for r in results], dtype=np.int64)
        rewards = np.array([r[1] for r in results], dtype=np.float32)
        terminated = np.array([r[2] for r in results])
        truncated = np.array([r[3] for r in results])
        illegal = np.array([r[4] for r in results])
        finals = [r[5] for r in results]
        return obs, rewards, terminated, truncated, {"illegal": illegal, "final": finals}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class SyncVecEnv(_VecBase):
    """All envs in this process (reference implementation of the protocol)."""

    def __init__(self, n, env_kwargs=None, opponents="random", seed=0, teacher=None):
        super().__init__(n, env_kwargs, opponents, seed, teacher)
        self.slots = [_Slot(self.env_kwargs, o, s, teacher)
                      for o, s in zip(self.opponents, self.seeds)]

    def reset(self):
        return self._stack([s.reset() for s in self.slots])

    def step(self, actions, opp_actions=None):
        if opp_actions is None:
            opp_actions = np.zeros(self.n, dtype=np.int64)
        return self._collect([s.step(a, o) for s, a, o in zip(self.slots, actions, opp_actions)])

    def stats(self):
        return [s.stats() for s in self.slots]

    def close(self):
        self.slots = []


class SubprocVecEnv(_VecBase):
    """``n`` envs over ``workers`` processes (default one env per process).

    ``step`` sends to every worker, then gathers; a worker steps its envs one
    after the other. More envs than workers widens the policy's batch and
    halves the processes the OS schedules, at the same seeds and results.
    """

    def __init__(self, n, env_kwargs=None, opponents="random", seed=0, workers=None,
                 start_method="spawn", shared_memory=True, teacher=None):
        super().__init__(n, env_kwargs, opponents, seed, teacher)
        workers = n if workers is None else max(1, min(int(workers), n))
        # Contiguous env ranges per worker, so the gathered order is env order.
        bounds = np.linspace(0, n, workers + 1).astype(int)
        self.ranges = [(int(lo), int(hi)) for lo, hi in zip(bounds[:-1], bounds[1:])]
        ctx = mp.get_context(start_method)
        # Observations travel through shared memory (_SharedObs) unless disabled.
        self.shared = (_SharedObs(ctx, n, self.feat_size, self.cards_size, self.n_actions)
                       if shared_memory else None)
        self.remotes, work_remotes = zip(*[ctx.Pipe() for _ in range(workers)])
        self.procs = []
        for remote, work, (lo, hi) in zip(self.remotes, work_remotes, self.ranges):
            specs = list(zip(self.opponents[lo:hi], self.seeds[lo:hi]))
            p = ctx.Process(target=_worker, args=(work, remote, self.env_kwargs, specs,
                                                  self.shared, lo, teacher),
                            daemon=True)
            p.start()
            self.procs.append(p)
            work.close()
        self.closed = False

    def _gather(self):
        out = []
        for r in self.remotes:
            out += r.recv()
        return out

    def reset(self):
        for r in self.remotes:
            r.send(("reset", None))
        if self.shared is not None:
            labels = []
            for r in self.remotes:
                labels += r.recv()
            obs = self.shared.read()
            obs["teacher"] = np.array(labels, dtype=np.int64)
            return obs
        return self._stack(self._gather())

    def step(self, actions, opp_actions=None):
        if opp_actions is None:
            opp_actions = np.zeros(self.n, dtype=np.int64)
        for r, (lo, hi) in zip(self.remotes, self.ranges):
            r.send(("step", [(int(a), int(o)) for a, o in zip(actions[lo:hi], opp_actions[lo:hi])]))
        results = self._gather()
        return self._collect(results, None if self.shared is None else self.shared.read())

    def stats(self):
        for r in self.remotes:
            r.send(("stats", None))
        return self._gather()

    def close(self):
        if getattr(self, "closed", True):
            return
        for r in self.remotes:
            try:
                r.send(("close", None))
            except (BrokenPipeError, OSError):
                pass
        for p in self.procs:
            p.join(timeout=5)
            if p.is_alive():
                p.terminate()
        self.closed = True


def make_vec_env(n, env_kwargs=None, opponents="random", seed=0, subprocess=True, workers=None,
                 teacher=None):
    if subprocess and n > 1:
        return SubprocVecEnv(n, env_kwargs=env_kwargs, opponents=opponents, seed=seed,
                             workers=workers, teacher=teacher)
    return SyncVecEnv(n, env_kwargs=env_kwargs, opponents=opponents, seed=seed, teacher=teacher)


def masked_random_actions(mask, rng):
    """One uniformly random legal action per row of a ``(n, n_actions)`` mask."""
    out = np.zeros(mask.shape[0], dtype=np.int64)
    for i, row in enumerate(mask):
        legal = np.flatnonzero(row)
        out[i] = legal[rng.integers(legal.size)]
    return out
