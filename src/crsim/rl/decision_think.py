"""A decision player that spends a budget of simulations where it matters. No model, no net.

``lookahead`` (decision.py) gives every option the same one simulation. This player starts
the same way and then goes on: more sampled opponents for the options that are close, our
follow-up or the opponent's best reply if asked for, and a deeper look at the closest two
or three. After every finished round there is a best move, so it can stop at any time.

Three parts, each with its own depth (ticks; 20 = 1 s):

* ``horizon``: the **fast loop**, on the board as it is now.
* ``deep`` (0: off): waiting and the best option of each card and lane are played on to
  ``deep`` ticks, for what the fast loop is too short to see. From ``horizon`` on, damage to
  our towers counts in full; damage to theirs and our troops across the river count
  ``attack`` times (with ``read``, times the chance that they have no answer to it). An option
  that leaves a danger of more than ``danger`` elixir is out, whatever it gains, unless we
  can still answer ``follow_at`` ticks later with what is left in hand and elixir. Changes the move only with
  ``overrule=1``, and by at least ``switch`` elixir.
* ``ponder`` (0: off): **prepared replies**. While nothing happens, the opponent's likely
  next plays (``cases`` cards x ``places`` places) are tried, with our ``replies`` best
  answers to each against ``ponder_guesses`` samples of the rest of its hand. When it does
  play, the nearest prepared case answers at once if the board still agrees.

This module is the deterministic half: ``ThinkPlayer`` runs the simulations in this process,
counted and not timed, so a game repeats exactly and many can run at once
(tools/decision_eval.py). ``decision_think_live`` runs the same search over processes
against the clock. A budget unit is 60 simulated ticks.

``decision.make_player("think:horizon=60,budget=64")``. Its own settings: ``ThinkConfig``.
Every other one is a setting of ``decision.DecisionConfig`` (``ties``, ``spots``, ``hold``,
``opponent``...) and goes through the same code: ``decision.offer`` makes the options,
``decision.correct`` adjusts the outcomes. So one round of thinking is the choice of
``lookahead`` with the same settings.

Hidden information: the opponent's hand and elixir are only ever those of
``search.determinise``. Its model needs ``hand``, ``elixir``, ``play(battle, card, x, y)`` and
``act(battle)``.
"""

import copy
import math
import time
from collections import namedtuple
from dataclasses import dataclass, field

import numpy as np

from crsim import env as _env
from crsim.bridge import Bridge
from crsim.rl import bots as B
from crsim.rl import decision as D
from crsim.rl import decision_afford as DA
from crsim.rl import decision_exposed
from crsim.rl import decision_hold as DH
from crsim.rl import decision_siege as DG
from crsim.rl import decision_far as DF
from crsim.rl import decision_vision as DV
from crsim.rl import leaf_values
from crsim.rl import search as S
from crsim.rl.decision_plan import _info
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

UNIT = 60                      # ticks in one budget unit
NEAR = 2500.0                  # a play this close to a prepared one is that play
DRIFT = 3000.0                 # a unit may have moved this far since the case was prepared


@dataclass
class ThinkConfig:
    budget: int = 0               # units per decision, counted before each round (0: the whole program)
    horizon: int = 60             # fast loop: depth
    stages: str = ""              # fast loop: the program, see parse_stages ("": AUTO)
    deep: int = 0                 # background loop: depth (0: off)
    deep_top: int = 8
    deep_guesses: int = 2
    deep_checks: int = 3          # dangerous options that are tried with an answer of ours
    overrule: bool = False        # may the deeper result change the move?
    danger: float = 1.0           # elixir; 12 is a whole tower
    attack: float = 0.0           # what later gains count
    read: bool = False            # times the chance that the opponent has no answer
    switch: float = 0.5           # elixir by which the deeper look must prefer another move
    ask: int = 20                 # ticks between decisions
    delay: int = 5                # ticks from the board a decision is made on to its play landing
    react: int = 0                # >0: an opponent play is answered this many ticks after it, at once
    react_budget: int = 0         # budget of such an answer (0: `budget`)
    ponder: int = 0               # prepared replies: depth (0: off)
    ponder_every: int = 20        # ticks between preparations (fixed-budget mode)
    cases: int = 4
    places: int = 3
    replies: int = 4
    ponder_guesses: int = 3
    pro: float = 0.0              # prepared replies: part of the guess that comes from strong players' games (push_prior)
    lead: int = 5                 # a case is prepared as if played this many ticks from now
    hit_delay: int = 1            # ticks from an opponent play to a prepared answer landing
    follow_at: int = 20           # when our follow-up lands, ticks after the option
    follow_top: int = 5           # follow-ups tried per option, and replies in an "r" stage
    # live only (decision_think_live)
    patience: int = 4             # ticks a play may wait for the later answers (``breadth``) to be in
    workers: int = 0              # processes (0: every thread but one)
    share: float = 0.6            # part of the workers that prepare replies once a first answer is in
    shared: D.DecisionConfig = field(default_factory=D.DecisionConfig)      # everything else


#: Settings of ``DecisionConfig`` that are about its own way of asking: refused, not ignored.
REFUSED = {"guesses", "margin", "staged", "ask_every", "delay_steps", "briefing", "weight", "prompt", "follow",
           "score_every", "top", "deep_guesses", "plan", "planner", "plan_every", "next_play",
           "flight", "futures", "keep"}   # these change how far the fast loop looks


def config_from_spec(spec):
    cfg, rest = ThinkConfig(), []
    for part in filter(None, (spec or "").replace("+", ",").split(",")):
        key, sep, val = part.partition("=")
        if not sep or key == "shared" or key in REFUSED and not hasattr(cfg, key):
            raise ValueError("unknown think setting %r" % part)
        if not hasattr(cfg, key):
            rest.append(part)
            continue
        kind = type(getattr(cfg, key))
        setattr(cfg, key, val not in ("0", "false", "False", "") if kind is bool else kind(val))
    if cfg.horizon < 1 or cfg.ask < 1 or cfg.delay < 0 or cfg.react < 0:
        raise ValueError("horizon and ask must be positive, delay and react not negative")
    if cfg.deep and cfg.deep <= cfg.horizon:
        raise ValueError("deep must be beyond horizon")
    if cfg.ponder and not cfg.react:
        raise ValueError("ponder needs react (what a miss falls back to)")
    program(cfg)
    cfg.shared = D.config_from_spec(",".join(["horizon=%d" % cfg.horizon] + rest))
    if cfg.shared.send and cfg.deep and cfg.attack:
        raise ValueError("send and attack count the same later gains: set one of them")
    return cfg


# -- what to simulate, in which order ------------------------------------------------------

#: kind "v": play it out; "d": the slow look; "p": decision_hold.prepare for one option (``case``); "r": against the opponent's best reply; "f": what to follow the
#: action with; "w": with what we can play later (decision_vision; ``follow`` is (its moments so far,
#: the later action or None)); "o": our replies to a case; "c": the likely cases and the board they meet.
Job = namedtuple("Job", "kind case action guess horizon follow", defaults=(None, 0, 0, 0, 0))
Stage = namedtuple("Stage", "top kind horizon guesses")
AUTO = ((0, 1), (8, 2), (6, 4), (4, 8), (3, 16), (3, 32), (2, 64))     # (options, guesses)


def parse_stages(text):
    """``"60x1.5:60x4.3:f80x2.3:r60x2"``: stages split by ``.``, each ``[options:][kind]ticks
    x guesses``. Kind f: with our best follow-up; r: the opponent's best reply counts."""
    out = []
    for part in text.split("."):
        top, sep, rest = part.rpartition(":")
        kind = rest[0] if rest[:1] in ("f", "r") else "v"
        ticks, _, guesses = rest.lstrip("fr").partition("x")
        out.append(Stage(int(top) if sep else 0, kind, int(ticks), int(guesses or 1)))
    return out


def program(cfg):
    if cfg.stages:
        return parse_stages(cfg.stages)
    return [Stage(top, "v", cfg.horizon, n) for top, n in AUTO]


def cost(job, done, cfg):
    """Budget units: the ticks an earlier simulation of the same line has not run yet."""
    if job.kind in "foc":
        return 0.5
    if job.kind == "p":                         # about 5 lines of 9 s
        return 15.0
    if job.kind == "w":
        return (job.horizon - (job.follow[0][-1] if job.follow[1] else 0)) / UNIT
    quiet = cfg.shared.quiet
    if job.kind == "r":
        return (cfg.follow_top + 1) * (job.horizon + quiet) / UNIT
    ran = max((j.horizon for j in done if j[1:4] == job[1:4] and j.kind in "vd" and
               j.follow == job.follow and j.horizon < job.horizon), default=0)
    return (job.horizon - ran + quiet) / UNIT


def name(option):
    """What an option is called in jobs: its action, or (action, the second card's action)."""
    return option.key if option.then else option.action


def average(rows):
    return tuple(float(np.mean(column)) for column in zip(*rows))


def outcome(result):
    """A job's result as ``decision.add_lookahead`` writes it."""
    ours, enemy, value = result
    return {"our_tower_damage": int(ours), "enemy_tower_damage": int(enemy), "balance": round(value, 2),
            "score": value}


class Search:
    """The anytime search over one decision's ``decision.Option``s. ``rounds`` yields lists of
    jobs; the caller puts every job's result in ``done`` before asking for the next round.
    ``ranking`` is the options' names (``name``) best first, valid at any moment."""

    def __init__(self, options, cfg, correct=None):
        self.cfg, self.done = cfg, {}
        self.options = {name(o): o for o in options}
        self.correct = correct or (lambda options, prepared: None)      # decision.correct, on one list
        self.prepared = {}              # what pull and send add, once simulated
        self.prior = {a: o.prior for a, o in self.options.items()}
        self.ranking = sorted(self.options, key=lambda a: -self.prior[a])
        self.results = {}               # option: the mean of its simulations in the last round that covered it
        self.scores = {}                # option: the corrected score of that
        self.depth = {}                 # action: (horizon, guesses) behind that score
        self.deep_ranking, self.late = None, {}
        self.changed = False                    # did the slow look replace the fast loop's choice?
        self.weight = cfg.attack                # what a later gain counts
        self.finished = False
        self.wide = None                        # (moments of a later play, what each costs, the options' own order)
        self.look = 0                           # every stage looks at least this far (``siege``, ``crossing``)

    def mean(self, action, kind, horizon, guesses, follow=0):
        return average([self.done[Job(kind, None, action, g, horizon, follow)] for g in range(guesses)])

    def _result(self, stage, action, guesses):
        if stage.kind != "f":
            return self.mean(action, stage.kind, stage.horizon, guesses)
        return max((self.mean(action, "v", stage.horizon, guesses, f)
                    for f in [0] + self.done[Job("f", None, action)]), key=lambda r: r[2])

    def corrected(self, results):
        """{option: score}, after the same adjustments as the lookahead player's."""
        options = [self.options[a] for a in self.options if a in results]
        for o in options:
            o.outcome = outcome(results[name(o)])
        self.correct(options, self.prepared)
        return {name(o): o.outcome["score"] for o in options}

    def _jobs(self, stage, action, g):
        follows = [0] + self.done[Job("f", None, action)] if stage.kind == "f" else [0]
        kind = "r" if stage.kind == "r" else "v"
        return [Job(kind, None, action, g, stage.horizon, f) for f in follows]

    def _stage(self, stage, top, width):
        """Rounds of one stage over the options ``top``; returns {action: score}."""
        scores, g = {}, 0
        asks = [Job("f", None, a) for a in top if stage.kind == "f"]
        if any(j not in self.done for j in asks):
            yield [j for j in asks if j not in self.done]
        while g < stage.guesses:
            batch, first = [], g
            while g < stage.guesses and (g == first or len(batch) < width):
                batch += [j for a in top for j in self._jobs(stage, a, g) if j not in self.done]
                g += 1
            if batch:
                yield batch
            scores = {a: self._result(stage, a, g) for a in top}
            self._take(stage, scores, g)

    def _take(self, stage, results, guesses):
        # A few samples do not replace a score that rests on more.
        if guesses < min(stage.guesses, max(self.depth[a][1] if a in self.depth else 0
                                              for a in results)):
            return
        self.results.update(results)
        self.scores = self.corrected(self.results)
        self.depth.update({a: (stage.horizon, guesses) for a in results})
        self._rank(results)

    def _rank(self, some):
        """Orders ``some`` by score, then prior, then the options' own (shuffled) order: not by
        the order before, which in live is the last decision's. The others follow."""
        self.ranking = (self._sorted({a: self.scores[a] for a in self.options if a in some})
                        + [a for a in self.ranking if a not in some])

    def _sorted(self, scores):
        return sorted(scores, key=lambda a: (-scores[a], -self.prior[a]))

    def rounds(self, width=1):
        cfg = self.cfg
        for i, stage in enumerate(program(cfg)):
            stage = stage._replace(horizon=max(stage.horizon, self.look))
            yield from self._stage(stage, self.ranking[:stage.top or None], width)
            if i == 0 and self.wide:            # nothing else improves on this one
                yield from self._widen(stage.horizon)
                if cfg.shared.far:
                    yield from self._far()
                self.finished = True
                return
            if i == 0:
                yield from self._prepare()
                if cfg.shared.far:
                    yield from self._far()
        yield from self.deep_rounds(width)
        self.finished = True

    def _prepare(self):
        """``pull`` and ``send``: jobs of their own, after the first answer, which they correct."""
        jobs = [Job("p", (o.card, o.x, o.y), a) for a, o in self.options.items()
                if o.action and not o.then and _info(o.card).wincon]
        if not jobs or not (self.cfg.shared.pull or self.cfg.shared.send):
            return
        yield jobs
        self.prepared = {self.options[j.action].key: self.done[j] for j in jobs}
        self.scores = self.corrected(self.results)
        self._rank(self.scores)

    def _far(self):
        """``decision_far.add_far`` as jobs; until they are in, the order before stands."""
        cfg, raw = self.cfg.shared, self.results
        first = DF.chosen([(a, a == 0, bool(a) and _info(self.options[a].card).wincon, raw[a][2], self.prior[a])
                           for a in self.options], cfg.far_top)
        yield [Job("l", None, a, g, cfg.far) for a in first for g in range(cfg.far_foes)]
        results = {a: (r[0], r[1], r[2] - 3.0) for a, r in raw.items()}
        for a in first:
            ends = [self.done[Job("l", None, a, g, cfg.far)] for g in range(cfg.far_foes)]
            results[a] = (*raw[a][:2], DF.mixed(raw[a][2], ends, cfg.far_weight))
        before, self.results = self.ranking[0], results
        self.scores = self.corrected(results)
        self._rank(self.scores)
        self.changed = self.changed or self.ranking[0] != before

    def _widen(self, look):
        """``decision_vision.widen`` as jobs: the best options again, each with its best later play. Until the
        last of them is in, the first round's order stands."""
        cfg, (when, kept, order) = self.cfg.shared, self.wide
        raw = self.results
        line = sorted(order, key=lambda a: (a != 0, -raw[a][2], -self.prior[a]))
        first = DV.first_of([((self.options[a].card, self.options[a].partner, raw[a][2], int(raw[a][1])), a)
                             for a in line], cfg.breadth, cfg.distinct)
        if cfg.runner:
            first = DV.with_runner(first, line, lambda a: a and _info(self.options[a].card).wincon)
        foes = range(cfg.foes)
        none = {(a, g): Job("w", None, a, g, look, (when, None)) for a in first for g in foes}
        yield list(none.values())
        tries = {a: [(Job("w", None, a, 0, look, (when[:i + 1], o.action)), o, kept(o))
                     for i, later in enumerate(self.done[none[a, 0]][1]) for o in later] for a in first}
        if any(tries.values()):
            yield [j for rows in tries.values() for j, _, _ in rows]

        def value(job, cost):
            ours, theirs, v = self.done[job][0]
            return DV.charged(v, cost), ours, theirs

        for a, rows in tries.items():
            rows.sort(key=lambda r: -value(r[0], r[2])[0])
            tries[a] = DV.first_of([((o.card, len(j.follow[0]), value(j, c)), (j, o, c)) for j, o, c in rows],
                                   DV.CHECKED, cfg.distinct)
        checks = [j._replace(guess=g) for rows in tries.values() for j, _, _ in rows for g in foes[1:]]
        if checks:
            yield checks

        def judged(rows):
            mean = sum(r[0] / len(rows) for r in rows)
            return mean - cfg.lean * (mean - min(r[0] for r in rows))

        results = {a: (r[0], r[1], r[2] - 3.0) for a, r in raw.items()}      # below what was judged widely
        for a in first:
            best = [value(none[a, g], 0.0) for g in foes]
            for j, _, c in tries[a]:
                rows = [value(j._replace(guess=g), c) for g in foes]
                best = rows if judged(rows) > judged(best) else best
            results[a] = (sum(r[1] for r in best) / len(best), sum(r[2] for r in best) / len(best), judged(best))
        before, self.results, self.prepared = self.ranking[0], results, {}
        self.scores = self.corrected(results)
        self._rank(self.scores)
        self.changed = self.ranking[0] != before

    def deep_rounds(self, width=1):
        """The slow look: see the module docstring. ``deep_ranking`` is its order, best first."""
        cfg = self.cfg
        top = self._spread() if cfg.deep else []
        if len(top) < 2:
            return
        fast = list(self.ranking)
        for g in range(cfg.deep_guesses):
            yield [Job("d", None, a, g, cfg.deep) for a in top]
            late = {a: self.mean(a, "d", cfg.deep, g + 1) for a in top}
            loss, checked = {a: late[a][0] for a in top}, set()
            # Nobody defends after the option itself. So an option that looks dangerous gets
            # our own best answer ``follow_at`` ticks later, with the cards and elixir left
            # then: first the fast loop's choice, then whatever would be chosen instead.
            for _ in range(cfg.deep_checks):
                limit = min(loss.values()) + cfg.danger
                hoped = {a: loss[a] if a in checked else min(loss[a], late[a][1]) for a in top}
                a = next((a for a in (fast[0], self._judge(top, fast, late, hoped)[0])
                          if a not in checked and loss[a] > limit), None)
                if a is None:
                    break
                checked.add(a)
                ask = Job("f", None, a)
                if ask not in self.done:
                    yield [ask]
                jobs = [Job("d", None, a, i, cfg.deep, f) for f in self.done[ask] for i in range(g + 1)]
                if any(j not in self.done for j in jobs):
                    yield [j for j in jobs if j not in self.done]
                loss[a] = min([loss[a]] + [self.mean(a, "d", cfg.deep, g + 1, f)[0] for f in self.done[ask]])
            self.deep_ranking = self._judge(top, fast, late, loss)
            best, first = self.deep_ranking[0], fast[0]
            if cfg.overrule:
                safe = loss[first] <= min(loss.values()) + cfg.danger
                if first not in top or safe and self.late[best] < self.late[first] + cfg.switch:
                    best = first
                self.ranking, self.changed = [best] + [a for a in fast if a != best], best != first

    def _spread(self):
        """Waiting and the best option of each card in each lane, in the fast loop's order."""
        out, seen = [], set()
        for a in self.ranking:
            o = self.options[a]
            kind = o.key[0] and (o.card, o.partner, o.x < B.W / 2)
            if a in self.scores and kind not in seen:
                seen.add(kind)
                out.append(a)
        wait = [a for a in out if not a]
        return (out[:self.cfg.deep_top] if not wait or wait[0] in out[:self.cfg.deep_top]
                else out[:self.cfg.deep_top - 1] + wait)

    def _judge(self, top, fast, late, loss):
        """``top`` best first; ``late``: {option: a "d" result}, ``loss``: {option: elixir}."""
        limit, scale = min(loss.values()) + self.cfg.danger, S.SearchConfig().value_scale
        for a in top:
            now = scale * math.atanh(min(max(self.scores[a], -0.999999), 0.999999))
            self.late[a] = now - max(loss[a] - late[a][1], 0.0) + self.weight * late[a][2]
        return sorted(top, key=lambda a: (loss[a] > limit, -self.late[a], fast.index(a)))


def chance_unanswered(tracker):
    """How likely the opponent has no good answer to an attack, 0 to 1, from the play log."""
    if tracker is None:
        return 0.5
    if any(S._cost(k) <= tracker.elixir + 1.0 for k in tracker.counters_in_hand()):
        return 0.0
    chance = min(max((9.0 - tracker.elixir) / 6.0, 0.2), 1.0)
    return max(chance, 0.6) if tracker.counters() else chance


# -- simulating ------------------------------------------------------------------------------

Case = namedtuple("Case", "card x y")           # an opponent play, in our coordinates
Reply = namedtuple("Reply", "name prior card x y intent cost partner")        # an Option that travels


@dataclass
class Position:
    """A board to think about, without the battle itself: what a player knows of it."""
    team: int
    seed: int
    freeze: int            # ticks until the last look before landing: the opponent is not
    #                        guessed to play in them, because thinking restarts if it does
    delay: int             # then ticks until the play lands, in which it may
    tracker: object
    level: int
    tick: int = 0


class Simulator:
    """Plays jobs out from one position. Every result depends on the position and the job
    alone, not on what ran before: earlier work is only reused, never mixed in."""

    KEEP = 96                                   # battles kept to be run further

    def __init__(self, env, start, position, cfg, hook=None):
        self.env, self.start, self.pos, self.cfg = env, start, position, cfg
        self.hook = hook                        # called every 5 ticks; may raise to stop
        shared = cfg.shared
        self.scfg = S.SearchConfig(score=shared.score, unit_weight=shared.units, opponent=shared.opponent)
        root = Bridge.from_state(start)
        self.scratch = root
        self.base = S.score_state(root.battle, position.team)
        self.base["bell"] = shared.bell
        decision_exposed.note(self.base, root.battle, shared)
        self.towers = [D._tower_hp(root.battle, position.team), D._tower_hp(root.battle, 1 - position.team)]
        self.expert = H.Hog28Expert()
        self.expert.tracker = copy.copy(position.tracker)
        self.expert.level = position.level
        self._guesses, self._landings, self._runs, self._mids, self._stops = {}, {}, {}, {}, {}

    def advance(self, fork, model, ticks):
        while ticks > 0:
            if self.hook is not None:
                self.hook()
            S._advance(fork, model, min(ticks, 5))
            ticks -= 5

    def guess(self, g):
        """(model, elixir) of sample ``g``: as decision.add_lookahead draws them."""
        if g not in self._guesses:
            p = self.pos
            model = S.determinise(self.scratch, p.team, p.tracker, _seeded_rng([p.seed, g]),
                                  self.scfg, p.level)
            self._guesses[g] = model, self.scratch.battle.sides[1 - p.team].elixir
        return self._guesses[g]

    def _landing(self, case, g):
        """The board our play lands on: (snapshot, model)."""
        if (case, g) not in self._landings:
            model, elixir = self.guess(g)
            fork, model = Bridge.from_state(self.start), copy.deepcopy(model)
            battle = fork.battle
            battle.sides[1 - self.pos.team].elixir = elixir
            if case is None:
                self.advance(fork, None, self.pos.freeze)
                self.advance(fork, model, self.pos.delay)
            else:
                self.advance(fork, None, self.cfg.lead)
                if case.card not in model.hand:             # it holds this one for certain
                    model.hand = model.hand[:3] + [case.card]
                if hasattr(model, "regen"):
                    model.regen(battle)
                model.elixir = max(model.elixir, S._cost(case.card))
                model.play(battle, case.card, case.x, case.y)
                self.advance(fork, model, self.cfg.hit_delay)
            self._landings[case, g] = fork.snapshot_state(), model
        return self._landings[case, g]

    def _mid(self, action, g):
        """The board our follow-up to ``action`` lands on."""
        if (action, g) not in self._mids:
            start, model = self._landing(None, g)
            fork, model = Bridge.from_state(start), copy.deepcopy(model)
            t = self._play(fork, model, action)
            self.advance(fork, model, self.cfg.follow_at - t)
            self._mids[action, g] = fork.snapshot_state(), model
        return self._mids[action, g]

    def _play(self, fork, model, action):
        """Plays an option; returns the ticks it took: a second card lands one env step later."""
        first, then = action if isinstance(action, tuple) else (action, None)
        S._apply(self.env, fork, self.pos.team, first)
        if not then:
            return 0
        self.advance(fork, model, self.env.frame_skip)
        S._apply(self.env, fork, self.pos.team, then)
        return self.env.frame_skip

    def _result(self, fork, model, g):
        battle, team, base, shared = fork.battle, self.pos.team, self.base, self.cfg.shared
        if self.scfg.score != "basic":          # relative to what this sample started with
            start = self.guess(g)[0]
            base = {**base, "their_elixir": start.elixir,
                    "strategic": S.strategic_terms(self.scratch.battle, team, start)}
        value = S.leaf_value(battle, team, base, self.scfg, model)
        if shared.quiet and not battle.game_over:     # on a copy: a deeper look goes on from here
            value = D.quiet_tail(fork.fork().battle, team, base, self.scfg, value, shared.quiet,
                                 shared.tail, shared.gain, model)
        return (max(self.towers[0] - D._tower_hp(battle, team), 0),
                max(self.towers[1] - D._tower_hp(battle, 1 - team), 0), value)

    def run(self, job):
        """The result of one job: (damage to our towers, to theirs, value) of a "v" or "r"."""
        if job.kind != "v":
            return {"d": self._late, "p": self._prepare, "r": self._replied, "f": self.followups, "o": self.replies,
                    "c": self.likely, "w": self._wide, "l": self._long}[job.kind](job)
        return self._result(*self._line(job, job.horizon), job.guess)

    def _stop(self, action, g, when):
        """The board at the last of ``when``, ticks after ``action`` landed: (snapshot, model)."""
        if (action, g, when) not in self._stops:
            start, model = self._stop(action, g, when[:-1]) if len(when) > 1 else self._landing(None, g)
            fork, model = Bridge.from_state(start), copy.deepcopy(model)
            t = when[-2] if len(when) > 1 else self._play(fork, model, action)
            self.advance(fork, model, when[-1] - t)
            self._stops[action, g, when] = fork.snapshot_state(), model
        return self._stops[action, g, when]

    def _wide(self, job):
        """(result, our options at each moment) without a later play, (result,) with one."""
        when, later = job.follow
        start, model = self._stop(job.action, job.guess, when)
        fork, model = Bridge.from_state(start), copy.deepcopy(model)
        if later:
            S._apply(self.env, fork, self.pos.team, later)
        self.advance(fork, model, job.horizon - when[-1])
        result = self._result(fork, model, job.guess)
        if later:
            return (result,)
        found = []
        for i in range(len(when) if job.guess == 0 and self.cfg.shared.answers else 0):
            fork = Bridge.from_state(self._stop(job.action, 0, when[:i + 1])[0])
            found.append([] if fork.battle.game_over else
                         DV._later(self.env, fork, self.pos.team, self.expert, self.cfg.shared))
        return result, found

    def _long(self, job):
        """The value ``decision_far.far`` ticks after an option, both sides playing on."""
        start, model = self._landing(None, job.guess)
        fork, model = Bridge.from_state(start), copy.deepcopy(model)
        t = self._play(fork, model, job.action)
        self.advance(fork, DF.both(model, self.pos.team), job.horizon - t)
        return self._result(fork, model, job.guess)[2]

    def _late(self, job):
        """(damage to our towers by ``deep``, by ``horizon``, later damage to theirs and our
        troops across by then), in elixir."""
        early = self._parts(self._line(job, self.cfg.horizon)[0].battle)
        late = self._parts(self._line(job, job.horizon)[0].battle)
        return late[0], early[0], late[1] - early[1] + late[2]

    def _parts(self, battle):
        team, end = self.pos.team, S.score_state(battle, self.pos.team)
        hurt = [12.0 * (self.base["towers"][t][0] - end["towers"][t][0])
                + 6.0 * (end["crowns"][1 - t] - self.base["crowns"][1 - t]) for t in (team, 1 - team)]
        across = sum(leaf_values.unit_worth(u, self.scfg.score) * u.hp.hit_points / max(u.hp.maximum, 1)
                     for u in battle.units
                     if u.side == team and not u.dead and u.hp is not None and u.kind not in ("princess", "king")
                     and (u.entity.y > B.RIVER_Y) == (team == 0))
        return hurt[0], hurt[1], across

    def _line(self, job, horizon):
        """(battle, model) of a line ``horizon`` ticks on: run further if it was kept."""
        key = job[1:4] + (job.follow,)
        kept = self._runs.pop(key, None)
        # The opponent model thinks every 5 ticks: only stop and go on at one of those.
        if kept is None or kept[2] > horizon or (kept[2] - kept[3]) % 5:
            if job.follow:
                (start, model), t = self._mid(job.action, job.guess), self.cfg.follow_at
                action = job.follow
            else:
                (start, model), t, action = self._landing(job.case, job.guess), 0, job.action
            fork, model = Bridge.from_state(start), copy.deepcopy(model)
            t += self._play(fork, model, action)
            kept = fork, model, t, t
        fork, model, t, first = kept
        self.advance(fork, model, horizon - t)
        self._runs[key] = fork, model, max(t, horizon), first
        while len(self._runs) > self.KEEP:
            self._runs.pop(next(iter(self._runs)))
        return fork, model

    def _replied(self, job):
        """The reply of the sampled hand that is worst for us, half a second after the play."""
        start, model = self._landing(None, job.guess)
        fork, model = Bridge.from_state(start), copy.deepcopy(model)
        self.advance(fork, model, 10 - self._play(fork, model, job.action))
        mid, worst = fork.snapshot_state(), None
        plays = [None] + [Case(c, *self.spots(c, fork.battle)[0]) for c in model.hand
                          if S._cost(c) <= model.elixir][:self.cfg.follow_top]
        for play in plays:
            f, m = Bridge.from_state(mid), copy.deepcopy(model)
            if play is not None:
                m.play(f.battle, *play)
            self.advance(f, m, job.horizon - 10)
            result = self._result(f, m, job.guess)
            if worst is None or result[2] < worst[2]:
                worst = result
        return worst

    # -- options on boards that have not happened --------------------------------------

    def _see(self, fork):
        """(env, observation, context) of a board."""
        env = S._shell(self.env, fork)
        env._trackers = None                             # not the live env's
        return env, env._encode(fork.snapshot(), self.pos.team), _env.PolicyContext(env, self.pos.team)

    def _prepare(self, job):
        """What decision_hold.prepare adds to one option, in elixir."""
        env, obs, ctx = self._see(Bridge.from_state(self.start))
        card, x, y = job.case
        option = D.Option(job.action, card, S._cost(card), x, y)
        found = DH.prepare([option], B.View(obs, obs["action_mask"], ctx), self.expert, self.cfg.shared, env,
                           self.pos.team, self.pos.freeze + self.pos.delay)
        return found.get(option.key, 0.0)

    def _options(self, fork):
        _, obs, ctx = self._see(fork)
        expert = copy.copy(self.expert)
        if expert.tracker is not None:                   # goes on from this board's play log
            tracker = expert.tracker = copy.copy(expert.tracker)
            tracker.history, tracker.battle_id = list(tracker.history), id(fork.battle)
            tracker.update(fork.battle)
        return D.offer(expert, obs, ctx, B.View(obs, obs["action_mask"], ctx), self.cfg.shared)

    def followups(self, job):
        options = self._options(Bridge.from_state(self._mid(job.action, 0)[0]))
        best = sorted((o for o in options if o.action and not o.then), key=lambda o: -o.prior)
        return [o.action for o in best[:self.cfg.follow_top]]

    def replies(self, job):
        """Our best plays after ``job.case`` by the rules' ordering, waiting among them."""
        found = sorted(self._options(Bridge.from_state(self._landing(job.case, 0)[0])),
                       key=lambda o: -o.prior)
        found = [o for o in found if o.action][:self.cfg.replies - 1] + [o for o in found if not o.action]
        return [Reply(name(o), o.prior, o.card, o.x, o.y, o.intent, o.cost, o.partner) for o in found]

    def likely(self, job=None):
        """The opponent's likely next plays, likeliest card first, and the board they meet."""
        weight, n = {}, 8
        for g in range(n):
            model, _ = self.guess(g)
            for c in model.hand:
                if S._cost(c) <= model.elixir + 1.0:
                    weight[c] = weight.get(c, 0) + 1
        fork = Bridge.from_state(self.start)
        self.advance(fork, None, self.cfg.lead)
        if self.cfg.pro and self.pos.tracker is not None:
            return self._likely_pro(weight, fork.battle), board(fork.battle)
        cards = sorted(weight, key=lambda c: (-weight[c], c))[:self.cfg.cases]
        cases = [Case(c, x, y) for c in cards for x, y in self.spots(c, fork.battle)[:self.cfg.places]]
        return cases, board(fork.battle)

    def _likely_pro(self, script, battle, hands=40, tiles=12):
        """``cases`` x ``places`` cases that together cover most of what may come. Card: how often strong
        players play it in this situation, over hands that fit the cards seen (``pro`` of the weight),
        and the sampled hands of ``likely`` (the rest). Place: where they put it, and ``spots``."""
        from crsim.rl import pro_prior, push_prior as Q
        pos, part = self.pos, self.cfg.pro
        rng = _seeded_rng([pos.seed, 9])
        side = Q.Side([(t, k, B.W - x, B.H - y) for t, k, x, y in pos.tracker.history], pos.tracker.elixir)
        tick = int(battle.tick)
        ours = max((p[0] // 50 for p in battle.plays if p[1] == pos.team), default=None)
        seen = list(dict.fromkeys(p[1] for p in side.plays))
        recent = [p[1] for p in side.plays[-4:]]
        weight = {}
        for _ in range(hands):
            rest = [k for k in pro_prior.sample_deck(seen, rng) if k not in recent]
            hand = ([k for k in rest if k in seen] + [k for k in rest if k not in seen])[:4]
            for k, share in Q.spread(side, tick, ours, hand)[1].items():
                weight[k] = weight.get(k, 0.0) + part * share / hands
        total = sum(script.values()) or 1
        for k, n in script.items():
            weight[k] = weight.get(k, 0.0) + (1.0 - part) * n / total
        last = Q.situation(side, tick, ours)[1]
        lane = int(side.plays[-1][2] >= B.W / 2) if side.plays else 0
        points = []                              # (what it stands for, card, x, y)
        for k in sorted(weight, key=lambda k: (-weight[k], k))[:8]:
            own = self.spots(k, battle)[:4]
            shares = [1.0 / 2 ** i for i in range(len(own))]
            script_part = 1.0 if S._is_spell(k) else 1.0 - part / 2     # a spell goes where our troops are
            points += [(weight[k] * script_part * s / sum(shares), k, x, y) for s, (x, y) in zip(shares, own)]
            if script_part < 1.0:
                for _ in range(tiles):
                    x, y = Q.tables().place(k, last, rng, lane)
                    points.append((weight[k] * (1.0 - script_part) / tiles, k, B.W - x, B.H - y))
        cases = []
        while points and len(cases) < self.cfg.cases * self.cfg.places:
            near = lambda p, q: p[1] == q[1] and (p[2] - q[2]) ** 2 + (p[3] - q[3]) ** 2 <= NEAR ** 2  # noqa: E731
            best = max(points, key=lambda p: sum(q[0] for q in points if near(p, q)))
            cases.append(Case(best[1], float(best[2]), float(best[3])))
            points = [q for q in points if not near(best, q)]
        return cases

    def spots(self, card, battle):
        """Likely places for an opponent ``card``, in our coordinates: where it went before,
        then what its kind does."""
        team, found = self.pos.team, []

        def add(x, y):
            if all((x - a) ** 2 + (y - b) ** 2 >= NEAR ** 2 for a, b in found):
                found.append((float(x), float(y)))

        mine = []
        for u in battle.units:
            if u.side == team and not u.dead and u.hp is not None:
                x, y = u.entity.x, u.entity.y
                if team == 1:
                    x, y = B.W - x, B.H - y
                mine.append((u, x, y))
        troops = [m for m in mine if m[0].kind not in ("princess", "king")]
        history = [] if self.pos.tracker is None else self.pos.tracker.history
        front = max(troops, key=lambda m: m[2], default=None)
        before = [(x, y) for _, key, x, y in reversed(history) if key == card]
        if S._is_spell(card):
            for x, y in before[:1]:
                add(x, y)
            worth = sorted(troops, key=lambda m: -leaf_values.unit_worth(m[0], self.scfg.score))[:2]
            homes = [m for m in mine if m[0].kind == "princess"]
            for _, x, y in homes + worth if card == "GoblinBarrel" else worth + homes:
                add(x, y)
            for x, y in before[1:]:
                add(x, y)
            return found or [(B.LANE_X[0], 6500.0)]
        if front is not None and front[2] > B.RIVER_Y - 500 and not H._is_building_card(card):
            add(front[1], min(front[2] + 2000, B.H - 1500))
        for x, y in before:
            add(x, y)
        if H._is_building_card(card):
            add(B.W / 2 + 1000, B.H - 10500)
            add(B.W / 2 - 1000, B.H - 13000)
        near = [B.H - 14500, B.H - 1500]
        for y in near if S._cost(card) <= 4 else near[::-1]:
            for lane in (0, 1):
                add(B.LANE_X[lane], y)
        return found


def board(battle):
    """What a glance at the board shows: [(side, card, x, y)] of the units on it."""
    return [(u.side, u.card, int(u.entity.x), int(u.entity.y)) for u in battle.units
            if not u.dead and u.hp is not None and u.kind not in ("princess", "king")]


# -- prepared replies ----------------------------------------------------------------------------

class Prepared:
    """What to answer to each of the opponent's likely next plays. ``rounds`` is run as
    ``Search.rounds`` is; whatever is in ``done`` can be used at any moment."""

    def __init__(self, tick, cfg):
        self.tick, self.cfg = tick, cfg
        self.cases, self.seen, self.done = [], [], {}

    def rounds(self, width=1):
        ask = Job("c")
        yield [ask]
        cases, self.seen = self.done[ask]
        yield [Job("o", c) for c in cases]
        self.cases = list(cases)
        yield [Job("v", c, r.name, g, self.cfg.ponder) for g in range(self.cfg.ponder_guesses)
               for c in cases for r in self.done[Job("o", c)]]

    def ranking(self, case):
        """[(result, reply)] best first, over the samples every reply has met; [] if none."""
        replies, n = self.done.get(Job("o", case), []), 0
        keys = [[Job("v", case, r.name, g, self.cfg.ponder) for r in replies]
                for g in range(self.cfg.ponder_guesses)]
        while replies and n < len(keys) and all(k in self.done for k in keys[n]):
            n += 1
        if not n:
            return []
        scored = [(average([self.done[keys[g][i]] for g in range(n)]), r) for i, r in enumerate(replies)]
        return sorted(scored, key=lambda s: (-s[0][2], -s[1].prior))

    def answer(self, play, obs, ctx, expert):
        """([our options best first, on the real board and with the lookahead player's
        adjustments], "hit"), or (None, why nothing prepared fits the ``play`` just seen)."""
        case, why = self.match(play, ctx._env.bridge.battle)
        if case is None:
            return None, why
        view, options = B.View(obs, obs["action_mask"], ctx), []
        for result, reply in self.ranking(case):
            o = fit(reply, case, play, obs["action_mask"], view)
            if o is not None:
                o.outcome = outcome(result)
                options.append(o)
            elif not options:
                return None, "cannot play it"
        D.correct(options, view, expert, self.cfg.shared, {})     # pull and send: not for these
        return sorted(options, key=lambda o: (-o.outcome["score"], -o.prior)), "hit"

    def match(self, play, battle):
        """(case, "") for the nearest prepared case, or (None, why not)."""
        same = [c for c in self.cases if c.card == play.card]
        if not same:
            return None, "card"
        near = min(same, key=lambda c: (c.x - play.x) ** 2 + (c.y - play.y) ** 2)
        if (near.x - play.x) ** 2 + (near.y - play.y) ** 2 > NEAR ** 2:
            return None, "place"
        if not self.ranking(near):
            return None, "not ready"
        return (near, "") if self.agrees(battle, play) else (None, "board")

    def agrees(self, battle, play):
        """Whether the board is still the one prepared for, the new play apart."""
        now, missing = board(battle), 0
        for side, card, x, y in self.seen:
            here = [u for u in now if u[0] == side and u[1] == card]
            if here:
                u = min(here, key=lambda u: (u[2] - x) ** 2 + (u[3] - y) ** 2)
                if (u[2] - x) ** 2 + (u[3] - y) ** 2 <= DRIFT ** 2:
                    now.remove(u)
                    continue
            missing += 1
        # Left over: the play itself, and what else has appeared since.
        extra = [u for u in now if H.card_key(u[1]) != play.card]
        return missing + len(extra) <= max(1, len(self.seen) // 4)


def fit(reply, case, play, mask, view):
    """The prepared ``reply`` as an Option on the real board: moved with the play it answers
    if it was placed against it, then onto a legal tile of the same card. None if a card of
    it cannot be played."""
    x, y, ctx = reply.x, reply.y, view.ctx
    action, then = reply.name if isinstance(reply.name, tuple) else (reply.name, None)
    if action:
        moved = (reply.intent in ("defend", "spell")
                 and (x - case.x) ** 2 + (y - case.y) ** 2 <= 5000.0 ** 2)
        if moved:
            x, y = x + play.x - case.x, y + play.y - case.y
        slots = {H.card_key(s.info.row): s for s in view.playable}
        if moved or not mask[action] or then:
            if reply.card not in slots or then and reply.partner not in slots:
                return None
            action = int(view.place(slots[reply.card], x, y))
            then = int(view.place(slots[reply.partner], x, y)) if then else None
            if not action or then == 0:
                return None
            tile = (action - 1) % ctx.n_tiles
            x, y = float(ctx.tile_x[tile]), float(ctx.tile_y[tile])
    o = D.Option(action, reply.card, reply.cost, x, y, reply.intent, reply.prior)
    o.then, o.partner = then, reply.partner
    return o


def watch(expert, team, cfg):
    """The tracker that the ``opponent`` setting learns from, as DecisionPlayer.act sets it."""
    if cfg.shared.opponent != "script" and expert.tracker is None:
        from crsim.rl.opponent import WatchingTracker
        expert.tracker = WatchingTracker(team)


def start(expert, obs, ctx, cfg, rng, delay=0):
    """(the Search over what is on offer now, its seed), drawing from ``rng`` what decision.py
    draws, in the same order; None with fewer than two options. Corrections read the board
    of this moment; ``delay``: ticks until the play lands."""
    view = B.View(obs, obs["action_mask"], ctx)
    expert._levels(obs)
    options = D.offer(expert, obs, ctx, view, cfg.shared)
    if len(options) < 2:
        return None
    seed = int(rng.integers(2 ** 31))
    # A full tie goes to the first of a shuffled list, the same shuffle as in decision.py.
    order = [name(o) for o in options]
    options = [options[int(i)] for i in rng.permutation(len(options))]
    search = Search(options, cfg, lambda some, prepared: D.correct(some, view, expert, cfg.shared, prepared))
    if cfg.shared.siege or cfg.shared.crossing:
        search.look = max(DG.look(cfg.shared, view), DA.look(cfg.shared, view))
    if cfg.shared.clock:
        mode, far, arrive = DV.clock(cfg.shared, view)[:3]
        search.look = max(search.look, far)
        if DV.widens(cfg.shared, mode):
            look = max(search.look, program(cfg)[0].horizon)
            search.wide = tuple(DV.moments(cfg.shared, delay, look, arrive)), DV.keeper(view, expert, cfg.shared), order
    if cfg.read:
        search.weight *= chance_unanswered(expert.tracker)
    return search, seed


# -- the player ------------------------------------------------------------------------------------

class ThinkPlayer(_env.Policy):
    """The fixed-budget player. Acts on env steps of any ``frame_skip``; its own times are in
    ticks (a decision made on one step lands on the first step at or after its time)."""

    deck = H.HOG_DECK
    name = "decision:think"

    def __init__(self, config=None):
        self.cfg = config or ThinkConfig()
        self.expert = H.Hog28Expert()
        self.reset(None)

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.rng = _seeded_rng(seed)
        self.pending = self.prepared = None      # pending: (landing tick, action, second card's action)
        self.then = None                         # the second card of the play last decided on
        self.known = 0                           # opponent plays seen
        self.asked = self.errors = 0
        self.last_error = None
        self.model_ms, self.spent = [], []
        self.reactions = {}                      # "hit" / why it missed: count

    def add_delay(self, ticks):
        """Every play lands this much later, and the simulations know it."""
        self.cfg.delay += ticks
        self.cfg.react += ticks if self.cfg.react else 0
        self.cfg.hit_delay += ticks

    def _position(self, env, team, freeze, delay, seed=None):
        seed = int(self.rng.integers(2 ** 31)) if seed is None else seed
        return Position(team, seed, freeze, delay, self.expert.tracker, self.expert.level,
                        env.bridge.battle.tick)

    def decide(self, obs, ctx, delay=None, budget=None):
        """The action for this board (0: wait)."""
        cfg, self.then = self.cfg, None
        t0 = time.perf_counter()
        delay = cfg.delay if delay is None else delay
        started = start(self.expert, obs, ctx, cfg, self.rng, delay)
        if started is None:
            return 0
        env, (search, seed) = ctx._env, started
        position = self._position(env, ctx.team, 0, delay, seed)
        sim = Simulator(env, env.bridge.snapshot_state(), position, cfg)
        budget, spent, first = budget or cfg.budget, 0.0, True
        if not cfg.overrule:
            search.deep_rounds = lambda width=1: ()          # could not change the move
        for batch in search.rounds():
            price = sum(cost(j, search.done, cfg) for j in batch)
            if not first and budget and spent + price > budget:
                break
            for job in batch:
                search.done[job] = sim.run(job)
            spent += price
            first = False
        self.search = search
        self.asked += 1
        self.spent.append(spent)
        self.model_ms.append((time.perf_counter() - t0) * 1e3)
        best = search.options[search.ranking[0]]
        self.then = best.then
        return best.action

    def _prepare(self, env, team):
        cfg = self.cfg
        sim = Simulator(env, env.bridge.snapshot_state(), self._position(env, team, 0, 0), cfg)
        self.prepared = Prepared(env.bridge.battle.tick, cfg)
        for batch in self.prepared.rounds():
            for job in batch:
                self.prepared.done[job] = sim.run(job)

    def _react(self, obs, ctx, tick):
        """Answers the opponent's play just seen: (landing tick, action, second action)."""
        found, why = None, "off"
        if self.prepared is not None:
            found, why = self.prepared.answer(Case(*self.expert.tracker.history[-1][1:]), obs, ctx, self.expert)
        self.reactions[why] = self.reactions.get(why, 0) + 1
        if found and found[0].action:
            return tick + self.cfg.hit_delay, found[0].action, found[0].then
        # Nothing prepared, or waiting looked best among few replies: all options, at once.
        react = self.cfg.react
        return tick + react, self.decide(obs, ctx, react, self.cfg.react_budget), self.then

    def act(self, obs, mask, ctx):
        cfg, tick = self.cfg, ctx._env.bridge.battle.tick
        watch(self.expert, ctx.team, cfg)
        self.expert._track(ctx)
        plays = len(self.expert.tracker.history)
        surprised = plays > self.known and cfg.react > 0
        self.known = plays
        playable = bool(mask[1:].any())
        if surprised and playable:
            self.pending = self._react(obs, ctx, tick)
            self.prepared = None
        elif self.pending is None and playable and tick % cfg.ask < ctx._env.frame_skip:
            self.pending = tick + cfg.delay, self.decide(obs, ctx), self.then
        if cfg.ponder and playable and tick % cfg.ponder_every < ctx._env.frame_skip:
            self._prepare(ctx._env, ctx.team)
        if self.pending is None or tick < self.pending[0]:
            return 0
        (_, action, then), self.pending = self.pending, None
        if not mask[action]:
            return 0                              # the board moved on: the play is lost
        if action and then:
            self.pending = tick + 1, then, None   # on the next step
        return action


def make_player(spec):
    return ThinkPlayer(config_from_spec(spec))
