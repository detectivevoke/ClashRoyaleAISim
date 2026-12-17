"""Conformance: crforge pathfinding/grid data-holder tests ported 1:1.

Mirrors CellGridTest, TileMapTest, RouteTest, RelocationTest, PathfindingGlobalsTest and
StandardArenaTileMapTest under crforge core/src/test/java/org/crforge/core/pathfinding/grid/
@ 1f4243c4. Every test cites the Java test method (file:line).

real-game notes: the arena is 18 tiles wide by 32 tiles long with two bridges in the real
game (CR wiki "Arena"); the 36x64 half-tile grid with 500-unit cells is the decoded game
data. Routing costs and flags are decoded game data with no public documentation.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import globals as G
from crsim import tilemap as TM
from crsim._tilemap_data import TILEMAP_1V1
from crsim.cell_grid import CellGrid
from crsim.relocation import relocate as _relocate, unpack_x, unpack_y
from crsim.route import Route
from crsim.tilemap import TileMap, standard_1v1

CRFORGE_RESOURCE = os.path.join(os.environ.get("CRFORGE_CHECKOUT", "crforge"),
                                "core", "src", "main", "resources", "arena", "standard_1v1_cells.txt")


class CellGridConformanceTest(unittest.TestCase):
    def setUp(self):
        self.grid = CellGrid(standard_1v1(), G.PATHFINDING_DYNAMIC_OCCLUSIONS, G.PATHFINDING_BUILDING_COST)

    # CellGridTest.java:29 allocatesZeroedOverlaysOfTheMapSize
    # real-game: unverified (engine-internal)
    def test_allocates_zeroed_overlays_of_the_map_size(self):
        g = self.grid
        self.assertEqual((g.width, g.height), (36, 64))
        self.assertEqual(g.current, [0] * (36 * 64))
        self.assertEqual(g.previous, [0] * (36 * 64))
        self.assertEqual(g.hash, [0, 0])
        self.assertEqual(g.changed, [0, 0])
        self.assertEqual(g.change_flags, [0, 0])
        self.assertEqual(g.footprints, [])
        self.assertEqual(g.footprint_counter, 0)
        self.assertEqual(g.active, 0)

    # CellGridTest.java:43 carriesTheConfiguredOcclusionSettings
    # real-game: unverified (decoded game data)
    def test_carries_the_configured_occlusion_settings(self):
        self.assertTrue(self.grid.dynamic_occlusions_enabled)
        self.assertEqual(self.grid.dynamic_enabled(), 1)
        self.assertEqual(self.grid.building_cost, 50)
        disabled = CellGrid(standard_1v1(), False, 100)
        self.assertFalse(disabled.dynamic_occlusions_enabled)
        self.assertEqual(disabled.dynamic_enabled(), 0)

    # CellGridTest.java:54 looksUpTileFlagsAndWaterFromTheMap
    # real-game: unverified (decoded game data)
    def test_looks_up_tile_flags_and_water_from_the_map(self):
        self.assertEqual(self.grid.tiles(7, 20), 1)
        self.assertEqual(self.grid.tiles(0, 0), 16)
        self.assertEqual(self.grid.tiles(3, 31), 32)
        self.assertEqual(self.grid.water(3, 31), 1)
        self.assertEqual(self.grid.water(7, 31), 0)
        self.assertEqual(self.grid.water(7, 20), 0)

    # CellGridTest.java:65 indexesCellsRowMajor
    # real-game: unverified (engine-internal)
    def test_indexes_cells_row_major(self):
        self.assertEqual(self.grid.index(7, 20), 20 * 36 + 7)
        self.assertEqual(self.grid.index(0, 0), 0)

    # CellGridTest.java:71 swapMovesTheCurrentOverlayIntoPreviousAndStartsAZeroedOne
    # real-game: unverified (engine-internal)
    def test_swap_moves_the_current_overlay_into_previous(self):
        built = self.grid.current
        built[self.grid.index(7, 20)] = 100
        self.grid.swap()
        self.assertIs(self.grid.previous, built)
        self.assertEqual(self.grid.previous[self.grid.index(7, 20)], 100)
        self.assertIsNot(self.grid.current, built)
        self.assertEqual(self.grid.current, [0] * (36 * 64))

    # CellGridTest.java:83 repeatedSwapsRotateTheTwoOverlaysAndZeroTheOlderOne
    # real-game: unverified (engine-internal)
    def test_repeated_swaps_rotate_the_two_overlays(self):
        first = self.grid.current
        first[self.grid.index(7, 20)] = 100
        self.grid.swap()
        second = self.grid.current
        second[self.grid.index(8, 21)] = 100
        self.grid.swap()
        self.assertIs(self.grid.previous, second)
        self.assertEqual(self.grid.previous[self.grid.index(8, 21)], 100)
        self.assertIs(self.grid.current, first)
        self.assertEqual(self.grid.current, [0] * (36 * 64))


class TileMapConformanceTest(unittest.TestCase):
    def setUp(self):
        self.map = standard_1v1()

    def _count_where(self, bit):
        return sum(1 for r in range(self.map.height) for c in range(self.map.width) if self.map.bits(c, r) & bit)

    # TileMapTest.java:20 hasTheStandardArenaDimensions
    # real-game: verified (CR wiki "Arena": 18x32 tiles = 36x64 half-tiles; decoded data)
    def test_has_the_standard_arena_dimensions(self):
        self.assertEqual((self.map.width, self.map.height), (36, 64))
        self.assertEqual(TM.CELL_UNITS, 500)
        self.assertEqual(self.map.width_units(), 18000)
        self.assertEqual(self.map.height_units(), 32000)

    # TileMapTest.java:29 isLoadedOnceAndShared
    # real-game: unverified (engine-internal)
    def test_is_loaded_once_and_shared(self):
        self.assertIs(standard_1v1(), self.map)

    # TileMapTest.java:34 readsTheSampleCells
    # real-game: unverified (decoded game data)
    def test_reads_the_sample_cells(self):
        self.assertEqual(self.map.bits(7, 20), 1)
        self.assertEqual(self.map.bits(0, 0), 16)
        self.assertEqual(self.map.bits(3, 31), 32)

    # TileMapTest.java:41 masksAwayTheBitsRoutingDoesNotUse
    # real-game: unverified (decoded game data)
    def test_masks_away_the_bits_routing_does_not_use(self):
        self.assertEqual(self.map.bits(7, 32), 1)
        self.assertEqual(self.map.bits(28, 32), 2)
        self.assertEqual(self.map.bits(11, 36), 0)
        self.assertEqual(self.map.bits(17, 41), 0)
        for r in range(self.map.height):
            for c in range(self.map.width):
                self.assertTrue(0 <= self.map.bits(c, r) <= TM.ROUTING_BITS_MASK)

    # TileMapTest.java:56 countsWaterCells
    # real-game: unverified (decoded game data)
    def test_counts_water_cells(self):
        self.assertEqual(self._count_where(TM.WATER_BIT), 112)

    # TileMapTest.java:61 countsNotPlaceableCellsAndHasNoBlockedCells
    # real-game: unverified (decoded game data)
    def test_counts_not_placeable_cells_and_has_no_blocked_cells(self):
        self.assertEqual(self._count_where(TM.NOT_PLACEABLE_BIT), 176)
        self.assertEqual(self._count_where(TM.BLOCKED_BIT), 0)

    # TileMapTest.java:67 countsRoadCellsPerLane
    # real-game: unverified (decoded game data)
    def test_counts_road_cells_per_lane(self):
        per_lane = [0] * 4
        for r in range(self.map.height):
            for c in range(self.map.width):
                per_lane[self.map.road_id(c, r)] += 1
        self.assertEqual(per_lane, [1612, 346, 346, 0])

    # TileMapTest.java:81 theRiverRowIsWaterExceptWhereTheTwoBridgesCross
    # real-game: verified (CR wiki "Arena": two bridges cross the river)
    def test_the_river_row_is_water_except_at_the_bridges(self):
        for c in range(self.map.width):
            on_bridge = 5 <= c <= 8 or 27 <= c <= 30
            self.assertNotEqual(self.map.is_water(c, 31), on_bridge, c)
        self.assertEqual(self.map.road_id(6, 31), 1)
        self.assertEqual(self.map.road_id(7, 31), 1)
        self.assertEqual(self.map.road_id(28, 31), 2)
        self.assertEqual(self.map.road_id(29, 31), 2)
        self.assertEqual(self.map.road_id(5, 31), 0)
        self.assertEqual(self.map.road_id(30, 31), 0)

    # TileMapTest.java:99 cornersAreNotPlaceable
    # real-game: unverified (decoded game data)
    def test_corners_are_not_placeable(self):
        self.assertTrue(self.map.is_not_placeable(0, 0))
        self.assertTrue(self.map.is_not_placeable(35, 63))

    # TileMapTest.java:105 convertsBetweenCoordinatesAndRowMajorIds
    # real-game: unverified (engine-internal)
    def test_converts_between_coordinates_and_row_major_ids(self):
        self.assertEqual(self.map.index(7, 20), 727)
        self.assertEqual(self.map.col_of(727), 7)
        self.assertEqual(self.map.row_of(727), 20)
        self.assertEqual(self.map.index(self.map.col_of(1734), self.map.row_of(1734)), 1734)

    # TileMapTest.java:113 boundsAreChecked
    # real-game: unverified (engine-internal)
    def test_bounds_are_checked(self):
        self.assertTrue(self.map.contains(0, 0))
        self.assertTrue(self.map.contains(35, 63))
        self.assertFalse(self.map.contains(-1, 0))
        self.assertFalse(self.map.contains(36, 0))
        self.assertFalse(self.map.contains(0, 64))
        with self.assertRaises(IndexError):
            self.map.bits(36, 0)
        with self.assertRaises(IndexError):
            self.map.bits(0, -1)

    # TileMapTest.java:124 aSyntheticMapMasksAndCopiesItsValues
    # real-game: unverified (engine-internal)
    def test_a_synthetic_map_masks_and_copies_its_values(self):
        raw = [257, 512, 32, 16]
        synthetic = TileMap(2, 2, raw)
        raw[0] = 0
        self.assertEqual(synthetic.bits(0, 0), 1)
        self.assertEqual(synthetic.bits(1, 0), 0)
        self.assertEqual(synthetic.bits(0, 1), 32)
        self.assertEqual(synthetic.bits(1, 1), 16)

    # TileMapTest.java:136 rejectsMalformedDimensions
    # real-game: unverified (engine-internal)
    def test_rejects_malformed_dimensions(self):
        with self.assertRaises(ValueError):
            TileMap(0, 2, [])
        with self.assertRaises(ValueError):
            TileMap(2, 2, [0, 0, 0])

    # TileMapTest.java:144 loaderReportsAMissingResource -> N/A (the port embeds the map; no loader)

    # StandardArenaTileMapTest.java:38 theBundledMapIsTheDataVersionsTileMap
    # (Ported against crforge's bundled resource, the same file that test compares to the game data.)
    # real-game: verified (crforge compares it to the game's tilemaps/tilemap.csv)
    @unittest.skipUnless(os.path.exists(CRFORGE_RESOURCE), "crforge reference checkout not present")
    def test_the_embedded_map_is_crforges_bundled_map(self):
        rows = []
        with open(CRFORGE_RESOURCE, encoding="utf-8") as fh:
            for line in fh:
                t = line.strip()
                if t and not t.startswith("#"):
                    rows.append([int(v) for v in t.split()])
        self.assertEqual(len(rows), 64)
        self.assertEqual(len(rows[0]), 36)
        flat = [v for row in rows for v in row]
        self.assertEqual(list(TILEMAP_1V1), flat)


class RouteConformanceTest(unittest.TestCase):
    # RouteTest.java:18 aNewRouteIsEmpty
    # real-game: unverified (engine-internal)
    def test_a_new_route_is_empty(self):
        r = Route()
        self.assertTrue(r.is_empty())
        self.assertEqual(r.size(), 0)
        self.assertEqual(r.to_array(), [])

    # RouteTest.java:26 elementZeroIsTheGoalAndTheLastElementIsTheNextWaypoint
    # real-game: unverified (engine-internal)
    def test_element_zero_is_the_goal_and_last_is_next_waypoint(self):
        r = Route.of(1734, 727, 691, 655)
        self.assertEqual(r.get(0), 1734)
        self.assertEqual(r.last(), 655)
        self.assertEqual(r.size(), 4)

    # RouteTest.java:34 popRemovesTheNextWaypointAndLeavesTheGoalInPlace
    # real-game: unverified (engine-internal)
    def test_pop_removes_the_next_waypoint(self):
        r = Route.of(1734, 727, 691, 655)
        self.assertEqual(r.pop(), 655)
        self.assertEqual(r.size(), 3)
        self.assertEqual(r.last(), 691)
        self.assertEqual(r.get(0), 1734)
        self.assertEqual(r.pop(), 691)
        self.assertEqual(r.pop(), 727)
        self.assertEqual(r.pop(), 1734)
        self.assertTrue(r.is_empty())

    # RouteTest.java:49 popAndLastFailOnAnEmptyRoute
    # real-game: unverified (engine-internal)
    def test_pop_and_last_fail_on_an_empty_route(self):
        r = Route()
        with self.assertRaises(RuntimeError):
            r.pop()
        with self.assertRaises(RuntimeError):
            r.last()

    # RouteTest.java:56 setOverwritesInPlace
    # real-game: unverified (engine-internal)
    def test_set_overwrites_in_place(self):
        r = Route.of(10, 20, 30)
        r.set(1, 99)
        self.assertEqual(r.to_array(), [10, 99, 30])

    # RouteTest.java:63 getAndSetRejectPositionsOutsideTheRoute
    # real-game: unverified (engine-internal)
    def test_get_and_set_reject_positions_outside_the_route(self):
        r = Route.of(10, 20)
        with self.assertRaises(IndexError):
            r.get(2)
        with self.assertRaises(IndexError):
            r.get(-1)
        with self.assertRaises(IndexError):
            r.set(2, 0)

    # RouteTest.java:71 clearDropsEveryCell
    # real-game: unverified (engine-internal)
    def test_clear_drops_every_cell(self):
        r = Route.of(1, 2, 3)
        r.clear()
        self.assertTrue(r.is_empty())
        self.assertEqual(r.to_array(), [])

    # RouteTest.java:79 growsBeyondItsInitialCapacity
    # real-game: unverified (engine-internal)
    def test_grows_beyond_its_initial_capacity(self):
        r = Route(2)
        for i in range(1000):
            r.add(i)
        self.assertEqual(r.size(), 1000)
        self.assertEqual(r.get(0), 0)
        self.assertEqual(r.last(), 999)

    # RouteTest.java:90 copyIsIndependentOfTheOriginal
    # real-game: unverified (engine-internal)
    def test_copy_is_independent_of_the_original(self):
        r = Route.of(5, 6, 7)
        c = r.copy()
        c.pop()
        c.add(42)
        self.assertEqual(r.to_array(), [5, 6, 7])
        self.assertEqual(c.to_array(), [5, 6, 42])

    # RouteTest.java:101 copyFromReplacesTheContentsWithoutSharingStorage
    # real-game: unverified (engine-internal)
    def test_copy_from_replaces_without_sharing_storage(self):
        t = Route.of(1, 2, 3, 4, 5)
        s = Route.of(9, 8)
        t.copy_from(s)
        self.assertEqual(t.to_array(), [9, 8])
        s.add(7)
        self.assertEqual(t.to_array(), [9, 8])

    # RouteTest.java:113 copyFromGrowsTheTargetWhenTheSourceIsLonger
    # real-game: unverified (engine-internal)
    def test_copy_from_grows_the_target(self):
        t = Route(1)
        t.copy_from(Route.of(1, 2, 3, 4, 5, 6, 7, 8))
        self.assertEqual(t.to_array(), [1, 2, 3, 4, 5, 6, 7, 8])

    # RouteTest.java:121 equalRoutesCompareEqual
    # real-game: unverified (engine-internal)
    def test_equal_routes_compare_equal(self):
        self.assertEqual(Route.of(1, 2, 3), Route.of(1, 2, 3))
        self.assertEqual(hash(Route.of(1, 2, 3)), hash(Route.of(1, 2, 3)))
        self.assertNotEqual(Route.of(1, 2, 3), Route.of(3, 2, 1))
        self.assertNotEqual(Route.of(1, 2), Route.of(1, 2, 3))

    # RouteTest.java:128 rejectsANegativeCapacity
    # real-game: unverified (engine-internal)
    def test_rejects_a_negative_capacity(self):
        with self.assertRaises(ValueError):
            Route(-1)


class RelocationConformanceTest(unittest.TestCase):
    @staticmethod
    def _relocate(x, y, ref_y):
        m = standard_1v1()
        return _relocate(m.width, m.height, x, y, ref_y, lambda c, r: (m.bits(c, r) >> 5) & 1)

    def _assert_xy(self, packed, x, y):
        self.assertEqual((unpack_x(packed), unpack_y(packed)), (x, y))

    # RelocationTest.java:25 movesAPointOnTheRiverToTheNearestDryRowWithoutAReference
    # real-game: unverified (engine-internal)
    def test_moves_a_river_point_to_the_nearest_dry_row(self):
        self._assert_xy(self._relocate(1500, 15750, -1), 1250, 14500)

    # RelocationTest.java:33 keepsTheColumnBandWhenTheSecondPointIsFurtherRight
    # real-game: unverified (engine-internal)
    def test_keeps_the_column_band(self):
        self._assert_xy(self._relocate(9000, 15750, -1), 8750, 14500)

    # RelocationTest.java:41 aReferenceBelowThePointSelectsTheRowsBelowIt
    # real-game: unverified (engine-internal)
    def test_a_reference_below_selects_the_rows_below(self):
        self._assert_xy(self._relocate(1500, 15750, 16000), 1250, 17000)

    # RelocationTest.java:49 aReferenceAboveThePointSelectsTheRowsAboveIt
    # real-game: unverified (engine-internal)
    def test_a_reference_above_selects_the_rows_above(self):
        self._assert_xy(self._relocate(1500, 15750, 15000), 1250, 14500)

    # RelocationTest.java:57 returnsADryPointUnchanged
    # real-game: unverified (engine-internal)
    def test_returns_a_dry_point_unchanged(self):
        self._assert_xy(self._relocate(3500, 10000, -1), 3500, 10000)

    # RelocationTest.java:65 clampsAPointOutsideTheArenaToTheEdgeBand
    # real-game: unverified (engine-internal)
    def test_clamps_a_point_outside_the_arena(self):
        self._assert_xy(self._relocate(-500, -500, -1), 250, 250)
        self._assert_xy(self._relocate(20000, 40000, -1), 17750, 31750)

    # RelocationTest.java:76 packsTheXInTheLowHalfAndTheYInTheHighHalf
    # real-game: unverified (engine-internal)
    def test_packs_x_low_and_y_high(self):
        self.assertEqual(self._relocate(1500, 15750, -1), 1250 | (14500 << 16))


class PathfindingGlobalsConformanceTest(unittest.TestCase):
    # PathfindingGlobalsTest.java:17 cellCostsAreTheStandardValues
    # real-game: unverified (decoded game globals, not publicly documented)
    def test_cell_costs_are_the_standard_values(self):
        self.assertEqual(G.PATHFINDING_DEFAULT_COST, 8)
        self.assertEqual(G.PATHFINDING_ROAD_COST, 5)
        self.assertEqual(G.PATHFINDING_MATCHINGROAD_COST, 5)
        self.assertEqual(G.PATHFINDING_WATER_COST, 7)
        self.assertEqual(G.PATHFINDING_BLOCKED_COST, 50)
        self.assertEqual(G.PATHFINDING_BUILDING_COST, 50)

    # PathfindingGlobalsTest.java:27 searchConfigurationIsTheStandardOne
    # real-game: unverified (decoded game globals)
    def test_search_configuration_is_the_standard_one(self):
        self.assertEqual(G.PATHFINDING_HEURISTIC_METHOD, 1)
        self.assertEqual(G.PATHFINDING_DEFAULTHEURISTIC_COST, 5)
        self.assertTrue(G.PATHFINDING_REFRESH_OPENNODES)
        self.assertFalse(G.PATHFINDING_REOPEN_CLOSEDNODES)
        self.assertEqual(G.PATHFINDING_SAMEPATH_EPSILON, 3)
        self.assertTrue(G.NEW_PATHFINDING_CODE)
        self.assertTrue(G.DISABLE_PATH_LINEID)

    # PathfindingGlobalsTest.java:38 occlusionAndEndpointFlagsAreOn
    # real-game: unverified (decoded game globals)
    def test_occlusion_and_endpoint_flags_are_on(self):
        self.assertTrue(G.PATHFINDING_DYNAMIC_OCCLUSIONS)
        self.assertTrue(G.PATHFINDING_FRIENDLYONLY_OCCLUSIONS)
        self.assertTrue(G.KS_POS_TO_TARGET_FLYING_NO_WATER)
        self.assertTrue(G.KS_POS_TO_TARGET_GROUND_AVOID_BUILDINGS)

    # PathfindingGlobalsTest.java:46 sightAndRangeValuesAreTheStandardOnes
    # real-game: unverified (decoded game globals)
    def test_sight_and_range_values_are_the_standard_ones(self):
        self.assertTrue(G.ADD_CHARACTER_RANGE_TO_RADIUS)
        self.assertEqual(G.EXTRA_SIGHT_RANGE_TO_BUILDING, 0)
        self.assertEqual(G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS, 2000)
        self.assertEqual(G.LOGIC_RANGE_EXTENSION_TO_KEEP_TARGET, 25)
        self.assertEqual(G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER, 500)

    # PathfindingGlobalsTest.java:55 targetingAndMovementRulesAreTheStandardOnes
    # real-game: unverified (decoded game globals)
    def test_targeting_and_movement_rules_are_the_standard_ones(self):
        self.assertTrue(G.LOGIC_SPAWN_PATHFIND_REACHED_RADIUS_FROM_SPEED)
        self.assertTrue(G.LOGIC_TOUCHDOWN_RESTRICTED_SIDE_MOVEMENT)
        self.assertTrue(G.LOGIC_PATHFIND_BACKWARDS_TRY_KEEP_TARGET)
        self.assertTrue(G.LOGIC_XPOS_BASED_TOWER_TARGETING)
        self.assertFalse(G.LOGIC_DEFAULT_TARGET_USE_LANE_ID)
        self.assertTrue(G.LOGIC_PRINCESS_TOWERS_ALWAYS_AS_DEFAULT_TARGET)


if __name__ == "__main__":
    unittest.main()
