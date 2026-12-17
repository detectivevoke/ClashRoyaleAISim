#!/usr/bin/env python3
"""How strong players really play Hog cycle: statistics from a pro replay dataset.

    python tools/pro_stats.py --data path/to/IL_Replay_1115 --jobs 6 --out runs/pro/hog_stats.json

Reads every game where a side plays a fast Hog deck (``--deck cycle``: Hog, Musketeer, Cannon,
Ice Spirit, Skeletons, Fireball, The Log + any 8th card; ``--deck 28``: the 8th is Knight) and
counts what that side did. Nothing is trained. Positions are in tiles from that side's own
view (y = 0 is its back line, the river is 15-17). Hands are not recorded: a card counts as
"in hand" once its side has played 4 others since, which is exact; the opening hand is unknown
until a card's first play, so cards never yet played count as unknown. Elixir is estimated
from the clock and the costs, ignoring waste at 10.
"""
import argparse
import glob
import json
import multiprocessing as mp
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

CORE = {"hog-rider", "musketeer", "cannon", "ice-spirit", "skeletons", "fireball", "the-log"}
COST = {"hog-rider": 4, "musketeer": 4, "cannon": 3, "ice-spirit": 1, "skeletons": 1, "fireball": 4,
        "the-log": 2, "knight": 3, "ice-golem": 2}
BUILDINGS = {"inferno-tower": 600, "cannon": 600, "tesla": 600, "bomb-tower": 600, "tombstone": 600,
             "goblin-cage": 400, "mortar": 600, "x-bow": 600, "goblin-drill": 200, "furnace": 600,
             "goblin-hut": 600, "barbarian-hut": 600, "elixir-collector": 1300}


def base(k):
    for s in ("-ev1", "-ev2", "-hero"):
        if k and k.endswith(s):
            return k[:-len(s)]
    return k


def phase(t):
    return "1x" if t < 2400 else "2x" if t < 4800 else "3x"


def zone(y):
    return ("behind towers" if y < 5 else "beside towers" if y < 8 else "middle" if y < 13 else
            "bridge" if y < 18 else "enemy side")


def elixir_after(plays, i):
    """Estimated elixir right after play i, from this side's own plays only."""
    e, prev = 5.0, 0
    for t, k, *_ in plays[:i + 1]:
        for a, b, r in ((0, 2400, 1), (2400, 4800, 2), (4800, 10 ** 6, 3)):
            e += max(0, min(t, b) - max(prev, a)) / 56.0 * r
        e = max(min(e, 10.0) - COST.get(k, 3), 0.0)
        prev = t
    return e


def ready(plays, i_before, card):
    """True/False: is ``card`` in hand before this side's play index ``i_before``; None: unknown."""
    idx = [j for j in range(i_before) if plays[j][1] == card]
    return None if not idx else i_before - 1 - idx[-1] >= 4


def game(me, them, won, theirs, C):
    C["games"] += 1
    C["wins"] += won
    bait = "goblin-barrel" in theirs
    if bait:
        C["bait games"] += 1
        C["bait wins"] += won
    if me:
        C["open first|%s|%s" % (me[0][1], zone(me[0][3]))] += 1
        C["open second to move" if them and them[0][0] < me[0][0] else "open first to move"] += 1
        C["open tick"] += me[0][0]
    for i, (t, k, x, y) in enumerate(me):
        C["place|%s|%s" % (k, zone(y))] += 1
        C["plays|" + phase(t)] += 1
        lane = x < 9
        before = [p for p in them if t - 80 <= p[0] <= t]
        if k == "the-log" and bait:
            C["log vs bait|" + (before[-1][1] if before else "nothing in last 4 s")] += 1
        if k == "hog-rider":
            near = sorted({p[1] for p in me if abs(p[0] - t) <= 40 and p[1] != k})
            C["hog with|" + (near[0] if len(near) == 1 else "alone" if not near else "2+ cards")] += 1
            C["hog elixir left|%d" % int(elixir_after(me, i))] += 1
            up = [p for p in them if p[1] in BUILDINGS and 0 <= t - p[0] < BUILDINGS[p[1]]]
            tag = "building up" if up else "no building"
            C["hog when|" + tag] += 1
            inf = [p for p in up if p[1] == "inferno-tower"]
            if inf:
                side = "centre" if 7 <= inf[-1][2] <= 11 else "same lane" if (inf[-1][2] < 9) == lane else "other lane"
                C["hog into inferno|" + side] += 1
    for j, (t, k, x, y) in enumerate(them):
        if k == "goblin-barrel":
            n = sum(1 for p in me if p[0] <= t)
            r = ready(me, n, "the-log")
            tag = {True: "Log ready", False: "Log not ready", None: "Log unknown"}[r]
            after = [p for p in me if t < p[0] <= t + 80]
            C["barrel|" + tag] += 1
            if any(p[1] == "the-log" for p in after):
                C["barrel answer|%s|the-log" % tag] += 1
            else:
                C["barrel answer|%s|%s" % (tag, "+".join(sorted({p[1] for p in after})) or "nothing")] += 1
        if k == "inferno-tower":
            nxt = next((p for p in me if p[0] > t and p[1] == "hog-rider"), None)
            if nxt:
                C["inferno then hog|%s" % ("within 10 s" if nxt[0] - t < 200 else "10-30 s" if nxt[0] - t < 600 else "after it expires")] += 1


def work(job):
    import pyarrow.parquet as pq
    rep, act, want = job
    C, keep = Counter(), {}
    for row in pq.read_table(rep).to_pylist():
        b = json.loads(row["payload_json"])["battle"]
        decks = []
        for s in ("team", "opponent"):
            pl = (b.get(s) or {}).get("players") or []
            decks.append({base(c["card_key"]) for c in pl[0]["deck"]} if len(pl) == 1 else set())
        C["all games"] += 1
        for s in (0, 1):
            d = decks[s]
            if CORE <= d and len(d) == 8:
                C["eighth|" + next(iter(d - CORE))] += 1
                if want == "cycle" or "knight" in d:
                    keep.setdefault(row["replay_tag"], (row["result"], decks, []))[2].append(s)
    plays = {}
    for a in pq.read_table(act).to_pylist():
        if a["replay_tag"] in keep and a["kind"] == "play_card" and a["native_x"] is not None:
            plays.setdefault(a["replay_tag"], []).append(
                (a["source_index"], a["side"] == "opponent", a["replay_tick_20hz"], base(a["card_key"]),
                 a["native_x"] / 1000.0, a["native_y"] / 1000.0))
    for tag, (res, decks, sides) in keep.items():
        P = sorted(plays.get(tag, []))
        for s in sides:
            view = lambda p: (p[2], p[3], 18 - p[4], 32 - p[5]) if s else (p[2], p[3], p[4], p[5])  # noqa: E731
            game([view(p) for p in P if p[1] == bool(s)], [view(p) for p in P if p[1] != bool(s)],
                 res == ("defeat" if s else "victory"), decks[1 - s], C)
    return C


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--deck", choices=("cycle", "28"), default="cycle")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0, help="only this many parts")
    ap.add_argument("--out")
    a = ap.parse_args()
    reps = sorted(glob.glob(os.path.join(a.data, "replays", "*.parquet")))
    jobs = [(r, r.replace("replays", "actions"), a.deck) for r in reps]
    total = Counter()
    with mp.Pool(a.jobs) as pool:
        for c in pool.imap_unordered(work, jobs[:a.limit or None]):
            total.update(c)
    if a.out:
        with open(a.out, "w") as fh:
            json.dump(dict(total), fh, indent=1, sort_keys=True)
    plain = {k: v for k, v in total.items() if "|" not in k}
    print(plain)
    groups = {}
    for k, v in total.items():
        if "|" in k:
            g, rest = k.rsplit("|", 1) if k.startswith(("place", "barrel answer")) else k.split("|", 1)
            groups.setdefault(g, Counter())[rest] += v
    for g in sorted(groups):
        n = sum(groups[g].values())
        print("%-32s n=%-7d %s" % (g, n, ", ".join("%s %.0f%%" % (k, 100 * v / n) for k, v in groups[g].most_common(9))))


if __name__ == "__main__":
    main()
