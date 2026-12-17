"""Measure the 2.8 Hog expert: results and behaviour against a pool of opponents.

    PYTHONPATH=src python -m crsim.rl.experts.evaluate --games 200 --jobs 4 \\
        --experts hog28,hog28_strong --out results.json

Per (expert, opponent): wins / draws / losses, crowns, and behaviour:

* ``hog_counter_out``: share of the expert's Hog plays made while the
  opponent's *true* hand held no Hog counter (read from the engine by this
  harness only, for scoring; the expert never sees it), over the games whose
  opponent deck has a counter at all;
* ``ww_targets`` / ``ww_kills``: Witches / Wizards inside one of the expert's
  Fireball / Log casts, and how many of them died;
* ``leak``: elixir the expert wasted at the 10 cap, per game;
* decision time: mean / p95 ms per decision, searches and ms per search.
"""

import argparse
import json
import multiprocessing as mp
import time
from collections import Counter

import numpy as np

from crsim import env as _env
from crsim.rl import bots as B
from crsim.rl.experts import hog28 as H

LADDER = ("random", "cycle", "beatdown", "mixed")
COUNTERS = ("cb_building", "cb_minipekka", "cb_swarm", "cb_splash", "cb_beatdown", "cb_bait")
DEFAULT_OPPONENTS = LADDER + COUNTERS


class Scored(_env.Policy):
    """Wraps the expert; scores its plays against the engine's truth."""

    def __init__(self, expert):
        self.expert = expert
        # A ladder bot as the baseline Hog player: the same 2.8 deck.
        self.deck = getattr(expert, "deck", None) or H.HOG_DECK
        self.reset_stats()

    def reset_stats(self):
        self.hogs = 0
        self.hogs_out = 0
        self.ww = []              # [unit objects aimed at]
        self.counter_deck = False
        self.leak = 0.0

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.reset_stats()

    def act(self, obs, mask, ctx):
        a = self.expert.act(obs, mask, ctx)
        self.leak = ctx._env.bridge.battle.sides[ctx.team].wasted / 10000.0
        if a:
            env = ctx._env
            them = 1 - ctx.team
            slot, tile, gx, gy = env.decode_action(a, ctx.team)
            card = H.card_key(env.bridge.get_hand(ctx.team)[slot] or "")
            truth = [H.card_key(c) for c in env.bridge.get_hand(them) if c]
            deck = [H.card_key(m.name) for m in env.bridge.battle.sides[them].deck]
            self.counter_deck = any(H.is_hog_counter(c) for c in deck)
            if card == "HogRider":
                self.hogs += 1
                if not any(H.is_hog_counter(c) for c in truth):
                    self.hogs_out += 1
            if card in ("Fireball", "Log"):
                for u in env.bridge.battle.units:
                    if (u.side == them and not u.dead and u.card in ("Witch", "Wizard")
                            and (u.entity.x - gx) ** 2 + (u.entity.y - gy) ** 2
                            <= (2500 if card == "Fireball" else 4000) ** 2):
                        self.ww.append((env.bridge.battle.tick, u))
        return a


def run_game(expert_name, opponent, seed):
    expert = B.make_bot(expert_name)
    scored = Scored(expert)
    t0 = time.perf_counter()
    r = B.play_match(scored, opponent, seed=seed)
    wall = time.perf_counter() - t0
    sp = expert.speed() if hasattr(expert, "speed") else {
        "decisions": 0, "mean_ms": 0.0, "p95_ms": 0.0, "searches": 0, "search_mean_ms": 0.0}
    # A Witch/Wizard a spell was aimed at counts as killed if it is dead now
    # (the game ran on; the spell lands within ~1 s and the Log follow-up within 3 s).
    seen, kills = set(), 0
    for tick, u in scored.ww:
        if id(u) in seen:
            continue
        seen.add(id(u))
        kills += 1 if u.dead else 0
    return {"expert": expert_name, "opponent": opponent, "seed": seed,
            "outcome": r["outcome"], "crowns": list(r["crowns"]), "tick": r["tick"],
            "illegal": r["illegal"][0], "hogs": scored.hogs, "hogs_out": scored.hogs_out,
            "counter_deck": scored.counter_deck, "ww_targets": len(seen), "ww_kills": kills,
            "leak": scored.leak,
            "decisions": sp["decisions"], "mean_ms": sp["mean_ms"], "p95_ms": sp["p95_ms"],
            "searches": sp["searches"], "search_ms": sp["search_mean_ms"], "wall_s": wall,
            # Rule tags of the plays (the playbook mechanisms that fired), per game.
            "tags": dict(Counter(t for _, t, _ in getattr(expert, "events", []) or []))}


def _job(args):
    return run_game(*args)


def summarize(rows):
    out = {}
    for r in rows:
        key = (r["expert"], r["opponent"])
        out.setdefault(key, []).append(r)
    table = []
    for (e, o), rs in sorted(out.items()):
        n = len(rs)
        w = sum(r["outcome"] == 1 for r in rs)
        d = sum(r["outcome"] == 0 for r in rs)
        hogs = sum(r["hogs"] for r in rs if r["counter_deck"])
        hogs_out = sum(r["hogs_out"] for r in rs if r["counter_deck"])
        table.append({
            "expert": e, "opponent": o, "games": n, "win": w / n, "draw": d / n,
            "loss": (n - w - d) / n,
            "crowns_for": float(np.mean([r["crowns"][0] for r in rs])),
            "crowns_against": float(np.mean([r["crowns"][1] for r in rs])),
            "hogs_per_game": float(np.mean([r["hogs"] for r in rs])),
            "hog_counter_out": (hogs_out / hogs) if hogs else None,
            "ww_targets": sum(r["ww_targets"] for r in rs),
            "ww_kills": sum(r["ww_kills"] for r in rs),
            "leak": float(np.mean([r["leak"] for r in rs if r["leak"] is not None] or [0.0])),
            "mean_ms": float(np.mean([r["mean_ms"] for r in rs])),
            "p95_ms": float(np.mean([r["p95_ms"] for r in rs])),
            "searches_per_game": float(np.mean([r["searches"] for r in rs])),
            "search_ms": float(np.mean([r["search_ms"] for r in rs if r["searches"]] or [0.0])),
            "illegal": sum(r["illegal"] for r in rs),
        })
    return table


def format_table(table):
    head = ("| expert | opponent | games | W / D / L % | crowns for-against | hogs/game | "
            "hog w/ counter out | W/W spell kills | leak/game | ms/decision (p95) |")
    lines = [head, "|" + "---|" * 10]
    for t in table:
        hco = "-" if t["hog_counter_out"] is None else "%.0f%%" % (100 * t["hog_counter_out"])
        ww = "-" if not t["ww_targets"] else "%d/%d" % (t["ww_kills"], t["ww_targets"])
        ms = "%.1f (%.1f)" % (t["mean_ms"], t["p95_ms"])
        lines.append("| %s | %s | %d | %.0f / %.0f / %.0f | %.2f - %.2f | %.1f | %s | %s | %.1f | %s |" % (
            t["expert"], t["opponent"], t["games"], 100 * t["win"], 100 * t["draw"],
            100 * t["loss"], t["crowns_for"], t["crowns_against"], t["hogs_per_game"], hco, ww,
            t["leak"], ms))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--games", type=int, default=20)
    p.add_argument("--seed0", type=int, default=0)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--experts", default="hog28",
                   help="comma list; a ladder bot name (mixed, chip, ...) plays the same 2.8 deck "
                        "as a baseline")
    p.add_argument("--opponents", default=",".join(DEFAULT_OPPONENTS))
    p.add_argument("--out", default=None)
    args = p.parse_args(argv)
    jobs = [(e, o, args.seed0 + i) for e in args.experts.split(",") for o in args.opponents.split(",")
            for i in range(args.games)]
    rows = []
    stream = open(args.out + ".jsonl", "w") if args.out else None

    def keep(row):
        rows.append(row)
        if stream is not None:       # partial results stay readable while it runs
            stream.write(json.dumps(row) + chr(10))
            stream.flush()

    if args.jobs > 1:
        with mp.Pool(args.jobs) as pool:
            for row in pool.imap_unordered(_job, jobs, chunksize=1):
                keep(row)
    else:
        for j in jobs:
            keep(_job(j))
    if stream is not None:
        stream.close()
    table = summarize(rows)
    print(format_table(table))
    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"rows": rows, "table": table}, fh, indent=1)


if __name__ == "__main__":
    main()
