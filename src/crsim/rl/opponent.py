"""A fuller simulated opponent for the lookahead: ``opponent=habits`` of the decision player.

``search.OpponentModel`` (``opponent=script``, the default) answers a Hog, answers a troop deep
in its half, and spends at 8.5 elixir. It never casts a damage spell, supports a push or
defends early. ``HabitModel`` keeps its public-information rule (a sampled hand and
elixir, its plays through the engine's own path) and adds:

* **Hand.** A whole 8-card deck is sampled (seen cards, then a known deck that fits, then
  common cards) and cycled in order: a card comes back only after four others.
* **Habits of this game**, from the public play log: at what elixir each card was played
  unprovoked and where, what answered each of our cards and where, and how often each card
  was used. They start from loose priors, so nothing needs to be known about the opponent.
* **Play.** In this order: answer our troops across the river with the card that fits by its
  stats and by habit; damage spells on clusters worth it or on a tower they finish; support
  behind its own push; otherwise save until the elixir at which it has been seen to spend.

All randomness (thresholds, reaction time, tastes) is drawn once, when the opponent is sampled.
Within one sample the policy is deterministic, so every option of a decision meets the same
opponent. It reads the sampled state, the board and the play log, and never which bot it faces.
"""

import math

import numpy as np

from crsim import env as _env
from crsim.battle import resolve_card_row
from crsim.rl import bots as B
from crsim.rl import pro_prior as P
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H

W, TOP, RIVER_Y, LANE_X = B.W, B.H, B.RIVER_Y, B.LANE_X
TPS = B.TICKS_PER_S

_INFO = {}


def card(key):
    """``bots.CardInfo`` of a card key."""
    info = _INFO.get(key)
    if info is None:
        try:
            row = resolve_card_row(key)
        except Exception:
            row = key
        info = _INFO[key] = B.card_info(row, S._cost(key), S._is_spell(key) or row in B._TROOP_SPELLS)
    return info


_ROWS = {}


def _row(name):
    """(elixir value, flies, hits air, only attacks buildings) of a unit row."""
    r = _ROWS.get(name)
    if r is None:
        stats = _env._ALL_CARDS.get(name) or {}
        r = _ROWS[name] = (B.unit_value(name), bool(stats.get("flying_height", 0)),
                           bool(stats.get("attacks_air", False)), bool(stats.get("target_only_buildings")))
    return r


def _lane(x):
    return 0 if x < W / 2 else 1


def board(battle, team):
    """(our units, theirs) without the towers, in our coordinates: (unit, x, y, elixir worth now,
    flies, hits air, only attacks buildings, is a building)."""
    ours, theirs = [], []
    flip = team == 1
    for u in battle.units:
        if u.dead or u.hp is None or u.kind in ("princess", "king"):
            continue
        x, y = u.entity.x, u.entity.y
        if flip:
            x, y = W - x, TOP - y
        value, air, hits_air, runner = _row(u.card)
        r = (u, x, y, value * max(u.hp.hit_points / max(u.hp.maximum, 1), 0.3), air, hits_air, runner,
             u.kind == "building")
        (ours if u.side == team else theirs).append(r)
    return ours, theirs


def threat(ours, theirs):
    """Our most advanced group across the river that their units do not match yet, or None:
    (its units, the one in front, its worth, whether all of it flies)."""
    best = None
    for lane in (0, 1):
        g = [r for r in ours if not r[7] and r[2] > RIVER_Y + 500 and _lane(r[1]) == lane]
        if not g:
            continue
        front = max(g, key=lambda r: r[2])
        value = sum(r[3] for r in g)
        all_air = all(r[4] for r in g)
        met = sum(r[3] * (0.6 if r[7] else 1.0) for r in theirs
                  if r[2] > RIVER_Y - 3000 and abs(r[1] - front[1]) < 7000 and (r[5] or not all_air))
        if met < 0.9 * value and (best is None or front[2] > best[1][2]):
            best = (g, front, value, all_air)
    return best


def _hit(info, x, y, ours):
    """Elixir worth of our units that a spell at (x, y) covers."""
    return sum(r[3] for r in ours if (r[1] - x) ** 2 + (r[2] - y) ** 2 <= info.radius ** 2
               and not (info.ground_only and r[4]))


def best_target(info, ours):
    """(elixir won, x, y) of the best spot on our units for a damage spell."""
    best = (-info.cost, 0.0, 0.0)
    for r in ours:
        if not (info.ground_only and r[4]):
            gain = _hit(info, r[1], r[2], ours) - info.cost
            if gain > best[0]:
                best = (gain, r[1], r[2])
    return best


class WatchingTracker(H.OpponentTracker):
    """``OpponentTracker`` that also notes the board each time the opponent plays, or does not.
    Everything here is on screen in a real game."""

    #: Upper elixir edge of each bucket, and the loose prior: plays a second, unprovoked.
    EDGES = (4.0, 6.0, 8.0, 9.5, 10.1)
    PRIOR = (0.03, 0.06, 0.12, 0.25, 0.6)
    PRIOR_S = 5.0                  # the prior is worth this many seconds of watching

    def __init__(self, team):
        super().__init__(team)
        self.quiet = {}            # their card -> [(x, y)] played with nothing to answer
        self.answer = {}           # our card -> {their card: [(our lane, x, y)]}
        self.gains = {}            # their damage spell -> [elixir it won when cast on our units]
        self.passed = {}           # their damage spell -> the best win they held it through
        self.waited = [0.0] * len(self.EDGES)        # seconds without a threat, by their elixir
        self.spent = [0] * len(self.EDGES)           # unprovoked plays, by their elixir
        self.first_seen = {}       # id of our unit -> tick
        self.faced, self.met = set(), set()          # our leading units: seen as a threat; answered
        self.before = (5.0, None, ())                # (elixir, threat, our units) one look ago

    def __copy__(self):
        """A plain tracker: the copies that go on inside a simulation have nothing to learn."""
        t = H.OpponentTracker(self.team)
        t.__dict__.update({k: getattr(self, k) for k in t.__dict__})
        return t

    @classmethod
    def bucket(cls, elixir):
        return next(i for i, e in enumerate(cls.EDGES) if elixir < e)

    def update(self, battle):
        n, at = len(self.history), self.prev_tick
        super().update(battle)
        if len(self.history) < n:                    # a new battle
            n, at = 0, 0.0
        if battle.tick <= at:
            return
        ours, theirs = board(battle, self.team)
        for r in ours:
            self.first_seen.setdefault(r[0].id, battle.tick)
        elixir, was, then = self.before
        for _, k, x, y in self.history[n:]:
            self._note(k, x, y, elixir, was, then)
            elixir = max(elixir - S._cost(k), 0.0)
        now = threat(ours, theirs)
        if now is None and battle.tick >= 90:
            self.waited[self.bucket(self.elixir)] += (battle.tick - at) / TPS
        elif now is not None and self.elixir >= 4.0:
            self.faced.add(now[1][0].id)
        for k in {h[1] for h in self.history}:
            i = card(k)
            if i.spell and i.damage_spell and self.elixir >= i.cost + 0.5 and not self.out_of_hand(k):
                old = [r for r in ours if battle.tick - self.first_seen[r[0].id] >= 20]
                self.passed[k] = max(self.passed.get(k, -9.0), best_target(i, old)[0])
        self.before = (self.elixir, now, ours)

    def _note(self, k, x, y, elixir, was, ours):
        i = card(k)
        if i.spell and i.damage_spell:
            hit = _hit(i, x, y, ours)
            if hit > 0.5:
                self.gains.setdefault(k, []).append(hit - i.cost)
                return
        elif was is not None and y > RIVER_Y - 1000:
            front = was[1]
            self.met.add(front[0].id)
            self.faced.add(front[0].id)
            self.answer.setdefault(H.card_key(front[0].card), {}).setdefault(k, []).append((_lane(front[1]), x, y))
            return
        self.quiet.setdefault(k, []).append((x, y))
        self.spent[self.bucket(elixir)] += 1

    def rates(self):
        """Unprovoked plays a second in each elixir bucket."""
        return tuple((n + p * self.PRIOR_S) / (s + self.PRIOR_S)
                     for n, s, p in zip(self.spent, self.waited, self.PRIOR))

    def answer_rate(self):
        return (len(self.met) + 3.0) / (len(self.faced) + 4.0)


class HabitModel(S.OpponentModel):
    """One sampled opponent: a deck in cycle order, its elixir, and its tastes."""

    def __init__(self, tracker, team, rng, cfg, level=11):
        super().__init__(tracker, team, rng, cfg, level)
        self._deal(tracker, rng)
        self.lean = {k: self._lean(k) for k in self.hand + self.queue}
        est = 5.0 if tracker is None else tracker.elixir
        # The count of visible plays is nearly exact; the noise is for a play missed.
        self.elixir = float(min(max(est + 0.25 * cfg.elixir_noise * rng.normal(), 0.0), 10.0))
        notes = tracker if isinstance(tracker, WatchingTracker) else WatchingTracker(team)
        self.quiet = {k: len(v) for k, v in notes.quiet.items()}
        self.answer = {k: {c: (len(v), v[-1]) for c, v in by.items()} for k, by in notes.answer.items()}
        self.rates, self.answer_rate = notes.rates(), notes.answer_rate()
        self.first_seen = {r: t for r, t in notes.first_seen.items()}
        self.met = frozenset(notes.met)
        self.react = int(rng.integers(8, 21))            # ticks between seeing and answering
        self.margin = {}                                 # a spell must win this much elixir
        for k in self.hand + self.queue:
            if card(k).spell and card(k).damage_spell:
                cast = notes.gains.get(k, [])[-4:]
                at = [*cast, float(rng.uniform(0.5, 3.0))][int(rng.integers(len(cast) + 1))]
                if rng.random() < 0.8:                   # it has let this much go by
                    at = max(at, notes.passed.get(k, -9.0) + 0.25)
                self.margin[k] = max(at, -1.0)
        self.taste = {k: float(g) for k, g in zip(self.hand + self.queue, 0.5 * rng.gumbel(size=8))}
        self.spot = {k: v[int(rng.integers(len(v)))] for k, v in notes.quiet.items()}
        self.fuses = [float(f) for f in rng.exponential(size=8)]      # when it next spends freely
        self.nerve = [float(u) for u in rng.random(size=16)]          # which threats it lets through

    def _lean(self, k):
        """How much this card is played unprovoked, before any habit shows (log odds)."""
        i = card(k)
        return 1.0 * (i.wincon or i.troop_spell) - 1.0 * i.building + 0.1 * i.cost

    def _suits(self, ours, k):
        """Prior belief that ``k`` answers our card (log odds), beyond the fit of its stats."""
        return 0.0

    def _deal(self, tracker, rng):
        """Complete the sampled hand to an 8-card deck, in cycle order."""
        have = self.hand + [k for k in self.queue if k not in self.hand]
        if len(have) < 8:
            seen = [] if tracker is None else tracker.seen()
            fits = [keys for _, _, keys in S.infer_decks(seen) if set(have) - set(seen) <= keys]
            rest = [k for k in sorted(fits[0]) if k not in have] if fits else []
            rest = [rest[int(i)] for i in rng.permutation(len(rest))]
            pool = [(k, n) for k, n in sorted(S._POOL.items()) if k not in have and k not in rest]
            p = np.array([n for _, n in pool], dtype=float)
            rest += [pool[int(i)][0] for i in rng.choice(len(pool), size=8, replace=False, p=p / p.sum())]
            # The cards played last are the last to come back.
            self.queue = rest[:8 - len(have)] + self.queue

    # -- one decision -------------------------------------------------------------------------

    def _act(self, battle):
        tick, passed = battle.tick, 0 if self.last_tick is None else battle.tick - self.last_tick
        self.regen(battle)
        if tick < 90 or battle.game_over:
            return
        ours, theirs = board(battle, self.team)
        for r in ours:
            self.first_seen.setdefault(r[0].id, tick)
        ours = [r for r in ours if tick - self.first_seen[r[0].id] >= self.react]
        now = threat(ours, theirs)
        if now is None:
            self.fuses[0] -= self.rates[WatchingTracker.bucket(self.elixir)] * passed / TPS
        cards = [k for k in self.hand if S._cost(k) <= self.elixir + 1e-6 and k != "Mirror"]
        if not cards:
            return
        if now is not None and self._answers(now[1][0].id) and self._defend(battle, cards, now):
            return
        if self._spell(battle, cards, ours):
            return
        if now is None and self.fuses[0] <= 0 and self._spend(battle, cards, theirs):
            self.fuses.append(self.fuses.pop(0) + 1.0)

    def _answers(self, unit):
        return unit in self.met or self.nerve[unit % len(self.nerve)] < self.answer_rate

    # -- answering --------------------------------------------------------------------------

    def _fit(self, k, g, front, value, all_air):
        """How well card ``k`` answers the group (None: not at all)."""
        i = card(k)
        used = self.answer.get(H.card_key(front[0].card), {}).get(k, (0, None))[0]
        score = 0.8 * math.log1p(used) + self.taste.get(k, 0.0) + self._suits(H.card_key(front[0].card), k)
        if i.spell:
            if not i.damage_spell:
                return score if used else None           # a Tornado, if it has been used this way
            hit = _hit(i, front[1], front[2], g)
            if hit < i.cost - 0.5:
                return None
            return score + hit - i.cost
        if all_air and not i.hits_air:
            return None
        hp = sum(r[0].hp.hit_points for r in g)
        power = i.dps * (min(len(g), 3) if i.splash else 1)
        score += 2.0 * min(power * 5.0 / max(hp, 1.0), 1.0)
        if front[6] and i.building:
            score += 2.0
        if i.wincon:
            score -= 4.0
        elif i.tank and not used:
            score -= 1.0
        return score - 0.8 * max(i.cost - value, 0.0) - 0.1 * i.cost

    def _defend(self, battle, cards, now):
        g, front, value, all_air = now
        scored = [(s, k) for s, k in ((self._fit(k, g, front, value, all_air), k) for k in cards)
                  if s is not None]
        if not scored:
            return False
        score, k = max(scored)
        # A small threat is left to the towers unless the answer is cheap or elixir is plenty.
        if value < 2.0 and S._cost(k) > value + 1.0 and self.elixir < 8.0:
            return False
        if score < -2.0:
            return False
        i, (_, x, y) = card(k), front[:3]
        lane = _lane(x)
        inward = 1 if lane == 0 else -1
        used = self.answer.get(H.card_key(front[0].card), {}).get(k)
        if used and not i.spell and (i.building or i.ranged):      # these are put in a favourite place
            was, px, py = used[1]
            at = (px if was == lane else W - px, py)
        elif i.spell:
            at = (x, y + 500)
        elif i.building:
            at = (W / 2 - inward * 1000, TOP - 10000)
        elif i.ranged or all_air:
            at = (LANE_X[lane] + inward * 2000, max(TOP - 5000, y + 2000))
        elif i.count >= 3:
            at = (x, y + 1200)
        else:
            at = (x, y + 2500)
        return self.play(battle, k, min(max(at[0], 500), W - 500), min(max(at[1], RIVER_Y + 1500), TOP - 1500))

    # -- spells -----------------------------------------------------------------------------

    def _spell(self, battle, cards, ours):
        best = None
        for k in cards:
            i = card(k)
            if not i.spell or not i.damage_spell:
                continue
            gain, x, y = best_target(i, ours)
            gain -= self.margin.get(k, 1.0)
            if gain >= 0 and (best is None or gain > best[0]):
                best = (gain, k, x, y)
            if i.cost >= 4 and not i.ground_only:
                for u in battle.units:
                    if u.side == self.team and u.kind == "princess" and not u.dead \
                            and u.hp.hit_points <= 0.2 * u.hp.maximum:
                        x, y = self._ours(u.entity.x, u.entity.y)
                        if best is None or best[0] < 2.0:
                            best = (2.0, k, x, y)
        return bool(best) and self.play(battle, best[1], best[2], best[3])

    # -- attacking --------------------------------------------------------------------------

    def _spend(self, battle, cards, theirs):
        push = [r for r in theirs if not r[7] and r[3] >= 2.0 and 12000 < r[2] < TOP - 6000]
        lead = min(push, key=lambda r: r[2]) if push else None
        best = None
        for k in cards:
            i, times = card(k), self.quiet.get(k, 0)
            if i.spell and not i.troop_spell and not times:
                continue
            s = self.taste.get(k, 0.0) + math.log1p(2 * times) + self.lean.get(k, 0.0)
            if best is None or s > best[0]:
                best = (s, k, lead is not None and not i.spell and not i.building)
        if best is None:
            return False
        _, k, follows = best
        i = card(k)
        if follows and not self.spot.get(k):
            lane = _lane(lead[1])
            if i.wincon:
                at = (LANE_X[lane], RIVER_Y + 1500)
            else:
                at = (lead[1], min(max(lead[2] + 2500, RIVER_Y + 1500), TOP - 1500))
        elif self.spot.get(k):
            at = self.spot[k]
        else:
            lane = self._weak_lane(battle)
            if i.troop_spell:
                at = (LANE_X[lane], 6500)
            elif i.spell:
                at = (LANE_X[lane], 6500)
            elif i.building:
                at = (W / 2, TOP - 9000)
            elif i.wincon and i.hp < 3500:
                at = (LANE_X[lane], RIVER_Y + 1500)
            else:
                at = (LANE_X[lane], TOP - 1500)
        return self.play(battle, k, *at)

    def _weak_lane(self, battle):
        hp = [0.0, 0.0]
        for u in battle.units:
            if u.side == self.team and u.kind == "princess" and not u.dead and u.hp is not None:
                hp[_lane(self._ours(u.entity.x, u.entity.y)[0])] = u.hp.hit_points
        return 0 if hp[0] <= hp[1] else 1


class ProModel(HabitModel):
    """``HabitModel`` whose priors are counts from strong ladder games (``crsim.rl.pro_prior``):
    which decks exist, which card answers which, what is played when nothing is going on."""

    def _deal(self, tracker, rng):
        history = [] if tracker is None else tracker.history
        recent = [k for _, k, _, _ in history[-4:]]
        deck = P.sample_deck([] if tracker is None else tracker.seen(), rng)
        rest = [k for k in deck if k not in recent]
        rest = [rest[int(i)] for i in rng.permutation(len(rest))]
        self.hand, self.queue = rest[:4], rest[4:] + recent

    def _lean(self, k):
        return math.log(P.quiet_rate(k) / 0.1)

    def _suits(self, ours, k):
        return math.log(P.answer_rate(ours, k) / 0.1)
