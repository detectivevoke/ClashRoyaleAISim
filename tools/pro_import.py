#!/usr/bin/env python3
"""Turn downloaded pro replays (IL_Replay-style parquet) into training shards.

    python tools/pro_import.py --data path/to/IL_Replay_1115 --out runs/pro/replay --jobs 15

``--data`` holds the dataset's parquet files: ``replays`` and ``actions`` shards
whose names pair up (the same part number). For every game where a side plays
``--card`` (default HogRider), that side is re-driven through the engine as the
agent (``crsim.rl.pro_replays.redrive``) and each of its decisions (the pro's play,
or wait) is written as a one-hot shard row with the recorded result as the value
target: the same format the AlphaZero learner reads, so behaviour cloning is
``az_loop learner`` on these shards. ``summary.json`` reports how often the
engine's winner matches the real one and how much had to be forced.
"""

import argparse
import glob
import json
import multiprocessing as mp
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))


def pairs(data):
    files = glob.glob(os.path.join(data, "**", "*.parquet"), recursive=True)
    part = lambda f: (re.findall(r"(\d+)", os.path.basename(f)) or ["0"])[-1]  # noqa: E731
    reps = {part(f): f for f in files if "replay" in os.path.basename(f).lower()
            and "action" not in os.path.basename(f).lower()}
    acts = {part(f): f for f in files if "action" in os.path.basename(f).lower()}
    return [(reps[k], acts[k]) for k in sorted(reps) if k in acts]


def work(job):
    rep, act, out, card, idx = job
    from crsim.rl import az as _az
    from crsim.rl import pro_replays as P
    w = _az.ShardWriter(out, "pro%03d" % idx, flush_every=4096)
    n = agree = err = 0
    forced = {"forced_hand": 0, "topped_up": 0, "no_tile": 0, "played": 0}
    for g in P.load(rep, act, keep=lambda g: P.has_card(g, 0, card) or P.has_card(g, 1, card)):
        for side in (0, 1):
            if not P.has_card(g, side, card):
                continue
            try:
                r = P.redrive(g, side, writer=w)
            except Exception:
                err += 1
                w.game = []
                continue
            n += 1
            agree += r["engine_winner"] == r["winner"]
            for k in forced:
                forced[k] += r["me"][k]
    w.flush()
    return {"file": os.path.basename(rep), "games": n, "winner_agrees": agree, "errors": err,
            **forced}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--card", default="HogRider")
    ap.add_argument("--jobs", type=int, default=max(1, os.cpu_count() - 1))
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    jobs = [(r, a, args.out, args.card, i) for i, (r, a) in enumerate(pairs(args.data))]
    if not jobs:
        raise SystemExit("no replays/actions parquet pairs under %s" % args.data)
    total = {}
    with mp.get_context("spawn").Pool(args.jobs) as pool:
        for res in pool.imap_unordered(work, jobs):
            print(json.dumps(res), flush=True)
            for k, v in res.items():
                if isinstance(v, int):
                    total[k] = total.get(k, 0) + v
    total["winner_agree_rate"] = round(total.get("winner_agrees", 0) / max(total.get("games", 0), 1), 3)
    with open(os.path.join(args.out, "summary.json"), "w") as f:
        json.dump(total, f, indent=1)
    print(json.dumps(total))


if __name__ == "__main__":
    main()
