# Placement legality, measured rather than assumed.
#
# Every point below is played by a troop (Knight), a building card (Tombstone),
# a spell (Fireball) and the two cards whose Character row tunnels (Miner,
# GoblinDrill).  A fresh battle has the card forced into hand slot 0 and enough
# elixir, so `can_play` is true everywhere and every refusal is a placement
# refusal.  The matrix records three answers per point:
#
#   can_place  Battle.can_place_troop(side, x, y, card), crforge's rule
#              (deploy_mask.legal)
#   play       Battle.play_card, the paying/cycling/queueing path
#   inject     Bridge.inject, the vision path (in-arena only; the bridge
#              deliberately injects what the camera saw, not what a player could
#              afford or where a player could drop it)
#
# The rule measured here: `play` is exactly `can_place` with the card (`can_play`
# never looks at the point), and an accepted play lands on the point the deploy
# mask finds (LANDING), not on the raw point.  `inject` accepts every point
# inside the arena regardless of water, towers, the river or the half.  A refused
# `play_card` changes nothing at all: no elixir is charged, no hand slot cycles,
# no unit id is spent and no spawn or spell is queued.
#
# crforge reference, commit 1f4243c4aec474199ba83edc329b651686c350c6
# (core/src/main/java/org/crforge/core/battle/deploy/), ported in
# src/crsim/deploy_mask.py and wired into play_card:
#
#   * DeployMask.java builds a 1000-unit flag grid, closes the card's row
#     limits, writes a no-deploy box per enemy tower and a footprint box per
#     building, and optionally closes a whole row.
#   * CardPlacement.java runs MapCheck on the raw point, then PlacementSearch,
#     then reads the column interval from the same mask with onBuildings off.
#   * PlacementSearch.java moves a refused-by-mask drop to the nearest legal
#     tile (rings 0..30), clamps the requested point into the arena and snaps it
#     to a tile centre; a spell with no unit is accepted by MapCheck and snapped
#     but not searched.
#   * MapCheck.java refuses the four out-of-map bounds and water/not-placeable
#     cells (the arena corners and the king towers' cells are not placeable).
#   * CardPlacement.java:180 reads the first row's SpawnPathfindSpeed and hands
#     such a unit to its tunnel; CardRecords.java:149 reads
#     CanDeployOnEnemySide, and BattleRecordsTest.java pins it true for Miner.
#
# The five inconsistencies this file used to pin as defects, re-pinned now that
# play_card places through deploy_mask (the legacy card-blind
# `can_place_troop(side, x, y)` keeps the old raw-point rule and is pinned by
# ExhaustiveGridTest only):
#
#   1. Relocation vs refusal: fixed.  A drop the mask closes is moved to the
#      nearest legal tile (a Knight at enemy-mid lands on (8500, 14500)); only
#      MapCheck or an empty search refuses.  The refusals fell from 20 to 13
#      per ground card.
#   2. The half from the enemy towers' boxes: fixed.  A fallen enemy princess
#      opens its pocket (FallenTowerPocketTest).
#   3. Footprint rectangles, not circles: fixed for play_card.  A body dropped
#      on a building lands off its footprint box (BuildingFootprintTest,
#      TowerFootprintTest); the legacy rule's circle is still pinned there.
#   4. Miner and GoblinDrill on the enemy side: fixed.  They land on the enemy
#      tile itself (MinerTest, GoblinDrillTest).  This was 4 of the 18
#      real-ladder refusals recorded in the development notes; all 18 now apply.
#   5. A spell's raw point: fixed.  A spell lands on the tile centre of its
#      clamped point, so (-500, 9000) is queued at (500, 9500) (SpellTest).
#   6. Exact edge coordinates are snapped: a Knight at x = 0 lands on
#      (499, 10500) (tile centre 500, then the symmetrical -1 on the left
#      half); a tunnelling Miner takes no symmetrical snap and lands on 500.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import deploy_mask as D
from crsim.tests.hand_support import force_card
from crsim.battle import Battle, HEIGHT, WIDTH
from crsim.bridge import Bridge
from crsim.card_data_all import resolve as resolve_card_row

CELL = 500
ARENA_WIDTH = WIDTH * CELL
ARENA_HEIGHT = HEIGHT * CELL

# (label, x, y) in game units.  The labels are the cases the matrix pins.
CASES = (
    ("corner-tl", 250, 250),
    ("corner-tr", 17750, 250),
    ("corner-bl", 250, 31750),
    ("corner-br", 17750, 31750),
    ("edge-top", 9000, 250),
    ("edge-bottom", 9000, 31750),
    ("edge-left", 250, 10000),
    ("edge-right", 17750, 10000),
    ("water-mid", 9000, 16000),
    ("water-left", 2000, 16000),
    ("enemy-mid", 9000, 24000),
    ("enemy-left-tower", 3500, 25500),
    ("enemy-right-tower", 14500, 25500),
    ("enemy-king", 9000, 29000),
    ("own-mid", 9000, 10000),
    ("own-left-tower", 3500, 6500),
    ("own-right-tower", 14500, 6500),
    ("own-king", 9000, 3000),
    ("outside-left", -500, 9000),
    ("outside-right", 18500, 10000),
    ("outside-top", 9000, -500),
    ("outside-bottom", 9000, 33000),
    ("negative-both", -1, -1),
    ("x0", 0, 10000),
    ("x17999", 17999, 10000),
    ("y0", 9000, 0),
    ("y31999", 9000, 31999),
)

# (can_place, play, inject), aligned with CASES.  All four non-spell rows share
# the acceptance; they differ only in where they land (LANDING).  Re-pinned when
# play_card was wired to deploy_mask: edge-bottom, the four tower points,
# enemy-mid and y31999 went from refused to accepted-and-moved (finding 1).
GROUND = (
    (False, False, True),    # corner-tl        MapCheck 0x13
    (False, False, True),    # corner-tr        MapCheck 0x13
    (False, False, True),    # corner-bl        MapCheck 0x13
    (False, False, True),    # corner-br        MapCheck 0x13
    (True, True, True),      # edge-top
    (True, True, True),      # edge-bottom
    (True, True, True),      # edge-left
    (True, True, True),      # edge-right
    (False, False, True),    # water-mid        MapCheck 0x13
    (False, False, True),    # water-left       MapCheck 0x13
    (True, True, True),      # enemy-mid
    (True, True, True),      # enemy-left-tower
    (True, True, True),      # enemy-right-tower
    (False, False, True),    # enemy-king       MapCheck 0x13
    (True, True, True),      # own-mid
    (True, True, True),      # own-left-tower
    (True, True, True),      # own-right-tower
    (False, False, True),    # own-king         MapCheck 0x13
    (False, False, False),   # outside-left     MapCheck 0x0f
    (False, False, False),   # outside-right    MapCheck 0x11
    (False, False, False),   # outside-top      MapCheck 0x10
    (False, False, False),   # outside-bottom   MapCheck 0x12
    (False, False, False),   # negative-both    MapCheck 0x13
    (True, True, True),      # x0
    (True, True, True),      # x17999
    (True, True, True),      # y0
    (True, True, True),      # y31999
)

# A spell skips MapCheck and lands on the tile centre of its clamped point.
# Re-pinned (fuzz F6, docs/FUZZ.md): a spell whose raw point is off the arena was
# accepted and clamped in (crforge); play_card now refuses it, as the real client
# cannot aim there and inject already refused it. can_place (deploy_mask, the
# crforge rule) still answers True.
SPELL = (
    (True, True, True),      # corner-tl
    (True, True, True),      # corner-tr
    (True, True, True),      # corner-bl
    (True, True, True),      # corner-br
    (True, True, True),      # edge-top
    (True, True, True),      # edge-bottom
    (True, True, True),      # edge-left
    (True, True, True),      # edge-right
    (True, True, True),      # water-mid
    (True, True, True),      # water-left
    (True, True, True),      # enemy-mid
    (True, True, True),      # enemy-left-tower
    (True, True, True),      # enemy-right-tower
    (True, True, True),      # enemy-king
    (True, True, True),      # own-mid
    (True, True, True),      # own-left-tower
    (True, True, True),      # own-right-tower
    (True, True, True),      # own-king
    (True, False, False),    # outside-left
    (True, False, False),    # outside-right
    (True, False, False),    # outside-top
    (True, False, False),    # outside-bottom
    (True, False, False),    # negative-both
    (True, True, True),      # x0
    (True, True, True),      # x17999
    (True, True, True),      # y0
    (True, True, True),      # y31999
)

EXPECTED = {
    "Knight": GROUND,
    "Tombstone": GROUND,
    "Miner": GROUND,
    "GoblinDrill": GROUND,
    "Fireball": SPELL,
}

# Where each accepted play lands (the queued spawn or spell point), aligned with
# CASES; None for a refusal.  Measured with deploy_mask wired into play_card.
# The Knight takes the symmetrical snap (-1 x on the left half); the Tombstone
# is searched with its 3x3 footprint; the tunnelling Miner and GoblinDrill may
# take the enemy side and take no snap.
_TUNNEL_LANDING = (
    None, None, None, None,
    (9500, 500), (9500, 31500), (500, 10500), (17500, 10500),
    None, None,
    (9500, 24500), (3500, 23500), (14500, 23500), None,
    (9500, 10500), (3500, 4500), (14500, 4500), None,
    None, None, None, None, None,
    (500, 10500), (17500, 10500), (9500, 500), (9500, 31500),
)
LANDING = {
    "Knight": (
        None, None, None, None,
        (9500, 500), (8500, 14500), (499, 10500), (17500, 10500),
        None, None,
        (8500, 14500), (3499, 14500), (14500, 14500), None,
        (9500, 10500), (3499, 4500), (14500, 4500), None,
        None, None, None, None, None,
        (499, 10500), (17500, 10500), (9500, 500), (8500, 14500),
    ),
    "Tombstone": (
        None, None, None, None,
        (12500, 2500), (8500, 13500), (1500, 9500), (16500, 9500),
        None, None,
        (8500, 13500), (3500, 13500), (14500, 13500), None,
        (9500, 10500), (3500, 3500), (14500, 3500), None,
        None, None, None, None, None,
        (1500, 9500), (16500, 9500), (12500, 2500), (8500, 13500),
    ),
    "Miner": _TUNNEL_LANDING,
    "GoblinDrill": _TUNNEL_LANDING,
    "Fireball": (
        (500, 500), (17500, 500), (500, 31500), (17500, 31500),
        (9500, 500), (9500, 31500), (500, 10500), (17500, 10500),
        (9500, 16500), (2500, 16500),
        (9500, 24500), (3500, 25500), (14500, 25500), (9500, 29500),
        (9500, 10500), (3500, 6500), (14500, 6500), (9500, 3500),
        None, None, None, None, None,    # off the arena: refused (fuzz F6)
        (500, 10500), (17500, 10500), (9500, 500), (9500, 31500),
    ),
}

# The six towers the geometry reference below uses, as (x, y, collision radius).
TOWERS = (
    (3500, 6500, 1000), (14500, 6500, 1000), (9000, 3000, 1400),
    (3500, 25500, 1000), (14500, 25500, 1000), (9000, 29000, 1400),
)


def fresh(card, side=0, extra=()):
    """A battle with `card` in hand slot 0, enough elixir, and `extra` behind it."""
    deck = (card,) + tuple(extra)
    deck = (deck * 8)[:8]
    opponent = ("Knight",) * 8
    decks = (deck, opponent) if side == 0 else (opponent, deck)
    battle = Battle(decks=decks, levels=(11, 11))
    battle.sides[side].elixir = 100000
    force_card(battle, side, card, 0)
    return battle


def snapshot(battle, side=0):
    """Everything a refused play or injection must leave untouched."""
    return (
        battle.tick,
        battle.time_ms,
        battle.next_id,
        battle.sides[side].elixir,
        tuple(battle.sides[side].hand.slots),
        tuple(battle.sides[side].hand.queue),
        tuple(battle.pending_spawns),
        tuple(battle.pending_spells),
        tuple(battle.plays),
        tuple((u.id, u.card, u.row, u.entity.x, u.entity.y, u.entity.state,
               u.dead, u.hp.hit_points) for u in battle.units),
    )


def bridge_snapshot(bridge):
    return (snapshot(bridge.battle), len(bridge._log), len(bridge.events))


def inject_accepts(team, card, x, y):
    """True when Bridge.inject accepts the point; an out-of-arena point raises."""
    bridge = Bridge()
    try:
        bridge.inject(team, card, x, y)
    except ValueError:
        return False
    return True


def landed(battle):
    """The point the first queued spawn or spell of a play landed on."""
    queued = battle.pending_spells or battle.pending_spawns
    return tuple(queued[0][3:5]) if queued else None


def mask_interval(battle, side, x):
    """The column interval play_card clamps with (deploy_mask, onBuildings off)."""
    grid = D.mask(battle.tile_map, D.card_rules("Knight"), side,
                  D.board_from_battle(battle).entities,
                  on_buildings=False, start_y=0, end_y=0)
    return D.column_interval(grid, battle.tile_map.width >> 1,
                             battle.tile_map.height >> 1, x, side,
                             battle.tile_map.height)


def reference_placeable(battle, side, x, y):
    """The legacy raw-point rule recomputed from geometry, independently of the port.

    It is the legacy card-blind rule (`can_place_troop(side, x, y)` with no
    card), written out here so the exhaustive sweep is not just can_place_troop
    compared with itself: arena bounds, the 500-unit water grid, a circle of
    collision_radius + 500 around every live tower, and the per-side row/column
    corners.  play_card no longer uses it.
    """
    col = x // CELL
    row = y // CELL
    if not (0 <= col < WIDTH and 0 <= row < HEIGHT):
        return False
    if battle.grid.water(col, row):
        return False
    for tx, ty, radius in TOWERS:
        reach = radius + CELL
        if (x - tx) ** 2 + (y - ty) ** 2 < reach * reach:
            return False
    if side == 0:
        if row <= 1 and (col <= 10 or col >= 25):
            return False
        if row >= 30:
            return False
        if row >= 28 and (col <= 1 or col >= 34):
            return False
    else:
        if row >= 62 and (col <= 10 or col >= 25):
            return False
        if row <= 33:
            return False
        if row >= 34 and row <= 35 and (col <= 1 or col >= 34):
            return False
    return True


def reference_interval(battle, side, x):
    """CardPlacement.columnInterval recomputed from the legacy reference_placeable."""
    odd = side & 1
    lo = None
    hi = None
    for row in range(HEIGHT // 2):
        if not reference_placeable(battle, side, x, row * 1000 + 500):
            continue
        low = row * 1000 + (500 if odd else 0)
        high = row * 1000 + (0 if odd else 500)
        lo = low if lo is None else min(lo, low)
        hi = high if hi is None else max(hi, high)
    if lo is None or hi - lo >= HEIGHT * 250:
        return None
    return (lo - 1, hi) if odd else (lo, hi)


class AcceptRefuseMatrixTest(unittest.TestCase):
    def test_the_pinned_matrix_holds_for_every_card_and_point(self):
        for card, expected in EXPECTED.items():
            for (case, x, y), want, land in zip(CASES, expected, LANDING[card]):
                with self.subTest(card=card, case=case):
                    battle = fresh(card)
                    # can_play is a hand/elixir gate only: true even when the
                    # point is water, a tower, the enemy half or off the arena.
                    self.assertTrue(battle.can_play(0, card))
                    got_place = battle.can_place_troop(0, x, y, card)
                    got_play = battle.play_card(0, card, x, y)
                    got_inject = inject_accepts(0, card, x, y)
                    self.assertEqual((got_place, got_play, got_inject), want,
                                     "%s at %s (%d, %d)" % (card, case, x, y))
                    self.assertEqual(landed(battle), land,
                                     "%s at %s (%d, %d)" % (card, case, x, y))

    def test_the_landing_is_the_deploy_mask_point(self):
        # play_card lands exactly where deploy_mask.relocate says. The one
        # exception: a spell off the arena, which deploy_mask (crforge) clamps
        # in and play_card refuses (fuzz F6).
        for card in EXPECTED:
            for (case, x, y), land, (place, play, _) in zip(CASES, LANDING[card],
                                                           EXPECTED[card]):
                if place and not play:
                    continue
                with self.subTest(card=card, case=case):
                    battle = fresh(card)
                    self.assertEqual(
                        D.relocate(0, card, x, y, D.board_from_battle(battle)), land)

    def test_can_play_and_can_place_never_change_the_battle(self):
        for card in EXPECTED:
            for case, x, y in CASES:
                with self.subTest(card=card, case=case):
                    battle = fresh(card)
                    before = snapshot(battle)
                    battle.can_play(0, card)
                    battle.can_place_troop(0, x, y)
                    battle.can_place_troop(0, x, y, card)
                    self.assertEqual(snapshot(battle), before)

    def test_every_refused_play_leaves_charge_cycle_and_body_untouched(self):
        refused = 0
        for card, expected in EXPECTED.items():
            for (case, x, y), (_, play, _) in zip(CASES, expected):
                if play:
                    continue
                refused += 1
                with self.subTest(card=card, case=case):
                    battle = fresh(card)
                    before = snapshot(battle)
                    self.assertFalse(battle.play_card(0, card, x, y))
                    self.assertEqual(snapshot(battle), before,
                                     "a refused play mutated %s at %s" % (card, case))
        # Re-pinned from 80 (4 x 20) when play_card was wired to deploy_mask:
        # 4 ground rows x 13 MapCheck refusals + the spell's 0. Not vacuous.
        # Re-pinned 52 -> 57 (fuzz F6): the spell's 5 off-arena points are now
        # refused too.
        self.assertEqual(refused, 57)

    def test_every_refused_inject_leaves_the_bridge_untouched(self):
        refused = 0
        for card, expected in EXPECTED.items():
            for (case, x, y), (_, _, inject) in zip(CASES, expected):
                if inject:
                    continue
                refused += 1
                with self.subTest(card=card, case=case):
                    bridge = Bridge()
                    before = bridge_snapshot(bridge)
                    with self.assertRaises(ValueError):
                        bridge.inject(0, card, x, y)
                    self.assertEqual(bridge_snapshot(bridge), before)
        # 4 ground rows x 5 + the spell's 5 out-of-arena points.
        self.assertEqual(refused, 25)

    def test_inject_places_a_body_on_water_and_on_a_tower(self):
        for label, x, y in (("water", 9000, 16000), ("tower", 3500, 6500)):
            with self.subTest(point=label):
                bridge = Bridge()
                before = len(bridge.battle.units)
                unit_id = bridge.inject(0, "Knight", x, y)
                self.assertIsNotNone(unit_id)
                self.assertEqual(len(bridge.battle.units), before + 1)
                self.assertEqual(len(bridge._log), 1)
                body = bridge.battle.units[-1]
                self.assertEqual((body.entity.x, body.entity.y), (x, y))


class ExhaustiveGridTest(unittest.TestCase):
    """Every 500-unit cell centre in the arena, for both sides (legacy rule)."""

    def test_every_tile_centre_matches_the_geometry_reference(self):
        battle = Battle()
        counts = {}
        for side in (0, 1):
            for card in ("Knight", "Miner"):
                measured = []
                expected = []
                for x in range(250, ARENA_WIDTH, CELL):
                    for y in range(250, ARENA_HEIGHT, CELL):
                        measured.append(battle.can_place_troop(side, x, y))
                        expected.append(reference_placeable(battle, side, x, y))
                differences = [(250 + 500 * (i // 64), 250 + 500 * (i % 64))
                               for i, (got, want) in enumerate(zip(measured, expected))
                               if got != want]
                self.assertEqual(differences, [], (side, card))
                counts[(side, card)] = sum(measured)
        # The legacy rule is card-blind: the water rows and the tower circles
        # remove the same 1384 tile centres on each side for every card.
        self.assertEqual(counts, {
            (0, "Knight"): 920, (0, "Miner"): 920,
            (1, "Knight"): 920, (1, "Miner"): 920,
        })

    def test_every_mask_column_interval_and_its_legacy_difference(self):
        # play_card clamps with the deploy mask's column (onBuildings off). On
        # the opening board every column is open to the back edge: side 0
        # (0, 14500), side 1 (17499, 31000). The legacy rule closed the back
        # corners and the river-edge corners, so its intervals differ on 22
        # columns per side (x < 5500 or x > 12500).
        battle = Battle()
        differing = {0: 0, 1: 0}
        for side in (0, 1):
            want = (0, 14500) if side == 0 else (17499, 31000)
            for x in range(250, ARENA_WIDTH, CELL):
                got = mask_interval(battle, side, x)
                self.assertEqual(got, want, (side, x))
                if got != reference_interval(battle, side, x):
                    differing[side] += 1
                    self.assertTrue(x < 5500 or x > 12500, (side, x))
        self.assertEqual(differing, {0: 22, 1: 22})


class ColumnClampTest(unittest.TestCase):
    # Re-pinned when play_card was wired to deploy_mask: these were the legacy
    # rule's intervals ((1000, 13500), (18499, 30000), ...); the mask's column
    # is open to the back edge in every column of the opening board.
    PINNED_INTERVALS = {
        (0, 0): (0, 14500),
        (0, 3500): (0, 14500),
        (0, 9000): (0, 14500),
        (0, 17750): (0, 14500),
        (1, 0): (17499, 31000),
        (1, 3500): (17499, 31000),
        (1, 9000): (17499, 31000),
        (1, 17750): (17499, 31000),
    }

    def test_the_pinned_column_intervals(self):
        battle = Battle()
        for (side, x), want in self.PINNED_INTERVALS.items():
            with self.subTest(side=side, x=x):
                self.assertEqual(mask_interval(battle, side, x), want)

    def test_a_ground_formation_is_clamped_into_the_open_column(self):
        battle = fresh("Rascals", side=1)
        self.assertTrue(battle.play_card(1, "Rascals", 3500, 18000))
        # The drop lands on (3499, 18499): tile centre, then the symmetrical
        # snap (-1 x on the left half, -1 y for side 1).
        interval = mask_interval(battle, 1, 3499)
        self.assertEqual(interval, (17499, 31000))
        spawns = [(p[2], p[3], p[4]) for p in battle.pending_spawns]
        # The boy's raw length 18499 - 1731 falls below the interval, so the
        # clamp lifts him to its low edge; the girls stay inside it.
        self.assertEqual(spawns[0], ("RascalBoy", 3499, 17499))
        self.assertTrue(all(interval[0] <= y <= interval[1] for _, _, y in spawns))

    def test_a_flying_formation_ignores_the_column(self):
        battle = fresh("Minions")
        self.assertTrue(battle.play_card(0, "Minions", 2500, 14500))
        self.assertEqual(mask_interval(battle, 0, 2500), (0, 14500))
        first = battle.pending_spawns[0]
        self.assertEqual((first[3], first[4]), (2500, 15077))
        self.assertGreater(first[4], 14500)


class SpellTest(unittest.TestCase):
    def test_a_spell_lands_on_the_tile_centre_of_its_point(self):
        # Finding 5, re-pinned: Zap is an instant spell; Fireball (in the
        # matrix) is a projectile row and queues on pending_spawns. Both land on
        # the tile centre of the requested point (PlacementSearch.find), and the
        # legacy raw-point rule's refusal no longer matters.
        for (x, y), land in (((9000, 24000), (9500, 24500)),
                             ((9000, 16000), (9500, 16500)),
                             ((3500, 25500), (3500, 25500))):
            with self.subTest(point=(x, y)):
                battle = fresh("Zap")
                self.assertFalse(battle.can_place_troop(0, x, y))
                self.assertTrue(battle.can_place_troop(0, x, y, "Zap"))
                self.assertTrue(battle.play_card(0, "Zap", x, y))
                self.assertEqual(battle.pending_spells,
                                 [(0, 0, "Zap") + land])

    def test_a_spell_outside_the_arena_is_refused(self):
        # Re-pinned twice. First: queued at the raw point; then clamped in, as
        # PlacementSearch clamps to [0, width*500-1] x [0, height*500-1] and
        # snaps to the tile centre (the landings below, still what deploy_mask
        # answers). Now refused before anything is spent (fuzz F6,
        # docs/FUZZ.md): the real client cannot aim off the arena, and inject
        # already refused these points.
        cases = (((-500, 9000), (500, 9500)), ((18500, 10000), (17500, 10500)),
                 ((9000, -500), (9500, 500)), ((9000, 33000), (9500, 31500)),
                 ((-1, -1), (500, 500)))
        for card in ("Zap", "Fireball"):
            for (x, y), land in cases:
                with self.subTest(card=card, point=(x, y)):
                    battle = fresh(card)
                    self.assertEqual(
                        D.relocate(0, card, x, y, D.board_from_battle(battle)), land)
                    elixir = battle.sides[0].elixir
                    slots = list(battle.sides[0].hand.slots)
                    self.assertFalse(battle.play_card(0, card, x, y))
                    self.assertEqual(battle.pending_spells + battle.pending_spawns, [])
                    self.assertEqual(battle.sides[0].elixir, elixir)
                    self.assertEqual(battle.sides[0].hand.slots, slots)
                    with self.assertRaises(ValueError):
                        Bridge().inject(0, card, x, y)


class MinerTest(unittest.TestCase):
    def test_the_miner_is_placed_on_the_enemy_side(self):
        # Finding 4, re-pinned: crforge's Miner carries CanDeployOnEnemySide
        # (CardRecords.java:149, BattleRecordsTest.java:395), so the enemy
        # no-deploy boxes do not hold it and it lands on the enemy tile.
        battle = fresh("Miner")
        self.assertFalse(battle.can_place_troop(0, 9000, 24000))
        self.assertTrue(battle.can_place_troop(0, 9000, 24000, "Miner"))
        self.assertTrue(battle.play_card(0, "Miner", 9000, 24000))
        self.assertEqual(battle.pending_spawns[0][2:5], ("Miner", 9500, 24500))
        battle.step()
        miner = [u for u in battle.units
                 if u.side == 0 and u.card == "Miner"][0]
        self.assertTrue(miner.underground)
        self.assertEqual((miner.movement.explicit_x, miner.movement.explicit_y),
                         (9500, 24500))

    def test_the_miner_on_its_own_side_tunnels_from_its_king(self):
        battle = fresh("Miner")
        self.assertTrue(battle.play_card(0, "Miner", 9000, 10000))
        # (9000, 10000) is a tile corner; it lands on the tile centre.
        self.assertEqual(battle.pending_spawns[0][2:5], ("Miner", 9500, 10500))
        battle.step()
        miner = [u for u in battle.units
                 if u.side == 0 and u.card == "Miner"][0]
        self.assertTrue(miner.underground)
        self.assertEqual(miner.entity.state, 6)       # SPAWN_PATHFIND
        self.assertLess(miner.entity.y, 4500)         # beside side 0's king


class GoblinDrillTest(unittest.TestCase):
    def test_goblin_drill_resolves_to_its_dig_row(self):
        self.assertEqual(resolve_card_row("GoblinDrill"), "GoblinDrillDig")

    def test_goblin_drill_takes_the_enemy_side(self):
        # Finding 4, re-pinned: GoblinDrill is CanDeployOnEnemySide like the
        # Miner and lands on the enemy tile.
        battle = fresh("GoblinDrill")
        self.assertTrue(battle.play_card(0, "GoblinDrill", 9000, 24000))
        self.assertEqual(battle.pending_spawns[0][2:5],
                         ("GoblinDrill", 9500, 24500))

    def test_goblin_drill_is_refused_on_water_without_a_charge(self):
        battle = fresh("GoblinDrill")
        before = snapshot(battle)
        self.assertFalse(battle.can_place_troop(0, 9000, 16000, "GoblinDrill"))
        self.assertFalse(battle.play_card(0, "GoblinDrill", 9000, 16000))
        self.assertEqual(snapshot(battle), before)
        self.assertEqual(battle.pending_spawns, [])

    def test_goblin_drill_on_its_own_side_tunnels_to_the_point(self):
        # Re-pinned (was: a building made on the point at once): the card's dig
        # now tunnels from its King to the placed point and morphs there.
        battle = fresh("GoblinDrill")
        self.assertTrue(battle.play_card(0, "GoblinDrill", 9000, 10000))
        self.assertEqual(battle.pending_spawns[0][2:5],
                         ("GoblinDrill", 9500, 10500))
        battle.step()
        drill = [u for u in battle.units
                 if u.side == 0 and u.card == "GoblinDrill"][0]
        self.assertEqual(drill.row, "GoblinDrillDig")
        self.assertEqual(drill.kind, "troop")
        self.assertTrue(drill.underground)
        self.assertEqual((drill.movement.explicit_x, drill.movement.explicit_y),
                         (9500, 10500))
        for _ in range(200):
            battle.step()
            built = [u for u in battle.units if u.side == 0 and u.row == "GoblinDrill"]
            if built:
                break
        self.assertEqual((built[0].entity.x, built[0].entity.y), (9500, 10500))
        self.assertEqual(built[0].kind, "building")


class BuildingFootprintTest(unittest.TestCase):
    """A Tombstone (collision radius 1000) dropped at (6000, 10000).

    It lands on the tile centre (6500, 10500); crforge's 3x3 footprint box is
    then x 5000..7999, y 9000..11999.
    """

    X, Y = 6500, 10500

    def battle_with_tombstone(self):
        battle = fresh("Tombstone", extra=("Knight",))
        self.assertTrue(battle.play_card(0, "Tombstone", 6000, 10000))
        battle.step()
        tomb = [u for u in battle.units
                if u.side == 0 and u.card == "Tombstone"][0]
        self.assertEqual(tomb.kind, "building")
        self.assertEqual((tomb.entity.x, tomb.entity.y), (self.X, self.Y))
        # Put the Knight back in hand for the placement attempts.
        battle.sides[0].elixir = 100000
        force_card(battle, 0, "Knight", 0)
        return battle

    def test_a_body_dropped_on_the_building_lands_off_its_footprint(self):
        # Finding 1/3, re-pinned: the drop is moved, not refused, and the
        # landing tile is outside the footprint box.
        battle = self.battle_with_tombstone()
        self.assertFalse(battle.can_place_troop(0, self.X, self.Y))
        self.assertTrue(battle.can_place_troop(0, self.X, self.Y, "Knight"))
        self.assertTrue(battle.play_card(0, "Knight", self.X, self.Y))
        x, y = landed(battle)
        self.assertEqual((x, y), (6499, 8500))
        self.assertFalse(5000 <= x < 8000 and 9000 <= y < 12000)
        self.assertIsNotNone(Bridge().inject(0, "Knight", self.X, self.Y))

    def test_the_legacy_circle_and_the_footprint_box_disagree(self):
        battle = self.battle_with_tombstone()
        # The box's corner (5000, 9000) is 2121 from the building, outside the
        # legacy rule's radius-1500 circle, so the legacy rule leaves it open;
        # the box closes that tile and play_card moves the Knight off it.
        self.assertTrue(battle.can_place_troop(0, 5000, 9000))
        self.assertEqual(D.relocate(0, "Knight", 5000, 9000, D.board_from_battle(battle)),
                         (4499, 8500))


class TowerFootprintTest(unittest.TestCase):
    def test_a_tower_footprint_corner_is_open_to_the_circle_but_closed_by_the_box(self):
        battle = Battle()
        self.assertFalse(battle.can_place_troop(0, 3500, 6500))
        # Side 0's left princess has a 3x3 footprint box (x 2000..4999,
        # y 5000..7999); (2000, 5000) is its corner, outside the legacy rule's
        # radius-1500 circle. The box closes the tile (2500, 5500), so a Knight
        # dropped there lands beside the box.
        self.assertTrue(battle.can_place_troop(0, 2000, 5000))
        self.assertEqual(D.relocate(0, "Knight", 2000, 5000, D.board_from_battle(battle)),
                         (1499, 4500))


class FallenTowerPocketTest(unittest.TestCase):
    def test_a_fallen_enemy_princess_opens_the_pocket(self):
        # Finding 2, re-pinned: row 18 (y 18000) is the enemy half just behind
        # the river, in the left pocket (PlacementSearchTest
        # .aTroopTakesTheEnemyPocketsOnlyOnceTheirTowersFall). With the tower
        # standing the drop is moved back to the own half; with it fallen the
        # Knight lands in the pocket.
        standing = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        standing.sides[0].elixir = 100000
        self.assertTrue(standing.play_card(0, "Knight", 3500, 18000))
        self.assertEqual(landed(standing), (3499, 14500))

        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        for unit in battle.units:
            if unit.side == 1 and unit.slot == "left":
                unit.dead = True
        # The legacy card-blind rule still refuses the raw point.
        self.assertFalse(battle.can_place_troop(0, 3500, 18000))
        self.assertTrue(battle.play_card(0, "Knight", 3500, 18000))
        self.assertEqual(landed(battle), (3499, 18500))


if __name__ == "__main__":
    unittest.main()
