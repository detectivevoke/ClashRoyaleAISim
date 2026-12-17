"""Counts of what strong players play next, and how well they foretell held-out games.

    python tools/push_guess.py count --data path/to/IL_Replay_1115 [--games 30000] [--jobs 2]
    python tools/push_guess.py score --data path/to/IL_Replay_1115 [--games 400]
    python tools/push_guess.py script --data path/to/IL_Replay_1115 [--games 60]

``count`` writes ``src/crsim/rl/data/push_counts.json`` (see crsim.rl.push_prior) from every shard but
the last 3 (those tools/pro_guess.py holds out too). ``score`` takes moments from the held-out ones
and compares the chances given to what then came with base rates: the same machine with one chance of
a play a second and each card's plain rate, whatever the situation. ``script`` plays held-out games
in the engine and also asks the simulated opponents of the search (they need the board).
"""
import argparse
import glob
import json
import multiprocessing as mp
import os
import sys
import time
from collections import defaultdict

import numpy as np

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")]
import pro_guess as G  # noqa: E402
from crsim.rl import push_prior as Q  # noqa: E402
from crsim.rl import search as S  # noqa: E402

HOLD, SPAN = 3, 200


def walk(mine, theirs, end):
    """Every second of one side: (tick, its Side before the second, our last play, plays in the second)."""
    side, i, j, ours = Q.Side(), 0, 0, None
    for t in range(60, end, 20):
        while j < len(theirs) and theirs[j][0] < t:
            ours = theirs[j][0]
            j += 1
        now = []
        while i < len(mine) and mine[i][0] < t + 20:
            now.append(mine[i])
            i += 1
        yield t, side, ours, now
        for p in now:
            side.play(*p)
        side.elixir = min(side.elixir + Q.rate_of(t), 10.0)


def count(job):
    shard, limit = job
    c = {n: defaultdict(lambda: [0, 0]) for n in ("when", "what", "base", "role", "pair", "rolepair", "cost", "again", "lane")}
    w = {n: defaultdict(lambda: [0, 0, 0, 0]) for n in ("where", "rolewhere")}
    pat = defaultdict(int)
    for decks, sides in G.games(shard)[:limit]:
        for s in (0, 1):
            mine, deck = sides[s], decks[s]
            if len(mine) < 5:
                continue
            for i, p in enumerate(mine[:-1]):
                after = [q for q in mine[i + 1:] if q[0] <= p[0] + SPAN]
                pat[Q.pattern(p, after, any(p[0] - 80 <= q[0] < p[0] for q in sides[1 - s]))] += 1
            for t, side, ours, now in walk(mine, sides[1 - s], max(mine[-1][0] + 1, 80)):
                gap, last, threat = sit = Q.situation(side, t, ours)
                e = min(int(side.elixir), 10)
                ph = 0 if t < 2400 else 1 if t < 4800 else 2
                keys = "%d" % e, "%d,%d" % (e, gap), "%d,%d,%d" % (e, gap, threat)
                for k in (*keys, keys[2] + ",%d" % last, keys[2] + ",%d,%d" % (last, ph)):
                    c["when"][k][1] += 1
                    c["when"][k][0] += bool(now)
                if not now:
                    continue
                _, k, x, y = now[0]
                z, r = Q.zone(y), Q.role(k)
                w["where"]["%s,%d" % (k, last)][z] += 1
                w["rolewhere"]["%d,%d" % (r, last)][z] += 1
                if side.plays and last < 4:
                    cell = c["lane"]["%d,%d" % (r, last)]
                    cell[1] += 1
                    cell[0] += (x >= 9000) == (side.plays[-1][2] >= 9000)
                if len(side.plays) < 4:
                    continue
                hand = [h for h in deck - {p[1] for p in side.plays[-4:]} if S._cost(h) <= side.elixir + 0.75]
                if k not in hand:
                    continue
                here = "%d,%d,%d" % (gap // 2, last, threat)
                for h in hand:
                    q, hit = Q.role(h), h == k
                    for n, key in (("base", h), ("what", h + "|" + here), ("role", "%d" % q), ("role", "%d|%s" % (q, here))):
                        c[n][key][1] += 1
                        c[n][key][0] += hit
                if sit[0] <= 4:
                    before = side.plays[-1][1]
                    for h in hand:                  # expected later: needs the finished base table
                        for n, key in (("pair", before + "|" + h), ("rolepair", "%d,%d" % (Q.role(before), Q.role(h)))):
                            c[n][key][0] += h == k
                        c["pair"]["~%s|%s|%s" % (before, h, here)][1] += 1
                for h in hand:
                    key = "%d,%d" % (min(int(S._cost(h)), 8), e)
                    c["cost"][key][0] += h == k
                    c["cost"]["~" + key + "|" + h + "|" + here][1] += 1
                    if sit[0] <= 4 and (side.plays[-1][1], h) in side.pairs:
                        c["again"]["1"][0] += h == k
                        c["again"]["~1|%s|%s|%s" % (side.plays[-1][1], h, here)][1] += 1
    return {n: {k: v for k, v in d.items()} for n, d in {**c, **w}.items()}, dict(pat)


def do_count(a, shards):
    T, pat = defaultdict(lambda: defaultdict(lambda: np.zeros(4))), defaultdict(int)
    use = shards[:-HOLD]
    t0 = time.time()
    with mp.Pool(a.jobs) as pool:
        for part, p in pool.imap_unordered(count, [(s, a.games // len(use) + 1) for s in use]):
            for n, d in part.items():
                for k, v in d.items():
                    T[n][k][:len(v)] += v
            for k, v in p.items():
                pat[k] += v
            print("%.0f s" % (time.time() - t0), flush=True)
    out = {n: {k: [int(v[0]), int(v[1])] for k, v in T[n].items() if v[1] >= m and k[0] != "~"}
           for n, m in (("when", 20), ("what", 10), ("base", 10), ("role", 10), ("lane", 10))}
    out.update({n: {k: [int(x) for x in v] for k, v in T[n].items() if v.sum() >= 5} for n in ("where", "rolewhere")})
    out.update(pair={}, rolepair={}, cost={}, again=[1.0, 1.0])
    t = Q.Tables({**out})

    def odds(h, here):
        """The card's rate in the situation, with no factor yet."""
        r = Q.role(h)
        base, all_of = t._rate(t.base.get(h), 0.12, 20), t._rate(t.role.get("%d" % r), 0.12, 20)
        lift = t._rate(t.role.get("%d|%s" % (r, here)), all_of, 100) / all_of
        return t._rate(t.what.get(h + "|" + here), base * lift, 60)
    # The factors are played / expected from the tables above: 1 where nothing more is going on.
    want = defaultdict(float)
    for k, v in T["pair"].items():
        if k[0] == "~":
            before, h, here = k[1:].split("|")
            e = v[1] * odds(h, here)
            want["pair", before + "|" + h] += e
            want["rolepair", "%d,%d" % (Q.role(before), Q.role(h))] += e
    for k, v in T["cost"].items():
        if k[0] == "~":
            key, h, here = k[1:].split("|")
            want["cost", key] += v[1] * odds(h, here)
    for (n, key), e in want.items():
        if e >= 2:
            out[n][key] = [int(T[n][key][0]) if key in T[n] else 0, round(e, 1)]
    e = 0.0
    for k, v in T["again"].items():
        if k[0] == "~":
            _, before, h, here = k.split("|")
            rp = t._rate(out["rolepair"].get("%d,%d" % (Q.role(before), Q.role(h))), 1.0, 50)
            e += v[1] * odds(h, here) * t._rate(out["pair"].get(before + "|" + h), rp, 30)
    out["again"] = [1.0, round(float(T["again"]["1"][0]) / max(e, 1.0), 3)]
    total = sum(pat.values())
    out["patterns"] = {k: round(v / total, 4) for k, v in sorted(pat.items(), key=lambda kv: -kv[1])}
    out["source"] = "A1A2CV3/IL_Replay_1115, about %d games of %d shards; tools/push_guess.py" % (a.games, len(use))
    with open(Q.PATH, "w", encoding="utf8", newline="\n") as f:
        json.dump(out, f, separators=(",", ":"))
    print(os.path.getsize(Q.PATH) // 1024, "kB; seen again:", out["again"], "\npatterns in 10 s after a play:", out["patterns"])


class Base(Q.Tables):
    """Base rates: the same chance every second, every card by its own rate."""

    def __init__(self, doc):
        super().__init__(doc)
        n, of = np.sum([v for k, v in self.when.items() if "," not in k], axis=0)
        self.p = n / of

    def hazard(self, sit, elixir, phase):
        return self.p

    def odds(self, k, sit, elixir, before, again):
        return 0.0 if S._cost(k) > elixir + 0.75 else self._rate(self.base.get(k), 0.12, 20)


def moments(shards, n_games, seed=5):
    """Held-out moments: (decks known so far come from the plays) a second chosen at random, 4 a side."""
    rng = np.random.default_rng(seed)
    each = n_games // len(shards) + 1
    for shard in shards:
        for decks, sides in G.games(shard)[:each]:
            for s in (0, 1):
                mine = sides[s]
                if len(mine) < 8:
                    continue
                last = mine[-1][0] - 300
                pick = set(int(v) // 20 * 20 for v in rng.integers(100, max(last, 101), size=4))
                for t, side, ours, _ in walk(mine, sides[1 - s], last + 20):
                    if t in pick and side.plays:
                        yield t, side.copy(), ours, [p for p in mine if t <= p[0] < t + 300]


def judge(job, more=()):
    """``more``: [(name, the futures it foretells)] besides the counts and the base rates."""
    t, side, ours, after, n, seed = job
    rows = []
    threat = any(True for _ in ()) if ours is None else side.plays[-1][0] - 80 <= ours < side.plays[-1][0]
    real10 = [p for p in after if p[0] < t + 200]
    found = [(name, [Q.sample(side, t, ours, rng, 200, T=T) for _ in range(n)])
             for name, T in (("counts", Q.tables()), ("base", _base())) for rng in [np.random.default_rng(seed)]]
    for name, runs in found + list(more):
        first = [r[0][1] if r else None for r in runs]
        a = real10[0][1] if real10 else None
        chance = lambda hits: (sum(hits) + 0.5) / (len(runs) + 1.0)  # noqa: E731
        two = {p[1] for p in real10[:2]}
        pat = Q.pattern(side.plays[-1], real10, threat)
        pats = {p: chance([Q.pattern(side.plays[-1], r, threat) == p for r in runs]) for p in Q.PATTERNS}
        votes = sorted(set(first), key=lambda k: -first.count(k))
        within = {k: chance([any(p[1] == k for p in r) for r in runs]) for k in {p[1] for r in runs for p in r} | {p[1] for p in real10}}
        rows.append(dict(who=name, first=chance([f == a for f in first]), top1=votes[0] == a, top3=a in votes[:3],
                         sure=first.count(votes[0]) / len(runs),
                         two=chance([{p[1] for p in r[:2]} == two for r in runs]),
                         play=chance([bool(r) for r in runs]) if a else 1 - chance([bool(r) for r in runs]),
                         when=abs(np.median([r[0][0] if r else t + 200 for r in runs]) - (real10[0][0] if a else t + 200)) / 20.0,
                         pat=pat, pats=pats, within=[(p, any(q[1] == k for q in real10)) for k, p in within.items()]))
    return rows


_B = None


def _base():
    global _B
    if _B is None:
        with open(Q.PATH, encoding="utf8") as f:
            _B = Base(json.load(f))
    return _B


def report(rows):
    for who in dict.fromkeys(r["who"] for r in rows):
        r = [x for x in rows if x["who"] == who]
        m = lambda f: float(np.mean([f(x) for x in r]))  # noqa: E731
        print("%-7s %d moments. Next play (or none in 10 s): log loss %.3f, named first %.0f%%, in three %.0f%%. Next two: log loss %.3f. "
              "Plays at all: %.3f. Moment off by %.1f s" % (
                  who, len(r), -m(lambda x: np.log(x["first"])), 100 * m(lambda x: x["top1"]), 100 * m(lambda x: x["top3"]),
                  -m(lambda x: np.log(x["two"])), -m(lambda x: np.log(x["play"])), m(lambda x: x["when"])))
        for lo, hi in ((0, .2), (.2, .3), (.3, .45), (.45, .65), (.65, 1.01)):
            g = [x for x in r if lo <= x["sure"] < hi]
            if g:
                print("    says %2.0f-%3.0f%% sure: right %.0f%% of %d (said %.0f%%)" % (
                    100 * lo, 100 * min(hi, 1), 100 * np.mean([x["top1"] for x in g]), len(g), 100 * np.mean([x["sure"] for x in g])))
        w = [p for x in r for p in x["within"]]
        print("    a card within 10 s:", "; ".join("said %.0f%% came %.0f%%" % (100 * np.mean([p for p, _ in g]), 100 * np.mean([h for _, h in g]))
              for g in [[p for p in w if lo <= p[0] < lo + .2] for lo in (0, .2, .4, .6, .8)] if g))
    print("Pattern: share of moments; log loss of yes/no with the counts, the base machine, and its plain share")
    half = {w: [x for x in rows if x["who"] == w] for w in dict.fromkeys(r["who"] for r in rows)}
    for p in Q.PATTERNS:
        share = np.mean([x["pat"] == p for x in half["counts"]])
        ll = lambda w: -np.mean([np.log(x["pats"][p] if x["pat"] == p else 1 - x["pats"][p]) for x in half[w]])  # noqa: E731
        plain = -(share * np.log(max(share, 1e-9)) + (1 - share) * np.log(max(1 - share, 1e-9)))
        print("    %-8s %4.1f%%  said %4.1f%%   %s  plain %.3f" % (
            p, 100 * share, 100 * np.mean([x["pats"][p] for x in half["counts"]]),
            "  ".join("%s %.3f" % (w, ll(w)) for w in half), plain))


def scripted(job):
    """One recorded game in the engine: at 8 moments, what the simulated opponents play in 10 s."""
    import pro_replay_check as R
    from crsim.rl.experts import hog28 as H
    game, n, seed = job
    rng, rows = np.random.default_rng(seed), []
    driver = R.Driver(game)
    plays = ([], [])
    for t, s, k, x, y in game["events"]:
        if k:
            plays[s].append((t, G.key(k), x if s == 0 else 18000 - x, y if s == 0 else 32000 - y))
    stop = min(game["end"] - 300, 2400)
    for t in sorted(int(v) // 20 * 20 for v in rng.integers(200, max(stop, 201), size=8)):
        driver.run(t)
        if driver.battle.game_over:
            break
        s = int(rng.integers(2))
        side, ours = next((sd.copy(), o) for at, sd, o, _ in walk(plays[s], plays[1 - s], t + 20) if at == t)
        if not side.plays:
            continue
        me, more = 1 - s, []
        tracker = H.OpponentTracker(me)              # in the watcher's coordinates
        tracker.history = [(a, k, 18000.0 - x, 32000.0 - y) for a, k, x, y in side.plays]
        tracker.elixir = side.elixir
        for name in ("script", "pro"):
            runs = []
            for g in range(n):
                fork = driver.bridge.fork()
                model = S.determinise(fork, me, tracker, np.random.default_rng([seed, g]), S.SearchConfig(opponent=name))
                fork.battle.plays = []
                S._advance(fork, model, 200)
                runs.append([(ms // 50, H.card_key(k), x if s == 0 else 18000 - x, y if s == 0 else 32000 - y)
                             for ms, who, k, x, y in (e[:5] for e in fork.battle.plays) if who == s])
            more.append((name, runs))
        rows += judge((t, side, ours, [p for p in plays[s] if t <= p[0] < t + 300], n, seed), more)
    return rows


def do_script(a, shards):
    import pro_replay_check as R
    import pyarrow.parquet as pq
    jobs = []
    for f in shards[-HOLD:]:
        table = pq.read_table(f).slice(1000, a.games // HOLD + 20)      # not the ones ``score`` starts with
        found = [R.convert(r)[0] for r in table.to_pylist()]
        jobs += [(g, a.samples, len(jobs) + i) for i, g in enumerate([g for g in found if g][:a.games // HOLD])]
    rows, bad = [], 0
    with mp.Pool(a.jobs) as pool:
        for r in pool.imap(_safe, jobs):
            bad += isinstance(r, str)
            rows += [] if isinstance(r, str) else r
            if isinstance(r, str):
                print(r)
    print(bad, "of", len(jobs), "games failed in the engine")
    report(rows)


def _safe(job):
    try:
        return scripted(job)
    except Exception as error:
        return repr(error)


def do_score(a, shards):
    jobs = [(*m, a.samples, i) for i, m in enumerate(moments(shards[-HOLD:], a.games))]
    with mp.Pool(a.jobs) as pool:
        rows = [r for part in pool.imap(judge, jobs, 8) for r in part]
    report(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("count", "score", "script"))
    ap.add_argument("--data", default="path/to/IL_Replay_1115")
    ap.add_argument("--games", type=int, default=30000)
    ap.add_argument("--samples", type=int, default=150)
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    shards = sorted(glob.glob(os.path.join(a.data, "replays", "*.parquet")))
    {"count": do_count, "score": do_score, "script": do_script}[a.what](a, shards)


if __name__ == "__main__":
    main()
