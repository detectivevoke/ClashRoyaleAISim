"""A 2.8 Hog Cycle expert: the teacher policy for behaviour cloning.

Deck: Hog Rider, Musketeer, Knight, Cannon, Ice Spirits, Skeletons, Fireball,
The Log (``decks.HOG_28``; the engine default ``HOG_CYCLE_2_8``). It plays any
deck (unknown cards fall back to the ladder bots' role rules), but the plan is
the 2.8 one:

* **Cycle.** Open with Musketeer at the back, then the cheap cards; keep cycling
  (Skeletons, Ice Spirits) to get back to the Hog.
* **Find and bait the Hog counter.** Every opponent play is tracked (card,
  place, time). An 8-card deck holds 4 in hand, so a card stays out of the hand
  until 4 more cards have been played after it. A *Hog counter* is any
  building (Cannon, Tesla, Inferno Tower, Tombstone, ...), Mini P.E.K.K.A. and
  the other high-DPS single troops, or a swarm (Skeleton Army, Goblin Gang, ...).
  The Hog goes in when every counter seen is out of the hand, when the
  opponent's estimated elixir is too low to answer, as a split push beside a
  surviving defender, or to avoid leaking; and preferably with elixir left for
  Ice Spirit / Log / Fireball support (a swarm counter in hand plus our Log in
  hand is fine: the Log follows the Hog).
* **Defend cheaply, then counter-push.** Cannon in the centre pulls Hog / Giant /
  Ram / Golem; Knight and Musketeer defend and their survivors split-push.
  Skeletons kite a Mini P.E.K.K.A. (or any heavy single melee troop) toward the
  centre so they and the tower kill it; Ice Spirits freeze.
* **Spells by the numbers.** The kill calculator (``experts.calc``, engine
  numbers at the actual level, crown-tower reduction included) decides:
  Fireball when it kills enough elixir (or finishes a tower); Fireball + Log on
  a Witch / Wizard / Musketeer-class unit the pair kills; Log on swarms and on
  a Goblin Barrel's landing spot.

Two modes:

* ``cheap``  rules only (~1 ms a decision);
* ``strong`` rules propose up to ``search_k`` candidate plays (plus waiting);
  each is rolled forward ``horizon`` ticks on an exact fork of the battle
  (``Bridge.fork``) against a simple opponent model, and the best outcome by
  tower HP, elixir and unit value wins.

**Information.** The expert reads its own observation, its action mask and
``PolicyContext`` like every bot, plus the battle's public play log
(``Battle.plays``: which card each side played, where and when - every play is
on screen in the real game). It never reads the opponent's hand or elixir: the
elixir is estimated from the observed plays (as ``MixedBot`` does), and the
search's fork never lets the opponent act from its real hand or elixir: the
opponent model spawns only cards the expert has *seen* and believes in hand,
paid from the *estimated* elixir. ``test_hog28_expert`` checks that changing the
opponent's hidden hand/elixir changes no decision.
"""

import time
from collections import namedtuple

import numpy as np

from crsim import env as _env
from crsim.card_data_all import cost as _card_cost
from crsim.rl import bots as B
from crsim.rl.experts import calc as _calc

W, H = B.W, B.H
RIVER_Y = B.RIVER_Y
LANE_X = B.LANE_X
BRIDGE_Y = B.BRIDGE_Y
TPS = B.TICKS_PER_S

HOG_DECK = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log")

#: Deck / row spellings -> one key per card.
_KEY = {"FireballSpell": "Fireball", "LogProjectileRolling": "Log", "Skeleton": "Skeletons",
        "IceSpirit": "IceSpirits", "ArrowsSpell": "Arrows", "RocketSpell": "Rocket",
        "SnowballSpell": "Snowball", "Archers": "Archer", "Goblin": "Goblins",
        "SpearGoblin": "SpearGoblins", "Minion": "Minions", "Barbarian": "Barbarians",
        "Bat": "Bats", "Guard": "Guards", "Ice Golem": "IceGolemite"}


def card_key(name):
    return _KEY.get(name, name)


#: Troop cards that stop a Hog (besides every building, read from the stats).
HOG_COUNTER_TROOPS = frozenset((
    "MiniPekka", "Pekka", "SkeletonArmy", "GoblinGang", "Goblins", "Guards", "Barbarians",
    "AngryBarbarians", "Prince", "DarkPrince", "Assassin", "RageBarbarian", "MegaKnight",
    "Tornado", "MinionHorde", "Hunter", "Fisherman", "BossBandit",
))
#: Swarms our Log answers (a Hog sent into one of these wants the Log in hand).
LOG_SWARMS = frozenset(("SkeletonArmy", "GoblinGang", "Goblins", "SpearGoblins", "Guards",
                        "Rascals", "Skeletons", "Princess", "Barbarians"))
#: Splash/support troops the Fireball (+ Log) plan targets.
SPELL_PRIORITY_ROWS = frozenset(("Witch", "Wizard", "Musketeer", "BabyDragon", "Executioner",
                                 "AxeMan", "Princess", "DartGoblin", "BlowdartGoblin",
                                 "ElectroWizard", "IceWizard", "Firecracker", "Bomber",
                                 "Hunter", "EliteArcher", "WitchMother", "DarkWitch"))
#: Air units (Log cannot hit) the spirit / Musketeer answers are for.
_TRACKED_SPELLS_TO_LOG = frozenset(("GoblinBarrel", "GoblinBarrelSpell"))


def _is_building_card(card):
    from crsim.card_data_all import CARDS
    from crsim.battle import resolve_card_row
    try:
        row = resolve_card_row(card)
    except Exception:
        row = card
    stats = CARDS.get(row) or CARDS.get(card) or {}
    return bool(stats) and not stats.get("speed") and stats.get("hitpoints", 0) > 0 \
        and card not in ("Mirror",)


_COUNTER_CACHE = {}


def is_hog_counter(card):
    k = card_key(card)
    v = _COUNTER_CACHE.get(k)
    if v is None:
        v = _COUNTER_CACHE[k] = (k in HOG_COUNTER_TROOPS or _is_building_card(k))
    return v


def _cost(card):
    try:
        c = float(_card_cost(card))
    except Exception:
        return 3.0
    return c if c < 20 else 3.0


Cand = namedtuple("Cand", ("action", "tag", "forced"))

#: The playbook mechanisms (docs/HOG28_PLAYBOOK.md), each switchable for ablations:
#: ``Hog28Expert(disable=(...), enable=(...), all_features=...)`` or
#: ``make_bot("hog28-no:a+b")`` / ``"hog28-with:a+b"`` / ``"hog28-all"``.
FEATURES = (
    "elixir_punish",    # 1  Hog when the opponent is low / just over-committed (tank at the back)
    "counter_cycle",    # 2  Hog when every seen counter is out of the hand
    "hog_support",      # 3  Ice Spirit freeze on the defender (resets Inferno), Log/Fireball support
    "pig_push",         # 3  a cheap troop behind the Hog pushes it past a pulling building
    "predictive_log",   # 3  Log rolled where a swarm counter in hand will appear
    "counter_push",     # 4  surviving Knight/Musketeer + opposite-lane Hog
    "chip",             # 5  spells to finish / chip towers late and in overtime
    "double_pressure",  # 6  lower Hog thresholds in double elixir
    "cannon_43",        # 7  Cannon at the 4-3 tile, shifted toward the attacked lane
    "cannon_preplace",  # 7  a leak-time Cannon when the opponent's win condition is due back
    "kite",             # 8  Skeletons/Ice Spirit kite heavy melee toward the centre / king
    "skel_distract",    # 9  Skeletons surround / distract single-target heavy hitters
    "spell_aware",      # 10 Musketeer away from Fireball stacks; small troops when their small spell is out
    "air_defence",      # 11 Musketeer (+ Ice Spirit, Fireball) against air
    "min_elixir",       # 12 the cheapest sufficient answer (cost penalty) and no over-defence
    "cycle_track",      # 13 own Hog cycle and the opponent's tracked cycle / counters
    "tower_aware",      # 14 late game: safe when ahead, all-in when behind
    "reserve",          # 12 keep elixir for a cheap answer while a threat card is in their hand
)
#: The Log's roll (10.1 tiles) and the furthest own-half tile centre it may deploy on.
LOG_RANGE = 10100.0
LOG_OWN_MAX_Y = 15500.0
#: Mechanisms implemented but off by default: 100-game ablations (docs/HOG28_PLAYBOOK.md;
#: mixed 40 games + cb_bait / cb_building / cb_swarm 20 each) scored all of them
#: off at 66 wins and all on at 50, each one alone within noise. They stay in the
#: search's candidate set (search.candidates adds the all-features plays).
DEFAULT_OFF = frozenset(("cannon_43", "cannon_preplace", "kite", "pig_push", "predictive_log",
                         "chip", "spell_aware", "tower_aware", "reserve"))
SMALL_SPELLS = frozenset(("Log", "Zap", "Arrows", "BarbLog", "Snowball", "GoblinCurse",
                          "ElectroSpirit", "FireSpirits"))


# -- the opponent tracker (public information only) -------------------------------------

class OpponentTracker:
    """Opponent's plays (from the public play log), cycle and estimated elixir."""

    def __init__(self, team):
        self.team = team
        self.them = 1 - team
        self.history = []            # [(tick, key, x, y)] in our coordinates
        self.n_log = 0
        self.elixir = 5.0
        self.prev_tick = 0.0
        self.battle_id = None

    def update(self, battle):
        tick = float(battle.tick)
        if self.battle_id != id(battle) or tick < self.prev_tick:
            self.__init__(self.team)
            self.battle_id = id(battle)
        if tick > self.prev_tick:
            rate = 1.0
            if tick >= 4800:
                rate = 3.0
            elif tick >= 2400:
                rate = 2.0
            self.elixir += (tick - self.prev_tick) / TPS / 2.8 * rate
        self.prev_tick = tick
        plays = battle.plays
        for entry in plays[self.n_log:]:
            t_ms, side, card, x, y = entry[:5]
            if side != self.them:
                continue
            if self.team == 1:
                x, y = W - x, H - y
            key = card_key(card)
            self.history.append((t_ms // 50, key, float(x), float(y)))
            self.elixir -= _cost(card)
        self.n_log = len(plays)
        self.elixir = min(max(self.elixir, 0.0), 10.0)

    # -- cycle -------------------------------------------------------------------------

    def seen(self):
        out = []
        for _, k, _, _ in self.history:
            if k not in out:
                out.append(k)
        return out

    def out_of_hand(self, key):
        """Played within the last 4 opponent plays: back in the queue, not in hand."""
        recent = [k for _, k, _, _ in self.history[-4:]]
        return key in recent

    def counters(self):
        return [k for k in self.seen() if is_hog_counter(k)]

    def counters_in_hand(self):
        return [k for k in self.counters() if not self.out_of_hand(k)]

    def last_play(self, key=None):
        for entry in reversed(self.history):
            if key is None or entry[1] == key:
                return entry
        return None


# -- the expert ------------------------------------------------------------------------

class Hog28Expert(B.RuleBot):
    name = "hog28"
    deck = HOG_DECK

    def __init__(self, mode="cheap", search_k=3, horizon=80, calc=None, hold_ticks=20,
                 disable=(), enable=(), all_features=False):
        super().__init__()
        unknown = (set(disable) | set(enable)) - set(FEATURES)
        if unknown:
            raise ValueError("unknown features %s (choose from %s)" % (sorted(unknown), FEATURES))
        base = frozenset(FEATURES) if all_features else frozenset(FEATURES) - DEFAULT_OFF
        self.features = (base | frozenset(enable)) - frozenset(disable)
        if mode not in ("cheap", "strong"):
            raise ValueError("mode must be 'cheap' or 'strong'")
        self.mode = mode
        self.search_k = int(search_k)
        self.horizon = int(horizon)
        self.hold_ticks = int(hold_ticks)
        self.calc = calc or _calc.ENGINE
        self.name = "hog28" if mode == "cheap" else "hog28_strong"
        if all_features:
            self.name += "-all"
        if enable:
            self.name += "-with:" + "+".join(sorted(enable))
        if disable:
            self.name += "-no:" + "+".join(sorted(disable))
        self._reset_state()

    def _reset_state(self):
        self.tracker = None
        self.pending = None           # (until_tick, slot_key, x, y, tag)
        self.answered_barrel = None
        self._held_wait = None
        self.last_hog_tick = -10 ** 9
        self.hog_lane = None
        self.opened = False
        self.decision_ms = []
        self.search_ms = []
        self.events = []              # (tick, tag, info) for behaviour stats
        self.level = 11

    # -- plumbing ---------------------------------------------------------------------------

    def _battle(self, ctx):
        env = getattr(ctx, "_env", None)
        bridge = getattr(env, "bridge", None)
        return None if bridge is None else bridge.battle

    def _track(self, ctx):
        battle = self._battle(ctx)
        if battle is None:
            return
        if self.tracker is None or self.tracker.team != ctx.team:
            self.tracker = OpponentTracker(ctx.team)
        self.tracker.update(battle)

    def act(self, obs, mask, ctx):
        t0 = time.perf_counter()
        self._track(ctx)
        if not mask[1:].any():
            return 0
        view = B.View(obs, mask, ctx)
        self._levels(obs)
        cands = self.candidates(view)
        action = 0
        if cands:
            action = cands[0].action
            if self.mode == "strong" and not cands[0].forced:
                held = self._held_wait
                if held is not None and held[0] == action and view.tick - held[1] < self.hold_ticks:
                    # The search just preferred waiting over this same rule play:
                    # keep waiting for a moment instead of re-searching every step.
                    action = 0
                else:
                    action = self._search(view, cands, ctx)
                    self._held_wait = (cands[0].action, view.tick) if action == 0 else None
        action = int(action or 0)
        if action and not mask[action]:
            action = 0
        if action:
            self._note(view, action, cands)
        self.decision_ms.append((time.perf_counter() - t0) * 1000.0)
        return action

    def _levels(self, obs):
        units = obs["units"]
        own = units[(units[:, 0] > 0) & (units[:, 1] == 0) & (units[:, 9] > 0)]
        if len(own):
            self.level = int(round(float(np.max(own[:, 9])) * 16.0))

    def _note(self, view, action, cands):
        tag = next((c.tag for c in cands if c.action == action), "search")
        slot = (action - 1) // view.ctx.n_tiles
        key = self._slot_key(view, slot)
        if key == "HogRider":
            self.last_hog_tick = view.tick
        self.events.append((view.tick, tag, key))
        self.opened = True

    # -- facts ------------------------------------------------------------------------------

    @staticmethod
    def _slot_key(view, slot):
        for s in view.slots:
            if s.index == slot:
                return card_key(s.info.row)
        return None

    def _hand(self, view):
        """{key: Slot} of the playable cards. In the 2.6 deck the Ice Golem does the Knight's
        jobs (block, tank, stand on support), so it answers to both names."""
        hand = {card_key(s.info.row): s for s in view.playable}
        if "IceGolemite" in hand:
            hand.setdefault("Knight", hand["IceGolemite"])
        return hand

    def _opp_elixir(self):
        return 5.0 if self.tracker is None else self.tracker.elixir

    def on(self, feature):
        return feature in self.features

    def _counter_state(self):
        """(counters believed in hand, counters seen, distinct cards seen)."""
        if self.tracker is None or not self.on("cycle_track"):
            return [], [], 0
        return self.tracker.counters_in_hand(), self.tracker.counters(), len(self.tracker.seen())

    # -- the rule layer -----------------------------------------------------------------------

    def candidates(self, view):
        """Ordered plays; the first is the rule choice. Waiting is ``Cand(0, ...)``."""
        hand = self._hand(view)
        for stage in (self._follow_up, self._defend, self._spells, self._support,
                      self._offense, self._cycle):
            out = stage(view, hand)
            if out:
                return out
        return []

    def _place(self, view, slot, x, y):
        return view.place(slot, x, y) if slot is not None else 0

    def _follow_up(self, view, hand):
        """A pending second spell (Log after Fireball) and the Goblin Barrel Log."""
        out = []
        if self.pending is not None:
            until, key, x, y, tag = self.pending
            if view.tick > until:
                self.pending = None
            elif key in hand:
                target = self._nearest_enemy(view, x, y, 3000)
                if target is not None:
                    x, y = target["x"], target["y"]
                    a = self._spell_at(view, hand[key], x, y)
                    if a:
                        self.pending = None
                        out.append(Cand(a, tag, True))
                        return out
        if self.tracker is not None:
            last = None
            for key in _TRACKED_SPELLS_TO_LOG:
                p = self.tracker.last_play(key)
                if p is not None and (last is None or p[0] > last[0]):
                    last = p
            age = None if last is None else view.tick - last[0]
            # The barrel flies ~1.1 s: the Log goes in as it lands (rolled from
            # just short of the spot), a troop answer can wait on the spot at once.
            log_ready = "Log" in hand and age is not None and age >= 0.75 * TPS
            if (last is not None and age <= 2.0 * TPS and last[3] < RIVER_Y
                    and self.answered_barrel != last[0]
                    and (log_ready or "Log" not in hand or age > 1.5 * TPS)):
                self.answered_barrel = last[0]
                if "Log" in hand:
                    a = self._log_at(view, hand["Log"], last[2], last[3])
                    if a:
                        out.append(Cand(a, "log_barrel", True))
                        return out
                # No Log: a cheap troop on the landing spot meets the goblins.
                for key in ("Skeletons", "IceSpirits", "Knight"):
                    if key in hand:
                        a = view.place(hand[key], last[2], max(last[3] - 1000, 500))
                        if a:
                            out.append(Cand(a, "answer_barrel_" + key, True))
                            return out
        return out

    def _spell_at(self, view, slot, x, y):
        if card_key(slot.info.row) == "Log":
            return self._log_at(view, slot, x, y)
        return view.place(slot, x, y)

    def _log_at(self, view, slot, x, y):
        """The Log for a target at (x, y): it deploys on our own half only (like a
        troop; real game, deploy_mask.SPELL_OWN_SIDE) and rolls LOG_RANGE forward.
        Placed 1.5 tiles short of the target, clamped to our half; 0 if the target
        is beyond its roll from the furthest legal row."""
        start = min(max(y - 1500.0, 500.0), LOG_OWN_MAX_Y)
        if y - start > LOG_RANGE - 500.0:
            return 0
        return view.place(slot, x, start)

    def _nearest_enemy(self, view, x, y, radius):
        best, bd = None, radius * radius
        for r in view.enemy:
            if r["building"] and r["row"] in ("KingTower", "PrincessTower"):
                continue
            d = (r["x"] - x) ** 2 + (r["y"] - y) ** 2
            if d <= bd:
                best, bd = r, d
        return best

    # defence ----------------------------------------------------------------------------

    def _defend(self, view, hand):
        groups = [g for g in view.threat_groups() if view.defence_value(g) < 0.9 * g.value]
        if not groups:
            return []
        g = groups[0]
        inward = 1.0 if g.lane == 0 else -1.0
        opts = []                     # (score, action, tag)
        rows = {r["row"] for r in g.rows}
        bt = g.wincon                 # a building-targeter (Hog, Giant, Ram, Golem, Balloon...)
        heavy = [r for r in g.rows if not r["air"] and r["hp"] >= 1000 and not r["wincon"]]
        e = view.elixir

        cost_w = 0.15 if self.on("min_elixir") else 0.0
        small_spell_out = self._small_spell_out()

        def add(score, key, x, y, tag):
            s = hand.get(key)
            if s is None:
                return
            if key == "Musketeer" and not s.info.spell:
                x, y = self._musketeer_spot(view, g.lane, x, y)
            a = self._spell_at(view, s, x, y) if s.info.spell else view.place(s, x, y)
            if a:
                if key in ("Skeletons", "IceSpirits") and self.on("spell_aware"):
                    score += 0.75 if small_spell_out else -0.75
                opts.append((score - cost_w * s.cost, a, tag))

        fx, fy = g.front_x, g.front_y
        cx, cy = self._cannon_spot(g.lane)
        big = bt and g.max_hp >= 3000           # Golem / Giant / Golem-class push
        if bt and not g.all_air:
            add(9.0, "Cannon", cx, cy, "cannon_pull")
            if big:
                # The tank goes to the Cannon / tower; the answer kills its support:
                # Musketeer behind the tower, Knight on the support troops.
                add(6.5, "Musketeer", LANE_X[g.lane] + inward * 2500.0, 4500.0, "musk_vs_tank")
                support = [r for r in g.rows if not r["wincon"] and not r["air"]]
                if support:
                    r = min(support, key=lambda r: r["y"])
                    add(6.0, "Knight", r["x"], max(r["y"] - 1000.0, 3000.0), "knight_on_tank_support")
                add(3.0, "Knight", fx + inward * 500.0, max(fy - 2500.0, 3000.0), "knight_block")
            else:
                add(5.0, "Knight", fx + inward * 500.0, max(fy - 2500.0, 3000.0), "knight_block")
                if self.on("skel_distract"):
                    add(4.5, "Skeletons", fx, max(fy - 1200.0, 3000.0), "skel_surround")
                add(4.0, "IceSpirits", fx, max(fy - 800.0, 3000.0), "spirit_freeze")
                if g.tank:
                    add(4.5, "Musketeer", LANE_X[g.lane] + inward * 2500.0, 4500.0, "musk_behind")
        if heavy and not bt:
            if self.on("kite"):
                # Kite a heavy melee troop toward the centre: it chases the Skeletons /
                # Ice Spirit into both princess towers (and the king once it wakes).
                add(7.0, "Skeletons", fx + inward * 1500.0, max(fy - 1500.0, 3000.0), "skel_kite")
                add(5.0, "IceSpirits", fx + inward * 1500.0, max(fy - 1200.0, 3000.0), "spirit_kite")
                if fy < 9000 and view.own_towers[2][1] >= 0.999:
                    add(4.0, "Skeletons", W / 2 - inward * 1500.0, 4500.0, "kite_king")
            elif self.on("skel_distract"):
                add(6.5, "Skeletons", fx, max(fy - 1200.0, 3000.0), "skel_distract")
            add(6.0, "Cannon", cx, cy, "cannon_distract")
            add(5.5, "Knight", fx, max(fy - 2000.0, 3000.0), "knight_tank")
            add(4.0, "Musketeer", LANE_X[g.lane] + inward * 2500.0, 4500.0, "musk_behind")
        if g.swarm and not g.all_air:
            killed = self._log_value(view, g)
            if killed >= 1.5:
                add(6.0 + killed, "Log", g.x, g.y, "log_swarm")
            add(4.0, "Knight", fx, max(fy - 1500.0, 3000.0), "knight_swarm")
        if g.any_air and self.on("air_defence"):
            add(7.0, "Musketeer", LANE_X[g.lane] + inward * 2500.0, 4500.0, "musk_air")
            add(5.0, "IceSpirits", fx, fy - 500.0, "spirit_air")
            fb = self._fireball_value(view, g.x, g.y)
            if fb >= 4.0:
                add(4.0 + fb, "Fireball", g.x, g.y, "fireball_air")
        # A ranged / support troop that walked in alone: Knight on top of it.
        light = [r for r in g.rows if not r["air"] and not r["wincon"] and r["hp"] < 1000]
        if light and not bt and not heavy and not g.swarm:
            r = min(light, key=lambda r: r["y"])
            add(6.0, "Knight", r["x"], max(r["y"] - 500.0, 3000.0), "knight_on_support")
            if r["row"] not in ("Witch", "Wizard", "Executioner", "AxeMan", "Bomber", "BabyDragon"):
                add(4.5, "Skeletons", r["x"], max(r["y"] - 500.0, 3000.0), "skel_on_support")
                add(4.0, "IceSpirits", r["x"], max(r["y"] - 500.0, 3000.0), "spirit_on_support")
            add(3.5, "Musketeer", LANE_X[g.lane] + inward * 2500.0, 4500.0, "musk_behind")
        # Splash / support troops: the calculator's Fireball (+ Log) kill.
        for r in g.rows:
            if r["row"] in SPELL_PRIORITY_ROWS:
                plan = self._kill_plan(view, r, hand)
                if plan is not None:
                    opts.append(plan)
        if not opts:
            a = B.defend(view, frugal=1.2)
            return [Cand(a, "defend_generic", False)] if a else []
        opts.sort(key=lambda o: -o[0])
        cands = [Cand(a, tag, False) for _, a, tag in opts]
        if fy > 11000 and not bt:
            cands.append(Cand(0, "wait", False))      # far away: letting it come is an option
        return cands

    def _cannon_spot(self, lane):
        """Cannon pull tile: the 4-3 plant (4 tiles behind the river, 2.5 tiles off the
        centre toward the attacked lane), else the old centre spot."""
        inward = 1.0 if lane == 0 else -1.0
        if self.on("cannon_43"):
            return W / 2 - inward * 2500.0, RIVER_Y - 4000.0
        return W / 2 - inward * 1000.0, 10500.0

    def _musketeer_spot(self, view, lane, x, y):
        """Keep the Musketeer out of one Fireball with the Cannon / other troops."""
        if not self.on("spell_aware"):
            return x, y
        inward = 1.0 if lane == 0 else -1.0
        spots = [(x, y), (LANE_X[lane] + inward * 1500.0, 3000.0),
                 (LANE_X[lane] - inward * 500.0, 4000.0)]
        mine = [r for r in view.own if not (r["building"] and r["row"] in ("KingTower", "PrincessTower"))
                and r["value"] >= 2.0]
        if not mine:
            return x, y

        def clearance(p):
            return min((r["x"] - p[0]) ** 2 + (r["y"] - p[1]) ** 2 for r in mine)

        best = max(spots, key=clearance)
        return best if clearance(best) > clearance((x, y)) + 1e6 else (x, y)

    def _small_spell_out(self):
        """Every small spell the opponent has shown is out of its hand (none shown: False)."""
        if self.tracker is None or not self.on("cycle_track"):
            return False
        shown = [k for k in self.tracker.seen() if k in SMALL_SPELLS]
        return bool(shown) and all(self.tracker.out_of_hand(k) for k in shown)

    def _log_value(self, view, g):
        if not any(True for _ in g.rows):
            return 0.0
        dmg = self.calc.spell_damage("Log", self.level)
        return sum(r["value"] for r in g.rows if not r["air"] and r["hp"] <= dmg)

    def _fireball_value(self, view, x, y):
        dmg = self.calc.spell_damage("Fireball", self.level)
        v = 0.0
        for r in view.enemy:
            if r["building"] and r["row"] in ("KingTower", "PrincessTower"):
                continue
            if (r["x"] - x) ** 2 + (r["y"] - y) ** 2 <= 2500.0 ** 2:
                v += r["value"] if r["hp"] <= dmg else 0.5 * r["value"] * dmg / max(r["hp"], 1.0)
        return v

    def _kill_plan(self, view, r, hand):
        """Fireball (+ Log) on ``r`` when the calculator says the hand kills it."""
        spells = [k for k in ("Fireball", "Log") if k in hand]
        if not spells or (r["air"] and "Fireball" not in spells):
            return None
        usable = [k for k in spells if not (r["air"] and k == "Log")]
        plan = self.calc.cheapest_kill(r["hp"], usable, self.level)
        if plan is None:
            return None
        cost, pick = plan
        if view.elixir < cost:
            return None
        value = self._fireball_value(view, r["x"], r["y"]) if "Fireball" in pick else r["value"]
        if value < cost - 1.5:
            return None
        first = "Fireball" if "Fireball" in pick else pick[0]
        a = self._spell_at(view, hand[first], r["x"], r["y"])
        if not a:
            return None
        if len(pick) > 1:
            other = [k for k in pick if k != first][0]
            self.pending = (view.tick + 2 * TPS, other, r["x"], r["y"], "spell_kill_2:" + r["row"])
        return (8.0 + value - cost, a, "spell_kill:" + r["row"])

    # spells ------------------------------------------------------------------------------

    def _spells(self, view, hand):
        out = []
        # A killable splash / support unit anywhere (it is coming).
        for r in sorted(view.enemy, key=lambda r: r["y"]):
            if r["row"] in SPELL_PRIORITY_ROWS and not r["deploying"] and r["y"] < H - 4000:
                plan = self._kill_plan(view, r, hand)
                if plan is not None and plan[0] >= 7.5:
                    return [Cand(plan[1], plan[2], False), Cand(0, "wait", False)]
        if "Fireball" in hand:
            best = (0.0, None)
            for r in view.enemy:
                if r["building"] and r["row"] in ("KingTower", "PrincessTower"):
                    continue
                v = self._fireball_value(view, r["x"], r["y"])
                if v > best[0]:
                    best = (v, r)
            if best[1] is not None and best[0] >= 5.0:
                a = view.place(hand["Fireball"], best[1]["x"], best[1]["y"])
                if a:
                    out.append(Cand(a, "fireball_value", False))
        if "Log" in hand:
            dmg = self.calc.spell_damage("Log", self.level)
            for r in view.enemy:
                if r["air"] or r["building"]:
                    continue
                v = sum(u["value"] for u in view.enemy if not u["air"] and not u["building"]
                        and abs(u["x"] - r["x"]) < 2000 and 0 <= u["y"] - r["y"] + 1500 < 4000
                        and u["hp"] <= dmg)
                if v >= 3.0:
                    a = self._spell_at(view, hand["Log"], r["x"], r["y"])
                    if a:
                        out.append(Cand(a, "log_value", False))
                        break
        # Finish a tower: the calculator's crown-tower damage against its HP.
        if not self.on("chip"):
            if out:
                out.append(Cand(0, "wait", False))
            return out
        late = view.overtime or view.tick >= 3300
        if late and "Fireball" in hand and view.elixir >= 8:
            # Late chip: Fireball the weakest crown tower (tower + any unit by it).
            alive = [(view.enemy_towers[k][1], k) for k in (0, 1) if view.enemy_towers[k][0]]
            if alive:
                frac, k = min(alive)
                a = view.place(hand["Fireball"], LANE_X[k], H - 6500)
                if a:
                    out.append(Cand(a, "chip_fireball", False))
        for k, lane_x in ((0, LANE_X[0]), (1, LANE_X[1]), (2, W / 2)):
            alive, frac = view.enemy_towers[k]
            if not alive:
                continue
            hp = float(view.obs["towers"][3 + k, 2]) * _env.HP_SCALE
            for key in ("Fireball", "Log"):
                if key in hand and self.calc.spell_tower_damage(key, self.level) >= hp > 0:
                    y = H - (3000 if k == 2 else 6500)
                    a = self._spell_at(view, hand[key], lane_x, y)
                    if a:
                        out.insert(0, Cand(a, "finish_tower", True))
        if out:
            out.append(Cand(0, "wait", False))
        return out

    # hog support -----------------------------------------------------------------------

    def _support(self, view, hand):
        """Our Hog across the river meets a defender: freeze it / Log the swarm;
        a pig push past a pulling building; a predictive Log for a swarm counter."""
        hogs = [r for r in view.own if r["row"] == "HogRider" and r["y"] > RIVER_Y - 3000]
        if not hogs:
            return []
        hog = max(hogs, key=lambda r: r["y"])
        out = []
        enemy_building = any(r["building"] and r["row"] not in ("KingTower", "PrincessTower")
                             and r["y"] > RIVER_Y for r in view.enemy)
        if (self.on("pig_push") and enemy_building and hog["y"] < RIVER_Y + 1500
                and view.tick - self.last_hog_tick <= 1.5 * TPS):
            for key in ("Skeletons", "IceSpirits"):
                if key in hand:
                    a = view.place(hand[key], hog["x"], max(hog["y"] - 1200.0, 500.0))
                    if a:
                        out.append(Cand(a, "pig_push", False))
                        break
        if self.on("predictive_log") and "Log" in hand and self.tracker is not None:
            in_hand = self.tracker.counters_in_hand() if self.on("cycle_track") else []
            if any(k in LOG_SWARMS for k in in_hand) and H - 10500 <= hog["y"] <= H - 8500:
                lane_x = LANE_X[0] if hog["x"] < W / 2 else LANE_X[1]
                a = self._log_at(view, hand["Log"], lane_x, H - 9500)
                if a:
                    out.append(Cand(a, "predictive_log", False))
        if out:
            out.append(Cand(0, "wait", False))
            return out
        if not self.on("hog_support") or hog["y"] <= RIVER_Y - 500:
            return []
        near = [r for r in view.enemy if not r["air"] and not r["deploying"]
                and not (r["building"] and r["row"] in ("KingTower", "PrincessTower"))
                and (r["x"] - hog["x"]) ** 2 + (r["y"] - hog["y"]) ** 2 <= 3500 ** 2]
        if not near:
            return []
        if "Log" in hand:
            dmg = self.calc.spell_damage("Log", self.level)
            v = sum(r["value"] for r in near if r["hp"] <= dmg)
            if v >= 1.5:
                x = float(np.mean([r["x"] for r in near]))
                y = min(r["y"] for r in near)
                a = self._spell_at(view, hand["Log"], x, y)
                if a:
                    out.append(Cand(a, "support_log", False))
        if "IceSpirits" in hand:
            # The freeze stops a troop and resets an Inferno's ramp (verified in the sim:
            # docs/HOG28_PLAYBOOK.md), so buildings are targets too.
            r = min(near, key=lambda r: (r["x"] - hog["x"]) ** 2 + (r["y"] - hog["y"]) ** 2)
            a = view.place(hand["IceSpirits"], r["x"], min(r["y"], RIVER_Y - 500.0))
            if a:
                out.append(Cand(a, "support_spirit", False))
        if "Fireball" in hand:
            fb = self._fireball_value(view, hog["x"], hog["y"] + 1000.0)
            if fb >= 4.0:
                a = view.place(hand["Fireball"], hog["x"], hog["y"] + 1000.0)
                if a:
                    out.append(Cand(a, "support_fireball", False))
        if out:
            out.append(Cand(0, "wait", False))
        return out

    # offence -----------------------------------------------------------------------------

    def _hog_lane(self, view):
        enemy_def = [0.0, 0.0]
        for r in view.enemy:
            if r["y"] > RIVER_Y and not (r["building"] and r["row"] in ("KingTower", "PrincessTower")):
                enemy_def[0 if r["x"] < W / 2 else 1] += r["value"]
        towers = view.enemy_towers
        alive = [towers[0][0], towers[1][0]]
        if alive[0] != alive[1]:
            return 1 if alive[0] else 0      # a fallen tower: its lane goes to the king
        if abs(enemy_def[0] - enemy_def[1]) >= 2.0:
            return 0 if enemy_def[0] < enemy_def[1] else 1
        return view.weak_lane()

    def _offense(self, view, hand):
        hog = hand.get("HogRider")
        if hog is None:
            return []
        threats = [g for g in view.threat_groups() if view.defence_value(g) < 0.9 * g.value]
        if threats:
            return []
        e = view.elixir
        opp = self._opp_elixir()
        in_hand, seen_counters, n_seen = self._counter_state()
        lane = self._hog_lane(view)
        reason = None
        # Split push: a surviving defender crossing the river -> Hog in the other lane.
        pushers = [r for r in view.own if r["row"] in ("Knight", "IceGolemite", "Musketeer")
                   and RIVER_Y - 2500 <= r["y"] <= RIVER_Y + 4000 and r["frac"] >= 0.4]
        if pushers and e >= hog.cost and self.on("counter_push"):
            p = max(pushers, key=lambda r: r["y"])
            lane = 1 - (0 if p["x"] < W / 2 else 1)
            reason = "hog_split_push"
        support = e - hog.cost - self._reserve(view)
        swarm_only = in_hand and all(k in LOG_SWARMS for k in in_hand)
        building_only = in_hand and all(_is_building_card(k) for k in in_hand)
        late = view.overtime or view.tick >= 2400
        ahead, behind = self._standing(view)
        safe = late and ahead and self.on("tower_aware")
        allin = late and behind and self.on("tower_aware")
        punish = self._tank_punish(view) if self.on("elixir_punish") else None
        if punish is not None and reason is None and support >= 0:
            lane, reason = punish, "hog_punish_tank"
        pressure = 8.0
        if view.double and self.on("double_pressure"):
            pressure = 6.0
        if allin:
            pressure = min(pressure, 5.0)
        if reason is None:
            if (self.on("counter_cycle") and not in_hand and (seen_counters or n_seen >= 4)
                    and support >= 0):
                reason = "hog_counter_out"
            elif self.on("elixir_punish") and opp <= 3.0 and support >= 0:
                reason = "hog_low_elixir"
            elif swarm_only and "Log" in hand and support >= 2 and self.on("hog_support"):
                reason = "hog_with_log"
            elif (building_only and "IceSpirits" in hand and support >= 1
                  and self.on("hog_support")):
                # A building counter in hand: Hog + Ice Spirit (freeze / Inferno reset)
                # or a pig push past it.
                reason = "hog_with_spirit"
            elif self.on("counter_cycle") and not in_hand and n_seen < 4 and support >= 1:
                reason = "hog_probe"
            elif not safe and e >= pressure:
                reason = "hog_pressure"
        if reason is None:
            return []
        a = view.place(hog, *B.attack_spot(view, hog, lane))
        if not a:
            return []
        self.hog_lane = lane
        return [Cand(a, reason, False), Cand(0, "wait", False)]

    def _reserve(self, view):
        """Elixir to hold back for a cheap answer (Skeletons / Ice Spirit / Cannon):
        2 while a troop that hits towers hard is believed in the opponent's hand and
        it can afford it (MiniPekka, Prince, Lumberjack, Hog, Balloon, ...), else 0."""
        if not self.on("reserve") or self.tracker is None or not self.on("cycle_track"):
            return 0.0
        from crsim.card_data_all import CARDS
        from crsim.battle import resolve_card_row
        opp = self.tracker.elixir
        for k in self.tracker.seen():
            if self.tracker.out_of_hand(k) or _cost(k) > opp + 1.0:
                continue
            try:
                row = resolve_card_row(k)
            except Exception:
                row = k
            st = CARDS.get(row) or {}
            if st.get("speed") and (st.get("target_only_buildings") or _cost(k) >= 4):
                return 2.0
        return 0.0

    def _standing(self, view):
        """(ahead, behind) on crowns, then on the weakest crown tower's HP fraction."""
        sc = view.obs["scalars"]
        mine, theirs = float(sc[7]), float(sc[8])
        if mine != theirs:
            return mine > theirs, mine < theirs
        own = min(f if a else 0.0 for a, f in view.own_towers[:2])
        opp = min(f if a else 0.0 for a, f in view.enemy_towers[:2])
        return own - opp > 0.15, opp - own > 0.15

    def _tank_punish(self, view):
        """The lane opposite a big card (6+ elixir) the opponent just put at its back."""
        if self.tracker is None:
            return None
        last = self.tracker.last_play()
        if last is None or view.tick - last[0] > 3 * TPS:
            return None
        if _cost(last[1]) < 6 or last[3] < H - 8000:
            return None
        return 1 if last[2] < W / 2 else 0

    # cycle / opening / leak ---------------------------------------------------------------

    def _cycle(self, view, hand):
        e = view.elixir
        safe_lane = 1 - view.weak_lane()
        out = []
        if not self.opened and view.tick < 20 * TPS:
            if e < 8:
                return []
            if "Musketeer" in hand:
                a = view.place(hand["Musketeer"], LANE_X[safe_lane] + (2500 if safe_lane == 0 else -2500),
                               1500)
                if a:
                    return [Cand(a, "open_musketeer", True)]
            for key in ("Skeletons", "IceSpirits"):
                if key in hand:
                    a = view.place(hand[key], LANE_X[safe_lane], 1500)
                    if a:
                        return [Cand(a, "open_cycle", True)]
        hog_next = (self.on("cycle_track") and int(view.obs["hand"][4])
                    and card_key(_env.CARD_VOCAB[int(view.obs["hand"][4])]) == "HogRider")
        if (self.on("elixir_punish") and hog_next and "HogRider" not in hand and e >= 5.0
                and self._tank_punish(view) is not None):
            # A big card just went down at their back and the Hog is next: cycle now.
            for key in ("Skeletons", "IceSpirits"):
                if key in hand:
                    a = view.place(hand[key], LANE_X[safe_lane], 1500)
                    if a:
                        return [Cand(a, "cycle_to_punish", True)]
        # A tank coming down the far side: leak / cycle plays go to its lane.
        tank_lane = None
        for r in view.enemy:
            if r["y"] > RIVER_Y and r["hp"] >= 3000 and not r["building"]:
                tank_lane = 0 if r["x"] < W / 2 else 1
        threshold = 6.0 if view.double else 8.0
        if "HogRider" not in hand and (e >= threshold or (hog_next and e >= 6.0)):
            for key in ("Skeletons", "IceSpirits"):
                if key in hand:
                    a = view.place(hand[key], LANE_X[safe_lane], 1500)
                    if a:
                        out.append(Cand(a, "cycle_" + key, True))
                        break
        if e >= 9.0 and not out and self.on("cannon_preplace") and "Cannon" in hand:
            # About to leak and the opponent's building-targeter is due back: the Cannon
            # goes down first, at the 4-3 tile of the lane it last came down.
            wc = self._opponent_wincon_due()
            if wc is not None:
                x, y = self._cannon_spot(wc)
                a = view.place(hand["Cannon"], x, y)
                if a:
                    out.append(Cand(a, "cannon_preplace", True))
        if e >= 9.0 and not out:
            # Leaking: the cheapest troop at the back (not the Hog, not a spell).
            troops = sorted((s for s in view.playable if not s.info.spell
                             and card_key(s.info.row) != "HogRider"), key=lambda s: s.cost)
            for s in troops:
                key = card_key(s.info.row)
                if s.info.building:
                    a = view.place(s, W / 2, 10500)
                elif tank_lane is not None and key in ("Musketeer", "Knight", "IceGolemite"):
                    inward = 1.0 if tank_lane == 0 else -1.0
                    x, y = ((LANE_X[tank_lane] + inward * 2500.0, 4500.0) if key == "Musketeer"
                            else (LANE_X[tank_lane], 9000.0))
                    a = view.place(s, x, y)
                else:
                    a = view.place(s, LANE_X[safe_lane], 1500)
                if a:
                    out.append(Cand(a, "leak_" + card_key(s.info.row), True))
                    break
            if not out:
                a = B.leak_guard(view)
                if a:
                    out.append(Cand(a, "leak", True))
        if out:
            out.append(Cand(0, "wait", False))
        return out

    def _opponent_wincon_due(self):
        """The lane of the opponent's last building-targeter play if that card is back
        in its hand (by the tracked cycle), else None."""
        if self.tracker is None or not self.on("cycle_track"):
            return None
        from crsim.card_data_all import CARDS
        from crsim.battle import resolve_card_row
        for t, k, x, y in reversed(self.tracker.history):
            try:
                row = resolve_card_row(k)
            except Exception:
                row = k
            if (CARDS.get(row) or {}).get("target_only_buildings") and (CARDS.get(row) or {}).get("speed"):
                if self.tracker.out_of_hand(k):
                    return None
                return 0 if x < W / 2 else 1
        return None

    # -- the search layer -------------------------------------------------------------------

    def _search(self, view, cands, ctx):
        t0 = time.perf_counter()
        env = getattr(ctx, "_env", None)
        if env is None or env.bridge is None:
            return cands[0].action
        seen, picks = set(), []
        for c in cands:
            if c.action in seen:
                continue
            seen.add(c.action)
            picks.append(c)
            if len(picks) >= self.search_k:
                break
        if 0 not in seen:
            picks.append(Cand(0, "wait", False))
        if len(picks) == 1:
            return picks[0].action
        best, best_score = cands[0].action, None
        for rank, c in enumerate(picks):
            score = self._rollout(env, ctx.team, c.action) - 0.25 * rank   # prior: rule order
            if best_score is None or score > best_score:
                best, best_score = c.action, score
        self.search_ms.append((time.perf_counter() - t0) * 1000.0)
        return best

    def _rollout(self, env, team, action):
        """Score of ``action`` after ``horizon`` ticks on a fork (higher is better)."""
        them = 1 - team
        fork = env.bridge.fork()
        battle = fork.battle
        start = self._score_state(battle, team)
        opp_elixir = self._opp_elixir()
        if action:
            slot, tile, gx, gy = env.decode_action(action, team)
            card = fork.get_hand(team)[slot]
            if card is None or not battle.play_card(team, card, gx, gy):
                return -1e9
        hog_answer = None
        if self.tracker is not None:
            ih = self.tracker.counters_in_hand()
            if ih:
                key = ih[0]
                if _cost(key) <= opp_elixir + 0.5:
                    hog_answer = key
        answered = False
        for t in range(self.horizon):
            battle.step()
            if battle.game_over:
                break
            if hog_answer and not answered and t % 5 == 0:
                hog = self._crossing_hog(battle, team)
                if hog is not None:
                    answered = True
                    self._model_answer(battle, them, hog_answer, hog)
                    opp_elixir -= _cost(hog_answer)
        end = self._score_state(battle, team)
        return self._value(start, end, team) - 0.0 * opp_elixir

    @staticmethod
    def _crossing_hog(battle, team):
        for u in battle.units:
            if u.side == team and not u.dead and u.card == "HogRider":
                y = u.entity.y if team == 0 else H - u.entity.y
                if y > RIVER_Y:
                    return u
        return None

    def _model_answer(self, battle, them, key, hog):
        """The opponent model's counter to a crossing Hog: a building in the
        centre, a troop in front of the Hog, a swarm on it (game coordinates)."""
        hx, hy = hog.entity.x, hog.entity.y
        if _is_building_card(key):
            x, y = 9000 + (-1000 if hx < 9000 else 1000), (21500 if them == 1 else 10500)
        else:
            dy = 2000 if them == 1 else -2000
            x, y = hx, hy + dy
        try:
            battle._spawn(them, key, int(x), int(y), level=self.level)
        except Exception:
            pass

    def _score_state(self, battle, team):
        towers = {0: [0.0, 0.0], 1: [0.0, 0.0]}
        crowns = (battle.crowns(0), battle.crowns(1))
        units = {0: 0.0, 1: 0.0}
        for u in battle.units:
            if u.dead or u.hp is None:
                continue
            if u.kind in ("princess", "king"):
                towers[u.side][0] += u.hp.hit_points / max(u.hp.maximum, 1)
                continue
            frac = u.hp.hit_points / max(u.hp.maximum, 1)
            units[u.side] += B.unit_value(u.card) * frac
        return {"towers": towers, "crowns": crowns, "units": units,
                "elixir": battle.sides[team].elixir / 10000.0}

    @staticmethod
    def _value(start, end, team):
        them = 1 - team
        dealt = start["towers"][them][0] - end["towers"][them][0]
        taken = start["towers"][team][0] - end["towers"][team][0]
        crowns = (end["crowns"][team] - start["crowns"][team]) - (end["crowns"][them] - start["crowns"][them])
        units = (end["units"][team] - start["units"][team]) - (end["units"][them] - start["units"][them])
        return 12.0 * (dealt - taken) + 6.0 * crowns + units + end["elixir"] - start["elixir"]

    # -- reporting ------------------------------------------------------------------------------

    def speed(self):
        d = np.array(self.decision_ms or [0.0])
        s = np.array(self.search_ms or [0.0])
        return {"decisions": len(self.decision_ms), "mean_ms": float(d.mean()),
                "p95_ms": float(np.percentile(d, 95)), "searches": len(self.search_ms),
                "search_mean_ms": float(s.mean())}


def make_expert(mode="cheap", **kw):
    return Hog28Expert(mode=mode, **kw)
