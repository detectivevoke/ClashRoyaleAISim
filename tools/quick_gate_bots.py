"""Paired table on one big box: each player (a net with the gate's search, or the
rules-only 2.8 Hog teacher "rules") vs every counter bot, the same seeds and sides for
every player. Writes ~/crsim-az/run/bots_table.json (progress as it goes).

    python tools/quick_gate_bots.py NAME=PATH[,NAME=PATH...|,rules] [--per 24] [--procs 240]
"""
import argparse, json, os, sys, time, multiprocessing as mp
import numpy as np
sys.path.insert(0, os.path.expanduser("~/crsim-az/src"))
from crsim.rl import az_loop as L
from crsim.seeding import rng as seeded


def game(job):
    import torch
    torch.set_num_threads(1)
    name, path, bot, seed, team = job
    # PATH[@budget[/every]]: a net (or "none": the search's own rollout evaluator)
    # with search; "rules": the rules-only teacher.
    path, _, spec = path.partition("@")
    budget, _, every = (spec or "16/4").partition("/")
    if path == "rules":
        me = L._new_expert(seed)
    else:
        ev = None if path == "none" else L._az.NetEvaluator.from_path(path, "cpu")
        me = L.SearchPlayer(ev, int(budget), int(every or 4))
    opp = dict(L.counter_bots())[bot]()
    deck = tuple(getattr(opp, "deck", ()) or L._meta_counter_deck(seeded(seed)))
    decks = (L.HOG_2_8, deck) if team == 0 else (deck, L.HOG_2_8)
    w, _td, _ = L.play_game(me, opp, seed, team, decks, max_ticks=7200)
    return name, bot, (0.5 if w is None else float(w == team))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("players")
    ap.add_argument("--per", type=int, default=24)
    ap.add_argument("--procs", type=int, default=240)
    a = ap.parse_args()
    players = [(p.split("=")[0], p.split("=")[-1]) for p in a.players.split(",")]
    bots = [n for n, _ in L.counter_bots()]
    rng = seeded([11, 2026])
    seeds = [int(rng.integers(1, 2 ** 31)) for _ in range(a.per)]
    tasks = [(n, p, b, s, i % 2) for i, s in enumerate(seeds) for b in bots for n, p in players]
    out = os.path.expanduser("~/crsim-az/run/bots_table.json")
    res = {n: {b: [] for b in bots} for n, _ in players}
    t0 = time.time()
    with mp.get_context("spawn").Pool(a.procs) as pool:
        for n, b, v in pool.imap_unordered(game, tasks):
            res[n][b].append(v)
            with open(out, "w") as f:
                json.dump({"elapsed_s": round(time.time() - t0), "per": a.per,
                           "table": {n: {b: [len(x), round(float(np.mean(x)), 3) if x else None]
                                         for b, x in r.items()} for n, r in res.items()}}, f)
    print(open(out).read())


if __name__ == "__main__":
    main()
