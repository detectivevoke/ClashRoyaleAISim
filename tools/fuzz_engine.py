#!/usr/bin/env python3
"""Invariant fuzzer for the battle engine: random seeded battles, checked every tick.

What it does
------------
Each *case* is one of two kinds, both fully described by a JSON-able dict so any failure
replays exactly:

``battle``
    Two random decks drawn from the whole playable card pool (troops, spells, buildings,
    champions, the Mirror, variants), random levels, random hero (champion-form) cards, and
    a random driver that issues plays every few ticks: mostly legal plays (the hand's card,
    enough elixir, a point the deploy rule accepts, biased toward edge tiles, the bridges and
    the river banks; spells anywhere in the arena), some hero-ability activations, and a
    share of deliberately illegal plays (a card in the queue, a card not in the deck, a troop
    outside the deploy area, a spell outside the arena) that must be refused without
    changing anything. The driver's choices are recorded as an action list, so a replay
    executes exactly the same calls. Optionally the battle is forked mid-game
    (``Bridge.fork``): one clone is stepped in lockstep with the same actions (fork
    fidelity) and one with divergent random actions interleaved with the original (fork
    independence), and the whole battle is re-run without the fork to prove determinism and
    that the forks never leaked into the original.

``fold``
    A random event log (plays incl. spells, ability lines declaring hero cards,
    hand_change, tower_destroyed, overtime, match_end, re-label repairs, desync lines)
    folded with ``bridge.replay_from_seed``; the fold is repeated (bit-identical), a prefix
    fold must equal the truncated log's fold, and the folded board is then stepped further
    under the per-tick invariants.

Invariants (checked after every play and every tick)
----------------------------------------------------
* no exception from ``play_card``, ``activate_ability``, ``step``, ``fork`` or the fold;
* every unit's hit points within [0, max] (shield within [0, shield max]); no live unit at
  zero hit points (except documented zero-HP token rows and units still deploying, the
  latter reported separately as ``zero_hp_deploying``);
* every unit inside the arena, integer coordinates, and no ground unit's centre in a water
  cell unless it flies, can jump, or is jumping/dashing;
* elixir within [0, 10] and conserved: ``elixir + spent + wasted == start + regen + earned``,
  where the regeneration is recomputed independently from the timeline each tick and
  ``earned`` is the engine's ledger of every other payout (collector, Elixir Golem kill,
  ManaOnDeath, ability refund: ``MatchSide.gain``); every accepted
  play spends exactly ``play_cost``; every refused play changes nothing;
* the hand is 4 slots plus the queue, together a permutation of the deck indices, and no
  slot stays empty longer than the refill cooldown allows;
* tower bookkeeping: crowns_lost equals the dead towers (3 once the king is dead), crowns
  never decrease, a dead tower never revives or vanishes, a dead king ends the match, a
  winner never has fewer crowns than the loser;
* dead units never act: no dead or removed unit stays on the board after a step, none
  revives, and no new projectile is launched by an owner that was already dead;
* determinism (same case => identical per-tick board hash, ``tools/bench_engine.py``'s
  ``BoardHasher``) and fork independence/fidelity.

Usage
-----
    python tools/fuzz_engine.py --cases 2000 --jobs 3 --out runs/fuzz
    python tools/fuzz_engine.py --cases 20 --jobs 1 --first-seed 500 --out runs/f2
    python tools/fuzz_engine.py --shrink runs/fuzz      # shrink one case per signature
    python tools/fuzz_engine.py --repro runs/fuzz/repros/<file>.json

Results: ``<out>/results.jsonl`` (one line per case), ``<out>/summary.json`` (failures grouped
by signature with example seeds), ``<out>/repros/*.json`` (minimal reproducers).
"""

import argparse
import copy
import hashlib
import json
import multiprocessing
import os
import random
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_SRC = os.path.join(_ROOT, "src")
for _path in (_SRC, _HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from crsim import bridge as B  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.battle import HEIGHT, MAX_MANA, TICK_MS, WIDTH  # noqa: E402
from crsim.card_aliases import hero_card  # noqa: E402
from crsim.card_data_all import (CARDS as ALL_CARDS,  # noqa: E402
                                  PROJECTILES as ALL_PROJECTILES, SPELL_CARDS,
                                 resolve)
from crsim.card_data import CARDS as CURATED, PROJECTILES as CURATED_PROJECTILES  # noqa: E402
from crsim.tilemap import CELL_UNITS  # noqa: E402

try:  # the determinism hash the benchmark prints (exact integer board encoding)
    from bench_engine import BoardHasher  # noqa: E402
except Exception:  # pragma: no cover - the benchmark needs the recordings' helpers
    class BoardHasher:
        """Fallback copy of tools/bench_engine.py's BoardHasher."""

        def __init__(self):
            self.digest = hashlib.sha256()

        def __call__(self, battle):
            parts = [battle.tick, battle.time_ms, battle.game_over, battle.winner,
                     battle.crowns(0), battle.crowns(1)]
            for side in battle.sides:
                parts.append((side.elixir, side.spent, tuple(side.hand.slots),
                              tuple(side.hand.queue)))
            for unit in battle.units:
                entity = unit.entity
                reference = unit.target.reference if unit.target is not None else None
                parts.append((unit.id, unit.card, unit.side, entity.x, entity.y, entity.state,
                              unit.hp.hit_points if unit.hp is not None else None,
                              unit.dead, unit.removed,
                              None if reference is None else (reference.x(), reference.y())))
            for projectile in battle.projectiles:
                parts.append(("p", projectile.id, projectile.name, projectile.x, projectile.y))
            for zone in battle.zones:
                parts.append(("z", zone.card, zone.side, zone.x, zone.y))
            parts.append(len(battle.pending_spawns))
            parts.append(len(battle.pending_spells))
            self.digest.update(repr(parts).encode())

ARENA_W = WIDTH * CELL_UNITS    # 18000
ARENA_H = HEIGHT * CELL_UNITS   # 32000
SCALE = 10000

# Rows no generated table carries, or tower loadouts (cost 99): never in a deck.
UNPLAYABLE = frozenset((
    "TriWizards", "SuperKnight", "SkeletonWarriors_SpookyChess", "GoblinRocketSilo",
    "King_PrincessTowers", "King_CannonTowers", "King_KnifeTowers", "King_ChefTowers",
))
# Zero-HP bodies the engine creates on purpose (tests/test_smoke_all_cards.py).
ZERO_HP_TOKEN_ROWS = frozenset(("SantaPresent", "SuperMiniPekkaPancakes", "RageBottle"))

# Points worth hitting: the arena edges, the deploy-area boundaries, the bridges, the banks.
EDGE_X = (0, 1, 249, 250, 251, 499, 500, 501, 999, 1000, 2999, 3000, 3500, 5999, 6000,
          8999, 9000, 9001, 11999, 12000, 14500, 14999, 15000, 16999, 17000, 17499, 17500,
          17749, 17750, 17999)
EDGE_Y_LOW = (0, 1, 249, 250, 500, 999, 1000, 1001, 1999, 2000, 13999, 14000, 14499, 14500,
              14999, 15000, 15001, 15499, 15500, 15999, 16000)
EDGE_Y_HIGH = tuple(ARENA_H - 1 - y for y in EDGE_Y_LOW)


# ---------------------------------------------------------------------------
# card pool
# ---------------------------------------------------------------------------

_POOL = None


def card_pool():
    """Every catalogue card ``Battle.play_card`` can resolve, in gamedata order."""
    global _POOL
    if _POOL is not None:
        return _POOL
    path = os.path.join(_SRC, "crsim", "data", "legacy", "gamedata.json")
    with open(path, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    from crsim.battle import Battle
    probe = Battle()
    pool = []
    for card in gamedata["items"]["spells"]:
        name = card.get("name")
        if card.get("id") is None or not name or name in UNPLAYABLE:
            continue
        try:
            row = name if name in SPELL_CARDS else resolve(name)
        except Exception:  # pylint: disable=broad-except
            continue
        if (row not in CURATED and row not in ALL_CARDS and row not in ALL_PROJECTILES
                and row not in SPELL_CARDS and row not in CURATED_PROJECTILES):
            continue
        if probe._cost(name) >= 99:
            continue
        pool.append(name)
    _POOL = sorted(set(pool), key=pool.index)
    return _POOL


def is_spell_like(name):
    """Whether ``play_card`` takes the card on its spell path (no placement rule)."""
    row = name if name in SPELL_CARDS else resolve(name)
    return (row in SPELL_CARDS or row in ("FireballSpell", "LogProjectileRolling")
            or row in ALL_PROJECTILES or row in CURATED_PROJECTILES or name in SPELL_CARDS)


def hero_capable(name):
    try:
        # The hero card table, not the HERO_BY_BASE row chain (whose 'Goblin'
        # and 'Skeleton' entries are sub-rows, not cards).
        return hero_card(name) is not None and not is_spell_like(name)
    except Exception:  # pylint: disable=broad-except
        return False


# ---------------------------------------------------------------------------
# case generation
# ---------------------------------------------------------------------------

def make_case(seed, kind=None):
    """A fresh random case (its action list is filled in by the generating run)."""
    rng = random.Random(seed * 2654435761 & 0xFFFFFFFF)
    pool = card_pool()
    spells = [c for c in pool if is_spell_like(c)]
    decks = []
    for _side in range(2):
        deck = rng.sample(pool, 8)
        if not any(c in spells for c in deck) and rng.random() < 0.7:
            deck[rng.randrange(8)] = rng.choice([c for c in spells if c not in deck])
        decks.append(deck)
    heroes = []
    capable = sorted({c for d in decks for c in d if hero_capable(c)})
    if capable and rng.random() < 0.5:
        heroes = rng.sample(capable, min(len(capable), rng.randint(1, 2)))
    # Always draw the kind, so forcing one leaves the rest of the case unchanged.
    drawn = "fold" if rng.random() < 0.15 else "battle"
    kind = kind or drawn
    roll = rng.random()
    if roll < 0.70:
        ticks = rng.randint(400, 1600)
    elif roll < 0.90:
        ticks = rng.randint(1600, 3800)
    else:
        ticks = 7200
    case = {
        "type": kind, "seed": seed,
        "engine_seed": rng.randrange(1, 0x7FFFFFFF),
        "decks": decks,
        "levels": [rng.randint(9, 15), rng.randint(9, 15)],
        "king_levels": [rng.randint(9, 15), rng.randint(9, 15)],
        "heroes": heroes,
        "ticks": ticks,
        "play_every": rng.choice((3, 6, 10, 16)),
        "illegal_share": rng.choice((0.0, 0.1, 0.25)),
        "actions": None,
        "fork": None,
        "determinism": False,
    }
    if kind == "battle":
        if rng.random() < 0.3:
            fork_tick = rng.randint(1, max(1, min(case["ticks"] - 1, 2400)))
            case["fork"] = {"tick": fork_tick, "steps": rng.randint(20, 200), "actions": None}
        case["determinism"] = case["fork"] is not None or rng.random() < 0.25
    else:
        case["ticks"] = min(case["ticks"], 2400)
        case["events"] = make_events(rng, case)
        case["stop_tick"] = (None if rng.random() < 0.5
                             else rng.randint(0, case["ticks"]))
        case["extra_steps"] = rng.randint(50, 300)
    return case


def _troop_point(rng, side):
    """A deploy-area-biased point for a troop; may still be refused by the deploy rule."""
    if rng.random() < 0.5:
        x = rng.choice(EDGE_X)
        y = rng.choice(EDGE_Y_LOW if side == 0 else EDGE_Y_HIGH)
    else:
        x = rng.randrange(0, ARENA_W)
        y = rng.randrange(0, 15000) if side == 0 else rng.randrange(17000, ARENA_H)
    return x, y


def _spell_point(rng):
    if rng.random() < 0.4:
        return rng.choice(EDGE_X), rng.choice(EDGE_Y_LOW + EDGE_Y_HIGH)
    return rng.randrange(0, ARENA_W), rng.randrange(0, ARENA_H)


def make_events(rng, case):
    """A random but well-formed §1.1 event log for the fold."""
    events = []
    ticks = case["ticks"]
    plays = []
    for _ in range(rng.randint(3, 40)):
        team = rng.randrange(2)
        card = rng.choice(case["decks"][team])
        tick = rng.randrange(0, ticks)
        if is_spell_like(card):
            x, y = _spell_point(rng)
        else:
            x, y = _legal_tile(rng, team)
        event = {"tick": tick, "team": team, "card": card, "tile": [x, y]}
        if rng.random() < 0.2:
            event["t"] = "spell" if is_spell_like(card) else "play"
        if rng.random() < 0.2:
            event["deploy_ticks"] = rng.randint(0, 30)
        events.append(event)
        plays.append(event)
    for team in range(2):
        capable = [c for c in case["decks"][team] if hero_capable(c)]
        if capable and rng.random() < 0.4:
            # A well-formed line names a live hero body: put it on the tick of a play of
            # the card, ordered after it, so the fold has just injected that body.
            card = rng.choice(capable)
            x, y = _legal_tile(rng, team)
            tick = rng.randrange(0, ticks)
            events.append({"tick": tick, "order": 0, "team": team, "card": card,
                           "tile": [x, y]})
            events.append({"tick": tick, "order": 1, "kind": "ability", "team": team,
                           "card": card, "slot": 0})
    for _ in range(rng.randint(0, 3)):
        team = rng.randrange(2)
        events.append({"tick": rng.randrange(0, ticks), "kind": "hand_change", "team": team,
                       "cards": rng.sample(case["decks"][team], 4)})
    for _ in range(rng.randint(0, 3)):
        events.append({"tick": rng.randrange(0, ticks), "kind": "tower_destroyed",
                       "team": rng.randrange(2), "side": rng.choice(("left", "right", "king"))})
    if rng.random() < 0.3:
        events.append({"tick": rng.randrange(0, ticks), "kind": "overtime"})
    if rng.random() < 0.2:
        events.append({"tick": rng.randrange(0, ticks), "kind": "match_end"})
    if plays and rng.random() < 0.4:
        play = rng.choice(plays)
        other = rng.choice(case["decks"][play["team"]])
        events.append({"tick": play["tick"] + rng.randint(0, 40), "t": "repair",
                       "edit": "re-label", "from": play["card"], "to": other,
                       "team": play["team"], "accepted": rng.random() < 0.8})
    if rng.random() < 0.3:
        events.append({"tick": rng.randrange(0, ticks), "t": "desync",
                       "predicted": rng.randint(0, 5), "observed": rng.randint(0, 5)})
    rng.shuffle(events)
    return events


_PROBE = None


def _legal_tile(rng, team):
    """A tile centre the deploy rule accepts on an empty board."""
    global _PROBE
    if _PROBE is None:
        from crsim.battle import Battle
        _PROBE = Battle()
    for _ in range(50):
        x, y = _troop_point(rng, team)
        if _PROBE.can_place_troop(team, x, y):
            return x, y
    return (9000, 10000) if team == 0 else (9000, 22000)


# ---------------------------------------------------------------------------
# invariant checker
# ---------------------------------------------------------------------------

class Failure(Exception):
    pass


def _engine_frame(tb):
    """file:line:function of the innermost engine frame of a traceback."""
    frames = traceback.extract_tb(tb)
    for frame in reversed(frames):
        if os.sep + "crsim" + os.sep in frame.filename or "/crsim/" in frame.filename:
            return "%s:%d:%s" % (os.path.basename(frame.filename), frame.lineno, frame.name)
    if frames:
        frame = frames[-1]
        return "%s:%d:%s" % (os.path.basename(frame.filename), frame.lineno, frame.name)
    return "?"


# docs/FUZZ.md F3: a ground unit that *walks or is pushed* onto the river (origin
# "entered_in_state_*") is kept, crforge-faithful and seen in the real game (crowd pushes
# carry troops over the river), so it is not a failure by default.
# docs/FUZZ.md F12: a unit *made* on the water ("spawned_in_water") by a death or spawner
# ring, a hero summon or a card formation is crforge-faithful too: SpawnPlacement.ring places
# with a passable test that is always true, a single death child that finds no passable
# point stands at x + 1 (CharacterSpawns.deathSpawnRow), and CardPlacement clamps a
# formation only into its y interval; the child then walks off the river. Played troops and
# impact spawns are moved off water (deploy mask, Relocation.relocate) and are pinned by
# test_river_and_bounds. So by default neither origin fails on sight; what fails is a ground
# unit that keeps *walking* on the water longer than WATER_STUCK_TICKS
# (ground_unit_stuck_in_water): standing or attacking there is F3's kept behaviour.
# A unit already on the board when a checker starts (a fold's tail) has no known origin
# ("present_at_start"). --strict-water (or CRSIM_FUZZ_STRICT_WATER=1) reports every water
# entry from its second tick, as before, to measure F3 and F12.
STRICT_WATER = os.environ.get("CRSIM_FUZZ_STRICT_WATER") == "1"
WATER_STUCK_TICKS = 200   # 10 s: the campaign's longest walk off the river is far shorter


class Checker:
    """Per-battle invariant state; records failures instead of raising."""

    def __init__(self, battle, label, max_failures=40, inherit=None):
        self.label = label
        self.failures = []
        self.seen = set()
        self.max_failures = max_failures
        if inherit is not None:
            # a fork continues its source's elixir accounting
            self.start = list(inherit.start)
            self.regen = list(inherit.regen)
        else:
            self.start = [side.elixir + side.spent + side.wasted - side.earned
                          for side in battle.sides]
            self.regen = [0, 0]
        self.dead_towers = set()
        self.crowns = [battle.crowns(0), battle.crowns(1)]
        self.empty_since = [[None] * 4, [None] * 4]
        self.seen_projectiles = {p.id for p in battle.projectiles}
        if inherit is not None:
            # a fork continues its source's history: a unit on the water at the fork was
            # not made there
            self.water_ticks = dict(inherit.water_ticks)
            self.water_walk = dict(inherit.water_walk)
            self.first_seen = dict(inherit.first_seen)
            self.water_origin = dict(inherit.water_origin)
        else:
            self.water_ticks = {}
            self.water_walk = {}
            self.first_seen = {u.id: None for u in battle.units}
            self.water_origin = {}
        self.check_board(battle, "init")

    # -- recording -----------------------------------------------------------

    def fail(self, check, key, tick, detail, trace=None, row=None):
        signature = "%s|%s" % (check, key)
        if signature in self.seen or len(self.failures) >= self.max_failures:
            return
        self.seen.add(signature)
        self.failures.append({"signature": signature, "check": check, "key": key,
                              "tick": tick, "where": self.label, "detail": detail,
                              "trace": trace, "row": row})

    def exception(self, phase, tick, error, detail=""):
        trace = traceback.format_exc()
        key = "%s@%s" % (type(error).__name__, _engine_frame(error.__traceback__))
        self.fail("exception_" + phase, key, tick, "%s: %s %s" % (type(error).__name__,
                                                                   error, detail), trace)

    # -- the step ------------------------------------------------------------

    def before_step(self, battle):
        self.pre_stop = [side.production_stop_ms for side in battle.sides]
        self.pre_dead = {u.id for u in battle.units if u.dead or u.removed}
        self.pre_dead_ids = set(self.pre_dead)
        self.pre_alive = {u.id: u for u in battle.units if not u.dead and not u.removed}

    def after_step(self, battle, stepped=True):
        tick = battle.tick
        if stepped:
            for side_index, side in enumerate(battle.sides):
                if self.pre_stop[side_index] < 1 and battle.timeline.full_bar_ms:
                    self.regen[side_index] += max(
                        0, MAX_MANA * 500000 // battle.timeline.full_bar_ms)
            # dead units never act / never come back
            for unit in battle.units:
                if unit.id in self.pre_dead_ids:
                    self.fail("dead_unit_on_board", unit.row, tick,
                              "unit %d %s dead=%s removed=%s still listed" % (
                                  unit.id, unit.card, unit.dead, unit.removed))
            for projectile in battle.projectiles:
                if projectile.id in self.seen_projectiles:
                    continue
                self.seen_projectiles.add(projectile.id)
                owner = projectile.owner
                if owner is not None and getattr(owner, "id", None) in self.pre_dead_ids:
                    self.fail("dead_unit_acted", "%s->%s" % (owner.row, projectile.name), tick,
                              "projectile %s launched by unit %d (%s), dead before the step"
                              % (projectile.name, owner.id, owner.card))
        self.check_board(battle, "step" if stepped else "play")

    def check_board(self, battle, phase):
        tick = battle.tick
        # elixir
        for side_index, side in enumerate(battle.sides):
            if not (0 <= side.elixir <= MAX_MANA * SCALE):
                self.fail("elixir_range", "side", tick, "side %d elixir %d" % (
                    side_index, side.elixir))
            # earned: a collector, a death payout (Elixir Golem), an ability refund,
            # all paid through MatchSide.gain; the regeneration is recomputed here.
            expected = self.start[side_index] + self.regen[side_index] + side.earned
            actual = side.elixir + side.spent + side.wasted
            if actual != expected:
                self.fail("elixir_conservation", phase, tick,
                          "side %d: elixir+spent+wasted=%d, start+regen=%d (diff %d)" % (
                              side_index, actual, expected, actual - expected))
                # resynchronise so one drift is reported once
                self.start[side_index] += actual - expected
            # hand
            hand = side.hand
            deck_n = len(side.deck)
            filled = [s for s in hand.slots if s != -1]
            if len(hand.slots) != 4 or sorted(filled + list(hand.queue)) != list(range(deck_n)):
                self.fail("hand_permutation", phase, tick, "side %d slots %s queue %s" % (
                    side_index, hand.slots, hand.queue))
            limit = 4 * (battle.timeline.next_card_cooldown_ms // TICK_MS + 1) + 4
            for slot in range(4):
                if hand.slots[slot] == -1:
                    since = self.empty_since[side_index][slot]
                    if since is None:
                        self.empty_since[side_index][slot] = tick
                    elif tick - since > limit:
                        self.fail("hand_slot_stuck_empty", "slot", tick,
                                  "side %d slot %d empty since tick %d" % (
                                      side_index, slot, since))
                else:
                    self.empty_since[side_index][slot] = None
        # towers and crowns: a side always owns one king and two princess towers; the
        # ones not standing (absent, or present and dead) are the dead ones.
        dead_count = [2, 2]
        king_dead = [True, True]
        for unit in battle.units:
            if unit.kind not in ("king", "princess"):
                continue
            if unit.dead:
                self.dead_towers.add(unit.id)
                continue
            if unit.id in self.dead_towers:
                self.fail("tower_revived", unit.kind, tick, "tower %d revived" % unit.id)
            if unit.kind == "king":
                king_dead[unit.side] = False
            else:
                dead_count[unit.side] -= 1
        for side in range(2):
            expected = 3 if king_dead[side] else min(2, dead_count[side])
            if battle.crowns_lost[side] != expected:
                self.fail("crowns_mismatch", "side_lost", tick,
                          "side %d crowns_lost %d, dead princesses %d, king dead %s" % (
                              side, battle.crowns_lost[side], dead_count[side], king_dead[side]))
        for side in range(2):
            crowns = battle.crowns(side)
            if crowns < self.crowns[side]:
                self.fail("crowns_decreased", "side", tick, "side %d %d -> %d" % (
                    side, self.crowns[side], crowns))
            if not 0 <= crowns <= 3:
                self.fail("crowns_range", "side", tick, "side %d crowns %d" % (side, crowns))
            self.crowns[side] = crowns
        if phase == "step" and any(king_dead) and not battle.game_over:
            self.fail("king_dead_match_running", "game_over", tick, "kings dead %s" % king_dead)
        if battle.winner is not None:
            if not battle.game_over:
                self.fail("winner_without_game_over", "winner", tick, str(battle.winner))
            loser = 1 - battle.winner
            if battle.crowns(battle.winner) < battle.crowns(loser):
                self.fail("winner_fewer_crowns", "winner", tick, "winner %d crowns %d-%d" % (
                    battle.winner, battle.crowns(0), battle.crowns(1)))
        # units
        for unit in battle.units:
            entity = unit.entity
            row = unit.row
            if unit.id not in self.first_seen:
                self.first_seen[unit.id] = tick
            if unit.dead or unit.removed:
                if phase == "step":
                    self.fail("dead_unit_on_board", row, tick, "unit %d dead=%s removed=%s" % (
                        unit.id, unit.dead, unit.removed))
                continue
            x, y = entity.x, entity.y
            if not isinstance(x, int) or not isinstance(y, int):
                self.fail("non_integer_position", row, tick, "unit %d %s at %r,%r" % (
                    unit.id, unit.card, x, y))
                continue
            if not (0 <= x < ARENA_W and 0 <= y < ARENA_H):
                self.fail("outside_arena", row, tick, "unit %d %s at %d,%d state %d" % (
                    unit.id, unit.card, x, y, entity.state))
            else:
                col, cell_row = x // 500, y // 500
                if (battle.grid.water(col, cell_row) and not entity.air and not entity.z
                        and not unit.movement_config.jump_enabled
                        and entity.state not in (S.JUMPING, S.DASHING)):
                    count = self.water_ticks.get(unit.id, 0) + 1
                    self.water_ticks[unit.id] = count
                    # "deep": the four points a quarter tile away are water too, so the
                    # centre is not just clipping a bank or a bridge edge.
                    deep = all(
                        0 <= px < ARENA_W and 0 <= py < ARENA_H
                        and battle.grid.water(px // 500, py // 500)
                        for px, py in ((x - 250, y), (x + 250, y), (x, y - 250), (x, y + 250)))
                    if count == 1:
                        seen = self.first_seen.get(unit.id, tick)
                        if seen is None:
                            origin = "present_at_start"
                        elif seen >= tick - 1:
                            origin = "spawned_in_water"
                        else:
                            origin = "entered_in_state_%d" % entity.state
                        self.water_origin[unit.id] = origin
                    origin = self.water_origin.get(unit.id, "?")
                    detail = "unit %d %s at %d,%d (cell %d,%d) state %d for %d ticks" % (
                        unit.id, unit.card, x, y, col, cell_row, entity.state, count)
                    if count >= 2 and STRICT_WATER:
                        self.fail("ground_unit_in_water" if deep else "ground_unit_clips_water",
                                  origin, tick, detail, row=row)
                    # Stuck: walking on the river for longer than any crossing takes. A unit
                    # that stands or attacks there (a pushed Princess shooting from the bank,
                    # F3) or cannot move (a SantaPresent token dropped there) is not walking.
                    walking = self.water_walk.get(unit.id, 0)
                    # once the match is over the board is frozen in whatever state it had
                    # (campaign seed 106: a fold ended by its match_end line), so nothing walks
                    if entity.state == S.MOVING and phase == "step" and not battle.game_over:
                        walking += 1
                        self.water_walk[unit.id] = walking
                    if walking > WATER_STUCK_TICKS:
                        self.fail("ground_unit_stuck_in_water", origin, tick,
                                  detail + ", walking %d" % walking, row=row)
                else:
                    self.water_ticks.pop(unit.id, None)
                    self.water_walk.pop(unit.id, None)
            hp = unit.hp
            if hp is None:
                continue
            if hp.hit_points > hp.maximum:
                self.fail("hp_above_max", row, tick, "unit %d %s hp %d > max %d" % (
                    unit.id, unit.card, hp.hit_points, hp.maximum))
            if hp.hit_points < 0:
                self.fail("hp_negative", row, tick, "unit %d %s hp %d" % (
                    unit.id, unit.card, hp.hit_points))
            if not 0 <= hp.shield <= max(hp.shield_maximum, 0):
                self.fail("shield_range", row, tick, "unit %d %s shield %d max %d" % (
                    unit.id, unit.card, hp.shield, hp.shield_maximum))
            if phase == "step" and hp.hit_points <= 0 and hp.maximum > 0:
                if entity.state in (S.DEPLOYING, S.WAITING_TO_DEPLOY):
                    self.fail("zero_hp_deploying", row, tick,
                              "unit %d %s at 0 hp while deploying (state %d)" % (
                                  unit.id, unit.card, entity.state))
                elif row not in ZERO_HP_TOKEN_ROWS:
                    self.fail("alive_at_zero_hp", row, tick, "unit %d %s hp %d state %d" % (
                        unit.id, unit.card, hp.hit_points, entity.state))
        for projectile in battle.projectiles:
            if projectile.rolling:
                continue   # a rolling Log runs its range past the edge, as in the game
            if getattr(projectile, "pierce", False) and projectile.projectile_range >= 1:
                # A line body (Elite Archer / Magic Archer arrows, Bowler boulder) flies its
                # ProjectileRange from the launcher toward the aim and then ends (crforge
                # ProjectileEntity.aim); like the Log it may pass the arena edge on the
                # way, so its bound is the range from where it started, not the arena.
                dx = projectile.x - projectile.start_x
                dy = projectile.y - projectile.start_y
                reach = projectile.projectile_range + 1000
                if dx * dx + dy * dy > reach * reach:
                    self.fail("projectile_past_range", projectile.name, tick,
                              "projectile %s at %r,%r, started %r,%r, range %d" % (
                                  projectile.name, projectile.x, projectile.y,
                                  projectile.start_x, projectile.start_y,
                                  projectile.projectile_range))
                continue
            if not (-4000 <= projectile.x <= ARENA_W + 4000
                    and -4000 <= projectile.y <= ARENA_H + 4000):
                self.fail("projectile_far_outside", projectile.name, tick,
                          "projectile %s at %r,%r" % (projectile.name, projectile.x,
                                                      projectile.y))

    # -- plays ---------------------------------------------------------------

    def snapshot_side(self, battle, side):
        s = battle.sides[side]
        return (s.elixir, s.spent, tuple(s.hand.slots), tuple(s.hand.queue))

    def check_play(self, battle, side, card, x, y, before, accepted, expect, cost):
        tick = battle.tick
        after = self.snapshot_side(battle, side)
        if not accepted:
            if after != before:
                self.fail("refused_play_changed_state", card, tick,
                          "side %d %s at %d,%d: %s -> %s" % (side, card, x, y, before, after))
            if expect == "legal":
                self.fail("legal_play_refused", resolve_safe(card), tick,
                          "side %d %s at %d,%d refused" % (side, card, x, y))
            return
        if expect != "legal":
            self.fail("illegal_play_accepted", expect, tick,
                      "side %d %s at %d,%d accepted (%s)" % (side, card, x, y, expect))
        spent = after[1] - before[1]
        if cost is not None and spent != min(cost * SCALE, before[0]):
            self.fail("play_cost_mismatch", resolve_safe(card), tick,
                      "side %d %s spent %d, play_cost %s" % (side, card, spent, cost))
        self.check_board(battle, "play")


def resolve_safe(card):
    try:
        return card if card in SPELL_CARDS else resolve(card)
    except Exception:  # pylint: disable=broad-except
        return str(card)


# ---------------------------------------------------------------------------
# battle runner
# ---------------------------------------------------------------------------

def _new_bridge(case):
    # The campaign and its reproducers were recorded before Bridge gained the real game's
    # 4.5 s start lock (match-rules M7); with it every tick-0 play of a reproducer is
    # refused and the case silently stops reproducing. A case opts in with
    # "start_cooldown": true.
    return B.Bridge(decks=tuple(tuple(d) for d in case["decks"]),
                    levels=tuple(case["levels"]), king_levels=tuple(case["king_levels"]),
                    seed=case["engine_seed"], heroes=set(case["heroes"]) or None,
                    start_cooldown=bool(case.get("start_cooldown", False)))


def _classify_play(battle, side, card, x, y):
    """'legal' when the engine should accept the play, else why it should refuse."""
    deck_names = [c.name for c in battle.sides[side].deck]
    if card not in deck_names:
        return "card_not_in_deck"
    effects = getattr(battle, "card_effects", None)
    if effects is not None and effects.ladder:
        from crsim.card_effects import is_event_only
        if is_event_only(card):
            # NotVisible event cards (Warmth, Wizard Trio, Rocket Silo, Party
            # Rocket) are refused on the ladder (card_effects.before_play).
            return "event_only_card"
    if not battle.can_play(side, card):
        return "not_playable_now"
    cost = battle.play_cost(side, card)
    if cost is None or battle.whole_elixir(side) < cost:
        return "not_playable_now"
    row = card if card in SPELL_CARDS else resolve(card)
    target = row
    if row == "Mirror":
        target = battle.sides[side].last_played_copy.name
    if is_spell_like(target):
        if not (0 <= x < ARENA_W and 0 <= y < ARENA_H):
            return "spell_outside_arena"
        return "legal"
    # The card-aware rule is the one play_card applies (deploy_mask.place, crforge's
    # MapCheck plus the placement search): a drop off the deploy area but past the map
    # check is accepted and moved onto a legal tile, so only the map check and an empty
    # search make a troop play illegal.
    # A Mirror is placed by the card it repeats (play_card re-enters with it; the env's
    # mask resolves it the same way, env.py _placed_card): the Mirror row's own deploy
    # mask answers for a point the repeat refuses (campaign seed 77, x = -1).
    if not battle.can_place_troop(side, x, y, target if row == "Mirror" else card):
        return "troop_outside_deploy_area"
    return "legal"


def _generate_actions(battle, rng, side, case):
    """The driver: the actions one side takes this tick."""
    hand = [battle.sides[side].deck[i].name for i in battle.sides[side].hand.slots if i >= 0]
    deck = [c.name for c in battle.sides[side].deck]
    roll = rng.random()
    if roll < case["illegal_share"]:
        what = rng.randrange(4)
        if what == 0:
            queued = [battle.sides[side].deck[i].name for i in battle.sides[side].hand.queue]
            card = rng.choice(queued) if queued else rng.choice(deck)
            x, y = _troop_point(rng, side)
        elif what == 1:
            card = rng.choice([c for c in card_pool() if c not in deck])
            x, y = _troop_point(rng, side)
        elif what == 2:
            troops = [c for c in hand if not is_spell_like(c)] or deck
            card = rng.choice(troops)
            x, y = rng.choice(((rng.randrange(ARENA_W), rng.randrange(17000, ARENA_H)
                                if side == 0 else rng.randrange(0, 15000)),
                               (rng.randrange(ARENA_W), rng.randrange(15000, 17000)),
                               (rng.choice((-1, -500, ARENA_W, ARENA_W + 300)),
                                rng.randrange(ARENA_H))))
        else:
            spells = [c for c in hand if is_spell_like(c)] or deck
            card = rng.choice(spells)
            x, y = rng.choice(((-1, rng.randrange(ARENA_H)), (ARENA_W, rng.randrange(ARENA_H)),
                               (rng.randrange(ARENA_W), -300), (rng.randrange(ARENA_W),
                                                                ARENA_H + 10)))
        return [["play", side, card, int(x), int(y)]]
    if roll < case["illegal_share"] + 0.08:
        heroes = [u.id for u in battle.units if u.side == side and u.hero_form and not u.dead]
        others = [u.id for u in battle.units]
        if heroes and rng.random() < 0.8:
            return [["ability", side, rng.choice(heroes)]]
        if others:
            return [["ability", side, rng.choice(others)]]
        return []
    playable = [c for c in hand if battle.can_play(side, c)]
    if not playable:
        return []
    card = rng.choice(playable)
    row = card if card in SPELL_CARDS else resolve(card)
    target = row
    if row == "Mirror":
        last = battle.sides[side].last_played_copy
        if last is None:
            return []
        target = last.name
    if is_spell_like(target):
        x, y = _spell_point(rng)
        return [["play", side, card, x, y]]
    for _ in range(25):
        x, y = _troop_point(rng, side)
        if battle.can_place_troop(side, x, y):
            return [["play", side, card, x, y]]
    return []


def _apply(bridge, action, checker):
    """Executes one recorded action under the play/ability invariants."""
    battle = bridge.battle
    kind = action[0]
    if kind == "ability":
        _, side, unit_id = action
        try:
            battle.activate_ability(unit_id)
        except Exception as error:  # pylint: disable=broad-except
            checker.exception("ability", battle.tick, error, "unit %s" % unit_id)
            return False
        checker.check_board(battle, "play")
        return True
    _, side, card, x, y = action
    try:
        expect = _classify_play(battle, side, card, x, y)
        cost = battle.play_cost(side, card) if expect == "legal" else None
    except Exception as error:  # pylint: disable=broad-except
        checker.exception("classify", battle.tick, error, "%s" % (action,))
        return False
    before = checker.snapshot_side(battle, side)
    try:
        accepted = battle.play_card(side, card, x, y)
    except Exception as error:  # pylint: disable=broad-except
        checker.exception("play", battle.tick, error, "%s" % (action,))
        return False
    checker.check_play(battle, side, card, x, y, before, accepted, expect, cost)
    return True


class Run:
    """One battle run: the bridge, its checker and the per-tick cumulative hashes."""

    def __init__(self, case, label, hashing):
        self.bridge = _new_bridge(case)
        self.checker = Checker(self.bridge.battle, label)
        self.hasher = BoardHasher() if hashing else None
        self.hashes = []
        self.alive = True

    def step(self):
        battle = self.bridge.battle
        self.checker.before_step(battle)
        try:
            self.bridge.step(1)
        except Exception as error:  # pylint: disable=broad-except
            self.checker.exception("step", battle.tick, error)
            self.alive = False
            return
        self.checker.after_step(self.bridge.battle)
        if self.hasher is not None:
            self.hasher(self.bridge.battle)
            self.hashes.append(self.hasher.digest.copy().hexdigest()[:16])


def _unit_state(unit):
    entity = unit.entity
    return (unit.card, entity.x, entity.y, entity.state,
            unit.hp.hit_points if unit.hp is not None else None, unit.dead)


def _first_difference(a, b):
    """(row, description) of the first unit that differs between two boards."""
    units_a = {u.id: u for u in a.units}
    units_b = {u.id: u for u in b.units}
    for unit_id in sorted(set(units_a) | set(units_b)):
        ua, ub = units_a.get(unit_id), units_b.get(unit_id)
        if ua is None or ub is None:
            only = ua or ub
            return only.row, "unit %d %s only on one board" % (unit_id, only.card)
        if _unit_state(ua) != _unit_state(ub):
            return ua.row, "unit %d: original %s, fork %s" % (unit_id, _unit_state(ua),
                                                              _unit_state(ub))
    return "board", "no unit differs (projectiles, zones, sides or pending)"


def run_battle(case, generate=False, with_fork=True, hashing=None, tail_after_end=20):
    """Runs a battle case. Returns (failures, hashes, ticks run)."""
    if generate:
        case["actions"] = []
        rng = random.Random(case["seed"] ^ 0x5DEECE66D)
        frng = random.Random(case["seed"] ^ 0xB5297A4D)
        if case.get("fork"):
            case["fork"]["actions"] = []
    else:
        rng = frng = None
    by_tick = {}
    if not generate:
        for entry in case["actions"]:
            by_tick.setdefault(entry[0], []).append(entry[1:])
    fork = case.get("fork") if with_fork else None
    fork_by_tick = {}
    if fork and not generate:
        for entry in fork["actions"]:
            fork_by_tick.setdefault(entry[0], []).append(entry[1:])
    if hashing is None:
        hashing = bool(case.get("determinism"))
    main = Run(case, "main", hashing)
    twin = None          # stepped with the same actions: fork fidelity
    rogue = None         # stepped with divergent actions: fork independence
    end_tick = None
    for tick in range(case["ticks"]):
        battle = main.bridge.battle
        if fork and tick == fork["tick"]:
            try:
                twin_bridge = main.bridge.fork()
                rogue_bridge = main.bridge.fork()
            except Exception as error:  # pylint: disable=broad-except
                main.checker.exception("fork", tick, error)
                fork = None
            else:
                twin = Run.__new__(Run)
                twin.bridge, twin.hasher, twin.hashes, twin.alive = twin_bridge, None, [], True
                twin.checker = main.checker
                rogue = Run.__new__(Run)
                rogue.bridge, rogue.hasher, rogue.hashes, rogue.alive = (rogue_bridge, None,
                                                                        [], True)
                rogue.checker = Checker(rogue_bridge.battle, "fork_rogue",
                                        inherit=main.checker)
                twin.checker = Checker.__new__(Checker)
                twin.checker.__dict__.update(copy.deepcopy(
                    {k: v for k, v in main.checker.__dict__.items() if k not in (
                        "pre_alive",)}))
                twin.checker.label = "fork_twin"
                twin.checker.failures = []
                twin.checker.seen = set()
        in_fork = fork is not None and twin is not None and tick < fork["tick"] + fork["steps"]
        # the original's actions
        if generate:
            actions = []
            if tick % case["play_every"] == 0 and not battle.game_over:
                for side in (0, 1):
                    actions.extend(_generate_actions(battle, rng, side, case))
            for action in actions:
                case["actions"].append([tick] + action)
        else:
            actions = by_tick.get(tick, [])
        # the rogue clone moves first, with its own actions, interleaved with the original
        if in_fork and rogue.alive:
            rbattle = rogue.bridge.battle
            if generate:
                ractions = []
                if not rbattle.game_over:
                    for side in (0, 1):
                        if frng.random() < 0.3:
                            ractions.extend(_generate_actions(rbattle, frng, side, case))
                for action in ractions:
                    case["fork"]["actions"].append([tick] + action)
            else:
                ractions = fork_by_tick.get(tick, [])
            for action in ractions:
                _apply(rogue.bridge, action, rogue.checker)
            rogue.step()
        for action in actions:
            if not _apply(main.bridge, action, main.checker):
                main.alive = False
                break
        if in_fork and twin.alive:
            for action in actions:
                _apply(twin.bridge, action, twin.checker)
        if not main.alive:
            break
        main.step()
        if not main.alive:
            break
        if in_fork and twin.alive:
            twin_hasher = BoardHasher()
            main_hasher = BoardHasher()
            twin.checker.before_step(twin.bridge.battle)
            try:
                twin.bridge.step(1)
            except Exception as error:  # pylint: disable=broad-except
                twin.checker.exception("step", tick, error)
                twin.alive = False
            else:
                twin.checker.after_step(twin.bridge.battle)
                twin_hasher(twin.bridge.battle)
                main_hasher(main.bridge.battle)
                if twin_hasher.digest.digest() != main_hasher.digest.digest():
                    row, what = _first_difference(main.bridge.battle, twin.bridge.battle)
                    main.checker.fail("fork_fidelity", row, main.bridge.battle.tick,
                                      "a fork (made at tick %d) stepped with the original's "
                                      "actions diverged at tick %d: %s" % (
                                          fork["tick"], main.bridge.battle.tick, what))
                    twin.alive = False
        if main.bridge.battle.game_over:
            if end_tick is None:
                end_tick = tick
            elif tick - end_tick >= tail_after_end:
                break
    failures = list(main.checker.failures)
    if twin is not None:
        failures.extend(twin.checker.failures)
    if rogue is not None:
        failures.extend(rogue.checker.failures)
    return failures, main.hashes, main.bridge.battle.tick


def check_battle(case, generate=False):
    """A battle case with its determinism / fork-independence re-runs."""
    failures, hashes, ticks = run_battle(case, generate=generate)
    if case.get("determinism") and not any(f["check"].startswith("exception") for f in failures):
        _f2, hashes2, _t2 = run_battle(case, with_fork=False, hashing=True)
        if hashes2 != hashes:
            first = next((i for i, (a, b) in enumerate(zip(hashes, hashes2)) if a != b),
                         min(len(hashes), len(hashes2)))
            if case.get("fork"):
                _f3, hashes3, _t3 = run_battle(case, with_fork=False, hashing=True)
                if hashes3 != hashes2:
                    failures.append(_det_failure("nondeterminism", "rerun", first + 1))
                else:
                    failures.append(_det_failure(
                        "fork_independence", "original_changed", first + 1,
                        "stepping forks changed the original (fork at tick %d)"
                        % case["fork"]["tick"]))
            else:
                failures.append(_det_failure("nondeterminism", "rerun", first + 1))
    return failures, ticks


def _det_failure(check, key, tick, detail=None):
    return {"signature": "%s|%s" % (check, key), "check": check, "key": key, "tick": tick,
            "where": "rerun", "detail": detail or "board hash differs from tick %d" % tick,
            "trace": None}


# ---------------------------------------------------------------------------
# fold runner
# ---------------------------------------------------------------------------

def _fold(case, events, stop_tick):
    return B.replay_from_seed(events, decks=tuple(tuple(d) for d in case["decks"]),
                              levels=tuple(case["levels"]),
                              king_levels=tuple(case["king_levels"]),
                              seed=case["engine_seed"], stop_tick=stop_tick)


def _digest(battle):
    hasher = BoardHasher()
    hasher(battle)
    return hasher.digest.hexdigest()[:16]


def check_fold(case, generate=False):
    del generate
    label_checker = Checker.__new__(Checker)
    label_checker.failures, label_checker.seen, label_checker.max_failures = [], set(), 40
    label_checker.label = "fold"
    events = case["events"]
    stop = case.get("stop_tick")
    try:
        bridge = _fold(case, events, stop)
    except Exception as error:  # pylint: disable=broad-except
        label_checker.exception("fold", -1, error)
        return label_checker.failures, 0
    try:
        again = _fold(case, events, stop)
        if _digest(again.battle) != _digest(bridge.battle):
            label_checker.fail("nondeterminism", "fold_twice", bridge.battle.tick,
                               "folding the same log twice differs")
        if stop is not None:
            prefix = [e for e in events if e["tick"] <= stop]
            cut = _fold(case, prefix, stop)
            if _digest(cut.battle) != _digest(bridge.battle):
                label_checker.fail("fold_prefix_mismatch", "stop_tick", stop,
                                   "fold(log, stop) != fold(log[<=stop], stop)")
    except Exception as error:  # pylint: disable=broad-except
        label_checker.exception("fold", -1, error)
    # The folded board, then more steps under the per-tick invariants. The fold injects
    # bodies (no spend) and forces hands, so the checker starts from the folded state.
    checker = Checker(bridge.battle, "fold_tail")
    checker.failures = [f for f in checker.failures if f["check"] not in (
        "elixir_conservation",)]
    checker.seen = {f["signature"] for f in checker.failures}
    for _ in range(case.get("extra_steps", 100)):
        checker.before_step(bridge.battle)
        try:
            bridge.step(1)
        except Exception as error:  # pylint: disable=broad-except
            checker.exception("step", bridge.battle.tick, error)
            break
        checker.after_step(bridge.battle)
    return label_checker.failures + checker.failures, bridge.battle.tick


def check_case(case, generate=False):
    if case["type"] == "fold":
        return check_fold(case, generate)
    return check_battle(case, generate)


# ---------------------------------------------------------------------------
# campaign
# ---------------------------------------------------------------------------

def _worker(seed):
    started = time.time()
    case = make_case(seed)
    try:
        failures, ticks = check_case(case, generate=True)
    except Exception as error:  # pylint: disable=broad-except  (a harness bug)
        failures = [{"signature": "harness_error|%s" % type(error).__name__,
                     "check": "harness_error", "key": type(error).__name__, "tick": -1,
                     "where": "harness", "detail": str(error),
                     "trace": traceback.format_exc()}]
        ticks = -1
    return {"seed": seed, "type": case["type"], "ticks": ticks,
            "seconds": round(time.time() - started, 2),
            "failures": failures, "case": case if failures else None}


def campaign(args):
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "results.jsonl")
    done = set()
    if os.path.exists(path) and not args.fresh:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                try:
                    done.add(json.loads(line)["seed"])
                except Exception:  # pylint: disable=broad-except
                    pass
    seeds = [s for s in range(args.first_seed, args.first_seed + args.cases) if s not in done]
    started = time.time()
    mode = "a" if done else "w"
    with open(path, mode, encoding="utf-8") as stream:
        if args.jobs <= 1:
            results = map(_worker, seeds)
        else:
            pool = multiprocessing.Pool(args.jobs, maxtasksperchild=50)
            results = pool.imap_unordered(_worker, seeds)
        for count, result in enumerate(results, 1):
            stream.write(json.dumps(result) + "\n")
            stream.flush()
            if count % 10 == 0 or result["failures"]:
                print("[%5d/%d %.0fs] seed %d %s %d ticks %s" % (
                    count, len(seeds), time.time() - started, result["seed"], result["type"],
                    result["ticks"], sorted({f["signature"] for f in result["failures"]})),
                      flush=True)
    summarize(args.out)


def summarize(out):
    groups = {}
    cases = 0
    ticks = 0
    with open(os.path.join(out, "results.jsonl"), encoding="utf-8") as stream:
        for line in stream:
            result = json.loads(line)
            cases += 1
            ticks += max(0, result["ticks"])
            for failure in result["failures"]:
                group = groups.setdefault(failure["signature"], {
                    "count": 0, "seeds": [], "example": failure})
                group["count"] += 1
                if len(group["seeds"]) < 20:
                    group["seeds"].append(result["seed"])
    summary = {"cases": cases, "ticks": ticks, "signatures": len(groups),
               "groups": dict(sorted(groups.items(), key=lambda kv: -kv[1]["count"]))}
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=1)
    print("cases %d ticks %d distinct failure signatures %d" % (cases, ticks, len(groups)))
    for signature, group in summary["groups"].items():
        print("  %5d  %s  e.g. seed %s" % (group["count"], signature, group["seeds"][:5]))
    return summary


# ---------------------------------------------------------------------------
# shrinking
# ---------------------------------------------------------------------------

def reproduces(case, signature):
    try:
        failures, _ticks = check_case(case)
    except Exception:  # pylint: disable=broad-except
        return False, None
    for failure in failures:
        if failure["signature"] == signature:
            return True, failure
    return False, None


def _ddmin(items, test, budget):
    """Removes chunks of ``items`` while ``test`` still holds (classic ddmin, budgeted)."""
    n = 2
    while len(items) >= 1 and budget[0] > 0:
        chunk = max(1, len(items) // n)
        removed_any = False
        start = 0
        while start < len(items) and budget[0] > 0:
            trial = items[:start] + items[start + chunk:]
            budget[0] -= 1
            if test(trial):
                items = trial
                removed_any = True
            else:
                start += chunk
        if not removed_any:
            if chunk == 1:
                break
            n = min(len(items), n * 2)
    return items


def shrink(case, signature, budget=160, log=print):
    """A smaller case that still fails with ``signature``."""
    case = copy.deepcopy(case)
    ok, failure = reproduces(case, signature)
    if not ok:
        log("  does not reproduce: %s" % signature)
        return None
    budget = [budget]
    if case["type"] == "battle":
        tick = failure["tick"]
        trial = copy.deepcopy(case)
        trial["ticks"] = max(1, tick + 2)
        trial["actions"] = [a for a in trial["actions"] if a[0] <= tick + 1]
        if reproduces(trial, signature)[0]:
            case = trial
        for key, value in (("fork", None), ("determinism", False)):
            if case.get(key) not in (None, False):
                trial = copy.deepcopy(case)
                trial[key] = value
                budget[0] -= 1
                if reproduces(trial, signature)[0]:
                    case = trial

        def test_actions(actions):
            trial = copy.deepcopy(case)
            trial["actions"] = actions
            return reproduces(trial, signature)[0]
        case["actions"] = _ddmin(case["actions"], test_actions, budget)
        if case.get("fork"):
            def test_fork(actions):
                trial = copy.deepcopy(case)
                trial["fork"]["actions"] = actions
                return reproduces(trial, signature)[0]
            case["fork"]["actions"] = _ddmin(case["fork"]["actions"], test_fork, budget)
            trial = copy.deepcopy(case)
            ok, failure = reproduces(trial, signature)
        ok, failure = reproduces(case, signature)
        if ok:
            trial = copy.deepcopy(case)
            trial["ticks"] = max(1, failure["tick"] + 2)
            if reproduces(trial, signature)[0]:
                case = trial
    else:
        def test_events(events):
            trial = copy.deepcopy(case)
            trial["events"] = events
            return reproduces(trial, signature)[0]
        case["events"] = _ddmin(case["events"], test_events, budget)
        for steps in (0, 10, 50):
            if steps < case.get("extra_steps", 0):
                trial = copy.deepcopy(case)
                trial["extra_steps"] = steps
                if reproduces(trial, signature)[0]:
                    case = trial
                    break
    for key, value in (("heroes", []), ("levels", [11, 11]), ("king_levels", [11, 11])):
        if case.get(key) != value:
            trial = copy.deepcopy(case)
            trial[key] = value
            if reproduces(trial, signature)[0]:
                case = trial
    ok, failure = reproduces(case, signature)
    case["expect"] = {"signature": signature, "tick": failure["tick"] if failure else None,
                      "detail": failure["detail"] if failure else None,
                      "trace": failure["trace"] if failure else None}
    return case


def _safe_name(signature):
    keep = "".join(c if c.isalnum() else "_" for c in signature)
    return keep[:90]


def _shrink_one(job):
    out, signature, case = job
    started = time.time()
    result = shrink(case, signature, log=lambda *_: None)
    path = None
    if result is not None:
        path = os.path.join(out, "repros", _safe_name(signature) + ".json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(result, stream, indent=1)
    return signature, path, round(time.time() - started, 1)


def shrink_all(args):
    summary_path = os.path.join(args.shrink, "summary.json")
    if not os.path.exists(summary_path):
        summarize(args.shrink)
    with open(summary_path, encoding="utf-8") as stream:
        summary = json.load(stream)
    wanted = set(summary["groups"])
    cases = {}
    with open(os.path.join(args.shrink, "results.jsonl"), encoding="utf-8") as stream:
        for line in stream:
            result = json.loads(line)
            for failure in result["failures"]:
                signature = failure["signature"]
                if signature in wanted and result["case"] is not None:
                    best = cases.get(signature)
                    # the shortest case is the cheapest to shrink
                    if best is None or failure["tick"] < best[0]:
                        cases[signature] = (failure["tick"], result["case"])
    os.makedirs(os.path.join(args.shrink, "repros"), exist_ok=True)
    jobs = [(args.shrink, sig, case) for sig, (_t, case) in sorted(cases.items())
            if args.only is None or args.only in sig]
    if args.jobs <= 1:
        results = map(_shrink_one, jobs)
    else:
        results = multiprocessing.Pool(args.jobs).imap_unordered(_shrink_one, jobs)
    for signature, path, seconds in results:
        print("%-70s %6.1fs %s" % (signature, seconds, path), flush=True)


def repro(path):
    with open(path, encoding="utf-8") as stream:
        case = json.load(stream)
    failures, ticks = check_case(case)
    print("ran %d ticks; %d failures" % (ticks, len(failures)))
    for failure in failures:
        print("-", failure["signature"], "tick", failure["tick"], failure["detail"])
        if failure.get("trace"):
            print(failure["trace"])
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cases", type=int, default=200)
    parser.add_argument("--first-seed", type=int, default=1)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--out", default=os.path.join(_ROOT, "runs", "fuzz"))
    parser.add_argument("--fresh", action="store_true", help="ignore existing results.jsonl")
    parser.add_argument("--shrink", default=None, help="campaign dir: shrink each signature")
    parser.add_argument("--only", default=None, help="with --shrink: signature substring")
    parser.add_argument("--repro", default=None, help="replay one case JSON")
    parser.add_argument("--summary", default=None, help="re-summarize a campaign dir")
    parser.add_argument("--strict-water", action="store_true",
                        help="also report ground units that walk or are pushed onto the "
                             "river (docs/FUZZ.md F3, kept by design)")
    args = parser.parse_args(argv)
    if args.strict_water:
        global STRICT_WATER
        STRICT_WATER = True
        # Worker processes read it at import.
        os.environ["CRSIM_FUZZ_STRICT_WATER"] = "1"
    if args.repro:
        repro(args.repro)
    elif args.shrink:
        shrink_all(args)
    elif args.summary:
        summarize(args.summary)
    else:
        campaign(args)


if __name__ == "__main__":
    main()
