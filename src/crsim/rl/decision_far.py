"""Look 15 s ahead at the few best moves (``far``, ticks; 0: off).

The usual look stops after 3 s (12 at most) and nobody on our side plays another card in it, so running it
further only piles up nonsense. Here BOTH sides go on: the sampled opponent as ever, ours by ``Ours``: it
answers what comes across with the real hand and elixir, sends the Hog when it can be paid for, and throws
away nothing. So an option that leaves us broke meets the next push broke, and one that keeps the elixir gets
to use it.

Only waiting, the best Hog and the best ``far_top`` options by the usual look are run, each against the same ``far_foes``
opponents. Their score becomes a mix, ``far_weight`` of it the far one: far ends are noisy, near ones blind."""

import math

from crsim.rl import opponent as O
from crsim.rl import search as S
from crsim.rl.experts import hard as HB
from crsim.rl.experts import hog28 as H

SEND, PUNISH, FULL = 7.0, 3.0, 9.0


def check(cfg):
    if cfg.far < 0 or cfg.far_top < 1 or cfg.far_foes < 1 or not 0.0 <= cfg.far_weight <= 1.0:
        raise ValueError("far must be >= 0, far_top and far_foes at least 1, far_weight from 0 to 1")
    if cfg.far and (cfg.far <= cfg.horizon or cfg.far % 5):
        raise ValueError("far must be beyond horizon, in multiples of 5 ticks")


class Ours(HB.Reflex):
    """Our side from the option on: defend, send the Hog when it can be paid for, never sit on a full bar."""

    def __init__(self, team, foe):
        super().__init__(team)
        self.foe = foe

    def _act(self, battle):
        n = battle.sides[self.them].elixir
        super()._act(battle)
        if battle.sides[self.them].elixir < n:
            return                                         # it answered something
        ours, theirs = O.board(battle, self.team)
        if O.threat(ours, theirs) is not None:
            return
        side = battle.sides[self.them]
        self.names = {H.card_key(side.deck[i].name): side.deck[i].name for i in side.hand.slots if i >= 0}
        purse = side.elixir / 10000.0
        can = [k for k in self.names if S._cost(k) <= purse and k != "Mirror"]
        runner = [k for k in can if O.card(k).wincon]
        if runner and (purse >= SEND or self.foe.elixir <= PUNISH):
            self.play(battle, runner[0], O.LANE_X[self._weak_lane(battle)], O.RIVER_Y + 1500)
        elif purse >= FULL:
            small = [k for k in can if not O.card(k).spell and not O.card(k).building and k not in runner]
            if small:
                self.play(battle, min(small, key=S._cost), O.LANE_X[self._weak_lane(battle)], O.TOP - 1500)


def both(model, team):
    """Both sides of a fork. ``model`` is kept as ``.models[0]``: the score reads its hand and elixir."""
    return HB._Both(model, Ours(team, model))


def chosen(rows, top):
    """Which options are run far: ``rows`` are (ref, waits, is a win condition, score, prior)."""
    line = sorted(rows, key=lambda r: (-r[3], -r[4]))
    out = line[:top]
    for wanted in (1, 2):
        best = next((r for r in line if r[wanted]), None)
        if best is not None and best not in out:
            out.append(best)
    return [r[0] for r in out]


def mixed(near, far, weight):
    """The score of an option from its usual one and its far ones."""
    if abs(near) >= 1.0:
        return near
    n = math.atanh(near)
    f = sum(math.atanh(min(max(v, -0.999), 0.999)) for v in far) / len(far)
    return math.tanh((1.0 - weight) * n + weight * f)


def add_far(env, team, expert, options, cfg, seed, delay):
    """Mix the far look into ``option.outcome`` (``decision.DecisionPlayer``; live: ``decision_think``)."""
    from crsim.bridge import Bridge
    from crsim.rl import decision_exposed
    from crsim.seeding import rng as _seeded_rng
    import copy
    rows = [(i, not o.action, bool(o.action) and O.card(o.card).wincon, o.outcome["score"], o.prior)
            for i, o in enumerate(options)]
    first = chosen(rows, cfg.far_top)
    scfg = S.SearchConfig(opponent=cfg.opponent, unit_weight=cfg.units, score=cfg.score)
    root = env.bridge.battle
    base = S.score_state(root, team)
    base["bell"] = cfg.bell
    decision_exposed.note(base, root, cfg)
    start, landings = env.bridge.snapshot_state(), []
    scratch = Bridge.from_state(start)
    for g in range(cfg.far_foes):
        model = S.determinise(scratch, team, expert.tracker, _seeded_rng([seed, g]), scfg, expert.level)
        fork = Bridge.from_state(start)
        fork.battle.sides[1 - team].elixir = scratch.battle.sides[1 - team].elixir
        S._advance(fork, model, delay)
        landings.append((fork.snapshot_state(), model))
    for i, o in enumerate(options):
        if i not in first:
            o.outcome["score"] -= 3.0                    # below every option that was run far
            continue
        ends = []
        for state, model in landings:
            fork, model, t = Bridge.from_state(state), copy.deepcopy(model), 0
            S._apply(env, fork, team, o.action)
            if o.then:
                S._advance(fork, model, env.frame_skip)
                S._apply(env, fork, team, o.then)
                t = env.frame_skip
            S._advance(fork, both(model, team), cfg.far - t)
            ends.append(S.leaf_value(fork.battle, team, base, scfg, model))
        o.outcome["score"] = mixed(o.outcome["score"], ends, cfg.far_weight)
        o.outcome["balance"] = round(o.outcome["score"], 2)
