"""Tests for the grid/routing layer, with the expected values of crforge's own tests.

The route-search and heap expectations are copied from
crforge core/src/test/java/org/crforge/core/pathfinding/grid/RouteSearchTest.java and
RouteSearchHeapTest.java @ 1f4243c4aec474199ba83edc329b651686c350c6, so a passing
run here means the port reproduces the reference tick for tick on these cases.
"""

import os
import sys
import random
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import fixedmath
from crsim import globals as G
from crsim import state as S
from crsim.cell_costs import cell_cost, cost_field, standard as standard_costs
from crsim.cell_grid import CellGrid
from crsim.fixedmath import div, i32, isqrt
from crsim.footprint_overlay import build_overlay, pack_footprint, rasterize
from crsim.grid_search import search_wrapper
from crsim.lane import lane as lane_of
from crsim.reference_endpoint import (every_cell_in_bounds, reference_endpoint_and_fallback, select_endpoint,
                                      select_endpoint_in_bounds, unpack_col, unpack_row)
from crsim.relocation import relocate, unpack_x, unpack_y
from crsim.route import Route
from crsim.route_search import RouteSearchHeap, heuristic, search
from crsim.tilemap import CELL_UNITS, standard_1v1

TIE_FIELD = [5, 5, 5, 100,
             7, 5, 100, 5,
             7, 7, 5, 5,
             100, 7, 7, 5,
             100, 5, 5, 7,
             7, 5, 7, 5]


def _standard_towers():
    """The six crown towers, as crforge's StandardTowers fixture builds them."""
    arena_length = 64 * CELL_UNITS
    towers = []

    def tower(tid, side, name, x, y, radius, king):
        return types.SimpleNamespace(
            id=tid, side=side, name="%s_%d" % (name, side), x=x,
            y=y if side == 0 else arena_length - y, collision_radius=radius,
            crown_tower=True, king_candidate=1 if king else 0, building=True,
            type=5, occludes_cells=lambda: True,
        )

    for side in range(2):
        towers.append(tower(len(towers) + 1, side, "KingTower", 9000, 3000, 1400, True))
        towers.append(tower(len(towers) + 1, side, "PrincessTowerLeft", 3500, 6500, 1000, False))
        towers.append(tower(len(towers) + 1, side, "PrincessTowerRight", 14500, 6500, 1000, False))
    return towers


class HeuristicTest(unittest.TestCase):
    def test_combines_the_axes_according_to_the_method(self):
        self.assertEqual(heuristic(3, 4, 1, False), 52)
        self.assertEqual(heuristic(3, 4, 2, False), 52)
        self.assertEqual(heuristic(3, 4, 0, False), 40)
        self.assertEqual(heuristic(3, 4, 3, False), 50)

    def test_accumulated_mode_uses_the_longer_axis_alone(self):
        self.assertEqual(heuristic(3, 4, 1, True), 40)
        self.assertEqual(heuristic(3, 4, 3, True), 40)

    def test_axes_are_distances_regardless_of_sign(self):
        self.assertEqual(heuristic(-3, -4, 1, False), 52)
        self.assertEqual(heuristic(-3, -4, 3, False), 50)

    def test_unknown_method_is_rejected(self):
        with self.assertRaises(ValueError):
            heuristic(1, 1, 4, False)


class HeapTest(unittest.TestCase):
    def test_insertion_stops_at_the_first_parent_that_is_not_dearer(self):
        priority = [10, 10, 10, 5]
        heap = RouteSearchHeap(priority, 4)
        heap.add(0)
        heap.add(1)
        heap.add(2)
        self.assertEqual(heap.nodes(), [0, 1, 2])
        heap.add(3)
        self.assertEqual(heap.nodes(), [3, 0, 2, 1])

    def test_removal_promotes_the_right_child_when_both_children_tie(self):
        priority = [20, 10, 10, 30, 30, 30, 30]
        heap = RouteSearchHeap(priority, 7)
        for node in range(7):
            heap.append(node)
        self.assertEqual(heap.pop(), 0)
        self.assertEqual(heap.nodes(), [2, 1, 6, 3, 4, 5])

    def test_finds_a_node_by_linear_scan(self):
        heap = RouteSearchHeap([5, 6, 7], 3)
        heap.add(0)
        heap.add(1)
        heap.add(2)
        self.assertEqual(heap.index_of(2), 2)
        self.assertEqual(heap.index_of(0), 0)

    def test_asking_for_a_missing_node_is_refused(self):
        heap = RouteSearchHeap([5, 6, 7], 3)
        heap.add(0)
        with self.assertRaises(RuntimeError):
            heap.index_of(2)

    def test_single_node_heap_empties_on_one_pop(self):
        heap = RouteSearchHeap([1], 1)
        heap.add(0)
        self.assertEqual(heap.pop(), 0)
        self.assertTrue(heap.is_empty())
        self.assertEqual(heap.size(), 0)

    def test_pops_in_priority_order(self):
        heap = RouteSearchHeap([3, 2, 1], 3)
        heap.add(0)
        heap.add(1)
        heap.add(2)
        self.assertEqual(heap.size(), 3)
        self.assertEqual(heap.pop(), 2)
        self.assertEqual(heap.pop(), 1)
        self.assertEqual(heap.pop(), 0)
        self.assertTrue(heap.is_empty())


class RouteSearchTest(unittest.TestCase):
    def test_breaks_priority_ties_the_same_way_the_standard_game_does(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, True, False, 0)
        self.assertEqual(result.route.to_array(), [23, 18, 14, 10, 5])
        self.assertEqual(result.counters, [20, 3, 0, 13])

    def test_leaving_open_nodes_alone_changes_the_route(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, False, False, 0)
        self.assertEqual(result.route.to_array(), [23, 19, 15, 10, 5])
        self.assertEqual(result.counters, [19, 0, 0, 12])

    def test_reopening_closed_nodes_changes_nothing_when_none_would_be_reopened(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, True, True, 0)
        self.assertEqual(result.route.to_array(), [23, 18, 14, 10, 5])
        self.assertEqual(result.counters, [20, 3, 0, 13])

    def test_accumulated_mode_carries_the_weighted_cost_into_the_next_step(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 1, 5, True, True, False, 0)
        self.assertEqual(result.route.to_array(), [23, 18, 14, 10, 5])
        self.assertEqual(result.counters, [23, 5, 0, 10])

    def test_straight_line_heuristic_visits_a_different_set_of_nodes(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 3, 5, False, True, False, 0)
        self.assertEqual(result.route.to_array(), [23, 18, 14, 10, 5])
        self.assertEqual(result.counters, [21, 6, 0, 13])

    def test_positive_budget_stops_the_search_and_leaves_no_route(self):
        result = search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, True, False, 3)
        self.assertTrue(result.route.is_empty())
        self.assertEqual(result.counters, [15, 0, 0, 12])
        self.assertEqual(result.remaining_budget, 0)

    def test_budget_zero_is_unlimited_and_negative_is_handed_back(self):
        self.assertEqual(search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, True, False, 0).remaining_budget, 0)
        self.assertEqual(search(4, 6, TIE_FIELD, 0, 23, 1, 5, False, True, False, -5).remaining_budget, -5)

    def test_start_with_nowhere_to_go_keeps_itself_as_the_route(self):
        result = search(1, 1, [7], 0, 0, 1, 5, False, True, False, 0)
        self.assertEqual(result.route.to_array(), [0])
        self.assertEqual(result.counters, [0, 0, 0, 0])

    def test_unreachable_goal_leaves_an_empty_route(self):
        split = [7, -1, 7,
                 7, -1, 7,
                 7, -1, 7]
        result = search(3, 3, split, 0, 2, 1, 5, False, True, False, 0)
        self.assertTrue(result.route.is_empty())
        self.assertEqual(result.counters, [2, 0, 0, 1])

    def test_walks_the_left_lane_to_the_enemy_princess_tower_on_the_standard_arena(self):
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, _standard_towers())
        field = cost_field(grid, standard_costs(), S.MOVING, 1, False, False)
        result = search(
            36, 64, field,
            20 * 36 + 7, 48 * 36 + 6,
            G.PATHFINDING_HEURISTIC_METHOD,
            G.PATHFINDING_DEFAULTHEURISTIC_COST,
            not G.NEW_PATHFINDING_CODE,
            G.PATHFINDING_REFRESH_OPENNODES,
            G.PATHFINDING_REOPEN_CLOSEDNODES,
            0,
        )
        self.assertEqual(result.route.size(), 28)
        self.assertEqual(result.route.get(0), 48 * 36 + 6)
        self.assertEqual(result.route.last(), 21 * 36 + 7)
        cells = [(n % 36, n // 36) for n in result.route.to_array()]
        self.assertEqual(cells[:3], [(6, 48), (7, 47), (7, 46)])
        self.assertEqual(cells[-2:], [(7, 22), (7, 21)])
        for col, row in cells:
            if 30 <= row <= 33:
                self.assertTrue(6 <= col <= 7, "river crossed outside the left bridge: %r" % ((col, row),))
        self.assertEqual(result.counters, [121, 0, 0, 66])


class RouteTest(unittest.TestCase):
    def test_is_stored_goal_first_and_consumed_from_the_back(self):
        route = Route.of(5, 4, 3)
        self.assertEqual(route.get(0), 5)
        self.assertEqual(route.last(), 3)
        self.assertEqual(route.pop(), 3)
        self.assertEqual(route.to_array(), [5, 4])
        self.assertEqual(route.size(), 2)

    def test_copy_is_independent(self):
        route = Route.of(1, 2, 3)
        copy = route.copy()
        copy.pop()
        self.assertEqual(route.to_array(), [1, 2, 3])
        self.assertEqual(copy.to_array(), [1, 2])


class TileMapTest(unittest.TestCase):
    def setUp(self):
        self.map = standard_1v1()

    def test_size(self):
        self.assertEqual((self.map.width, self.map.height), (36, 64))
        self.assertEqual((self.map.width_units(), self.map.height_units()), (18000, 32000))

    def test_water_is_the_four_rows_around_the_bridge(self):
        rows = [r for r in range(64) if any(self.map.is_water(c, r) for c in range(36))]
        self.assertEqual(rows, [30, 31, 32, 33])

    def test_bridge_columns_carry_the_lane_ids(self):
        self.assertEqual(self.map.road_id(6, 31), 1)
        self.assertEqual(self.map.road_id(7, 31), 1)
        self.assertEqual(self.map.road_id(28, 31), 2)
        self.assertEqual(self.map.road_id(29, 31), 2)
        self.assertFalse(self.map.is_water(6, 31))
        self.assertFalse(self.map.is_water(28, 31))
        self.assertTrue(self.map.is_water(18, 31))

    def test_king_footprints_are_not_placeable(self):
        for row in range(3, 9):
            for col in range(15, 21):
                self.assertTrue(self.map.is_not_placeable(col, row), (col, row))
                self.assertTrue(self.map.is_not_placeable(col, 63 - row), (col, 63 - row))

    def test_arena_corners_are_not_placeable(self):
        for row in (0, 1, 62, 63):
            self.assertTrue(self.map.is_not_placeable(0, row), row)
            self.assertTrue(self.map.is_not_placeable(35, row), row)
        for row in (28, 29, 34, 35):
            self.assertTrue(self.map.is_not_placeable(0, row), row)
            self.assertTrue(self.map.is_not_placeable(35, row), row)

    def test_only_lane_ids_one_and_two_exist(self):
        self.assertEqual({self.map.road_id(c, r) for r in range(64) for c in range(36) if self.map.road_id(c, r)}, {1, 2})


class CellCostTest(unittest.TestCase):
    def test_water_costs_the_blocked_weight_for_a_ground_unit(self):
        costs = standard_costs()
        self.assertEqual(cell_cost(36, 64, 18, 31, 32, costs, True, False, False, S.MOVING, 0, False, 0), 50)

    def test_matching_road_is_cheaper_than_the_other_lane(self):
        costs = standard_costs()
        self.assertEqual(cell_cost(36, 64, 6, 31, 1, costs, True, False, False, S.MOVING, 1, False, 0), 5)
        self.assertEqual(cell_cost(36, 64, 28, 31, 2, costs, True, False, False, S.MOVING, 1, False, 0), 5)
        self.assertEqual(cell_cost(36, 64, 18, 20, 0, costs, True, False, False, S.MOVING, 1, False, 0), 8)

    def test_off_the_map_is_rejected(self):
        self.assertEqual(cell_cost(36, 64, -1, 0, 0, standard_costs(), True, False, False, S.MOVING, 0, False, 0), -1)
        self.assertEqual(cell_cost(36, 64, 36, 0, 0, standard_costs(), True, False, False, S.MOVING, 0, False, 0), -1)


class LaneTest(unittest.TestCase):
    def setUp(self):
        self.map = standard_1v1()

    def test_bridge_cells_report_their_lane(self):
        self.assertEqual(lane_of(self.map, 6 * 500 + 250, 31 * 500 + 250, -1, 0), 1)
        self.assertEqual(lane_of(self.map, 28 * 500 + 250, 31 * 500 + 250, -1, 0), 2)

    def test_position_on_the_centre_line_takes_the_nearest_road(self):
        # Cell (17, 20) is between the lanes; the nearest road cells are 8 cells to either side,
        # and the left lane is reached first in scan order.
        self.assertEqual(lane_of(self.map, 17 * 500 + 250, 20 * 500 + 250, -1, 0), 1)

    def test_reference_on_the_far_half_swaps_to_the_far_lane(self):
        # A unit near the centre line (nearest lane 2) with a reference further right: the two
        # searches agree on lane 2 and lie on opposite halves, so the unit takes the far lane.
        x = 18 * 500 + 250
        y = 20 * 500 + 250
        self.assertEqual(lane_of(self.map, x, y, 19 * 500 + 250, 0), 1)

    def test_reference_that_disagrees_does_not_swap(self):
        # The unit near the centre line is nearest lane 2, but a reference on the left half is
        # nearest lane 1, so the searches disagree and the unit keeps its own lane.
        x = 18 * 500 + 250
        y = 20 * 500 + 250
        self.assertEqual(lane_of(self.map, x, y, 17 * 500 + 250, 0), 2)

    def test_flag_ignores_the_reference(self):
        x = 6 * 500 + 250
        y = 31 * 500 + 250
        self.assertEqual(lane_of(self.map, x, y, 30 * 500 + 250, 1), 1)


class RelocationTest(unittest.TestCase):
    def test_a_dry_point_is_only_clamped(self):
        map_ = standard_1v1()
        packed = relocate(36, 64, 9000, 6000, -1, lambda c, r: 1 if map_.is_water(c, r) else 0)
        self.assertEqual((unpack_x(packed), unpack_y(packed)), (9000, 6000))

    def test_a_point_in_the_river_moves_to_dry_land(self):
        map_ = standard_1v1()
        packed = relocate(36, 64, 9000, 16000, -1, lambda c, r: 1 if map_.is_water(c, r) else 0)
        x, y = unpack_x(packed), unpack_y(packed)
        self.assertFalse(map_.is_water(x // 500, y // 500), (x, y))

    def test_a_reference_below_keeps_the_point_on_the_lower_side(self):
        map_ = standard_1v1()
        packed = relocate(36, 64, 9000, 16000, 20000, lambda c, r: 1 if map_.is_water(c, r) else 0)
        x, y = unpack_x(packed), unpack_y(packed)
        self.assertGreaterEqual(y, 16000)
        self.assertFalse(map_.is_water(x // 500, y // 500), (x, y))

    def test_a_reference_above_keeps_the_point_on_the_upper_side(self):
        map_ = standard_1v1()
        packed = relocate(36, 64, 9000, 16000, 12000, lambda c, r: 1 if map_.is_water(c, r) else 0)
        x, y = unpack_x(packed), unpack_y(packed)
        self.assertLessEqual(y, 16000)
        self.assertFalse(map_.is_water(x // 500, y // 500), (x, y))


class ReferenceEndpointTest(unittest.TestCase):
    def test_picks_a_cell_within_range_of_the_target(self):
        def distance(cx, cy):
            return (cx - 5000) * (cx - 5000) + (cy - 5000) * (cy - 5000)

        packed = select_endpoint(
            36, 64, 1000, 1000, 10, 10, 5000, False, True, True,
            lambda c, r: 1 if 0 <= c < 36 and 0 <= r < 64 else 0,
            distance,
            lambda c, r: 0,
            lambda c, r: 0,
        )
        self.assertGreaterEqual(packed, 0)
        col, row = unpack_col(packed), unpack_row(packed)
        centre = (col * 500 + 250, row * 500 + 250)
        self.assertLessEqual(distance(*centre), 5000 * 5000)

    def test_no_endpoint_falls_back_to_the_target_world_position(self):
        dest = reference_endpoint_and_fallback(-1, 1234, 5678)
        self.assertTrue(dest.fallback)
        self.assertEqual((dest.x, dest.y), (1234, 5678))


    def test_the_in_bounds_scan_answers_as_the_full_scan(self):
        rng = random.Random(5)
        for _ in range(3000):
            width, height = rng.choice(((36, 64), (rng.randrange(1, 30), rng.randrange(1, 30))))
            # Coarse positions make equal distances, whose winner is the first cell scanned.
            unit_x, unit_y, target_x, target_y = (
                rng.randrange(-1, size * 2 + 2) * 250 + rng.choice((0, 0, 1, 77))
                for size in (width, height, width, height))
            target_x = min(max(target_x, 0), width * 500 - 1)
            target_y = min(max(target_y, 0), height * 500 - 1)
            reach = rng.choice((0, 500, 1200, 5000, 7500))
            share = rng.choice((0, 0.2, 0.6, 1))
            bits = [32 if rng.random() < share else 0 for _ in range(width * height)]
            overlay = [100 if rng.random() < share else 0 for _ in range(width * height)]
            avoiding, no_water, around = (rng.random() < 0.5 for _ in range(3))
            full = select_endpoint(
                width, height, unit_x, unit_y, target_x // 500, target_y // 500, reach,
                avoiding, no_water, around, every_cell_in_bounds(width, height),
                lambda x, y: (x - target_x) ** 2 + (y - target_y) ** 2,
                lambda col, row: (bits[row * width + col] >> 5) & 1,
                lambda col, row: overlay[row * width + col])
            self.assertEqual(select_endpoint_in_bounds(
                width, height, unit_x, unit_y, target_x // 500, target_y // 500, reach,
                not avoiding or not no_water, not avoiding and around, target_x, target_y,
                bits, width, overlay, width), full)


class SearchWrapperTest(unittest.TestCase):
    def test_an_unusable_goal_moves_to_the_nearest_usable_cell(self):
        # A 3x3 map whose centre is water; asking for the centre with adjust=1 lands beside it.
        def cost(col, row):
            if not (0 <= col < 3 and 0 <= row < 3):
                return -1
            return -1 if (col, row) == (1, 1) else 7

        nodes = search_wrapper(3, 3, cost, 0, 0, 1, 1, 1)
        self.assertIsNotNone(nodes)
        self.assertNotEqual(nodes[1], 1 * 3 + 1)

    def test_an_off_map_goal_without_adjust_is_refused(self):
        def cost(col, row):
            if not (0 <= col < 3 and 0 <= row < 3):
                return -1
            return 7

        self.assertIsNone(search_wrapper(3, 3, cost, 0, 0, 5, 5, 0))

    def test_an_off_map_start_is_refused(self):
        self.assertIsNone(search_wrapper(3, 3, lambda c, r: 7, -1, 0, 1, 1, 1))


class FixedMathTest(unittest.TestCase):
    def test_isqrt_is_the_exact_floor_root(self):
        for n in (0, 1, 2, 3, 4, 15, 16, 17, 24, 25, 26, 99, 100, 101, 1023, 1024, 1025, 123456789):
            r = isqrt(n)
            self.assertLessEqual(r * r, n)
            self.assertGreater((r + 1) * (r + 1), n)

    def test_div_truncates_toward_zero(self):
        self.assertEqual(div(-7, 2), -3)
        self.assertEqual(div(7, -2), -3)
        self.assertEqual(div(-7, -2), 3)
        self.assertEqual(div(7, 2), 3)

    def test_i32_wraps(self):
        self.assertEqual(i32(0xFFFFFFFF), -1)
        self.assertEqual(i32(0x80000000), -0x80000000)
        self.assertEqual(i32(0x7FFFFFFF), 0x7FFFFFFF)

    def test_sine_and_angle_tables(self):
        self.assertEqual(fixedmath.sine1024(0), 0)
        self.assertEqual(fixedmath.sine1024(90), 1024)
        self.assertEqual(fixedmath.sine1024(180), 0)
        self.assertEqual(fixedmath.sine1024(270), -1024)
        self.assertEqual(fixedmath.sine1024(-90), -1024)
        self.assertEqual(fixedmath.angle_of_vector(1, 0), 0)
        self.assertEqual(fixedmath.angle_of_vector(0, 1), 90)
        self.assertEqual(fixedmath.angle_of_vector(-1, 0), 180)
        self.assertEqual(fixedmath.angle_of_vector(0, -1), 270)
        self.assertEqual(fixedmath.angle_of_vector(0, 0), 0)


class FootprintOverlayTest(unittest.TestCase):
    def test_pack_and_unpack_round_trip(self):
        packed = pack_footprint(2, 9, 3, 11)
        self.assertEqual((packed >> 24) & 0xFF, 2)
        self.assertEqual((packed >> 16) & 0xFF, 9)
        self.assertEqual((packed >> 8) & 0xFF, 3)
        self.assertEqual(packed & 0xFF, 11)

    def test_a_tower_stamps_a_square_box(self):
        grid = CellGrid(standard_1v1(), True, 100)
        tower = types.SimpleNamespace(
            id=1, side=0, x=9000, y=3000, collision_radius=1400,
            type=5, occludes_cells=lambda: True,
        )
        stamped = build_overlay(grid, [tower])
        self.assertEqual(len(stamped), 1)
        # The king at (9000, 3000) with radius 1400 covers cells 15..20 by 3..8.
        self.assertEqual((stamped[0] >> 24) & 0xFF, 15)
        self.assertEqual((stamped[0] >> 16) & 0xFF, 20)
        self.assertEqual((stamped[0] >> 8) & 0xFF, 3)
        self.assertEqual(stamped[0] & 0xFF, 8)
        self.assertEqual(grid.current[3 * 36 + 15], 100)

    def test_overlapping_boxes_keep_the_larger_cost(self):
        grid = CellGrid(standard_1v1(), True, 100)
        for x, cost in ((5000, 7), (6000, 9), (5500, 8)):
            rasterize(grid, x, 5000, 1000, 500, cost)
        # Columns 8..11 at 7, 10..13 at 9, then 9..12 at 8 under the 9s.
        for row in (9, 10):
            self.assertEqual(grid.current[row * 36 + 7:row * 36 + 15], [0, 7, 8, 9, 9, 9, 9, 0])

    def test_a_box_leaving_the_grid_stamps_nothing(self):
        grid = CellGrid(standard_1v1(), True, 100)
        self.assertIsNone(rasterize(grid, 100, 3000, 1400, 1400, 100))
        self.assertEqual(grid.footprints, [])


if __name__ == "__main__":
    unittest.main()
