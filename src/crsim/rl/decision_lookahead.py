"""Longer predictions for the decision player (docs/AI.md, Phase 3).

``add_deep_lookahead`` has the contract of ``decision.add_lookahead``: it fills
``option.outcome`` from exact forks of the battle, every option meets the same sampled
opponents, the play lands after ``delay_ticks``, and nothing hidden is read. It adds
(``decision.DecisionConfig`` fields; with all at their defaults it gives the same outcomes):

``follow``       our side after the option: ``idle`` (plays nothing) or ``rules`` (the rules
                 expert plays our hand on the fork once per question interval, from the
                 fork's observation and public play log).
``score_every``  score at every multiple of this many ticks and average (0: the end only).
``score``        ``basic`` or ``strategic`` (search.strategic_terms: the lead over the
                 *sampled* elixir, our Hog cycle, the counters in the *sampled* hand) or ``lead``
                 (``basic`` minus the change in the *sampled* elixir: basic counts the troops they
                 play as their gain and forgets that they paid for them). ``cost`` and ``pro``
                 change only what a unit is worth (crsim.rl.leaf_values), so they also work in
                 ``decision.add_lookahead``, with ``siege`` and over processes.
``deep``         second stage: the best ``top`` options run on from ``horizon`` to ``deep``
                 ticks, with ``deep_guesses`` opponents each if that is more than
                 ``guesses``. The selector only picks among them.
"""

import copy

import numpy as np

from crsim import env as _env
from crsim.rl import decision as D
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng


def wanted(cfg):
    return bool(cfg.follow != "idle" or cfg.score_every or cfg.score in ("strategic", "lead") or cfg.deep)


def check(cfg):
    if cfg.follow not in ("idle", "rules") or cfg.score not in ("basic", "strategic", "lead") + S.PRICED:
        raise ValueError("follow must be idle or rules, score basic, strategic, lead, cost or pro")
    if wanted(cfg) and cfg.horizon <= 0:
        raise ValueError("the lookahead settings need horizon > 0")
    if cfg.score_every < 0 or cfg.score_every % 5 or (cfg.deep and cfg.horizon % 5):
        raise ValueError("score_every, and horizon with deep, must be multiples of 5 ticks")
    if cfg.deep and (cfg.deep <= cfg.horizon or cfg.top < 1):
        raise ValueError("deep must be beyond horizon, and top at least 1")


def explain(cfg):
    """What a model must know about the numbers beyond LOOKAHEAD_INSTRUCTIONS."""
    out = ""
    if cfg.follow == "rules":
        out += " After the option, the simulation keeps playing our hand by simple rules."
    if cfg.score_every:
        out += " `balance` is the average over that time, not only its end."
    if cfg.deep:
        out += (" `seconds` is how far an option was simulated: only the most promising ones were "
                "simulated to the end. Prefer those.")
    return out


class _Run:
    """One option against one sampled opponent, on its own fork; can be run further later."""

    def __init__(self, env, team, expert, action, rng, cfg, scfg, delay_ticks, every, then=None):
        self.env, self.team, self.cfg, self.scfg, self.every = env, team, cfg, scfg, every
        self.fork = env.bridge.fork()
        battle = self.fork.battle
        self.model = S.determinise(self.fork, team, expert.tracker, rng, scfg, expert.level)
        self.base = S.score_state(battle, team)
        if cfg.score == "strategic":
            self.base["strategic"] = S.strategic_terms(battle, team, self.model)
        if cfg.score in ("lead", "pro"):
            self.base["their_elixir"] = self.model.elixir
        self.towers = D._tower_hp(battle, team), D._tower_hp(battle, 1 - team)
        self.t, self.values = 0, {}
        self.me = self._expert(expert, battle) if cfg.follow == "rules" else None
        S._advance(self.fork, self.model, delay_ticks)
        S._apply(env, self.fork, team, action)
        if then:
            S._apply(env, self.fork, team, then)

    @staticmethod
    def _expert(expert, battle):
        """A private copy of the rules expert whose tracker goes on from the fork's play log."""
        me = copy.copy(expert)
        me.events, me.decision_ms, me.search_ms = [], [], []
        if expert.tracker is not None:
            me.tracker = copy.copy(expert.tracker)
            me.tracker.history = list(expert.tracker.history)
            me.tracker.battle_id = id(battle)
        return me

    def _follow(self):
        battle, me, team = self.fork.battle, self.me, self.team
        shell = S._shell(self.env, self.fork)
        shell._trackers = None                  # not the live env's
        ctx = _env.PolicyContext(shell, team)
        me._track(ctx)
        mask = shell.action_masks(team)
        if not mask[1:].any():
            return
        ours = [p for p in battle.plays if p[1] == team]       # the live player keeps no such notes
        me.opened = bool(ours)
        me.last_hog_tick = max((p[0] // 50 for p in ours if H.card_key(p[2]) == "HogRider"),
                               default=me.last_hog_tick)
        obs = shell._encode(self.fork.snapshot(), team)
        S._apply(self.env, self.fork, team, me.act(obs, mask, ctx))

    def to(self, end):
        """Run until ``end`` ticks after the play; (our damage, theirs, value)."""
        mark = self.cfg.score_every
        while self.t < end:
            if self.me is not None and self.t and self.t % self.every == 0:
                if not self.fork.battle.game_over:
                    self._follow()
            stop = min([end] + [self.t - self.t % n + n for n in (mark, self.me and self.every) if n])
            S._advance(self.fork, self.model, stop - self.t)
            self.t = stop
            if stop == end or (mark and stop % mark == 0):
                self.values[stop] = S.leaf_value(self.fork.battle, self.team, self.base, self.scfg,
                                                 self.model)
        b = self.fork.battle
        vals = [v for t, v in self.values.items() if t == end or (mark and t % mark == 0)]
        return (max(self.towers[0] - D._tower_hp(b, self.team), 0),
                max(self.towers[1] - D._tower_hp(b, 1 - self.team), 0), float(np.mean(vals)))


def _outcome(rows, cfg, seconds):
    ours, enemy, value = np.array(rows, dtype=float).T
    out = {"our_tower_damage": int(ours.mean()), "enemy_tower_damage": int(enemy.mean()),
           "balance": round(float(value.mean()), 2), "score": float(value.mean())}
    if len(rows) > 1:
        out["worst_balance"] = round(float(value.min()), 2)
    if cfg.deep:
        out["seconds"] = round(seconds / D.B.TICKS_PER_S, 1)
    return out


def add_deep_lookahead(env, team, expert, options, cfg, seed, delay_ticks=0, look=0):
    """Fill ``option.outcome`` for every option under ``cfg`` (a DecisionConfig). ``look``: ticks to
    look ahead on this board (``crossing``); 0: ``cfg.horizon``."""
    look = look or cfg.horizon
    scfg = S.SearchConfig(score=cfg.score, unit_weight=getattr(cfg, "units", 1.0),
                          opponent=getattr(cfg, "opponent", "script"))
    every = max(cfg.ask_every * env.frame_skip, 5)

    def run(o, g):
        return _Run(env, team, expert, o.action, _seeded_rng([seed, g]), cfg, scfg, delay_ticks, every,
                    o.then)

    keep = []
    for o in options:
        runs = [run(o, g) for g in range(cfg.guesses)]
        o.outcome = _outcome([r.to(look) for r in runs], cfg, look)
        if cfg.deep:
            keep.append((o, runs))
    if not cfg.deep:
        return
    keep.sort(key=lambda k: (-k[0].outcome["score"], -k[0].prior))
    for i, (o, runs) in enumerate(keep):
        if i >= cfg.top:
            o.outcome["score"] -= 3.0            # below every option that was run to the end
            continue
        runs += [run(o, g) for g in range(cfg.guesses, cfg.deep_guesses)]
        o.outcome = _outcome([r.to(cfg.deep) for r in runs], cfg, cfg.deep)
