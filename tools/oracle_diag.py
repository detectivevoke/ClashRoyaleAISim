"""DIAGNOSIS ONLY: does a perfect opponent model make a longer horizon pay?

The simulated opponent of the decision player is replaced by an oracle that CHEATS: it reads
the hidden state of the game. Nothing measured here says how strong a player is. The oracle
exists only in this file: no ``DecisionConfig`` setting, player spec or bot name reaches it, so
``tools/decision_eval.py`` cannot run it (test_opponent_model checks that).

    python tools/oracle_diag.py NAME=WHO/SPEC [...] [--per 8] [--procs 6] [--out FILE]

WHO is who plays the opponent inside the simulations:

``real``    the true opponent: a copy of the actual bot with its memory, hand and elixir
``hand``    the scripted model, dealt the true hand, cycle and elixir
``model``   the normal model (no cheating), through the same code path: the baseline

SPEC is a decision player (``lookahead:horizon=180,follow=rules``). Games, seeds and sides are
those of decision_eval's counter suite.
"""
import argparse
import copy
import json
import multiprocessing as mp
import os
import sys
import time
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import numpy as np
from crsim import env as _env
from crsim.rl import az_loop as L
from crsim.rl import decision as D
from crsim.rl import decision_lookahead as DL
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as seeded


class RealOpponent:
    """The actual opponent policy, acting on a fork with the side's real hand and elixir."""

    def __init__(self, env, fork, team):
        self.them = 1 - team
        self.policy = copy.deepcopy(env.opponent)
        self.shell = S._shell(env, fork)
        self.shell._trackers = copy.deepcopy(getattr(env, "_trackers", None))
        self.ctx = _env.PolicyContext(self.shell, self.them)
        self.fork = fork

    @property
    def elixir(self):
        return self.fork.battle.sides[self.them].elixir / 10000.0

    @property
    def hand(self):
        return [H.card_key(c) for c in self.fork.get_hand(self.them) if c]

    def act(self, battle):
        self.shell._last_masks = {}
        obs = self.shell._encode(self.fork.snapshot(), self.them)
        action = int(self.policy.act(obs, obs["action_mask"], self.ctx))
        if action and obs["action_mask"][action]:
            return S._apply(self.shell, self.fork, self.them, action)
        return False


def oracle(env, who):
    """A stand-in for ``search.determinise`` that gives the opponent ``who``."""
    normal = S.determinise

    def determinise(fork, team, tracker, rng, cfg, level=11):
        if who == "real":
            return RealOpponent(env, fork, team)
        model = normal(fork, team, tracker, rng, cfg, level)
        if who == "hand":
            side = env.bridge.battle.sides[1 - team]
            model.hand = [H.card_key(c) for c in env.bridge.get_hand(1 - team) if c]
            model.queue = [H.card_key(side.deck[i].name) for i in side.hand.queue]
            model.elixir = side.elixir / 10000.0
            fork.battle.sides[1 - team].elixir = side.elixir
        return model
    return determinise


class OraclePlayer(D.DecisionPlayer):
    who = "real"

    def decide(self, obs, ctx):
        with mock.patch.object(S, "determinise", oracle(ctx._env, self.who)), \
                mock.patch.object(DL, "wanted", lambda cfg: True):
            return super().decide(obs, ctx)


def make(spec):
    who, _, rest = spec.partition("/")
    if who not in ("real", "hand", "model"):
        raise ValueError("who must be real, hand or model, not %r" % who)
    name, _, settings = rest.partition(":")
    p = OraclePlayer(D.SELECTORS[name](), D.config_from_spec(settings))
    p.who, p.name = who, "ORACLE-%s:%s" % (who, rest)
    return p


def game(job):
    name, spec, bot, seed, team = job
    me, opp = make(spec), dict(L.counter_bots())[bot]()
    S._DECKS = None
    decks = (L.HOG_2_8, opp.deck) if team == 0 else (opp.deck, L.HOG_2_8)
    t0 = time.time()
    w, diff, _ = L.play_game(me, opp, seed, team, decks, max_ticks=7200)
    return {"oracle": spec.partition("/")[0], "player": name, "bot": bot, "seed": seed, "team": team,
            "score": 0.5 if w is None else float(w == team), "towers": round(diff if team == 0 else -diff, 3),
            "seconds": round(time.time() - t0, 1)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("players", nargs="+")
    ap.add_argument("--per", type=int, default=8)
    ap.add_argument("--procs", type=int, default=6)
    ap.add_argument("--out", default="runs/decision/oracle.jsonl")
    a = ap.parse_args()
    players = [p.split("=", 1) for p in a.players]
    for _, spec in players:
        make(spec)
    bots = [n for n, _ in L.counter_bots()]
    rng = seeded([11, 2026])                                    # decision_eval's seeds
    seeds = [int(rng.integers(1, 2 ** 31)) for _ in range(a.per)]
    jobs = [(n, s, b, seed, i % 2) for i, seed in enumerate(seeds) for b in bots for n, s in players]
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    rows = []
    with mp.get_context("spawn").Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for r in pool.imap_unordered(game, jobs):
            rows.append(r)
            f.write(json.dumps(r) + "\n")
            f.flush()
    print("ORACLE DIAGNOSIS, not playing strength")
    for n, spec in players:
        mine = [r for r in rows if r["player"] == n]
        print("%-10s %5.1f/%d = %3.0f%%  towers %+.2f  %4.0f s  %s" % (
            n, sum(r["score"] for r in mine), len(mine), 100 * np.mean([r["score"] for r in mine]),
            np.mean([r["towers"] for r in mine]), np.mean([r["seconds"] for r in mine]), spec))


if __name__ == "__main__":
    main()
