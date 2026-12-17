"""Throughput of the vectorised env (no model): env steps/s at N workers.

    cd src
    python -m crsim.rl.bench --workers 1 4 8 14 --steps 300 --json bench.json

Each worker plays random-vs-``--opponent`` with uniformly random legal learner
actions chosen in the parent (the parent's per-step work is what a policy's
forward pass replaces). Reported per N:

- ``steps_per_s``: total env steps (all workers) per wall second, after a
  warm-up step (process spawn and imports excluded);
- ``per_worker``: ``steps_per_s / N``;
- ``env_busy``: the mean share of wall time a worker spent inside ``env.step``
  / ``reset`` (the rest is IPC, the parent and waiting on the slowest worker);
- ``parent_share``: the share of wall time the parent spent choosing actions;
- ``env_cpu_ratio``: CPU time / wall time inside the env calls. Below 1 the
  worker was descheduled mid-step (other processes on the cores);
- ``cpu_ms_per_step``: CPU milliseconds per env step, the load-independent cost
  (an idle core does ``1000 / cpu_ms_per_step`` steps/s).
"""

import argparse
import json
import os
import time

import numpy as np

from crsim.rl.vec_env import SubprocVecEnv, SyncVecEnv, masked_random_actions
from crsim.seeding import rng as _seeded_rng


def measure(n, steps, frame_skip=5, opponent="random", seed=0, subprocess=True, envs_per_worker=1):
    kwargs = {"frame_skip": frame_skip, "agent_team": "random"}
    rng = _seeded_rng(seed)
    n_envs = n * envs_per_worker
    if subprocess:
        venv = SubprocVecEnv(n_envs, env_kwargs=kwargs, opponents=opponent, seed=seed, workers=n)
    else:
        venv = SyncVecEnv(n_envs, env_kwargs=kwargs, opponents=opponent, seed=seed)
    with venv:
        obs = venv.reset()
        obs, *_ = venv.step(masked_random_actions(obs["mask"], rng))  # warm-up
        before = venv.stats()
        episodes = 0
        parent = 0.0
        t0 = time.perf_counter()
        for _ in range(steps):
            tp = time.perf_counter()
            actions = masked_random_actions(obs["mask"], rng)
            parent += time.perf_counter() - tp
            obs, _, _, _, info = venv.step(actions)
            episodes += sum(f is not None for f in info["final"])
        wall = time.perf_counter() - t0
        after = venv.stats()
    busy = [(a["env_time"] - b["env_time"]) / wall for a, b in zip(after, before)]
    env_wall = sum(a["env_time"] - b["env_time"] for a, b in zip(after, before))
    env_cpu = sum(a["env_cpu"] - b["env_cpu"] for a, b in zip(after, before))
    total = n_envs * steps
    return {"workers": n, "envs": n_envs, "steps": total, "wall_s": round(wall, 3),
            "steps_per_s": round(total / wall, 1), "per_worker": round(total / wall / n, 1),
            "ticks_per_s": round(total * frame_skip / wall, 1),
            "env_busy": round(float(np.mean(busy)), 3),
            "parent_share": round(parent / wall, 3),
            "env_cpu_ratio": round(env_cpu / max(env_wall, 1e-9), 3),
            "cpu_ms_per_step": round(1000 * env_cpu / total, 2), "episodes_finished": episodes,
            "frame_skip": frame_skip, "subprocess": subprocess}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 4, 8, 14])
    ap.add_argument("--steps", type=int, default=300, help="vector steps per measurement")
    ap.add_argument("--frame-skip", type=int, default=5)
    ap.add_argument("--opponent", default="random")
    ap.add_argument("--envs-per-worker", type=int, default=1)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    rows = []
    print("cpu_count=%s" % os.cpu_count())
    for n in args.workers:
        row = measure(n, args.steps, args.frame_skip, args.opponent, args.seed,
                      envs_per_worker=args.envs_per_worker)
        rows.append(row)
        print("N=%-3d envs=%-3d steps/s=%8.1f  per-worker=%6.1f  ticks/s=%8.1f  env_busy=%.2f  parent=%.2f  cpu/wall=%.2f  cpu_ms/step=%.1f  (%d steps, %.1fs)"
              % (n, row["envs"], row["steps_per_s"], row["per_worker"], row["ticks_per_s"], row["env_busy"],
                 row["parent_share"], row["env_cpu_ratio"], row["cpu_ms_per_step"], row["steps"], row["wall_s"]))
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w") as f:
            json.dump(rows, f, indent=2)
    return rows


if __name__ == "__main__":
    main()
