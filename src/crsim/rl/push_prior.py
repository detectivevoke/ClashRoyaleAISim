"""What the opponent plays in the next 10 to 15 s, as a spread of cases: counts from strong ladder
games (``rl/data/push_counts.json``, tools/push_guess.py), not rules and not a trained network.

Once a second the opponent plays something or nothing. Three tables say which, each from what is
public at that moment and each falling back to a coarser one where it was seen too seldom:

* WHEN: the chance of a play this second, by their elixir, the time since their last play, where
  that went, and whether we have just played;
* WHAT: how often each card they can hold and pay for is the one, by the same situation; times a
  factor for the card that went before it, for elixir against cost, and for a pair of cards this
  opponent has already played together;
* WHERE: the part of the field and whether it is the lane of their last play.

Played forward second by second (``sample``), cheap cards bring the next ones into hand, elixir
grows while nothing comes, and one card, a cycle, a slow build, a rush or a wait come out as often
as they do in the counts. Nothing names a card or a combination. A second in which nothing comes is
information too: the time since their last play and their elixir change, and so does the spread.
"""

import json
import os

import numpy as np

from crsim.rl import bots as B
from crsim.rl import opponent as O
from crsim.rl import pro_prior as P
from crsim.rl import search as S

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "push_counts.json")
ZONES = ("back", "home", "bridge", "deep")     # from the owner's side: y below 8000, 14000, 18000, the rest
ROLES = ("win", "spell", "building", "cheap", "troop", "big")
TOGETHER = 200                                  # ticks: a card played so soon after another goes with it
PATTERNS = ("nothing", "cycle", "spell", "build", "rush", "split", "counter", "defence", "other")
_T = None
_ROLE = {}


def zone(y):
    return 0 if y < 8000 else 1 if y < 14000 else 2 if y < 18000 else 3


def role(k):
    if k not in _ROLE:
        i, cost = O.card(k), S._cost(k)
        _ROLE[k] = (0 if i.wincon or i.troop_spell else 1 if i.spell else 2 if i.building else
                    3 if cost <= 2 else 5 if cost >= 5 else 4)
    return _ROLE[k]


def step(edges, v):
    return sum(v >= e for e in edges)


def rate_of(tick):
    return (3.0 if tick >= 4800 else 2.0 if tick >= 2400 else 1.0) / 2.8


class Side:
    """One player as the other sees it: plays [(tick, card, x, y)] from its own side, elixir."""

    __slots__ = ("plays", "elixir", "pairs")

    def __init__(self, plays=(), elixir=5.0, pairs=None):
        self.plays, self.elixir = list(plays), elixir
        if pairs is None:
            pairs = {(a[1], b[1]) for a, b in zip(self.plays, self.plays[1:]) if b[0] - a[0] <= TOGETHER}
        self.pairs = pairs

    def copy(self):
        return Side(self.plays, self.elixir, set(self.pairs))

    def play(self, t, k, x, y):
        if self.plays and t - self.plays[-1][0] <= TOGETHER:
            self.pairs.add((self.plays[-1][1], k))
        self.plays.append((t, k, x, y))
        self.elixir = max(self.elixir - S._cost(k), 0.0)


def situation(side, tick, ours):
    """(gap, last zone, threat) of this second. ``ours``: tick of our last play, or None."""
    gap = 400 if not side.plays else tick - side.plays[-1][0]
    last = 4 if not side.plays or gap > 2 * TOGETHER else (
        5 if role(side.plays[-1][1]) == 1 else zone(side.plays[-1][3]))
    since = 999 if ours is None else tick - ours
    return step((20, 40, 70, 120, 200, 300), gap), last, step((30, 60, 120), since)


class Tables:
    def __init__(self, doc):
        self.when = {k: v for k, v in doc["when"].items()}
        self.what, self.base = doc["what"], doc["base"]
        self.role, self.pair = doc["role"], doc["pair"]
        self.cost, self.again = doc["cost"], doc["again"]
        self.where, self.lane = doc["where"], doc["lane"]
        self.rolewhere, self.rolepair = doc["rolewhere"], doc["rolepair"]
        self.memo = {}

    @staticmethod
    def _rate(cell, prior, weight):
        n, of = cell or (0, 0)
        return (n + weight * prior) / (of + weight)

    def hazard(self, sit, elixir, phase):
        """Chance of a play in this second."""
        key = sit, min(int(elixir), 10), phase
        if key not in self.memo:
            (gap, last, threat), e, ph = key
            p = self._rate(self.when.get("%d" % e), 0.15, 10)
            p = self._rate(self.when.get("%d,%d" % (e, gap)), p, 30)
            p = self._rate(self.when.get("%d,%d,%d" % (e, gap, threat)), p, 30)
            p = self._rate(self.when.get("%d,%d,%d,%d" % (e, gap, threat, last)), p, 60)
            self.memo[key] = self._rate(self.when.get("%d,%d,%d,%d,%d" % (e, gap, threat, last, ph)), p, 60)
        return self.memo[key]

    def odds(self, k, sit, elixir, before, again):
        """How much card ``k``, if in hand, is the one to come; ``before``: the card it would go with."""
        key = k, sit, min(int(elixir), 10), before, again
        v = self.memo.get(key)
        if v is None:
            gap, last, threat = sit
            r, c = role(k), min(int(S._cost(k)), 8)
            if S._cost(k) > elixir + 0.75:
                v = 0.0
            else:
                base = self._rate(self.base.get(k), 0.12, 20)
                all_of = self._rate(self.role.get("%d" % r), 0.12, 20)
                here = "%d,%d,%d" % (gap // 2, last, threat)
                lift = self._rate(self.role.get("%d|%s" % (r, here)), all_of, 100) / all_of
                v = self._rate(self.what.get(k + "|" + here), base * lift, 60)
                at = self.cost.get("%d,%d" % (c, min(int(elixir), 10)))
                v *= self._rate(at, 1.0, 50) if at else 1.0
                if before:
                    rp = self._rate(self.rolepair.get("%d,%d" % (role(before), r)), 1.0, 50)
                    v *= self._rate(self.pair.get(before + "|" + k), rp, 30)
                    v *= self.again[int(again)]
            self.memo[key] = v
        return v

    def place(self, k, last, rng, lane):
        """A tile for ``k`` from its owner's side: the part of the field, the lane, a tile used there."""
        key = "place", k, last
        if key not in self.memo:
            r = np.array(self.rolewhere.get("%d,%d" % (role(k), last)) or (1, 1, 1, 1), dtype=float)
            own = np.array(self.where.get("%s,%d" % (k, last)) or (0, 0, 0, 0), dtype=float)
            p = own + 20.0 * (r + 0.5) / (r + 0.5).sum()
            tiles = [[], [], [], []]
            for xy, n in P.counts().place.get(k, {}).items():
                x, y = (int(v) * 1000 + 500 for v in xy.split(","))
                tiles[zone(y)].append((n, x, y))
            for z, y in enumerate((2500, 10500, 14500, 25500)):
                tiles[z] = sorted(tiles[z], reverse=True)[:4] or [(1, 3500, y)]
            self.memo[key] = p / p.sum(), tiles, self._rate(self.lane.get("%d,%d" % (role(k), last)), 0.6, 20)
        p, tiles, same = self.memo[key]
        z = int(np.searchsorted(np.cumsum(p), rng.random()))
        z = min(z, 3)
        n = np.array([t[0] for t in tiles[z]], dtype=float)
        _, x, y = tiles[z][min(int(np.searchsorted(np.cumsum(n / n.sum()), rng.random())), len(n) - 1)]
        if (lane if rng.random() < same else 1 - lane) == 1:
            x = 18000 - x
        return float(x), float(y)


def tables():
    global _T
    if _T is None:
        with open(PATH, encoding="utf8") as f:
            _T = Tables(json.load(f))
    return _T


def spread(side, tick, ours, hand, T=None):
    """(chance of a play this second, {card: its share}) for a known or sampled hand."""
    T = T or tables()
    sit = situation(side, tick, ours)
    near = side.plays and tick - side.plays[-1][0] <= TOGETHER
    before = side.plays[-1][1] if near else None
    w = {k: T.odds(k, sit, side.elixir, before, (before, k) in side.pairs) for k in hand}
    total = sum(w.values())
    if total <= 0:
        return 0.0, {}
    phase = 0 if tick < 2400 else 1 if tick < 4800 else 2
    return T.hazard(sit, side.elixir, phase), {k: v / total for k, v in w.items()}


def sample(side, tick, ours, rng, ticks=200, deck=None, T=None):
    """One future: [(tick, card, x, y)] of their plays in the next ``ticks``, from their side."""
    T = T or tables()
    s, out = side.copy(), []
    seen = list(dict.fromkeys(p[1] for p in s.plays))
    deck = deck or P.sample_deck(seen, rng)
    recent = [p[1] for p in s.plays[-4:]]
    rest = [k for k in deck if k not in recent]
    known = [k for k in rest if k in seen]           # played four or more plays ago: in hand
    rest = known + [k for k in (rest[int(i)] for i in rng.permutation(len(rest))) if k not in known]
    hand, queue = rest[:4], rest[4:] + recent
    for t in range(tick, tick + ticks, 20):
        p, share = spread(s, t, ours, hand, T)
        if share and rng.random() < p:
            keys = list(share)
            k = keys[min(int(np.searchsorted(np.cumsum([share[c] for c in keys]), rng.random())), len(keys) - 1)]
            last = situation(s, t, ours)[1]
            lane = int(s.plays[-1][2] >= B.W / 2) if s.plays else int(rng.integers(2))
            x, y = T.place(k, last, rng, lane)
            at = t + int(rng.integers(0, 20))
            s.play(at, k, x, y)
            out.append((at, k, x, y))
            hand.remove(k)
            if queue:
                hand.append(queue.pop(0))
            queue.append(k)
        s.elixir = min(s.elixir + rate_of(t), 10.0)
    return out


def pattern(origin, after, threat):
    """What ``after``, the plays that followed ``origin`` (tick, card, x, y), were. ``threat``: we had
    just played when ``origin`` came."""
    if not after:
        return "nothing"
    if all(role(p[1]) == 1 for p in after):
        return "spell"
    bodies = [p for p in after if role(p[1]) not in (1, 2)]
    ahead = [p for p in bodies if zone(p[3]) >= 2]
    lane = origin[2] >= B.W / 2
    start = zone(origin[3])
    if not ahead:
        if all(S._cost(p[1]) <= 2 for p in after):
            return "cycle"
        if not bodies:
            return "defence"
        if start == 0 and any((p[2] >= B.W / 2) == lane for p in bodies):
            return "build"
        return "split" if any((p[2] >= B.W / 2) != lane for p in bodies) else "defence"
    if start == 0:
        return "build" if any((p[2] >= B.W / 2) == lane for p in ahead) else "split"
    if start == 1:
        return "counter" if threat else "build"
    return "rush" if any((p[2] >= B.W / 2) == lane for p in ahead) else "split"
