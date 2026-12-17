# Tests pinned to crforge's own expectations:
#   core/src/test/java/org/crforge/core/pathfinding/move/GridMoveTest.java
#   core/src/test/java/org/crforge/core/pathfinding/move/SpeedBudgetTest.java
#   core/src/test/java/org/crforge/core/pathfinding/move/MovementVisitTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.cell_grid import CellGrid
from crsim.entity import GridEntity, EntityFlags
from crsim.globals import PATHFINDING_BUILDING_COST
from crsim.movement import (
    MovementChain, MovementConfig, MovementGates, MovementGlobals, MovementQueries,
    MovementState, MovementVisit, ReferencePoint, SpeedBudget, SpeedConfig, SpeedGlobals,
    grid_move, speed_modifier,
)
from crsim.route import Route
from crsim.tilemap import standard_1v1

WIDTH = 36
NEAR_NODE = 21 * WIDTH + 7
NEXT_NODE = 22 * WIDTH + 7
GOAL_NODE = 48 * WIDTH + 6

GRID = CellGrid(standard_1v1(), True, PATHFINDING_BUILDING_COST)


class GridMoveEntity:
    CHARACTER_TYPE = 5

    def __init__(self, type_, state_, air=False, water_permission=False):
        self.type = type_
        self.state = state_
        self.air = air
        self.water_permission = water_permission


WALKING = GridMoveEntity(5, S.MOVING)
PLACING = GridMoveEntity(5, S.DEPLOYING)


def move(x, y, dx, dy, entity):
    position = [x, y]
    grid_move(GRID, position, dx, dy, entity, 0)
    return position


class GridMoveTest(unittest.TestCase):
    def test_an_open_step_crosses_the_cell_edge_untouched(self):
        self.assertEqual(move(3499, 10000, 60, 0, WALKING), [3559, 10000])
        self.assertEqual(move(3499, 10000, 0, 60, WALKING), [3499, 10060])
        self.assertEqual(move(3499, 10000, 0, -60, WALKING), [3499, 9940])
        self.assertEqual(move(3499, 10000, 400, 0, WALKING), [3899, 10000])

    def test_a_unit_being_placed_is_clamped_at_the_edge_of_the_water(self):
        self.assertEqual(move(1750, 15499, 0, 60, PLACING), [1750, 15499])

    def test_an_ordinary_unit_walks_into_the_water(self):
        self.assertEqual(move(1750, 15499, 0, 60, WALKING), [1750, 15559])

    def test_a_step_without_an_entity_is_never_blocked_by_water(self):
        self.assertEqual(move(1750, 15499, 0, 60, None), [1750, 15559])


class StubQueries(MovementQueries):
    """A movement query provider whose answers are plain fields."""

    def __init__(self):
        self.speed_budget_value = 0
        self.facing_gate_value = 1
        self.avoidance_gate_value = 0
        self.push_gate_value = 0
        self.route_request_value = 1
        self.attack_range_value = 1700
        self.farther_value = 0
        self.owner_side_value = 0
        self.air_value = 0
        self.ground_value = 1
        self.reference_available_value = 1
        self.reference_in_range_value = 0
        self.special_waypoint_value = [0, 0]
        self.grid_width_value = 36
        self.cell_test_value = 0
        self.relocate_value = 0
        self.endpoint_value = -1
        self.game_mode_goal_value = -1
        self.has_modifier_component_value = False
        self.charge_range_from_modifiers_value = 0
        self.row_speed_value = 0
        self.speed_percents = ()
        self.touchdown_mode_active_value = 0
        self.touchdown_edge_separate_value = 0
        self.push_displacement_enabled_value = 0
        self.facing_update_suppressed_value = 0
        self.hovering_value = 0
        self.search_result = Route()
        self.entity_view_value = WALKING
        self.dash_windup_value = 0
        self.resume_delay_ms_value = 0
        self.special_load_pending_value = 0
        self.has_movement_component_value = True
        self.charge_progress_value = MovementState.CHARGE_INACTIVE

    def search(self, start_col, start_row, goal_col, goal_row, adjust):
        return self.search_result

    def endpoint(self, reference_col, reference_row, radius):
        return self.endpoint_value

    def relocate(self, x, y):
        return self.relocate_value

    def cell_test(self, world_x, world_y):
        return self.cell_test_value

    def speed_budget(self):
        return self.speed_budget_value

    def facing_gate(self):
        return self.facing_gate_value

    def avoidance_gate(self):
        return self.avoidance_gate_value

    def push_gate(self):
        return self.push_gate_value

    def route_request(self):
        return self.route_request_value

    def attack_range(self):
        return self.attack_range_value

    def farther(self):
        return self.farther_value

    def owner_side(self):
        return self.owner_side_value

    def air(self):
        return self.air_value

    def ground(self):
        return self.ground_value

    def reference_available(self):
        return self.reference_available_value

    def reference_in_range(self):
        return self.reference_in_range_value

    def special_waypoint(self):
        return list(self.special_waypoint_value)

    def grid_width(self):
        return self.grid_width_value

    def entity_view(self):
        return self.entity_view_value

    def game_mode_goal(self):
        return self.game_mode_goal_value

    def has_modifier_component(self):
        return self.has_modifier_component_value

    def charge_range_from_modifiers(self):
        return self.charge_range_from_modifiers_value

    def row_speed(self):
        return self.row_speed_value

    def speed_through_modifiers(self, base):
        return speed_modifier(self.speed_percents, base)

    def touchdown_mode_active(self):
        return self.touchdown_mode_active_value

    def touchdown_edge_separate(self):
        return self.touchdown_edge_separate_value

    def push_displacement_enabled(self):
        return self.push_displacement_enabled_value

    def facing_update_suppressed(self):
        return self.facing_update_suppressed_value

    def hovering(self):
        return self.hovering_value

    def dash_windup(self):
        return self.dash_windup_value

    def resume_delay_ms(self):
        return self.resume_delay_ms_value

    def special_load_pending(self):
        return self.special_load_pending_value

    def has_movement_component(self):
        return self.has_movement_component_value

    def modifier_percents(self):
        return self.speed_percents

    def charge_progress(self):
        return self.charge_progress_value


class SpeedBudgetTest(unittest.TestCase):
    CONFIG = SpeedConfig.for_ground_unit(60)

    def inputs(self, state_, **overrides):
        entity = GridEntity()
        entity.state = state_
        entity.flag_bits = EntityFlags.none()
        queries = StubQueries()
        for key, value in overrides.items():
            setattr(queries, key, value)
        return entity, queries

    def budget(self, entity, queries, config=None):
        return SpeedBudget.speed_budget(entity, config or self.CONFIG, SpeedGlobals.standard(),
                                        queries)

    def test_a_moving_ground_unit_spends_its_whole_speed(self):
        entity, queries = self.inputs(S.MOVING)
        self.assertEqual(self.budget(entity, queries), 60)

    def test_states_that_hold_still_spend_nothing(self):
        for state_ in (S.ATTACKING, S.DEPLOYING):
            entity, queries = self.inputs(state_)
            self.assertEqual(self.budget(entity, queries), 0)

    def test_pathfind_states_use_their_own_speed_columns(self):
        for state_ in (S.SPAWN_PATHFIND, S.INGAME_PATHFIND):
            entity, queries = self.inputs(state_)
            self.assertEqual(self.budget(entity, queries), 0)

    def test_a_dash_wind_up_stops_the_unit_even_while_moving(self):
        entity, queries = self.inputs(S.MOVING, dash_windup_value=1)
        self.assertEqual(self.budget(entity, queries), 0)
        self.assertEqual(MovementGates.facing_gate(entity, queries), 0)
        self.assertEqual(MovementGates.avoidance_gate(entity, queries), 0)
        self.assertEqual(MovementGates.push_gate(entity, self.CONFIG, queries), 0)

    def test_a_slow_modifier_scales_the_budget_down(self):
        entity, queries = self.inputs(S.MOVING, speed_percents=(-35,))
        self.assertEqual(self.budget(entity, queries), 39)

    def test_the_largest_boost_and_slow_both_apply(self):
        self.assertEqual(speed_modifier((130, -35), 60), 50)

    def test_a_complete_charge_scales_the_budget_by_its_multiplier(self):
        config = SpeedConfig(60, 0, 0, 0, 200, False)
        entity, queries = self.inputs(S.MOVING,
                                      charge_progress_value=MovementState.CHARGE_COMPLETE)
        self.assertEqual(self.budget(entity, queries, config), 120)

    def test_one_displacement_per_tick(self):
        entity, queries = self.inputs(S.MOVING)
        self.assertEqual(self.budget(entity, queries) // 250, 0)

    def test_the_facing_gate_in_the_states_that_may_not_turn(self):
        for state_ in (S.STANDING, S.ATTACKING, S.CLONE_SETUP):
            entity, queries = self.inputs(state_)
            self.assertEqual(MovementGates.facing_gate(entity, queries), 0)
        entity, queries = self.inputs(S.MOVING)
        self.assertEqual(MovementGates.facing_gate(entity, queries), 1)

    def test_the_push_gate_is_shut_while_spawn_pathfinding(self):
        entity, queries = self.inputs(S.SPAWN_PATHFIND)
        self.assertEqual(MovementGates.push_gate(entity, self.CONFIG, queries), 0)
        for state_ in (S.MOVING, S.ATTACKING):
            entity, queries = self.inputs(state_)
            self.assertEqual(MovementGates.push_gate(entity, self.CONFIG, queries), 1)

    def test_the_avoidance_gate_is_shut_while_dashing_or_jumping(self):
        for state_ in (S.DASHING, S.JUMPING):
            entity, queries = self.inputs(state_)
            self.assertEqual(MovementGates.avoidance_gate(entity, queries), 0)
        entity, queries = self.inputs(S.MOVING)
        self.assertEqual(MovementGates.avoidance_gate(entity, queries), 1)


class MovementVisitTest(unittest.TestCase):
    def setUp(self):
        self.component = MovementState.for_side(0, 3500, 10000)
        self.component.route_dir_x = 81
        self.component.route_dir_y = 243
        self.owner = GridEntity()
        self.owner.x = 3500
        self.owner.y = 10000
        self.owner.dir_x = 0
        self.owner.dir_y = 256
        self.owner.state = S.MOVING
        self.owner.collision_radius = 500
        self.owner.mass = 6
        self.queries = StubQueries()
        self.queries.speed_budget_value = 60
        self.queries.push_gate_value = 1
        self.queries.route_request_value = 0
        self.reference = ReferencePoint(3500, 25500)

    def visit(self):
        chain = MovementChain(self.component, self.owner, GRID, MovementConfig.for_ground_unit(),
                              MovementGlobals.for_standard_arena(WIDTH), self.reference,
                              [], self.queries)
        MovementVisit.movement_visit(self.component, self.owner, None,
                                     MovementConfig.for_ground_unit(), None, self.queries,
                                     False, chain)
        return chain

    def test_a_unit_without_a_route_steps_toward_its_own_position(self):
        self.queries.reference_available_value = 0
        chain = self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3500, 10000))
        self.assertEqual(self.component.waypoint_reached, 1)
        self.assertEqual(self.component.work_vector, [3500, 10000])
        self.assertEqual(self.component.move_time_ms, 50)
        self.assertEqual(chain.markers, [
            "route_query", "avoidance_gate", "push_gate", "owner_radius", "owner_collides",
            "neighbour_query", "owner_side", "release", "speed_budget", "modifier_component",
            "reference_available", "facing_gate", "modifier_component"])

    def test_a_unit_without_a_route_keeps_its_place_when_the_reference_is_in_range(self):
        self.queries.reference_in_range_value = 1
        self.queries.special_waypoint_value = [3500, 12000]
        chain = self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3500, 10000))
        self.assertEqual(self.component.work_vector, [3500, 10000])
        self.assertIn("reference_in_range", chain.markers)
        self.assertNotIn("special_waypoint", chain.markers)

    def test_a_unit_without_a_route_heads_for_the_point_near_its_reference(self):
        self.queries.special_waypoint_value = [3500, 12000]
        chain = self.visit()
        self.assertEqual(self.component.work_vector, [3500, 12000])
        self.assertEqual(self.owner.x, 3500)
        self.assertGreater(self.owner.y, 10000)
        self.assertTrue(all(m in chain.markers for m in (
            "reference_available", "reference_in_range", "special_waypoint")))

    def test_a_unit_walks_toward_its_next_waypoint_and_consumes_it(self):
        self.component.route = Route.of(NEAR_NODE)
        chain = self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3518, 10056))
        self.assertEqual(self.component.work_vector, [3750, 10750])
        self.assertTrue(self.component.route.is_empty())
        self.assertEqual((self.component.route_dir_x, self.component.route_dir_y), (0, 0))
        self.assertEqual(chain.markers[-3:], ["facing_gate", "modifier_component", "direction_init"])

    def test_only_the_last_node_is_consumed_when_the_budget_allows_one_step(self):
        self.owner.y = 11000
        self.component.route_dir_x = 0
        self.component.route_dir_y = 256
        self.component.route = Route.of(NEAR_NODE, NEXT_NODE)
        self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3542, 11042))
        self.assertEqual((self.owner.dir_x, self.owner.dir_y), (181, 181))
        self.assertEqual(self.component.route.to_array(), [NEAR_NODE])

    def test_a_routing_state_asks_for_a_route_before_it_follows_it(self):
        self.queries.route_request_value = 1
        self.queries.endpoint_value = (6 << 16) | 48
        self.queries.search_result = Route.of(GOAL_NODE, 47 * WIDTH + 7, 46 * WIDTH + 7, NEAR_NODE)
        chain = self.visit()
        self.assertEqual(self.component.route.to_array(),
                         [GOAL_NODE, 47 * WIDTH + 7, 46 * WIDTH + 7])
        self.assertEqual((self.owner.x, self.owner.y), (3518, 10056))
        self.assertEqual(chain.markers[:9], [
            "route_query", "endpoint", "owner_side", "ground", "search", "search_notify",
            "search_stats", "farther", "direction_init"])

    def test_an_attacking_unit_spends_no_budget(self):
        self.owner.state = S.ATTACKING
        self.queries.speed_budget_value = 0
        self.queries.facing_gate_value = 0
        self.component.route = Route.of(NEAR_NODE)
        self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3500, 10000))
        self.assertEqual(self.owner.dir_y, 256)
        self.assertEqual(self.component.move_time_ms, 0)

    def test_a_morphing_unit_does_nothing(self):
        self.owner.state = S.MORPHING
        self.component.route = Route.of(NEAR_NODE)
        chain = self.visit()
        self.assertEqual((self.owner.x, self.owner.y), (3500, 10000))
        self.assertEqual(self.component.route.size(), 1)
        self.assertEqual(chain.markers, [])

    def test_a_blocked_unit_replays_its_last_displacement(self):
        self.component.block_countdown = 2
        self.component.pushback_budget = 60
        self.component.target_x = 3250
        self.component.target_y = 10250
        chain = self.visit()
        self.assertEqual(self.component.block_countdown, 1)
        self.assertEqual(self.component.pushback_budget, 60)
        self.assertEqual((self.owner.x, self.owner.y), (3458, 10042))
        self.assertNotIn("route_query", chain.markers)

    def test_a_block_countdown_that_runs_out_clears_the_budget(self):
        self.component.block_countdown = 1
        self.component.pushback_budget = 60
        self.component.target_x = 3500
        self.component.target_y = 10000
        self.visit()
        self.assertEqual(self.component.block_countdown, 0)
        self.assertEqual(self.component.pushback_budget, 0)

    def test_an_in_flight_pushback_loses_25_of_its_budget(self):
        self.component.pushback_in_flight = 1
        self.component.pushback_budget = 60
        self.component.target_x = 3250
        self.component.target_y = 10250
        self.visit()
        self.assertEqual(self.component.pushback_budget, 35)
        self.assertEqual(self.component.pushback_in_flight, 1)


if __name__ == "__main__":
    unittest.main()
