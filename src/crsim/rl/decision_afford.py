"""What tools/any_losses.py found in games lost to ``hard_any``: the answer to an attack was in hand
but the elixir was gone, or the building had no good tile on offer. All off at 0; ``DecisionConfig``:

``afford``    a play pays ``afford`` x what it takes from our best answer to what comes next: an enemy
              troop already walking towards us that the short look ends before, or a card they have
              shown, may hold again and can pay for. Each is set against the elixir we will have when
              it arrives, with the play and without it. So elixir costs nothing while nothing is
              coming or enough is left, and much when the answer could no longer be paid. A body or
              building placed on our side still answers in part (``BODY``), and our troops already in
              the way lower the need. Unlike ``hold`` it counts elixir, and unlike ``reserve`` it
              counts what is on the board and charges plays made against smaller attacks.
``walls``     while an enemy troop is on its way, a building is offered on more tiles.
``crossing``  while an enemy troop is crossing the river, look this many ticks ahead (siege does the
              same for an X-Bow); 0: no.

Values of answers come from ``decision_hold.table`` (simulated card against card). Only the
observation and the public play log are read.
"""

import math

from crsim.rl import bots as B
from crsim.rl import decision_hold as DH
from crsim.rl import opponent as O
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H

BODY = 0.6                         # share of its answer a troop or building still gives once placed
MEET_Y = 13000.0                   # we answer an attacker about here
REACH_Y = 9000.0                   # from here on it hits a tower
PAY_S = 2.5                        # an attacker played at the bridge can be answered this much later
WALLS = tuple((x, y) for y in (9500.0, 11500.0) for x in (7500.0, 9500.0, 10500.0)) + ((5500.0, 12500.0), (12500.0, 12500.0))
_OWNER = None


def check(cfg):
    if cfg.afford < 0 or cfg.crossing < 0 or cfg.crossing % 5:
        raise ValueError("afford must not be negative, crossing a multiple of 5 ticks, or 0")
    if (cfg.afford or cfg.crossing) and cfg.horizon <= 0:
        raise ValueError("afford and crossing need horizon > 0")
    if cfg.crossing and (cfg.deep or cfg.score_every or cfg.follow != "idle"):
        raise ValueError("crossing does not work with deep, score_every or follow")


def _card_of(row):
    """The card of a unit: the one of ``DH.table`` that consists of the fewest kinds of units."""
    global _OWNER
    if _OWNER is None:
        _OWNER = {}
        for k, rows in sorted(DH.table()["units"].items(), key=lambda kv: -len(kv[1])):
            for r in rows:
                _OWNER[r] = k
    return _OWNER.get(row) or H.card_key(row)


def _troops(view):
    return [r for r in view.enemy if not r["building"] and r["row"] not in ("KingTower", "PrincessTower")]


def _speed(card):
    return max(O.card(card).speed or 60, 30) / 60.0 * 1000.0       # units a second


def coming(view, tracker, horizon):
    """{card: (how likely, seconds until we must have paid)} of the attackers ahead of us."""
    out = {}
    values = DH.table()["values"]
    look = horizon / B.TICKS_PER_S
    for r in _troops(view):
        k = _card_of(r["row"])
        if k not in values or (r["y"] - REACH_Y) / _speed(k) <= look:
            continue                                # the simulation sees what it does
        ours = sum(o["value"] * max(o["frac"], 0.25) for o in view.own if o["y"] < B.RIVER_Y + 3000
                   and abs(o["x"] - r["x"]) < 7000 and not (r["air"] and not o["hits_air"])
                   and o["row"] not in ("KingTower", "PrincessTower"))
        p = max(1.0 - ours / max(O.card(k).cost, 1.0), 0.0)
        t = max((r["y"] - MEET_Y) / _speed(k), 0.0)
        if p > out.get(k, (0.0, 0.0))[0]:
            out[k] = (p, t)
    if tracker is not None:
        per_s = _rate(view)
        for k in tracker.seen():
            ready = DH.readiness(tracker, k)
            wait = max(O.card(k).cost - tracker.elixir, 0.0) / per_s
            if k in values and ready >= 0.75 and wait <= 3.0 and ready > out.get(k, (0.0, 0.0))[0]:
                out[k] = (ready, wait + PAY_S)
    return out


def _rate(view):
    return (1.0 if not view.double else 3.0 if view.tick >= 4800 else 2.0) / 2.8


def price(o, view, hand, ahead):
    """Elixir that playing ``o`` takes from our answer to the worst of ``ahead``."""
    alive = [f for a, f in view.own_towers[:2] if a]
    hp = 3052.0 * (min(alive) if alive else 1.0)
    gone = (o.card, o.partner)
    left = [h for h in hand if h not in gone]
    worst, rate = 0.0, _rate(view)
    for k, (p, t) in ahead.items():
        have = min(view.elixir + rate * t, 10.0)
        rest = min(view.elixir - o.cost + rate * t, 10.0)
        before = DH._answer(k, hand, have, hp)
        after = DH._answer(k, left, rest, hp)
        if o.y < B.RIVER_Y and not O.card(o.card).spell:
            after = max(after, BODY * DH._answer(k, [c for c in gone if c], 10.0, hp))
        worst = max(worst, p * (before - after))
    return worst


def adjust(options, view, expert, cfg):
    ahead = coming(view, expert.tracker, cfg.horizon)
    if not ahead:
        return
    hand, scale = [H.card_key(s.info.row) for s in view.slots], S.SearchConfig().value_scale
    for o in options:
        s = o.outcome["score"]
        if o.action and abs(s) < 1.0:
            cost = cfg.afford * price(o, view, hand, ahead)
            if cost:
                o.outcome["score"] = round(math.tanh(math.atanh(s) - cost / scale), 9)
                o.outcome["balance"] = round(o.outcome["score"], 2)


def look(cfg, view):
    """How many ticks ahead to predict on this board."""
    if cfg.crossing > cfg.horizon and any(
            11000 < r["y"] < 19500 and r["value"] * r["frac"] >= 1.0 for r in _troops(view)):
        return cfg.crossing
    return cfg.horizon


def extra_options(options, view):
    """``options`` and more tiles for a building while something is on its way."""
    from crsim.rl.decision import Option
    foes = [r for r in _troops(view) if r["y"] < 23000]
    have, out = {o.action for o in options}, list(options)
    for s in view.playable if foes else ():
        if s.info.building and not s.info.spell:
            for x, y in WALLS:
                a = int(view.place(s, x, y))
                if a and a not in have:
                    have.add(a)
                    out.append(Option(a, H.card_key(s.info.row), s.cost, x, y, "defend", 0.05))
    return out
