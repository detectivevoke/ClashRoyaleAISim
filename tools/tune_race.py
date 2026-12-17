"""A knockout between settings of the Hog player (docs/AI.md has the rules).

    python tools/tune_race.py run  --round 1 --blocks 0-10 --procs 6 --out runs/tune/r1_elite.jsonl
    python tools/tune_race.py rank runs/tune/r1_*.jsonl [--keep 12]

A block is one seed against both tough bots and two of the four general bots on a top-ladder
deck, each player on the same games. ``run`` goes on where the file stopped. Rounds have their
own seeds, and ``final`` has seeds no round ever used. Give each machine its own blocks, so that
every comparison is between games of one machine.

From round 2 on a block is four games against ``every_deck`` (191 decks, 119 cards, in turn), both
sides with evolutions: two against the tough bot with any deck, one against a general bot, one
against hard_bait or hard_xbow.

    python tools/tune_race.py run --round weights --players mixes --blocks 0-12 --out runs/tune/w.jsonl
    python tools/tune_race.py fit runs/tune/w.jsonl          # what each weight is worth, all at once
    python tools/tune_race.py decks runs/tune/r2_*.jsonl     # where the base player loses
"""

import argparse
import json
import math
import multiprocessing as mp
import os
import statistics as st
import sys
import time
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import decision_eval as V  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.seeding import rng as seeded  # noqa: E402

HARD = "horizon=110+first=50+guesses=1+refine=1+pairs=1"
GENERAL = ("mixed", "beatdown", "defender", "chip")
P = "ties=1,spots=1,incoming=1"
LOOK = "lookahead:" + P
THINK = "think:horizon=60,stages=60x1,ask=20,delay=5,overrule=1,follow_at=40,hold=1," + P
BASE = "look"
WIDE = ",crossing=110,clock=240,breadth=5"
#: Written while round 1 ran: they join in round 2, and only when named in --players.
LATE = {"look_siege": LOOK + ",horizon=60,hold=1,siege=160",
        "look_send": LOOK + ",horizon=60,hold=1,send=0.5",
        "look_siege_send": LOOK + ",horizon=60,hold=1,siege=160,send=0.5",
        "deep_a0_send": THINK + ",deep=260,deep_guesses=1,attack=0,send=0.5",
        "look_cost": LOOK + ",horizon=60,hold=1,score=cost",          # docs/AI.md
        "look_fit": LOOK + ",horizon=60,hold=1,score=pro",
        "look_cross": LOOK + ",horizon=60,hold=1,crossing=110",       # decision_afford.py; round 3
        "edge_send": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5",   # round 3: first and third of round 2
        # Round "wide": the later answers (decision_vision) while something is coming, the Hog's timing otherwise.
        "wide_send": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5" + WIDE,
        "wide_send_bell": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1" + WIDE,
        "siege_send": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160",
        "wide_all": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160" + WIDE,
        # Round "wide2": on top of wide_all.
        "wide_distinct": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,distinct=1" + WIDE,
        "wide_broad": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,distinct=1,answers=8"
                      + WIDE.replace("breadth=5", "breadth=8"),
        "wide_contact": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,contact=100" + WIDE,
        "wide_mean": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,lean=0,foes=5" + WIDE,
        "wide_pro": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,futures=12" + WIDE,
        # Round "care": what human testers punished (decision_exposed).
        "wide_care": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1" + WIDE,
        "wide_paid": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1" + WIDE,
        # Round "bank": wide_paid with a price on an empty purse.
        "bank_half": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=0.5" + WIDE,
        "bank_one": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=1" + WIDE,
        # Round "mini": Hog AI 4 against an opponent in its head that punishes, and both sides played on for 15 s.
        "sharp": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=0.5,opponent=sharp" + WIDE,
        "far": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=0.5,far=300" + WIDE,
        "sharp_far": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=0.5,opponent=sharp,far=300" + WIDE,
        "snipe": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1,siege=160,exposed=1,king=2,runner=1,paid=1,bank=0.5,opponent=snipe" + WIDE,
        "edge_send_bell": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,bell=1",
        "edge_send_full": LOOK + ",horizon=60,hold=1,edge=0.5,send=0.5,edge_double=1",
        # The price of the last elixir (decision_hold, ``last``), on the winner of round 2.
        "edge_last025": LOOK + ",horizon=60,hold=1,edge=0.5,last=0.25",
        "edge_last05": LOOK + ",horizon=60,hold=1,edge=0.5,last=0.5",
        "edge_last1": LOOK + ",horizon=60,hold=1,edge=0.5,last=1",
        "look_last05": LOOK + ",horizon=60,hold=1,last=0.5",
        "look_edge1": LOOK + ",horizon=60,hold=1,edge=1",
        "lead_cross": LOOK + ",horizon=60,hold=1,score=lead,crossing=110",
        # Combinations of the best four of round 1 (docs/AI.md).
        "lead_edge": LOOK + ",horizon=60,hold=1,score=lead,edge=0.5",
        "lead_hog": LOOK + ",horizon=60,hold=1,score=lead,hog=1",
        "lead_edge_hog": LOOK + ",horizon=60,hold=1,score=lead,edge=0.5,hog=1",
        "lead_edge_hog_hold2": LOOK + ",horizon=60,hold=2,score=lead,edge=0.5,hog=1"}


#: The weights that ``mixes`` varies together: name -> (lowest, highest, the /play value).
WEIGHTS = {"units": (0.5, 1.5, 1.0), "hold": (0.0, 3.0, 1.0), "edge": (0.0, 1.5, 0.0),
           "send": (0.0, 1.0, 0.0), "guard": (0.0, 1.0, 0.0), "siege": (0, 160, 0)}
MIXES = 24


def mixes():
    """name -> {weight: value}: each weight evenly spread over its range (a Latin hypercube), so one
    set of games tells what every weight does."""
    rng = seeded([2026, 1216, 77])
    cols = {w: rng.permutation(MIXES) for w in WEIGHTS}
    out = {}
    for i in range(MIXES):
        v = {w: round(lo + (hi - lo) * (cols[w][i] + 0.5) / MIXES, 2) for w, (lo, hi, _) in WEIGHTS.items()}
        v["siege"] = 160 if cols["siege"][i] % 2 else 0
        out["mix%02d" % i] = v
    return out


def settings(later=False):
    """name -> spec. ``look`` is the player on /play today."""
    s = {BASE: LOOK + ",horizon=60,hold=1"}
    for name, extra in {
            "look_h40": "horizon=40,hold=1", "look_h80": "horizon=80,hold=1", "look_h100": "horizon=100,hold=1",
            "look_g2": "horizon=60,hold=1,guesses=2", "look_g4": "horizon=60,hold=1,guesses=4",
            "look_units05": "horizon=60,hold=1,units=0.5", "look_units075": "horizon=60,hold=1,units=0.75",
            "look_units13": "horizon=60,hold=1,units=1.3",
            "look_hold0": "horizon=60", "look_hold2": "horizon=60,hold=2",
            "look_hog1": "horizon=60,hold=1,hog=1", "look_edge05": "horizon=60,hold=1,edge=0.5",
            "look_habits": "horizon=60,hold=1,opponent=habits", "look_pro": "horizon=60,hold=1,opponent=pro",
            "look_lead": "horizon=60,hold=1,score=lead",
            "look_ask2": "horizon=60,hold=1,ask_every=2"}.items():
        s[name] = LOOK + "," + extra
    for name, extra in {
            "deep_a0": "deep=260,deep_guesses=1", "deep_a015": "deep=260,deep_guesses=1,attack=0.15",
            "deep_a03": "deep=260,deep_guesses=1,attack=0.3", "deep_a06": "deep=260,deep_guesses=1,attack=0.6",
            "deep_a1": "deep=260,deep_guesses=1,attack=1",
            "deep_r06": "deep=260,deep_guesses=1,attack=0.6,read=1", "deep_r1": "deep=260,deep_guesses=1,attack=1,read=1",
            "deep_r15": "deep=260,deep_guesses=1,attack=1.5,read=1",
            "deep160_r06": "deep=160,deep_guesses=1,attack=0.6,read=1",
            "deep360_r06": "deep=360,deep_guesses=1,attack=0.6,read=1",
            "deep_r06_g2": "deep=260,deep_guesses=2,attack=0.6,read=1",
            "deep_r06_sw1": "deep=260,deep_guesses=1,attack=0.6,read=1,switch=1",
            "deep_r06_sw02": "deep=260,deep_guesses=1,attack=0.6,read=1,switch=0.2",
            "deep_r06_d2": "deep=260,deep_guesses=1,attack=0.6,read=1,danger=2"}.items():
        s[name] = THINK + "," + extra
    if later:
        s.update(LATE)
        s.update({n: LOOK + ",horizon=60," + ",".join("%s=%g" % kv for kv in v.items()) for n, v in mixes().items()})
        # NAME_cross: the same player that looks further while something crosses the river.
        s.update({n + "_cross": v + ",crossing=110" for n, v in list(s.items())
                  if v.startswith(LOOK) and "crossing" not in v and n + "_cross" not in s})
    return s


def jobs(round_, first, last, names, hog):
    """The games of blocks first..last-1, block by block, so a stopped run is still paired."""
    specs = settings(later=True)
    if round_ != "1":
        return wide(round_, first, last, names, hog, specs)
    tag = 1
    out = []
    for i in range(first, last):
        seed = int(seeded([2026, 1216, tag, i]).integers(1, 2 ** 31))
        bots = [("hard", "hard_bait:" + HARD), ("hard", "hard_xbow:" + HARD)] + \
               [("pro-blind", GENERAL[(i * 2 + k) % 4]) for k in (0, 1)]
        for j, (suite, bot) in enumerate(bots):
            for n in names:
                out.append((n, specs[n], bot, seed, ((i if j < 2 else i // 2) + j) % 2, None, suite, None, None, 0, hog, False, None))
    return out


def wide(round_, first, last, names, hog, specs):
    """The blocks from round 2 on: all decks in turn, with evolutions."""
    tag = {"final": 900, "weights": 800, "elixir": 700, "elixir2": 701, "wide": 702, "wide2": 703, "care": 704, "bank": 705, "mini": 706, "mini2": 707}.get(round_) or int(round_)
    n_decks = len(V.every_deck())
    out = []
    for i in range(first, last):
        for j in range(4):
            seed = int(seeded([2026, 1216, tag, i, j]).integers(1, 2 ** 31))
            if j == 3:
                bot, suite, deck = ("hard_bait:", "hard_xbow:")[i % 2] + HARD, "hard-evo", None
            else:
                bot = "hard_any:" + HARD if j < 2 else GENERAL[i % 4]
                again, at = divmod(3 * i + j, n_decks)
                suite, deck = "all", int(seeded([2026, 1216, tag, 5, again]).permutation(n_decks)[at])
            if round_.startswith("mini"):                         # only bots that punish; every other game is Log Bait
                if j % 2:
                    bot, suite, deck = "hard_bait:" + HARD + "+sharp=1", "hard-evo", None
                else:
                    bot = "hard_any:" + HARD + "+sharp=1"
                if round_ == "mini2":
                    bot += "+lead=2"
            for n in names:
                out.append((n, specs[n], bot, seed, (i // 4 + i + j) % 2, None, suite, None, None, 0, hog, False, deck))
    return out


def key(r):
    return r["bot"].partition(":")[0], r["seed"], r["team"]


def _game(job):
    return dict(V.game(job), hog=job[10])


def _pin(cpus, turn):
    """Each worker keeps one processor: on a machine with many cores, moving about costs more than half."""
    if cpus:
        with turn.get_lock():
            at, turn.value = turn.value, turn.value + 1
        os.sched_setaffinity(0, {cpus[at % len(cpus)]})


def cpu_list(text):
    """"0-95,192" -> [0, ..., 95, 192]."""
    ends = [[int(x) for x in part.split("-")] for part in text.split(",")] if text else []
    return [c for e in ends for c in range(e[0], e[-1] + 1)]


def fit(table):
    """Least squares over all mixes: points of a game = the game itself + slope x each weight."""
    import numpy as np
    vals, names = mixes(), list(WEIGHTS)
    span = np.array([WEIGHTS[w][1] - WEIGHTS[w][0] for w in names], float)
    games = defaultdict(list)
    for n in vals:
        for k, r in table.get(n, {}).items():
            games[k].append(([vals[n][w] for w in names], points(r)))
    X, y = [], []
    for rows in games.values():
        if len(rows) < 2:
            continue
        a, b = np.array([r[0] for r in rows], float) / span, np.array([r[1] for r in rows])
        X.append(a - a.mean(0))
        y.append(b - b.mean())
    n, X, y = len(X), np.concatenate(X), np.concatenate(y)
    inv = np.linalg.inv(X.T @ X)
    slope = inv @ X.T @ y
    res = y - X @ slope
    # Games of one mix are alike in ways the slopes miss, so this interval is a little too narrow.
    se = np.sqrt(np.diag(inv) * (res @ res) / max(len(y) - n - len(names), 1))
    print("%d boards, %d games. Points gained from the lowest to the highest value of each weight:" % (n, len(y)))
    for w, s, e in zip(names, slope, se):
        print("  %-6s %s to %s: %+.3f +/- %.3f" % (w, WEIGHTS[w][0], WEIGHTS[w][1], s, 1.96 * e))
    return dict(zip(names, slope))


def by_deck(table, player=BASE):
    """Wins by opponent and by card in the opposing deck, weakest first."""
    cards, bots = defaultdict(list), defaultdict(list)
    for (bot, *_), r in table[player].items():
        bots[bot].append(r["score"])
        for c in filter(None, r.get("deck", "").split(",")):
            cards[c].append(r["score"])
    for title, d, least in (("opponent", bots, 1), ("card in their deck", cards, 5)):
        print("\n%s: %s" % (player, title))
        for k, v in sorted(d.items(), key=lambda kv: st.mean(kv[1])):
            if len(v) >= least:
                print("  %-22s %5.1f of %d" % (k, sum(v), len(v)))


def read(paths):
    table = defaultdict(dict)
    for p in paths:
        with open(p, encoding="utf8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:                    # the line being written when it stopped
                    continue
                table[r["player"]][key(r) + (r["hog"],)] = r
    return table


def points(r):
    """Ranking in the rounds: the win, and a third of the crown difference."""
    return r["score"] + (r["crowns"] - r["crowns_lost"]) / 3.0


def mean_ci(d):
    return st.mean(d), (1.96 * st.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else float("nan"))


def sign_p(up, down):
    n = up + down
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(up, down) + 1)) / 2 ** n) if n else 1.0


def rank(table, base=BASE, only=None):
    rows = []
    for name, games in table.items():
        ks = [k for k in games if k in table[base] and (only is None or only(k))]
        if len(ks) < 2:
            continue
        a, b = [games[k] for k in ks], [table[base][k] for k in ks]
        up = sum(x["score"] > y["score"] for x, y in zip(a, b))
        down = sum(x["score"] < y["score"] for x, y in zip(a, b))
        diff = {m: mean_ci([x[m] - y[m] for x, y in zip(a, b)]) for m in ("score", "tower_damage", "hog_damage")}
        diff["points"] = mean_ci([points(x) - points(y) for x, y in zip(a, b)])
        rows.append((diff["points"][0], name, len(ks), sum(x["score"] for x in a), sum(y["score"] for y in b),
                     up, down, diff))
    return sorted(rows, reverse=True)


def show(rows):
    print("%-15s %5s %11s %9s %6s  %-15s %-15s %-13s" % (
        "player", "games", "wins v base", "up/down", "p", "points", "tower dmg taken", "Hog damage"))
    for _, name, n, a, b, up, down, d in rows:
        print("%-15s %5d %5g v %-4g %4d/%-4d %6.3f  %+.3f +/- %.3f %+5.0f +/- %-5.0f %+5.0f +/- %-5.0f" % (
            name, n, a, b, up, down, sign_p(up, down), *d["points"], *d["tower_damage"], *d["hog_damage"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("run", "rank", "fit", "decks"))
    ap.add_argument("files", nargs="*")
    ap.add_argument("--round", default="1")
    ap.add_argument("--blocks", default="0-10")
    ap.add_argument("--players", default=None, help="names with commas (the base always plays); default: all")
    ap.add_argument("--hog", default="28", choices=("28", "26"))
    ap.add_argument("--procs", type=int, default=6)
    ap.add_argument("--cpus", default="", help="pin the workers to these processors, as in 0-95 (Linux)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--keep", type=int, default=0)
    ap.add_argument("--base", default=BASE, help="the player the others are compared with")
    a = ap.parse_args()
    if a.what == "fit":
        return fit(read(a.files))
    if a.what == "decks":
        return [by_deck(read(a.files), p) for p in (a.players or BASE).split(",")]
    if a.what == "rank":
        table = read(a.files)
        rows = rank(table, a.base)
        show(rows)
        for label, only in (("tough bots", lambda k: k[0].startswith("hard")),
                            ("general bots", lambda k: not k[0].startswith("hard"))):
            print("\n" + label)
            show(rank(table, a.base, only))
        if a.keep:
            print("\nkeep:", ",".join([r[1] for r in rows if r[1] != a.base][:a.keep]))
        return
    every = settings()
    if a.players == "mixes":
        a.players = ",".join(mixes())
    names = [a.base] + [n for n in (a.players.split(",") if a.players else every) if n != a.base]
    for n in names:
        D.make_player(settings(later=True)[n])           # fail on a typo before any game
    first, last = (int(x) for x in a.blocks.split("-"))
    todo = jobs(a.round, first, last, names, a.hog)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    done = read([a.out]) if os.path.exists(a.out) else {}
    todo = [j for j in todo if (j[2].partition(":")[0], j[3], j[4], j[10]) not in done.get(j[0], {})]
    print("%d players, %d games to play" % (len(names), len(todo)), flush=True)
    t0 = time.time()
    ctx = mp.get_context("spawn")
    with ctx.Pool(a.procs, _pin, (cpu_list(a.cpus), ctx.Value("i", 0))) as pool, open(a.out, "a", encoding="utf8") as f:
        for r in pool.imap_unordered(_game, todo):
            f.write(json.dumps(r) + "\n")
            f.flush()
    print("done in %.0f min" % ((time.time() - t0) / 60))


if __name__ == "__main__":
    main()
