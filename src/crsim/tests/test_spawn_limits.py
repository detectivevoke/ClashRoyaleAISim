# Spawner limits over a 30 s window, measured against the engine and against
# crforge's spawner.
#
# Ported source read:
#   crforge/core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java
#     spawner() at line 5777 and the constructor's spawnsLeft at line 651
#   crforge/core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java
#     liveSpawn() at line 180 and attachRiders() at line 347
# @ 1f4243c4aec474199ba83edc329b651686c350c6
#   (https://github.com/voonhous/crforge)
#
# crforge's spawner, as its source reads:
#   * spawnTimer starts at SpawnStartTime and loses 50 ms on every state visit
#     that reaches the block; the block is reached from the deploy end, not
#     while deploying (CharacterEntity's class comment: "the live spawner from
#     the deploy end"; UnitSpawnerTest pins a Witch's first wave to tick 38,
#     after a 1000 ms deploy and a 1000 ms start time);
#   * it is due while spawnsLeft > 0 for a row with SpawnLimit >= 1, and, with
#     no limit, only when SpawnInterval + SpawnPauseTime > 0;
#   * each firing spends one spawnsLeft; a row that is out of firings and sets
#     DestroyAtLimit asks the tick's cleanup to remove it, with no death slot;
#   * a firing makes 1 child when SpawnInterval != 0, otherwise the whole
#     SpawnNumber at once;
#   * riders (SpawnAttach) are not made by spawner(): attachRiders() makes them
#     when the parent enters DEPLOYING, and they are attached to the parent.
# There is no total-live-children cap anywhere: spawnsLeft limits firings, not
# bodies, and an unlimited spawner fires forever.
#
# What this file measures in this engine (the engine's own spawner block,
# battle.py `# The spawner's timer, ported from ... spawner()`). Re-measured
# 2026-11-30 after the spawner moved to crforge's rule (0550411: the timer
# starts at SpawnStartTime on the deploy-ending visit and carries the
# overshoot; 70c0402: spawner()'s due gate); every count below now equals the
# crforge model:
#   * the timer starts at SpawnStartTime on the deploy-ending visit (visit 20
#     for a 1000 ms deploy), so the first wave lands start-time after the
#     deploy end;
#   * children per wave, waves and totals over 600 ticks (30 s);
#   * the only cap is SpawnLimit, and only PhoenixEgg ships one with a spawn
#     character; no row has a total-live-children cap;
#   * Ram and GoblinGiant (interval + pause == 0) are never due, so neither
#     makes a rider here. Before the due gate, Ram made one RamRider whose body
#     was built from Ram's row (the RamRider -> Ram alias) and chained one
#     rider per tick for the whole match; with the gate the chain cannot start.
#
# Method: build the row's Unit directly with row_override (so resolve()'s
# aliases cannot hide the spawner), register it on the side-0 half at
# (9000, 10000), give it enough hit points and no movement so only the spawner
# is observed, then walk the battle one 50 ms tick at a time. Children are
# removed as soon as they are counted, except for the four rows whose bodies
# never fight (the two zero-HP token rows, GoblinGiant, which makes none, and
# the egg's one Phoenix); this keeps the 30 s runs small. Combat decides the
# live count for the rows whose children walk into the towers, so it is only
# pinned for the four kept rows. Child cards are the row's SpawnCharacter, so
# a death-spawned child of a child is counted separately ("other"). Playing the real
# card is measured separately: buildings reach the same cadence, a walking
# summoner dies and is cut off, and GoblinHut / GoblinDrill alias onto rows
# without a spawner.
#
# Measured 30 s table (engine, parent pinned), re-measured 2026-11-30:
#
#   row                    child                per-wave  waves  total  first  limit
#   ---------------------  -------------------  --------  -----  -----  -----  -----
#   Witch                  Skeleton                    4      5      20     39      0
#   DarkWitch              Bat                         2      6      12     39      0
#   GoblinHut (injected)   SpearGoblin                 3      3       9     20      0
#   GoblinDrill (injected) Goblin                      1     10      10     39      0
#   GoblinPartyHut         -                           -      0       0      -      0
#   Tombstone              Skeleton                    2      8      16     20      0
#   TombstoneHero          TombstoneHeroSkeleton       2      8      16     20      0
#   Tombstone_Skeleton     Skeleton                    2      5      10     59      0
#   Tombstone_Skeleton_SK  SkeletonWarrior             3      2       6    139      0
#   FirespiritHut          FireSpirits                 1      6       6     20      0
#   Furnace_rework         -                           -      0       0      -      0
#   BarbarianHut           Barbarian                   3      2       6     20      0
#   MegaKnight             -                           -      0       0      -      1
#   Ram                    RamRider                    1      0       0      -      0
#   RamRider               -                           -      0       0      -      0
#   GoblinGiant            SpearGoblinGiant            2      0       0      -      0
#   PhoenixEgg             PhoenixNoRespawn            1      1       1     95      1
#   SuperWitch             Skeleton                    4      6      24     39      0
#   SuperHogRider          SantaPresent                1      8       8     39      0
#   SuperMiniPekka         SuperMiniPekkaPancakes      1     10      10     39      0
#   PrinceTower_chess      Prince                      1      2       2     69      0
#   IceWizardHero          IceWizardHeroFloatingCube   1      0       0      -      0
#   IceWizardHeroFloatingCube -                       -      0       0      -      0
#
# Only PhoenixEgg enforces a cap: one firing (tick 95), one child, then
# destroyed_at_limit and removed on its next visit, tick 96. MegaKnight's
# SpawnLimit 1 is inert because it has no SpawnCharacter. Every other spawner
# has limit 0, so nothing caps total live children: SuperMiniPekka's zero-HP
# pancake tokens accumulate all 10, SuperHogRider's presents all 8.
#
# Engine versus the crforge model over 30 s: every row's total is equal (the
# previous engine, which ran the timer from the play tick, was lower on nine
# rows, higher on Tombstone_Skeleton, and fired Ram / GoblinGiant once).

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Unit
from crsim.card_data import CARDS as DECK_CARDS
from crsim.card_data_all import CARDS, resolve

TICK_MS = 50
WINDOW_TICKS = 600          # 30 s
RUNAWAY_TICKS = 120         # the deterministic part of Ram's chain
OWN_HALF = (9000, 10000)
# Where a play lands: play_card places through deploy_mask, which snaps a troop
# or building to its tile centre, so OWN_HALF's plays land on (9500, 10500).
# Played there directly (injected bodies stay on OWN_HALF).
PLAY_TILE = (9500, 10500)

# Every row that declares a spawn column, plus the two rows this audit names
# that do not: GoblinPartyHut has no spawner at all, and RamRider is the child
# that inherits Ram's spawner. Furnace_rework joined the declared rows in
# 2026-12 (real game > the 2023 catalogue): the Furnace card is the reworked
# troop, which emits one FireSpirits every 5000 ms from 1950 ms
# (ACTION.Furnace_rework_continuous_spawn, generate_card_data.py).
DECLARED_ROWS = (
    "BarbarianHut", "DarkWitch", "FirespiritHut", "Furnace_rework", "GoblinDrill", "GoblinGiant",
    "GoblinHut", "IceWizardHero", "IceWizardHeroFloatingCube", "MegaKnight",
    "PhoenixEgg", "PrinceTower_chess", "Ram", "SuperHogRider", "SuperMiniPekka",
    "SuperWitch", "Tombstone", "TombstoneHero", "Tombstone_Skeleton",
    "Tombstone_Skeleton_SK", "Witch",
)
EXTRA_ROWS = ("GoblinPartyHut", "RamRider")
ALL_ROWS = DECLARED_ROWS + EXTRA_ROWS

# row: (child, spawn_number, spawn_interval, spawn_pause_time, spawn_limit,
#       destroy_at_limit, spawn_start_time, spawn_attach, deploy_time)
# Values read from the shipped 16.635.8 rows at the commit above.
DECLARED = {
    "Witch": ("Skeleton", 4, 0, 7000, 0, False, 1000, False, 1000),
    "DarkWitch": ("Bat", 2, 0, 5000, 0, False, 1000, False, 1000),
    "GoblinHut": ("SpearGoblin", 3, 500, 10000, 0, False, 0, False, 1000),
    "GoblinDrill": ("Goblin", 1, 0, 3000, 0, False, 1000, False, 1000),
    "GoblinPartyHut": (None, 0, 0, 0, 0, False, 0, False, 1000),
    "Tombstone": ("Skeleton", 2, 500, 3500, 0, False, 0, False, 1000),
    "TombstoneHero": ("TombstoneHeroSkeleton", 2, 500, 3500, 0, False, 0, False, 1000),
    "Tombstone_Skeleton": ("Skeleton", 2, 500, 5000, 0, False, 2000, False, 1000),
    "Tombstone_Skeleton_SK": ("SkeletonWarrior", 3, 0, 15000, 0, False, 6000, False, 1000),
    "FirespiritHut": ("FireSpirits", 1, 0, 5000, 0, False, 0, False, 1000),
    "Furnace_rework": ("FireSpirits", 1, 0, 5000, 0, False, 1950, False, 1000),
    "BarbarianHut": ("Barbarian", 3, 500, 14000, 0, False, 0, False, 1000),
    "MegaKnight": (None, 1, 1, 0, 1, False, 0, False, 1000),
    "Ram": ("RamRider", 1, 0, 0, 0, False, 0, True, 1000),
    "RamRider": (None, 0, 0, 0, 0, False, 0, False, 1000),
    "GoblinGiant": ("SpearGoblinGiant", 2, 0, 0, 0, False, 0, True, 1000),
    # SpawnStartTime 4300 -> 3800 (2026-12-01): the 16.635.8 table value; the
    # client JSON's 4300 is its SpawnPauseTime (generate_card_data TABLE_SPAWN_START_ROWS).
    "PhoenixEgg": ("PhoenixNoRespawn", 1, 0, 4300, 1, True, 3800, False, 1000),
    "SuperWitch": ("Skeleton", 4, 0, 5000, 0, False, 1000, False, 1000),
    "SuperHogRider": ("SantaPresent", 1, 0, 4000, 0, False, 1000, False, 1000),
    "SuperMiniPekka": ("SuperMiniPekkaPancakes", 1, 0, 3000, 0, False, 1000, False, 1000),
    "PrinceTower_chess": ("Prince", 1, 0, 15000, 0, False, 2500, False, 1000),
    # main 70c8a2f (2026-12-01) keeps the hero form's own columns: the hero Ice
    # Wizard names its floating cube, which itself names none ('').
    "IceWizardHero": ("IceWizardHeroFloatingCube", 1, 0, 0, 0, False, 0, True, 1000),
    "IceWizardHeroFloatingCube": ("", 1, 0, 0, 0, False, 0, False, 1000),
}

# row: (total, waves, first_tick, spawns_left, destroyed_at_limit, removed)
# over WINDOW_TICKS. Re-pinned 2026-11-30 (crforge's timer and
# due gate): each total now equals CRFORGE_30S's, and each first tick is the
# deploy end (visit 20) plus SpawnStartTime (Witch 1000 -> 39,
# Tombstone_Skeleton 2000 -> 59, Tombstone_Skeleton_SK 6000 -> 139,
# PrinceTower_chess 2500 -> 69, PhoenixEgg 3800 -> 95; was 4300 -> 105 before the
# 2026-12-01 table SpawnStartTime). The old pins ran the
# timer from the play tick (Tombstone 11, Witch 141, ...). Ram and GoblinGiant
# reach the block (spawns_left 0) but are never due. The old spawn_done
# column is gone with Unit.spawn_done (the due gate covers the one-shot rows it
# marked).
ENGINE_30S = {
    "Witch": (20, 5, 39, 0, False, False, False),
    "DarkWitch": (12, 6, 39, 0, False, False, False),
    "GoblinHut": (9, 3, 20, 0, False, False, False),
    "GoblinDrill": (10, 10, 39, 0, False, False, False),
    "GoblinPartyHut": (0, 0, None, None, False, False, False),
    "Tombstone": (16, 8, 20, 0, False, False, False),
    "TombstoneHero": (16, 8, 20, 0, False, False, False),
    "Tombstone_Skeleton": (10, 5, 59, 0, False, False, False),
    "Tombstone_Skeleton_SK": (6, 2, 139, 0, False, False, False),
    "FirespiritHut": (6, 6, 20, 0, False, False, False),
    "Furnace_rework": (6, 6, 58, 0, False, False, False),
    "BarbarianHut": (6, 2, 20, 0, False, False, False),
    "MegaKnight": (0, 0, None, None, False, False, False),
    "Ram": (0, 0, None, 0, False, False, False),
    "RamRider": (0, 0, None, None, False, False, False),
    "GoblinGiant": (0, 0, None, 0, False, False, False),
    # removed True on the merge with main (2026-12-01): the egg leaves the board
    # once its one Phoenix hatches, as main pins it.
    # first hatch 95 (20 + 3800 ms - 1), as main pins it: was 105 on the branch.
    "PhoenixEgg": (1, 1, 95, 0, True, True, True),
    "SuperWitch": (24, 6, 39, 0, False, False, False),
    "SuperHogRider": (8, 8, 39, 0, False, False, False),
    "SuperMiniPekka": (10, 10, 39, 0, False, False, False),
    "PrinceTower_chess": (2, 2, 69, 0, False, False, False),
    "IceWizardHero": (0, 0, None, 0, False, False, False),  # left 0 since the cube column (70c8a2f)
    "IceWizardHeroFloatingCube": (0, 0, None, None, False, False, False),
}

# Rows whose children can be kept for the whole window without a battle:
# zero-HP zero-speed tokens, GoblinGiant (which now makes none), and the egg's
# one child. (max_live, end_live). Re-pinned: GoblinGiant (2, 0) -> (0, 0) (no
# firing), SuperHogRider (7, 7) -> (8, 8) and SuperMiniPekka (9, 9) -> (10, 10)
# (one more firing fits once the timer starts at the deploy end).
LIVE_30S = {
    "GoblinGiant": (0, 0),
    "PhoenixEgg": (1, 0),
    "SuperHogRider": (8, 8),
    "SuperMiniPekka": (10, 10),
}
KEEP_CHILDREN = set(LIVE_30S)

# row: (firings, total_children, spawns_left, destroyed_at_limit), from
# crforge_spawner() below. Counts only; see the module comment for the phase.
CRFORGE_30S = {
    "Witch": (5, 20, 0, False),
    "DarkWitch": (6, 12, 0, False),
    "GoblinHut": (9, 9, 0, False),
    "GoblinDrill": (10, 10, 0, False),
    "GoblinPartyHut": (0, 0, 0, False),
    "Tombstone": (16, 16, 0, False),
    "TombstoneHero": (16, 16, 0, False),
    "Tombstone_Skeleton": (10, 10, 0, False),
    "Tombstone_Skeleton_SK": (2, 6, 0, False),
    "FirespiritHut": (6, 6, 0, False),
    "Furnace_rework": (6, 6, 0, False),
    "BarbarianHut": (6, 6, 0, False),
    "MegaKnight": (0, 0, 1, False),
    "Ram": (0, 0, 0, False),
    "RamRider": (0, 0, 0, False),
    "GoblinGiant": (0, 0, 0, False),
    "PhoenixEgg": (1, 1, 0, True),
    "SuperWitch": (6, 24, 0, False),
    "SuperHogRider": (8, 8, 0, False),
    "SuperMiniPekka": (10, 10, 0, False),
    "PrinceTower_chess": (2, 2, 0, False),
    "IceWizardHero": (0, 0, 0, False),
    "IceWizardHeroFloatingCube": (0, 0, 0, False),
}

# Rows whose children come from crforge's attachRiders() rather than spawner()
# (SpawnAttach, not modelled): neither side's spawner fires for them.
# IceWizardHero joined with 70c8a2f: its cube is an attached rider (riders.py).
MECHANISM_ROWS = {"Ram", "GoblinGiant", "IceWizardHero"}


def _inject(battle, row):
    data = CARDS[row]
    kind = "building" if data.get("is_building") else "troop"
    unit = Unit(battle, battle._new_id(), 0, kind, OWN_HALF[0], OWN_HALF[1],
                row, row_override=row)
    battle._register(unit)
    return unit


def _pin(unit):
    """Keeps the parent alive and still so only its spawner is measured."""
    unit.hp.hit_points = unit.hp.maximum = 10 ** 9
    unit.hp.decay_step = 0
    unit.decay_step = 0
    unit.life_time = 0
    unit.movement_config = None


def _measure(row, ticks=WINDOW_TICKS):
    battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
    parent = _inject(battle, row)
    _pin(parent)
    child = CARDS[row].get("spawn_character")
    keep = row in KEEP_CHILDREN
    seen = set()
    per_tick = [0] * (ticks + 1)
    live_curve = []
    other = {}
    removed_at = None
    for tick in range(1, ticks + 1):
        battle.step()
        if removed_at is None and parent.removed:
            removed_at = tick
        fresh = []
        for unit in battle.units:
            if unit.side != 0 or unit.kind in ("king", "princess"):
                continue
            if unit.id == parent.id or unit.id in seen:
                continue
            seen.add(unit.id)
            fresh.append(unit)
            if child is not None and unit.card == child:
                per_tick[tick] += 1
            else:
                other[unit.card] = other.get(unit.card, 0) + 1
        if keep:
            live_curve.append(sum(
                1 for unit in battle.units
                if unit.side == 0 and unit.kind not in ("king", "princess")
                and unit.id != parent.id and not unit.dead
                and (child is None or unit.card == child)))
        else:
            # The spawner only reads the parent; dropping each body as soon as
            # it is counted keeps the 30 s run tiny. Max_live is not asserted
            # for these rows (combat decides it), see LIVE_30S.
            for unit in fresh:
                unit.removed = True
    bursts = [[tick, count] for tick, count in enumerate(per_tick) if count]
    number = CARDS[row].get("spawn_number") or 0
    total = sum(per_tick)
    return {
        "bursts": bursts,
        "total": total,
        "waves": total // number if number else 0,
        "max_live": max(live_curve) if live_curve else None,
        "end_live": live_curve[-1] if live_curve else None,
        "left": getattr(parent, "spawns_left", None),
        "destroyed": getattr(parent, "destroyed_at_limit", False),
        "removed": parent.removed,
        "removed_at": removed_at,
        "other": other,
        "parent": parent,
    }


_MEASURED = {}


def measured(row):
    if row not in _MEASURED:
        _MEASURED[row] = _measure(row)
    return _MEASURED[row]


def _play_and_track(card, ticks=WINDOW_TICKS):
    """Plays the card from hand and records every non-parent side-0 body."""
    battle = Battle(decks=((card,) * 8, ("Skeleton",) * 8))
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    ok = battle.play_card(0, card, PLAY_TILE[0], PLAY_TILE[1])
    seen = set()
    arrivals = []
    parent = None
    death = None
    for tick in range(1, ticks + 1):
        if battle.game_over:
            break
        battle.step()
        if parent is None:
            for unit in battle.units:
                if (unit.side == 0 and unit.card == card
                        and unit.kind not in ("king", "princess")):
                    parent = unit
                    break
        if parent is not None and death is None and parent.dead:
            death = tick
        for unit in battle.units:
            if unit.side != 0 or unit.kind in ("king", "princess"):
                continue
            if unit.id in seen or unit.card == card:
                continue
            seen.add(unit.id)
            arrivals.append((tick, unit.card))
    return ok, parent, arrivals, death, battle


_PLAYED = {}


def play_and_track(card):
    if card not in _PLAYED:
        _PLAYED[card] = _play_and_track(card)
    return _PLAYED[card]


def wave_groups(row, result):
    """Splits the measured bursts into waves of spawn_number children."""
    data = CARDS[row]
    number = data.get("spawn_number") or 0
    interval = data.get("spawn_interval") or 0
    if not number:
        return []
    bursts = result["bursts"]
    if interval:
        if any(count != 1 for _, count in bursts):
            raise AssertionError("%s made more than one child per firing" % (row,))
        return [[tick for tick, _ in bursts[i:i + number]]
                for i in range(0, len(bursts), number)]
    if any(count != number for _, count in bursts):
        raise AssertionError("%s did not make its whole wave at once" % (row,))
    return [[tick] * count for tick, count in bursts]


def crforge_spawner(row, ticks=WINDOW_TICKS):
    """CharacterEntity.spawner() over `ticks` 1-based 50 ms steps.

    The timer starts at SpawnStartTime on the deploy-ending visit (1-based step
    ceil(deploy / 50); UnitSpawnerTest: a 1000 ms deploy and a 1000 ms start
    fire on the 39th 1-based step, java's tick 38), loses 50 ms per visit and
    fires at <= 0 while due (CharacterEntity.java:5786).
    """
    data = CARDS[row]
    number = data.get("spawn_number") or 0
    interval = data.get("spawn_interval") or 0
    pause = data.get("spawn_pause_time") or 0
    limit = data.get("spawn_limit") or 0
    child = data.get("spawn_character")
    deploy_ticks = -(-(data.get("deploy_time") or 0) // TICK_MS)
    timer = data.get("spawn_start_time") or 0
    left = limit
    made = 0
    firings = 0
    total = 0
    for step in range(1, ticks + 1):
        if step < deploy_ticks:
            continue
        due = (interval + pause >= 1) if left > 0 else (
            limit <= 0 and interval + pause > 0)
        if child is None or not due:
            continue
        timer -= TICK_MS
        if timer > 0:
            continue
        count = 1 if interval else number
        total += count
        firings += 1
        if limit >= 1:
            left -= 1
        made += count
        if made < number:
            nxt = interval
        else:
            made = 0
            nxt = pause
        timer = timer + nxt if timer + nxt > 1 else 1
    destroyed = bool(limit >= 1 and left <= 0 and data.get("destroy_at_limit")
                     and firings)
    return firings, total, left, destroyed


class DeclaredColumnsTest(unittest.TestCase):
    """The shipped rows' spawner columns are the ones this audit measured."""

    def test_the_spawner_row_set_is_exactly_this_audit(self):
        declared = {name for name, row in CARDS.items()
                    if row.get("spawn_character") or row.get("spawn_number")
                    or row.get("spawn_interval") or row.get("spawn_pause_time")
                    or row.get("spawn_limit")}
        self.assertEqual(declared, set(DECLARED_ROWS))
        for row in EXTRA_ROWS:
            self.assertIn(row, CARDS)
            self.assertFalse(CARDS[row].get("spawn_character"), row)
            self.assertFalse(CARDS[row].get("spawn_number"), row)

    def test_every_column_matches_the_pinned_row(self):
        for row in ALL_ROWS:
            with self.subTest(row=row):
                data = CARDS[row]
                measured_columns = (
                    data.get("spawn_character"),
                    data.get("spawn_number") or 0,
                    data.get("spawn_interval") or 0,
                    data.get("spawn_pause_time") or 0,
                    data.get("spawn_limit") or 0,
                    bool(data.get("destroy_at_limit")),
                    data.get("spawn_start_time") or 0,
                    bool(data.get("spawn_attach")),
                    data.get("deploy_time") or 0,
                )
                self.assertEqual(measured_columns, DECLARED[row])

    def test_only_the_two_limited_rows_and_the_phoenix_egg_cap(self):
        limited = {name for name in DECLARED_ROWS
                   if (CARDS[name].get("spawn_limit") or 0) >= 1}
        self.assertEqual(limited, {"MegaKnight", "PhoenixEgg"})
        self.assertEqual({name for name in ALL_ROWS
                          if CARDS[name].get("destroy_at_limit")},
                         {"PhoenixEgg"})
        self.assertEqual(CARDS["PhoenixEgg"]["spawn_limit"], 1)
        self.assertEqual(CARDS["MegaKnight"]["spawn_limit"], 1)
        # MegaKnight's limit cannot ever spend: there is no character and the
        # interval is 1 ms, so the engine never enters the spawner block for it.
        self.assertIsNone(CARDS["MegaKnight"].get("spawn_character"))
        self.assertEqual(CARDS["MegaKnight"]["spawn_interval"], 1)


class EngineCadenceTest(unittest.TestCase):
    """What the engine makes over 30 s for every spawner row."""

    def test_children_per_wave_and_wave_count(self):
        for row in DECLARED_ROWS:
            with self.subTest(row=row):
                result = measured(row)
                pinned = ENGINE_30S[row]
                number = CARDS[row].get("spawn_number") or 0
                groups = wave_groups(row, result)
                if (row in MECHANISM_ROWS or not CARDS[row].get("spawn_character")
                        or row == "IceWizardHero"):
                    # IceWizardHero names its floating cube (main 70c8a2f), an
                    # attached hero form the spawner path never makes.
                    # Never due, or nothing to make (MegaKnight and the two
                    # IceWizardHero rows carry a SpawnNumber but no character):
                    # no wave at all.
                    self.assertEqual(groups, [], row)
                    self.assertEqual(result["total"], 0, row)
                elif number:
                    self.assertTrue(groups, row)
                    complete = [group for group in groups if len(group) == number]
                    self.assertEqual(len(complete), pinned[1], row)
                    self.assertEqual(result["total"], pinned[0], row)
                    self.assertEqual(result["waves"], pinned[1], row)
                else:
                    self.assertEqual(groups, [], row)
                    self.assertEqual(result["total"], 0, row)

    def test_first_arrival_limit_and_removal(self):
        for row in DECLARED_ROWS:
            pinned = ENGINE_30S[row]
            if pinned is None:
                continue
            with self.subTest(row=row):
                result = measured(row)
                self.assertEqual(result["bursts"][0][0] if result["bursts"] else None,
                                 pinned[2], row)
                self.assertEqual(result["left"], pinned[3], row)
                self.assertEqual(result["destroyed"], pinned[4], row)
                self.assertEqual(result["removed"], pinned[5], row)

    def test_the_timer_starts_at_the_deploy_end(self):
        # Was "starts at the play tick and runs while deploying" (Tombstone 11,
        # BarbarianHut 11, Witch 141). crforge's spawner block is reached from
        # the deploy-ending visit (20 for a 1000 ms deploy), where the timer
        # starts at SpawnStartTime: 0 fires on visit 20 itself.
        self.assertEqual(CARDS["Tombstone"]["deploy_time"], 1000)
        self.assertEqual(measured("Tombstone")["bursts"][0][0], 20)
        self.assertEqual(measured("BarbarianHut")["bursts"][0][0], 20)
        self.assertEqual(measured("Witch")["bursts"][0][0], 39)

    def test_spawn_start_time_is_read(self):
        # Was "is not read". Each row's first wave is SpawnStartTime after the
        # deploy-ending visit 20: visit 20 + start / 50 - 1.
        for row, start, first in (("Witch", 1000, 39),
                                  ("Tombstone_Skeleton", 2000, 59),
                                  ("Tombstone_Skeleton_SK", 6000, 139),
                                  ("PrinceTower_chess", 2500, 69)):
            with self.subTest(row=row):
                self.assertEqual(CARDS[row]["spawn_start_time"], start)
                self.assertEqual(first, 20 + start // TICK_MS - 1)
                self.assertEqual(measured(row)["bursts"][0][0], first)

    def test_a_row_fires_when_it_has_a_character_and_a_period(self):
        # spawner()'s due gate: an unlimited row needs interval + pause > 0, so
        # Ram and GoblinGiant (both 0) never fire although they name a child.
        for row in ALL_ROWS:
            data = CARDS[row]
            period = (data.get("spawn_interval") or 0) + (data.get("spawn_pause_time") or 0)
            with self.subTest(row=row):
                self.assertEqual(bool(measured(row)["bursts"]),
                                 bool(data.get("spawn_character")) and period > 0, row)


class TotalLiveCapTest(unittest.TestCase):
    """SpawnLimit caps firings; nothing caps live children."""

    def test_only_the_phoenix_egg_enforces_its_cap(self):
        result = measured("PhoenixEgg")
        self.assertEqual(result["total"], 1)       # limit 1 * number 1
        self.assertEqual(result["left"], 0)
        self.assertTrue(result["destroyed"])
        self.assertTrue(result["removed"])
        # Was 87 / [[87, 1]] (timer from the play tick), then 106 / [[105, 1]]
        # with the client's 4300 ms. The egg hatches the table's 3800 ms after
        # its deploy-ending visit 20 (95) and leaves on its next visit (96), when
        # spawner() finds no firing left and DestroyAtLimit.
        self.assertEqual(result["removed_at"], 96)
        self.assertEqual(result["bursts"], [[95, 1]])
        self.assertEqual(LIVE_30S["PhoenixEgg"], (1, 0))

    def test_every_unlimited_spawner_has_no_limit_to_spend(self):
        for row in DECLARED_ROWS:
            limit = CARDS[row].get("spawn_limit") or 0
            if limit >= 1:
                continue
            # A row with no SpawnCharacter never enters the engine's spawner
            # block, so it keeps no spawns_left at all (IceWizardHero, ...).
            if not CARDS[row].get("spawn_character"):
                self.assertIsNone(measured(row)["left"], row)
                continue
            with self.subTest(row=row):
                self.assertEqual(limit, 0, row)
                result = measured(row)
                self.assertEqual(result["left"], 0, row)
                self.assertFalse(result["destroyed"], row)

    def test_zero_hp_tokens_accumulate_without_a_live_cap(self):
        # SantaPresent and SuperMiniPekkaPancakes have no hit points and no
        # speed; every firing leaves one more body in battle.units.
        for row, (max_live, end_live) in LIVE_30S.items():
            if row in ("GoblinGiant", "PhoenixEgg"):
                continue
            with self.subTest(row=row):
                child = CARDS[row]["spawn_character"]
                self.assertEqual(CARDS[child]["hitpoints"], 0)
                self.assertEqual(CARDS[child]["speed"], 0)
                result = measured(row)
                self.assertEqual(result["total"], max_live)
                self.assertEqual((result["max_live"], result["end_live"]),
                                 (max_live, end_live))

    def test_the_kept_rows_live_curves_are_pinned(self):
        for row, (max_live, end_live) in LIVE_30S.items():
            with self.subTest(row=row):
                result = measured(row)
                self.assertEqual((result["max_live"], result["end_live"]),
                                 (max_live, end_live))

    def test_no_row_declares_a_live_children_cap_column(self):
        # The data has no such column: SpawnLimit is the only cap, and it is
        # spent by firings, so a live count can only be bounded by combat.
        for row in ALL_ROWS:
            with self.subTest(row=row):
                self.assertNotIn("spawn_max_live", CARDS[row])
                self.assertNotIn("spawn_live_limit", CARDS[row])


class CrforgeLimitTest(unittest.TestCase):
    """CharacterEntity.spawner()'s spawnsLeft arithmetic, modelled."""

    def test_the_model_matches_the_pinned_counts(self):
        for row in ALL_ROWS:
            with self.subTest(row=row):
                self.assertEqual(crforge_spawner(row), CRFORGE_30S[row])

    def test_a_limited_row_spends_one_firing_each_time(self):
        for row in ALL_ROWS:
            limit = CARDS[row].get("spawn_limit") or 0
            if limit < 1:
                continue
            with self.subTest(row=row):
                firings, _, left, _ = CRFORGE_30S[row]
                self.assertEqual(left, limit - firings, row)
                self.assertLessEqual(firings, limit, row)

    def test_phoenix_egg_leaves_at_its_limit(self):
        firings, total, left, destroyed = CRFORGE_30S["PhoenixEgg"]
        self.assertEqual((firings, total, left), (1, 1, 0))
        self.assertTrue(destroyed)

    def test_mega_knights_limit_is_unspent(self):
        # due is true for a limited row, but spawnCharacter() is null, so the
        # block returns before firing and spawnsLeft stays at 1.
        firings, total, left, destroyed = CRFORGE_30S["MegaKnight"]
        self.assertEqual((firings, total, left, destroyed), (0, 0, 1, False))

    def test_an_unlimited_row_is_never_destroyed_at_a_limit(self):
        for row in ALL_ROWS:
            limit = CARDS[row].get("spawn_limit") or 0
            if limit:
                continue
            with self.subTest(row=row):
                self.assertFalse(CRFORGE_30S[row][3], row)

    def test_zero_period_rows_are_not_due_in_crforge(self):
        # Ram and GoblinGiant carry SpawnCharacter but interval+pause == 0, so
        # spawner()'s `due` is false: their children are riders from
        # CharacterSpawns.attachRiders(), not spawner firings.
        for row in ("Ram", "GoblinGiant"):
            with self.subTest(row=row):
                data = CARDS[row]
                self.assertEqual(data["spawn_attach"], True)
                self.assertEqual((data["spawn_interval"], data["spawn_pause_time"]),
                                 (0, 0))
                self.assertEqual(CRFORGE_30S[row][0], 0)
                self.assertEqual(CRFORGE_30S[row][1], 0)


class EngineVersusCrforgeTest(unittest.TestCase):
    """Count disagreements over the same 30 s window."""

    def _relation(self, row):
        engine = ENGINE_30S[row][0]
        crforge = CRFORGE_30S[row][1]
        if engine == crforge:
            return "equal"
        return "engine_lower" if engine < crforge else "engine_higher"

    def test_every_row_agrees_with_the_model(self):
        # Was three disagreement sets (nine rows engine_lower, Tombstone_Skeleton
        # engine_higher, Ram / GoblinGiant mechanism-only): the engine ran the
        # timer from the play tick and had no due gate. Both are crforge's now.
        for row in ALL_ROWS:
            with self.subTest(row=row):
                self.assertEqual(self._relation(row), "equal", row)
                self.assertEqual(measured(row)["total"], ENGINE_30S[row][0], row)

    def test_the_start_time_and_the_deploy_end_set_the_count(self):
        # Witch: 39, then every 7000 ms (140 ticks): 39, 179, 319, 459, 599,
        # five waves of four in the 600-tick window.
        self.assertEqual(ENGINE_30S["Witch"][0], 20)
        self.assertEqual(CRFORGE_30S["Witch"][1], 20)
        self.assertEqual([tick for tick, _ in measured("Witch")["bursts"]],
                         [39, 179, 319, 459, 599])
        # Tombstone_Skeleton waits its 2000 ms start (59): five waves, not six.
        self.assertEqual(ENGINE_30S["Tombstone_Skeleton"][0], 10)
        self.assertEqual(CRFORGE_30S["Tombstone_Skeleton"][1], 10)

    def test_goblin_giant_makes_no_riders_in_either(self):
        # Was: the engine's spawner made two walking SpearGoblinGiant on tick 2
        # (and their death SpearGoblins). crforge's spawner is never due for it;
        # its riders are SpawnAttach children of the card play (not modelled).
        self.assertEqual(CRFORGE_30S["GoblinGiant"][0], 0)
        result = measured("GoblinGiant")
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["bursts"], [])
        self.assertEqual(result["other"], {})


class PlayedCardTest(unittest.TestCase):
    """The real play path: aliases, buildings and a walking summoner's death."""

    def test_goblin_hut_and_goblin_drill_alias_their_spawners_away(self):
        for card, row in (("GoblinHut", "GoblinHut_Rework"),
                          ("GoblinDrill", "GoblinDrillDig")):
            with self.subTest(card=card):
                ok, parent, arrivals, _, _ = play_and_track(card)
                self.assertTrue(ok)
                self.assertEqual(parent.row, row)
                if card == "GoblinDrill":
                    # Re-pinned (was []): the dig now tunnels and morphs into the
                    # GoblinDrill building, whose spawner releases a Goblin every
                    # 3 s (60 ticks) and 2 more as its 10 s life ends.
                    # (64.. after the merge with main@5e1e69c: the tunnel surfaces 6 ticks
                    # sooner there; the 60-tick cadence and the 3-tick death gap hold.)
                    self.assertEqual(arrivals, [(64, "Goblin"), (124, "Goblin"),
                                                (184, "Goblin"), (244, "Goblin"),
                                                (247, "Goblin"), (247, "Goblin")])
                else:
                    # No enemy within its 6 tiles: the reworked hut sleeps.
                    self.assertEqual(arrivals, [])
                # The card's own row still declares the summons the alias drops.
                self.assertEqual(CARDS[card]["spawn_number"], 3 if card == "GoblinHut" else 1)
                self.assertEqual(CARDS[card]["spawn_pause_time"],
                                 10000 if card == "GoblinHut" else 3000)

    def test_party_hut_is_playable_with_no_spawner_and_furnace_is_the_reworked_troop(self):
        ok, _, arrivals, _, _ = play_and_track("GoblinPartyHut")
        self.assertTrue(ok)
        # Re-pinned 2026-12-01: the hut now lasts the real 20 s (was 30 s), so its
        # death spawn (3 Spear Goblins, DeathSpawnCount) lands inside the tracked
        # window; it still spawns nothing while it stands.
        self.assertEqual(arrivals, [(421, "SpearGoblin")] * 3)
        self.assertFalse(CARDS["GoblinPartyHut"].get("spawn_character"))
        self.assertEqual(measured("GoblinPartyHut")["total"], 0)
        # Since 2026-12 the Furnace card resolves to the reworked troop row,
        # which carries the shipped FireSpirits spawner (six in 30 s).
        from crsim.card_data_all import resolve
        self.assertEqual(resolve("Furnace"), "Furnace_rework")
        ok, _, arrivals, _, _ = play_and_track("Furnace")
        self.assertTrue(ok)
        self.assertEqual(measured("Furnace_rework")["total"], 6)

    def test_mega_knight_and_phoenix_are_plain_cards(self):
        # Neither row is a spawner. The Phoenix's death fireball now leaves its egg
        # (special_attacks.py, 2026-12-01): the played Phoenix dies in this window and
        # its egg arrives at tick 303; before, nothing arrived.
        for card, expected in (("MegaKnight", []), ("Phoenix", [(303, "PhoenixEgg")])):
            with self.subTest(card=card):
                ok, _, arrivals, _, _ = play_and_track(card)
                self.assertTrue(ok)
                self.assertEqual(arrivals, expected)
                self.assertIsNone(CARDS[card].get("spawn_character"))
        # The egg is a separate, unplayable row; injected, it hatches once.
        ok, _, arrivals, _, _ = play_and_track("PhoenixEgg")
        self.assertFalse(ok)
        self.assertEqual(arrivals, [])

    def test_buildings_reach_the_pinned_30s_cadence(self):
        for card, total in (("Tombstone", 16), ("BarbarianHut", 6)):
            with self.subTest(card=card):
                ok, parent, arrivals, _, _ = play_and_track(card)
                self.assertTrue(ok)
                self.assertIsNotNone(parent)
                self.assertEqual(len(arrivals), total)

    def test_a_walking_summoner_is_cut_off_when_it_dies(self):
        # Re-pinned to crforge's timer (was 141/281, 101/201/301 and
        # 101..501, from the play tick). Witch dies on tick 288; only the 39
        # and 179 waves are made, 8 of the 30 s window's 20.
        # Deaths re-pinned 2026-12-01 (deploy mask): the plays now land on the
        # tile centre PLAY_TILE, 500 right and 500 up from the old raw
        # (9000, 10000) point, so the walkers start from a different tile:
        # Witch 301 -> 288, DarkWitch 328 -> 306.  The waves are unchanged.
        # Combined (2026-12-01): on the merged engine (main's P1
        # keep-target-with-pending-damage + stun gate, with the deploy mask)
        # DarkWitch dies on 322 (306 was measured on the deploy branch's
        # pre-P1 engine; main alone at the raw point measured 328).  Witch
        # 288 and every wave are unchanged.  Measured at merge 5bef21d and
        # unchanged after battle-realmech.
        # Witch 288 -> 287 with the push pass for ATTACKING/STANDING units
        # (crforge runs the movement visit in every state; the recordings show
        # attacking bodies displaced on 15-50% of their attacking ticks, the
        # old engine on 0%): the attacking Witch is shoved by its own
        # Skeletons and dies a tick sooner.  The waves are unchanged.
        # Re-pinned 2026-12-02 (replay-reds): a whole-wave spawner stands its
        # wave on its own SpawnRadius ring (CharacterSpawns.liveSpawn reads
        # data.spawnRadius(); Witch 2000, DarkWitch 1500 turned by her
        # SpawnAngleShift plus facing) where the port used 500 for every row,
        # so the escort no longer crowds her: Witch dies 287 -> 300, DarkWitch
        # 322 -> 324. The waves are unchanged.
        ok, _, arrivals, death, _ = play_and_track("Witch")
        self.assertTrue(ok)
        self.assertEqual(death, 300)
        self.assertEqual([tick for tick, _ in arrivals if tick < death],
                         [39] * 4 + [179] * 4)
        self.assertLessEqual(len(arrivals), ENGINE_30S["Witch"][0])
        # DarkWitch dies on 324: the 39, 139 and 239 waves, no more.
        ok, _, arrivals, death, _ = play_and_track("DarkWitch")
        self.assertTrue(ok)
        self.assertEqual(death, 324)
        self.assertEqual([tick for tick, _ in arrivals if tick < death],
                         [39] * 2 + [139] * 2 + [239] * 2)
        self.assertLessEqual(len(arrivals), ENGINE_30S["DarkWitch"][0])
        # FirespiritHut plays the reworked Furnace_rework troop since the
        # 2026-12-01 merge of the shipped-table data (real game since the
        # rework): it no longer decays (was death on 582 after six waves from
        # tick 20); its waves are every 5 s from tick 58. Re-measured 2026-12-02
        # on the merge with main 3efb6af: the walking troop now reaches the
        # enemy tower and dies on 278 (was alive through the window), so the
        # 58, 158 and 258 waves are made and no more.
        # 278 -> 274 (2026-12-02, data-shipped merged with main's replay-reds):
        # main's liveSpawn places each wave on the row's own SpawnRadius ring, so
        # the Fire Spirits no longer crowd the walking Furnace and it reaches the
        # tower 4 ticks sooner. The waves are unchanged.
        ok, _, arrivals, death, _ = play_and_track("FirespiritHut")
        self.assertTrue(ok)
        self.assertEqual(death, 274)
        self.assertEqual([tick for tick, _ in arrivals], [58, 158, 258])
        self.assertEqual(ENGINE_30S["FirespiritHut"][0], 6)


class RamRunawayTest(unittest.TestCase):
    """The RamRider self-spawn chain can no longer start.

    Before the due gate (70c0402) Ram's spawner made one RamRider; the rider's
    body was built from Ram's row (resolve("RamRider") == "Ram"), inherited
    Ram's one-shot spawner and made one successor per tick until the match
    ended. crforge's spawner() is never due for a row with interval + pause 0,
    so Ram makes no rider through the spawner at all, and the alias has
    nothing to chain.
    """

    def _chain(self, ticks=RUNAWAY_TICKS):
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        parent = _inject(battle, "Ram")
        _pin(parent)
        seen = set()
        arrivals = []
        for tick in range(1, ticks + 1):
            battle.step()
            for unit in battle.units:
                if (unit.side == 0 and unit.card == "RamRider"
                        and unit.id not in seen):
                    seen.add(unit.id)
                    arrivals.append(tick)
        return battle, parent, arrivals

    def test_ram_makes_no_rider(self):
        # Was: riders on every tick 2..120 (the runaway chain).
        battle, parent, arrivals = self._chain()
        self.assertEqual(arrivals, [])
        self.assertEqual([u for u in battle.units
                          if u.side == 0 and u.card == "RamRider"], [])
        self.assertEqual((parent.spawn_interval, parent.spawn_pause), (0, 0))
        self.assertEqual(parent.spawns_left, 0)
        self.assertEqual(parent.spawn_elapsed, 0)   # never due, never stepped
        self.assertEqual(battle.tick, RUNAWAY_TICKS)

    def test_the_alias_that_fed_the_chain_is_still_there(self):
        self.assertEqual(resolve("RamRider"), "Ram")
        # "RamRider" is not a playable deck card, so a RamRider body would still
        # be built from ALL_CARDS[resolve("RamRider")] == Ram; nothing makes one
        # now. crforge makes the rider as an attached SpawnAttach child of the
        # card play (attachRiders), which this engine does not model.
        self.assertNotIn("RamRider", DECK_CARDS)
        self.assertIsNone(CARDS["RamRider"].get("spawn_character"))
        self.assertEqual(CARDS["Ram"]["spawn_character"], "RamRider")
        self.assertEqual(CARDS["Ram"].get("spawn_limit") or 0, 0)
        self.assertEqual(CARDS["Ram"]["spawn_attach"], True)


if __name__ == "__main__":
    unittest.main()
