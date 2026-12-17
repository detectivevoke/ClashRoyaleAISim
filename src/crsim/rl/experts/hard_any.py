"""``hard_any``: the lookahead opponent (``hard.HardBot``) for every deck.

``HardBot`` was tuned on two decks. Here each card gets its place from what it is, read from the
card data (``role``), never from the deck it is in:

tank      (Golem, Giant, Lava Hound, ...) from the back when elixir allows, at the bridge when they
          have just spent; the rest of the hand then goes in behind it
runner    (Hog, Rams, Balloon, Wall Breakers, ...) at the bridge, both lanes, edge and middle
burrow    (Miner, Goblin Drill: the rules let it land anywhere) on the towers
siege     (X-Bow, Mortar) as in ``HardBot``
wall      (Cannon, Tesla, Tombstone, ...) against a building-targeter or a heavy push only
hut, pump (spawners that do not fight, Elixir Collector) behind the towers when nothing threatens
summon    (Goblin Barrel, Graveyard) on the towers
boost     (Rage, Clone) on our own troops in an attack
stop      (Freeze, Tornado) on troops at our tower, or on what stops our attack
Mirror    wherever the card it repeats would go

What a 5.5 s simulation cannot see (a Golem needs 20 s to arrive, a pump 30 s to pay) is a small
bonus in elixir (``BONUS``) on plays that fit the card's role; everything else is simulated.
Champions use their ability once enemies are near. Same public information as ``HardBot``.
"""

import math

from crsim.card_data_all import CARDS, SPELLS
from crsim.rl import bots as B
from crsim.rl import opponent as O
from crsim.rl.experts import hard as HB
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

W, TOP, LANE_X, NEAR = B.W, B.H, B.LANE_X, HB.NEAR
BACK = ((8500, 500), (3500, 1500))
# Elixir that the role's own plan is worth beyond the look.
BONUS = {"tank": 1.0, "runner": 0.6, "burrow": 0.6, "summon": 0.8, "siege": 0.5, "hut": 1.0, "pump": 2.0,
         "behind": 0.7}
_ROLES = {}


def role(key):
    """What a card is for, from its data."""
    r = _ROLES.get(key)
    if r is None:
        r = _ROLES[key] = _role(key)
    return r


def _role(key):
    i = O.card(key)
    row = CARDS.get(i.row) or {}
    if key == "Mirror":
        return "mirror"
    if i.troop_spell:
        return "summon"
    if i.spell:
        return {"Rage": "boost", "Clone": "boost", "Freeze": "stop", "Tornado": "stop"}.get(key, "spell")
    if not row.get("speed") and not row.get("spawn_pathfind_speed"):
        if row.get("spawn_area_object") and row.get("sight_range", 9999) <= 2500:
            return "burrow"                             # the Goblin Drill
        if (row.get("range") or 0) >= 7500:
            return "siege"
        if row.get("spawn_character"):
            return "wall" if i.cost <= 3 else "hut"
        return "wall" if row.get("range") else "pump"
    if row.get("spawn_pathfind_speed"):
        return "burrow"
    if i.wincon:
        slow = (row.get("speed") or 60) <= 60
        return "tank" if slow and i.hp / max(i.count, 1) >= (600 if row["speed"] < 60 else 850) else "runner" if i.cost > 2 or not slow else "troop"
    return "troop"


def unseen(key, look):
    """Elixir of a summoning spell that is still to come after ``look`` ticks (Graveyard: 9 s)."""
    ticks = ((SPELLS.get(key) or {}).get("life_duration") or 0) / 50 + 20          # 1 s to land
    return O.card(key).cost * max(1.0 - look / ticks, 0.0)


class AnyBot(HB.HardBot):
    def __init__(self, deck, name="hard_any", bonus=1.0, save=0, **settings):
        self.bonus, self.save = bonus, save
        super().__init__(deck, name, **settings)

    def reset(self, seed=None):
        super().reset(seed)
        self.abilities, self._next_ability = 0, 0

    def act(self, obs, mask, ctx):
        self._champion(ctx)
        return super().act(obs, mask, ctx)

    def _champion(self, ctx):
        """Our champion's ability, once there is something in reach worth it."""
        battle = ctx._env.bridge.battle
        if battle.tick < self._next_ability or battle.game_over:
            return
        self._next_ability = battle.tick + 10
        for u in battle.units:
            if u.side != ctx.team or u.dead or u.kind in ("king", "princess") or u.card not in CHAMPIONS:
                continue
            reach = 8000 if u.card == DOCTOR else 5500
            near = sum(B.unit_value(e.card) if e.kind not in ("king", "princess") else 3.0 for e in battle.units
                       if e.side != ctx.team and not e.dead
                       and math.hypot(e.entity.x - u.entity.x, e.entity.y - u.entity.y) < reach)
            if near >= 3.0 and battle.activate_ability(u.id):
                self.abilities += 1
                self._next_ability = battle.tick + 60

    # -- what could be played ------------------------------------------------------------------

    def reserve(self, view):
        if view.elixir >= 9.5:
            return {}                                   # full: holding back only wastes it
        keep = super().reserve(view)
        for k in keep:
            if k and role(k) == "tank":
                keep[k] = 0.0                           # it is there itself when they come
            elif k and role(k) in ("runner", "burrow", "summon"):
                keep[k] = min(keep[k], 2.5)             # an attack has to be paid for at some point
            elif k and role(k) == "troop" and O.card(k).cost >= 5:
                keep[k] = min(keep[k], 1.0)             # stands in their way itself (Cannon Cart, P.E.K.K.A)
        return keep

    def _reason(self, view):
        why = super()._reason(view)
        if why:
            return why
        if view.elixir >= 4 and any(r["y"] > 7000 and self._leads(r) for r in view.own):
            return "push"
        if view.elixir >= 7 and any(role(H.card_key(s.info.row)) in ("runner", "burrow", "summon", "siege", "pump", "hut")
                                    for s in view.playable):
            return "ready"
        if view.overtime and any(s.info.damage_spell and s.cost >= 4 for s in view.playable):
            return "ready"
        return None

    @staticmethod
    def _leads(r):
        return not r["building"] and (r["wincon"] or r["hp"] >= 1200)

    def options(self, view, why="full"):
        out, taken = [], set()
        keep = self.reserve(view)

        def add(slot, x, y, key, fit=0.0):
            a = int(view.place(slot, min(max(x, 500), W - 500), min(max(y, 500), TOP - 500)))
            if a and a not in taken:
                taken.add(a)
                p = HB.Play(a, key, slot.cost)
                self._fit[a] = fit
                out.append(p)
        # save=1 (off: 45 paired games, no more walls built and no better):
        # With a wall in hand, what is missing from its price counts too: their attacker comes
        # right after the small troops that such a card would be spent on.
        self._saving = bool(self.save) and any(s.info is not None and role(H.card_key(s.info.row)) == "wall" for s in view.slots)
        near = sorted((r for r in view.enemy if r["row"] not in ("KingTower", "PrincessTower")), key=lambda r: r["y"])
        front = [r for r in near if not r["building"] and r["y"] < NEAR][:2]
        heavy = [r for r in near if not r["building"] and r["y"] < NEAR and self._heavy(r)]
        own = [r for r in view.own if r["row"] not in ("KingTower", "PrincessTower")]
        guard = [r for r in own if r["building"] and r["y"] > 11000]
        leads = sorted((r for r in own if self._leads(r) and r["y"] > 3000), key=lambda r: -r["y"])[:1]
        worth = 99.0 if heavy else max((view.enemy_cluster_value(r["x"], r["y"], 3000, True) for r in front), default=0.0)
        pushing = bool(leads) and leads[0]["y"] > 15000
        late = view.overtime and not front                 # the tower with the least health loses the game
        lanes = [k for k in (0, 1) if view.enemy_towers[k][0]] or [0, 1]
        cheap = self.tracker.elixir <= 3.5              # they cannot answer much now
        rich = view.elixir >= (7.0 if view.double else 8.0)
        for s in view.playable:
            key = H.card_key(s.info.row)
            is_, i = role(key), s.info
            if is_ == "mirror":
                key = self._mirrors(view)
                if key is None:
                    continue
                is_, i = role(key), O.card(key)
            # An attack under way is not left half done, and a spell may be cast at its price.
            price = worth
            if pushing and is_ in ("summon", "burrow", "runner", "boost", "stop"):
                price = 99.0
            elif is_ == "spell":
                price = max([worth] + [view.enemy_cluster_value(r["x"], r["y"], max(i.radius, 1500), not i.ground_only)
                                       for r in near])
                if late and s.cost >= 4:
                    price = 99.0
            short = keep.get(H.card_key(s.info.row), 0.0) - (view.elixir - s.cost)
            if short > 0 and s.cost + (short if self._saving else 0.0) > price + 0.5:
                continue
            plan = BONUS.get(is_, 0.0) if cheap or rich or pushing else 0.0
            if pushing and is_ == "summon":
                plan *= 2.0                             # skeletons or goblins while the tower shoots the tank
            if is_ == "summon":
                deep = 1500 if key == "Graveyard" else 0
                plan += unseen(key, self.horizon)
                for k in lanes:
                    inward = 1 if k == 0 else -1
                    add(s, LANE_X[k], 25500 + deep, key, plan)
                    add(s, LANE_X[k] + inward * 1500, 26500, key, plan)
            elif is_ == "burrow":
                for k in lanes:
                    inward = 1 if k == 0 else -1
                    add(s, LANE_X[k] + inward * 2000, 25500, key, plan)
                    add(s, LANE_X[k] - inward * 1500, 24000, key, plan)
                for r in front[:1]:
                    add(s, r["x"], r["y"] - 1500, key)
            elif is_ == "boost":
                for r in sorted((r for r in own if not r["building"] and r["y"] > 17000), key=lambda r: -r["value"])[:2]:
                    add(s, r["x"], r["y"] + 1000, key)
            elif is_ == "stop":
                for r in front[:2]:
                    if view.enemy_cluster_value(r["x"], r["y"], i.radius, True) >= 3.0 and r["y"] < 12000:
                        add(s, r["x"], r["y"], key)
                        if key == "Tornado":
                            add(s, W / 2 + (2000 if r["x"] > W / 2 else -2000), max(r["y"] - 2500, 4500), key)
                for r in [r for r in own if not r["building"] and r["y"] > 21000][:1]:
                    add(s, r["x"], min(r["y"] + 1500, 26500), key)      # the tower and what defends it
            elif is_ == "spell":
                self._spells(view, s, i, key, near, lanes, late, add)
            elif is_ == "wall":
                if heavy or guard:
                    for x, y in HB.GUARD:
                        add(s, x, y, key)
                        add(s, W - x, y, key)
            elif is_ in ("hut", "pump"):
                if why != "threat" or heavy:
                    for x, y in ((8500, 8500), (3500, 10500)) if is_ == "hut" else ((8500, 500), (3500, 3500)):
                        add(s, x, y, key, BONUS[is_] if why != "threat" else 0.0)
                        add(s, W - x, y, key, BONUS[is_] if why != "threat" else 0.0)
            elif is_ == "siege":
                for x, y in HB.SPOTS["Xbow"]:
                    add(s, x, y, key, plan if y > 12000 else 0.0)
                    add(s, W - x, y, key, plan if y > 12000 else 0.0)
            else:
                self._troop(view, s, i, key, is_, why, front, guard, leads, plan, cheap, rich, add)
        return out

    def options_for(self, obs, ctx):
        """``options`` of an observation, for tests and tools."""
        self._fit = {}
        return self.options(B.View(obs, obs["action_mask"], ctx))

    def _troop(self, view, s, i, key, is_, why, front, guard, leads, plan, cheap, rich, add):
        if why == "threat" and is_ == "troop":
            side = 500 if front and front[0]["x"] > W / 2 else -500
            for r in front:
                if i.hits_air or not r["air"]:
                    add(s, r["x"], r["y"] - (500 if i.count >= 3 else 2000), key)
            add(s, W / 2 + side, 9500, key)
            if i.ranged:
                add(s, W / 2 + side, 5500, key)
        elif is_ == "tank":
            if rich:
                for x, y in BACK:
                    add(s, x, y, key, plan)
                    add(s, W - x, y, key, plan)
            if cheap or view.elixir >= i.cost + 2 or i.ranged:          # ranged: the Royal Giant
                for x in LANE_X:
                    add(s, x, 14500, key, plan)
        elif is_ == "runner":
            for x in (*LANE_X, 1500, W - 1500):
                add(s, x, 14500, key, plan)
        else:
            for x, y in HB.SPOTS.get(key, HB.ANY):
                add(s, x, y, key)
                add(s, W - x, y, key)
        for r in leads:                                                 # in behind what leads the attack
            if is_ == "troop":
                add(s, r["x"], min(r["y"] - (3000 if i.ranged else 1500), 15500), key,
                    BONUS["behind"] if why != "threat" else 0.0)
        for r in guard[:1]:
            if is_ == "troop":
                for dx in (-2000, 2000):
                    add(s, r["x"] + dx, r["y"] + 1000, key)

    def _spells(self, view, s, i, key, near, lanes, late, add):
        spots = sorted(((view.enemy_cluster_value(r["x"], r["y"], max(i.radius, 1500), not i.ground_only), r["x"], r["y"])
                        for r in near if not (i.ground_only and r["air"])), reverse=True)[:2]
        rolls = key in ("Log", "BarbLog")
        for worth, x, y in spots:
            if worth >= min(s.cost - 1.5, 3.0):
                add(s, x, min(y - 1500, 15500) if rolls and y > 4000 else y, key)
        if rolls:
            for p in self.tracker.history[-2:]:
                if p[1] == "GoblinBarrel" and view.tick - p[0] < 40:
                    add(s, p[2], p[3] - 2000, key)
        else:
            for k in lanes:
                if late or view.double or view.elixir >= 9.5 or view.enemy_towers[k][1] < 0.25:
                    add(s, LANE_X[k], 25500, key, 0.6 * s.cost if late and s.cost >= 4 and k == view.weak_lane() else 0.0)

    def _mirrors(self, view):
        battle, team = view.ctx._env.bridge.battle, view.ctx.team
        last = next((p for p in reversed(battle.plays) if p[1] == team), None)
        return None if last is None or H.card_key(last[2]) == "Mirror" else H.card_key(last[2])

    # -- the choice -----------------------------------------------------------------------------

    def _value(self, worlds, options, env, team, horizon):
        super()._value(worlds, options, env, team, horizon)
        for o in options:
            fit = self._fit.get(o.action, 0.0) * self.bonus
            if fit:
                v = math.atanh(min(max(o.value, -0.999), 0.999))
                o.value = math.tanh(v + fit / self.scfg.value_scale)

    def decide(self, obs, mask, ctx):
        env, team = ctx._env, ctx.team
        view = B.View(obs, mask, ctx)
        wait = HB.Play(0)
        self._fit = {}
        why = self._reason(view) or (None if self.patience else "full")
        if not why:
            return wait
        options = self.options(view, why)
        coming = [r for r in view.enemy if 9500 < r["y"] < NEAR and not r["building"] and r["wincon"]
                  and O.card(H.card_key(r["row"])).cost > 2]
        built = any(r["building"] and r["row"] not in ("KingTower", "PrincessTower") and r["y"] < 14500 for r in view.own)
        walls = [s.info.cost for s in view.slots if role(H.card_key(s.info.row)) == "wall"]
        sure = False
        if self.rule and coming and walls and not built:
            mine = [o for o in options if role(o.card) == "wall"]
            if view.elixir >= min(walls) and mine:
                options, sure = mine, True
            elif min(walls) - 1.0 <= view.elixir < min(walls) and coming[0]["y"] > 13500:
                return wait
        if not options:
            return wait
        self.asked += 1
        seed = int(self.rng.integers(2 ** 31))
        worlds = [self._world(env, team, [seed, g]) for g in range(self.guesses)]
        attack = [o for o in options if role(o.card) in ("summon", "siege", "burrow", "runner", "tank", "hut", "pump")]
        walls = [o for o in options if role(o.card) == "wall"]
        # A spell that costs 3 or more works over seconds (Poison, Earthquake) or lands late (Rocket).
        cast = [o for o in options if o.cost >= 3 and role(o.card) in ("spell", "stop", "boost")]
        quick = [o for o in options if o not in attack and o not in walls and o not in cast]
        for group, look in ((quick, self.first), (attack, self.horizon), (walls, self.horizon), (cast, self.horizon)):
            self._value(worlds[:1], group, env, team, look)
            group.sort(key=lambda o: -o.value)
        short = quick[:self.refine] + attack[:1] + walls[:1] + cast[:1]
        keep = self.reserve(view)
        pairs = [HB.Play(o.action, o.card, o.cost, 0, p.action) for o in attack[:1] + walls[:1] + quick[:self.refine]
                 for p in quick[:6] + cast[:1] if p.card != o.card and o.cost + p.cost <= view.elixir + 0.1 and (
                     role(o.card) == "wall" or any(self._heavy(r) and r["y"] < NEAR and not r["building"] for r in view.enemy)
                     or not self._saving or view.elixir - o.cost - p.cost >= keep.get(o.card, 0.0))][:self.pairs]
        later = [HB.Play(o.action, o.card, o.cost, w) for o in short for w in self.later
                 if role(o.card) in ("wall", "summon", "spell", "stop")]
        final = [wait] + short + pairs + later
        done = attack + walls + cast
        self._value(worlds, [o for o in final if self.guesses > 1 or o not in done], env, team, self.horizon)
        edge = 0.0 if view.elixir >= 9.5 else self.edge / self.scfg.value_scale
        best = max(final[1:], key=lambda o: (round(o.value, 6), -o.wait, not o.then))
        self.log.append((int(view.tick), round(view.elixir, 1), sorted(final, key=lambda o: -o.value)[:4]))
        return best if sure or best.value > wait.value + edge else wait


CHAMPIONS = frozenset(("ArcherQueen", "GoldenKnight", "SkeletonKing", "MightyMiner", "Monk", "LittlePrince",
                       "Goblinstein_doctor", "BossBandit"))
DOCTOR = "Goblinstein_doctor"                           # owns the ability and walks behind the monster
