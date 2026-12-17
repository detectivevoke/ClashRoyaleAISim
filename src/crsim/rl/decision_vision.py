"""Variable vision: how far and how widely to look depends on what is coming. Off at 0; ``DecisionConfig``:

``clock``    the player's clock: seconds until an enemy troop reaches our tower, from where it stands,
             its speed and its range. While the next one arrives within ``clock`` ticks less ``pad``,
             predict until it arrives and ``pad`` ticks more; else the normal look. With ``crossing``
             the longer of the two counts.
``breadth``  while such a troop is on its way and none is at the tower yet, the best ``breadth``
             options (waiting always among them) are judged again, with either or both of:
``answers``  what we can still do LATER: after each option, up to so many of our plays, from the hand
             and elixir we will have then, are tried at each of ``moments`` later times. An option is
             worth its best later play (or none). One is chosen for all the opponents, never one for
             each: we will not know which of them is true. 0: we play nothing more.
``futures``  what THEY may still do: so many futures are drawn from what strong players do next
             (crsim.rl.push_prior: one card, a cycle, a slow build, a rush, a wait, as often as counted).
             All options meet all of them; the ``foes`` that tell the options apart stand for the
             rest, each with the weight of those it stands for. 0: ``foes`` scripted opponents.
``keep``     the later play chosen is the plan: at the next decisions it is among the options, and another
             play must beat waiting for its moment, then playing it, by ``keep`` elixir. It is dropped
             as soon as they play again: then everything is judged anew.
``contact``  the same wide look while a troop is AT our tower and no other is on its way: so many ticks ahead.
``distinct`` several tiles of one card often come to exactly the same thing: only the best of them takes
             a place among the ``breadth`` options, and among the later plays that meet every opponent.
``lean``     the score is the mean over the opponents less ``lean`` x its distance to the worst.

So waiting is not judged as if we never played again, which a longer look alone does.
Three modes: "quiet" (nothing near), "coming", "contact". ``STATS`` counts the work of each.
Only the observation and the public play log are read. Budgets are fixed: games repeat exactly.
"""

import collections
import copy
import math

import numpy as np

from crsim import env as _env
from crsim.bridge import Bridge
from crsim.card_data_all import CARDS
from crsim.rl import bots as B
from crsim.rl import decision_bell
from crsim.rl import decision_exposed
from crsim.rl import decision_hold as DH
from crsim.rl import decision_siege as DG
from crsim.rl import opponent as O
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

TOWERS = DG.TOWERS                 # ours: left, right, king
EDGES = 1500.0                     # the radii of a tower and a troop: range counts between edges
PACE = 1100.0                      # units a second at speed 60, measured in the engine
CHARGE = 1.75                      # a Prince runs most of the way
NEAR_S = 1.0                       # closer than this it is at the tower
SMALL = 1.0                        # elixir: less than this does not set the clock
STEP = 20                          # ticks between two decisions: later answers come on these
MEET = 60                          # ticks before arrival: the last good moment for an answer
CHECKED = 3                        # later answers that meet every opponent; the rest meet the first
Plan = collections.namedtuple("Plan", "action card cost x y due plays")     # ``plays``: how many they had made
MODES = ("quiet", "coming", "contact")
STATS = {}                         # mode: [decisions, simulations, ticks simulated]


def check(cfg):
    if min(cfg.clock, cfg.pad, cfg.breadth, cfg.moments, cfg.answers, cfg.futures, cfg.keep, cfg.contact) < 0 or cfg.foes < 1 or not 0 <= cfg.lean <= 1:
        raise ValueError("the settings of decision_vision must not be negative, lean at most 1")
    if cfg.contact and not cfg.breadth:
        raise ValueError("contact needs breadth")
    if cfg.clock % 5 or cfg.pad % 5 or cfg.contact % 5:
        raise ValueError("clock, contact and pad must be multiples of 5 ticks")
    if cfg.breadth and not cfg.clock:
        raise ValueError("breadth needs clock")
    if cfg.keep and not (cfg.breadth and cfg.answers):
        raise ValueError("keep needs breadth and answers")
    if cfg.clock:
        from crsim.rl import decision_lookahead
        if cfg.horizon <= 0 or cfg.horizon % 5 or decision_lookahead.wanted(cfg):
            raise ValueError("clock needs a horizon in steps of 5 and does not work with follow, score_every, "
                             "deep or score=strategic or lead")
        if cfg.breadth and (cfg.quiet or cfg.pull):
            raise ValueError("breadth does not work with quiet or pull")


# -- the clock ------------------------------------------------------------------------------

def arrivals(view):
    """[(seconds until it can hit a tower of ours, unit)] of the enemy troops, soonest first."""
    out = []
    for r in view.enemy:
        if r["building"] or r["row"] in ("KingTower", "PrincessTower") or r["value"] * r["frac"] < SMALL:
            continue
        lane = 0 if r["x"] < B.W / 2 else 1
        x, y = TOWERS[lane] if view.own_towers[lane][0] else TOWERS[2]
        if r["air"] or r["y"] <= B.RIVER_Y:
            way = math.hypot(r["x"] - x, r["y"] - y)
        else:                                        # over its bridge
            bx = B.LANE_X[lane]
            way = math.hypot(r["x"] - bx, r["y"] - B.RIVER_Y) + math.hypot(bx - x, B.RIVER_Y - y)
        stats = CARDS.get(r["row"]) or {}
        way -= float(stats.get("range") or 0) + EDGES
        speed = max(O.card(r["row"]).speed or 60, 30) / 60.0 * PACE
        if stats.get("charge_range"):
            speed *= CHARGE
        out.append((max(way, 0.0) / speed + (1.0 if r["deploying"] else 0.0), r))
    return sorted(out, key=lambda a: a[0])


def clock(cfg, view):
    """(mode, ticks to look ahead, ticks until the next arrival or 0, the unit that arrives)."""
    ahead = arrivals(view)
    near = bool(ahead) and ahead[0][0] < NEAR_S
    for s, r in ahead:
        if s < NEAR_S:
            continue
        ticks = int(math.ceil(s * B.TICKS_PER_S / 5.0)) * 5
        if ticks + cfg.pad <= cfg.clock:
            return "contact" if near else "coming", max(ticks + cfg.pad, cfg.horizon), ticks, r
        break
    if near and cfg.contact:
        return "contact", max(cfg.contact, cfg.horizon), max(cfg.contact, cfg.horizon), None
    return "contact" if near else "quiet", cfg.horizon, 0, None


def widens(cfg, mode):
    return bool(cfg.breadth) and (mode == "coming" or mode == "contact" and bool(cfg.contact))


def note(mode, sims, ticks, new=True):
    s = STATS.setdefault(mode, [0, 0, 0])
    s[0] += bool(new)
    s[1] += sims
    s[2] += ticks


# -- what else may come ------------------------------------------------------------------------

class Planned:
    """An opponent that plays one drawn future (crsim.rl.push_prior), each card as soon as it is due
    and paid for, and still answers our troops on its side as the scripted opponent does."""

    def __init__(self, model, plan):
        self.model, self.plan, self.ahead = model, list(plan), 0

    elixir = property(lambda self: self.model.elixir)
    hand = property(lambda self: self.model.hand)

    def act(self, battle):
        m = self.model
        m.regen(battle)
        if self.plan and battle.tick >= self.plan[0][0]:
            _, k, x, y = self.plan[0]
            if S._cost(k) <= m.elixir + 0.5:
                self.plan.pop(0)
                m.play(battle, k, x, y)
                return
            if battle.tick > self.plan[0][0] + 100:
                self.plan.pop(0)                     # spent on something else
        if any(u.side == m.team and not u.dead and u.kind not in ("princess", "king") and u.hp is not None
               and m._ours(u.entity.x, u.entity.y)[1] >= B.RIVER_Y - 500 for u in battle.units):
            m.act(battle)


def futures(battle, team, tracker, n, ticks, rng):
    """``n`` equally likely futures: [(tick, card, x, y)], in our coordinates."""
    from crsim.rl import push_prior as Q
    flip = lambda p: (p[0], p[1], B.W - p[2], B.H - p[3])  # noqa: E731
    side = Q.Side([flip(p) for p in tracker.history], tracker.elixir)
    ours = max((p[0] // 50 for p in battle.plays if p[1] == team), default=None)
    return [[flip(p) for p in Q.sample(side, int(battle.tick), ours, rng, ticks)] for _ in range(n)]


def telling(values, n):
    """[(column, weight)]: ``n`` columns that stand for all. ``values[option][future]``. Two futures are
    alike if the options compare alike in them: only what changes the decision is told apart."""
    v = np.array(values, dtype=float)
    v = v - v.mean(0)
    far = np.abs(v[:, :, None] - v[:, None, :]).sum(0)      # future x future
    chosen = [int(np.argmin(far.sum(1)))]
    while len(chosen) < min(n, v.shape[1]):
        near = far[:, chosen].min(1)
        gain = [np.maximum(near - far[:, c], 0).sum() if c not in chosen else -1.0 for c in range(v.shape[1])]
        if max(gain) <= 1e-9:
            break
        chosen.append(int(np.argmax(gain)))
    owner = np.argmin(far[:, chosen], 1)
    return [(c, float(np.mean(owner == i))) for i, c in enumerate(chosen)]


class _Line:
    """One board running on, with the opponent in it."""

    def __init__(self, fork, model, t=0):
        self.fork, self.model, self.t = fork, model, t

    def copy(self):
        return _Line(Bridge.from_state(self.fork.snapshot_state()), copy.deepcopy(self.model), self.t)

    def to(self, end):
        """Runs to ``end``; returns the ticks it took."""
        ran = end - self.t
        S._advance(self.fork, self.model, ran)
        self.t = end
        return ran


# -- the plan ---------------------------------------------------------------------------------

def still(plan, view, tracker):
    """``plan``, or None once they have played again or its moment is long past."""
    if plan is None or len(tracker.history) != plan.plays or view.tick > plan.due + 2 * STEP:
        return None
    return plan


def with_plan(options, plan, view, obs):
    from crsim.rl.decision import Option
    if plan is None or not obs["action_mask"][plan.action] or any(o.action == plan.action for o in options):
        return options
    return options + [Option(plan.action, plan.card, plan.cost, plan.x, plan.y, "defend", 0.05)]


def prefer(options, plan, view, keep):
    """While the plan stands, waiting until its moment, then playing it, gains ``keep`` elixir."""
    if plan is None:
        return
    want = plan.action if view.tick >= plan.due - STEP / 2 else 0
    for o in options:
        s = o.outcome["score"]
        if o.action == want and not o.then and abs(s) < 1.0:
            o.outcome["score"] = round(math.tanh(math.atanh(s) + keep / S.SearchConfig().value_scale), 9)


def planned(plan, best, later, view, tracker, delay):
    """The plan from now on, ``best`` being what is played now."""
    if later and later.get(best.key):
        o, t = later[best.key]
        return Plan(o.action, o.card, o.cost, o.x, o.y, view.tick + t, len(tracker.history))
    return None if best.action or later else plan


# -- the wide look -----------------------------------------------------------------------------

def _later(env, fork, team, expert, cfg):
    """Our options on a simulated board, from what we would see there: the rules' order, one tile of
    every card before the second of any."""
    from crsim.rl import decision as D
    shell = S._shell(env, fork)
    shell._trackers = None                       # not the live env's
    ctx = _env.PolicyContext(shell, team)
    obs = shell._encode(fork.snapshot(), team)
    mask = obs["action_mask"]
    if not mask[1:].any():
        return []
    me = copy.copy(expert)
    me.events, me.decision_ms, me.search_ms = [], [], []
    me.tracker = None
    me._track(ctx)
    view = B.View(obs, mask, ctx)
    found = [o for o in D.offer(me, obs, ctx, view, cfg) if o.action and not o.then and o.intent != "cycle"]
    found.sort(key=lambda o: -o.prior)
    rank, tiles = [], {}
    for i, o in enumerate(found):
        tiles[o.card] = tiles.get(o.card, 0) + 1
        rank.append((tiles[o.card], i, o))
    return [o for *_, o in sorted(rank, key=lambda r: r[:2])][:cfg.answers]


def moments(cfg, delay, look, arrive):
    """When a later play may land: ticks after the option does."""
    last = max(min(arrive - delay - MEET, look - 40) // STEP * STEP, STEP)
    return sorted({max(last * (i + 1) // cfg.moments // STEP * STEP, STEP) for i in range(cfg.moments)})


def keeper(view, expert, cfg):
    """A function: the elixir that playing an option later costs us, as ``hold`` and ``edge`` charge it now."""
    hand = [H.card_key(s.info.row) for s in view.slots]
    flying = DH.in_flight(view, expert.tracker) if expert.tracker is not None else []

    def kept(o):
        if expert.tracker is None:
            return 0.0
        info = O.card(o.card)
        cost = 0.0 if info.wincon or view.elixir >= cfg.edge_full else cfg.edge * (cfg.edge_double if view.double else 1.0)
        if cfg.hold and (info.spell or info.building):
            cost += cfg.hold * DH.holding_cost(o, view, expert.tracker, hand, flying)
        return cost * (1.0 - decision_bell.weight(view.tick)) if cfg.bell else cost
    return kept


def charged(value, cost):
    """A score after paying ``cost`` elixir."""
    if cost and abs(value) < 1.0:
        return math.tanh(math.atanh(value) - cost / S.SearchConfig().value_scale)
    return value


def first_of(rows, n, distinct):
    """The first ``n`` of ``rows`` [(what it came to, row)]; with ``distinct`` no two that came to the same."""
    out, seen = [], set()
    for what, row in rows:
        if len(out) < n and not (distinct and what in seen):
            seen.add(what)
            out.append(row)
    return out


def with_runner(first, order, is_runner):
    """``first``, the last of them given up for the best win condition play if it holds none."""
    best = next((o for o in order if is_runner(o)), None)
    if best is None or any(is_runner(o) for o in first) or len(first) < 3:
        return first
    return first[:-1] + [best]


def widen(env, team, expert, options, view, cfg, seed, delay, look, arrive, kept_action=None):
    """Judge the best options again with what we can do later (see the module). Sets their
    ``outcome``; the others fall below them. Returns {option key: (later option, its tick) or None}."""
    from crsim.rl import decision as D
    order = sorted(options, key=lambda o: (o.action != 0, o.action != kept_action, -o.outcome["score"], -o.prior))
    first = first_of([((o.card, o.partner, o.outcome["score"], o.outcome["enemy_tower_damage"]), o) for o in order],
                     cfg.breadth, cfg.distinct)
    if cfg.runner:
        first = with_runner(first, order, lambda o: o.action and O.card(o.card).wincon)
    rest = [o for o in order if not any(o is f for f in first)]
    scfg = S.SearchConfig(opponent=cfg.opponent, unit_weight=cfg.units, score=cfg.score)
    root = env.bridge.battle
    base = S.score_state(root, team)
    base["bell"] = cfg.bell
    decision_exposed.note(base, root, cfg)
    towers = D._tower_hp(root, team), D._tower_hp(root, 1 - team)
    start = env.bridge.snapshot_state()
    plans_of = [None] * cfg.foes
    if cfg.futures and expert.tracker is not None:
        plans_of = futures(root, team, expert.tracker, cfg.futures, delay + look, _seeded_rng([seed, 7]))
    bases, landings = [], []
    for g, plan in enumerate(plans_of):
        fork = Bridge.from_state(start)
        model = S.determinise(fork, team, expert.tracker, _seeded_rng([seed, g]), scfg, expert.level)
        bases.append({**base, "their_elixir": model.elixir} if cfg.score == "pro" else base)
        if plan is not None:
            model = Planned(model, plan)
        S._advance(fork, model, delay)
        landings.append(_Line(fork, model))
    when, kept = moments(cfg, delay, look, arrive), keeper(view, expert, cfg)
    sims = ticks = 0

    def end(line, g, cost=0.0):
        nonlocal sims, ticks
        sims += 1
        ticks += line.to(look)
        b = line.fork.battle
        v = charged(S.leaf_value(b, team, bases[g], scfg, line.model), cost)
        return v, max(towers[0] - D._tower_hp(b, team), 0), max(towers[1] - D._tower_hp(b, 1 - team), 0)

    def judged(rows):
        mean = sum(w * r[0] for (_, w), r in zip(cases, rows))
        return mean - cfg.lean * (mean - min(r[0] for r in rows))

    ran = []                                     # every option against every opponent, nothing played later
    for o in first:
        stops, none = [[] for _ in when], []     # stops[moment][opponent]
        for g, landing in enumerate(landings):
            line = landing.copy()
            S._apply(env, line.fork, team, o.action)
            if o.then:                           # two cards: the second lands a step later
                ticks += line.to(5)
                S._apply(env, line.fork, team, o.then)
            for i, t in enumerate(when if cfg.answers else ()):
                ticks += line.to(t)
                stops[i].append(line.copy())
            none.append(end(line, g))
        ran.append((o, stops, none))
    cases = [(g, 1.0 / len(landings)) for g in range(len(landings))]
    if plans_of[0] is not None:                  # the few futures that tell the options apart
        cases = sorted(telling([[r[0] for r in none] for _, _, none in ran], cfg.foes), key=lambda c: -c[1])
    plans = {}
    for o, stops, none in ran:
        best, plan = [none[g] for g, _ in cases], None
        tried = []
        for t, lines in zip(when, stops if cfg.answers else ()):
            g = cases[0][0]
            if lines[g].fork.battle.game_over:
                continue
            for a in _later(env, lines[g].fork, team, expert, cfg):
                cost = kept(a)
                line = lines[g].copy()
                S._apply(env, line.fork, team, a.action)
                tried.append((end(line, g, cost), a, t, lines, cost))
        tried.sort(key=lambda r: -r[0][0])
        for row, a, t, lines, cost in first_of([((r[1].card, r[2], r[0]), r) for r in tried], CHECKED, cfg.distinct):
            rows = [row]
            for g, _ in cases[1:]:
                line = lines[g].copy()
                S._apply(env, line.fork, team, a.action)
                rows.append(end(line, g, cost))
            if judged(rows) > judged(best):
                best, plan = rows, (a, t)
        score = judged(best)
        o.outcome = {"our_tower_damage": int(sum(w * r[1] for (_, w), r in zip(cases, best))),
                     "enemy_tower_damage": int(sum(w * r[2] for (_, w), r in zip(cases, best))),
                     "balance": round(score, 2), "score": score}
        plans[o.key] = plan
    for o in rest:
        o.outcome["score"] -= 3.0                # below every option that was judged widely
    note("coming", sims, ticks, new=False)
    return plans
