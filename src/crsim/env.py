"""A Gymnasium-compatible training environment over the crsim battle.

The learner plays one team of a crsim ``Battle`` (held by a ``bridge.Bridge``);
the other team is driven by a pluggable opponent policy. See ``docs/ENV.md``.

* Observation: a fixed-size encoding of ``Bridge.snapshot()`` (units, towers,
  hand, next card, elixir, time, crowns) seen from the learner's own side (its
  towers at the bottom; team 1's view is the board rotated 180 degrees), plus
  the action mask.
* Action: ``Discrete(1 + 4 * n_tiles)``. 0 is a no-op; ``1 + slot * n_tiles +
  tile`` plays hand slot ``slot`` on tile ``tile`` (``tile = row * cols + col``,
  row 0 the learner's own back row). The mask is the engine's own gates:
  ``Battle.can_play`` (elixir, card in hand), the Mirror's ``play_cost``, and
  the card's deploy mask (``deploy_mask``, the rule ``Battle.play_card``
  places with), strict: a tile is legal only when the play lands on that very
  tile; a drop the engine would refuse or pull to another tile is masked out.
* Reward: configurable (``RewardConfig``): terminal win/loss/draw, crowns and
  crown-tower damage dealt minus taken, optional elixir-waste penalty.
* Opponent: any ``Policy`` (``RandomPolicy``, ``NoopPolicy``,
  ``ScriptedCycleBot``) or a plain callable ``f(obs, mask) -> action``, so a
  frozen copy of the learner can be plugged in for self-play.

Gymnasium is optional: when it is importable the env subclasses
``gymnasium.Env`` and uses ``gymnasium.spaces``; otherwise small duck-typed
``Discrete``/``Box``/``Dict`` spaces with the same attributes are used.
Engine files are not modified; the env only calls ``Battle``/``Bridge``.
"""

import time
from dataclasses import dataclass

import numpy as np

from . import battle as _battle
from . import deploy_mask as _dm
from . import state as S
from .bridge import Bridge
from .seeding import rng as _seeded_rng
from .card_data_all import CARDS as _ALL_CARDS
from .card_data_all import PROJECTILES as _ALL_PROJECTILES
from .card_data_all import SPELL_CARDS as _SPELL_CARDS
from .card_data_all import resolve as _resolve
from .match_side import EVOLUTION_SLOT as _EVOLUTION_SLOT
from .match_side import HERO_SLOT as _HERO_SLOT
from .match_side import MatchCard as _MatchCard
from .timeline import OVERTIME

try:  # pragma: no cover - exercised only where gymnasium is installed
    import gymnasium as _gym
    from gymnasium import spaces as _gym_spaces
    HAVE_GYMNASIUM = True
except ImportError:  # pragma: no cover - numpy is optional for the core engine
    _gym = None
    _gym_spaces = None
    HAVE_GYMNASIUM = False

ARENA_WIDTH = _battle.WIDTH * 500      # 18000 game units
ARENA_HEIGHT = _battle.HEIGHT * 500    # 32000 game units
TICKS_PER_SECOND = 1000 // _battle.TICK_MS   # 20
REGULATION_TICKS = 180 * TICKS_PER_SECOND    # 3600
SLOTS = 4

# Per-unit feature columns of obs["units"].
UNIT_FEATURES = ("present", "enemy", "x", "y", "hp_fraction", "hp_scaled",
                 "air", "building", "deploying", "level", "evolved")
# Per-tower columns of obs["towers"]; rows are own left/right/king then enemy
# left/right/king, left/right as the learner sees them.
TOWER_FEATURES = ("alive", "hp_fraction", "hp_scaled")
# Per-slot columns of obs["hand_info"].
# The evo columns are what the client shows on a hand card in an evolution slot: the
# evolution badge (evo_slot), the cycle pips filled (evo_progress = count / cycles
# needed) and the evolved card art once the next play is evolved (evo_ready).
HAND_FEATURES = ("cost", "playable", "empty", "evo_slot", "evo_progress", "evo_ready")
# obs["scalars"].
SCALAR_FEATURES = ("elixir", "opponent_elixir", "time", "overtime", "phase1", "phase2",
                   "phase3", "crowns", "opponent_crowns", "next_card_cost",
                   "refill_cooldown", "next_card_evo_ready")

# The opponent model (obs["opp_cards"] / ["opp_info"] / ["opp_scalars"]): what a
# player infers from public information only, the opponent's visible plays and the
# clock (OpponentTracker). Up to 8 distinct cards, in order of first sight.
OPP_DECK = 8
OPP_INFO_FEATURES = ("seen", "plays_since", "maybe_in_hand", "since_last_s")
OPP_SCALAR_FEATURES = ("elixir_estimate", "cards_seen")
HP_SCALE = 5000.0
# The sampler's generator is seeded [battle_seed, _SAMPLER_STREAM].
_SAMPLER_STREAM = 0x5EED_DEC5
_DEPLOYING_STATES = frozenset((S.DEPLOYING, S.WAITING_TO_DEPLOY, S.CLONE_SETUP))


_NO_EVO = (0.0, 0.0, 0.0)


def evo_readiness(side, index):
    """(evo_slot, evo_progress, evo_ready) of a ``MatchSide`` deck card, as the client
    shows it on the card: the evolution badge on a card in an evolution slot, the
    cycle pips filled (count over the evolved row's ``DarkElixirCost``) and the
    evolved art once the next play is evolved. A card also in the hero slot is
    always played as its hero, so it shows no evolution."""
    flags = side.slot_flags[index]
    if not flags & _EVOLUTION_SLOT or flags & _HERO_SLOT:
        return _NO_EVO
    card = side.deck[index]
    evolved = card.form_row(_MatchCard.EVO_FORM)
    need = evolved.dark_elixir_cost if evolved is not card else 0
    if need <= 0:
        return _NO_EVO
    count = side.evolution_counts[index]
    return (1.0, min(count / need, 1.0), 1.0 if count >= need else 0.0)


# -- card vocabulary ----------------------------------------------------------

def _build_vocab():
    names = set(_ALL_CARDS) | set(_SPELL_CARDS) | set(_ALL_PROJECTILES)
    names |= set(_battle.CARDS) | set(_battle.PROJECTILES)
    names |= {"KingTower", "PrincessTower"}
    return ["<empty>", "<unknown>"] + sorted(names)


CARD_VOCAB = _build_vocab()
_VOCAB_INDEX = {name: i for i, name in enumerate(CARD_VOCAB)}


def card_index(name):
    """The vocabulary id of a card/unit row: 0 for none, 1 for a row the tables lack."""
    if name is None:
        return 0
    index = _VOCAB_INDEX.get(name)
    if index is None:
        try:
            index = _VOCAB_INDEX.get(_resolve(name), 1)
        except Exception:  # an unresolvable spelling
            index = 1
        _VOCAB_INDEX[name] = index
    return index


# -- duck-typed spaces (used when gymnasium is absent) --------------------------

class Discrete:
    """Minimal stand-in for ``gymnasium.spaces.Discrete``."""

    def __init__(self, n, seed=None):
        self.n = int(n)
        self.shape = ()
        self.dtype = np.int64
        self.np_random = _seeded_rng(seed)

    def seed(self, seed=None):
        self.np_random = _seeded_rng(seed)
        return [seed]

    def sample(self, mask=None):
        if mask is not None:
            legal = np.flatnonzero(mask)
            if legal.size == 0:
                return 0
            return int(self.np_random.choice(legal))
        return int(self.np_random.integers(self.n))

    def contains(self, x):
        try:
            value = int(x)
        except (TypeError, ValueError):
            return False
        return value == x and 0 <= value < self.n

    __contains__ = contains

    def __repr__(self):
        return "Discrete(%d)" % self.n


class Box:
    """Minimal stand-in for ``gymnasium.spaces.Box``."""

    def __init__(self, low, high, shape, dtype=np.float32, seed=None):
        self.shape = tuple(shape)
        self.dtype = np.dtype(dtype)
        self.low = np.full(self.shape, low, dtype=self.dtype)
        self.high = np.full(self.shape, high, dtype=self.dtype)
        self.np_random = _seeded_rng(seed)

    def seed(self, seed=None):
        self.np_random = _seeded_rng(seed)
        return [seed]

    def sample(self):
        if np.issubdtype(self.dtype, np.integer):
            return self.np_random.integers(self.low, self.high, endpoint=True).astype(self.dtype)
        return self.np_random.uniform(self.low, self.high).astype(self.dtype)

    def contains(self, x):
        x = np.asarray(x)
        return (x.shape == self.shape and bool(np.all(x >= self.low))
                and bool(np.all(x <= self.high)))

    __contains__ = contains

    def __repr__(self):
        return "Box(%s, %s)" % (self.shape, self.dtype)


class Dict:
    """Minimal stand-in for ``gymnasium.spaces.Dict``."""

    def __init__(self, spaces):
        self.spaces = dict(spaces)
        self.shape = None
        self.dtype = None

    def __getitem__(self, key):
        return self.spaces[key]

    def keys(self):
        return self.spaces.keys()

    def items(self):
        return self.spaces.items()

    def seed(self, seed=None):
        for i, space in enumerate(self.spaces.values()):
            space.seed(None if seed is None else seed + i)
        return [seed]

    def sample(self):
        return {key: space.sample() for key, space in self.spaces.items()}

    def contains(self, x):
        return (isinstance(x, dict) and set(x) == set(self.spaces)
                and all(space.contains(x[key]) for key, space in self.spaces.items()))

    __contains__ = contains

    def __repr__(self):
        return "Dict(%s)" % ", ".join("%s: %r" % kv for kv in self.spaces.items())


def _discrete(n):
    return _gym_spaces.Discrete(n) if HAVE_GYMNASIUM else Discrete(n)


def _box(low, high, shape, dtype):
    if HAVE_GYMNASIUM:
        return _gym_spaces.Box(low=low, high=high, shape=shape, dtype=dtype)
    return Box(low, high, shape, dtype)


def _dict(spaces):
    return _gym_spaces.Dict(spaces) if HAVE_GYMNASIUM else Dict(spaces)


_EnvBase = _gym.Env if HAVE_GYMNASIUM else object


# -- configuration ----------------------------------------------------------------

@dataclass
class RewardConfig:
    """Reward terms, all from the learner's side; set a weight to 0 to drop it.

    win/loss/draw are paid once on the terminal step. crown pays per crown taken
    and charges per crown lost. tower_damage pays the crown-tower HP fraction
    dealt minus taken, summed over towers (a whole princess tower is 1.0).
    elixir_waste charges per whole elixir leaked at the 10-elixir cap.
    """
    win: float = 1.0
    loss: float = -1.0
    draw: float = 0.0
    crown: float = 0.25
    tower_damage: float = 0.5
    elixir_waste: float = 0.0


# -- policies -----------------------------------------------------------------------

class Policy:
    """An opponent (or scripted learner). ``act`` returns an action of the env's space."""

    def reset(self, seed=None):
        pass

    def act(self, obs, mask, ctx):
        raise NotImplementedError


class NoopPolicy(Policy):
    """Never plays."""

    def act(self, obs, mask, ctx):
        return 0


class RandomPolicy(Policy):
    """Uniform over the legal actions; with ``noop_prob`` it waits instead."""

    def __init__(self, noop_prob=0.0):
        self.noop_prob = float(noop_prob)
        self.rng = _seeded_rng(0)

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)

    def act(self, obs, mask, ctx):
        if self.noop_prob and self.rng.random() < self.noop_prob:
            return 0
        legal = np.flatnonzero(mask)
        if legal.size == 0:
            return 0
        return int(legal[self.rng.integers(legal.size)])


class ScriptedCycleBot(Policy):
    """A simple rule bot.

    Defends: when an enemy troop is in its half it plays the cheapest affordable
    card at it (a troop on the nearest legal tile in front of the attacker, a
    spell on the attacker). Attacks: at ``attack_elixir`` or more it plays the
    cheapest affordable troop at the bridge of the lane whose enemy princess
    tower has the lowest HP (a spell, if that is all it holds, on that tower).
    Every choice goes through the action mask, so it never plays illegally.
    """

    def __init__(self, attack_elixir=8.0, defend_elixir=3.0):
        self.attack_elixir = attack_elixir
        self.defend_elixir = defend_elixir

    def act(self, obs, mask, ctx):
        # float32 scalar: 0.8 * 10 is 7.9999999, so round off the float noise.
        elixir = round(float(obs["scalars"][0]) * 10.0, 4)
        units = obs["units"]
        enemies = units[(units[:, 0] > 0) & (units[:, 1] > 0) & (units[:, 7] == 0)]
        threats = enemies[enemies[:, 3] * ARENA_HEIGHT < ARENA_HEIGHT / 2]
        slots = self._affordable_slots(obs, mask, ctx)
        if not slots:
            return 0
        if len(threats) and elixir >= self.defend_elixir:
            lead = threats[np.argmin(threats[:, 3])]
            tx, ty = lead[2] * ARENA_WIDTH, lead[3] * ARENA_HEIGHT
            slot = slots[0]
            if ctx.is_spell_slot(slot):
                return self._nearest(mask, ctx, slot, tx, ty)
            return self._nearest(mask, ctx, slot, tx, max(ty - 2500, 500))
        if elixir >= self.attack_elixir:
            towers = obs["towers"]
            # Rows 3 and 4 are the enemy's left and right princess towers as this
            # side sees them; a fallen tower has fraction 0, so its lane is chosen.
            x = 3500 if towers[3, 1] <= towers[4, 1] else 14500
            troops = [s for s in slots if not ctx.is_spell_slot(s)]
            if troops:
                return self._nearest(mask, ctx, troops[0], x, 14500)
            return self._nearest(mask, ctx, slots[0], x, 25500)
        return 0

    @staticmethod
    def _affordable_slots(obs, mask, ctx):
        costs = obs["hand_info"][:, 0]
        slots = [s for s in range(SLOTS) if mask[1 + s * ctx.n_tiles:1 + (s + 1) * ctx.n_tiles].any()]
        return sorted(slots, key=lambda s: (costs[s], s))

    @staticmethod
    def _nearest(mask, ctx, slot, x, y):
        block = mask[1 + slot * ctx.n_tiles:1 + (slot + 1) * ctx.n_tiles]
        legal = np.flatnonzero(block)
        if legal.size == 0:
            return 0
        d = (ctx.tile_x[legal] - x) ** 2 + (ctx.tile_y[legal] - y) ** 2
        return int(1 + slot * ctx.n_tiles + legal[int(np.argmin(d))])


class _CallablePolicy(Policy):
    def __init__(self, fn):
        self.fn = fn

    def act(self, obs, mask, ctx):
        return int(self.fn(obs, mask))


def make_policy(spec):
    """A policy from a ``Policy``, a name ("random", "noop", "cycle") or a callable."""
    if spec is None or spec == "random":
        return RandomPolicy()
    if spec == "noop":
        return NoopPolicy()
    if spec in ("cycle", "scripted"):
        return ScriptedCycleBot()
    if isinstance(spec, Policy):
        return spec
    if hasattr(spec, "act") and hasattr(spec, "reset"):
        return spec
    if callable(spec):
        return _CallablePolicy(spec)
    raise ValueError("unknown opponent %r" % (spec,))


class PolicyContext:
    """What a policy may read besides the observation: the tile geometry, in the
    policy's own perspective coordinates, and which hand slots hold spells."""

    def __init__(self, env, team):
        self._env = env
        self.team = team
        self.n_tiles = env.n_tiles
        self.cols = env.cols
        self.rows = env.rows
        self.tile_size = env.tile_size
        self.tile_x = env._persp_x
        self.tile_y = env._persp_y

    def is_spell_slot(self, slot):
        card = self._env.bridge.get_hand(self.team)[slot]
        return card is not None and self._env._placement_kind(self.team, card) == "free"


class OpponentTracker:
    """A player's model of the opponent from public information only.

    It reads ``Battle.plays`` (every play's time, side, card and point: what the
    screen shows) and the clock, never the opponent's elixir, hand or queue, so
    the observation stays leak-free.

    - **Cards seen**: the opponent's distinct cards in order of first play (8 at
      most), each with the number of opponent plays since its last play. A
      played card goes to the back of the 4-card queue, so it cannot be back in
      hand before 4 more plays: ``maybe_in_hand`` is ``plays_since >= 4``. This is
      how a player knows the Cannon or Mini P.E.K.K.A. is out of the cycle.
    - **Elixir estimate**: the starting elixir plus the regeneration at the
      current rate (the rate is public: 1x, 2x, 3x), capped at 10, minus the cost
      of every visible play. Elixir from collectors, golems and production stops
      is not modelled, so it is an estimate, as a player's count is.

    Incremental: each ``update`` consumes the plays and ticks since the last one,
    so a caller that encodes every step gets the regeneration at each step's
    rate. A new battle (or a battle whose tick went backwards) starts over.
    """

    def __init__(self):
        self.battle = None
        self._reset(None)

    def _reset(self, battle):
        self.battle = battle
        self.n_plays = 0
        self.tick = 0
        start = getattr(getattr(battle, "timeline", None), "row", None)
        self.estimate = float(getattr(start, "starting_elixir", 0) or 0) if battle else 0.0
        if battle is not None and not self.estimate:
            from .timeline import DEFAULT_TIMELINE
            self.estimate = float(DEFAULT_TIMELINE.starting_elixir)
        self.order = []          # card names, in order of first sight
        self.last = {}           # card -> (opponent play number, tick) of its last play
        self.count = 0           # opponent plays seen

    def _regen(self, battle, to_tick):
        dt = to_tick - self.tick
        if dt <= 0:
            return
        full_bar = getattr(battle.timeline, "full_bar_ms", 0) or 28000
        step = (_battle.MAX_MANA * 500000 // full_bar) / 10000.0
        self.estimate = min(float(_battle.MAX_MANA), self.estimate + dt * step)
        self.tick = to_tick

    def update(self, battle, team):
        if battle is not self.battle or battle.tick < self.tick:
            self._reset(battle)
        them = 1 - team
        plays = battle.plays
        while self.n_plays < len(plays):
            when_ms, side, card, _x, _y = plays[self.n_plays][:5]
            self.n_plays += 1
            if side != them:
                continue
            tick = min(battle.tick, max(self.tick, int(when_ms) // _battle.TICK_MS))
            self._regen(battle, tick)
            cost = battle._cost(card) or 0
            self.estimate = max(0.0, self.estimate - float(cost))
            self.count += 1
            if card not in self.last and len(self.order) < OPP_DECK:
                self.order.append(card)
            self.last[card] = (self.count, tick)
        self._regen(battle, battle.tick)
        return self

    def arrays(self, tick):
        cards = np.zeros(OPP_DECK, dtype=np.int64)
        info = np.zeros((OPP_DECK, len(OPP_INFO_FEATURES)), dtype=np.float32)
        for i, card in enumerate(self.order):
            n, t = self.last[card]
            since = self.count - n
            cards[i] = card_index(card)
            info[i] = (1.0, min(since, 8) / 8.0, 1.0 if since >= 4 else 0.0,
                       min((tick - t) / TICKS_PER_SECOND, 30.0) / 30.0)
        scalars = np.array([self.estimate / 10.0, len(self.order) / float(OPP_DECK)],
                           dtype=np.float32)
        return cards, info, scalars


# -- legality ---------------------------------------------------------------------

START_LOCK_TICKS = _battle.START_COOLDOWN_MS // _battle.TICK_MS   # 90


def start_locked(battle):
    """Whether ``battle`` is inside the real 4.5 s battle-start lock (no play is
    accepted; docs/MATCH_RULES.md M8). False for a battle built without it."""
    return bool(getattr(battle, "start_cooldown", False)) and battle.tick < START_LOCK_TICKS


_FREE_PROJECTILE_ROWS = ("FireballSpell", "LogProjectileRolling")

# Landing tiles per (map, team, placement signature, board entity).
#
# deploy_mask's grid starts open and every board entity only closes tiles (the
# row bands and the full-lane rule are per row, so they commute with that), and
# PlacementSearch.legal is "every footprint tile open" plus checks that read no
# entity. So the landing tiles on a board are the AND over its entities of the
# landing tiles on a board holding that one entity (or of the empty board).
# Towers never move and a building is one more entity, so after the first few
# plays every lookup is a hit and a mask is a handful of numpy ANDs. The cache is
# shared by every env in the process and cleared past _LAND_CACHE_MAX entries.
# test_env pins the result against deploy_mask.place per tile.
_LAND_CACHE = {}
_LAND_CACHE_MAX = 8192
# (map/team/signature, entities read) -> the AND over that whole board.
_BOARD_CACHE = {}
_RULES_CACHE = {}
_MAP_KEYS = {}


def _rules(card):
    """(DeployRules, signature): the signature is every rules field the landing
    tiles read, so cards placed alike share their cache entries."""
    entry = _RULES_CACHE.get(card)
    if entry is None:
        rules = _dm.card_rules(card)
        sig = (_dm._search_footprint(rules), _dm._snap(rules, 0), rules.margin,
               rules.on_water, rules.on_buildings, rules.enemy_ok, rules.full_lane,
               rules.start_y, rules.end_y)
        entry = _RULES_CACHE[card] = (rules, sig)
    return entry


def _map_key(tile_map):
    """A content key for a tile map (the cache must not outlive a different arena)."""
    entry = _MAP_KEYS.get(id(tile_map))
    if entry is None or entry[0] is not tile_map:
        bits = tuple(tile_map.bits(c, r) for r in range(tile_map.height)
                     for c in range(tile_map.width))
        entry = (tile_map, (tile_map.width, tile_map.height, hash(bits)))
        if len(_MAP_KEYS) > 64:
            _MAP_KEYS.clear()
        _MAP_KEYS[id(tile_map)] = entry
    return entry[1]


def landing_tiles(battle, team, card, board=None):
    """Strict deploy legality of ``card`` for ``team`` on ``battle``, per tile.

    A bool array over the 1000-unit tiles in game coordinates, index
    ``row * 18 + col``: True where a play aimed at the tile centre is accepted
    by ``Battle.play_card`` and lands on that same tile. ``deploy_mask``'s search
    accepts a drop on an illegal tile and pulls it to the nearest legal one; such
    a tile is False here, as the real client does not allow the drop. This is
    ``deploy_mask.landing_tiles`` (the search's ring 0 is legal); only the
    symmetric snap (1 unit) or a building's even-footprint snap moves the play,
    inside the tile. A Mirror is not resolved here: pass the repeated card.
    Read-only; cached per board entity (see _LAND_CACHE).
    """
    if board is None:
        board = _dm.board_from_battle(battle)
    tile_map = battle.tile_map
    rules, sig = _rules(card)
    base = (_map_key(tile_map), team, sig)
    # The AND over a whole board is a pure function of the entities it reads, and
    # those (towers, buildings) rarely change between plays: one lookup per card.
    read = tuple(entity for entity in board.entities if _dm.reads(entity))
    key = (base, read)
    tiles = _BOARD_CACHE.get(key)
    if tiles is not None:
        return tiles
    tiles = _land_part(tile_map, base, None, rules, team)
    for entity in read:
        tiles = tiles & _land_part(tile_map, base, entity, rules, team)
    tiles.flags.writeable = False
    if len(_BOARD_CACHE) >= _LAND_CACHE_MAX:
        _BOARD_CACHE.clear()
    _BOARD_CACHE[key] = tiles
    return tiles


def _land_part(tile_map, base, entity, rules, team):
    """Landing tiles on a board holding only ``entity`` (None: the empty board)."""
    key = base + (entity,)
    part = _LAND_CACHE.get(key)
    if part is not None:
        return part
    if len(_LAND_CACHE) >= _LAND_CACHE_MAX:
        _LAND_CACHE.clear()
    hw, hh = tile_map.width >> 1, tile_map.height >> 1
    if entity is None:
        grid = _dm.mask(tile_map, rules, team, ())
        part = np.array(_dm.landing_tiles(tile_map, rules, grid), dtype=bool)
        _LAND_CACHE[base + ("grid",)] = np.array(grid, dtype=bool)
    else:
        # Only tiles whose footprint window meets a tile this entity closes can
        # differ from the empty board; PlacementSearch.legal is asked again for
        # those alone (its window is within fp tiles of the tile).
        empty = _land_part(tile_map, base, None, rules, team)
        empty_grid = _LAND_CACHE.get(base + ("grid",))
        if empty_grid is None:   # the cache was cleared in between
            _LAND_CACHE.pop(base + (None,), None)
            empty = _land_part(tile_map, base, None, rules, team)
            empty_grid = _LAND_CACHE[base + ("grid",)]
        grid = _dm.mask(tile_map, rules, team, (entity,))
        closed = (empty_grid & ~np.array(grid, dtype=bool)).reshape(hh, hw)
        part = empty.copy()
        if closed.any():
            fp = _dm._search_footprint(rules)
            near = np.zeros((hh + 2 * fp, hw + 2 * fp), dtype=bool)
            for dr in range(2 * fp + 1):
                for dc in range(2 * fp + 1):
                    near[dr:dr + hh, dc:dc + hw] |= closed
            near = near[fp:fp + hh, fp:fp + hw]
            for row, col in zip(*np.nonzero(near)):
                row, col = int(row), int(col)
                part[row * hw + col] = _dm.tile_legal(
                    tile_map, rules, grid, _dm._snap(rules, col * 1000 + 500),
                    _dm._snap(rules, row * 1000 + 500), fp)
    part.flags.writeable = False
    _LAND_CACHE[key] = part
    return part


# -- the environment ----------------------------------------------------------------

class CrsimEnv(_EnvBase):
    """One learner team against a pluggable opponent on a crsim battle.

    Parameters
    ----------
    decks : (deck0, deck1) of eight card rows; default the engine's 2.8 Hog Cycle.
    levels, king_levels, card_levels : passed to ``Bridge``/``Battle``.
    tower_troops, tower_levels : each side's princess-slot tower troop
        (``tower_troops.PRINCESS``/``CANNONEER``/``DAGGER_DUCHESS``/``ROYAL_CHEF``)
        and its level; None keeps the Tower Princess at the king's level.
    opponent : a Policy, "random" (default), "noop", "cycle", or ``f(obs, mask)``.
    agent_team : 0, 1, or "random" (drawn from the reset seed each episode).
    frame_skip : engine ticks (50 ms each) per env step; the learner and the
        opponent both decide once per env step, on the same tick.
    opponent_every : the opponent decides only on every n-th env step. ``frame_skip=1,
        opponent_every=5`` lets the learner act on any 50 ms tick while the opponent
        keeps the 250 ms rhythm of the default, so its play is unchanged.
    tile_size : 1000 (18 x 32 tiles, the client's grid) or 500 (36 x 64 cells).
    max_units : rows of obs["units"]; extra units are dropped (newest first kept
        out) and counted in info["units_dropped"].
    max_ticks : truncation cap (default 7200 = 360 s; the engine's own end comes
        by 300 s plus the tiebreaker drain).
    reward : a RewardConfig.
    observe_opponent_elixir : the real client hides it; off by default.
    elixir_obs : "hud" (default) puts the whole elixir in obs["scalars"][0],
        the numeral the real client shows and the live HUD reader returns
        (``crsim.rl.live`` / ``BridgeEncoder(elixir=...)``); "exact" adds the
        bar's fraction (the engine's own value, 1/10000 elixir).
    start_cooldown : the real game refuses every play for the first 4.5 s of a
        battle (client global LOGIC_BATTLE_START_COOLDOWN, docs/MATCH_RULES.md
        M8) while elixir keeps filling, so the mask is the no-op only until
        tick 90 and the first play is at 7 elixir. On by default; False is an
        opt-out for unit tests that need a tick-0 play, never for training.
    flat_obs : return one float32 vector (``flatten_observation``) instead of
        the dict; the mask is then only in ``info``/``action_masks()``.
    strict : raise if the learner's action is masked out or the engine refuses
        a play the mask allowed (else it is a no-op flagged in
        info["illegal_action"]).
    exact_mask : compute placement legality by calling ``deploy_mask.place`` per
        tile (slow, the reference) instead of the cached ``landing_tiles``.
    slot_flags : (flags0, flags1), one int per deck card (``evolution.EVOLUTION_SLOT``
        on the Evo/Wild slot cards), passed to ``Battle``; None: no evolutions.
    sampler : a ``crsim.rl.decks.EpisodeSampler`` (or its spec: a deck mode
        string or a dict of its fields) drawing each episode's decks, evolution
        slots, levels and tower troops, per side and independently; None (the
        default) plays the fixed setup above and draws nothing extra.
    """

    metadata = {"render_modes": ["ansi"], "render_fps": TICKS_PER_SECOND}

    def __init__(self, decks=None, levels=None, king_levels=(11, 11), card_levels=None,
                 opponent="random", agent_team=0, frame_skip=5, tile_size=1000,
                 max_units=64, max_ticks=7200, reward=None,
                 observe_opponent_elixir=False, flat_obs=False, strict=False,
                 exact_mask=False, render_mode=None, tower_troops=None, tower_levels=None,
                 start_cooldown=True, elixir_obs="hud", slot_flags=None, sampler=None,
                 opponent_every=1):
        if tile_size not in (500, 1000):
            raise ValueError("tile_size must be 500 or 1000")
        if elixir_obs not in ("hud", "exact"):
            raise ValueError("elixir_obs must be 'hud' or 'exact'")
        if frame_skip < 1:
            raise ValueError("frame_skip must be >= 1")
        if agent_team not in (0, 1, "random"):
            raise ValueError("agent_team must be 0, 1 or 'random'")
        self.decks = tuple(tuple(d) for d in (decks or (_battle.HOG_CYCLE_2_8,) * 2))
        self.levels = levels
        self.king_levels = king_levels
        self.card_levels = card_levels
        self.tower_troops = tower_troops
        self.tower_levels = tower_levels
        self.slot_flags = (None if slot_flags is None
                           else tuple(tuple(int(f) for f in flags) for flags in slot_flags))
        if sampler is not None:
            from .rl.decks import EpisodeSampler   # only a sampling env pays the import
            sampler = EpisodeSampler.from_spec(sampler)
        self.sampler = sampler
        self.setup = None
        self.opponent = make_policy(opponent)
        self.agent_team_mode = agent_team
        self.frame_skip = int(frame_skip)
        if opponent_every < 1:
            raise ValueError("opponent_every must be >= 1")
        self.opponent_every = int(opponent_every)
        self._steps = 0
        self.tile_size = int(tile_size)
        self.max_units = int(max_units)
        self.max_ticks = int(max_ticks)
        self.reward_config = reward or RewardConfig()
        self.observe_opponent_elixir = observe_opponent_elixir
        self.flat_obs = flat_obs
        self.strict = strict
        self.exact_mask = bool(exact_mask)
        self.render_mode = render_mode
        self.start_cooldown = bool(start_cooldown)
        self.elixir_obs = elixir_obs

        self.cols = ARENA_WIDTH // self.tile_size
        self.rows = ARENA_HEIGHT // self.tile_size
        self.n_tiles = self.cols * self.rows
        self.n_actions = 1 + SLOTS * self.n_tiles
        tiles = np.arange(self.n_tiles)
        col, row = tiles % self.cols, tiles // self.cols
        half = self.tile_size // 2
        # Perspective coordinates of each tile centre (own back row at y ~ 0).
        self._persp_x = (col * self.tile_size + half).astype(np.int64)
        self._persp_y = (row * self.tile_size + half).astype(np.int64)
        # Game coordinates per team: team 1 sees the board rotated 180 degrees.
        self._game_xy = {
            0: (self._persp_x.copy(), self._persp_y.copy()),
            1: (ARENA_WIDTH - self._persp_x, ARENA_HEIGHT - self._persp_y),
        }
        # Each env tile's 1000-unit deploy tile (row * 18 + col), per team.
        self._deploy_tile = {team: (gy // 1000) * (ARENA_WIDTH // 1000) + gx // 1000
                             for team, (gx, gy) in self._game_xy.items()}

        self.action_space = _discrete(self.n_actions)
        self._dict_space = _dict({
            "units": _box(-1.0, 4.0, (self.max_units, len(UNIT_FEATURES)), np.float32),
            "unit_cards": _box(0, len(CARD_VOCAB) - 1, (self.max_units,), np.int64),
            "towers": _box(0.0, 4.0, (6, len(TOWER_FEATURES)), np.float32),
            "hand": _box(0, len(CARD_VOCAB) - 1, (SLOTS + 1,), np.int64),
            "hand_info": _box(0.0, 2.0, (SLOTS, len(HAND_FEATURES)), np.float32),
            "scalars": _box(0.0, 4.0, (len(SCALAR_FEATURES),), np.float32),
            "action_mask": _box(0, 1, (self.n_actions,), np.int8),
            "opp_cards": _box(0, len(CARD_VOCAB) - 1, (OPP_DECK,), np.int64),
            "opp_info": _box(0.0, 1.0, (OPP_DECK, len(OPP_INFO_FEATURES)), np.float32),
            "opp_scalars": _box(0.0, 1.0, (len(OPP_SCALAR_FEATURES),), np.float32),
        })
        if flat_obs:
            size = flat_size(self.max_units)
            self.observation_space = _box(-1.0, float(len(CARD_VOCAB)), (size,), np.float32)
        else:
            self.observation_space = self._dict_space

        self.bridge = None
        self.agent_team = 0
        # An unseeded reset() draws from seeding.DEFAULT_SEED, never OS entropy
        # (§2.8): a process that never passes a seed still repeats exactly.
        self._np_random = _seeded_rng(None)
        self._episode_seed = None
        self._last_masks = {}
        self._trackers = {0: OpponentTracker(), 1: OpponentTracker()}
        self.stats = {"illegal_actions": 0, "opponent_preempted": 0}

    # -- gymnasium API ----------------------------------------------------------

    def reset(self, seed=None, options=None):
        if seed is not None:
            self._np_random = _seeded_rng(seed)
        options = options or {}
        # Every random choice of an episode comes from this one generator, so a
        # seed fixes the deal, the side and the opponent's draws.
        battle_seed = int(self._np_random.integers(1, 0x7FFFFFFF))
        opponent_seed = int(self._np_random.integers(0, 2 ** 31))
        if self.agent_team_mode == "random":
            self.agent_team = int(self._np_random.integers(2))
        else:
            self.agent_team = self.agent_team_mode
        self.agent_team = int(options.get("agent_team", self.agent_team))
        self._episode_seed = battle_seed
        setup = dict(decks=self.decks, slot_flags=self.slot_flags, levels=self.levels,
                     king_levels=self.king_levels, card_levels=self.card_levels,
                     tower_troops=self.tower_troops, tower_levels=self.tower_levels)
        if self.sampler is not None:
            # Its own generator, derived from the battle seed: the episode stream
            # above draws exactly what it draws without a sampler.
            drawn = self.sampler.sample(_seeded_rng([battle_seed, _SAMPLER_STREAM]),
                                        self.agent_team,
                                        (self.decks, self.slot_flags, self.levels,
                                         self.king_levels, self.card_levels,
                                         self.tower_troops, self.tower_levels))
            self.setup = drawn
            setup = dict(decks=drawn.decks, slot_flags=drawn.slot_flags,
                         levels=drawn.levels, king_levels=drawn.king_levels,
                         card_levels=drawn.card_levels, tower_troops=drawn.tower_troops,
                         tower_levels=drawn.tower_levels)
        self.bridge = Bridge(seed=battle_seed,
                             # The real 4.5 s battle-start lock (docs/MATCH_RULES.md
                             # M8); _compute_mask leaves only the no-op during it.
                             start_cooldown=self.start_cooldown, **setup)
        self.opponent.reset(opponent_seed)
        self._contexts = {team: PolicyContext(self, team) for team in (0, 1)}
        self._prev = self._reward_state()
        self._episode_return = 0.0
        self._steps = 0
        self._units_dropped = 0
        self._last_masks = {}
        snap = self.bridge.snapshot()
        obs = self._encode(snap, self.agent_team)
        info = self._info(snap, played=None, opponent_played=None, illegal=False)
        return self._output(obs), info

    def step(self, action):
        if self.bridge is None:
            raise RuntimeError("call reset() before step()")
        battle = self.bridge.battle
        if battle.game_over:
            raise RuntimeError("the episode is over; call reset()")
        me, them = self.agent_team, 1 - self.agent_team
        action = int(action)
        if not 0 <= action < self.n_actions:
            raise ValueError("action %d outside Discrete(%d)" % (action, self.n_actions))

        # Both sides decide on the same tick from the same board (simultaneous
        # moves): the opponent's observation is taken before the learner plays.
        opp_action = 0
        if self._steps % self.opponent_every == 0:
            opp_snap = self.bridge.snapshot()
            opp_obs = self._encode(opp_snap, them)
            opp_action = int(self.opponent.act(opp_obs, opp_obs["action_mask"],
                                               self._contexts[them]))
        self._steps += 1
        my_mask = self.action_masks()
        illegal = False
        played = None
        if action and not my_mask[action]:
            illegal = True
        elif action:
            played = self._apply(me, action)
            if played is None:
                illegal = True
        if illegal:
            self.stats["illegal_actions"] += 1
            if self.strict:
                raise RuntimeError("action %d is not legal for team %d" % (action, me))
        opp_played = None
        if opp_action and opp_obs["action_mask"][opp_action]:
            if played is not None:
                # The learner's play went first and may have changed the board
                # the opponent decided on (a queued building closes its
                # footprint), so its action is re-checked on the board it meets.
                self._last_masks.pop(them, None)
            if played is not None and not self.action_masks(them)[opp_action]:
                self.stats["opponent_preempted"] += 1
            else:
                opp_played = self._apply(them, opp_action)
                if opp_played is None and self.strict:
                    raise RuntimeError("opponent action %d refused by the engine" % opp_action)

        for _ in range(self.frame_skip):
            battle.step()
            if battle.game_over or battle.tick >= self.max_ticks:
                break
        self._last_masks = {}

        reward = self._reward()
        self._episode_return += reward
        terminated = bool(battle.game_over)
        truncated = (not terminated) and battle.tick >= self.max_ticks
        snap = self.bridge.snapshot()
        obs = self._encode(snap, me)
        info = self._info(snap, played, opp_played, illegal)
        return self._output(obs), reward, terminated, truncated, info

    def action_masks(self, team=None):
        """Boolean legal-action vector (index 0, the no-op, is always legal)."""
        team = self.agent_team if team is None else team
        mask = self._last_masks.get(team)
        if mask is None:
            mask = self._compute_mask(team)
            self._last_masks[team] = mask
        return mask

    def render(self):
        if self.bridge is None:
            return ""
        snap = self.bridge.snapshot()
        lines = ["tick %d  phase %d  crowns %s  elixir %s" % (
            snap["tick"], snap["phase"], snap["crowns"], snap["elixir"])]
        for key, row in snap["towers"].items():
            lines.append("  tower %s: %s" % (key, "down" if row is None else row["hp"]))
        for unit in snap["units"]:
            lines.append("  t%d %s (%d, %d) hp %d" % (unit["team"], unit["card"],
                                                     unit["x"], unit["y"], unit["hp"]))
        return "\n".join(lines)

    def close(self):
        self.bridge = None

    # -- helpers for callers --------------------------------------------------------

    def decode_action(self, action, team=None):
        """``None`` for the no-op, else ``(slot, tile, game_x, game_y)``."""
        action = int(action)
        if action == 0:
            return None
        team = self.agent_team if team is None else team
        slot, tile = divmod(action - 1, self.n_tiles)
        gx, gy = self._game_xy[team]
        return slot, tile, int(gx[tile]), int(gy[tile])

    def encode_action(self, slot, col, row):
        """The action for hand ``slot`` on perspective tile ``(col, row)``."""
        return 1 + slot * self.n_tiles + row * self.cols + col

    # -- internals ------------------------------------------------------------------

    def elixir_scalar(self, elixir):
        """obs["scalars"][0] for ``elixir`` (in elixir): the HUD numeral (whole
        elixir) over 10 with ``elixir_obs="hud"``, else the exact value over 10."""
        if self.elixir_obs == "hud":
            # A HUD reading is already whole; 1e-6 absorbs a float projection
            # landing a hair under an integer.
            elixir = float(np.floor(float(elixir) + 1e-6))
        return float(elixir) / 10.0

    def _output(self, obs):
        return flatten_observation(obs) if self.flat_obs else obs

    def _apply(self, team, action):
        slot, tile, x, y = self.decode_action(action, team)
        card = self.bridge.get_hand(team)[slot]
        if card is None:
            return None
        if not self.bridge.battle.play_card(team, card, x, y):
            return None
        return (card, x, y)

    def _placement_kind(self, team, card):
        """How ``Battle.play_card`` places a card: "free" (a spell, aimed at any
        point), "troop" (the deployment-area rule), or None (refused outright)."""
        battle = self.bridge.battle
        row = card if card in _battle.SPELL_CARDS else _battle.resolve_card_row(card)
        if (row not in _battle.CARDS and row not in _battle.ALL_CARDS
                and row not in _battle.PROJECTILES and row not in _battle.SPELL_CARDS):
            return None
        if row == "Mirror":
            last = battle.sides[team].last_played_copy
            if last is None:
                return None
            return self._placement_kind(team, last.name)
        if (row in _battle.SPELL_CARDS or row in _FREE_PROJECTILE_ROWS
                or row in _battle.PROJECTILES):
            return "free"
        return "troop"

    def _placed_card(self, team, card):
        """The card whose deploy mask places a play of ``card`` (the Mirror's
        repeated card), or None when ``play_card`` refuses it outright."""
        row = card if card in _battle.SPELL_CARDS else _battle.resolve_card_row(card)
        if (row not in _battle.CARDS and row not in _battle.ALL_CARDS
                and row not in _battle.PROJECTILES and row not in _battle.SPELL_CARDS):
            return None
        if row == "Mirror":
            last = self.bridge.battle.sides[team].last_played_copy
            return None if last is None else self._placed_card(team, last.name)
        return card

    def _card_tiles(self, team, card, board=None):
        """Bool per env tile: a play of ``card`` there lands on that same tile
        (see :func:`landing_tiles`)."""
        battle = self.bridge.battle
        if board is None:
            board = _dm.board_from_battle(battle)
        if self.exact_mask:
            return self._card_tiles_exact(team, card, board)
        return landing_tiles(battle, team, card, board)[self._deploy_tile[team]]

    def _card_tiles_exact(self, team, card, board):
        """The reference: ``deploy_mask.place`` (what ``play_card`` calls) per tile."""
        gx, gy = self._game_xy[team]
        out = np.zeros(self.n_tiles, dtype=bool)
        for i, (x, y) in enumerate(zip(gx.tolist(), gy.tolist())):
            placed = _dm.place(team, card, x, y, board)
            out[i] = (placed.code == _dm.OK and placed.x // 1000 == x // 1000
                      and placed.y // 1000 == y // 1000)
        return out

    def _compute_mask(self, team):
        battle = self.bridge.battle
        mask = np.zeros(self.n_actions, dtype=np.int8)
        mask[0] = 1
        if battle.game_over or start_locked(battle):
            return mask
        board = None
        elixir = battle.sides[team].whole_elixir()
        for slot, card in enumerate(self.bridge.get_hand(team)):
            if card is None or not battle.can_play(team, card):
                continue
            cost = battle.play_cost(team, card)
            if cost is None or elixir < cost:
                continue
            placed = self._placed_card(team, card)
            if placed is None:
                continue
            if board is None:
                board = _dm.board_from_battle(battle)
            start = 1 + slot * self.n_tiles
            mask[start:start + self.n_tiles] = self._card_tiles(team, placed, board)
        return mask

    def _tower_hp(self, team):
        """[(hp, max)] for left, right, king in game order; a fallen tower is (0, max)."""
        out = []
        for slot in ("left", "right", "king"):
            tower = None
            for unit in self.bridge.battle.units:
                if (unit.side == team and unit.kind in ("princess", "king")
                        and getattr(unit, "slot", None) == slot):
                    tower = unit
                    break
            if tower is None or tower.dead or tower.hp is None:
                maximum = self._tower_max.get((team, slot), 1)
                out.append((0, maximum))
            else:
                self._tower_max[(team, slot)] = tower.hp.maximum
                out.append((tower.hp.hit_points, tower.hp.maximum))
        return out

    def _reward_state(self):
        if not hasattr(self, "_tower_max") or self.bridge.battle.tick == 0:
            self._tower_max = {}
        battle = self.bridge.battle
        return {
            "towers": {team: self._tower_hp(team) for team in (0, 1)},
            "crowns": (battle.crowns(0), battle.crowns(1)),
            "wasted": battle.sides[self.agent_team].wasted,
        }

    def _reward(self):
        cfg = self.reward_config
        me, them = self.agent_team, 1 - self.agent_team
        now = self._reward_state()
        prev = self._prev
        self._prev = now
        reward = 0.0
        if cfg.tower_damage:
            dealt = sum((p[0] - n[0]) / p[1] for p, n in zip(prev["towers"][them], now["towers"][them]))
            taken = sum((p[0] - n[0]) / p[1] for p, n in zip(prev["towers"][me], now["towers"][me]))
            reward += cfg.tower_damage * (dealt - taken)
        if cfg.crown:
            gained = now["crowns"][me] - prev["crowns"][me]
            lost = now["crowns"][them] - prev["crowns"][them]
            reward += cfg.crown * (gained - lost)
        if cfg.elixir_waste:
            reward -= cfg.elixir_waste * (now["wasted"] - prev["wasted"]) / 10000.0
        battle = self.bridge.battle
        if battle.game_over:
            if battle.winner is None:
                reward += cfg.draw
            elif battle.winner == me:
                reward += cfg.win
            else:
                reward += cfg.loss
        return float(reward)

    def _encode(self, snap, team):
        """The fixed-size observation of a bridge snapshot from ``team``'s side."""
        battle = self.bridge.battle
        flip = team == 1
        units = np.zeros((self.max_units, len(UNIT_FEATURES)), dtype=np.float32)
        unit_cards = np.zeros(self.max_units, dtype=np.int64)
        by_id = {u.id: u for u in battle.units}
        # Only a battle that has made an evolved body or cast reads unit.evolved.
        evo_on = battle._evo_on
        rows = snap["units"]
        if len(rows) > self.max_units:
            self._units_dropped = len(rows) - self.max_units
            rows = rows[:self.max_units]
        else:
            self._units_dropped = 0
        # One row tuple per unit, written in one assignment (a numpy element write
        # per column cost more than the rest of the encoding); the same float32
        # roundings as writing each column.
        table = []
        cards = []
        for row in rows:
            unit = by_id.get(row["unit_id"])
            x, y = row["x"], row["y"]
            if flip:
                x, y = ARENA_WIDTH - x, ARENA_HEIGHT - y
            if unit is not None:
                air = 1.0 if unit.entity.air else 0.0
                building = 1.0 if unit.kind == "building" else 0.0
                # An evolved body looks different on the board (both teams).
                evolved = 1.0 if evo_on and unit.evolved else 0.0
            else:
                air = building = evolved = 0.0
            table.append((1.0, 1.0 if row["team"] != team else 0.0,
                          x / ARENA_WIDTH, y / ARENA_HEIGHT, row["fraction"],
                          min(row["hp"] / HP_SCALE, 4.0), air, building,
                          1.0 if row["state"] in _DEPLOYING_STATES else 0.0,
                          (row["level"] or 0) / 16.0, evolved))
            cards.append(card_index(row["card"]))
        if table:
            units[:len(table)] = table
            unit_cards[:len(cards)] = cards

        towers = np.zeros((6, len(TOWER_FEATURES)), dtype=np.float32)
        order = ("right", "left", "king") if flip else ("left", "right", "king")
        for k, (owner, slot) in enumerate([(team, s) for s in order]
                                          + [(1 - team, s) for s in order]):
            row = snap["towers"][(owner, slot)]
            if row is not None:
                towers[k] = (1.0, row["fraction"], min(row["hp"] / HP_SCALE, 4.0))

        hand_names = snap["hands"][team]
        queue = snap["queue"][team]
        hand = np.zeros(SLOTS + 1, dtype=np.int64)
        hand_info = np.zeros((SLOTS, len(HAND_FEATURES)), dtype=np.float32)
        mask = self.action_masks(team)
        playable = mask[1:].reshape(SLOTS, self.n_tiles).any(axis=1).tolist()
        for slot, card in enumerate(hand_names):
            hand[slot] = card_index(card)
            if card is None:
                hand_info[slot, 2] = 1.0
                continue
            cost = battle.play_cost(team, card)
            hand_info[slot, 0] = (cost if cost is not None else battle._cost(card)) / 10.0
            hand_info[slot, 1] = 1.0 if playable[slot] else 0.0
        next_card = queue[0] if queue else None
        hand[SLOTS] = card_index(next_card)

        side = battle.sides[team]
        other = battle.sides[1 - team]
        next_evo_ready = 0.0
        if battle._evo_plays:
            # Only a battle with an evolution slot flag counts cycles; the
            # observer's own hand only (the opponent's is hidden).
            for slot, index in enumerate(side.hand.slots):
                if index >= 0:
                    hand_info[slot, 3:6] = evo_readiness(side, index)
            if side.hand.queue:
                next_evo_ready = float(evo_readiness(side, side.hand.queue[0])[2])
        phase = snap["phase"]
        scalars = np.array([
            self.elixir_scalar(side.elixir / 10000.0),
            other.elixir / 100000.0 if self.observe_opponent_elixir else 0.0,
            min(snap["tick"] / REGULATION_TICKS, 4.0),
            1.0 if battle.timeline.section_type == OVERTIME else 0.0,
            1.0 if phase == 1 else 0.0,
            1.0 if phase == 2 else 0.0,
            1.0 if phase == 3 else 0.0,
            snap["crowns"][team] / 3.0,
            snap["crowns"][1 - team] / 3.0,
            (battle._cost(next_card) / 10.0) if next_card else 0.0,
            side.hand.cooldown_ms / 2000.0,
            next_evo_ready,
        ], dtype=np.float32)
        trackers = getattr(self, "_trackers", None)
        if trackers is None:
            trackers = self._trackers = {0: OpponentTracker(), 1: OpponentTracker()}
        opp_cards, opp_info, opp_scalars = trackers[team].update(battle, team).arrays(battle.tick)
        return {"units": units, "unit_cards": unit_cards, "towers": towers, "hand": hand,
                "hand_info": hand_info, "scalars": scalars, "action_mask": mask.copy(),
                "opp_cards": opp_cards, "opp_info": opp_info, "opp_scalars": opp_scalars}

    def _info(self, snap, played, opponent_played, illegal):
        me = self.agent_team
        winner = snap["winner"]
        if not snap["game_over"]:
            outcome = None
        elif winner is None:
            outcome = 0
        else:
            outcome = 1 if winner == me else -1
        return {
            "tick": snap["tick"],
            "agent_team": me,
            "battle_seed": self._episode_seed,
            "crowns": (snap["crowns"][me], snap["crowns"][1 - me]),
            "elixir": snap["elixir"][me],
            "game_over": snap["game_over"],
            "winner": winner,
            "outcome": outcome,
            "played": played,
            "opponent_played": opponent_played,
            "illegal_action": illegal,
            "units_dropped": self._units_dropped,
            "episode_return": getattr(self, "_episode_return", 0.0),
            "action_mask": self.action_masks(),
            # (learner's, opponent's) deck name of a sampled episode, else None.
            "deck_names": (None if self.setup is None else
                           (self.setup.deck_names[me], self.setup.deck_names[1 - me])),
        }


# -- flattening ---------------------------------------------------------------------

_FLAT_KEYS = ("units", "unit_cards", "towers", "hand", "hand_info", "scalars")


def flat_size(max_units=64):
    return (max_units * len(UNIT_FEATURES) + max_units + 6 * len(TOWER_FEATURES)
            + SLOTS + 1 + SLOTS * len(HAND_FEATURES) + len(SCALAR_FEATURES))


def flatten_observation(obs):
    """One float32 vector of the dict observation (card ids as raw float ids;
    embed them yourself). The action mask is not included."""
    return np.concatenate([np.asarray(obs[k], dtype=np.float32).ravel() for k in _FLAT_KEYS])


def register(env_id="crsim/Crsim-v0"):
    """Register with gymnasium (no-op without it). Returns the id."""
    if HAVE_GYMNASIUM:  # pragma: no cover
        from gymnasium.envs.registration import register as _register, registry
        if env_id not in registry:
            _register(id=env_id, entry_point="crsim.env:CrsimEnv")
    return env_id


# -- benchmark ------------------------------------------------------------------------

def run_episode(env, policy="random", seed=None):
    """Play one episode with ``policy`` for the learner; returns (steps, ticks, info, return).

    The policy reads the dict observation, so ``env`` must not use ``flat_obs``.
    """
    if env.flat_obs:
        raise ValueError("run_episode needs the dict observation (flat_obs=False)")
    policy = make_policy(policy)
    obs, info = env.reset(seed=seed)
    policy.reset(seed)
    ctx = PolicyContext(env, env.agent_team)
    total = 0.0
    steps = 0
    while True:
        action = policy.act(obs, env.action_masks(), ctx)
        obs, reward, terminated, truncated, info = env.step(action)
        total += reward
        steps += 1
        if terminated or truncated:
            return steps, info["tick"], info, total


def benchmark(episodes=1, frame_skip=5, seed=0, opponent="random", policy="random"):
    """Steps/s and ticks/s for full episodes."""
    env = CrsimEnv(opponent=opponent, frame_skip=frame_skip)
    t0 = time.perf_counter()
    steps = ticks = 0
    results = []
    for k in range(episodes):
        s, t, info, ret = run_episode(env, policy, seed=seed + k)
        steps += s
        ticks += t
        results.append((info["outcome"], info["crowns"], t, round(ret, 3)))
    elapsed = time.perf_counter() - t0
    t1 = time.perf_counter()
    for k in range(20):
        env.reset(seed=1000 + k)
    reset_ms = (time.perf_counter() - t1) / 20 * 1000
    return {"episodes": episodes, "steps": steps, "ticks": ticks, "seconds": elapsed,
            "steps_per_sec": steps / elapsed, "ticks_per_sec": ticks / elapsed,
            "reset_ms": reset_ms, "results": results}


if __name__ == "__main__":  # pragma: no cover
    import argparse
    parser = argparse.ArgumentParser(description="crsim env throughput benchmark")
    parser.add_argument("--episodes", type=int, default=2)
    parser.add_argument("--frame-skip", type=int, default=5)
    parser.add_argument("--opponent", default="random")
    parser.add_argument("--policy", default="random")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    print(benchmark(args.episodes, args.frame_skip, args.seed, args.opponent, args.policy))
