"""Rule-based opponents for evaluation and the training pool.

A ladder of scripted players, each an ``env.Policy`` that acts through the very
interface the learner uses: it reads the env's dict observation from its own
side, the strict action mask (so the 4.5 s start lock, elixir and deploy
legality are the env's own gates) and ``PolicyContext`` (tile geometry and
which hand slots are spells), and returns one ``Discrete`` action. A bot never
reads the engine: what it knows is what a real player sees on screen (units,
their card, side, position, health bar, air/building; tower health; its own
hand, next card and HUD elixir) plus public card stats from the shipped tables
(``card_data_all``). The opponent's elixir and hand stay hidden; ``mixed``
estimates the elixir by counting the opponent's visible plays, as players do.

The ladder, roughly from weakest to strongest:

- ``defender``  answers whatever crosses the bridge with the right kind of
  card (air vs ground, splash/spell vs swarm, high DPS/swarm vs tank, a
  building pull against building-targeters) and otherwise only spends elixir
  that would leak at 10.
- ``beatdown``  saves elixir, puts its tank down at the back and adds support
  behind it as it reaches the bridge; in double elixir it pushes earlier.
- ``chip``      a cycle deck pilot: its win condition at the bridge whenever it
  holds it, cheap cards to cycle back to it, spells for value or to finish a
  tower.
- ``mixed``     elixir-trade heuristics: positive-trade defence, value spells,
  punishes when the opponent's (estimated) elixir is low, counter-pushes with
  surviving defenders, pushes on an elixir lead.

Every bot works with any deck: card roles (tank, win condition, splash, swarm,
anti-air, building, spell) are derived from the card's stats, and each rule
falls back (no tank -> the sturdiest troop, no win condition -> the fastest
troop, no building -> a troop pull) so no deck leaves a bot without a plan.

``make_bot(name)`` builds one by name (``BOT_NAMES``); ``BotMix`` draws one
bot per episode from a list, for the PPO opponent pool (``--opponents bots:2``).
"""

import numpy as np

from crsim import env as _env
from crsim.card_data_all import CARDS as _CARDS
from crsim.card_data_all import PROJECTILES as _PROJECTILES
from crsim.card_data_all import SPAWN_ALL as _SPAWN_ALL
from crsim.card_data_all import SPELLS as _SPELLS
from crsim.card_data_all import cost as _card_cost
from crsim.seeding import rng as _seeded_rng

W, H = _env.ARENA_WIDTH, _env.ARENA_HEIGHT      # 18000 x 32000, own side at y < 16000
RIVER_Y = H // 2
LANE_X = (3500, 14500)                           # left / right bridge and princess tower x
BRIDGE_Y = 14500                                 # the own-side tile row in front of the river
THREAT_Y = RIVER_Y + 500                         # an enemy troop past this has crossed
TICKS_PER_S = _env.TICKS_PER_SECOND
DOUBLE_ELIXIR_TICK = 120 * TICKS_PER_S           # the last minute of regulation
SLOTS = _env.SLOTS

# Public card facts the stat rows do not carry as one flag.
_GROUND_ONLY_SPELLS = frozenset(("Log", "LogProjectileRolling", "BarbLog", "BarbLogProjectileRolling",
                                 "Earthquake"))
_UTILITY_SPELLS = frozenset(("Rage", "Heal", "Clone", "GlobalClone", "Freeze", "Tornado", "Mirror",
                             "WarmSpell", "HealSpirit"))
_TROOP_SPELLS = frozenset(("GoblinBarrel", "GoblinBarrelSpell", "Graveyard"))
# Splash attackers whose splash is on the projectile, not the character row.
_SPLASH_ROWS = frozenset(("Wizard", "BabyDragon", "Bomber", "Witch", "AxeMan", "Bowler", "ElectroDragon",
                          "Firecracker", "Princess", "DarkPrince", "MegaKnight", "IceWizard",
                          "ElectroWizard", "Valkyrie", "Hunter", "Mortar", "BombTower", "Phoenix",
                          "SkeletonDragon", "GoblinDemolisher", "FireSpirits", "IceSpirits",
                          "ElectroSpirit", "Fisherman", "Lumberjack", "RageBarbarian"))


# -- card knowledge (public stats only) -------------------------------------------

class CardInfo:
    """What a player knows about a card from its stats."""

    __slots__ = ("row", "cost", "spell", "air", "hits_air", "building", "wincon", "hp", "count",
                 "splash", "ranged", "speed", "dps", "radius", "damage_spell", "ground_only",
                 "troop_spell", "tank")

    def __init__(self, row, cost, spell):
        self.row = row
        self.cost = float(cost)
        self.spell = bool(spell)
        stats = _CARDS.get(row) or {}
        self.count = _count_for(row, cost)
        self.troop_spell = row in _TROOP_SPELLS
        if self.spell:
            s = _SPELLS.get(row) or _PROJECTILES.get(row) or {}
            p = _PROJECTILES.get(s.get("projectile") or "") or {}
            self.radius = float(s.get("radius") or p.get("radius") or 2500)
            self.ground_only = row in _GROUND_ONLY_SPELLS or s.get("hits_air") is False
            self.hits_air = not self.ground_only
            self.damage_spell = row not in _UTILITY_SPELLS and not self.troop_spell
            self.air = self.building = self.wincon = self.splash = self.ranged = self.tank = False
            self.hp = 0.0
            self.speed = 0.0
            self.dps = 0.0
            return
        self.radius = 0.0
        self.damage_spell = self.ground_only = False
        self.air = bool(stats.get("flying_height", 0))
        self.hits_air = bool(stats.get("attacks_air", False))
        self.speed = float(stats.get("speed", 0) or 0)
        self.building = self.speed == 0 and bool(stats)
        self.wincon = bool(stats.get("target_only_buildings", False)) and not self.building
        self.hp = float(stats.get("hitpoints", 0) or 0) * self.count
        self.splash = bool(stats.get("area_damage_radius", 0)) or row in _SPLASH_ROWS
        self.ranged = float(stats.get("range", 0) or 0) >= 3000
        hit = float(stats.get("hit_speed", 0) or 0)
        dmg = float(stats.get("damage", 0) or 0)
        self.dps = (dmg / hit * 1000.0 * self.count) if hit > 0 else 0.0
        self.tank = (not self.building) and self.hp >= 1200

    def __repr__(self):
        return "CardInfo(%s, %g)" % (self.row, self.cost)


def _count_for(row, cost):
    """Units a card of this summon row and cost deploys (Minions 3, Horde 6)."""
    best = None
    for card, spec in _SPAWN_ALL.items():
        n = sum(c for r, c, _ in spec["children"] if r == row)
        if n and int(round(_card_cost(card))) == int(round(cost)):
            best = n if best is None else min(best, n)
    return best or 1


_INFO_CACHE = {}


def card_info(row, cost, spell):
    key = (row, round(float(cost), 1), bool(spell))
    info = _INFO_CACHE.get(key)
    if info is None:
        info = _INFO_CACHE[key] = CardInfo(row, cost, spell)
    return info


_UNIT_VALUE = {}


def unit_value(row):
    """Elixir a single visible unit of ``row`` stands for (a Minion is 1)."""
    v = _UNIT_VALUE.get(row)
    if v is None:
        counts = [sum(c for r, c, _ in spec["children"] if r == row) / max(_card_cost(card), 1)
                  for card, spec in _SPAWN_ALL.items()
                  if any(r == row for r, _, _ in spec["children"])]
        if counts:
            v = 1.0 / max(counts)          # units per elixir -> elixir per unit, cheapest card
        else:
            c = _card_cost(row)
            v = float(c) if c and c < 20 else 3.0
        v = _UNIT_VALUE[row] = float(min(max(v, 0.2), 8.0))
    return v


_ROW_STATS = {}


def _row_stats(row):
    s = _ROW_STATS.get(row)
    if s is None:
        stats = _CARDS.get(row) or {}
        s = _ROW_STATS[row] = (bool(stats.get("target_only_buildings", False)),
                               bool(stats.get("attacks_air", False)))
    return s


# -- one decision's view of the board -------------------------------------------------

class Slot:
    __slots__ = ("index", "info", "cost", "playable")

    def __init__(self, index, info, cost, playable):
        self.index, self.info, self.cost, self.playable = index, info, cost, playable


class Group:
    """Enemy units across the river in one lane."""

    def __init__(self, lane, rows):
        self.lane = lane
        self.rows = rows
        xs = np.array([r["x"] for r in rows])
        ys = np.array([r["y"] for r in rows])
        self.x, self.y = float(xs.mean()), float(ys.mean())
        lead = min(rows, key=lambda r: r["y"])
        self.front_x, self.front_y = lead["x"], lead["y"]
        self.value = sum(r["value"] for r in rows)
        self.n = len(rows)
        self.n_air = sum(1 for r in rows if r["air"])
        self.all_air = self.n_air == self.n
        self.any_air = self.n_air > 0
        self.hp = sum(r["hp"] for r in rows)
        self.max_hp = max(r["hp"] for r in rows)
        self.swarm = self.n >= 3 and self.hp / self.n < 400
        self.tank = self.max_hp >= 2500
        self.wincon = any(r["wincon"] for r in rows)


class View:
    """The observation parsed into the facts the rules read."""

    def __init__(self, obs, mask, ctx):
        self.obs, self.mask, self.ctx = obs, mask, ctx
        sc = obs["scalars"]
        self.elixir = round(float(sc[0]) * 10.0, 4)
        self.tick = float(sc[2]) * _env.REGULATION_TICKS
        self.overtime = bool(sc[3] > 0)
        self.double = self.overtime or self.tick >= DOUBLE_ELIXIR_TICK
        n = ctx.n_tiles
        costs = obs["hand_info"][:, 0] * 10.0
        self.slots = []
        for s in range(SLOTS):
            cid = int(obs["hand"][s])
            if cid == 0 or obs["hand_info"][s, 2] > 0:
                continue
            row = _env.CARD_VOCAB[cid]
            playable = bool(mask[1 + s * n:1 + (s + 1) * n].any())
            info = card_info(row, round(float(costs[s]), 1), ctx.is_spell_slot(s))
            self.slots.append(Slot(s, info, float(costs[s]), playable))
        self.playable = [s for s in self.slots if s.playable]
        units = obs["units"]
        present = np.flatnonzero(units[:, 0] > 0)
        self.own, self.enemy = [], []
        for i in present:
            u = units[i]
            row = _env.CARD_VOCAB[int(obs["unit_cards"][i])]
            wincon, hits_air = _row_stats(row)
            rec = {"row": row, "x": float(u[2]) * W, "y": float(u[3]) * H,
                   "hp": float(u[5]) * _env.HP_SCALE, "frac": float(u[4]), "air": u[6] > 0,
                   "building": u[7] > 0, "deploying": u[8] > 0, "value": unit_value(row),
                   "wincon": wincon, "hits_air": hits_air}
            (self.enemy if u[1] > 0 else self.own).append(rec)
        t = obs["towers"]
        # rows: own left/right/king, enemy left/right/king; columns alive, fraction, hp
        self.own_towers = [(bool(t[k, 0]), float(t[k, 1])) for k in range(3)]
        self.enemy_towers = [(bool(t[k, 0]), float(t[k, 1])) for k in range(3, 6)]

    # -- board facts ------------------------------------------------------------

    def threat_groups(self):
        """Enemy troops on our side of the river, grouped by lane, most urgent first."""
        lanes = ([], [])
        for r in self.enemy:
            if r["building"] or r["y"] > THREAT_Y:
                continue
            lanes[0 if r["x"] < W / 2 else 1].append(r)
        groups = [Group(lane, rows) for lane, rows in enumerate(lanes) if rows]
        return sorted(groups, key=lambda g: g.front_y)

    def defence_value(self, group):
        """Elixir of our troops placed to meet ``group`` (its lane, our half)."""
        total = 0.0
        for r in self.own:
            if r["y"] > RIVER_Y + 3000 or abs(r["x"] - group.x) > 7000:
                continue
            if group.all_air and not r["hits_air"]:
                continue
            total += r["value"] * (0.6 if r["building"] else 1.0) * max(r["frac"], 0.25)
        return total

    def weak_lane(self):
        """The lane of the enemy princess tower with less health (0 left, 1 right)."""
        (la, lf), (ra, rf) = self.enemy_towers[0], self.enemy_towers[1]
        lf = lf if la else 0.0
        rf = rf if ra else 0.0
        return 0 if lf <= rf else 1

    def enemy_cluster_value(self, x, y, radius, air_ok=True):
        v = 0.0
        for r in self.enemy:
            if r["building"] and r["row"] in ("KingTower", "PrincessTower"):
                continue
            if not air_ok and r["air"]:
                continue
            if (r["x"] - x) ** 2 + (r["y"] - y) ** 2 <= radius * radius:
                v += r["value"] * max(r["frac"], 0.3)
        return v

    def best_spell_target(self, info):
        """(value, x, y) of the densest enemy spot for a damage spell."""
        best = (0.0, 0.0, 0.0)
        r = max(info.radius, 1500.0)
        for u in self.enemy:
            if info.ground_only and u["air"]:
                continue
            v = self.enemy_cluster_value(u["x"], u["y"], r, air_ok=not info.ground_only)
            if v > best[0]:
                best = (v, u["x"], u["y"])
        return best

    # -- actions ------------------------------------------------------------------

    def place(self, slot, x, y):
        """The legal action of ``slot`` nearest to (x, y) in our coordinates (0: none)."""
        ctx = self.ctx
        idx = slot.index if isinstance(slot, Slot) else int(slot)
        block = self.mask[1 + idx * ctx.n_tiles:1 + (idx + 1) * ctx.n_tiles]
        legal = np.flatnonzero(block)
        if legal.size == 0:
            return 0
        d = (ctx.tile_x[legal] - x) ** 2 + (ctx.tile_y[legal] - y) ** 2
        return int(1 + idx * ctx.n_tiles + legal[int(np.argmin(d))])


# -- shared rules ------------------------------------------------------------------

def counter_score(info, g, view, frugal=1.0):
    """How good ``info`` is as an answer to group ``g`` (higher is better, None: useless)."""
    if info.spell:
        if not info.damage_spell or (info.ground_only and g.all_air):
            return None
        hit = view.enemy_cluster_value(g.x, g.y, max(info.radius, 1500.0), air_ok=not info.ground_only)
        if hit < info.cost - 0.5 and not (g.swarm and hit >= info.cost - 1.5):
            return None
        return (hit - info.cost) + (2.0 if g.swarm else 0.0) - (1.0 if g.tank else 0.0)
    if g.all_air and not info.hits_air:
        return None
    score = 0.0
    if g.any_air and not info.hits_air:
        score -= 3.0
    if g.swarm:
        score += 3.0 if info.splash else (-2.0 if info.count == 1 and info.hp < 1000 else 0.0)
    if g.tank:
        if info.building or info.dps >= 200 or info.count >= 3:
            score += 3.0
        if info.splash and info.count == 1 and info.dps < 150:
            score -= 1.0
    if g.wincon and info.building:
        score += 3.0
    if info.wincon:
        score -= 4.0          # a win condition is not a defender
    elif info.tank:
        score -= 1.5
    over = max(0.0, info.cost - g.value)
    score -= frugal * 0.8 * over + 0.1 * info.cost
    return score


def counter_spot(info, g):
    """Where to drop ``info`` against group ``g`` (our coordinates)."""
    lane_x = LANE_X[g.lane]
    inward = 1.0 if g.lane == 0 else -1.0
    if info.spell:
        return g.x, g.y - 800.0
    if info.building:
        # Centre pull: in front of the king tower, on the threatened lane's side.
        return W / 2 - inward * 1500.0, 9500.0
    if info.ranged or g.all_air:
        # Behind the tower so it shoots over it.
        return lane_x + inward * 2500.0, 4500.0
    if g.wincon and not g.tank:
        # No building to pull with: a troop on the building-targeter's path to the
        # tower (it ignores troops, so the troop hits it while it walks).
        return g.front_x + inward * 1000.0, max(g.front_y - 3000.0, 3000.0)
    if info.count >= 3 and g.tank:
        return g.front_x, max(g.front_y - 1200.0, 2500.0)
    return g.front_x, max(g.front_y - 2500.0, 2500.0)


def defend(view, frugal=1.0, keep=0.0, urgency_y=None, skip_wincon=True):
    """The best answer to the most urgent unanswered threat (0: none needed/possible)."""
    for g in view.threat_groups():
        if urgency_y is not None and g.front_y > urgency_y and not g.wincon:
            continue
        # A slow lone tank is better met close to our tower.
        if g.tank and not g.wincon and g.n == 1 and g.front_y > 12000:
            continue
        have = view.defence_value(g)
        if have >= 0.9 * g.value:
            continue
        best, best_s = None, None
        for s in view.playable:
            if view.elixir - s.cost < keep and g.front_y > 9000:
                continue
            if skip_wincon and s.info.wincon and len(view.playable) > 1:
                continue
            sc = counter_score(s.info, g, view, frugal)
            if sc is not None and (best_s is None or sc > best_s):
                best, best_s = s, sc
        if best is not None:
            x, y = counter_spot(best.info, g)
            a = view.place(best, x, y)
            if a:
                return a
    return 0


def value_spell(view, margin=1.0):
    """A damage spell on the densest enemy spot worth ``cost + margin`` (0: none)."""
    best, best_gain = 0, 0.0
    for s in view.playable:
        if not (s.info.spell and s.info.damage_spell):
            continue
        v, x, y = view.best_spell_target(s.info)
        gain = v - s.cost
        if gain >= margin and gain > best_gain:
            a = view.place(s, x, y)
            if a:
                best, best_gain = a, gain
    return best


def finish_tower(view):
    """A damage spell on an enemy princess tower low enough to be worth it (0: none)."""
    for k, x in ((0, LANE_X[0]), (1, LANE_X[1])):
        alive, frac = view.enemy_towers[k]
        if not alive:
            continue
        for s in view.playable:
            if s.info.spell and s.info.damage_spell and not s.info.ground_only:
                if frac <= (0.22 if s.cost >= 4 else 0.08):
                    a = view.place(s, x, H - 6500)
                    if a:
                        return a
    return 0


def pick(view, pred, key):
    cands = [s for s in view.playable if pred(s.info)]
    return min(cands, key=key) if cands else None


def win_condition(view, slots=None):
    """The deck's attacker in hand: a building-targeter, else the fastest sturdy troop."""
    slots = view.playable if slots is None else slots
    w = [s for s in slots if s.info.wincon or s.info.troop_spell]
    if w:
        return max(w, key=lambda s: (s.info.hp, -s.cost))
    t = [s for s in slots if not s.info.spell and not s.info.building and s.info.speed >= 90
         and s.info.hp >= 400]
    if t:
        return max(t, key=lambda s: (s.info.speed, s.info.hp))
    return None


def attack_spot(view, slot, lane):
    """Bridge play for a troop; a troop-spell (Goblin Barrel) goes on the tower."""
    if slot.info.troop_spell:
        return LANE_X[lane], H - 6500
    return LANE_X[lane], BRIDGE_Y


def leak_guard(view, lane=None):
    """At full elixir, spend it rather than waste it (0: not full or nothing legal)."""
    if view.elixir < 10 or not view.playable:
        return 0
    lane = view.weak_lane() if lane is None else lane
    w = win_condition(view)
    if w is not None:
        x, y = attack_spot(view, w, lane)
        return view.place(w, x, y)
    troops = [s for s in view.playable if not s.info.spell]
    if troops:
        s = max(troops, key=lambda s: (s.info.hp, -s.cost))
        if s.info.building:
            return view.place(s, W / 2, 8500)
        return view.place(s, LANE_X[lane], 1500)
    s = min(view.playable, key=lambda s: s.cost)
    if s.info.damage_spell:
        return view.place(s, LANE_X[lane], H - 6500)
    return 0


# -- the bots ------------------------------------------------------------------------

class RuleBot(_env.Policy):
    """Base: parses the view, guarantees a masked-legal action."""

    name = "rule"

    def __init__(self):
        self.rng = _seeded_rng(0)

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)
        self._reset_state()

    def _reset_state(self):
        pass

    def act(self, obs, mask, ctx):
        if not mask[1:].any():
            self._observe_only(obs, ctx)
            return 0
        view = View(obs, mask, ctx)
        action = int(self.decide(view) or 0)
        if action and not mask[action]:      # never happens; kept as a hard guarantee
            action = 0
        return action

    def _observe_only(self, obs, ctx):
        pass

    def decide(self, view):
        raise NotImplementedError


class DefenderBot(RuleBot):
    """Reactive: answers what crosses the bridge; spends only to avoid leaking."""

    name = "defender"

    def decide(self, view):
        return defend(view, frugal=1.0) or value_spell(view, margin=2.0) or leak_guard(view)


class BeatdownBot(RuleBot):
    """Tank at the back at full elixir, support behind it at the bridge, earlier in 2x."""

    name = "beatdown"

    def _reset_state(self):
        self.lane = None

    def _tank(self, view, slots=None):
        slots = view.playable if slots is None else slots
        t = [s for s in slots if not s.info.spell and not s.info.building and s.info.hp >= 1200]
        if t:
            return max(t, key=lambda s: s.info.hp)
        t = [s for s in slots if not s.info.spell and not s.info.building]
        if t:
            best = max(t, key=lambda s: s.info.hp)
            return best if best.info.hp >= 600 or best.info.wincon else None
        return None

    def decide(self, view):
        # 1. Defend what is already at our towers (cheaply; the push is the plan).
        a = defend(view, frugal=1.3, urgency_y=11000 if not view.double else None)
        if a:
            return a
        own_tank = [r for r in view.own if not r["building"] and r["hp"] >= 2500 and r["y"] < H - 4000]
        if own_tank:
            tank = max(own_tank, key=lambda r: r["y"])
            if 8000 <= tank["y"] <= RIVER_Y + 2500:
                near = [r for r in view.own if r is not tank and not r["building"]
                        and abs(r["x"] - tank["x"]) < 4000 and abs(r["y"] - tank["y"]) < 5000]
                if len(near) < 2:
                    sup = pick(view, lambda i: not i.spell and not i.building and not i.tank
                               and not i.wincon,
                               key=lambda s: (-(s.info.splash or s.info.ranged or s.info.hits_air),
                                              -s.cost))
                    if sup is not None and view.elixir >= sup.cost:
                        a = view.place(sup, tank["x"], max(tank["y"] - 3000, 1500))
                        if a:
                            return a
            if tank["y"] > RIVER_Y:
                # Clear the tank's path with a spell on the defenders it meets.
                for s in view.playable:
                    if s.info.spell and s.info.damage_spell:
                        v = view.enemy_cluster_value(tank["x"], tank["y"] + 2000, s.info.radius,
                                                     air_ok=not s.info.ground_only)
                        if v >= s.cost:
                            a = view.place(s, tank["x"], tank["y"] + 2000)
                            if a:
                                return a
            return value_spell(view, margin=2.0) or leak_guard(view)
        tank = self._tank(view)
        start = 10.0 if not view.double else (tank.cost + 2.0 if tank is not None else 7.0)
        if tank is not None and view.elixir >= min(start, 10.0):
            lane = view.weak_lane()
            y = 1500 if tank.info.speed <= 60 else 4000
            a = view.place(tank, LANE_X[lane], y)
            if a:
                return a
        return value_spell(view, margin=2.0) or leak_guard(view)


class ChipBot(RuleBot):
    """Cycle: win condition at the bridge whenever held, cheap cycling, spells for value."""

    name = "chip"

    def decide(self, view):
        a = defend(view, frugal=1.6)
        if a:
            return a
        a = finish_tower(view)
        if a:
            return a
        threats = [g for g in view.threat_groups() if view.defence_value(g) < 0.9 * g.value]
        w = win_condition(view)
        if w is not None and not threats and view.elixir >= w.cost + (0 if view.double else 1):
            x, y = attack_spot(view, w, view.weak_lane())
            a = view.place(w, x, y)
            if a:
                return a
        a = value_spell(view, margin=1.0)
        if a:
            return a
        if w is None and not threats and view.elixir >= 7:
            # Cycle the cheapest non-spell card back toward the win condition.
            c = pick(view, lambda i: not i.spell and not i.wincon, key=lambda s: (s.cost, s.index))
            if c is not None:
                if c.info.building:
                    return view.place(c, W / 2, 8500)
                return view.place(c, LANE_X[1 - view.weak_lane()], 1500)
        if view.overtime and view.elixir >= 9:
            for s in view.playable:
                if s.info.spell and s.info.damage_spell and not s.info.ground_only:
                    a = view.place(s, LANE_X[view.weak_lane()], H - 6500)
                    if a:
                        return a
        return leak_guard(view)


class MixedBot(RuleBot):
    """Elixir-trade heuristics with an estimate of the opponent's (hidden) elixir."""

    name = "mixed"

    def _reset_state(self):
        self.opp_elixir = 5.0
        self.prev_tick = None
        self.prev_deploying = {}
        self.last_enemy_lane = None

    def _track(self, obs):
        """Regenerate the estimate and charge it for every new enemy deployment."""
        tick = float(obs["scalars"][2]) * _env.REGULATION_TICKS
        overtime = obs["scalars"][3] > 0
        if self.prev_tick is not None and tick > self.prev_tick:
            rate = 2.0 if (overtime or tick >= DOUBLE_ELIXIR_TICK) else 1.0
            self.opp_elixir += (tick - self.prev_tick) / TICKS_PER_S / 2.8 * rate
        self.prev_tick = tick
        units = obs["units"]
        dep = {}
        lane_x = {}
        for i in np.flatnonzero((units[:, 0] > 0) & (units[:, 1] > 0) & (units[:, 8] > 0)):
            row = _env.CARD_VOCAB[int(obs["unit_cards"][i])]
            dep[row] = dep.get(row, 0) + 1
            lane_x[row] = float(units[i, 2]) * W
        for row, n in dep.items():
            new = n - self.prev_deploying.get(row, 0)
            if new > 0:
                self.opp_elixir -= unit_value(row) * new
                self.last_enemy_lane = 0 if lane_x[row] < W / 2 else 1
        self.prev_deploying = dep
        self.opp_elixir = min(max(self.opp_elixir, 0.0), 10.0)

    def _observe_only(self, obs, ctx):
        self._track(obs)

    def decide(self, view):
        self._track(view.obs)
        # 1. Positive-trade defence; overpay only when a tower is at stake.
        urgent = any(g.front_y < 9000 for g in view.threat_groups())
        a = defend(view, frugal=0.6 if urgent else 1.4)
        if a:
            return a
        # 2. Spells for clear value.
        a = value_spell(view, margin=2.0) or finish_tower(view)
        if a:
            return a
        threats = [g for g in view.threat_groups() if view.defence_value(g) < 0.9 * g.value]
        if threats:
            return 0
        lead = view.elixir - self.opp_elixir
        w = win_condition(view)
        # 3. Counter-push behind surviving defenders crossing the river.
        pushers = [r for r in view.own if not r["building"] and 11000 <= r["y"] <= RIVER_Y + 4000
                   and r["value"] * r["frac"] >= 1.5]
        if pushers and view.elixir >= 5:
            lead_u = max(pushers, key=lambda r: r["y"])
            lane = 0 if lead_u["x"] < W / 2 else 1
            if w is not None and view.elixir >= w.cost:
                a = view.place(w, *attack_spot(view, w, lane))
                if a:
                    return a
            sup = pick(view, lambda i: not i.spell and not i.building and not i.wincon and i.cost <= 4,
                       key=lambda s: (-(s.info.splash or s.info.ranged), s.cost))
            if sup is not None:
                a = view.place(sup, lead_u["x"], max(lead_u["y"] - 2500, 1500))
                if a:
                    return a
        # 4. Punish a low opponent, or press an elixir lead, in the other lane.
        lane = view.weak_lane()
        if self.last_enemy_lane is not None and self.opp_elixir <= 4:
            lane = 1 - self.last_enemy_lane
        if w is not None and view.elixir >= w.cost and (self.opp_elixir <= 3 or lead >= 3
                                                         or (view.double and view.elixir >= 8)):
            a = view.place(w, *attack_spot(view, w, lane))
            if a:
                return a
        if w is None and (lead >= 4 or view.elixir >= 9):
            t = pick(view, lambda i: not i.spell and not i.building,
                     key=lambda s: (-s.info.hp, s.cost))
            if t is not None:
                return view.place(t, LANE_X[lane], 1500 if t.info.tank else BRIDGE_Y)
        return leak_guard(view, lane)


# Decks for leagues and tests: the engine's default plus three archetypes, so a
# bot is never measured on the one deck it was written against.
DECKS = {
    "hog": tuple(_env._battle.HOG_CYCLE_2_8),
    "giant": ("Giant", "Musketeer", "MiniPekka", "Minions", "Arrows", "Fireball", "Valkyrie",
              "Skeletons"),
    "bait": ("GoblinBarrel", "Princess", "Goblins", "Knight", "InfernoTower", "Log", "Rocket",
             "IceSpirits"),
    "air": ("LavaHound", "Balloon", "BabyDragon", "MegaMinion", "Minions", "Arrows", "Zap",
            "Tombstone"),
}


BOTS = {"defender": DefenderBot, "beatdown": BeatdownBot, "chip": ChipBot, "mixed": MixedBot}
BOT_NAMES = tuple(BOTS)


class BotMix(_env.Policy):
    """One bot per episode, drawn (seeded) from ``names``: the training pool's ladder."""

    def __init__(self, names=BOT_NAMES):
        self.names = tuple(names)
        self.bots = [make_bot(n) for n in self.names]
        self.current = self.bots[0]
        self.rng = _seeded_rng(0)

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)
        self.current = self.bots[int(self.rng.integers(len(self.bots)))]
        self.current.reset(int(self.rng.integers(0, 2 ** 31)))

    def act(self, obs, mask, ctx):
        return self.current.act(obs, mask, ctx)


#: Teacher / counter-deck players from ``crsim.rl.experts`` (built lazily, so this
#: module does not import them): "hog28" (rules), "hog28_strong" (rules + fork
#: search) and one Hog-counter archetype per "cb_*" name (each carries its own
#: deck as ``.deck``, which ``play_match`` deals); "hog28_mcts[:budget[:workers]]" is
#: the PUCT search player (``crsim.rl.search``). Not in ``BOT_NAMES``: the PPO
#: ladder pool is unchanged.
EXPERT_BOT_NAMES = ("hog28", "hog28_strong", "hog28_mcts", "cb_building", "cb_minipekka", "cb_swarm",
                    "cb_splash", "cb_beatdown", "cb_bait")


def _is_mcts(name):
    return isinstance(name, str) and (name == "hog28_mcts" or name.startswith("hog28_mcts:"))


def _is_ablation(name):
    return isinstance(name, str) and (name.startswith("hog28-no:") or name.startswith("hog28-with:")
                                      or name == "hog28-all")


def _make_expert(name):
    if _is_mcts(name):
        # "hog28_mcts" (32 simulations) or "hog28_mcts:<budget>[:<workers>[:<cfg>]]",
        # cfg a SearchConfig spec such as "rollout_ticks=120,event_nodes=1,score=strategic".
        from crsim.rl.search import MCTSPolicy
        from crsim.rl.search import config_from_spec
        parts = name.split(":")
        budget = int(parts[1]) if len(parts) > 1 else 32
        workers = int(parts[2]) if len(parts) > 2 and parts[2] else 1
        cfg = config_from_spec(parts[3]) if len(parts) > 3 else None
        return MCTSPolicy(budget=budget, workers=workers, config=cfg)
    if _is_ablation(name):
        # "hog28-no:a+b" / "hog28-with:a+b" / "hog28-all": playbook features off / on.
        from crsim.rl.experts.hog28 import Hog28Expert
        if name == "hog28-all":
            return Hog28Expert(all_features=True)
        feats = tuple(f for f in name.split(":", 1)[1].split("+") if f)
        if name.startswith("hog28-with:"):
            return Hog28Expert(enable=feats)
        return Hog28Expert(disable=feats)
    if name in ("hog28", "hog28_strong"):
        from crsim.rl.experts.hog28 import Hog28Expert
        return Hog28Expert(mode="cheap" if name == "hog28" else "strong")
    from crsim.rl.experts.counters import make_counter_bot
    return make_counter_bot(name)


def make_bot(name):
    """A policy by name: a ladder bot, an expert / counter bot (``EXPERT_BOT_NAMES``),
    "bots" / "bots:a+b" (a ``BotMix``), or an ``env.make_policy`` name ("random",
    "cycle", "noop")."""
    if isinstance(name, _env.Policy):
        return name
    if name in BOTS:
        return BOTS[name]()
    if (name in EXPERT_BOT_NAMES or _is_mcts(name) or _is_ablation(name)
            or (isinstance(name, str) and name.split("@")[0] in EXPERT_BOT_NAMES
                and name.startswith("cb_"))):
        return _make_expert(name)
    if isinstance(name, str) and (name == "bots" or name.startswith("bots:")):
        _, _, rest = name.partition(":")
        names = [n for n in rest.split("+") if n] or list(BOT_NAMES)
        for n in names:
            if n not in BOTS and n not in EXPERT_BOT_NAMES:
                raise ValueError("unknown bot %r (choose from %s)" % (n, BOT_NAMES))
        return BotMix(names)
    return _env.make_policy(name)


class _Checked(_env.Policy):
    """Wraps a policy and counts the actions its mask did not allow."""

    def __init__(self, policy):
        self.policy = policy
        self.illegal = 0
        self.plays = 0

    def reset(self, seed=None):
        self.policy.reset(seed)

    def act(self, obs, mask, ctx):
        a = int(self.policy.act(obs, mask, ctx))
        if a and not mask[a]:
            self.illegal += 1
        elif a:
            self.plays += 1
        return a


def play_match(a, b, seed, decks=None, agent_team=None, max_ticks=7200, frame_skip=5, **env_kwargs):
    """One game of policy ``a`` against policy ``b`` (names or ``Policy``s).

    ``a`` drives the env's learner seat with ``strict=True`` (a masked-out
    action raises), ``b`` is the env's opponent; both see only their own
    observation, mask and context. ``agent_team`` None draws ``a``'s side from
    the seed. Returns a dict from ``a``'s side: outcome (1/0/-1), crowns,
    ticks, plays and illegal actions per side.
    """
    pa, pb = _Checked(make_bot(a)), _Checked(make_bot(b))
    env = _env.CrsimEnv(decks=decks, opponent=pb, frame_skip=frame_skip, max_ticks=max_ticks,
                        agent_team="random" if agent_team is None else agent_team, strict=True,
                        **env_kwargs)
    obs, info = env.reset(seed=seed)
    own = (getattr(pa.policy, "deck", None), getattr(pb.policy, "deck", None))
    if decks is None and (own[0] or own[1]) and "sampler" not in env_kwargs:
        # A player that carries its deck (the experts, the cb_* counter bots) gets
        # it on whichever side the seed put it; the same seed redeals the same game.
        me = env.agent_team
        dealt = [None, None]
        dealt[me] = tuple(own[0] or _env._battle.HOG_CYCLE_2_8)
        dealt[1 - me] = tuple(own[1] or _env._battle.HOG_CYCLE_2_8)
        env.decks = tuple(dealt)
        obs, info = env.reset(seed=seed)
    pa.reset(int(seed) * 7919 + 17)
    ctx = env._contexts[env.agent_team]
    while True:
        action = pa.act(obs, obs["action_mask"], ctx)
        obs, _, term, trunc, info = env.step(action)
        if term or trunc:
            break
    return {"outcome": int(info["outcome"] or 0), "crowns": tuple(info["crowns"]),
            "tick": int(info["tick"]), "agent_team": int(info["agent_team"]),
            "plays": (pa.plays, pb.plays), "illegal": (pa.illegal, pb.illegal),
            "truncated": bool(trunc)}


def is_bot_spec(name):
    return isinstance(name, str) and (name in BOTS or name in EXPERT_BOT_NAMES or _is_mcts(name) or _is_ablation(name)
                                      or (name.startswith("cb_") and name.split("@")[0] in EXPERT_BOT_NAMES)
                                      or name == "bots" or name.startswith("bots:"))
