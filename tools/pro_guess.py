"""Counts from pro replays for the simulated opponent, and how well they guess held-out games.

    python tools/pro_guess.py count --data path/to/IL_Replay_1115 [--jobs 4] [--hold 3]
    python tools/pro_guess.py score --data path/to/IL_Replay_1115 [--hold 3] [--games 4000]

``count`` writes ``src/crsim/rl/data/pro_counts.json`` from every shard but the last ``--hold``:

* ``decks``    [cards, sides] of every 8-card deck seen ``--min`` times;
* ``answers``  card -> answer -> [times it was the first play within 4 s, times it was in hand].
               A card is in hand when four others have been played since, so this is the rate
               among players who could use it (elixir aside); plays before a side's fifth are left out;
* ``quiet``    card -> [plays with no enemy play in the last 5 s, times in hand at such a play];
* ``place``    card -> {"x,y": times}, the busiest tiles, from the owner's side, left half and
               right half folded together (x < 9).

``score`` reads the held-out shards. After each play of a side it guesses what is still hidden, from
the list ``search.infer_decks`` knows today and from the counts. Counts only: nothing is trained.
"""
import argparse
import bisect
import glob
import json
import multiprocessing as mp
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from crsim.rl import pro_replays as R
from crsim.rl.experts import hog28 as H

OUT = os.path.join(os.path.dirname(R.__file__), "data", "pro_counts.json")
_KEYS = {}


def key(name):
    if name not in _KEYS:
        row = R.resolve(name)
        _KEYS[name] = H.card_key(row) if row else name
    return _KEYS[name]


def games(shard):
    """[(decks of both sides, plays of both sides [(tick, card, x, y)], owner's view)]."""
    import pyarrow.parquet as pq
    decks = {}
    for row in pq.read_table(shard, columns=["replay_tag", "payload_json"]).to_pylist():
        b, both = json.loads(row["payload_json"])["battle"], []
        for s in ("team", "opponent"):
            pl = (b.get(s) or {}).get("players") or []
            both.append(frozenset(key(c["card_key"]) for c in pl[0]["deck"]) if len(pl) == 1 else ())
        if len(both[0]) == len(both[1]) == 8:
            decks[row["replay_tag"]] = both
    plays = {}
    cols = ["replay_tag", "kind", "side", "replay_tick_20hz", "source_index", "card_key", "native_x", "native_y"]
    for a in pq.read_table(shard.replace("replays", "actions"), columns=cols).to_pylist():
        if a["replay_tag"] in decks and a["kind"] == "play_card" and a["native_x"] is not None:
            s = int(a["side"] == "opponent")
            x, y = a["native_x"], a["native_y"]
            if s:
                x, y = 18000 - x, 32000 - y
            plays.setdefault(a["replay_tag"], ([], []))[s].append(
                (a["replay_tick_20hz"], a["source_index"], key(a["card_key"]), x, y))
    out = []
    for tag, sides in plays.items():
        out.append((decks[tag], [[(t, k, x, y) for t, _, k, x, y in sorted(p)] for p in sides]))
    return out


def count(shard):
    c = defaultdict(Counter)
    for decks, sides in games(shard):
        for s in (0, 1):
            mine, theirs, deck = sides[s], sides[1 - s], decks[s]
            c["decks"][",".join(sorted(deck))] += 1
            times, enemy = [p[0] for p in mine], [p[0] for p in theirs]
            for t, k, x, y in mine:
                if x >= 9000:
                    x = 17999 - x
                c["place"]["%s|%d,%d" % (k, x // 1000, min(max(y // 1000, 0), 31))] += 1
            for i in range(4, len(mine)):
                t, k = mine[i][:2]
                j = bisect.bisect_left(enemy, t)
                if j == 0 or enemy[j - 1] < t - 100:
                    c["quiet n"][k] += 1
                    c["quiet held"].update(deck - {p[1] for p in mine[i - 4:i]})
            for t, k, _, _ in theirs:
                i = bisect.bisect_right(times, t)
                if i < 4:
                    continue
                hand = deck - {p[1] for p in mine[i - 4:i]}
                ans = mine[i][1] if i < len(mine) and times[i] <= t + 80 else None
                c["answer n"][k + "|" + str(ans)] += 1
                c["answer held"].update(k + "|" + h for h in hand)
    return dict(c)


def do_count(a, shards):
    T = defaultdict(Counter)
    with mp.Pool(a.jobs) as pool:
        for part in pool.imap_unordered(count, shards[:-a.hold]):
            for k, v in part.items():
                T[k].update(v)
    answers = defaultdict(dict)
    for k, held in T["answer held"].items():
        x, y = k.split("|")
        if held >= 50:
            answers[x][y] = [T["answer n"][k], held]
    place = defaultdict(list)
    for k, n in T["place"].most_common():
        x, y = k.split("|")
        if len(place[x]) < 12:
            place[x].append([y, n])
    doc = {"source": "A1A2CV3/IL_Replay_1115, %d of %d shards; tools/pro_guess.py" % (len(shards) - a.hold, len(shards)),
           "decks": [[k.split(","), n] for k, n in T["decks"].most_common() if n >= a.min],
           "answers": {k: dict(sorted(v.items())) for k, v in sorted(answers.items())},
           "quiet": {k: [T["quiet n"][k], n] for k, n in sorted(T["quiet held"].items())},
           "place": {k: dict(v) for k, v in sorted(place.items())}}
    with open(OUT, "w", encoding="utf8", newline="\n") as f:
        json.dump(doc, f, separators=(",", ":"))
    print(sum(T["decks"].values()), "sides,", len(T["decks"]), "decks,", len(doc["decks"]), "kept,",
          os.path.getsize(OUT) // 1024, "kB")


def do_score(a, shards):
    import numpy as np
    from crsim.rl import pro_prior as P
    from crsim.rl import search as S
    S._POOL = S._meta_pool()
    rows = defaultdict(lambda: defaultdict(list))
    todo = a.games
    for shard in shards[-a.hold:]:
        for decks, sides in games(shard):
            if todo <= 0:
                break
            todo -= 1
            for s in (0, 1):
                deck, plays, seen = decks[s], [p[1] for p in sides[s]], []
                for i, k in enumerate(plays[:-1]):
                    new = k not in seen
                    if new:
                        seen.append(k)
                    if not new or len(seen) == 8:
                        continue
                    hidden, n = deck - set(seen), len(seen)
                    for name, guess in (("known", P.unseen_known), ("counts", P.unseen)):
                        odds = guess(seen)               # {card: chance it is in the deck}
                        top = sorted(odds, key=lambda c: (-odds[c], c))[:8 - n]
                        rows[name][n].append((len(hidden & set(top)) / len(hidden),
                                              sum(odds.get(c, 0.0) for c in hidden) / len(hidden),
                                              float(hidden == set(top))))
    print("| Cards seen | Guesser | Sides | Hidden cards named | Chance given to each | Whole deck right |")
    print("|---|---|---|---|---|---|")
    for n in range(1, 8):
        for name in ("known", "counts"):
            r = np.array(rows[name][n])
            if len(r):
                print("| %d | %s | %d | %.0f%% | %.0f%% | %.0f%% |" % (n, name, len(r), *(100 * r.mean(0))))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("count", "score"))
    ap.add_argument("--data", required=True)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--hold", type=int, default=3)
    ap.add_argument("--min", type=int, default=10)
    ap.add_argument("--games", type=int, default=4000)
    a = ap.parse_args()
    shards = sorted(glob.glob(os.path.join(a.data, "replays", "*.parquet")))
    (do_count if a.what == "count" else do_score)(a, shards)


if __name__ == "__main__":
    main()
