"""Strong test opponents: a lookahead player for any deck, ``hard_bait`` and ``hard_xbow``.

``HardBot`` decides every ``every`` env steps. It lists plays (each affordable card on the spots
people use it on, spells on what they would hit), runs each on a fork of the battle against a
sampled opponent (``crsim.rl.opponent``: its hand, elixir and habits guessed from its visible
plays), and takes the best simulated outcome. Six things the 2.8 Hog player does not have:

* **Later is an option.** Every good play is also tried 0.5 s from now; if it is worth more
  then, the bot waits. An Inferno Tower goes down as the Hog arrives, not before.
* **A long look** (``horizon``, 5.5 s), long enough for a Goblin Barrel or an X-Bow to pay.
* **An answer kept back.** Without a threat it may not spend below what its answer to their Hog
  costs when the Hog can arrive (``reserve``), and a defensive building waits for its target
  and then always goes down (``rule``).
* **Patience.** It thinks of playing only with a reason: a threat, an opening (they have just
  spent, or their answer to the Barrel is out of hand), or nearly full elixir.
* **Our own answers.** After the option our side still defends with what it has left (``Reflex``),
  so spending the elixir or the card that the next Hog needs shows in the score.
* **Pairs.** A card that opens an attack is also tried with a second card right behind it.

Information: its own hand and elixir, the board, and the public play log. The fork's hidden side is
overwritten by the sample before anything runs (test_hard_bots). The play lands ``delay`` env steps
after it was chosen.

Decks: Log Bait as people commonly play it, and X-Bow Cycle (``rl.decks``). ``SPOTS`` are the places the
user and top players use; the simulation chooses among them.
"""

import copy
import math

import numpy as np

from crsim import env as _env
from crsim.bridge import Bridge
from crsim.rl import bots as B
from crsim.rl import opponent as O
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

W, TOP, RIVER_Y, LANE_X = B.W, B.H, B.RIVER_Y, B.LANE_X

SIEGE = ("Xbow", "Mortar")
BAIT = ("GoblinBarrel", "Princess", "GoblinGang", "Knight", "InfernoTower", "IceSpirits", "Rocket", "Log")
XBOW = ("Xbow", "Tesla", "IceGolemite", "Knight", "Archer", "Skeletons", "Log", "Fireball")

# Where a card goes when nothing has to be answered. Our coordinates, left half; also offered mirrored.
SPOTS = {
    "Xbow": ((3500, 13500), (8500, 8500)),
    "Princess": ((8500, 5500), (3500, 13500)),
    "GoblinGang": ((3500, 14500), (8500, 9500)),
    "Knight": ((3500, 14500), (8500, 500)),
    "Archer": ((8500, 500), (5500, 13500)),
    "IceGolemite": ((5500, 14500), (8500, 500)),
    "IceSpirits": ((3500, 14500),),
    "Skeletons": ((3500, 14500), (8500, 10500)),
}
ANY = ((3500, 14500), (8500, 500))
NEAR = RIVER_Y + 3500                           # enemies this close are a threat
GUARD = ((8500, 10500), (8500, 8500))           # a defensive building, between the towers
SMALL_SPELLS = ("Log", "Arrows", "Zap", "BarbLog", "Snowball")


class Play:
    """An option: ``action`` (0: nothing), in ``wait`` ticks from its landing time, then ``then``."""
    __slots__ = ("action", "card", "cost", "wait", "then", "value")

    def __init__(self, action, card=None, cost=0.0, wait=0, then=0):
        self.action, self.card, self.cost, self.wait, self.then = int(action), card, cost, wait, then
        self.value = None

    def __repr__(self):
        return "%s@%d+%d=%.3f" % (self.card, self.action, self.wait, self.value or 0.0)


class Reflex(O.HabitModel):
    """Our own side after an option: it only answers what comes across, with what is left in our
    real hand and elixir. Without it a play that leaves us unable to stop the next Hog costs nothing."""

    def __init__(self, team):
        self.team, self.them = 1 - team, team           # the model's "us" is the side it faces
        self.answer, self.taste, self.first_seen, self.met = {}, {}, {}, frozenset()
        self.react = 10
        self.last_tick = None

    def _act(self, battle):
        ours, theirs = O.board(battle, self.team)
        tick = battle.tick
        for r in ours:
            self.first_seen.setdefault(r[0].id, tick)
        now = O.threat([r for r in ours if tick - self.first_seen[r[0].id] >= self.react], theirs)
        if now is None:
            return
        side = battle.sides[self.them]
        names = [side.deck[i].name for i in side.hand.slots if i >= 0]
        self.names = {H.card_key(n): n for n in names}
        self.elixir = side.elixir / 10000.0
        self.hand = list(self.names)
        cards = [k for k in self.hand if S._cost(k) <= self.elixir and k != "Mirror"]
        if cards:
            self._defend(battle, cards, now)

    def play(self, battle, k, x, y):
        gx, gy = self._game(x, y)
        try:
            return bool(battle.play_card(self.them, self.names[k], int(gx), int(gy)))
        except Exception:
            return False


class _Both:
    def __init__(self, *models):
        self.models = models

    def act(self, battle):
        for m in self.models:
            m.act(battle)


class HardBot(_env.Policy):
    """A lookahead player for any deck."""

    def __init__(self, deck, name="hard", horizon=110, first=70, guesses=2, every=2, delay=1,
                 opponent="habits",
                 edge=0.35, later=(10,), refine=2, pairs=2, rule=1, reflex=1,
                 patience=1, siege=2.0, sharp=0, lead=0):
        self.deck, self.name = tuple(deck), name
        self.horizon, self.guesses, self.every, self.delay = horizon, guesses, every, delay
        self.opponent, self.edge, self.later, self.refine = opponent, edge, tuple(later), refine
        self.first, self.reflex = min(first, horizon), reflex
        self.rule, self.sharp = rule, sharp
        self.lead = lead                                # levels its cards are ahead (tools/decision_eval.py deals them)
        self.patience, self.siege, self.pairs = patience, siege, pairs
        self.scfg = S.SearchConfig(opponent=opponent)
        self.reset(None)

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)
        self.tracker, self.pending, self.step = None, [], 0
        self.level, self.asked = 11, 0
        self.log = []                                   # (tick, options best first), for tools

    def act(self, obs, mask, ctx):
        self.watch(ctx)
        self.step += 1
        if self.pending:
            due, action = self.pending[0]
            if self.step < due:
                return 0
            self.pending.pop(0)
            if mask[action]:
                return action
            self.pending = []
            return 0
        if not mask[1:].any() or self.step % self.every:
            return 0
        best = self.decide(obs, mask, ctx)
        if best.action and not best.wait:
            self.pending = [(self.step + self.delay, best.action)]
            if best.then:
                self.pending.append((self.step + self.delay + 1, best.then))
            if not self.delay:
                return self.pending.pop(0)[1]
        return 0

    def watch(self, ctx):
        """Note the opponent's visible plays."""
        if self.tracker is None:
            self.tracker = O.WatchingTracker(ctx.team)
        self.tracker.update(ctx._env.bridge.battle)

    # -- what could be played ---------------------------------------------------------------

    def options(self, view, why="full"):
        out, taken = [], set()
        keep = self.reserve(view)

        def add(slot, x, y):
            a = int(view.place(slot, min(max(x, 500), W - 500), min(max(y, 500), TOP - 500)))
            if a and a not in taken:
                taken.add(a)
                out.append(Play(a, H.card_key(slot.info.row), slot.cost))
        near = sorted((r for r in view.enemy if r["row"] not in ("KingTower", "PrincessTower")),
                      key=lambda r: r["y"])
        front = [r for r in near if not r["building"] and r["y"] < NEAR][:2]
        heavy = [r for r in near if not r["building"] and self._heavy(r) and r["y"] < NEAR]
        guard = [r for r in view.own if r["building"] and r["y"] > 11000
                 and r["row"] not in ("KingTower", "PrincessTower")]
        towers = [k for k in (0, 1) if view.enemy_towers[k][0]]
        # What comes may be answered at its price; a lone Ice Spirit does not buy a Knight that
        # leaves the next Hog free. Nothing is kept back once their attacker is here.
        worth = 99.0 if heavy else max((view.enemy_cluster_value(r["x"], r["y"], 3000, True) for r in front),
                                       default=0.0)
        for s in view.playable:
            i, k = s.info, H.card_key(s.info.row)
            if view.elixir - s.cost < keep.get(k, 0.0) and s.cost > worth + 0.5:
                continue                                # the next Hog would find us without an answer
            if i.troop_spell:
                for lane in towers or (0, 1):
                    inward = 1 if lane == 0 else -1
                    for dx, dy in ((0, 0), (inward * 1500, 1000)):
                        add(s, LANE_X[lane] + dx, 25500 + dy)
            elif i.spell:
                spots = []
                for r in near:
                    spots.append((view.enemy_cluster_value(r["x"], r["y"], max(i.radius, 1500), not i.ground_only),
                                  r["x"], r["y"]))
                for worth, x, y in sorted(spots, reverse=True)[:2]:
                    if worth < min(i.cost - 1.5, 3.0):
                        continue
                    if i.ground_only and y > 4000:      # it rolls: start just short of them
                        add(s, x, min(y - 1500, 15500))
                    else:
                        add(s, x, y)
                if i.ground_only:
                    for p in self.tracker.history[-2:]:         # a barrel still in the air
                        if p[1] == "GoblinBarrel" and view.tick - p[0] < 40:
                            add(s, p[2], p[3] - 2000)
                elif view.double or view.elixir >= 9.5:
                    for lane in towers:
                        add(s, LANE_X[lane], 25500)
            elif i.building and k not in SIEGE:
                # Never down early: only for what it is there to stop, or to shield an X-Bow.
                if heavy or guard:
                    for x, y in GUARD:
                        add(s, x, y)
                        add(s, W - x, y)
            else:
                if why == "threat" and not i.building:
                    for r in front:
                        add(s, r["x"], r["y"] - (500 if i.count >= 3 else 2000))
                    add(s, W / 2 + (500 if front and front[0]["x"] > W / 2 else -500), 9500)
                    if i.ranged:
                        add(s, W / 2 + (500 if front and front[0]["x"] > W / 2 else -500), 5500)
                else:
                    for x, y in SPOTS.get(k, ANY):
                        add(s, x, y)
                        add(s, W - x, y)
                if not i.building:
                    for r in guard[:1]:
                        for dx in (-2000, 2000):
                            add(s, r["x"] + dx, r["y"] + 1000)
        return out

    @staticmethod
    def _heavy(r):
        i = O.card(H.card_key(r["row"]))
        return i.wincon or i.tank

    def reserve(self, view):
        """{card: elixir that must be left after playing it unprovoked; None: any other card}.

        Their attacker (the costliest one seen that heads for buildings; before any is seen, a
        Hog) is taken to be in hand once they have played 4 cards since. When it can arrive
        follows from their elixir and from where it is in their cycle, and by then ours must pay for the answer: a building if we
        hold one, else the cheapest troop left. An X-Bow is its own answer."""
        t = self.tracker
        seen = [k for k in t.seen() if O.card(k).wincon]
        per_s = (2 if view.double else 1) / 2.8
        # Seconds until each can cross: the elixir for it, and 2.5 s for every play it is still away.
        played = [h[1] for h in t.history]
        away = [max(4 - played[::-1].index(k), 0) for k in seen] or [0]
        costs = [O.card(k).cost for k in seen] or [4.0]
        arrives = min(max(max(c - t.elixir, 0.0) / per_s, 2.5 * n) for c, n in zip(costs, away)) + 1.5
        held = {H.card_key(s.info.row): s.info for s in view.slots if s.info is not None}
        out = {}
        for k in [None, *held]:
            rest = {c: i for c, i in held.items() if c != k and not i.spell}
            walls = [i.cost for c, i in rest.items() if i.building and c not in SIEGE]
            bodies = [i.cost for c, i in rest.items() if not i.building and i.cost >= 3 and not i.ranged]
            answer = min(walls or bodies or [0.0])
            out[k] = 0.0 if k in SIEGE else max(answer - arrives * per_s, 0.0)
        return out

    # -- what would happen --------------------------------------------------------------------

    def _reason(self, view):
        """Why a card might be worth playing now: "threat", "opening", "full", or None. With none
        of them a good player keeps its elixir, and there is nothing to simulate."""
        t = self.tracker
        if any(r["y"] < NEAR and not r["building"] for r in view.enemy):
            return "threat"
        if any(p[3] < RIVER_Y and view.tick - p[0] < 60 for p in t.history[-2:]):
            return "threat"                             # a barrel in the air
        if view.elixir >= (7.0 if view.double else 8.5):
            return "full"
        held = {H.card_key(s.info.row) for s in view.playable}
        if t.elixir <= 3.0 and view.elixir >= 4.0:
            return "opening"                            # they have just spent
        if "GoblinBarrel" in held and view.elixir >= 5.0 and any(
                t.last_play(k) and t.out_of_hand(k) for k in SMALL_SPELLS):
            return "opening"                            # the answer to the Barrel is out of hand
        return None

    def decide(self, obs, mask, ctx):
        env, team = ctx._env, ctx.team
        view = B.View(obs, mask, ctx)
        wait = Play(0)
        if self.sharp:
            best = self._punish(view, env.bridge.battle, team)
            if best is not None:
                return best
        why = self._reason(view) or (None if self.patience else "full")
        if not why:
            return wait
        options = self.options(view, why)
        # A rule, not a simulation: one guessed future is too noisy to tell whether the wall is worth
        # its 5 elixir, and good players always build it. The simulation still chooses the spot.
        coming = [r for r in view.enemy if r["y"] > 9500 and r["y"] < NEAR and O.card(H.card_key(r["row"])).wincon]
        built = any(r["building"] and r["row"] not in ("KingTower", "PrincessTower") and r["y"] < 14500
                    for r in view.own)
        walls = [s.info.cost for s in view.slots if s.info.building and H.card_key(s.info.row) not in SIEGE]
        if self.rule and coming and walls and not built:
            if view.elixir >= min(walls):
                options = [o for o in options if O.card(o.card).building and o.card not in SIEGE] or options
                wait.value = -9.0
            elif view.elixir >= min(walls) - 1.0 and coming[0]["y"] > 13500:
                return wait                             # a second more and it can be paid for
        if not options:
            return wait
        self.asked += 1
        seed = int(self.rng.integers(2 ** 31))
        worlds = [self._world(env, team, [seed, g]) for g in range(self.guesses)]
        # Every option against one opponent and not as far, then the best few against all. What pays
        # late (a Goblin Barrel lands after 2 s and then needs 3 more, an Inferno Tower has to heat up) is compared only at the full
        # look, or it would never make the short list.
        slow = [o for o in options if O.card(o.card).troop_spell or o.card in SIEGE]
        walls = [o for o in options if O.card(o.card).building and o.card not in SIEGE]
        quick = [o for o in options if o not in slow and o not in walls]
        for group, look in ((quick, self.first), (slow, self.horizon), (walls, self.horizon)):
            self._value(worlds[:1], group, env, team, look)
            group.sort(key=lambda o: -o.value)
        short = quick[:self.refine] + slow[:1] + walls[:1]
        affordable = view.elixir + 0.1
        pairs = [Play(o.action, o.card, o.cost, 0, p.action) for o in slow[:1] + walls[:1] + quick[:self.refine]
                 for p in quick[:6] if p.card != o.card and o.cost + p.cost <= affordable][:self.pairs]
        later = [Play(o.action, o.card, o.cost, w) for o in short for w in self.later
                 if O.card(o.card).building or O.card(o.card).spell]
        final = [wait] + short + pairs + later
        forced, wait.value = wait.value, None
        self._value(worlds, [o for o in final if self.guesses > 1 or not (o in slow or o in walls)], env, team, self.horizon)
        if forced is not None:
            wait.value = forced
        edge = 0.0 if view.elixir >= 9.5 else self.edge / self.scfg.value_scale
        # On a tie the sooner, simpler play; nothing at all unless it beats waiting by ``edge``.
        best = max(final[1:], key=lambda o: (round(o.value, 6), -o.wait, not o.then))
        self.log.append((int(view.tick), round(view.elixir, 1), sorted(final, key=lambda o: -o.value)[:4]))
        return best if best.value > wait.value + edge else wait

    def _punish(self, view, battle, team):
        """``sharp=1``: what a human does and one simulated future never shows. A big spell on troops that
        pays with the tower damage, and an attack as soon as the other side has spent down. From the board
        and the count of their plays."""
        from crsim.rl.opponent_sharp import attacks, snipe
        held = {H.card_key(s.info.row): s for s in view.playable if s.info is not None}
        near = any(r["y"] < NEAR and not r["building"] for r in view.enemy)
        found = snipe(battle, 1 - team, list(held))
        if found and found[0] >= (0.7 if view.elixir >= 8 else 0.8) and (not near or view.elixir - held[found[1]].cost >= 3):
            x, y = (found[2], found[3]) if team == 0 else (W - found[2], TOP - found[3])
            a = int(view.place(held[found[1]], x, y))
            if a:
                return Play(a, found[1], held[found[1]].cost)
        if near or self.tracker.elixir > 3.0 or view.elixir - self.tracker.elixir < 2.0:
            return None
        attack = [k for k in held if attacks(k) and k not in SIEGE and held[k].cost <= 6]
        if not attack:
            return None
        k = min(attack, key=lambda c: held[c].cost)
        i, hp = O.card(k), [frac if alive else 9.0 for alive, frac in view.enemy_towers[:2]]
        lane = 0 if hp[0] <= hp[1] else 1
        a = int(view.place(held[k], LANE_X[lane], 25500 if i.troop_spell else RIVER_Y - 1500))
        return Play(a, k, held[k].cost) if a else None

    def _world(self, env, team, seed):
        """One guess of the hidden side, run on to each moment a play can land."""
        fork = env.bridge.fork()
        model = S.determinise(fork, team, self.tracker, _seeded_rng(seed), self.scfg, self.level)
        if self.reflex:
            model = _Both(model, Reflex(team))
        base = S.score_state(fork.battle, team)
        S._advance(fork, model, self.delay * env.frame_skip)
        moments, at = {}, 0
        for w in (0, *self.later):
            S._advance(fork, model, w - at)
            at = w
            moments[w] = (fork.snapshot_state(), copy.deepcopy(model))
        return moments, base

    def _value(self, worlds, options, env, team, horizon):
        for o in options:
            got = []
            for moments, base in worlds:
                state, model = moments[o.wait]
                fork, model = Bridge.from_state(state), copy.deepcopy(model)
                S._apply(env, fork, team, o.action)
                left = horizon - o.wait
                if o.then:
                    S._advance(fork, model, env.frame_skip)
                    S._apply(env, fork, team, o.then)
                    left -= env.frame_skip
                S._advance(fork, model, left)
                got.append(self._score(fork.battle, team, base))
            o.value = float(np.mean(got))

    def _score(self, battle, team, base):
        v = S.leaf_value(battle, team, base, self.scfg)
        if not self.siege or battle.game_over:
            return v
        # An X-Bow that stands within reach of a tower has most of its damage still to do.
        towers = [u for u in battle.units if u.side != team and u.kind == "princess" and not u.dead]
        for u in battle.units:
            if u.side == team and u.card in SIEGE and not u.dead and any(
                    math.hypot(u.entity.x - t.entity.x, u.entity.y - t.entity.y) < 12500 for t in towers):
                v = math.tanh(math.atanh(min(max(v, -0.999), 0.999))
                              + self.siege * u.hp.hit_points / u.hp.maximum / self.scfg.value_scale)
        return v


BOTS = {"hard_bait": BAIT, "hard_xbow": XBOW}


LIVE = dict(horizon=110, first=50, guesses=1, refine=1, pairs=1)       # what /play can afford


def make(name, deck=None, **settings):
    """``hard_bait`` or ``hard_xbow``; ``hard_bait:horizon=100+guesses=1`` changes settings.
    ``hard_any`` plays the ``deck`` it is given (``hard_any.AnyBot``; default settings: ``LIVE``)."""
    name, _, spec = name.partition(":")
    if name == "hard_any":
        if not deck:
            raise ValueError("hard_any needs a deck: make('hard_any', deck=...)")
        settings = {**LIVE, **settings}
    for part in filter(None, spec.split("+")):
        k, _, v = part.partition("=")
        settings[k] = v if k == "opponent" else float(v) if k in ("edge", "siege", "bonus") else int(v)
    if name == "hard_any":
        from crsim.rl.experts.hard_any import AnyBot
        return AnyBot(deck, name, **settings)
    return HardBot(BOTS[name], name, **settings)
