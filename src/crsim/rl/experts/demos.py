"""Demonstrations for behaviour cloning: the 2.8 Hog expert's (obs, mask, action).

    from crsim.rl.experts.demos import collect_demos
    d = collect_demos(n_games=50, seed=0, mode="cheap")
    # d["feat"], d["cards"], d["mask"]: crsim.rl.obs.pack of each env observation
    # d["action"]: the flat Discrete action (0 no-op, 1 + slot * n_tiles + tile)
    # d["slot"], d["tile"]: the same action factored (-1, -1 for the no-op), so a
    #   card-then-tile head trains from the same arrays; d["slot_mask"] (N, 4) is
    #   the card head's mask (a slot with any legal tile).

or from the shell (writes one ``.npz``):

    PYTHONPATH=src python -m crsim.rl.experts.demos --games 200 --jobs 4 --out demos.npz

Game ``i`` uses seed ``seed + i`` and opponent ``opponents[i % len(opponents)]``.
The expert drives the env's learner seat exactly as a PPO policy would (same
env, frame skip, observation and mask), so every sample is a state the learner
can meet and an action its head can express. The expert's deck is dealt to its
side and a ``cb_*`` counter bot gets its own deck (as in ``bots.play_match``);
the ladder bots play the env's default deck (the 2.8 Hog mirror).
"""

import argparse
import multiprocessing as mp

import numpy as np

from crsim import env as _env
from crsim.rl import bots as B
from crsim.rl import obs as _obs
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

DEFAULT_POOL = ("random", "cycle", "beatdown", "mixed", "cb_building", "cb_minipekka",
                "cb_swarm", "cb_splash", "cb_beatdown", "cb_bait")


def _env_for(expert, opponent, seed, env_kwargs):
    kw = dict(frame_skip=5, max_ticks=7200, agent_team="random")
    kw.update(env_kwargs or {})
    env = _env.CrsimEnv(opponent=opponent, strict=True, **kw)
    obs, info = env.reset(seed=seed)
    if "decks" not in (env_kwargs or {}) and "sampler" not in (env_kwargs or {}):
        me = env.agent_team
        dealt = [None, None]
        dealt[me] = tuple(expert.deck)
        dealt[1 - me] = tuple(getattr(opponent, "deck", None) or _env._battle.HOG_CYCLE_2_8)
        env.decks = tuple(dealt)
        obs, info = env.reset(seed=seed)
    return env, obs


def play_demo_game(seed, opponent="mixed", mode="cheap", env_kwargs=None, noop_keep=1.0):
    """One game; returns (arrays dict, outcome). ``noop_keep`` < 1 keeps that share
    of the no-op steps (seeded), to thin the long waits."""
    expert = H.Hog28Expert(mode=mode)
    opp = B.make_bot(opponent)
    env, obs = _env_for(expert, opp, seed, env_kwargs)
    expert.reset(int(seed) * 7919 + 17)
    ctx = env._contexts[env.agent_team]
    rng = _seeded_rng([int(seed), 0xDE70])
    n_tiles = env.n_tiles
    feats, cards, masks, actions, ticks = [], [], [], [], []
    while True:
        mask = obs["action_mask"]
        a = int(expert.act(obs, mask, ctx))
        if a or noop_keep >= 1.0 or rng.random() < noop_keep:
            f, c, m = _obs.pack(obs)
            feats.append(f)
            cards.append(c)
            masks.append(m)
            actions.append(a)
            ticks.append(env.bridge.battle.tick)
        obs, _, term, trunc, info = env.step(a)
        if term or trunc:
            break
    actions = np.asarray(actions, dtype=np.int64)
    slot = np.where(actions > 0, (actions - 1) // n_tiles, -1)
    tile = np.where(actions > 0, (actions - 1) % n_tiles, -1)
    mask = np.stack(masks).astype(np.int8)
    slot_mask = mask[:, 1:].reshape(len(mask), _env.SLOTS, n_tiles).any(-1).astype(np.int8)
    out = {"feat": np.stack(feats), "cards": np.stack(cards), "mask": mask, "action": actions,
           "slot": slot.astype(np.int64), "tile": tile.astype(np.int64), "slot_mask": slot_mask,
           "tick": np.asarray(ticks, dtype=np.int64)}
    return out, int(info["outcome"] or 0)


def _one(args):
    i, seed, opponent, mode, env_kwargs, noop_keep = args
    arrays, outcome = play_demo_game(seed, opponent, mode, env_kwargs, noop_keep)
    n = len(arrays["action"])
    arrays["game"] = np.full(n, i, dtype=np.int64)
    arrays["outcome"] = np.full(n, outcome, dtype=np.int64)
    return i, opponent, outcome, arrays


def collect_demos(n_games, seed=0, opponents=DEFAULT_POOL, mode="cheap", env_kwargs=None,
                  noop_keep=1.0, jobs=1):
    """``n_games`` seeded expert games -> concatenated arrays (see the module doc),
    plus ``opponents`` (names, per game) and ``outcomes`` (per game)."""
    opponents = tuple(opponents)
    jobs_list = [(i, seed + i, opponents[i % len(opponents)], mode, env_kwargs, noop_keep)
                 for i in range(n_games)]
    if jobs > 1:
        with mp.Pool(jobs) as pool:
            results = pool.map(_one, jobs_list, chunksize=1)
    else:
        results = [_one(j) for j in jobs_list]
    results.sort(key=lambda r: r[0])
    keys = results[0][3].keys()
    out = {k: np.concatenate([r[3][k] for r in results]) for k in keys}
    out["game_opponent"] = np.asarray([r[1] for r in results])
    out["game_outcome"] = np.asarray([r[2] for r in results], dtype=np.int64)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Generate 2.8 Hog expert demonstrations (.npz)")
    p.add_argument("--games", type=int, default=20)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--mode", default="cheap", choices=("cheap", "strong"))
    p.add_argument("--opponents", default=",".join(DEFAULT_POOL))
    p.add_argument("--noop-keep", type=float, default=1.0)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--out", required=True)
    args = p.parse_args(argv)
    d = collect_demos(args.games, args.seed, args.opponents.split(","), args.mode,
                      noop_keep=args.noop_keep, jobs=args.jobs)
    np.savez_compressed(args.out, **d)
    plays = int((d["action"] > 0).sum())
    print("%d samples (%d plays) from %d games; expert W/D/L %d/%d/%d -> %s" % (
        len(d["action"]), plays, args.games, (d["game_outcome"] == 1).sum(),
        (d["game_outcome"] == 0).sum(), (d["game_outcome"] == -1).sum(), args.out))


if __name__ == "__main__":
    main()
