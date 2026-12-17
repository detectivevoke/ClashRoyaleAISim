"""PUCT search over the searching team's plays on exact forks (AlphaZero-style).

``run(env, team, evaluator=None, budget=64, config=None, seed=None)`` searches
the live ``CrsimEnv``'s current position for ``team`` and returns a
:class:`SearchResult`: the root candidate actions (the env's flat ids, 0 = wait),
their visit counts (the policy target), the chosen action, the root value and
the wall time. It never steps the live env.

**Tree.** Nodes are the searching team's decision points, ``node_ticks`` apart
(default 10 ticks = 0.5 s of game time). An edge is one candidate play (or
wait); following it plays the card on the simulation's fork
(``Battle.play_card``, the env's own legal path) and steps the fork to the next
decision point while the opponent model acts. Depth is capped (``max_depth``),
then the leaf is evaluated. Selection is PUCT
(``Q + c_puct * P * sqrt(N_parent) / (1 + N)``) with virtual loss, so
``leaf_batch`` leaves are collected and evaluated in one ``evaluate`` call.

**Candidates** (pruning). The 2.8 Hog rules layer
(``experts.hog28.Hog28Expert.candidates``) proposes its ordered plays; per
playable card the generator adds a few rule-chosen tiles (in front of the most
urgent threat, the Cannon pull spot, the bridges for the win condition, the back
for cycle cards, the best spell target); plus wait. ~8-20 per node. The rules'
order becomes the default prior.

**Hidden information** (determinisation, information-set style). Every
simulation forks the true root, then overwrites what the searcher cannot know:
the opponent's elixir becomes the public estimate plus noise; its hand becomes
the cards it has been *seen* to play that are not among its last 4 plays (an
8-card deck holds those 4 in the queue), plus unseen slots sampled from the
meta-deck card pool; its cycle follows the seen order. The opponent model plays
only from that sampled hand and elixir; it plays through the engine's own play
path without touching the side's real hand (``_mirror_replay``, which skips the
hand and elixir gates), and appends each play to the fork's public play log.
Nothing the true opponent holds is read.

**Opponent model** (scripted, our perspective): answer a crossing
building-targeter with a Hog counter from the sampled hand (building in the
centre, troop in front, swarm on top); otherwise answer an advanced troop with
the cheapest troop; send its own building-targeter at the bridge with spare
elixir; spend at 9+ elixir.

**Evaluator** interface (shared with the learner's net, ``crsim.rl.az``)::

    evaluate(batch) -> [(priors, value), ...]
    batch: [(obs, candidates), ...]  obs = env._encode(fork snapshot, team)
    priors aligned with candidates (sum 1); value in [-1, 1] for ``team``

Each batch item is a :class:`Leaf` (a tuple subclass) that also carries the
fork and the rules prior, which :class:`RolloutEvaluator` (the default: rules
prior + a short scripted rollout's value) reads; a net evaluator ignores them.

**Parallel.** :class:`ParallelSearch` keeps ``workers`` processes, each holding a
bit-exact replica of the battle that it keeps in sync from the public play log
(the engine is deterministic: same seed + same plays at the same ticks = same
state, checked at every search). Each worker runs ``budget / workers``
simulations with its own seed (root parallelism); visits are summed.
"""

import copy
import math
import os
import time
from collections import namedtuple
from dataclasses import dataclass

import numpy as np

from crsim import env as _env
from crsim.card_data_all import cost as _card_cost
from crsim.rl import bots as B
from crsim.rl import leaf_values
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

W, H_ = B.W, B.H
RIVER_Y = B.RIVER_Y
LANE_X = B.LANE_X

#: Leaf scores that keep the hand-set one but price the units by ``leaf_values``.
PRICED = ("cost", "pro")


@dataclass
class SearchConfig:
    node_ticks: int = 10          # game time between tree decision points (0.5 s)
    max_depth: int = 2            # tree plies below the root
    leaf_batch: int = 8           # leaves per evaluate() call (virtual loss)
    c_puct: float = 1.5
    virtual_loss: float = 1.0
    max_candidates: int = 16
    rollout_ticks: int = 40       # RolloutEvaluator: scripted continuation (2 s)
    value_scale: float = 6.0      # RolloutEvaluator: tanh(score / scale)
    elixir_noise: float = 1.0     # determinisation: sd of the opponent elixir sample
    wait_prior: float = 0.6       # rules prior weight of "wait" when the rules want a play
    temperature: float = 0.0      # 0: most-visited root action; >0: sample visits^(1/T)
    event_nodes: bool = False     # branch at the next event instead of every node_ticks
    min_node_ticks: int = 4       # event nodes: at least this far apart (0.2 s)
    max_node_ticks: int = 100     # event nodes: at most this far apart (5 s)
    score: str = "basic"          # leaf score: "basic" (towers/units/elixir), "strategic", "lead", "cost", "pro"
    unit_weight: float = 1.0      # leaf score: worth of the troops on the board (1: their elixir)
    root_noise: float = 0.0       # self-play exploration: weight of Dirichlet noise on root priors
    noise_alpha: float = 0.3      # Dirichlet concentration of that noise
    opponent: str = "script"      # who plays the sampled opponent: "script", "habits" or "pro" (rl.opponent)


def config_from_spec(spec):
    """``"rollout_ticks=120,event_nodes=1,score=strategic"`` -> SearchConfig
    (``+`` also separates fields, for comma-separated lists of players)."""
    cfg = SearchConfig()
    for part in (spec or "").replace("+", ",").split(","):
        if not part:
            continue
        key, _, val = part.partition("=")
        cur = getattr(cfg, key)
        if isinstance(cur, bool):
            val = val not in ("0", "false", "False", "")
        elif isinstance(cur, int):
            val = int(val)
        elif isinstance(cur, float):
            val = float(val)
        setattr(cfg, key, val)
    return cfg


SearchResult = namedtuple("SearchResult", ("actions", "visits", "chosen", "root_value",
                                           "priors", "sims", "ms"))


class Leaf(tuple):
    """``(obs, candidates)`` plus what the default evaluator needs."""

    def __new__(cls, obs, candidates, fork=None, team=0, rule_priors=None, model=None,
                root_score=None):
        self = tuple.__new__(cls, (obs, candidates))
        self.fork, self.team, self.rule_priors = fork, team, rule_priors
        self.model, self.root_score = model, root_score
        return self


# -- determinisation and the opponent model ---------------------------------------------

OPPONENTS = ("script", "habits", "pro", "sharp", "snipe")


def _meta_pool():
    from crsim.rl.decks import META_DECKS
    counts = {}
    for d in META_DECKS:
        for c in d.cards:
            k = H.card_key(c)
            counts[k] = counts.get(k, 0) + 1
    return counts


_POOL = None
_DECKS = None


def _known_decks():
    """(name, frozenset of card keys) for every meta deck, ladder deck
    (``rl/data/ladder_decks.json``) and Hog-counter bot deck, one row per card set."""
    import json
    from crsim.rl.decks import META_DECKS
    out = [(d.name, frozenset(H.card_key(c) for c in d.cards)) for d in META_DECKS]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ladder_decks.json")
    if os.path.exists(path):
        with open(path) as fh:
            for d in json.load(fh)["decks"]:
                out.append((d["name"], frozenset(H.card_key(c) for c in d["cards"])))
    try:
        from crsim.rl.experts import counters
        for name, spec in counters.COUNTER_DECKS.items():
            out.append(("counter deck " + name, frozenset(H.card_key(c) for c in spec[0])))
    except Exception:
        pass
    unique, keys_seen = [], set()
    for name, keys in out:
        if keys not in keys_seen:
            keys_seen.add(keys)
            unique.append((name, keys))
    return unique


class _Blind(list):
    """Known decks minus those like ``without`` = (card keys, shared); ``pro_prior`` drops them too."""
    without = None


def forget_deck(cards, shared=6):
    """Drop every known deck sharing ``shared`` or more cards with ``cards`` from this
    process's guesses, so an evaluation can face a deck the opponent model was never told."""
    global _DECKS
    keys = {H.card_key(c) for c in cards}
    _DECKS = _Blind((n, k) for n, k in _known_decks() if len(k & keys) < shared)
    _DECKS.without = frozenset(keys), shared


def infer_decks(seen, top=None):
    """The opponent's likely decks from the cards ``seen`` (card keys): a posterior over
    the known meta decks, ``[(name, prob, keys), ...]`` best first. A deck holding all
    the seen cards scores exp(2 * shared); each seen card it lacks costs exp(-4). Empty
    when nothing has been seen or no known deck explains at least all but one card."""
    global _DECKS
    if _DECKS is None:
        _DECKS = _known_decks()
    seen = set(seen)
    if not seen:
        return []
    rows = []
    for name, keys in _DECKS:
        shared = len(seen & keys)
        missing = len(seen - keys)
        if missing > 1 or shared == 0:
            continue
        rows.append((name, math.exp(2.0 * shared - 4.0 * missing), keys))
    total = sum(w for _, w, _ in rows)
    if not total:
        return []
    rows = sorted(((n, w / total, k) for n, w, k in rows), key=lambda r: -r[1])
    return rows[:top] if top else rows


def _cost(card):
    try:
        c = float(_card_cost(card))
    except Exception:
        return 3.0
    return c if c < 20 else 3.0


_SPELLS = None


def _is_spell(card):
    global _SPELLS
    if _SPELLS is None:
        from crsim.battle import SPELL_CARDS
        _SPELLS = SPELL_CARDS
    return card in _SPELLS or card in ("Fireball", "Log", "FireballSpell", "LogProjectileRolling")


class OpponentModel:
    """One determinisation of the opponent: a sampled hand, cycle and elixir,
    and a scripted policy that plays from them (our perspective coordinates)."""

    def __init__(self, tracker, team, rng, cfg, level=11):
        global _POOL
        if _POOL is None:
            _POOL = _meta_pool()
        self.team, self.them = team, 1 - team
        self.level = level
        history = [] if tracker is None else tracker.history
        recent = [k for _, k, _, _ in history[-4:]]
        seen = [] if tracker is None else tracker.seen()
        in_hand = [k for k in seen if k not in recent]
        if len(in_hand) > 4:
            idx = rng.choice(len(in_hand), size=4, replace=False)
            in_hand = [in_hand[int(i)] for i in sorted(idx)]
        pool = [(k, n) for k, n in sorted(_POOL.items()) if k not in seen]
        unknown = []
        need = 4 - len(in_hand)
        guesses = infer_decks(seen) if need > 0 else []
        if guesses:
            # Deck inference: sample one known deck by its posterior and fill the unseen
            # hand slots from its cards the opponent has not played yet.
            pick = guesses[int(rng.choice(len(guesses), p=[g[1] for g in guesses]))]
            rest = sorted(k for k in pick[2] if k not in seen)
            if rest:
                idx = rng.choice(len(rest), size=min(need, len(rest)), replace=False)
                unknown = [rest[int(i)] for i in idx]
            pool = [(k, n) for k, n in pool if k not in unknown]
        if pool and len(in_hand) + len(unknown) < 4:
            p = np.array([n for _, n in pool], dtype=float)
            idx = rng.choice(len(pool), size=min(4 - len(in_hand) - len(unknown), len(pool)),
                             replace=False, p=p / p.sum())
            unknown = unknown + [pool[int(i)][0] for i in idx]
        self.hand = in_hand + unknown
        self.queue = list(recent)
        est = 5.0 if tracker is None else tracker.elixir
        self.elixir = float(min(max(est + rng.normal(0.0, cfg.elixir_noise), 0.0), 10.0))
        self.last_tick = None

    # coordinates: ours -> the game's
    def _game(self, x, y):
        if self.team == 1:
            return W - x, H_ - y
        return x, y

    def _ours(self, x, y):
        if self.team == 1:
            return W - x, H_ - y
        return x, y

    def regen(self, battle):
        t = battle.tick
        if self.last_tick is not None and t > self.last_tick:
            rate = 3.0 if t >= 4800 else (2.0 if t >= 2400 else 1.0)
            self.elixir = min(10.0, self.elixir + (t - self.last_tick) / 20.0 / 2.8 * rate)
        self.last_tick = t

    def play(self, battle, card, x, y):
        """Play ``card`` at our-perspective (x, y) through the engine's play path,
        without the side's real hand or elixir. Returns True if placed."""
        gx, gy = self._game(x, y)
        gx, gy = int(gx), int(gy)
        battle._mirror_replay = True
        battle._mirror_replay_level = self.level
        try:
            ok = bool(battle.play_card(self.them, card, gx, gy))
        except Exception:
            ok = False
        finally:
            battle._mirror_replay = False
            battle._mirror_replay_level = None
        if ok:
            battle.plays.append((battle.time_ms, self.them, card, gx, gy))
            self.elixir -= _cost(card)
            if card in self.hand:
                self.hand.remove(card)
                if self.queue:
                    self.hand.append(self.queue.pop(0))
                self.queue.append(card)
        return ok

    def act(self, battle):
        """One opponent decision on the fork (called every few ticks); True if it played."""
        n = len(battle.plays)
        self._act(battle)
        return len(battle.plays) != n

    def _act(self, battle):
        self.regen(battle)
        if not self.hand or battle.game_over:
            return
        ours = []          # our units in our perspective
        for u in battle.units:
            if u.dead or u.hp is None or u.side != self.team or u.kind in ("princess", "king"):
                continue
            x, y = self._ours(u.entity.x, u.entity.y)
            ours.append((u, x, y))
        affordable = [c for c in self.hand if _cost(c) <= self.elixir + 1e-6]
        if not affordable:
            return
        # 1. A building-targeter across the river: the Hog counter.
        for u, x, y in sorted(ours, key=lambda r: -r[2]):
            if y < RIVER_Y - 500:
                continue
            stats = _env._ALL_CARDS.get(u.card) or {}
            if stats.get("target_only_buildings"):
                counters = [c for c in affordable if H.is_hog_counter(c)]
                if counters:
                    c = min(counters, key=_cost)
                    if H._is_building_card(c):
                        tx, ty = W / 2 + (-1000 if x < W / 2 else 1000), H_ - 10500
                    elif c in H.LOG_SWARMS or c in ("SkeletonArmy", "GoblinGang", "Goblins",
                                                    "MinionHorde", "Minions"):
                        tx, ty = x, y + 1200
                    else:
                        tx, ty = x, y + 2000
                    if self.play(battle, c, tx, min(ty, H_ - 1500)):
                        return
            # 2. Any advanced troop: the cheapest troop in front of it.
            if y > RIVER_Y + 2000 and u.kind != "building":
                troops = [c for c in affordable if not _is_spell(c)]
                if troops:
                    c = min(troops, key=_cost)
                    if self.play(battle, c, x, min(y + 2000, H_ - 1500)):
                        return
            break
        # 3. Spend: a building-targeter at the bridge, or the priciest troop at the back.
        if self.elixir >= 8.5:
            troops = [c for c in affordable if not _is_spell(c) and not H._is_building_card(c)]
            if troops:
                c = max(troops, key=_cost)
                lane = 0 if battle.tick % 2 else 1
                stats = _env._ALL_CARDS.get(c) or {}
                y = H_ - 14500 if stats.get("target_only_buildings") or _cost(c) <= 4 else H_ - 1500
                self.play(battle, c, LANE_X[lane], y)


def determinise(fork, team, tracker, rng, cfg, level=11):
    """Overwrite the fork's hidden opponent state with one sample; return the model."""
    if cfg.opponent == "script":
        model = OpponentModel(tracker, team, rng, cfg, level)
    elif cfg.opponent in OPPONENTS:
        from crsim.rl import opponent
        if cfg.opponent == "sharp":
            from crsim.rl.opponent_sharp import SharpModel as cls
        elif cfg.opponent == "snipe":
            from crsim.rl.opponent_sharp import SnipeModel as cls
        else:
            cls = opponent.HabitModel if cfg.opponent == "habits" else opponent.ProModel
        model = cls(tracker, team, rng, cfg, level)
    else:
        raise ValueError("opponent must be one of %s, not %r" % (", ".join(OPPONENTS), cfg.opponent))
    side = fork.battle.sides[1 - team]
    side.elixir = int(round(model.elixir * 10000))
    model.last_tick = fork.battle.tick
    model.started = model.elixir               # for decision_exposed, ``paid``
    return model


# -- candidates and the rules prior -----------------------------------------------------

def _shell(env, bridge):
    """A shallow env over ``bridge`` so env._encode / masks / contexts work on a fork."""
    fake = copy.copy(env)
    fake.bridge = bridge
    fake._last_masks = {}
    fake._units_dropped = 0
    return fake


def encode(env, bridge, team):
    fake = _shell(env, bridge)
    obs = fake._encode(bridge.snapshot(), team)
    return obs, _env.PolicyContext(fake, team)


def candidates(expert, obs, ctx, cfg):
    """(actions, rules prior) at one node: rule plays, rule tiles per card, wait."""
    mask = obs["action_mask"]
    if not mask[1:].any():
        return np.array([0], dtype=np.int64), np.array([1.0], dtype=np.float32)
    e = copy.copy(expert)
    e.tracker = None
    e.pending = expert.pending
    e._track(ctx)
    view = B.View(obs, mask, ctx)
    e._levels(obs)
    rules = e.candidates(view)
    acts, weights = [], []

    def add(a, w):
        a = int(a)
        if a and mask[a] and a not in acts and len(acts) < cfg.max_candidates:
            acts.append(a)
            weights.append(w)

    rank = 0
    for c in rules:
        if c.action:
            add(c.action, 2.0 * math.exp(-0.7 * rank))
            rank += 1
    if expert.features != frozenset(H.FEATURES):
        # Coverage: the plays of the mechanisms the rules player has off by default
        # (pig push, predictive Log, 4-3 Cannon, kite tiles...) join at a low prior.
        full = copy.copy(e)
        full.features = frozenset(H.FEATURES)
        for c in full.candidates(view):
            if c.action:
                add(c.action, 0.3)
    threats = [g for g in view.threat_groups() if view.defence_value(g) < 0.9 * g.value]
    for s in view.playable:
        info = s.info
        key = H.card_key(info.row)
        spots = []
        if info.spell:
            if info.damage_spell:
                v, x, y = view.best_spell_target(info)
                if v > 0:
                    if key == "Log":
                        # Own half only, then it rolls 10.1 tiles (H.LOG_RANGE).
                        start = min(max(y - 1500.0, 500.0), H.LOG_OWN_MAX_Y)
                        if y - start > H.LOG_RANGE - 500.0:
                            continue
                        y = start
                    spots.append((x, y))
        elif info.building:
            lane = threats[0].lane if threats else 0
            inward = 1.0 if lane == 0 else -1.0
            spots.append((W / 2 - inward * 1000.0, 10500.0))
        elif info.wincon:
            spots += [(LANE_X[0], B.BRIDGE_Y), (LANE_X[1], B.BRIDGE_Y)]
        else:
            if threats:
                g = threats[0]
                spots.append((g.front_x, max(g.front_y - 2000.0, 2500.0)))
            spots.append((LANE_X[1 - view.weak_lane()], 1500.0))
        for x, y in spots:
            add(view.place(s, x, y), 0.3)
    wait_w = cfg.wait_prior if rank else 2.0
    if rules and rules[0].action == 0:
        wait_w = 2.0
    acts.insert(0, 0)
    weights.insert(0, wait_w)
    w = np.array(weights, dtype=np.float64)
    return np.array(acts, dtype=np.int64), (w / w.sum()).astype(np.float32)


# -- evaluators -------------------------------------------------------------------------

class RolloutEvaluator:
    """Default leaf evaluator: the rules prior, and the value of a short scripted
    continuation (the opponent model acts, our side holds) as
    ``tanh(score / value_scale)``, score = 12 x crown-tower HP fraction swing +
    6 x crowns + unit value + elixir, relative to the root."""

    def __init__(self, config=None):
        self.cfg = config or SearchConfig()

    def evaluate(self, batch):
        out = []
        for item in batch:
            obs, cands = item[0], item[1]
            priors = getattr(item, "rule_priors", None)
            if priors is None:
                priors = np.full(len(cands), 1.0 / max(len(cands), 1), dtype=np.float32)
            fork = getattr(item, "fork", None)
            if fork is None:
                out.append((priors, 0.0))
                continue
            battle = fork.battle
            model = item.model
            for t in range(self.cfg.rollout_ticks):
                if battle.game_over:
                    break
                if model is not None and t % 5 == 0:
                    model.act(battle)
                battle.step()
            out.append((priors, leaf_value(battle, item.team, item.root_score, self.cfg, model)))
        return out


def score_state(battle, team):
    """The amounts a leaf is compared with; "worth": the units as each of PRICED values them."""
    state = H.Hog28Expert._score_state(None, battle, team)
    state["worth"] = {score: leaf_values.units(battle, score) for score in PRICED}
    return state


def strategic_terms(battle, team, model):
    """Long-game terms (elixir-equivalents) a 4 s score cannot see: the elixir lead
    over the opponent's (modelled) elixir, our Hog's place in our cycle, and the
    Hog counters the opponent is believed to hold."""
    if model is None:
        return 0.0
    side = battle.sides[team]
    mine = side.elixir / 10000.0
    lead = 0.5 * (mine - model.elixir)
    hand = [H.card_key(c or "") for c in [
        (side.deck[i].name if i >= 0 else None) for i in side.hand.slots]]
    queue = [H.card_key(side.deck[i].name) for i in side.hand.queue]
    if "HogRider" in hand:
        cycle = 1.0
    elif queue and queue[0] == "HogRider":
        cycle = 0.5
    else:
        cycle = 0.0
    counters = sum(1 for c in model.hand if H.is_hog_counter(c))
    hog_room = cycle * (1.0 if counters == 0 else -0.5 * counters)
    return lead + cycle + hog_room


def leaf_value(battle, team, root_score, cfg, model=None):
    if battle.game_over:
        if battle.winner is None:
            return 0.0
        return 1.0 if battle.winner == team else -1.0
    end = H.Hog28Expert._score_state(None, battle, team)
    if cfg.score in PRICED:                    # the same score with other unit values
        root_score = {**root_score, "units": root_score["worth"][cfg.score]}
        end["units"] = leaf_values.units(battle, cfg.score)
    v = H.Hog28Expert._value(root_score, end, team)
    if cfg.unit_weight != 1.0:
        gained = [end["units"][s] - root_score["units"][s] for s in (team, 1 - team)]
        v += (cfg.unit_weight - 1.0) * (gained[0] - gained[1])
    if cfg.score == "strategic" and model is not None:
        v += strategic_terms(battle, team, model) - root_score.get("strategic", 0.0)
    if cfg.score == "lead" and model is not None:
        # "basic" books what they play as their gain; this also books what they paid for it.
        v -= model.elixir - root_score["their_elixir"]
    if cfg.score == "pro":                     # fitted to the difference of both sides' elixir
        weight = leaf_values.pro_table()["elixir"]
        v += (weight - 1.0) * (end["elixir"] - root_score["elixir"])
        if model is not None and "their_elixir" in root_score:
            v -= weight * (model.elixir - root_score["their_elixir"])
    if "care" in root_score:
        from crsim.rl import decision_exposed
        v += decision_exposed.worth(battle, team, root_score, model)
    v = float(math.tanh(v / cfg.value_scale))
    if root_score.get("bell"):
        from crsim.rl import decision_bell
        v = decision_bell.blend(battle, team, v)
    return v


# -- the tree -----------------------------------------------------------------------------

class Node:
    __slots__ = ("actions", "priors", "N", "W", "children", "expanded", "vl")

    def __init__(self):
        self.actions = None
        self.priors = None
        self.N = None
        self.W = None
        self.children = {}
        self.expanded = False
        self.vl = None

    def expand(self, actions, priors):
        self.actions = np.asarray(actions, dtype=np.int64)
        p = np.asarray(priors, dtype=np.float64)
        p = np.maximum(p, 1e-6)
        self.priors = p / p.sum()
        self.N = np.zeros(len(actions), dtype=np.float64)
        self.W = np.zeros(len(actions), dtype=np.float64)
        self.vl = np.zeros(len(actions), dtype=np.float64)
        self.expanded = True

    def select(self, c_puct):
        n = self.N + self.vl
        q = np.where(n > 0, (self.W - self.vl) / np.maximum(n, 1e-9), 0.0)
        u = c_puct * self.priors * math.sqrt(max(n.sum(), 1.0)) / (1.0 + n)
        return int(np.argmax(q + u))


def _apply(env, fork, team, action):
    if not action:
        return True
    slot, tile, gx, gy = env.decode_action(action, team)
    card = fork.get_hand(team)[slot]
    if card is None:
        return False
    try:
        return bool(fork.battle.play_card(team, card, gx, gy))
    except Exception:
        return False


def _advance(fork, model, ticks):
    battle = fork.battle
    for t in range(ticks):
        if battle.game_over:
            return
        if model is not None and t % 5 == 0:
            model.act(battle)
        battle.step()


def _event_state(battle, team):
    side = battle.sides[team]
    whole = side.elixir // 10000
    sides = tuple(sorted((u.id, (u.entity.y > RIVER_Y)) for u in battle.units
                         if not u.dead and u.kind not in ("princess", "king", "building")))
    towers = tuple(sorted((u.side, u.kind, getattr(u, "slot", None),
                           -1 if u.hp is None else u.hp.hit_points)
                          for u in battle.units if u.kind in ("princess", "king")))
    return whole, sides, towers


def _advance_events(fork, model, team, cfg):
    """Step to the next event: our elixir reaches a card's cost, the opponent plays,
    a troop crosses the river, a crown tower takes damage (min/max node ticks)."""
    battle = fork.battle
    costs = set()
    for i in battle.sides[team].hand.slots:
        if i >= 0:
            costs.add(int(round(_cost(battle.sides[team].deck[i].name))))
    whole0, sides0, towers0 = _event_state(battle, team)
    for t in range(cfg.max_node_ticks):
        if battle.game_over:
            return
        played = model is not None and t % 5 == 0 and model.act(battle)
        battle.step()
        if t + 1 < cfg.min_node_ticks:
            continue
        if played:
            return
        whole, sides, towers = _event_state(battle, team)
        if whole != whole0 and whole in costs:
            return
        if towers != towers0:
            return
        ids0 = dict(sides0)
        if any(ids0.get(i, s) != s for i, s in sides):
            return


class Searcher:
    """One process's tree search over a root bridge."""

    def __init__(self, env, team, expert, evaluator=None, config=None):
        self.env, self.team, self.expert = env, team, expert
        self.cfg = config or SearchConfig()
        self.evaluator = evaluator or RolloutEvaluator(self.cfg)

    def _leaf(self, fork, model, root_score):
        obs, ctx = encode(self.env, fork, self.team)
        acts, pri = candidates(self.expert, obs, ctx, self.cfg)
        return Leaf(obs, acts, fork, self.team, pri, model, root_score)

    def search(self, root_bridge, budget, seed=None, root=None):
        cfg = self.cfg
        rng = _seeded_rng(seed)
        tracker = self.expert.tracker
        level = self.expert.level
        root_score = score_state(root_bridge.battle, self.team)
        if cfg.score == "strategic":
            base_model = OpponentModel(tracker, self.team, _seeded_rng(seed), cfg, level)
            base_model.elixir = 5.0 if tracker is None else tracker.elixir
            root_score["strategic"] = strategic_terms(root_bridge.battle, self.team, base_model)
        root_score["their_elixir"] = 5.0 if tracker is None else tracker.elixir
        if root is None:
            root = Node()
            fork = root_bridge.fork()
            model = determinise(fork, self.team, tracker, rng, cfg, level)
            leaf = self._leaf(fork, model, root_score)
            (pri, _), = self.evaluator.evaluate([leaf])
            root.expand(leaf[1], pri)
            if cfg.root_noise > 0 and len(root.actions) > 1:
                # AlphaZero root exploration: lets self-play try moves the net rates low.
                eta = rng.dirichlet(np.full(len(root.actions), cfg.noise_alpha))
                root.priors = (1.0 - cfg.root_noise) * root.priors + cfg.root_noise * eta
        sims = 0
        root_values = []
        while sims < budget:
            batch, paths = [], []
            for _ in range(min(cfg.leaf_batch, budget - sims)):
                fork = root_bridge.fork()
                model = determinise(fork, self.team, tracker, rng, cfg, level)
                node, path, depth = root, [], 0
                terminal = None
                while node.expanded and depth <= cfg.max_depth:
                    i = node.select(cfg.c_puct)
                    node.vl[i] += cfg.virtual_loss
                    path.append((node, i))
                    a = int(node.actions[i])
                    _apply(self.env, fork, self.team, a)
                    if cfg.event_nodes:
                        _advance_events(fork, model, self.team, cfg)
                    else:
                        _advance(fork, model, cfg.node_ticks)
                    child = node.children.get(a)
                    if child is None:
                        child = node.children[a] = Node()
                    node = child
                    depth += 1
                    if fork.battle.game_over:
                        terminal = leaf_value(fork.battle, self.team, root_score, cfg, model)
                        break
                if terminal is not None or depth > cfg.max_depth:
                    v = terminal if terminal is not None else None
                    if v is None:
                        # Depth cap: value only (no expansion).
                        leaf = self._leaf(fork, model, root_score)
                        batch.append(leaf)
                        paths.append((path, None))
                    else:
                        self._backup(path, v)
                        root_values.append(v)
                    sims += 1
                    continue
                batch.append(self._leaf(fork, model, root_score))
                paths.append((path, node))
                sims += 1
            if batch:
                results = self.evaluator.evaluate(batch)
                for (path, node), leaf, (pri, v) in zip(paths, batch, results):
                    if node is not None and not node.expanded:
                        node.expand(leaf[1], pri)
                    self._backup(path, float(v))
                    root_values.append(float(v))
        return root, (float(np.mean(root_values)) if root_values else 0.0), sims

    def _backup(self, path, v):
        cfg = self.cfg
        for node, i in path:
            node.vl[i] -= cfg.virtual_loss
            node.N[i] += 1
            node.W[i] += v


def _choose(actions, visits, priors, cfg, rng):
    if visits.sum() <= 0:
        return int(actions[int(np.argmax(priors))])
    if cfg.temperature and cfg.temperature > 0:
        p = visits ** (1.0 / cfg.temperature)
        p = p / p.sum()
        return int(actions[int(rng.choice(len(actions), p=p))])
    best = np.flatnonzero(visits == visits.max())
    return int(actions[best[int(np.argmax(priors[best]))]])


def _rules_expert(env, team):
    e = H.Hog28Expert()
    ctx = env._contexts[team] if hasattr(env, "_contexts") else _env.PolicyContext(env, team)
    e._track(ctx)
    return e


def run(env, team, evaluator=None, budget=64, config=None, seed=None, expert=None):
    """Search the live env's position for ``team`` (see the module doc)."""
    t0 = time.perf_counter()
    cfg = config or SearchConfig()
    expert = expert or _rules_expert(env, team)
    s = Searcher(env, team, expert, evaluator, cfg)
    rng = _seeded_rng(seed)
    if budget <= 0:
        obs, ctx = encode(env, env.bridge, team)
        acts, pri = candidates(expert, obs, ctx, cfg)
        chosen = int(acts[int(np.argmax(pri))])
        visits = np.zeros(len(acts), dtype=np.int64)
        visits[list(acts).index(chosen)] = 1
        return SearchResult(acts, visits, chosen, 0.0, pri, 0, (time.perf_counter() - t0) * 1e3)
    root, value, sims = s.search(env.bridge, budget, seed=int(rng.integers(2 ** 31)))
    visits = root.N.astype(np.int64)
    chosen = _choose(root.actions, root.N, root.priors, cfg, rng)
    return SearchResult(root.actions, visits, chosen, value, root.priors.astype(np.float32), sims,
                        (time.perf_counter() - t0) * 1e3)


# -- a policy -------------------------------------------------------------------------------

class MCTSPolicy(_env.Policy):
    """The 2.8 Hog expert's rules with PUCT search at each decision.

    The rules run every env step. The search runs when the rules propose a play,
    and every ``decide_every`` steps when the HUD elixir is at least
    ``consider_elixir`` (a play may be worth more than waiting); otherwise the
    policy waits unsearched. ``budget`` 0 is the rules.
    ``workers`` > 1 spreads simulations over processes (:class:`ParallelSearch`).
    """

    name = "hog28_mcts"
    deck = H.HOG_DECK

    def __init__(self, budget=32, evaluator=None, config=None, workers=1, decide_every=4,
                 consider_elixir=7.0):
        self.budget = int(budget)
        self.evaluator = evaluator
        self.cfg = config or SearchConfig()
        self.workers = int(workers)
        self.decide_every = int(decide_every)
        self.consider_elixir = float(consider_elixir)
        self.expert = H.Hog28Expert()
        self.pool = None
        self.results = []
        self.reset(None)

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.rng = _seeded_rng(seed)
        self.step = 0
        self.decision_ms = []
        self.sims = []
        self.results = []

    def act(self, obs, mask, ctx):
        t0 = time.perf_counter()
        self.expert._track(ctx)
        self.step += 1
        if not mask[1:].any():
            return 0
        env = getattr(ctx, "_env", None)
        rule_action = self.expert.act(obs, mask, ctx)  # rules (+ its own state, stats)
        if self.budget <= 0 or env is None:
            self.decision_ms.append((time.perf_counter() - t0) * 1e3)
            return rule_action
        elixir = round(float(obs["scalars"][0]) * 10.0, 4)
        if rule_action == 0 and (self.step % self.decide_every or elixir < self.consider_elixir):
            # Nothing the rules want to play and no elixir to spare: wait, unsearched.
            self.decision_ms.append((time.perf_counter() - t0) * 1e3)
            return 0
        seed = int(self.rng.integers(2 ** 31))
        if self.workers > 1:
            if self.pool is None:
                self.pool = ParallelSearch(self.workers, self.cfg)
            res = self.pool.run(env, ctx.team, self.expert, self.budget, seed)
        else:
            res = run(env, ctx.team, self.evaluator, self.budget, self.cfg, seed, self.expert)
        self.results.append(res)
        self.sims.append(res.sims)
        a = int(res.chosen)
        if a and not mask[a]:
            a = 0
        self.decision_ms.append((time.perf_counter() - t0) * 1e3)
        return a

    def speed(self):
        d = np.array(self.decision_ms or [0.0])
        searched = [r.ms for r in self.results] or [0.0]
        return {"decisions": len(self.decision_ms), "mean_ms": float(d.mean()),
                "p95_ms": float(np.percentile(d, 95)), "searches": len(self.results),
                "search_mean_ms": float(np.mean(searched))}

    @property
    def events(self):
        return self.expert.events

    def close(self):
        if self.pool is not None:
            self.pool.close()
            self.pool = None


# -- root-parallel search over synced replicas ---------------------------------------------

def _replica_key(battle):
    import hashlib
    units = sorted((u.side, u.card, int(u.entity.x), int(u.entity.y),
                    -1 if u.hp is None else int(u.hp.hit_points)) for u in battle.units if not u.dead)
    digest = hashlib.sha1(repr(units).encode()).hexdigest()
    return (battle.tick, len(battle.plays), digest)


def _worker_main(conn, cfg):
    """Worker: keeps a replica of the env's battle, runs searches on request."""
    from crsim.bridge import Bridge
    env = None
    replica = None
    n_applied = 0
    while True:
        msg = conn.recv()
        kind = msg[0]
        if kind == "close":
            break
        if kind == "init":
            _, env_args, bridge_args = msg
            env = _env.CrsimEnv(**env_args)
            replica = Bridge(**bridge_args)
            n_applied = 0
            conn.send(("ok",))
            continue
        if kind == "search":
            _, plays, tick, key, team, tracker, level, budget, seed = msg
            battle = replica.battle
            # Sync: apply the public plays at their ticks, step to ``tick``.
            for entry in plays[n_applied:]:
                t_ms, side, card, x, y = entry[:5]
                while battle.time_ms < t_ms:
                    battle.step()
                battle.play_card(side, card, x, y)
            n_applied = len(plays)
            while battle.tick < tick:
                battle.step()
            if _replica_key(battle) != key:
                conn.send(("desync",))
                continue
            env.bridge = replica
            expert = H.Hog28Expert()
            expert.tracker = tracker
            expert.level = level
            s = Searcher(env, team, expert, None, cfg)
            root, value, sims = s.search(replica, budget, seed=seed)
            conn.send(("ok", root.actions, root.N, root.priors, value, sims))


class ParallelSearch:
    """Root-parallel search: ``workers`` processes with synced battle replicas."""

    def __init__(self, workers, config=None):
        import multiprocessing as mp
        self.cfg = config or SearchConfig()
        ctx = mp.get_context("spawn")
        self.conns, self.procs = [], []
        for _ in range(workers):
            a, b = ctx.Pipe()
            p = ctx.Process(target=_worker_main, args=(b, self.cfg), daemon=True)
            p.start()
            self.conns.append(a)
            self.procs.append(p)
        self.episode = None

    def _init(self, env):
        env_args = dict(decks=env.decks, frame_skip=env.frame_skip, tile_size=env.tile_size,
                        max_units=env.max_units, max_ticks=env.max_ticks,
                        start_cooldown=env.start_cooldown, elixir_obs=env.elixir_obs)
        setup = dict(decks=env.decks, slot_flags=env.slot_flags, levels=env.levels,
                     king_levels=env.king_levels, card_levels=env.card_levels,
                     tower_troops=env.tower_troops, tower_levels=env.tower_levels)
        if env.setup is not None:
            s = env.setup
            setup = dict(decks=s.decks, slot_flags=s.slot_flags, levels=s.levels,
                         king_levels=s.king_levels, card_levels=s.card_levels,
                         tower_troops=s.tower_troops, tower_levels=s.tower_levels)
        bridge_args = dict(seed=env._episode_seed, start_cooldown=env.start_cooldown, **setup)
        for c in self.conns:
            c.send(("init", env_args, bridge_args))
        for c in self.conns:
            c.recv()
        self.episode = (id(env.bridge), env._episode_seed)

    def run(self, env, team, expert, budget, seed):
        t0 = time.perf_counter()
        if self.episode != (id(env.bridge), env._episode_seed):
            self._init(env)
        battle = env.bridge.battle
        key = _replica_key(battle)
        n = len(self.conns)
        per = [budget // n + (1 if i < budget % n else 0) for i in range(n)]
        rng = _seeded_rng(seed)
        for i, c in enumerate(self.conns):
            c.send(("search", list(battle.plays), battle.tick, key, team, expert.tracker,
                    expert.level, per[i], int(rng.integers(2 ** 31))))
        replies = [c.recv() for c in self.conns]
        good = [r for r in replies if r[0] == "ok"]
        if not good:
            return run(env, team, None, budget, self.cfg, seed, expert)
        acts = [int(a) for a in good[0][1]]
        priors = np.asarray(good[0][3], dtype=np.float64)
        index = {a: k for k, a in enumerate(acts)}
        visits = np.zeros(len(acts), dtype=np.float64)
        vals, sims = [], 0
        for r in good:
            for a, nv in zip(r[1], r[2]):
                k = index.get(int(a))
                if k is not None:
                    visits[k] += nv
            vals.append(r[4])
            sims += r[5]
        acts = np.asarray(acts, dtype=np.int64)
        chosen = _choose(acts, visits, priors, self.cfg, rng)
        return SearchResult(acts, visits.astype(np.int64), chosen, float(np.mean(vals)),
                            np.asarray(priors, dtype=np.float32), sims,
                            (time.perf_counter() - t0) * 1e3)

    def close(self):
        for c in self.conns:
            try:
                c.send(("close",))
            except Exception:
                pass
        for p in self.procs:
            p.join(timeout=5)


# -- timing bench ------------------------------------------------------------------------------

def bench(budgets=(8, 32, 128, 512), workers=(1,), positions=4, seed=0, opponent="cb_minipekka"):
    """ms per search at ``positions`` mid-game positions (a rules game vs ``opponent``),
    per (budget, workers). Returns {(budget, workers): [ms, ...]}."""
    opp = B.make_bot(opponent)
    env = _env.CrsimEnv(decks=(H.HOG_DECK, opp.deck), opponent=opp, agent_team=0, strict=True)
    obs, _ = env.reset(seed=seed)
    ex = H.Hog28Expert()
    ex.reset(seed)
    pools = {w: ParallelSearch(w) for w in workers if w > 1}
    out = {}
    taken = 0
    try:
        for i in range(2400):
            a = ex.act(obs, obs["action_mask"], env._contexts[0])
            if (i >= 100 and i % 25 == 0 and obs["action_mask"][1:].any()
                    and obs["scalars"][0] * 10 >= 3):
                taken += 1
                for b in budgets:
                    for w in workers:
                        if w > 1:
                            r = pools[w].run(env, 0, ex, b, seed + i)
                        else:
                            r = run(env, 0, None, b, None, seed + i, ex)
                        out.setdefault((b, w), []).append(r.ms)
            if taken >= positions:
                break
            obs, _, term, trunc, _ = env.step(a)
            if term or trunc:
                break
    finally:
        for p in pools.values():
            p.close()
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="time PUCT searches")
    ap.add_argument("--budgets", default="8,32,128,512")
    ap.add_argument("--workers", default="1")
    ap.add_argument("--positions", type=int, default=4)
    args = ap.parse_args()
    res = bench(tuple(int(b) for b in args.budgets.split(",")),
                tuple(int(w) for w in args.workers.split(",")), args.positions)
    for (b, w), ms in sorted(res.items()):
        print("budget %4d workers %2d: %8.0f ms/search (min %.0f, max %.0f) = %.2f searches/s"
              % (b, w, np.mean(ms), min(ms), max(ms), 1000.0 / np.mean(ms)))
