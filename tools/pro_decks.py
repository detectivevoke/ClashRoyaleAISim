#!/usr/bin/env python3
"""Tables over every deck in a pro replay dataset (counts only, nothing is trained).

    python tools/pro_decks.py --data path/to/IL_Replay_1115 --jobs 6 --out runs/pro/all_decks.json

- ``decks``: every exact 8-card list seen in ``--min`` games: games, wins, and the same against
  the fast Hog deck of ``pro_stats.CORE`` (Hog, Musketeer, Cannon, Ice Spirit, Skeletons,
  Fireball, Log + any 8th card);
- ``deck_matchups``: every pair of kept decks that met in ``--pair-min`` games: [deck index, deck index,
  games, wins of the first];
- ``card_matchups``: card in one deck -> card in the other -> [games, wins of the first card's side];
- ``cards``: per card: decks holding it, wins, plays, and where it is played (tile -> count, from
  its owner's view, y = 0 the back line; x is not mirrored);
- ``opening``: each card's share of first plays;
- ``answers``: for each opponent card, what the other side played first within 4 s ("nothing" if
  nothing), and ``answer_held``: how often each such card was in that side's deck, so
  answers / answer_held is the rate among players who could have used it.

Evolution and hero forms are merged into the plain card. A side is one deck in one game, so each
game counts twice in ``decks``. Win rates are between these players, not the whole ladder.
"""
import argparse
import bisect
import glob
import json
import multiprocessing as mp
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pro_stats import CORE, base  # noqa: E402


def work(job):
    import pyarrow.parquet as pq
    rep, act = job
    out = defaultdict(Counter)
    games = {}
    for row in pq.read_table(rep).to_pylist():
        b = json.loads(row["payload_json"])["battle"]
        decks = []
        for s in ("team", "opponent"):
            pl = (b.get(s) or {}).get("players") or []
            decks.append(tuple(sorted({base(c["card_key"]) for c in pl[0]["deck"]})) if len(pl) == 1 else ())
        if len(decks[0]) != 8 or len(decks[1]) != 8:
            out["meta"]["skipped"] += 1
            continue
        out["meta"]["games"] += 1
        win = {"victory": 0, "defeat": 1}.get(row["result"])
        games[row["replay_tag"]] = decks
        for s in (0, 1):
            key, won = ",".join(decks[s]), win == s
            out["deck games"][key] += 1
            out["deck wins"][key] += won
            if CORE <= set(decks[1 - s]):
                out["deck vs hog games"][key] += 1
                out["deck vs hog wins"][key] += won
            for c in decks[s]:
                out["card decks"][c] += 1
                out["card wins"][c] += won
                for o in decks[1 - s]:
                    out["card pair games"][c + "|" + o] += 1
                    out["card pair wins"][c + "|" + o] += won
        a, b = (0, 1) if decks[0] <= decks[1] else (1, 0)
        pair = ",".join(decks[a]) + "|" + ",".join(decks[b])
        out["pair games"][pair] += 1
        out["pair wins"][pair] += win == a
    plays = {}
    for a in pq.read_table(act).to_pylist():
        if a["replay_tag"] in games and a["kind"] == "play_card" and a["native_x"] is not None:
            plays.setdefault(a["replay_tag"], ([], []))[a["side"] == "opponent"].append(
                (a["replay_tick_20hz"], a["source_index"], base(a["card_key"]), a["native_x"], a["native_y"]))
    for tag, sides in plays.items():
        for s in (0, 1):
            mine, theirs = sorted(sides[s]), sorted(sides[1 - s])
            if mine:
                out["opening"][mine[0][2]] += 1
            times = [p[0] for p in theirs]
            for t, _, k, x, y in mine:
                if s:
                    x, y = 18000 - x, 32000 - y
                out["card plays"][k] += 1
                out["place"]["%s|%d,%d" % (k, x // 1000, y // 1000)] += 1
                i = bisect.bisect_right(times, t)
                ans = theirs[i][2] if i < len(theirs) and times[i] <= t + 80 else "nothing"
                out["answers"]["%s|%s" % (k, ans)] += 1
                for c in games[tag][1 - s]:
                    out["answer held"]["%s|%s" % (k, c)] += 1
    return dict(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--min", type=int, default=20)
    ap.add_argument("--pair-min", type=int, default=5)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    reps = sorted(glob.glob(os.path.join(a.data, "replays", "*.parquet")))[:a.limit or None]
    T = defaultdict(Counter)
    with mp.Pool(a.jobs) as pool:
        for part in pool.imap_unordered(work, [(r, r.replace("replays", "actions")) for r in reps]):
            for k, c in part.items():
                T[k].update(c)

    def nested(name):
        d = defaultdict(dict)
        for k, v in T[name].most_common():
            x, y = k.split("|")
            d[x][y] = v
        return d
    place, answers, held = nested("place"), nested("answers"), nested("answer held")
    doc = {"meta": dict(T["meta"], distinct_decks=len(T["deck games"])),
           "decks": [{"cards": k.split(","), "games": n, "wins": T["deck wins"][k],
                      "vs_hog": [T["deck vs hog games"][k], T["deck vs hog wins"][k]]}
                     for k, n in T["deck games"].most_common() if n >= a.min],
           "cards": {c: {"decks": n, "wins": T["card wins"][c], "plays": T["card plays"][c],
                         "opening": T["opening"][c], "place": place.get(c, {})}
                     for c, n in T["card decks"].most_common()},
           "answers": answers, "answer_held": held}
    at = {",".join(d["cards"]): i for i, d in enumerate(doc["decks"])}
    doc["deck_matchups"] = [
        [at[x], at[y], n, T["pair wins"][k]] for k, n in T["pair games"].most_common()
        for x, y in [k.split("|")] if n >= a.pair_min and x in at and y in at]
    cards = defaultdict(dict)
    for k, n in T["card pair games"].items():
        x, y = k.split("|")
        cards[x][y] = [n, T["card pair wins"][k]]
    doc["card_matchups"] = cards
    with open(a.out, "w") as fh:
        json.dump(doc, fh, separators=(",", ":"))
    print(doc["meta"], "decks kept", len(doc["decks"]), "cards", len(doc["cards"]),
          "plays", sum(T["card plays"].values()), "| deck pairs", len(doc["deck_matchups"]),
          "card pairs", sum(map(len, cards.values())))
    for d in doc["decks"][:12]:
        print("%6d games %.1f%%  vs Hog cycle %d games %.0f%%  %s" % (
            d["games"], 100 * d["wins"] / d["games"], d["vs_hog"][0],
            100 * d["vs_hog"][1] / max(1, d["vs_hog"][0]), ", ".join(d["cards"])))
    h = answers.get("hog-rider", {})
    print("answers to a Hog, when in the deck:", sorted(
        ((c, round(100 * n / held["hog-rider"][c])) for c, n in h.items()
         if c != "nothing" and held["hog-rider"].get(c, 0) > 3000), key=lambda r: -r[1])[:14])


if __name__ == "__main__":
    main()
