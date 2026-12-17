"""How well does the simulated opponent predict the real one? Scores ``SearchConfig.opponent``
models on games: same positions, same samples, our own side's real plays replayed in the fork.

    python tools/opponent_score.py [--models script,habits] [--suite counter|ladder] [--games 12]

A game is played first (``--me`` against each bot in turn). It is then run again, and every
``--every`` seconds each model plays the opponent for 12 s on ``--samples`` forks. Only the
opponent differs from what really happened, so every error is the model's. Reported for the next 1,
3 and 6 s:

* ``plays``   mean number of opponent plays, real and predicted;
* ``time``    Brier score of "it plays within this time" (lower is better; ``base`` always
              says the average rate);
* ``card``    F1 of the cards played (as multisets, per sample);
* ``place``   the same, counting a card only if it lands within 3 tiles of the real one;
* ``value``   mean absolute error of the score the lookahead would read there (3, 6 and 12 s).

The decks are hidden from the guesser unless ``--known``.
"""
import argparse
import collections
import json
import math
import multiprocessing as mp
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import numpy as np
from crsim import env as _env
from crsim.rl import az_loop as L
from crsim.rl import bots as B
from crsim.rl import decision as D
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.rl.opponent import WatchingTracker
from crsim.seeding import rng as seeded

WINDOWS = (20, 60, 120)
VALUES = (60, 120, 240)
END = max(WINDOWS + VALUES)


class _Recorder(_env.Policy):
    def __init__(self, inner):
        self.inner, self.actions = inner, []

    def reset(self, seed=None):
        self.inner.reset(seed)
        self.actions = []

    def act(self, obs, mask, ctx):
        self.actions.append(int(self.inner.act(obs, mask, ctx)))
        return self.actions[-1]


def _matched(real, guess, near):
    """Plays of ``guess`` that match one of ``real`` (card, and place if ``near``)."""
    left, n = list(real), 0
    for k, x, y in guess:
        for r in left:
            if r[0] == k and (not near or math.hypot(r[1] - x, r[2] - y) <= 3000):
                left.remove(r)
                n += 1
                break
    return n


def _theirs(plays, them, start, window):
    return [(H.card_key(p[2]), p[3], p[4]) for p in plays
            if p[1] == them and start <= p[0] // 50 < start + window]


def game(job):
    bot, seed, team, suite, me, models, every, samples, known = job
    if suite == "ladder":
        with open(os.path.join(os.path.dirname(S.__file__), "data", "ladder_decks.json"), encoding="utf8") as f:
            pool = [tuple(d["cards"]) for d in json.load(f)["decks"]]
        make, deck = (lambda: B.make_bot(bot)), pool[int(seeded([seed, 5]).integers(len(pool)))]
    else:
        make = dict(L.counter_bots())[bot]
        deck = make().deck
    S._DECKS = None
    if not known:
        S.forget_deck(deck)
    decks = (L.HOG_2_8, deck) if team == 0 else (deck, L.HOG_2_8)
    player = _Recorder(L._new_expert(seed) if me == "rules" else D.make_player(me))
    _, _, env = L.play_game(player, make(), seed, team, decks)
    log, last, them = list(env.bridge.battle.plays), env.bridge.battle.tick, 1 - team

    env = _env.CrsimEnv(decks=decks, opponent=make(), agent_team=team, max_ticks=7200,
                        levels=(11, 11), king_levels=(11, 11))
    env.reset(seed=seed)
    expert, rows, waiting = L._new_expert(seed), [], []
    expert.tracker = WatchingTracker(team)                  # script reads nothing beyond the plain one
    for step, action in enumerate(player.actions):
        battle, ctx = env.bridge.battle, env._contexts[team]
        expert._track(ctx)
        tick = battle.tick
        for w in [w for w in waiting if w[0] == tick]:
            real = S.leaf_value(battle, team, w[2], S.SearchConfig())
            for name, values in w[3].items():
                w[4]["models"][name]["value"][str(w[1])] = float(np.mean([abs(v - real) for v in values[w[1]]]))
            waiting.remove(w)
        if tick >= 100 and step % (every * 4) == 0 and tick + END < last:
            base = S.score_state(battle, team)
            row = {"bot": bot, "seed": seed, "tick": tick, "models": {},
                   "elixir_error": expert.tracker.elixir - battle.sides[them].elixir / 10000.0,
                   "real": {str(w): len(_theirs(log, them, tick, w)) for w in WINDOWS}}
            ours = collections.defaultdict(list)
            for p in log:
                if p[1] == team and tick <= p[0] // 50 < tick + END:
                    ours[p[0] // 50].append(p)
            values = {}
            for name in models:
                cfg, out, t0 = S.SearchConfig(opponent=name), collections.defaultdict(float), time.perf_counter()
                values[name] = collections.defaultdict(list)
                for g in range(samples):
                    fork = env.bridge.fork()
                    b = fork.battle
                    model = S.determinise(fork, team, expert.tracker, seeded([seed, tick, g]), cfg, 11)
                    for t in range(END):
                        if b.game_over:
                            break
                        for p in ours.get(b.tick, ()):
                            b.play_card(team, *p[2:5])
                        if t % 5 == 0:
                            model.act(b)
                        b.step()
                        if t + 1 in VALUES:
                            values[name][t + 1].append(S.leaf_value(b, team, base, cfg))
                    for v in VALUES[len(VALUES) - sum(len(values[name][v]) <= g for v in VALUES):]:
                        values[name][v].append(S.leaf_value(b, team, base, cfg))    # the game is over
                    for w in WINDOWS:
                        real, guess = _theirs(log, them, tick, w), _theirs(b.plays, them, tick, w)
                        out["n%d" % w] += len(guess) / samples
                        out["any%d" % w] += bool(guess) / samples
                        out["card%d" % w] += _matched(real, guess, False) / samples
                        out["place%d" % w] += _matched(real, guess, True) / samples
                row["models"][name] = {**out, "value": {}, "ms": 1e3 * (time.perf_counter() - t0) / samples}
            for v in VALUES:
                waiting.append((tick + v, v, base, values, row))
            rows.append(row)
        env.step(action)
    return rows


def table(rows, models):
    out = ["| Model | Window | Plays real | predicted | Time (Brier) | base | Card F1 | Card+place F1 |", "|---" * 8 + "|"]
    for w in WINDOWS:
        n = np.array([r["real"][str(w)] for r in rows], dtype=float)
        rate = np.mean(n > 0)
        for m in models:
            x = {k: np.array([r["models"][m].get("%s%d" % (k, w), 0.0) for r in rows]) for k in ("n", "any", "card", "place")}
            total = n.sum() + x["n"].sum()
            out.append("| %s | %d s | %.2f | %.2f | %.3f | %.3f | %.3f | %.3f |" % (
                m, w // 20, n.mean(), x["n"].mean(), np.mean((x["any"] - (n > 0)) ** 2), rate * (1 - rate),
                2 * x["card"].sum() / total, 2 * x["place"].sum() / total))
    out += ["", "| Model | " + " | ".join("value error %d s" % (v // 20) for v in VALUES) + " | ms per 12 s |",
            "|---" * (len(VALUES) + 2) + "|"]
    for m in models:
        cells = ["%.3f" % np.mean([r["models"][m]["value"][str(v)] for r in rows if str(v) in r["models"][m]["value"]])
                 for v in VALUES]
        out.append("| %s | %s | %.0f |" % (m, " | ".join(cells), np.mean([r["models"][m]["ms"] for r in rows])))
    err = np.array([r["elixir_error"] for r in rows])
    out.append("\n%d positions; the public elixir count is off by %+.2f on average, %.2f RMS" % (
        len(rows), err.mean(), math.sqrt(np.mean(err ** 2))))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--models", default="script,habits")
    ap.add_argument("--suite", default="counter", choices=("counter", "ladder"))
    ap.add_argument("--games", type=int, default=12)
    ap.add_argument("--seed", type=int, default=4000)
    ap.add_argument("--me", default="rules", help="rules, or a decision player spec")
    ap.add_argument("--every", type=int, default=3, help="seconds between positions")
    ap.add_argument("--samples", type=int, default=4)
    ap.add_argument("--known", action="store_true", help="the guesser may know the deck")
    ap.add_argument("--procs", type=int, default=2)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    models = a.models.split(",")
    bots = list(B.BOT_NAMES) if a.suite == "ladder" else [n for n, _ in L.counter_bots()]
    jobs = [(bots[g % len(bots)], a.seed + g, (g // len(bots)) % 2, a.suite, a.me, models, a.every, a.samples, a.known)
            for g in range(a.games)]
    with mp.get_context("spawn").Pool(a.procs) as pool:
        rows = [r for part in pool.imap_unordered(game, jobs) for r in part]
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
    print(table(rows, models))


if __name__ == "__main__":
    main()
