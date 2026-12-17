"""An enemy building that shoots our tower from its own side (X-Bow, Mortar): see it in time.

It deploys for 3.5 s, so a 3 s prediction shows no damage from it and waiting looks free while
there is still time to answer. ``DecisionConfig.siege`` (ticks; 0: off) does two things, only
while such a building stands within reach of one of our living towers:

* ``look``: every option is predicted ``siege`` ticks ahead, if that is more than ``horizon``;
* ``extra_options``: cards are also offered where they take its fire or reach it: a building and
  each troop between it and the tower, and beside it.

Which buildings count follows from their range and where they stand, not from a list of cards.
Only the observation is read.
"""

import math

from crsim.card_data_all import CARDS
from crsim.rl import bots as B
from crsim.rl.experts import hog28 as H

TOWERS = ((B.LANE_X[0], 6500.0), (B.LANE_X[1], 6500.0), (9000.0, 3000.0))      # ours: left, right, king
RADII = 2000.0                     # range is measured between the edges of the two
LONG_RANGE = 7500.0                # below this no building reaches a tower from across the river


def check(cfg):
    if cfg.siege < 0 or cfg.siege % 5:
        raise ValueError("siege must be a multiple of 5 ticks, or 0")
    if cfg.siege and cfg.horizon <= 0:
        raise ValueError("siege needs horizon > 0")
    from crsim.rl import decision_lookahead
    if cfg.siege and decision_lookahead.wanted(cfg):
        raise ValueError("siege does not work with follow, score_every, deep or score=strategic or lead: they simulate elsewhere")


def standing(view):
    """The enemy buildings that reach one of our living towers: [(x, y)], our view."""
    out = []
    for r in view.enemy:
        if not r["building"] or r["row"] in ("KingTower", "PrincessTower"):
            continue
        reach = float((CARDS.get(r["row"]) or {}).get("range") or 0)
        if reach >= LONG_RANGE and any(
                alive and math.hypot(r["x"] - x, r["y"] - y) <= reach + RADII
                for (x, y), (alive, _) in zip(TOWERS, view.own_towers)):
            out.append((r["x"], r["y"]))
    return out


def look(cfg, view):
    """How many ticks ahead to predict on this board."""
    return max(cfg.horizon, cfg.siege) if cfg.siege and standing(view) else cfg.horizon


def extra_options(options, view):
    """``options`` and the answers to a standing siege building that are not among them."""
    from crsim.rl.decision import Option
    have = {o.action for o in options}
    out = list(options)
    for x, y in standing(view)[:1]:
        inward = 1 if x < B.W / 2 else -1
        ahead = min(y - 1500, 15500.0)
        for s in view.playable:
            if s.info.spell:
                continue
            spots = (((x, 13000.0), (x + inward * 2000, 13000.0), (x + inward * 4500, 12000.0))
                     if s.info.building else ((x, ahead), (x + inward * 2000, 15000.0), (x, 11000.0)))
            for px, py in spots:
                a = int(view.place(s, min(max(px, 500), B.W - 500), py))
                if a and a not in have:
                    have.add(a)
                    out.append(Option(a, H.card_key(s.info.row), s.cost, px, py, "defend", 0.05))
    return out
