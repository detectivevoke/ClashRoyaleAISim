"""``opponent=sharp``: the simulated opponent plays like the person who keeps beating the player.

``ProModel`` (cards, answers and places from strong ladder games) and two things it lacks:

* **Value spells.** A Rocket on a Musketeer beside her tower pays: the troop *and* the tower damage count.
  Each sampled opponent has its own threshold, a share of the spell's cost.
* **Punishing.** When we have spent down and it has not, it attacks at once instead of saving up. Our
  elixir is ours to know; a good opponent counts it from our plays.

The big spells are found by ``snipe``, which the practice bots (``experts.sharp``) use too.
"""

import math

from crsim.rl import bots as B
from crsim.rl import opponent as O
from crsim.rl import search as S

GREED = (0.65, 1.0)                # a big spell must win this share of its cost: drawn once per opponent
LOW, AHEAD = 3.5, 2.5              # we are below LOW and it is AHEAD of us: it attacks
TOWER = 12.0                       # elixir of a whole princess tower, as in the score
REACH = 1500.0                     # half a princess tower


def attacks(card):
    """A card that goes for the tower by itself."""
    return O.card(card).wincon or card in ("GoblinBarrel", "Graveyard")


def snipe(battle, team, cards):
    """The best big spell of ``cards`` on ``team``'s troops: (share of its cost won, card, x, y) in the game's
    coordinates, or None. Tower damage counts, and the circle is moved to catch the tower if it can."""
    from crsim.rl.decision_exposed import spell
    spells = [(k, s) for k, s in ((k, spell(k)) for k in cards) if s]
    if not spells:
        return None
    units, towers = [], []
    for u in battle.units:
        if u.side != team or u.dead or u.hp is None:
            continue
        if u.kind == "princess":
            towers.append((u.entity.x, u.entity.y, u.hp.maximum, u.hp.hit_points))
        elif u.kind != "king":
            units.append((u.entity.x, u.entity.y, B.unit_value(u.card) / max(u.hp.maximum, 1), u.hp.hit_points,
                          O.card(u.card).air))
    best = None
    for k, (radius, hit, at_tower, ground, cost) in spells:
        for x, y, *_ in units:
            spots = [(x, y)]
            for a, b, _, _ in towers:
                d = math.hypot(a - x, b - y)
                need = d - (radius + REACH) + 100.0            # how far towards the tower
                if 0 < need <= 0.8 * radius:
                    spots.append((x + (a - x) * need / d, y + (b - y) * need / d))
            for px, py in spots:
                gain = sum(w * min(hp, hit) for a, b, w, hp, air in units
                           if (a - px) ** 2 + (b - py) ** 2 <= radius ** 2 and not (air and ground))
                gain += sum(TOWER * min(at_tower, left) / full for a, b, full, left in towers
                            if math.hypot(a - px, b - py) <= radius + REACH)
                if best is None or gain / cost > best[0]:
                    best = (gain / cost, k, px, py)
    return best


class Punish:
    """Attacks when we have spent down and it has not."""

    def _punish(self, battle):
        purse = battle.sides[self.team].elixir / 10000.0
        if purse >= LOW or self.elixir - purse < AHEAD:
            return False
        ours, theirs = O.board(battle, self.team)
        if O.threat(ours, theirs) is not None:
            return False
        attack = [k for k in self.hand if attacks(k) and S._cost(k) <= self.elixir]
        if not attack:
            return False
        k = min(attack, key=S._cost)
        i, lane = O.card(k), O.HabitModel._weak_lane(self, battle)
        y = 6500 if i.troop_spell else O.TOP - 1500 if i.hp >= 3500 else O.RIVER_Y + 1500
        return self.play(battle, k, O.LANE_X[lane], y)


class SnipeModel(Punish, S.OpponentModel):
    """``opponent=snipe``: the calm ``script`` and only the two things a human adds: a big spell on troops that
    pays with the tower damage, and an attack when we are broke. ``sharp`` and its many habits made every
    single simulation a different game: 27 wins against 34 of 36 (round "mini")."""

    GREED = 0.8
    SEE = 12                                  # ticks before it can throw at a troop it has not seen yet

    def __init__(self, tracker, team, rng, cfg, level=11):
        super().__init__(tracker, team, rng, cfg, level)
        self.first = None

    def _act(self, battle):
        n = len(battle.plays)
        super()._act(battle)
        if len(battle.plays) != n or battle.game_over or battle.tick < 90:
            return
        found = snipe(battle, self.team, [k for k in self.hand if S._cost(k) <= self.elixir])
        if found and found[0] >= self.GREED:
            self.first = battle.tick if self.first is None else self.first
            if battle.tick - self.first >= self.SEE:
                self.first = None
                self.play(battle, found[1], *self._ours(found[2], found[3]))
            return
        self.first = None
        self._punish(battle)


class SharpModel(Punish, O.ProModel):
    def __init__(self, tracker, team, rng, cfg, level=11):
        super().__init__(tracker, team, rng, cfg, level)
        self.greed = float(rng.uniform(*GREED))

    def _act(self, battle):
        n = len(battle.plays)
        super()._act(battle)
        if len(battle.plays) == n and battle.tick >= 90 and not battle.game_over:
            self._punish(battle)

    def _spell(self, battle, cards, ours):
        seen = {r[0].id for r in ours}                         # what it has had time to see
        if seen:
            found = snipe(battle, self.team, [k for k in cards if O.card(k).spell])
            if found and found[0] >= self.greed:
                return self.play(battle, found[1], *self._ours(found[2], found[3]))
        return super()._spell(battle, cards, ours)
