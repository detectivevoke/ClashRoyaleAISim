# Perception-bridge API for crsim.
#
# Contract: the development notes §1.1 (event schema) and §2.
# Engine facts this module rests on are ported from crforge
# core/src/main/java/org/crforge/core/battle/ @ 1f4243c4aec474199ba83edc329b651686c350c6.
"""The API the vision bridge drives: inject, fold events, fork, snapshot.

State is *derived*: `replay_from_seed(events)` builds a `Bridge` from an
append-only event log and nothing about it is accumulated across calls. A
`Bridge` wraps one `Battle`; `fork()` returns an independent copy so a
counterfactual can be tried without touching the original.

Coordinates are crsim's own game units (see docs/COORDINATES.md). A tile is
`crsim.tilemap.CELL_UNITS` = 500 units and the arena is 36 x 64 cells, so the
player's own back row is `y = 0` for team 0 and `y = 32000` for team 1. Card
arguments accept either a generated row name (`"Knight"`) or a numeric card id
from the shipped `gamedata.json` (`26000000`).
"""

import contextlib
import copy
import json
import math
import os
import types

from . import battle_snapshot as _snapshots
from . import evolution as _evolution
from . import card_aliases
from . import fold_checks
from . import fold_formation
from . import riders
from . import state as S
from . import tower_troops as tower_troops_mod
from .battle import Battle, Unit, WIDTH, HEIGHT, TICK_MS
from .card_data import CARDS as CURATED
from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import HERO_CARDS, HERO_CARD_PROJECTILES, HERO_GROUP_CARDS
from .card_data_all import PROJECTILES, SPELL_CARDS, resolve as resolve_card_row
from .card_data_all import SPELLS as ALL_SPELLS
from .route_search import _Buffers as _SearchBuffers
from .scaling import COMMON, EPIC, LEGENDARY, RARE
from .timeline import OVERTIME

# Per hero card (card_aliases.hero_card): the rows `activate_ability` may pick
# by card and slot besides the card's own, i.e. its hero body (HERO_CARDS) and,
# for the two heroes whose button lives on another body, that body
# (SPELL_HERO.Goblins_hero LinkedChampionCharacter GoblinHero_Flag_Building;
# the hero Tombstone's TombstoneHero_Monster_Passive).
_HERO_ABILITY_ROWS = {card: (row,) for card, row in HERO_CARDS.items()}
_HERO_ABILITY_ROWS["Goblins"] = ("GoblinHero", "GoblinHero_Flag_Building")
_HERO_ABILITY_ROWS["Tombstone"] = ("TombstoneHero", "TombstoneHero_Monster_Passive")
# A hero body whose own button is not its ability: a command on it goes to the
# banner / passive monster, which may not stand yet (the engine refuses then,
# unpaid), so it is a hero body for the refusal below.
_HERO_REDIRECT_ROWS = frozenset(("GoblinHero", "TombstoneHero"))

TILE = 500
ARENA_WIDTH = WIDTH * TILE
ARENA_HEIGHT = HEIGHT * TILE

# Side names in the order the towers are built: left, right, king.
TOWER_SIDES = ("left", "right", "king")
# (team, side_name) for every tower, in the order the step and snapshot visit them.
_TOWER_KEYS = tuple((team, side_name) for team in (0, 1) for side_name in TOWER_SIDES)

# The event kinds `replay_from_seed` can fold.  `None` is a §1.1 PlayEvent,
# which has no `kind` field; the vision plan's JSONL spells a play `"play"` or
# `"spell"` (a spell is still a PlayEvent), so both are accepted as plays.
PLAY_KINDS = (None, "play", "spell")
MATCH_KINDS = ("tower_destroyed", "match_end", "overtime")
# §1.1's new control events: an ability activation, a forced hand, a
# screen-read tower HP correction (`tower_hp`, written by the live reconciler
# in crsim.rl.live so a checkpoint restore or a re-fold keeps the write), and
# `body`, the vision fold's correction of one existing body (`Bridge.correct_body`).
CONTROL_KINDS = ("ability", "hand_change", "tower_hp", "body")
# A `body` line's `at` picks the live body of its card nearest it within this
# many game units (1.5 vision tiles): the line is decided on the fold's own
# board, so a replay finds it at distance 0 unless an earlier backfill moved it.
BODY_MATCH_RADIUS = 1500
# `inject`'s elapsed deploy for a body a `body` line places: fully deployed.
BODY_DEPLOYED_TICKS = 10 ** 6
# VISION_PLAN §17.3's append-only log lines.  They use `t`, never `kind`, so a
# `kind: "repair"` line is still an unknown kind (the §1.1 namespace stays
# closed) while the plan's own JSONL folds.
LOG_LINE_TYPES = ("repair", "desync")

# The snapshots' top-level keys.  This is the observation contract: one reader,
# one shape (§2.11).  Keep the set explicit so a change is a failing test.
SNAPSHOT_KEYS = frozenset((
    "tick", "towers", "units", "hands", "queue", "elixir", "phase", "crowns",
    "game_over", "winner",
))
TOWER_KEYS = frozenset(("team", "side", "slot", "hp", "max", "fraction"))
UNIT_KEYS = frozenset((
    "unit_id", "card_id", "card", "row", "team", "side", "x", "y", "position",
    "hp", "max", "fraction", "state", "level", "attached",
))


class TowerTable(dict):
    """The `snapshot()["towers"]` mapping, keyed by a JSON-safe ``"team:side"``.

    §1.1 writes the key as the Python tuple ``(team, side)``, but JSON object
    keys must be strings, and `observation()` has to survive ``json.dumps``.
    Tuple lookups are still accepted (``towers[(0, "left")]``) so existing
    Python consumers and `_snapshot_distance` keep working; ``items()`` and
    ``json.dumps`` see the canonical string form.
    """

    @staticmethod
    def key(team, side):
        return "%d:%s" % (int(team), side)

    @staticmethod
    def _normalise(key):
        if isinstance(key, tuple):
            return TowerTable.key(*key)
        return key

    def __getitem__(self, key):
        return super().__getitem__(self._normalise(key))

    def get(self, key, default=None):
        return super().get(self._normalise(key), default)

    def __contains__(self, key):
        return super().__contains__(self._normalise(key))

    def pop(self, key, *default):
        return super().pop(self._normalise(key), *default)


def tower_value(table, team, side):
    """A tower row from either a Snapshot's table or a JSON-round-tripped one."""
    value = table.get((team, side))
    if value is None:
        value = table.get(TowerTable.key(team, side))
    return value

# Damage the engine applies to a crown tower is scaled by this percentage of the
# unit's damage when the row publishes one; absent means 100%.

_CARD_NAMES_BY_ID = None
_CARD_IDS_BY_NAME = None
# resolved row name -> the id card_id's alias fallback answers (see _load_card_ids)
_CARD_IDS_BY_ROW = {}


def _load_card_ids():
    """Card id <-> row name, from the shipped client tables."""
    global _CARD_NAMES_BY_ID, _CARD_IDS_BY_NAME
    if _CARD_NAMES_BY_ID is not None:
        return
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "crsim", "data", "legacy", "gamedata.json")
    names = {}
    with open(path, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    for item in gamedata["items"]["spells"]:
        if item.get("id") is not None and item.get("name"):
            names[int(item["id"])] = item["name"]
    _CARD_NAMES_BY_ID = names
    _CARD_IDS_BY_NAME = {name: cid for cid, name in names.items()}
    # card_id's alias fallback, precomputed: the first shipped name (in table
    # order) whose resolved row is the key. It used to scan every shipped name
    # and resolve each one on every miss (a tower row, every unit, every tick).
    by_row = {}
    for candidate, row in _CARD_IDS_BY_NAME.items():
        by_row.setdefault(resolve_card_row(candidate), row)
    _CARD_IDS_BY_ROW.clear()
    _CARD_IDS_BY_ROW.update(by_row)


def card_name(card):
    """A card's own row name, from a row name or a numeric card id.

    A numeric id keeps its own identity: 26000041 is ``GoblinGang``, not the
    ``Goblin`` body it summons, so ``card_id(card_name(id)) == id``.
    """
    if isinstance(card, int):
        _load_card_ids()
        name = _CARD_NAMES_BY_ID.get(card)
        if name is None:
            raise KeyError("no card with id %r in the shipped tables" % (card,))
        return name
    return card_aliases.play_row(card)


def card_id(card):
    """A card's numeric id. Raises rather than answering None for an unknown row."""
    if isinstance(card, int):
        _load_card_ids()
        if card not in _CARD_NAMES_BY_ID:
            raise KeyError("no card with id %r in the shipped tables" % (card,))
        return card
    _load_card_ids()
    if card in _CARD_IDS_BY_NAME:
        return _CARD_IDS_BY_NAME[card]
    # A display name or key names its shipped card first: "Skeleton Army" is
    # SkeletonArmy (26000012), not the Skeleton body its row resolves to
    # (Skeletons, 26000010); "The Log" / "FireballSpell" are Log / Fireball.
    # A stats row keeps its own answer (FireballSpell, LogProjectileRolling
    # and body rows such as Goblin are rows, not card spellings).
    if type(card) is str and not _is_row(card):
        shipped = card_aliases.shipped_card(card)
        if shipped in _CARD_IDS_BY_NAME:
            return _CARD_IDS_BY_NAME[shipped]
    name = resolve_card_row(card)
    if name in _CARD_IDS_BY_NAME:
        return _CARD_IDS_BY_NAME[name]
    # Fall back to the first alias that resolves to this row.
    row = _CARD_IDS_BY_ROW.get(name)
    if row is not None:
        return row
    raise KeyError("no shipped card id for %r (row %r)" % (card, name))


def _is_row(card):
    """Whether `card` is itself a stats row name (not a display name or key)."""
    return (card in CURATED or card in ALL_CARDS or card in SPELL_CARDS
            or card in PROJECTILES or card in ALL_SPELLS)


# card -> its _safe_card_id answer. Bridge.step and snapshot ask it for every
# unit on every tick; the answer depends only on the static shipped tables.
_SAFE_CARD_IDS = {}


def _safe_card_id(card):
    """The shipped id of a card, or None for a non-card row such as a tower."""
    if card is None:        # Unit.played_card of a body that was not played
        return None
    try:
        return _SAFE_CARD_IDS[card]
    except (KeyError, TypeError):
        pass
    try:
        answer = card_id(card)
    except KeyError:
        answer = None
    if type(card) is str:
        # Only row names are memoised: an int/float key could alias another.
        _SAFE_CARD_IDS[card] = answer
    return answer


def _rarity(row):
    data = CURATED.get(row) or ALL_CARDS.get(row, {})
    return {"Common": COMMON, "Rare": RARE, "Epic": EPIC,
            "Legendary": LEGENDARY}.get(data.get("rarity", "Common"), COMMON)


def _copy_closure(fn, memo):
    """A nested function's deep copy: same code and globals, its cells and its
    default arguments (``lambda u=unit: ...`` binds like a cell) copied
    through ``memo``, so it acts on the copied objects. A module-level function
    and a nested one that binds nothing are shared, as copy does for any
    function."""
    if not (fn.__closure__ or fn.__defaults__ or fn.__kwdefaults__):
        return fn
    if "<locals>" not in fn.__qualname__:
        return fn
    cells = None
    if fn.__closure__:
        cells = tuple(types.CellType() for _ in fn.__closure__)
    clone = types.FunctionType(fn.__code__, fn.__globals__, fn.__name__, None, cells)
    clone.__qualname__ = fn.__qualname__
    # Memoised before anything is copied: a closure that reaches itself
    # (a recursive helper, an object holding its own listener) closes the loop.
    memo[id(fn)] = clone
    if fn.__defaults__:
        clone.__defaults__ = copy.deepcopy(fn.__defaults__, memo)
    if fn.__kwdefaults__:
        clone.__kwdefaults__ = copy.deepcopy(fn.__kwdefaults__, memo)
    if fn.__dict__:
        clone.__dict__.update(copy.deepcopy(fn.__dict__, memo))
    for cell, source in zip(cells or (), fn.__closure__ or ()):
        try:
            contents = source.cell_contents
        except ValueError:      # an unbound cell stays unbound
            continue
        cell.cell_contents = copy.deepcopy(contents, memo)
    return clone


@contextlib.contextmanager
def _deepcopy_closures():
    """Lets copy.deepcopy copy closures (see _copy_closure) for the duration.

    The engine installs closures over its own objects after construction
    (movement.apply_row_columns' charge queries, a Duchess slot's hit
    listener, ...). copy treats every function as atomic, so a fork would keep
    calling into the source battle. Functions leave copy's atomic set (3.14
    short-cuts it before the dispatch table) and gain a dispatch entry; both
    are restored on exit. test_fork_fidelity guards this against a change in
    copy's internals: a closure left shared fails its no-shared-state check.
    A closure can also hold a module (a function-local import), which copy
    cannot copy at all; modules are shared for the duration.
    """
    atomic = getattr(copy, "_atomic_types", None)
    was_atomic = atomic is not None and types.FunctionType in atomic
    dispatch = copy._deepcopy_dispatch
    overrides = {types.FunctionType: _copy_closure,
                 types.ModuleType: lambda module, memo: module}
    previous = {kind: dispatch.get(kind) for kind in overrides}
    if was_atomic:
        atomic.discard(types.FunctionType)
    dispatch.update(overrides)
    try:
        yield
    finally:
        for kind, copier in previous.items():
            if copier is None:
                del dispatch[kind]
            else:
                dispatch[kind] = copier
        if was_atomic:
            atomic.add(types.FunctionType)


_SHARED = {"loaded": None, "memo": None, "seen": None}


def _shared_constants():
    """{id: object} for the module-level read-only data a battle points into.

    A fork shares these with its source exactly as two fresh battles share
    them, instead of holding private copies (which only cost time and break
    ``is`` between an object the fork copied and one it creates later, such
    as an activation's ability row and its slot's). test_fork_fidelity checks
    that no other module-level object is copied by a fork.
    """
    import sys
    from . import abilities, timeline
    loaded = abilities._LOADED
    # Nothing was imported or loaded since the last call (every fork makes one).
    if _SHARED["memo"] is not None and _SHARED["seen"] == (id(loaded), len(sys.modules)):
        return _SHARED["memo"]
    _SHARED["seen"] = (id(loaded), len(sys.modules))
    modules = [module for name, module in list(sys.modules.items())
               if (name == "crsim" or name.startswith("crsim.")) and module is not None]
    key = (loaded, len(modules))
    if _SHARED["memo"] is None or _SHARED["loaded"] != key:
        constants = list(vars(timeline.DEFAULT_TIMELINE).values())
        if loaded is not None:
            constants.extend(loaded[0].values())
        # Every module constant (an UPPER_CASE global: the card tables, the
        # target-indicator rows, TOWER_TROOPS, DEFAULT_FLAGS, NONE_ENTRY, ...)
        # and every container inside it, plus the objects those containers
        # hold (not walked further). A closure such as a charge query's closes
        # over its row; a unit keeps its row's sub-dicts. The arena tile map is
        # copied anyway: fork puts its own copy in the memo after these.
        stack = [value for module in modules
                 for name, value in vars(module).items()
                 if name.isupper() and not isinstance(value, (types.ModuleType, type))]
        seen = set()
        while stack:
            obj = stack.pop()
            if isinstance(obj, (int, float, str, bool, type(None), bytes, types.ModuleType,
                                type, types.FunctionType, types.BuiltinFunctionType)):
                continue
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            constants.append(obj)
            if isinstance(obj, tuple):
                stack.extend(obj)
                continue
            if isinstance(obj, dict):
                stack.extend(obj.values())
            elif isinstance(obj, (list, set, frozenset)):
                stack.extend(obj)
        _SHARED["memo"] = {id(obj): obj for obj in constants
                           if not isinstance(obj, (int, float, str, bool, type(None)))}
        _SHARED["loaded"] = key
    return _SHARED["memo"]


def _root_state(bridge):
    """The Bridge's own attributes in a snapshot: a fork's event list and log start empty."""
    return {**bridge.__dict__, "events": [], "_log": []}


def _rekey(by_id, memo):
    """A dict keyed by ``id(obj)`` with each key moved to ``id`` of obj's copy and
    each value replaced by its copy (both through the fork's deepcopy memo)."""
    rekeyed = {}
    for key, value in by_id.items():
        target = memo.get(key)
        if target is None:
            continue
        rekeyed[id(target)] = memo.get(id(value), value)
    return rekeyed


class Bridge:
    """One battle plus the operations the perception bridge needs.

    Wrapping rather than subclassing keeps the ported engine untouched: every
    step still goes through `Battle.step`, so replay fidelity is unaffected.
    """

    def __init__(self, decks=None, levels=None, king_levels=(11, 11), seed=0x12345678,
                 heroes=None, card_levels=None, player_words=None,
                 tower_troops=None, tower_levels=None, start_cooldown=True,
                 slot_flags=None):
        # tower_troops: each side's princess-slot selection (tower_troops.PRINCESS,
        # CANNONEER, DAGGER_DUCHESS, ROYAL_CHEF, or a plain name such as "Dagger Duchess"
        # or the vision class "cannoneer-tower"); tower_levels: their level, default the
        # king's. None keeps the Princess at the king's level (see tower_troops.py).
        # start_cooldown: the real game refuses every play for the first 4.5 s
        # (client global LOGIC_BATTLE_START_COOLDOWN; docs/MATCH_RULES.md M8), so
        # a policy acting through `bridge.battle.play_card` gets the real lock.
        # Observed plays go through inject, which the lock never touches.
        self._init = dict(decks=decks, levels=levels, king_levels=king_levels,
                          heroes=heroes, card_levels=card_levels,
                          player_words=player_words, tower_troops=tower_troops,
                          tower_levels=tower_levels, start_cooldown=start_cooldown,
                          slot_flags=slot_flags)
        self.battle = Battle(seed=seed, **self._init)
        self.seed_value = seed
        self.events = []
        self._log = []
        # The output bus is edge-triggered for match_end: one record per match,
        # not one per step after the king falls.
        self._match_ended = False

    # -- §2.8 determinism ---------------------------------------------------

    def seed(self, value):
        """Re-seed. Refused once the battle has stepped, so a run cannot silently diverge."""
        if self.battle.tick != 0:
            raise RuntimeError("cannot re-seed a battle that has already stepped")
        self.seed_value = value
        self.battle = Battle(seed=value, **self._init)
        self.events = []
        self._log = []
        self._match_ended = False

    # -- §2.1 injection -----------------------------------------------------

    def inject(self, team, card, x, y, deploy_ticks=0):
        """Place one body for `team` at `(x, y)` with `deploy_ticks` already elapsed.

        Bypasses the deck, the elixir and the deployment-area rule: the bridge
        injects what the camera saw, not what a player could afford. Returns the
        unit id, or ``None`` for a spell (a spell has no body to identify).
        Re-injecting a live unit of the same team and card within one tile
        updates its deploy timer instead of creating a duplicate, so a unit seen
        mid-walk keeps its elapsed deploy time.  An already-deployed body is
        never returned to its deploy second; a body still deploying takes the
        observed elapsed time as the estimate.
        """
        if team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        try:
            finite = math.isfinite(x) and math.isfinite(y)
        except TypeError:
            finite = False
        if not finite:
            raise ValueError("(%r, %r) is not a finite point" % (x, y))
        if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
            raise ValueError("(%r, %r) is outside the arena" % (x, y))
        if isinstance(deploy_ticks, bool) or not isinstance(deploy_ticks, int):
            raise ValueError("deploy_ticks must be a non-negative integer")
        if deploy_ticks < 0:
            raise ValueError("deploy_ticks must not be negative")
        # A spell card is its own row. `resolve_card_row` maps several spells to
        # the body they summon ("Rage" -> "RageBottle"), which used to inject a
        # bottle instead of creating the spell's effect. This is the same rule
        # `Battle.play_card` applies. A numeric id already names the shipped row.
        # One resolution for every spelling of a card (CONTRACT D2/D9).
        name = card_aliases.play_row(card)
        row = name if name in SPELL_CARDS else resolve_card_row(name)
        # The engine's fixed-point maths is integer-only; a §1.1 `tile` is a pair
        # of floats, so a raw float coordinate crashed the first projectile.
        point = (int(x), int(y))
        level = self._inject_level(team, card, name, row)

        # A spell is not a body: it is queued so the engine's spell path (or its
        # projectile) resolves it, exactly as play_card would. Creating a Unit for
        # it raised KeyError, so an event log containing a spell could not fold.
        spell_row = ALL_SPELLS.get(name, {})
        # Exactly `Battle.play_card`'s non-body rule.  Do NOT treat a troop with
        # an effect row as a spell: MegaKnight publishes the MegaKnightAppear
        # projectile, but injecting MegaKnight must still create the body.
        is_spell = (name in SPELL_CARDS or name in ("FireballSpell", "LogProjectileRolling")
                    or name in PROJECTILES)
        if is_spell:
            # The curated deck rows FireballSpell/LogProjectileRolling are
            # projectile rows, not SPELLS rows: `_tick_spells` cannot resolve
            # them and silently dealt zero. Queue them on the spawn path, which
            # is the path `Battle.play_card` uses for the same rows.
            projectile = (name in ("FireballSpell", "LogProjectileRolling")
                          or name in PROJECTILES or bool(spell_row.get("projectile")))
            if not self._pending_has(team, name, point):
                if projectile:
                    self.battle.pending_spawns.append((self.battle.time_ms, team, name,
                                                       point[0], point[1], level, 0))
                else:
                    self.battle.pending_spells.append((self.battle.time_ms, team, name,
                                                       point[0], point[1]))
            self._record_inject(team, name, point, deploy_ticks, spell=True)
            return None

        existing = self._find_live(team, name, point[0], point[1])
        if existing is not None:
            self._set_deploy_elapsed(existing, deploy_ticks, fresh=False)
            self._record_inject(team, name, point, deploy_ticks, spell=False)
            return existing.id

        data = ALL_CARDS.get(row) or CURATED.get(name) or {}
        kind = "building" if data.get("is_building") else "troop"
        unit = Unit(self.battle, self.battle._new_id(), team, kind, point[0], point[1],
                    name, level=level)
        self.battle._register(unit)
        # A body seen on its tile has already tunnelled there (Miner); a Goblin
        # Drill's dig is the drill building by then, its surfacing hit landing
        # only at the first frame it is seen.
        surfaced = unit.surface_in_place(hit=deploy_ticks == 0)
        if surfaced is not unit:
            # The dig was never seen: it leaves the roster at once.
            self.battle._retire(unit)
            self.battle.units.remove(unit)
            unit = surfaced
        self._set_deploy_elapsed(unit, deploy_ticks, fresh=True)
        self._attach_riders(unit)
        self._record_inject(team, name, point, deploy_ticks, spell=False)
        return unit.id

    def inject_play(self, team, card, x, y, deploy_ticks=0, evolved=False):
        """Fold one card play: every body of the card's formation (CONTRACT D3).

        `inject` stays one body (§2.1).  A play of a multi-unit card places the
        formation `Battle.play_card` would, without the deck, the elixir or the
        deployment rule; any other card is exactly `inject`.  Returns the unit
        ids placed or updated (``[]`` for a spell).

        A card spelling (key or display name) of a card the team's deck holds
        folds as the deck's own row, the row `Battle.play_card` plays: the
        2.8 Hog Cycle deck holds Fireball as the curated ``FireballSpell``,
        which `card_aliases.play_row("fireball")` answers with the generated
        ``Fireball`` row (its projectile 688 damage, the deck's 689; vision-e2e
        tests/test_policy_obs.py).  An explicit row name or id keeps its own.

        `evolved` (a line's ``evolved: true``) folds the card's evolved play: the
        formation's bodies are the evolved rows (`fold_formation.inject_evolved_play`).
        """
        card = self._deck_row(team, card)
        return fold_formation.inject_play(self, team, card, x, y, deploy_ticks,
                                          evolved=evolved)

    def _deck_row(self, team, card):
        """The team's deck row for a card spelling of a card it holds, else ``card``."""
        if not isinstance(card, str) or card_aliases._is_row(card):
            return card
        for match_card in self.battle.sides[team].deck:
            if card_aliases.same_card(match_card.name, card):
                return match_card.name
        return card

    def _attach_riders(self, unit):
        """An injected SpawnAttach body carries its riders, as a played one does.

        Goblin Giant's two Spear Goblins and the Ram's rider (crsim.riders) are
        part of the one body the camera sees; they are made here after it (the
        inject has no card-play order to honour) and share its deploy timer.
        Each is published with ``attached: True`` so a consumer counting bodies
        skips it. A row without riders costs one cached lookup.
        """
        if riders.rider_spec(unit.row) is None:
            return
        made = riders.make_riders(self.battle, unit.side, unit.row, unit.entity.x,
                                  unit.entity.y, unit.level)
        riders.attach(unit, made)
        for rider in made:
            rider.deploy_countdown = unit.deploy_countdown
            rider.entity.deploy_countdown = 0
            rider.entity.state = unit.entity.state

    def _inject_level(self, team, card, name, row):
        """A card's level, matching the spelling the caller's level table uses.

        `card_levels` is keyed by the gamedata card name, while `inject` may be
        handed an id, a display name or a resolved row (`GoblinHut` resolves to
        `GoblinHut_Rework`).  Searching the table for any key that names the same
        row keeps an alias from silently using the side default.  The side
        default is still the last resort, as `Battle._level` documents.
        """
        levels = self.battle.card_levels[team]
        default = self.battle.levels[team]
        if not levels:
            return default
        for candidate in (card, name, row):
            if isinstance(candidate, (str, int)) and candidate in levels:
                return levels[candidate]
        for key, value in levels.items():
            try:
                if key == row or resolve_card_row(str(key)) == row:
                    return value
            except (KeyError, TypeError):
                continue
        return default

    def _record_inject(self, team, name, point, deploy_ticks, spell):
        """One `inject` record on both the private log and the §2.10 output bus."""
        record = {"tick": self.battle.tick, "kind": "inject", "team": team,
                  "card_id": _safe_card_id(name), "card": name,
                  "tile": point, "deploy_ticks": deploy_ticks, "spell": spell}
        self._log.append(record)
        self.events.append(dict(record))

    def _pending_has(self, team, name, point):
        """Whether an identical spell is already queued at this tick.

        Spells have no body for `_find_live` to dedupe, so a replayed duplicate
        PlayEvent would otherwise deal its damage twice.
        """
        for entry in self.battle.pending_spells:
            if (entry[0] == self.battle.time_ms and entry[1] == team
                    and entry[2] == name and int(entry[3]) == point[0]
                    and int(entry[4]) == point[1]):
                return True
        for entry in self.battle.pending_spawns:
            if (entry[0] == self.battle.time_ms and entry[1] == team
                    and entry[2] == name and int(entry[3]) == point[0]
                    and int(entry[4]) == point[1]):
                return True
        return False

    def _find_live(self, team, name, x, y):
        for unit in self.battle.units:
            if unit.dead or unit.side != team or unit.kind in ("king", "princess"):
                continue
            if unit.entity.attached:
                # A rider is part of its parent's body, never a match of its own
                # (the RamRider rider row resolves to Ram, the card's body row).
                continue
            if resolve_card_row(unit.card) != resolve_card_row(name):
                continue
            if abs(unit.entity.x - x) <= TILE and abs(unit.entity.y - y) <= TILE:
                return unit
        return None

    def _set_deploy_elapsed(self, unit, deploy_ticks, fresh):
        """Sets the deploy timer from the elapsed ticks, never *raising* it.

        A fresh body takes the computed timer exactly, because `Unit.__init__`
        may already have set a different sentinel (an underground unit starts at
        zero before it surfaces).  A re-injection of a body that has *finished*
        deploying is an observation, not a reset: it must not be put back into
        its deploy second by a frame that understates the elapsed time (§2.1's
        317 tower HP subsidy).  A body still deploying is stationary, so its
        observed elapsed time is the best estimate and may be corrected either
        way; the fold's pinned replay timing rests on that.
        """
        data = ALL_CARDS.get(unit.row) or CURATED.get(unit.card) or {}
        total_ms = data.get("deploy_time", 0) or 0
        computed = max(0, total_ms - deploy_ticks * TICK_MS)
        if fresh or unit.deploy_countdown > 0:
            remaining = computed
        else:
            remaining = 0
        unit.deploy_countdown = remaining
        # Deliberately not mirrored onto the entity: Battle._spawn does not
        # either, and the validator's deploying-unit refusal is inert until
        # crforge's WAITING state is ported. Mirroring it here made an injected
        # deploying unit immune to spells while an identical _spawn'd unit was
        # not.
        unit.entity.deploy_countdown = 0
        if remaining > 0:
            unit.entity.state = S.DEPLOYING
        elif unit.entity.state == S.DEPLOYING:
            unit.entity.state = S.MOVING

    def inject_hero(self, team, card, x, y, deploy_ticks=0):
        """Place one **hero-form** body for `team` at `(x, y)`.

        The fold uses this for a card the log declares a hero (an `ability`
        event names it).  `inject` cannot be reused: it builds a plain body from
        the card's base row, and only a body whose `row_override` is the hero row
        carries an ability charge (`Unit.hero_form`).  `Battle._spawn` installs
        the same override for a deck hero; the fold bypasses the deck, so it
        needs this path instead.  Validation, dedupe and deploy handling match
        `inject`.  A card whose shipped hero form is several bodies (Tombstone)
        is injected as its single main hero body: splitting the fold's one
        event into the dummy/passive children is `_spawn`'s job, and the body's
        ability charge is what this path exists to make reachable.

        The hero card is `card_aliases.hero_card` of `card` (any spelling), and
        its body the generated `HERO_CARDS` row, never the `HERO_BY_BASE` row
        chain: hero Goblins fold as their formation of four `GoblinHero`
        (SPELL_HERO.Goblins_hero SummonCharacter x4) and the call returns the
        list of their ids, as `inject_play` does; a hero Barbarian Barrel folds
        as its spell (``None``), the engine rolling the hero log, which leaves
        `BarbLogBarbarianHero`, for a `team` that `Battle.heroes` declares it
        for (this call declares it for `team`).
        """
        if team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        try:
            finite = math.isfinite(x) and math.isfinite(y)
        except TypeError:
            finite = False
        if not finite:
            raise ValueError("(%r, %r) is not a finite point" % (x, y))
        if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
            raise ValueError("(%r, %r) is outside the arena" % (x, y))
        if isinstance(deploy_ticks, bool) or not isinstance(deploy_ticks, int):
            raise ValueError("deploy_ticks must be a non-negative integer")
        if deploy_ticks < 0:
            raise ValueError("deploy_ticks must not be negative")
        name = card_name(card) if isinstance(card, int) else resolve_card_row(card)
        hero = card_aliases.hero_card(card)
        if hero is None:
            raise ValueError("%r has no hero form" % (name,))
        hero_row = card_aliases.hero_row(hero)
        if hero in HERO_GROUP_CARDS:
            return fold_formation.inject_play(self, team, hero, x, y, deploy_ticks,
                                              body=hero_row)
        if hero in HERO_CARD_PROJECTILES:
            self.battle.heroes.add((team, hero))
            return self.inject(team, hero, x, y, deploy_ticks)
        point = (int(x), int(y))
        level = self._inject_level(team, card, name, hero_row)
        existing = self._find_live(team, name, point[0], point[1])
        if existing is not None:
            self._set_deploy_elapsed(existing, deploy_ticks, fresh=False)
            self._record_inject(team, name, point, deploy_ticks, spell=False)
            return existing.id
        data = ALL_CARDS.get(hero_row) or ALL_CARDS.get(name) or CURATED.get(name) or {}
        kind = "building" if data.get("is_building") else "troop"
        unit = Unit(self.battle, self.battle._new_id(), team, kind, point[0], point[1],
                    name, level=level, row_override=hero_row)
        self.battle._register(unit)
        # A body seen on its tile has already tunnelled there (Miner); a Goblin
        # Drill's dig is the drill building by then, its surfacing hit landing
        # only at the first frame it is seen.
        surfaced = unit.surface_in_place(hit=deploy_ticks == 0)
        if surfaced is not unit:
            # The dig was never seen: it leaves the roster at once.
            self.battle._retire(unit)
            self.battle.units.remove(unit)
            unit = surfaced
        self._set_deploy_elapsed(unit, deploy_ticks, fresh=True)
        self._attach_riders(unit)
        self._record_inject(team, name, point, deploy_ticks, spell=False)
        return unit.id

    def inject_evolved(self, team, card, x, y, deploy_ticks=0):
        """Place one **evolved** body for `team` at `(x, y)`: a play line with
        `evolved: true` (docs/CONTRACT.md).

        The body is the card's evolved row (`Knight_EV1`), made by the battle's
        evolution runtime, so its evolution's hooks run; `unit.card` stays the
        base card. A card whose evolution summons no body (an evolved spell) or a
        card with no live evolution is injected as `inject` does: the line is
        still folded, only the evolved effect is not modelled for it. Validation,
        dedupe and deploy handling match `inject`.
        """
        name = card_name(card) if isinstance(card, int) else card
        spell = _evolution.evolved_spell(name)
        row = spell.summon_character if spell is not None else None
        if row is None or not self.battle.evolution.owns(row):
            return self.inject(team, card, x, y, deploy_ticks)
        if team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        try:
            finite = math.isfinite(x) and math.isfinite(y)
        except TypeError:
            finite = False
        if not finite:
            raise ValueError("(%r, %r) is not a finite point" % (x, y))
        if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
            raise ValueError("(%r, %r) is outside the arena" % (x, y))
        if isinstance(deploy_ticks, bool) or not isinstance(deploy_ticks, int):
            raise ValueError("deploy_ticks must be a non-negative integer")
        if deploy_ticks < 0:
            raise ValueError("deploy_ticks must not be negative")
        base = resolve_card_row(name)
        point = (int(x), int(y))
        existing = self._find_live(team, base, point[0], point[1])
        if existing is not None:
            self._set_deploy_elapsed(existing, deploy_ticks, fresh=False)
            self._record_inject(team, base, point, deploy_ticks, spell=False)
            return existing.id
        level = self._inject_level(team, card, name, base)
        unit = self.battle.evolution.spawn_unit(team, row, point[0], point[1], level=level)
        unit.surface_in_place()
        self._set_deploy_elapsed(unit, deploy_ticks, fresh=True)
        self._record_inject(team, base, point, deploy_ticks, spell=False)
        return unit.id

    # -- §2.2 stepping without a built-in opponent ---------------------------

    def step(self, count=1):
        """Advance the battle. The engine runs no opponent: only the two sides'
        elixir and hands advance, and any unit already placed acts.

        Each step is diffed so the §2.10 event bus is fed.
        """
        if count < 0:
            raise ValueError("count must not be negative")
        for _ in range(count):
            # Values carry enough context that a unit removed during the step can
            # still be reported with its team and card.
            # The card row is kept and turned into its id only for a unit that
            # is removed this step (_observe_step).
            before = {unit.id: (unit.hp.hit_points if unit.hp else 0, unit.side, unit.card)
                      for unit in self.battle.units}
            towers = self._towers()
            for key in _TOWER_KEYS:
                tower = towers.get(key)
                if tower is not None and tower.hp is not None:
                    before[key] = (tower.hp.hit_points, key[0], key[1])
            self.battle.step(continue_after_end=True)
            self._observe_step(before)

    # -- §2.3 / §2.4 hand control -------------------------------------------

    def set_hand(self, team, cards):
        """Force a team's four slots. Returns False when a card is not in the deck.

        The queue keeps the rest of the deck in its existing order, so the
        next-card preview stays consistent: the cards already queued keep their
        relative order (minus the ones forced into the hand), and a card the
        forced hand displaced from a slot joins the back of the queue in slot
        order, as a played card would.
        """
        side = self.battle.sides[team]
        deck = [match_card.name for match_card in side.deck]
        cards = list(cards)
        forced = [card_name(card) for card in cards]
        if len(forced) != 4:
            raise ValueError("a hand is four cards")
        indices = []
        used = set()
        for card in cards:
            index = None
            for k, deck_name in enumerate(deck):
                if k in used:
                    continue
                # CONTRACT D5: a key or display name addresses its deck row
                # (fireball -> FireballSpell, the-log -> LogProjectileRolling).
                if card_aliases.same_card(deck_name, card):
                    index = k
                    break
            if index is None:
                return False
            used.add(index)
            indices.append(index)
        rest = []
        for k in list(side.hand.queue) + list(side.hand.slots):
            if 0 <= k < len(deck) and k not in used and k not in rest:
                rest.append(k)
        # A deck index neither the slots nor the queue held (a hand built by
        # hand) still belongs to the cycle; it goes last, in deck order.
        rest.extend(k for k in range(len(deck)) if k not in used and k not in rest)
        side.hand.slots = list(indices)
        side.hand.queue = rest
        return True

    def get_hand(self, team):
        """The four slot cards as row names (``None`` for an empty slot)."""
        side = self.battle.sides[team]
        return [deck_name(side, index) if index >= 0 else None
                for index in side.hand.slots]

    def get_queue(self, team):
        side = self.battle.sides[team]
        return [deck_name(side, index) for index in side.hand.queue]

    # -- §2.5 record a play without a body ----------------------------------

    def note_played_card(self, team, card):
        """Record that a team played a card, cycling its hand, without placing a body.

        Returns True when the card was in one of the four slots and was played
        (elixir spent, slot emptied, card queued).  A deck card that is not in
        a slot cannot be played, as `Battle.play_card` also refuses: the call
        returns False and changes nothing.  A card outside the deck raises
        `KeyError`.
        """
        name = card_name(card)
        side = self.battle.sides[team]
        in_deck = [index for index, match_card in enumerate(side.deck)
                   if card_aliases.same_card(match_card.name, card)]
        if not in_deck:
            raise KeyError("%r is not in team %d's deck" % (name, team))
        held = [index for index in in_deck if side.hand.slot_of(index) >= 0]
        if not held:
            return False
        index = held[0]
        match_card = side.deck[index]
        # Read before the play moves the count: a card in an evolution slot whose
        # count has reached its cost is played evolved (docs/CONTRACT.md).
        evolved = _evolution.decide(side, index).evolved
        side.play(index)
        entry = {"tick": self.battle.tick, "kind": "play", "team": team,
                 "card_id": _safe_card_id(match_card.name), "card": match_card.name}
        if evolved:
            entry["evolved"] = True
        self._log.append(entry)
        return True

    def activate_ability(self, team, unit_id=None, slot=None, card=None):
        """Activate a hero body's ability for `team`.

        Addressing follows the §1.1 AbilityEvent: either the exact `unit_id`, or
        the `slot`-th (0-based) live body of `card` for that team.  A body must be
        a hero form, i.e. the fold must have declared its card in an `ability`
        event so the play spawned the hero row; naming a plain body is a loud
        refusal rather than a silent no-op.

        Returns ``True`` when the engine started the ability and ``False`` when
        it refused one the body does not have (already spent, or on cooldown).
        A duplicated ability line is therefore a no-op, like a duplicate
        `tower_destroyed`, instead of failing the whole fold.
        """
        if isinstance(team, bool) or team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        if unit_id is not None:
            if isinstance(unit_id, bool) or not isinstance(unit_id, int):
                raise ValueError("unit_id must be an integer, got %r" % (unit_id,))
            if unit_id < 0:
                raise ValueError("unit_id must not be negative")
            if slot is not None:
                raise ValueError("give unit_id or slot, not both")
            target = None
            for unit in self.battle.units:
                if unit.id == unit_id and not unit.dead:
                    target = unit
                    break
            if target is None:
                raise ValueError("ability names no live unit %r" % (unit_id,))
            if target.side != team:
                raise ValueError("unit %r is not on team %d" % (unit_id, team))
        else:
            if card is None:
                raise ValueError("ability needs unit_id or card")
            if slot is None:
                slot = 0
            if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
                raise ValueError("slot must be a non-negative integer, got %r" % (slot,))
            name = card_name(card) if isinstance(card, int) else resolve_card_row(card)
            # A hero card's bodies: its plain rows, its hero body (a hero
            # Barbarian Barrel's barbarian is not a BarbLog row) and the body
            # that owns its ability once that body stands (the hero goblins'
            # banner, the hero Tombstone's passive monster).
            hero_rows = _HERO_ABILITY_ROWS.get(card_aliases.hero_card(card), ())
            candidates = sorted(
                (unit for unit in self.battle.units
                 if not unit.dead and unit.side == team
                 and (resolve_card_row(unit.card) == resolve_card_row(name)
                      or unit.row in hero_rows)),
                key=lambda unit: unit.id)
            if slot >= len(candidates):
                raise ValueError("team %d has no live %r at slot %d"
                                 % (team, name, slot))
            target = candidates[slot]
        owner = target
        if not target.hero_form and self.battle.heroes:
            # The engine sends a command on a hero goblin or a hero Tombstone to
            # the body that owns the ability (hero_abilities_more.ability_body_id).
            from . import hero_abilities_more
            owner_id = hero_abilities_more.ability_body_id(self.battle, target.id)
            owner = next((unit for unit in self.battle.units if unit.id == owner_id),
                         target)
        if not owner.hero_form and target.row not in _HERO_REDIRECT_ROWS:
            raise ValueError("unit %d is not a hero body: name its card in the "
                             "ability event so the fold spawns the hero form"
                             % (target.id,))
        return self.battle.activate_ability(target.id)

    # -- §2.6 tower HP ------------------------------------------------------

    def _towers(self):
        """``{(team, side_name): unit}`` for every standing tower, in one pass.

        Each key holds what ``_tower(team, side_name)`` answers (the first live
        match in roster order); a missing key is its None.
        """
        found = {}
        for unit in self.battle.units:
            if unit.dead:
                continue
            kind = unit.kind
            if kind == "king":
                key = (unit.side, "king")
            elif kind == "princess" and unit.slot in ("left", "right"):
                key = (unit.side, unit.slot)
            else:
                continue
            if key not in found:
                found[key] = unit
        return found

    def _tower(self, team, side_name):
        for unit in self.battle.units:
            if unit.side != team or unit.dead:
                continue
            if side_name == "king" and unit.kind == "king":
                return unit
            if side_name != "king" and unit.kind == "princess" and unit.slot == side_name:
                return unit
        return None

    @staticmethod
    def _check_tower_target(team, side):
        """Reject a mistyped team/side instead of silently answering no tower."""
        if team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        if side not in TOWER_SIDES:
            raise ValueError("side must be one of %r" % (TOWER_SIDES,))

    def set_tower_hp(self, team, side, fraction):
        """Set a tower's HP from a fraction of its maximum.

        Refuses a fraction that is not in (0, 1]: destroying a tower has side
        effects (the crown, King activation, lane retargeting) that must not be
        skipped by writing zero. Use `destroy_tower` for that.
        """
        self._check_tower_target(team, side)
        if not (0.0 < fraction <= 1.0):
            raise ValueError("fraction must be in (0, 1]; use destroy_tower to remove one")
        tower = self._tower(team, side)
        if tower is None or tower.hp is None:
            return False
        value = max(1, int(round(fraction * tower.hp.maximum)))
        tower.hp.hit_points = min(value, tower.hp.maximum)
        return True

    def destroy_tower(self, team, side):
        """Destroy a tower through the engine's own death path (crown, King wake, retarget)."""
        self._check_tower_target(team, side)
        tower = self._tower(team, side)
        if tower is None:
            return False
        if tower.hp is not None:
            tower.hp.hit_points = 0
        self.battle.on_death(tower)
        self.events.append({"tick": self.battle.tick, "kind": "tower_destroyed",
                            "team": team, "side": side})
        return True

    # -- body correction (the vision fold's closed loop) ---------------------

    def correct_body(self, team, card, x, y, at=None, hp=None):
        """Make the camera's reading of one existing body true in the battle.

        The vision fold is open loop: a body enters it only through its play
        line, so a body that drifted from the one on screen, or that the fold
        killed while the camera still sees it, is otherwise re-detected as a
        new play. This is the fold's correction (a `body` log line):

        * with `at`, the live body of `team`'s `card` nearest `at` within
          `BODY_MATCH_RADIUS` (ties: the lower id) is moved to `(x, y)`: its
          position and previous position (a correction is not a step of
          movement), its lane and its route (re-searched from the new point);
          its target and every timer are kept. A building never moves.
        * with no such body (or no `at`), one deployed body of the card's body
          row is placed at `(x, y)` (`inject`; the deck, elixir and deploy
          rules are bypassed as for any fold line);
        * `hp`, a fraction in (0, 1], is written to the chosen body.

        A ground body is never put on water (the river or an off-lane cell):
        the call does nothing and answers None. Returns the body's unit id.
        """
        if team not in (0, 1):
            raise ValueError("team must be 0 or 1")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                   and math.isfinite(v) for v in (x, y)):
            raise ValueError("(%r, %r) is not a finite point" % (x, y))
        if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
            raise ValueError("(%r, %r) is outside the arena" % (x, y))
        if hp is not None and not (0.0 < hp <= 1.0):
            raise ValueError("hp must be a fraction in (0, 1]")
        name = card_aliases.play_row(card)
        row = resolve_card_row(name)
        if name in SPELL_CARDS or row in SPELL_CARDS:
            raise ValueError("%r is a spell: it has no body to correct" % (card,))
        point = (int(x), int(y))
        unit = None
        if at is not None:
            ax, ay = at
            best = None
            limit = BODY_MATCH_RADIUS * BODY_MATCH_RADIUS
            for other in self.battle.units:
                if (other.dead or other.removed or other.side != team
                        or other.kind in ("king", "princess") or other.entity.attached
                        or resolve_card_row(other.card) != row):
                    continue
                dx, dy = other.entity.x - ax, other.entity.y - ay
                key = (dx * dx + dy * dy, other.id)
                if key[0] <= limit and (best is None or key < best[0]):
                    best = (key, other)
            unit = None if best is None else best[1]
        tile_map = self.battle.tile_map
        water = tile_map.is_water(point[0] // TILE, point[1] // TILE)
        if unit is not None:
            if water and not unit.entity.air:
                return None
            if unit.kind != "building":
                self._move_body(unit, point)
        else:
            data = ALL_CARDS.get(row) or CURATED.get(name) or {}
            if water and not data.get("flying_height"):
                return None
            unit_id = self.inject(team, name, point[0], point[1],
                                  deploy_ticks=BODY_DEPLOYED_TICKS)
            unit = next((u for u in self.battle.units if u.id == unit_id), None)
        if unit is None:
            return None
        if hp is not None and unit.hp is not None:
            unit.hp.hit_points = min(unit.hp.maximum,
                                     max(1, int(round(hp * unit.hp.maximum))))
        return unit.id

    def _move_body(self, unit, point):
        from .lane import lane as assign_lane
        from .route import Route
        entity = unit.entity
        entity.x = entity.prev_x = point[0]
        entity.y = entity.prev_y = point[1]
        entity.lane = assign_lane(self.battle.tile_map, point[0], point[1], -1, 0)
        movement = getattr(unit, "movement", None)
        if movement is not None and hasattr(movement, "route"):
            movement.route = Route()

    # -- §2.7 snapshot / fork ----------------------------------------------

    def snapshot(self):
        """A plain-data, JSON-serialisable view of the battle.

        The shape is pinned by `SNAPSHOT_KEYS` / `TOWER_KEYS` / `UNIT_KEYS`; a
        tower row names its own team and slot so a consumer reading JSON does
        not have to parse the mapping key. Fractions accompany absolutes (§3.1).
        """
        towers = TowerTable()
        standing = self._towers()
        for team in (0, 1):
            for side_name in TOWER_SIDES:
                key = TowerTable.key(team, side_name)
                tower = standing.get((team, side_name))
                if tower is None:
                    towers[key] = None
                    continue
                maximum = tower.hp.maximum if tower.hp else 0
                value = tower.hp.hit_points if tower.hp else 0
                towers[key] = {
                    "team": team, "side": side_name, "slot": side_name,
                    "hp": value, "max": maximum,
                    "fraction": (value / maximum) if maximum else 0.0,
                }
        units = []
        for unit in self.battle.units:
            if unit.dead or unit.kind in ("king", "princess"):
                continue
            maximum = unit.hp.maximum if unit.hp else 0
            value = unit.hp.hit_points if unit.hp else 0
            x, y = unit.entity.x, unit.entity.y
            units.append({
                # A formation body names the card it was played from
                # (Battle.play_card / inject_play set Unit.played_card).
                "unit_id": unit.id,
                "card_id": (_safe_card_id(unit.played_card)
                            or _safe_card_id(unit.card)),
                "card": unit.card, "row": unit.card,
                "team": unit.side, "side": unit.side,
                "x": x, "y": y, "position": (x, y),
                "hp": value, "max": maximum,
                "fraction": (value / maximum) if maximum else 0.0,
                "state": unit.entity.state, "level": unit.level,
                # An attached rider (Goblin Giant's Spear Goblins, the Ram's
                # rider; crsim.riders) rides its parent: untargetable, not a
                # body of its own. A consumer counting bodies per play skips it.
                "attached": bool(unit.entity.attached),
                # An evolved body (its row the *_EV1 one, "card"/"row" the base's):
                # the key only when true, so a plain board's snapshot is unchanged.
                **({"evolved": True} if unit.evolved else {}),
            })
        return {
            "tick": self.battle.tick,
            "towers": towers,
            "units": units,
            "hands": {team: self.get_hand(team) for team in (0, 1)},
            "queue": {team: self.get_queue(team) for team in (0, 1)},
            "elixir": {team: self.battle.sides[team].whole_elixir() for team in (0, 1)},
            "phase": self.phase(),
            "crowns": {team: self.battle.crowns(team) for team in (0, 1)},
            "game_over": self.battle.game_over,
            "winner": self.battle.winner,
        }

    def fork(self):
        """An independent, exact copy. Stepping it never touches this battle,
        and stepped with the same inputs it stays identical to it.

        One `snapshot_state` and one restore of it. For several copies of the
        same position, take the snapshot once and `from_state` each copy.
        """
        return self.from_state(self.snapshot_state())

    def snapshot_state(self):
        """An immutable image of this battle (`battle_snapshot.Snapshot`), valid in
        this process only. Stepping this bridge later does not change it."""
        _evolution.sync_rows(self.battle)
        return _snapshots.snapshot(self, _snapshots.table_for(_shared_constants()), _root_state)

    @staticmethod
    def from_state(snapshot):
        """A new, independent Bridge from a `snapshot_state`."""
        return _snapshots.restore(snapshot)

    def _fork_by_deepcopy(self):
        """The plain reference for `fork` (test_fork_fidelity compares the two).

        Implemented as one deep copy of the whole bridge, nothing rebuilt
        afterwards. A bound method deep-copies onto the copied instance
        (copy._deepcopy_method), and a closure is copied with its cells through
        the same memo (_deepcopy_closures), so every piece of wiring installed
        after a unit was built (charge queries, the chain's dash context and
        selection state, a Duchess slot's hit listener) points at the fork's
        own objects. The one thing a deep copy cannot carry is a dict keyed by
        ``id(entity)``: those are re-keyed through the memo below.
        """
        # Seed the deep copy's memo with what need not be walked element by
        # element. The tile map, the grid's occupancy words and the tile map's
        # cell words are flat lists of ints, whose deep copy is a slice (the
        # fork still owns every one of them: test_determinism_mechanics'
        # FoldForkTest mutates the fork's terrain). The route search's working
        # arrays are scratch that every search re-initialises (prepare,
        # unpriced_cost_field), so the fork gets fresh, empty ones.
        battle = self.battle
        # The runtime rows the battle holds go with it (evolution.activate_rows).
        _evolution.sync_rows(battle)
        grid = battle.grid
        tile_map = copy.copy(battle.tile_map)
        tile_map._bits = tile_map._bits[:]
        tile_map._road_cells = tile_map._road_cells[:]
        memo = dict(_shared_constants())
        memo[id(battle.tile_map)] = tile_map
        memo[id(grid.search_buffers)] = _SearchBuffers()
        for words in (grid.current, grid.previous, grid.hash, grid.changed,
                      grid.change_flags):
            memo[id(words)] = words[:]
        with _deepcopy_closures():
            clone = copy.deepcopy(self, memo)
        # `views` and the spatial index's slots are keyed by `id(entity)`, which
        # a deep copy invalidates; a stale map makes `view_unit` answer None and
        # silently drop the fork's damage. Each key is moved to the copy of the
        # entity it named (every chain's view map does the same in
        # SelectionChain.__deepcopy__). The views keep their insertion order.
        clone.battle.views = _rekey(battle.views, memo)
        clone.battle.index._slots = _rekey(battle.index._slots, memo)
        clone.events = []
        clone._log = []
        return clone

    # -- §2.9 clock and phase ----------------------------------------------

    def set_clock(self, ticks):
        """Move the battle to an absolute tick, advancing the timeline as the
        engine would. Refuses to rewind."""
        if ticks < self.battle.tick:
            raise ValueError("cannot rewind the clock")
        while self.battle.tick < ticks:
            self.battle.tick += 1
            self.battle.time_ms = self.battle.tick * TICK_MS
            self.battle.timeline.set_crowns_equal(self.battle.crowns_equal())
            self.battle.timeline.advance(self.battle.tick)

    def phase(self):
        """1, 2 or 3: the elixir phase, from the timeline's rate index."""
        return self.battle.timeline.rate + 1

    def set_phase(self, phase):
        """Force the elixir phase (1..3) immediately.

        The timeline only moves its rate forward, so lowering the phase is
        refused; moving up reloads the rate entry exactly as an advance would.
        """
        phase = int(phase)
        if phase not in (1, 2, 3):
            raise ValueError("phase must be 1, 2 or 3")
        timeline = self.battle.timeline
        target = phase - 1
        if target < timeline.rate:
            raise ValueError("cannot lower the phase")
        timeline.rate = target
        timeline.rate_elapsed_ms = 0
        timeline._load(timeline.section, target, timeline.cooldown)
        return True

    def enter_overtime(self):
        """Force the timeline into its overtime section.

        The vision plan's `overtime` line is an assertion about what the camera
        saw, not a hint: the fold applies it at the line's tick even when the
        crowns are unequal or the tick is earlier than the timeline's own 180 s
        boundary.  Only the *section* moves, exactly as crforge's
        `Timeline.advanceSection` does (`load(current + 1, rate, cooldown)`):
        the elixir rate and the next-card cooldown keep their own clocks, so
        `DEFAULT_TIMELINE` still pays 2x from 120 s and 3x from 240 s.  The
        first call moves the section; later calls are no-ops so a duplicated
        line cannot rewind the overtime clock.
        """
        timeline = self.battle.timeline
        row = timeline.row
        section = None
        for index in range(len(row.section_types) - 1, -1, -1):
            if row.section_types[index] == OVERTIME:
                section = index
                break
        if section is None:
            raise ValueError("timeline %r has no overtime section" % (row.name,))
        if timeline.section == section and timeline.section_type == OVERTIME:
            return False
        timeline.section = section
        timeline.section_elapsed_ms = 0
        timeline._load(section, timeline.rate, timeline.cooldown)
        return True

    # -- §2.10 event bus ----------------------------------------------------

    def drain_events(self):
        """Events recorded since the last drain: damage, kills, crowns, injections.

        The bus is an output log. State is still derived from the event log in
        §6.2; nothing here is fed back into the battle.
        """
        events, self.events = self.events, []
        return events

    def _observe_step(self, before):
        tick = self.battle.tick
        alive = {unit.id: unit for unit in self.battle.units}
        killed = set()
        for unit in self.battle.units:
            old = before.get(unit.id)
            if old is None:
                continue
            old_hp = old[0]
            hp = unit.hp.hit_points if unit.hp else 0
            if hp < old_hp:
                self.events.append({"tick": tick, "kind": "damage", "unit_id": unit.id,
                                    "team": unit.side, "card_id": _safe_card_id(unit.card),
                                    "amount": old_hp - hp, "hp": hp})
            if unit.dead:
                killed.add(unit.id)
                self.events.append({"tick": tick, "kind": "killed", "unit_id": unit.id,
                                    "team": unit.side, "card_id": _safe_card_id(unit.card)})
        for key, meta in before.items():
            if not isinstance(key, int) or key in alive:
                continue
            old_hp, team, card = meta
            card_id = _safe_card_id(card)
            # A unit removed this step. `_cleanup` filters a death out of
            # `battle.units` before `step` returns, so the removal is the only
            # place a kill is visible; carry the identity the `before` map has.
            if old_hp > 0 and key not in killed:
                self.events.append({"tick": tick, "kind": "killed", "unit_id": key,
                                    "team": team, "card_id": card_id})
            self.events.append({"tick": tick, "kind": "removed", "unit_id": key,
                                "team": team, "card_id": card_id})
        towers = self._towers()
        for team in (0, 1):
            for side_name in TOWER_SIDES:
                key = (team, side_name)
                old = before.get(key)
                tower = towers.get(key)
                if tower is None:
                    if old is not None:
                        # A tower that fell this step: the final blow and the
                        # removal were both invisible when `_tower` answered None.
                        if old[0] > 0:
                            self.events.append({"tick": tick, "kind": "tower_damage",
                                                "team": team, "side": side_name,
                                                "amount": old[0], "hp": 0})
                        self.events.append({"tick": tick, "kind": "tower_destroyed",
                                            "team": team, "side": side_name})
                    continue
                if old is not None and tower.hp and tower.hp.hit_points < old[0]:
                    self.events.append({"tick": tick, "kind": "tower_damage",
                                        "team": team, "side": side_name,
                                        "amount": old[0] - tower.hp.hit_points,
                                        "hp": tower.hp.hit_points})
        if self.battle.game_over and not self._match_ended:
            self._match_ended = True
            self.events.append({"tick": tick, "kind": "match_end",
                                "team": self.battle.winner, "side": None})

    def observation(self):
        """The single observation reader; rollout and update must both use it."""
        return self.snapshot()


def deck_name(side, index):
    """A deck index's row name, or None."""
    if index is None or index < 0 or index >= len(side.deck):
        return None
    return side.deck[index].name


class EventBridge(Bridge):
    """Deprecated alias: `Bridge` records the event bus itself."""

    pass


# ---------------------------------------------------------------------------
# §6.2 event-log fold
# ---------------------------------------------------------------------------

def _event_kind(event):
    """The fold kind of one log line, or a loud refusal.

    A §1.1 `PlayEvent` has no `kind`; the vision plan spells the line type `t`
    and calls a spell play `"spell"`. Both are a play. The plan's §17.3
    `t: "repair"` / `t: "desync"` lines are annotations and are folded here (the
    log is a history, so a repair rewrites the play it names). Anything else is
    a different log line (an output-bus record, a typo) and must not be silently
    folded as if it moved a unit.
    """
    kind = event.get("kind")
    if kind is None:
        line_type = event.get("t")
        if line_type in (None, "play", "spell"):
            return "play"
        if line_type in LOG_LINE_TYPES:
            return line_type
        raise ValueError(
            "unsupported event type %r: the fold consumes §1.1 PlayEvent/"
            "MatchEvent lines and the vision plan's t=repair/desync lines"
            % (line_type,))
    if kind in ("play", "spell"):
        return "play"
    if kind in MATCH_KINDS:
        return kind
    if kind in CONTROL_KINDS:
        return kind
    raise ValueError(
        "unsupported event kind %r (the fold accepts play, tower_destroyed, "
        "match_end, overtime, ability, hand_change, tower_hp and body, plus "
        "the vision plan's "
        "t=repair/desync lines)" % (kind,))


def _event_tick(event):
    """The event's non-negative integer tick, or a loud refusal."""
    if "tick" not in event:
        raise ValueError("event has no tick: %r" % (event,))
    tick = event["tick"]
    if isinstance(tick, bool) or not isinstance(tick, int):
        raise ValueError("event tick must be a non-negative integer, got %r"
                         % (tick,))
    if tick < 0:
        raise ValueError("event tick must not be negative, got %r" % (tick,))
    return tick


def _play_target(event):
    """(team, card, x, y) from a PlayEvent, or a loud refusal."""
    team = event.get("team")
    if isinstance(team, bool) or team not in (0, 1):
        raise ValueError("play event needs team 0 or 1, got %r" % (team,))
    card = event.get("card_id")
    if card is None:
        card = event.get("card")
    if card is None:
        raise ValueError("play event has no card_id/card: %r" % (event,))
    tile = event.get("tile")
    if tile is None:
        if "x" not in event or "y" not in event:
            raise ValueError("play event has no tile: %r" % (event,))
        tile = (event["x"], event["y"])
    if not isinstance(tile, (tuple, list)) or len(tile) != 2:
        raise ValueError("play event tile must be a pair, got %r" % (tile,))
    if not isinstance(event.get("evolved", False), bool):
        raise ValueError("play event evolved must be true or false, got %r"
                         % (event.get("evolved"),))
    # CONTRACT D10: §1.1's source/confidence, with vision's own rules.
    fold_checks.check_play_provenance(event)
    return team, card, tile[0], tile[1]


def _event_card(event):
    """The card reference of a play event, preferring `card_id` as the fold does."""
    card = event.get("card_id")
    if card is None:
        card = event.get("card")
    return card


def _card_row(card, kind):
    """A log card reference resolved to its row name, or a loud refusal.

    Numeric ids must be shipped ids (a typo cannot silently become ``None``);
    names go through the same alias resolution `inject` uses.  This is the
    comparison key for `hand_change`/`repair`, so both spellings of one card
    meet.
    """
    try:
        if isinstance(card, bool):
            raise KeyError(card)
        if isinstance(card, int):
            return card_name(card)
        return card_aliases.play_row(card)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("%s event names an unknown card %r: %s"
                         % (kind, card, error))


def _play_card_row(card):
    """`_card_row` without the refusal: None when a play's card cannot resolve."""
    try:
        return _card_row(card, "play")
    except ValueError:
        return None


def _ability_target(event):
    """(team, card_row_or_None, unit_id_or_None, slot_or_None), or a refusal.

    An ability names its hero by `card` and then picks the body by `unit_id`
    (exact) or `slot` (0-based ordinal among that team's live bodies of the
    card, default 0).  The card is also the log's declaration that the card is a
    hero form: the fold uses it to spawn hero rows for every play of that card,
    because a plain body has no ability charge.
    """
    team = event.get("team")
    if isinstance(team, bool) or team not in (0, 1):
        raise ValueError("ability event needs team 0 or 1, got %r" % (team,))
    unit_id = event.get("unit_id")
    slot = event.get("slot")
    card = _event_card(event)
    if unit_id is not None:
        if isinstance(unit_id, bool) or not isinstance(unit_id, int):
            raise ValueError("ability event unit_id must be an integer, got %r"
                             % (unit_id,))
        if unit_id < 0:
            raise ValueError("ability event unit_id must not be negative")
        if slot is not None:
            raise ValueError("ability event takes unit_id or slot, not both")
    elif card is None:
        raise ValueError("ability event needs unit_id or card: %r" % (event,))
    if slot is not None:
        if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0:
            raise ValueError("ability event slot must be a non-negative integer, "
                             "got %r" % (slot,))
    card_row = None
    if card is not None:
        card_row = _card_row(card, "ability")
        if card_aliases.hero_card(card) is None:
            raise ValueError("ability event card %r has no hero form" % (card,))
    return team, card_row, unit_id, slot


def _hand_change(event):
    """(team, [four cards]) from a hand_change event, or a loud refusal."""
    team = event.get("team")
    if isinstance(team, bool) or team not in (0, 1):
        raise ValueError("hand_change event needs team 0 or 1, got %r" % (team,))
    cards = event.get("cards")
    if cards is None:
        cards = event.get("hand")
    if not isinstance(cards, (list, tuple)) or len(cards) != 4:
        raise ValueError("hand_change event needs exactly four cards, got %r"
                         % (cards,))
    for card in cards:
        _card_row(card, "hand_change")
    return team, list(cards)


def _tower_hp_target(event):
    """(team, side, fraction) from a tower_hp event, or a loud refusal.

    `fraction` is the screen HP over the tower's maximum, in (0, 1], exactly
    what `Bridge.set_tower_hp` accepts: a fallen tower is a `tower_destroyed`
    line, never a zero write.
    """
    team = event.get("team")
    if isinstance(team, bool) or team not in (0, 1):
        raise ValueError("tower_hp event needs team 0 or 1, got %r" % (team,))
    side = event.get("side")
    if side not in TOWER_SIDES:
        raise ValueError("tower_hp event side must be one of %r, got %r"
                         % (TOWER_SIDES, side))
    fraction = event.get("fraction")
    if (isinstance(fraction, bool) or not isinstance(fraction, (int, float))
            or not math.isfinite(fraction) or not 0.0 < fraction <= 1.0):
        raise ValueError("tower_hp event fraction must be a number in (0, 1], "
                         "got %r (use tower_destroyed for a fallen tower)"
                         % (fraction,))
    return team, side, float(fraction)
def _body_target(event):
    """(team, card, x, y, at_or_None, hp_or_None) from a `body` line, or a refusal.

    `tile` is where the camera sees the body (game units, like a play's tile);
    `at`, optional, is where the fold had it when the line was decided; `hp`,
    optional, its HP fraction in (0, 1]. See `Bridge.correct_body`.
    """
    team = event.get("team")
    if isinstance(team, bool) or team not in (0, 1):
        raise ValueError("body event needs team 0 or 1, got %r" % (team,))
    card = _event_card(event)
    if card is None:
        raise ValueError("body event has no card: %r" % (event,))
    row = _card_row(card, "body")
    if row in SPELL_CARDS or resolve_card_row(row) in SPELL_CARDS:
        raise ValueError("body event card %r is a spell" % (card,))
    if not (ALL_CARDS.get(resolve_card_row(row)) or CURATED.get(row)):
        raise ValueError("body event card %r has no body row" % (card,))

    def point(value, name):
        if (not isinstance(value, (tuple, list)) or len(value) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                           and math.isfinite(v) for v in value)):
            raise ValueError("body event %s must be a finite pair, got %r"
                             % (name, value))
        return value[0], value[1]

    x, y = point(event.get("tile"), "tile")
    if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
        raise ValueError("body event tile (%r, %r) is outside the arena" % (x, y))
    at = event.get("at")
    if at is not None:
        at = point(at, "at")
    hp = event.get("hp")
    if hp is not None and (isinstance(hp, bool) or not isinstance(hp, (int, float))
                           or not math.isfinite(hp) or not 0.0 < hp <= 1.0):
        raise ValueError("body event hp must be a fraction in (0, 1], got %r" % (hp,))
    return team, card, x, y, at, hp


def _match_target(event, kind):
    """Validate the optional team/side of `overtime`/`match_end`."""
    team = event.get("team")
    if team is not None and (isinstance(team, bool) or team not in (0, 1)):
        raise ValueError("%s event team must be 0 or 1, got %r" % (kind, team))
    side = event.get("side")
    if side is not None and side not in TOWER_SIDES:
        raise ValueError("%s event side must be one of %r, got %r"
                         % (kind, TOWER_SIDES, side))


def _repair_line(event):
    """The parsed §17.3 repair, or a loud refusal.

    The plan defines one edit, `re-label`; §12.2's other candidate repairs
    (book / re-time / delete) have no line payload yet, so they are refused
    rather than guessed.
    """
    edit = event.get("edit")
    if edit != "re-label":
        raise ValueError("unsupported repair edit %r (VISION_PLAN §17.3 defines "
                         "'re-label')" % (edit,))
    if event.get("from") is None or event.get("to") is None:
        raise ValueError("repair re-label needs 'from' and 'to' cards: %r"
                         % (event,))
    accepted = event.get("accepted", True)
    if not isinstance(accepted, bool):
        raise ValueError("repair accepted must be a boolean, got %r" % (accepted,))
    team = event.get("team")
    if team is not None and (isinstance(team, bool) or team not in (0, 1)):
        raise ValueError("repair team must be 0 or 1, got %r" % (team,))
    return {"edit": edit,
            "from": _card_row(event["from"], "repair"),
            "to": _card_row(event["to"], "repair"),
            "accepted": accepted, "team": team}


def _desync_line(event):
    """Validate a §17.3 desync annotation; it carries no board state."""
    for field in ("predicted", "observed"):
        value = event.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("desync %s must be a non-negative integer, got %r"
                             % (field, value))
    if "unmatched" in event:
        value = event["unmatched"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("desync unmatched must be a non-negative integer, "
                             "got %r" % (value,))


def _apply_repair(prepared, position, event):
    """Rewrite the play a `repair` line names, in place, without mutating the log.

    The plan's re-label means "that earlier play was this other card": the
    latest play at or before the repair tick whose card is `from` (restricted to
    `team` when the line carries one) is replaced by a copy naming `to`.  A
    rejected (`accepted: false`) repair changes nothing.  A repair that matches
    no play is loud; duplicate lines are dropped before this point.
    """
    edit = _repair_line(event)
    if not edit["accepted"]:
        return None
    for offset in range(position - 1, -1, -1):
        entry = prepared[offset]
        if entry[3] != "play":
            continue
        play = entry[4]
        if edit["team"] is not None and play.get("team") != edit["team"]:
            continue
        if _play_card_row(_event_card(play)) != edit["from"]:
            continue
        replacement = dict(play)
        replacement.pop("card_id", None)
        replacement.pop("card", None)
        raw = event["to"]
        if isinstance(raw, int) and not isinstance(raw, bool):
            replacement["card_id"] = raw
        else:
            replacement["card"] = raw
        entry[4] = replacement
        return offset
    raise ValueError("repair re-label names no play of %r at or before tick %r"
                     % (edit["from"], event.get("tick")))


def _deck_slot(battle, team, card):
    """The deck index of the card a play line names, or -1 (not in the deck)."""
    if isinstance(card, int) and not isinstance(card, bool):
        try:
            card = card_name(card)
        except (KeyError, ValueError):
            return -1
    for index, match_card in enumerate(battle.sides[team].deck):
        if match_card.name == card or card_aliases.same_card(match_card.name, card):
            return index
    return -1


def _count_evolutions(bridge, prepared, stop_tick):
    """Each play line's evolution as its deck slot's count decides it.

    The deck's slot flags are known (``replay_from_seed(slot_flags=...)``): every play
    of a card in an evolution slot moves that slot's count as ``MatchSide`` moves it
    for a real play (crforge MatchSide/LadderMatch; the HUD's cycle counter shows the
    same count), so the play that finds the count at its cost is the evolved one.
    Returns ``{position: (team, index, field, evolved)}`` for the plays of a deck card;
    a line whose own ``evolved`` disagrees with the count is refused (docs/CONTRACT.md:
    a refusal, not a silent fix). The battle's counts are left as they were; the fold
    moves them as it plays the lines.
    """
    battle = bridge.battle
    saved = [list(side.evolution_counts) for side in battle.sides]
    decided = {}
    try:
        for position, (tick, _order, _index, kind, event) in enumerate(prepared):
            if kind != "play" or (stop_tick is not None and tick > stop_tick):
                continue
            team, card, _x, _y = _play_target(event)
            index = _deck_slot(battle, team, card)
            if index < 0:
                continue
            side = battle.sides[team]
            decision = _evolution.decide(side, index)
            side._count(index, decision.field)
            if "evolved" in event and event["evolved"] != decision.evolved:
                raise ValueError(
                    "play at tick %d: evolved=%r, but team %d's deck slot %d (%s) count "
                    "says %r" % (tick, event["evolved"], team, index,
                                 side.deck[index].name, decision.evolved))
            decided[position] = (team, index, decision.field, decision.evolved)
    finally:
        for side, counts in zip(battle.sides, saved):
            side.evolution_counts[:] = counts
    return decided


def replay_from_seed(events, decks=None, levels=None, king_levels=(11, 11),
                     seed=0x12345678, stop_tick=None, *, tower_troops=None,
                     tower_levels=None, slot_flags=None):
    """Fold an append-only event log into a Bridge.

    `events` is the §1.1 `PlayEvent` / `MatchEvent` list, plus the control
    events §1.1 gained for this fold (`ability`, `hand_change`) and the vision
    plan's §17.3 `t: "repair" | "desync"` annotations. Events are sorted by
    `tick` (then an optional `order`), so a log written out of order folds the
    same as a sorted one. A play at `tick` is injected after the battle has
    stepped to that tick and before the next step, so folding the same log twice
    is bit-identical.

    `tower_destroyed` runs the engine's death path (crown, King wake, retarget)
    and is idempotent; a second event for the same tower does nothing.
    `tower_hp` (team, side, fraction in (0, 1]) is `Bridge.set_tower_hp` at its
    tick, after the same-tick lines before it; on a fallen tower it does
    nothing. It is how a live screen reading enters the log, so a re-fold or a
    checkpoint restore keeps it.
    `body` (team, card, tile, optional `at`/`hp`) is `Bridge.correct_body` at
    its tick: the camera's reading of one existing body, so the fold stops
    drifting from the screen.
    `overtime` forces the timeline into its overtime section at the line's tick
    (see `Bridge.enter_overtime`); `match_end` is a clock-only event and the
    engine's own win rule derives the result. Any other kind raises
    `ValueError` instead of being silently skipped. `stop_tick` truncates the
    fold (an event exactly at `stop_tick` is applied); a repair or an ability
    after `stop_tick` therefore cannot change the board before it.

    `tower_troops` / `tower_levels` are each side's tower troop and its level, as
    `Bridge` takes them (support-card or plain names, tower_troops.py); None keeps
    the Princess at the king's level. They are match setup, not log lines, so they
    are keyword-only and the fold of a log is unchanged without them.

    `slot_flags` (match setup, keyword-only: each side's deck slot flags,
    `match_side.EVOLUTION_SLOT` on its evolution slots, as `Battle` takes them) lets
    the fold mark evolved plays itself: each play of an evolution-slot card moves the
    slot's count, and the play that finds it at its cost is folded evolved
    (`_count_evolutions`), with or without the line's own `evolved` key; a line that
    says otherwise is refused. Without it a play is evolved only when its line says so.

    Returns an `EventBridge` positioned at the last folded tick.
    """
    if stop_tick is not None:
        if isinstance(stop_tick, bool) or not isinstance(stop_tick, int):
            raise ValueError("stop_tick must be a non-negative integer")
        if stop_tick < 0:
            raise ValueError("stop_tick must not be negative")
    prepared = []
    hero_cards = set()
    for index, event in enumerate(events):
        tick = _event_tick(event)
        order = event.get("order", 0)
        if isinstance(order, bool) or not isinstance(order, int):
            raise ValueError("event order must be an integer, got %r" % (order,))
        kind = _event_kind(event)
        # Validate every payload before folding a single tick: a bad line late
        # in the log must not leave a half-folded board (and must never edit the
        # caller's log).
        if kind == "play":
            _play_target(event)
        elif kind == "ability":
            team, card_row, _unit_id, _slot = _ability_target(event)
            if card_row is not None and (stop_tick is None or tick <= stop_tick):
                # Declaring the hero after `stop_tick` must not retype a play
                # before it: truncation has to fold the prefix exactly.  A hero
                # is a player's card, so the declaration is the ability
                # line's team only: the other team's plays stay plain bodies.
                hero_cards.add((team, card_aliases.hero_card(_event_card(event))))
        elif kind == "hand_change":
            _hand_change(event)
        elif kind == "tower_hp":
            _tower_hp_target(event)
        elif kind == "body":
            _body_target(event)
        elif kind == "tower_destroyed":
            Bridge._check_tower_target(event.get("team"), event.get("side"))
        elif kind in ("match_end", "overtime"):
            _match_target(event, kind)
        elif kind == "repair":
            _repair_line(event)
        elif kind == "desync":
            _desync_line(event)
        prepared.append([tick, order, index, kind, event])
    prepared.sort(key=lambda item: (item[0], item[1], item[2]))

    # Repairs rewrite earlier plays, so they are applied before any folding.
    # The log itself is never touched; only the prepared copies are. Two
    # identical lines are one repair: the plan's line names no event id, so a
    # duplicate must not relabel a second play.
    seen_repairs = set()
    for position, entry in enumerate(prepared):
        if entry[3] != "repair":
            continue
        if stop_tick is not None and entry[0] > stop_tick:
            continue
        edit = _repair_line(entry[4])
        key = (entry[0], edit["edit"], edit["from"], edit["to"],
               edit["team"], edit["accepted"])
        if key in seen_repairs:
            continue
        seen_repairs.add(key)
        _apply_repair(prepared, position, entry[4])

    bridge = EventBridge(decks=decks, levels=levels, king_levels=king_levels, seed=seed,
                         tower_troops=tower_troops, tower_levels=tower_levels,
                         slot_flags=slot_flags)
    counted = _count_evolutions(bridge, prepared, stop_tick) if slot_flags is not None else {}
    if hero_cards:
        # `Battle` was constructed with `heroes=None` (the signature is pinned);
        # the log's ability lines are the declaration instead, per team: a
        # `(team, card)` pair in `Battle.heroes` declares the hero card for that
        # side only, so the other team's plain Barbarian Barrel (a spell the
        # engine's `_spawn` resolves) still rolls a plain log.
        bridge.battle.heroes = set(hero_cards)
        bridge._init["heroes"] = frozenset(hero_cards)
    for position, (tick, _order, _index, kind, event) in enumerate(prepared):
        if stop_tick is not None and tick > stop_tick:
            break
        bridge.step(max(0, tick - bridge.battle.tick))
        if kind == "play":
            team, card, x, y = _play_target(event)
            deploy_ticks = event.get("deploy_ticks", 0)
            row = _play_card_row(card)
            evolved = bool(event.get("evolved"))
            count = counted.get(position)
            if count is not None:
                # The slot's count decided it (and agreed with the line); the
                # battle's count moves as a real play's does.
                count_team, index, field, evolved = count
                bridge.battle.sides[count_team]._count(index, field)
            if row is not None and (team, card_aliases.hero_card(card)) in hero_cards:
                bridge.inject_hero(team, card, x, y, deploy_ticks)
            else:
                bridge.inject_play(team, card, x, y, deploy_ticks, evolved=evolved)
        elif kind == "ability":
            team, _card_row, unit_id, slot = _ability_target(event)
            bridge.activate_ability(team, unit_id=unit_id, slot=slot,
                                    card=_event_card(event))
        elif kind == "hand_change":
            team, cards = _hand_change(event)
            if not bridge.set_hand(team, cards):
                raise ValueError("hand_change refused a card not in team %d's "
                                 "deck: %r" % (team, cards))
        elif kind == "tower_hp":
            # A tower already down stays down (set_tower_hp answers False):
            # the screen cannot resurrect it.
            team, side, fraction = _tower_hp_target(event)
            bridge.set_tower_hp(team, side, fraction)
        elif kind == "body":
            team, card, x, y, at, hp = _body_target(event)
            bridge.correct_body(team, card, x, y, at=at, hp=hp)
        elif kind == "tower_destroyed":
            bridge.destroy_tower(event["team"], event["side"])
        elif kind == "overtime":
            bridge.enter_overtime()
        # match_end / repair / desync: the tick step (or the pre-fold rewrite)
        # is the whole effect.
    if stop_tick is not None:
        bridge.step(max(0, stop_tick - bridge.battle.tick))
    return bridge


# ---------------------------------------------------------------------------
# §6.3 counterfactual search
# ---------------------------------------------------------------------------

def _snapshot_distance(a, b):
    """A scalar distance between two snapshots: tower fractions dominate, then units."""
    total = 0.0
    for team in (0, 1):
        for side_name in TOWER_SIDES:
            left = tower_value(a["towers"], team, side_name)
            right = tower_value(b["towers"], team, side_name)
            if left is None or right is None:
                if (left is None) != (right is None):
                    total += 1.0
                continue
            total += abs(left["fraction"] - right["fraction"]) * 100.0
    mine = {(u["card_id"], u["team"], round(u["x"] / TILE), round(u["y"] / TILE))
            for u in a["units"]}
    theirs = {(u["card_id"], u["team"], round(u["x"] / TILE), round(u["y"] / TILE))
              for u in b["units"]}
    total += len(mine.symmetric_difference(theirs))
    return total


def counterfactual(observed, events, alternatives, decks=None, levels=None,
                   king_levels=(11, 11), seed=0x12345678, *, tower_troops=None,
                   tower_levels=None):
    """Find the single event edit that best matches `observed`.

    `alternatives` is a list of `(event_index, replacement_event_or_None)`
    candidates; `None` removes the event. Returns `(best_candidate, distance,
    results)` where `results` is the measured distance of every candidate. The
    cost is one `replay_from_seed` per candidate.

    Every candidate is folded to `observed["tick"]` (`stop_tick`), so the board
    compared is the one at the observed frame: a log whose last line is earlier
    is stepped forward to it, and lines after it are not folded.
    """
    if not isinstance(observed, dict) or "tick" not in observed:
        raise ValueError("observed must be a snapshot with a tick")
    observed_tick = observed["tick"]
    results = []
    best = None
    best_distance = None
    for index, replacement in alternatives:
        trial = list(events)
        if replacement is None:
            trial = [e for k, e in enumerate(trial) if k != index]
        else:
            trial[index] = replacement
        bridge = replay_from_seed(trial, decks=decks, levels=levels,
                                  king_levels=king_levels, seed=seed,
                                  stop_tick=observed_tick, tower_troops=tower_troops,
                                  tower_levels=tower_levels)
        distance = _snapshot_distance(observed, bridge.snapshot())
        results.append((index, replacement, distance))
        if best_distance is None or distance < best_distance:
            best, best_distance = (index, replacement), distance
    return best, best_distance, results
