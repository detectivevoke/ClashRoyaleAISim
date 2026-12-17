"""Round-robin league of the scripted opponents (and optionally a PPO checkpoint).

Every pair of players meets ``--games`` times. Game ``g`` of a pair is a pure
function of ``(--seed, pair, g)``: its seed, its deck (both sides play the same
deck from ``--decks``, cycled per game) and the seat (``g % 2``, so each player
takes each side equally often). Results do not depend on ``--jobs``.

Reports the score matrix (row's score against column, a draw counting half),
and Elo-style ratings: the Bradley-Terry maximum-likelihood fit of all games on
the 400-point logistic scale, anchored so ``random`` is 0 (else the mean is 0).
One virtual draw per pair keeps a perfect record finite.

    python tools/bot_league.py                                  # the default ladder
    python tools/bot_league.py --games 24 --jobs 2 --json runs/league.json
    python tools/bot_league.py --bots random,defender --checkpoint runs/ppo1/ckpt_latest.pt
        (a checkpoint needs torch: run it with the vision venv)

Every game runs with ``strict=True`` on the row player's seat and a legality
check on the other, so an illegal action by any player fails loudly
(``illegal`` in the summary must be 0).
"""

import argparse
import itertools
import json
import math
import multiprocessing as mp
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

from crsim.rl import bots as _bots  # noqa: E402

DEFAULT_BOTS = ("random", "cycle", "defender", "beatdown", "chip", "mixed")
CKPT_PREFIX = "ckpt:"


def _policy(name):
    if name.startswith(CKPT_PREFIX):
        return CheckpointPolicy(name[len(CKPT_PREFIX):])
    return _bots.make_bot(name)


class CheckpointPolicy:
    """A trained ``ppo`` checkpoint as an ``env.Policy`` (greedy, CPU)."""

    def __init__(self, path):
        self.path = path
        self.model = None

    def reset(self, seed=None):
        pass

    def act(self, obs, mask, ctx):
        import torch
        from crsim.rl import obs as _obs
        from crsim.rl.ppo import load_policy
        if self.model is None:
            torch.set_num_threads(1)
            self.model = load_policy(self.path, "cpu")
        feat, cards, m = _obs.pack(obs)
        with torch.no_grad():
            a, _, _ = self.model.act(torch.as_tensor(feat[None]), torch.as_tensor(cards[None]),
                                     torch.as_tensor(m[None]), greedy=True)
        return int(a[0])


def schedule(players, games, decks, seed):
    """[(i, j, game, seed, deck_name, seat)] for every pair i < j."""
    out = []
    for p, (i, j) in enumerate(itertools.combinations(range(len(players)), 2)):
        for g in range(games):
            out.append((i, j, g, seed * 1_000_003 + p * 1009 + g, decks[g % len(decks)], g % 2))
    return out


def _run(job):
    players, (i, j, g, game_seed, deck_name, seat), max_ticks = job
    deck = _bots.DECKS[deck_name]
    t0 = time.perf_counter()
    r = _bots.play_match(_policy(players[i]), _policy(players[j]), seed=game_seed,
                         decks=(deck, deck), agent_team=seat, max_ticks=max_ticks)
    r.update(i=i, j=j, game=g, seed=game_seed, deck=deck_name, seat=seat,
             wall=time.perf_counter() - t0)
    return r


def score_matrix(n, results):
    """(score[i][j], games[i][j]): row i's points against column j (a draw is half)."""
    pts = [[0.0] * n for _ in range(n)]
    cnt = [[0] * n for _ in range(n)]
    for r in results:
        i, j, o = r["i"], r["j"], r["outcome"]
        s = 1.0 if o == 1 else 0.5 if o == 0 else 0.0
        pts[i][j] += s
        pts[j][i] += 1.0 - s
        cnt[i][j] += 1
        cnt[j][i] += 1
    return pts, cnt


def bradley_terry(pts, cnt, anchor=None, iters=2000, prior=0.5):
    """Elo-scale ratings maximising the logistic likelihood of the scores.

    ``prior`` adds that many points each way (one virtual draw) to every pair
    that met, so a 100% record stays finite. ``anchor`` (an index) is pinned to
    0; else the ratings average 0.
    """
    n = len(pts)
    w = [[pts[i][j] + (prior if cnt[i][j] else 0.0) for j in range(n)] for i in range(n)]
    m = [[cnt[i][j] + (2 * prior if cnt[i][j] else 0.0) for j in range(n)] for i in range(n)]
    gamma = [1.0] * n
    for _ in range(iters):
        new = []
        for i in range(n):
            wins = sum(w[i])
            denom = sum(m[i][j] / (gamma[i] + gamma[j]) for j in range(n) if j != i and m[i][j])
            new.append(wins / denom if denom > 0 else gamma[i])
        g = math.exp(sum(math.log(max(x, 1e-300)) for x in new) / n)
        new = [x / g for x in new]
        done = max(abs(a - b) for a, b in zip(new, gamma)) < 1e-12
        gamma = new
        if done:
            break
    elo = [400.0 * math.log10(max(x, 1e-300)) for x in gamma]
    shift = elo[anchor] if anchor is not None else sum(elo) / n
    return [e - shift for e in elo]


def league(players, games=12, decks=("hog", "giant"), seed=0, jobs=1, max_ticks=7200,
           progress=None):
    jobs_list = [(players, s, max_ticks) for s in schedule(players, games, decks, seed)]
    t0 = time.perf_counter()
    if jobs > 1:
        with mp.get_context("spawn").Pool(jobs) as pool:
            results = []
            for k, r in enumerate(pool.imap_unordered(_run, jobs_list, chunksize=1)):
                results.append(r)
                if progress:
                    progress(k + 1, len(jobs_list))
    else:
        results = []
        for k, job in enumerate(jobs_list):
            results.append(_run(job))
            if progress:
                progress(k + 1, len(jobs_list))
    results.sort(key=lambda r: (r["i"], r["j"], r["game"]))
    n = len(players)
    pts, cnt = score_matrix(n, results)
    anchor = players.index("random") if "random" in players else None
    elo = bradley_terry(pts, cnt, anchor=anchor)
    return {"players": list(players), "games_per_pair": games, "decks": list(decks), "seed": seed,
            "score": pts, "games": cnt, "elo": elo, "results": results,
            "illegal": sum(sum(r["illegal"]) for r in results),
            "draws": sum(1 for r in results if r["outcome"] == 0),
            "wall_s": round(time.perf_counter() - t0, 1)}


def format_report(rep):
    players, pts, cnt, elo = rep["players"], rep["score"], rep["games"], rep["elo"]
    n = len(players)
    width = max(8, max(len(p) for p in players) + 1)
    lines = ["Score of row vs column (wins + draws/2 over games; %d games per pair, decks %s, seed %d)"
             % (rep["games_per_pair"], ",".join(rep["decks"]), rep["seed"]), ""]
    lines.append(" " * width + "".join(p[:8].rjust(9) for p in players) + "   total")
    for i in range(n):
        cells = []
        for j in range(n):
            cells.append("        -" if i == j else ("%9.2f" % (pts[i][j] / cnt[i][j]) if cnt[i][j] else "        ."))
        tot = sum(pts[i]) / max(sum(cnt[i]), 1)
        lines.append(players[i].ljust(width) + "".join(cells) + "   %.2f" % tot)
    lines += ["", "Ratings (Bradley-Terry, Elo scale%s)" % (", random = 0" if "random" in players else ""), ""]
    for rank, i in enumerate(sorted(range(n), key=lambda k: -elo[k]), 1):
        lines.append("%2d. %-*s %7.0f   score %.2f" % (rank, width, players[i], elo[i],
                                                       sum(pts[i]) / max(sum(cnt[i]), 1)))
    lines += ["", "games %d, draws %d, illegal actions %d, wall %.0f s"
              % (len(rep["results"]), rep["draws"], rep["illegal"], rep["wall_s"])]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--bots", default=",".join(DEFAULT_BOTS),
                    help="comma list of players: %s, random, cycle, noop" % ", ".join(_bots.BOT_NAMES))
    ap.add_argument("--checkpoint", action="append", default=[],
                    help="add a ppo checkpoint as a player (repeatable; needs torch)")
    ap.add_argument("--games", type=int, default=12, help="games per pair")
    ap.add_argument("--decks", default="hog,giant", help="decks from crsim.rl.bots.DECKS: %s"
                    % ",".join(_bots.DECKS))
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--max-ticks", type=int, default=7200)
    ap.add_argument("--json", default=None, help="write the full report (with every game) here")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    players = [p.strip() for p in args.bots.split(",") if p.strip()]
    players += [CKPT_PREFIX + c for c in args.checkpoint]
    decks = [d.strip() for d in args.decks.split(",") if d.strip()]
    for d in decks:
        if d not in _bots.DECKS:
            raise SystemExit("unknown deck %r (choose from %s)" % (d, ", ".join(_bots.DECKS)))
    for p in players:
        if not p.startswith(CKPT_PREFIX):
            _bots.make_bot(p)   # validates the name

    def progress(k, total):
        if not args.quiet and (k == total or k % 10 == 0):
            print("  %d/%d games" % (k, total), file=sys.stderr, flush=True)

    rep = league(players, args.games, decks, args.seed, args.jobs, args.max_ticks, progress)
    print(format_report(rep))
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w") as f:
            json.dump(rep, f, indent=1)
    return rep


if __name__ == "__main__":
    main()
