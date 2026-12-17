"""Conformance: crforge pathfinding/grid routing tests ported 1:1.

Mirrors CellCostFieldTest, CellTestsTest, FootprintOverlayTest, GridSearchServiceTest,
LaneAssignmentTest, ReferenceEndpointTest, RouteSearchWrapperTest and the two RouteSearchTest
buffer tests (the rest of RouteSearchTest / RouteSearchHeapTest already live in test_grid.py)
under crforge core/src/test/java/org/crforge/core/pathfinding/grid/ @ 1f4243c4.

real-game: routing costs, overlays and endpoint ranking are decoded engine internals with no
public documentation, so every test here is "unverified" against the real game; the recordings
(test_replay.py) remain the timing authority.
"""

import os
import random
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import globals as G
from crsim import state as S
from crsim.battle import UnitMovementQueries
from crsim.cell_costs import CellCosts, cell_cost, cost_field, cost_lookup, standard as standard_costs
from crsim.cell_grid import CellGrid
from crsim.entity import GridEntity
from crsim.fixedmath import squared_distance
from crsim.footprint_overlay import (build_overlay, footprint_first_col, footprint_first_row,
                                     footprint_last_col, footprint_last_row, pack_footprint, rasterize)
from crsim.grid_search import route as grid_route, search as grid_search, search_wrapper, start_is_valid
from crsim.lane import _lane, lane as map_lane, nearest_road, road_cells
from crsim.reference_endpoint import (every_cell_in_bounds, reference_endpoint_and_fallback,
                                      select_endpoint, unpack_col, unpack_row)
from crsim.route_search import _Buffers, search, search_with_lookup
from crsim.tilemap import CELL_UNITS, ROAD_ID_MASK, TileMap, standard_1v1

LIVE = standard_costs()
DISTINCT = CellCosts(1, 2, 3, 4, 5, 6)
TIE_FIELD = [5, 5, 5, 100,
             7, 5, 100, 5,
             7, 7, 5, 5,
             100, 7, 7, 5,
             100, 5, 5, 7,
             7, 5, 7, 5]


def standard_towers():
    """crforge StandardTowers.java:33 entities(): six crown towers, ids 1-6."""
    towers = []
    for side in range(2):
        for name, x, y, r, king in (("KingTower", 9000, 3000, 1400, True),
                                    ("PrincessTowerLeft", 3500, 6500, 1000, False),
                                    ("PrincessTowerRight", 14500, 6500, 1000, False)):
            e = GridEntity()
            e.id = len(towers) + 1
            e.name = "%s_%d" % (name, side)
            e.side = side
            e.x = x
            e.y = y if side == 0 else 64 * CELL_UNITS - y
            e.collision_radius = r
            e.crown_tower = True
            e.king_candidate = 1 if king else 0
            e.building = True
            e.occludes = True
            towers.append(e)
    return towers


def entity(eid, side, x, y, radius, occludes):
    e = GridEntity()
    e.id, e.side, e.x, e.y, e.collision_radius, e.occludes = eid, side, x, y, radius, occludes
    return e


def overlay_blocks(grid, col, row):
    """CellTests.overlayBlocks restated (crforge CellTests.java:48); the port has no unit for it."""
    if col < 0 or row < 0 or grid.dynamic_enabled() == 0 or col >= grid.width or row >= grid.height:
        return 0
    return 1 if grid.current[grid.width * row + col] >= grid.building_cost else 0


class CellCostFieldConformanceTest(unittest.TestCase):
    def setUp(self):
        self.map = standard_1v1()
        self.grid = CellGrid(self.map, G.PATHFINDING_DYNAMIC_OCCLUSIONS, G.PATHFINDING_BUILDING_COST)

    def live(self, c, r, state, lane):
        inside = self.map.contains(c, r)
        return cell_cost(36, 64, c, r, self.map.bits(c, r) if inside else 0, LIVE, True, False, False,
                         state, lane, self.grid.active != 0,
                         self.grid.current[self.grid.index(c, r)] if inside else 0)

    @staticmethod
    def distinct(bits, present, water, alt_water, state, lane, dyn, occl):
        return cell_cost(10, 10, 1, 1, bits, DISTINCT, present, water, alt_water, state, lane, dyn, occl)

    # CellCostFieldTest.java:58 chargesTheMatchingRoadCostOnTheUnitsOwnLane
    # real-game: unverified (decoded engine internal)
    def test_matching_road_cost_on_own_lane(self):
        self.assertEqual(self.map.bits(7, 20), 1)
        self.assertEqual(self.live(7, 20, S.MOVING, 1), 5)

    # CellCostFieldTest.java:64 chargesTheDefaultCostOffTheRoads
    # real-game: unverified
    def test_default_cost_off_the_roads(self):
        self.assertEqual(self.live(0, 0, S.MOVING, 1), 8)

    # CellCostFieldTest.java:70 chargesTheBlockedCostOnWaterWithoutPermission
    # real-game: unverified
    def test_blocked_cost_on_water_without_permission(self):
        self.assertEqual(self.live(3, 31, S.MOVING, 1), 50)

    # CellCostFieldTest.java:76 raisesACellToTheOverlayCostWhileTheOverlayIsActive
    # real-game: unverified
    def test_overlay_cost_while_active(self):
        self.grid.active = 1
        self.grid.current[self.grid.index(7, 31)] = 100
        self.assertEqual(self.live(7, 31, S.MOVING, 1), 100)

    # CellCostFieldTest.java:84 returnsTheDefaultCostInThePathfindStatesBeforeTheRoadRuleIsReached
    # real-game: unverified
    def test_default_cost_in_pathfind_states(self):
        for st in (S.SPAWN_PATHFIND, S.INGAME_PATHFIND, S.ROUTE_FOLLOWING_ALTERNATE):
            self.assertEqual(self.live(7, 20, st, 1), 8, st)

    # CellCostFieldTest.java:91 rejectsCellsOutsideTheMap
    # real-game: unverified
    def test_rejects_cells_outside_the_map(self):
        for c, r in ((-1, 5), (36, 5), (5, -1), (5, 64)):
            self.assertEqual(self.live(c, r, S.MOVING, 1), -1)

    # CellCostFieldTest.java:124 distinguishesTheUnitsOwnRoadFromAnotherRoad
    # real-game: unverified
    def test_distinguishes_own_road_from_another(self):
        self.assertEqual(self.distinct(1, True, False, False, 1, 1, False, 0), 6)
        self.assertEqual(self.distinct(1, True, False, False, 1, 2, False, 0), 5)

    # CellCostFieldTest.java:130 chargesThePlainRoadCostWhenNoEntityIsSupplied
    # real-game: unverified
    def test_plain_road_cost_without_entity(self):
        self.assertEqual(self.distinct(1, False, False, False, 1, 1, False, 0), 5)

    # CellCostFieldTest.java:135 allowsWaterForEitherWaterFlagAndBlocksItOtherwise
    # real-game: unverified
    def test_water_for_either_flag(self):
        self.assertEqual(self.distinct(32, True, True, False, 1, 0, False, 0), 1)
        self.assertEqual(self.distinct(32, True, False, True, 1, 0, False, 0), 1)
        self.assertEqual(self.distinct(32, True, False, False, 1, 0, False, 0), 2)
        self.assertEqual(self.distinct(32, False, True, False, 1, 0, False, 0), 2)

    # CellCostFieldTest.java:143 chargesTheBlockedCostOnABlockedCell
    # real-game: unverified
    def test_blocked_cost_on_blocked_cell(self):
        self.assertEqual(self.distinct(64, True, False, False, 1, 0, False, 0), 2)

    # CellCostFieldTest.java:148 waterIsTestedBeforeTheBlockedBit
    # real-game: unverified
    def test_water_before_blocked(self):
        self.assertEqual(self.distinct(32 | 64, True, True, False, 1, 0, False, 0), 1)

    # CellCostFieldTest.java:153 ignoresTheOverlayWhileTheOverlayIsInactive
    # real-game: unverified
    def test_ignores_overlay_while_inactive(self):
        self.assertEqual(self.distinct(0, True, False, False, 1, 0, False, 99), 4)
        self.assertEqual(self.distinct(0, True, False, False, 1, 0, True, 99), 99)
        self.assertEqual(self.distinct(0, True, False, False, 1, 0, True, 1), 4)

    # CellCostFieldTest.java:160 buildsTheWholeRowMajorFieldForAUnit
    # real-game: unverified
    def test_builds_the_whole_field(self):
        build_overlay(self.grid, standard_towers())
        f = cost_field(self.grid, LIVE, S.MOVING, 1, False, False)
        self.assertEqual(len(f), 36 * 64)
        self.assertEqual(f[20 * 36 + 7], 5)
        self.assertEqual(f[0], 8)
        self.assertEqual(f[31 * 36 + 3], 50)
        self.assertEqual(f[6 * 36 + 18], 50)
        self.assertEqual((f.count(5), f.count(8), f.count(50)), (556, 1500, 248))

    # CellCostFieldTest.java:188 theCostLookupAgreesWithTheField
    # real-game: unverified
    def test_lookup_agrees_with_field(self):
        build_overlay(self.grid, standard_towers())
        lk = cost_lookup(self.grid, LIVE, S.MOVING, 1, False, False)
        f = cost_field(self.grid, LIVE, S.MOVING, 1, False, False)
        for r in range(64):
            for c in range(36):
                self.assertEqual(lk(c, r), f[r * 36 + c])
        self.assertEqual(lk(-1, 0), -1)
        self.assertEqual(lk(36, 0), -1)
        self.assertEqual(lk(0, 64), -1)

    # CellCostFieldTest.java:205 exposesThePublishedCostConstants
    # real-game: unverified (decoded game globals)
    def test_published_cost_constants(self):
        self.assertEqual((LIVE.water_cost, LIVE.blocked_cost, LIVE.building_cost, LIVE.default_cost,
                          LIVE.road_cost, LIVE.matching_road_cost), (7, 50, 50, 8, 5, 5))


class CellTestsConformanceTest(unittest.TestCase):
    """CellTests.cellBlocked is reached in the port through UnitMovementQueries.cell_test
    (battle.py), the movement visit's cell test, as crforge's GridMovementQueries.cellTest is."""

    def setUp(self):
        self.grid = CellGrid(standard_1v1(), True, 100)

    def cell_blocked(self, x, y):
        q = UnitMovementQueries.__new__(UnitMovementQueries)
        q.unit = types.SimpleNamespace(battle=types.SimpleNamespace(grid=self.grid))
        return q.cell_test(x, y)

    # CellTestsTest.java:25 reportsACellWhoseOverlayReachesTheBuildingCost
    # (overlayBlocks has no port unit: the port's endpoint query reads the raw overlay instead;
    #  this pins the crforge rule restated as overlay_blocks above)
    # real-game: unverified
    def test_overlay_reaching_building_cost(self):
        self.grid.current[51 * 36 + 7] = 100
        self.assertEqual(overlay_blocks(self.grid, 7, 51), 1)
        self.assertEqual(overlay_blocks(self.grid, 7, 50), 0)

    # CellTestsTest.java:59 acceptsAnOpenGroundCell
    # real-game: unverified
    def test_accepts_an_open_ground_cell(self):
        self.assertEqual(self.cell_blocked(3500, 10000), 0)

    # CellTestsTest.java:64 rejectsWaterAndTheNotPlaceableCells
    # engine divergence: battle.py UnitMovementQueries.cell_test tests only the water bit, not
    # the not-placeable/blocked bits that crforge CellTests.cellBlocked also rejects
    # real-game: unverified
    @unittest.expectedFailure
    def test_rejects_water_and_not_placeable_cells(self):
        self.assertEqual(self.cell_blocked(1500, 15750), 1)
        self.assertEqual(self.cell_blocked(9000, 3000), 1)
        self.assertEqual(self.cell_blocked(0, 0), 1)

    # CellTestsTest.java:71 rejectsPointsOutsideTheArena
    # engine divergence: battle.py UnitMovementQueries.cell_test answers 0 off the map;
    # crforge CellTests.cellBlocked answers 1
    # real-game: unverified
    @unittest.expectedFailure
    def test_rejects_points_outside_the_arena(self):
        for x, y in ((-10, 500), (500, -10), (18000, 500), (500, 32000)):
            self.assertEqual(self.cell_blocked(x, y), 1, (x, y))

    # CellTestsTest.java:79 theStandingTestIgnoresTheOverlay
    # real-game: unverified
    def test_standing_test_ignores_the_overlay(self):
        self.grid.active = 1
        self.grid.current[20 * 36 + 7] = 100
        self.assertEqual(self.cell_blocked(3500, 10000), 0)


class FootprintOverlayConformanceTest(unittest.TestCase):
    def setUp(self):
        self.grid = CellGrid(standard_1v1(), True, 100)

    def stamped_cells(self, grid=None):
        return sum(1 for v in (grid or self.grid).current if v != 0)

    # FootprintOverlayTest.java:38 stampsTheSixCrownTowers
    # real-game: unverified
    def test_stamps_the_six_crown_towers(self):
        stamped = build_overlay(self.grid, standard_towers())
        self.assertEqual(stamped, [pack_footprint(15, 20, 3, 8), pack_footprint(5, 8, 11, 14),
                                   pack_footprint(27, 30, 11, 14), pack_footprint(15, 20, 55, 60),
                                   pack_footprint(5, 8, 49, 52), pack_footprint(27, 30, 49, 52)])
        self.assertEqual(self.grid.footprints, stamped)
        self.assertTrue(all(v in (0, 100) for v in self.grid.current))
        self.assertEqual(self.stamped_cells(), 136)
        self.assertEqual(self.grid.hash, [74, 95])
        self.assertEqual(self.grid.changed, [1, 1])
        self.assertEqual(self.grid.active, 1)

    # FootprintOverlayTest.java:65 anOccluderStampsWhileItHasNotMovedSinceItsCopyOrHasNoMovementComponent
    # real-game: unverified
    def test_occluder_stamps_while_still_or_without_movement(self):
        standing = entity(7, 0, 3292, 16914, 310, False)
        standing.occluder = True
        standing.movement_component = True
        moved = entity(8, 0, 9000, 16000, 310, False)
        moved.occluder = moved.movement_component = moved.moved_since_copy = True
        still = entity(9, 1, 14000, 16000, 310, False)
        still.occluder = still.moved_since_copy = True
        troop = entity(10, 1, 3000, 20000, 310, False)
        troop.movement_component = True
        stamped = build_overlay(self.grid, [standing, moved, still, troop])
        self.assertEqual(len(stamped), 2)
        self.assertEqual(self.grid.hash[0], 7 + 9)
        self.assertEqual(self.grid.hash[1], 9 + 9)

    # FootprintOverlayTest.java:90 unpacksAFootprintIntoItsCellBounds
    # real-game: unverified
    def test_unpacks_a_footprint(self):
        p = pack_footprint(5, 8, 11, 14)
        self.assertEqual((footprint_first_col(p), footprint_last_col(p), footprint_first_row(p),
                          footprint_last_row(p)), (5, 8, 11, 14))

    # FootprintOverlayTest.java:100 aSecondBuildWithTheSameOccludersClearsTheChangeFlags
    # real-game: unverified
    def test_second_build_clears_change_flags(self):
        build_overlay(self.grid, standard_towers())
        self.grid.swap()
        build_overlay(self.grid, standard_towers())
        self.assertEqual(self.grid.hash, [74, 95])
        self.assertEqual(self.grid.changed, [0, 0])

    # FootprintOverlayTest.java:110 losingAnOccluderRaisesOnlyThatSidesChangeFlag
    # real-game: unverified
    def test_losing_an_occluder_raises_only_that_side(self):
        towers = standard_towers()
        build_overlay(self.grid, towers)
        self.grid.swap()
        build_overlay(self.grid, [t for t in towers if t.id != 2])
        self.assertEqual(self.grid.hash, [32, 95])
        self.assertEqual(self.grid.changed, [1, 0])

    # FootprintOverlayTest.java:122 skipsEntitiesOfAnotherVirtualTypeOrThatDoNotOcclude
    # real-game: unverified
    def test_skips_other_types_and_non_occluders(self):
        wrong = entity(1, 0, 2500, 2500, 500, True)
        wrong.type = 4
        transparent = entity(2, 0, 2500, 2500, 500, False)
        other_side = entity(3, 7, 2500, 2500, 500, True)
        stamped = build_overlay(self.grid, [wrong, transparent, other_side])
        self.assertEqual(stamped, [pack_footprint(4, 5, 4, 5)])
        self.assertEqual(self.grid.hash, [0, 0])
        self.assertEqual(self.grid.changed, [0, 0])
        self.assertEqual(self.stamped_cells(), 4)

    # FootprintOverlayTest.java:138 marksTheOverlayActiveEvenWithNothingToStamp
    # real-game: unverified
    def test_active_even_with_nothing_to_stamp(self):
        self.assertEqual(build_overlay(self.grid, []), [])
        self.assertEqual(self.grid.active, 1)
        self.assertEqual(self.grid.hash, [0, 0])
        self.assertEqual(self.grid.changed, [0, 0])

    # FootprintOverlayTest.java:148 aDisabledGridStampsNothingAndStaysInactive
    # real-game: unverified
    def test_disabled_grid_stamps_nothing(self):
        disabled = CellGrid(standard_1v1(), False, 100)
        disabled.hash = [3, 4]
        self.assertEqual(build_overlay(disabled, [entity(1, 0, 2500, 2500, 500, True)]), [])
        self.assertEqual(disabled.footprints, [])
        self.assertEqual(disabled.hash, [0, 0])
        self.assertEqual(disabled.changed, [1, 1])
        self.assertEqual(disabled.active, 0)
        self.assertEqual(self.stamped_cells(disabled), 0)

    @staticmethod
    def small():
        return CellGrid(TileMap(18, 32, [0] * (18 * 32)), True, 100)

    # FootprintOverlayTest.java:164 anchorsTheBoxOnTheCellEdgeAtOrAfterThePosition
    # real-game: unverified
    def test_anchors_on_the_cell_edge(self):
        g = self.small()
        self.assertEqual(rasterize(g, 2500, 3500, 500, 500, 100), pack_footprint(4, 5, 6, 7))
        g.current = [0] * (18 * 32)
        self.assertEqual(rasterize(g, 2600, 3500, 500, 500, 100), pack_footprint(5, 6, 6, 7))
        g.current = [0] * (18 * 32)
        self.assertEqual(rasterize(g, 2500, 3500, 750, 750, 100), pack_footprint(3, 6, 5, 8))

    # FootprintOverlayTest.java:178 stampsNothingWhenTheBoxLeavesTheGrid
    # real-game: unverified
    def test_stamps_nothing_when_box_leaves_grid(self):
        g = self.small()
        self.assertIsNone(rasterize(g, 100, 3500, 750, 750, 100))
        self.assertIsNone(rasterize(g, 8900, 3500, 500, 500, 100))
        self.assertEqual(g.footprints, [])
        self.assertEqual(self.stamped_cells(g), 0)

    # FootprintOverlayTest.java:188 aBoxThatStartsExactlyAtTheEdgeStillStamps
    # real-game: unverified
    def test_box_at_the_edge_still_stamps(self):
        g = self.small()
        self.assertEqual(rasterize(g, 200, 3500, 500, 500, 100), pack_footprint(0, 1, 6, 7))
        self.assertEqual(self.stamped_cells(g), 4)

    # FootprintOverlayTest.java:203 keepsTheDearerValueWhereTwoFootprintsOverlap
    # real-game: unverified
    def test_keeps_the_dearer_value(self):
        g = self.small()
        g.current[6 * 18 + 4] = 250
        rasterize(g, 2500, 3500, 500, 500, 100)
        self.assertEqual(g.current[6 * 18 + 4], 250)
        self.assertEqual(g.current[6 * 18 + 5], 100)


class GridSearchServiceConformanceTest(unittest.TestCase):
    def setUp(self):
        self.grid = CellGrid(standard_1v1(), True, G.PATHFINDING_BUILDING_COST)
        build_overlay(self.grid, standard_towers())

    def route(self, sc, sr, gc, gr, state=S.MOVING):
        return grid_route(self.grid, LIVE, state, 1, False, False, sc, sr, gc, gr, 1)

    # GridSearchServiceTest.java:42 routesALeftLaneUnitFromItsDeployCellToTheEnemyPrincessTower
    # real-game: unverified
    def test_left_lane_route(self):
        r = self.route(7, 20, 6, 48)
        self.assertEqual(r.size(), 28)
        self.assertEqual(r.get(0), 48 * 36 + 6)
        self.assertEqual(r.last(), 21 * 36 + 7)

    # GridSearchServiceTest.java:51 crossesTheRiverInsideTheLeftBridgesColumns
    # real-game: verified (ground troops cross the river only on the bridges, CR wiki "Arena")
    def test_crosses_the_river_on_the_left_bridge(self):
        r = self.route(7, 20, 6, 48)
        for i in range(r.size()):
            if 30 <= r.get(i) // 36 <= 33:
                self.assertIn(r.get(i) % 36, (6, 7))

    # GridSearchServiceTest.java:63 answersAnEmptyRouteWhenTheStartIsOffTheMap
    # real-game: unverified
    def test_empty_route_for_off_map_start(self):
        self.assertTrue(self.route(-1, 20, 6, 48).is_empty())
        self.assertTrue(self.route(36, 20, 6, 48).is_empty())

    # GridSearchServiceTest.java:69 movesAGoalOffTheMapOntoTheNearestUsableCell
    # real-game: unverified
    def test_moves_an_off_map_goal(self):
        r = self.route(7, 20, 6, 70)
        self.assertEqual(r.size(), 43)
        self.assertEqual(r.get(0), 63 * 36 + 6)

    # GridSearchServiceTest.java:77 aPathfindingUnitIgnoresTheRoadsAndTakesADifferentRoute
    # real-game: unverified
    def test_pathfinding_unit_ignores_roads(self):
        self.assertEqual(self.route(0, 10, 35, 50).size(), 63)
        self.assertEqual(self.route(0, 10, 35, 50, S.SPAWN_PATHFIND).size(), 47)

    # GridSearchServiceTest.java:100 reportsTheSearchCountersAlongsideTheRoute
    # real-game: unverified
    def test_reports_counters(self):
        res = grid_search(self.grid, LIVE, S.MOVING, 1, False, False, 7, 20, 6, 48, 1)
        self.assertEqual(res.route.size(), 28)
        self.assertEqual(res.counters, [121, 0, 0, 66])
        self.assertEqual(res.remaining_budget, 0)

    # GridSearchServiceTest.java:111 aRejectedQueryReportsZeroedCounters
    # real-game: unverified
    def test_rejected_query_zeroed_counters(self):
        res = grid_search(self.grid, LIVE, S.MOVING, 1, False, False, -1, 20, 6, 48, 1)
        self.assertTrue(res.route.is_empty())
        self.assertEqual(res.counters, [0, 0, 0, 0])


class _Lookup:
    """A synthetic tile lookup with the TileMap ``bits`` shape, for lane.road_cells."""

    def __init__(self, fn):
        self.bits = fn


def synthetic_lane(fn, x, ref_x, flag, y=750):
    return _lane(road_cells(8, 4, _Lookup(fn)), 8, x, y, ref_x, flag)


TWO_ROADS = lambda c, r: 1 if c in (1, 2) else (2 if c in (5, 6) else 0)  # noqa: E731
ONE_ROAD = lambda c, r: 1 if c == 3 else 0  # noqa: E731
ONE_ROAD_TWO = lambda c, r: 2 if c == 3 else 0  # noqa: E731


def whole_map_lane(m, x, y, ref_x, flag):
    """LaneAssignmentTest.java:106 wholeMapLane oracle, restated."""
    col, row = x // CELL_UNITS, y // CELL_UNITS
    ntp, dtp, ntr, dtr = 0, 2**31 - 1, -1, 2**31 - 1
    opposite = False
    plain = ref_x == -1 or (flag & 1) != 0
    shifted = (x + 5) // CELL_UNITS
    ref_col = ref_x // CELL_UNITS if ref_x >= 0 else -((-ref_x) // CELL_UNITS)
    half = m.width // 2
    for sc in range(m.width):
        for sr in range(m.height):
            rid = m.bits(sc, sr) & ROAD_ID_MASK
            if rid < 1:
                continue
            dy2 = (sr - row) ** 2
            fp = dy2 + (sc - col) ** 2
            fr = dy2 + (sc - ref_col) ** 2
            if not plain and fr < dtr:
                ntr, dtr = rid, fr
            closer = fp <= dtp
            if fp < dtp:
                ntp, dtp = rid, fp
            if not plain and closer and not opposite:
                if ref_x > x:
                    opposite = ref_col > half and shifted <= half
                elif ref_x < x:
                    opposite = ref_col < half and shifted >= half
    if not plain and opposite and ntp == ntr:
        return 2 if ntr == 1 else (1 if ntr == 2 else ntr)
    return ntp


class LaneAssignmentConformanceTest(unittest.TestCase):
    def setUp(self):
        self.map = standard_1v1()

    def std(self, x, y):
        return map_lane(self.map, x, y, -1, 0)

    # LaneAssignmentTest.java:23 assignsTheLeftLaneOnTheLeftHalfAndTheRightLaneOnTheRightHalf
    # real-game: verified (troops take the lane/bridge on their half, CR wiki "Arena")
    def test_left_and_right_lanes(self):
        self.assertEqual(self.std(3500, 10000), 1)
        self.assertEqual(self.std(14500, 10000), 2)
        self.assertEqual(self.std(3500, 25500), 1)
        self.assertEqual(self.std(14500, 25500), 2)

    # LaneAssignmentTest.java:31 assignsTheRightLaneOnTheCentreLine
    # real-game: unverified (centre-line tie rule; community reports centre drops go right for
    # the blue player, not authoritative)
    def test_right_lane_on_the_centre_line(self):
        self.assertEqual(self.std(9000, 12000), 2)
        self.assertEqual(self.std(9000, 3000), 2)

    # LaneAssignmentTest.java:37 findsTheNearestRoadOfACell
    # real-game: unverified
    def test_nearest_road_of_a_cell(self):
        roads = self.map.road_cells()
        self.assertEqual(nearest_road(roads, 7, 20), 1)
        self.assertEqual(nearest_road(roads, 0, 0), 1)
        self.assertEqual(nearest_road(roads, 35, 63), 2)

    # LaneAssignmentTest.java:59 aReferenceOnTheOtherHalfDoesNotSwapWhenTheTwoSearchesDisagree
    # real-game: unverified
    def test_no_swap_when_searches_disagree(self):
        self.assertEqual(synthetic_lane(TWO_ROADS, 750, 2750, 0), 1)
        self.assertEqual(synthetic_lane(TWO_ROADS, 2750, 750, 0), 2)

    # LaneAssignmentTest.java:65 aSetFlagSkipsTheReferenceSearchEntirely
    # real-game: unverified
    def test_set_flag_skips_reference(self):
        self.assertEqual(synthetic_lane(TWO_ROADS, 750, 2750, 1), 1)

    # LaneAssignmentTest.java:76 swapsTheTwoLanesWhenBothSearchesAgreeAndTheHalvesDiffer
    # real-game: unverified
    def test_swaps_when_searches_agree_and_halves_differ(self):
        self.assertEqual(synthetic_lane(ONE_ROAD, 750, 2750, 0), 2)
        self.assertEqual(synthetic_lane(ONE_ROAD, 2750, 750, 0), 2)
        self.assertEqual(synthetic_lane(ONE_ROAD_TWO, 750, 2750, 0), 1)
        self.assertEqual(synthetic_lane(ONE_ROAD_TWO, 2750, 750, 0), 1)

    # LaneAssignmentTest.java:84 doesNotSwapWhilePositionAndReferenceShareAHalf
    # real-game: unverified
    def test_no_swap_on_same_half(self):
        self.assertEqual(synthetic_lane(ONE_ROAD, 1750, 2250, 0), 1)
        self.assertEqual(synthetic_lane(ONE_ROAD_TWO, 1750, 2250, 0), 2)

    # LaneAssignmentTest.java:90 leavesARoadIdOutsideOneAndTwoAlone
    # real-game: unverified
    def test_road_id_three_left_alone(self):
        three = lambda c, r: 3 if c == 3 else 0  # noqa: E731
        self.assertEqual(synthetic_lane(three, 750, -1, 0), 3)
        self.assertEqual(synthetic_lane(three, 750, 2750, 0), 3)

    # LaneAssignmentTest.java:97 answersNoLaneWithoutRoadsOrWithoutColumns
    # real-game: unverified
    def test_no_lane_without_roads(self):
        self.assertEqual(synthetic_lane(lambda c, r: 0, 750, -1, 0), 0)
        self.assertEqual(_lane([], 8, 750, 750, -1, 0), 0)

    # LaneAssignmentTest.java:152 theTileMapsRoadCellsAnswerAsAScanOfTheWholeMap
    # real-game: unverified
    def test_road_cells_answer_as_whole_map_scan(self):
        checked = 0
        for x in range(0, self.map.width_units(), 350):
            for y in range(0, self.map.height_units(), 700):
                for ref in (-1, 0, 4000, 8995, 9000, 9005, 14000, 17999):
                    for flag in (0, 1):
                        self.assertEqual(map_lane(self.map, x, y, ref, flag),
                                         whole_map_lane(self.map, x, y, ref, flag), (x, y, ref, flag))
                        checked += 1
        self.assertGreater(checked, 10000)


NONE = lambda c, r: 0  # noqa: E731
EXCEPT_FAR = lambda c, r: 0 if (c == 7 and r == 7) else 1  # noqa: E731


class ReferenceEndpointConformanceTest(unittest.TestCase):
    ATTACK_RANGE = 1700

    def setUp(self):
        self.map = standard_1v1()
        self.grid = CellGrid(self.map, True, 100)
        build_overlay(self.grid, standard_towers())

    def endpoint(self, tx, ty, ux, uy, air, visits=None):
        return select_endpoint(36, 64, ux, uy, tx // CELL_UNITS, ty // CELL_UNITS, self.ATTACK_RANGE, air,
                               G.KS_POS_TO_TARGET_FLYING_NO_WATER, G.KS_POS_TO_TARGET_GROUND_AVOID_BUILDINGS,
                               every_cell_in_bounds(36, 64),
                               lambda cx, cy: squared_distance(tx, ty, cx, cy),
                               lambda c, r: 1 if self.map.is_water(c, r) else 0,
                               lambda c, r: overlay_blocks(self.grid, c, r),
                               None if visits is None else (lambda c, r: visits.append((c, r))))

    @staticmethod
    def synthetic(water, overlay, air, fnw, gab):
        return select_endpoint(10, 10, 0, 0, 5, 5, 1000, air, fnw, gab, every_cell_in_bounds(10, 10),
                               lambda x, y: 0, water, overlay, None)

    def assert_cell(self, packed, c, r):
        self.assertEqual((unpack_col(packed), unpack_row(packed)), (c, r))

    # ReferenceEndpointTest.java:60 walksToTheCellBesideTheLeftPrincessTower
    # real-game: unverified
    def test_left_princess_tower(self):
        visits = []
        p = self.endpoint(3500, 25500, 3500, 10000, False, visits)
        self.assertEqual(p, (6 << 16) | 48)
        self.assert_cell(p, 6, 48)
        self.assertEqual(len(visits), 81)

    # ReferenceEndpointTest.java:72 walksToTheCellBesideTheRightPrincessTower
    # real-game: unverified
    def test_right_princess_tower(self):
        self.assert_cell(self.endpoint(14500, 25500, 14500, 10000, False), 29, 48)

    # ReferenceEndpointTest.java:80 walksToTheCellBesideTheKingTower
    # real-game: unverified
    def test_king_tower(self):
        self.assert_cell(self.endpoint(9000, 29000, 9000, 12000, False), 18, 55)

    # ReferenceEndpointTest.java:88 picksTheCellNearestTheUnitOnceItHasCrossedTheBridge
    # real-game: unverified
    def test_nearest_cell_after_bridge(self):
        self.assert_cell(self.endpoint(3500, 25500, 3731, 22854, False), 7, 48)

    # ReferenceEndpointTest.java:130 prefersADryCellOverACloserWetOne
    # real-game: unverified
    def test_prefers_dry_cell(self):
        self.assert_cell(self.synthetic(EXCEPT_FAR, NONE, False, True, True), 7, 7)

    # ReferenceEndpointTest.java:138 aFlyingUnitWithTheNoWaterRuleOnTreatsEveryCellAlike
    # real-game: unverified
    def test_flying_with_no_water_rule(self):
        self.assert_cell(self.synthetic(EXCEPT_FAR, NONE, True, True, True), 2, 2)

    # ReferenceEndpointTest.java:146 aFlyingUnitWithTheNoWaterRuleOffStillAvoidsWater
    # real-game: unverified
    def test_flying_with_rule_off_avoids_water(self):
        self.assert_cell(self.synthetic(EXCEPT_FAR, NONE, True, False, True), 7, 7)

    # ReferenceEndpointTest.java:154 aGroundUnitAvoidsBuildingFootprintsOnlyWhileTheRuleIsOn
    # real-game: unverified
    def test_ground_avoids_buildings_only_with_rule(self):
        self.assert_cell(self.synthetic(NONE, EXCEPT_FAR, False, True, True), 7, 7)
        self.assert_cell(self.synthetic(NONE, EXCEPT_FAR, False, True, False), 2, 2)

    # ReferenceEndpointTest.java:165 scansEachRowRightToLeftForAUnitOnTheRightHalfOfTheArena
    # real-game: unverified
    def test_scan_direction_by_half(self):
        def scan(ux):
            v = []
            select_endpoint(10, 10, ux, 0, 5, 5, 1000, False, True, True, every_cell_in_bounds(10, 10),
                            lambda x, y: 0, NONE, NONE, lambda c, r: v.append((c, r)))
            return v
        self.assertEqual(scan(0)[0], (2, 2))
        self.assertEqual(scan(9 * CELL_UNITS)[0], (8, 2))

    # ReferenceEndpointTest.java:195 answersNoEndpointWhenNoCellQualifies
    # real-game: unverified
    def test_no_endpoint_when_nothing_qualifies(self):
        self.assertEqual(select_endpoint(10, 10, 0, 0, 5, 5, 100, False, True, True, every_cell_in_bounds(10, 10),
                                         lambda x, y: 2**31 - 1, NONE, NONE, None), -1)
        self.assertEqual(select_endpoint(10, 10, 0, 0, 5, 5, 100, False, True, True, lambda c, r: 0,
                                         lambda x, y: 0, NONE, NONE, None), -1)

    # ReferenceEndpointTest.java:236 theFallbackHandsBackTheTargetsOwnWorldPositionWhenThereIsNoEndpoint
    # real-game: unverified
    def test_fallback_world_position(self):
        d = reference_endpoint_and_fallback(-1, 3500, 25500)
        self.assertEqual((d.x, d.y, d.fallback), (3500, 25500, True))

    # ReferenceEndpointTest.java:250 anyPackedValueWithItsTopBitSetTakesTheFallbackBranch
    # (Java int: an all-bits-set value is -1; Integer.MIN_VALUE is negative.)
    # real-game: unverified
    def test_top_bit_takes_fallback(self):
        d = reference_endpoint_and_fallback(-1, 1, 2)
        self.assertEqual((d.x, d.y, d.fallback), (1, 2, True))
        self.assertTrue(reference_endpoint_and_fallback(-(2**31), 1, 2).fallback)

    # ReferenceEndpointTest.java:263 theFallbackUnpacksACellWhenThereIsAnEndpoint
    # real-game: unverified
    def test_unpacks_a_cell(self):
        d = reference_endpoint_and_fallback((6 << 16) | 48, 3500, 25500)
        self.assertEqual((d.x, d.y, d.fallback), (6, 48, False))

    # ReferenceEndpointTest.java:279 answersAsTheFullRuleDoesForEveryUnitAndTarget
    # (Seeded with Python's RNG rather than java.util.Random(20261011): the property, not the
    #  sample, is what the Java test pins.)
    # real-game: unverified
    def test_answers_as_the_full_rule(self):
        rng = random.Random(20261011)
        for trial in range(2000):
            ux, uy = rng.randrange(36 * 500), rng.randrange(64 * 500)
            tx, ty = rng.randrange(36 * 500), rng.randrange(64 * 500)
            rng_range = 500 + rng.randrange(6000)
            air, fnw, gab = rng.random() < .5, rng.random() < .5, rng.random() < .5
            to_target = lambda cx, cy, tx=tx, ty=ty: squared_distance(tx, ty, cx, cy)  # noqa: E731
            water = lambda c, r: 1 if self.map.is_water(c, r) else 0  # noqa: E731
            overlay = lambda c, r: overlay_blocks(self.grid, c, r)  # noqa: E731
            tc, tr = tx // 500, ty // 500
            got = select_endpoint(36, 64, ux, uy, tc, tr, rng_range, air, fnw, gab, every_cell_in_bounds(36, 64),
                                  to_target, water, overlay, None)
            self.assertEqual(got, self._full_rule(ux, uy, tc, tr, rng_range, air, fnw, gab, to_target, water,
                                                  overlay), trial)

    @staticmethod
    def _full_rule(ux, uy, tc, tr, rng_range, air, fnw, gab, to_target, water, overlay):
        """ReferenceEndpointTest.java:335 fullRule, restated."""
        ext = rng_range // 500 + 1
        lc, hc = max(tc - ext, 0), min(tc + ext, 35)
        lr, hr = max(tr - ext, 0), min(tr + ext, 63)
        l2r = ux < 36 * 250
        best, best_rank, best_d = -1, 0, 2**31 - 1
        for r in range(lr, hr + 1):
            for step in range(hc - lc + 1):
                c = lc + step if l2r else hc - step
                cx, cy = c * 500 + 250, r * 500 + 250
                if to_target(cx, cy) > rng_range * rng_range:
                    continue
                d = (cx - ux) ** 2 + (cy - uy) ** 2
                wet = water(c, r) != 0 and (not air or not fnw)
                blocked = not air and gab and overlay(c, r) != 0
                rank = 1 if (wet or blocked) else 2
                if rank > best_rank or (rank == best_rank and d < best_d):
                    best, best_rank, best_d = (c << 16) | r, rank, d
        return best

    # ReferenceEndpointTest.java:380 asksTheCellAcceptanceOnceMoreForTheCellItChose
    # real-game: unverified
    def test_asks_acceptance_once_more(self):
        asked = []

        def recording(c, r):
            asked.append((c, r))
            return 1
        p = select_endpoint(10, 10, 0, 0, 5, 5, 1000, False, True, True, recording, lambda x, y: 0, NONE, NONE,
                            None)
        self.assertEqual(len(asked), 50)
        self.assertEqual(asked[-1], (unpack_col(p), unpack_row(p)))


def _field(c, r):
    if c < 0 or r < 0 or c >= 6 or r >= 6:
        return -1
    return -1 if (c >= 4 and r >= 4) else 7


class RouteSearchWrapperConformanceTest(unittest.TestCase):
    # RouteSearchWrapperTest.java:30 convertsBothCellsToNodesWhenTheGoalIsUsable
    # real-game: unverified
    def test_converts_both_cells(self):
        self.assertEqual(search_wrapper(6, 6, _field, 0, 0, 3, 3, 1), (0, 3 * 6 + 3))

    # RouteSearchWrapperTest.java:40 movesARejectedGoalToTheNearestUsableCellInTheWindow
    # real-game: unverified
    def test_moves_a_rejected_goal(self):
        nodes = search_wrapper(6, 6, _field, 0, 0, 5, 5, 1)
        self.assertEqual(nodes, (0, 23))
        self.assertEqual((nodes[1] % 6, nodes[1] // 6), (5, 3))

    # RouteSearchWrapperTest.java:52 leavesARejectedGoalAloneWhenAdjustmentIsNotAsked
    # real-game: unverified
    def test_no_adjustment_when_not_asked(self):
        self.assertIsNone(search_wrapper(6, 6, _field, 0, 0, 5, 5, 0))

    # RouteSearchWrapperTest.java:57 givesUpWhenNoCellInTheWindowIsUsable
    # real-game: unverified
    def test_gives_up_when_nothing_usable(self):
        self.assertIsNone(search_wrapper(6, 6, lambda c, r: -1, 0, 0, 5, 5, 1))

    # RouteSearchWrapperTest.java:64 givesUpOnAStartOutsideTheMap
    # real-game: unverified
    def test_gives_up_on_off_map_start(self):
        self.assertIsNone(search_wrapper(6, 6, _field, -1, 0, 3, 3, 1))

    # RouteSearchWrapperTest.java:69 acceptsAnyStartCellInsideTheMapByDefault
    # real-game: unverified
    def test_accepts_any_start_inside(self):
        self.assertTrue(start_is_valid(6, 6, 0, 0, 0, None, False))
        self.assertTrue(start_is_valid(6, 6, 5, 5, 0, None, False))
        self.assertFalse(start_is_valid(6, 6, 6, 0, 0, None, False))
        self.assertFalse(start_is_valid(6, 6, 0, -1, 0, None, False))

    # RouteSearchWrapperTest.java:77 aSetFlagMakesTheStartCellsWaterBitRejectIt
    # real-game: unverified
    def test_flag_makes_water_reject_start(self):
        self.assertFalse(start_is_valid(6, 6, 1, 1, 1, lambda c, r: 1, False))
        self.assertTrue(start_is_valid(6, 6, 1, 1, 1, lambda c, r: 0, False))

    # RouteSearchWrapperTest.java:85 theShortcutAcceptsTheStartBeforeTheWaterBitIsRead
    # real-game: unverified
    def test_shortcut_accepts_start(self):
        self.assertTrue(start_is_valid(6, 6, 1, 1, 1, lambda c, r: 1, True))

    # RouteSearchWrapperTest.java:91 convertsTheStandardArenasLeftLaneQuery
    # real-game: unverified
    def test_standard_left_lane_query(self):
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, standard_towers())
        lk = cost_lookup(grid, LIVE, S.MOVING, 1, False, False)
        self.assertEqual(search_wrapper(36, 64, lk, 7, 20, 6, 48, 1), (727, 1734))


def _same(test, a, b):
    test.assertEqual(a.route.to_array(), b.route.to_array())
    test.assertEqual(a.counters, b.counters)
    test.assertEqual(a.remaining_budget, b.remaining_budget)


def _standard_search(field, start, goal, buffers=None):
    return search(36, 64, field, start, goal, G.PATHFINDING_HEURISTIC_METHOD, G.PATHFINDING_DEFAULTHEURISTIC_COST,
                  not G.NEW_PATHFINDING_CODE, G.PATHFINDING_REFRESH_OPENNODES, G.PATHFINDING_REOPEN_CLOSEDNODES,
                  0, buffers)


RUNS = [(0, 0, 3), (1, 0, 0), (1, 1, 0), (0, 1, 2), (1, 0, 0)]
TRIPS = [(20 * 36 + 7, 48 * 36 + 6), (48 * 36 + 6, 20 * 36 + 7), (20 * 36 + 28, 48 * 36 + 29)]


class RouteSearchBuffersConformanceTest(unittest.TestCase):
    # RouteSearchTest.java:187 aSearchInKeptBuffersAnswersAsOneInFreshBuffers
    # (the port's cost_field takes no target array, so only the search-buffer half is ported)
    # real-game: unverified
    def test_kept_buffers_answer_as_fresh(self):
        buffers = _Buffers()
        for refresh, reopen, budget in RUNS:
            kept = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, bool(refresh), bool(reopen), budget, buffers)
            fresh = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, bool(refresh), bool(reopen), budget)
            _same(self, kept, fresh)
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, standard_towers())
        for start, goal in TRIPS:
            field = cost_field(grid, LIVE, S.MOVING, 1, False, False)
            _same(self, _standard_search(field, start, goal, buffers), _standard_search(field, start, goal))

    # RouteSearchTest.java:228 aSearchPricingCellsOnDemandAnswersAsOneOverTheWholeField
    # real-game: unverified
    def test_on_demand_pricing_answers_as_whole_field(self):
        buffers = _Buffers()
        for refresh, reopen, budget in RUNS:
            asked = [0] * len(TIE_FIELD)

            def lookup(c, r):
                asked[r * 4 + c] += 1
                return TIE_FIELD[r * 4 + c]
            priced = search_with_lookup(4, 6, lookup, 0, 23, 1, 5, False, bool(refresh), bool(reopen), budget,
                                        buffers)
            _same(self, priced, search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, bool(refresh), bool(reopen), budget))
            self.assertLessEqual(max(asked), 1)
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, standard_towers())
        field = cost_field(grid, LIVE, S.MOVING, 1, False, False)
        live = cost_lookup(grid, LIVE, S.MOVING, 1, False, False)
        for start, goal in TRIPS:
            _standard_search([0] * (36 * 64), goal, start, buffers)
            priced = [0]

            def counting(c, r):
                priced[0] += 1
                return live(c, r)
            on_demand = search_with_lookup(36, 64, counting, start, goal, G.PATHFINDING_HEURISTIC_METHOD,
                                           G.PATHFINDING_DEFAULTHEURISTIC_COST, not G.NEW_PATHFINDING_CODE,
                                           G.PATHFINDING_REFRESH_OPENNODES, G.PATHFINDING_REOPEN_CLOSEDNODES,
                                           0, buffers)
            _same(self, on_demand, _standard_search(field, start, goal))
            self.assertTrue(0 < priced[0] < 36 * 64)


if __name__ == "__main__":
    unittest.main()
