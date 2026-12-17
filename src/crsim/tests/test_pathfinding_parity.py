"""Route-search parity against crforge's documented grid rules.

There is no ``src/crsim/pathfinding.py`` in this tree: crforge's pathfinding package
is ported as ``route_search.py`` (the search and its heap), ``route.py``,
``grid_search.py`` (the wrapper and service), ``cell_costs.py``, ``cell_grid.py`` and
``tilemap.py``.

Two independent oracles are used here, neither of which calls the engine's search:

* :func:`_reference_search` is a literal, deliberately unoptimised transcription of
  ``RouteSearch.java`` and ``RouteSearchHeap.java`` at
  ``1f4243c4aec474199ba83edc329b651686c350c6``. It is first checked against
  crforge's own ``TIE_FIELD`` and standard-arena Java expectations, so a mismatch
  below is a real divergence between the port and the documented reference rule.
* :func:`_dijkstra_cost` derives the cheapest enter-cost from the tile flags and a
  separately stamped building overlay. It never reads ``cell_costs.py`` or
  ``route_search.py``, so it checks the *cost* of the returned route rather than
  only its nodes.

The reference rule being pinned: 8-way movement; entering a cell costs its weight
times 10 (cardinal) or 14 (diagonal), never the cell the unit leaves; diagonals may
cut corners; ``-1`` rejects a cell; ties are broken by the hand-written heap (equal
priorities keep arrival order on insert, the right child wins a equal-child
sift-down), not by coordinate order.
"""

import heapq
import math
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import globals as G
from crsim import state as S
from crsim.cell_costs import cost_field, standard as standard_costs
from crsim.cell_grid import CellGrid
from crsim.footprint_overlay import build_overlay
from crsim.grid_search import search as grid_search
from crsim.grid_search import search_wrapper
from crsim.movement import (
    MovementConfig, MovementGlobals, MovementState, ReferencePoint,
    cross_water_by_jumping, prepare_route,
)
from crsim.route import Route
from crsim.route_search import search as engine_search
from crsim.tilemap import (
    BLOCKED_BIT, CELL_UNITS, ROAD_ID_MASK, WATER_BIT, standard_1v1,
)

WIDTH = 36
HEIGHT = 64
BUILDING_COST = G.PATHFINDING_BUILDING_COST
MAP = standard_1v1()

# The standard game's settings, as grid_search.py composes them.
METHOD = G.PATHFINDING_HEURISTIC_METHOD
WEIGHT = G.PATHFINDING_DEFAULTHEURISTIC_COST
REFRESH = G.PATHFINDING_REFRESH_OPENNODES
REOPEN = G.PATHFINDING_REOPEN_CLOSEDNODES

# The neighbour order of RouteSearch.java: up, down, left, right, then the four
# diagonals in upper-left, lower-left, lower-right, upper-right order.
NEIGHBOURS = (
    (0, -1, 10),
    (0, 1, 10),
    (-1, 0, 10),
    (1, 0, 10),
    (-1, -1, 14),
    (-1, 1, 14),
    (1, 1, 14),
    (1, -1, 14),
)

UNVISITED = 0
OPEN = 1
CLOSED = 2

# crforge's own four-by-six tie field and its Java-pinned answer.
TIE_FIELD = [
    5, 5, 5, 100,
    7, 5, 100, 5,
    7, 7, 5, 5,
    100, 7, 7, 5,
    100, 5, 5, 7,
    7, 5, 7, 5,
]

# Thirty real-map start/goal pairs across the categories the task names. Every goal
# is on the map and has a cost, so the wrapper does not move it.
PARITY_CASES = (
    ("same lane, left, fort to enemy", (7, 48), (6, 20), 1),
    ("same lane, left, 40 to 22", (6, 40), (7, 22), 1),
    ("same lane, left, back", (7, 20), (6, 48), 1),
    ("same lane, right, fort to enemy", (28, 48), (29, 20), 2),
    ("same lane, right, 40 to 22", (29, 40), (28, 22), 2),
    ("same lane, left, long", (6, 10), (7, 55), 1),
    ("same lane, right, long", (28, 10), (29, 55), 2),
    ("same lane, left, back long", (7, 60), (6, 4), 1),
    ("across lanes, row 20", (7, 20), (29, 20), 1),
    ("across lanes, diagonal", (6, 40), (28, 24), 1),
    ("across lanes, back", (29, 48), (6, 18), 2),
    ("across lanes, row 25", (7, 25), (28, 25), 1),
    ("across lanes, below river", (8, 35), (28, 35), 1),
    ("across lanes, short", (6, 10), (29, 15), 1),
    ("king footprint, across", (13, 5), (22, 5), 1),
    ("king footprint, around to top", (18, 12), (18, 1), 1),
    ("left princess tower, around", (5, 10), (10, 16), 1),
    ("left princess tower, west", (10, 13), (4, 13), 1),
    ("left princess tower, northwest", (8, 15), (5, 10), 1),
    ("king footprint, lower edge", (14, 7), (21, 7), 1),
    ("left princess, west approach", (4, 12), (10, 12), 1),
    ("king footprint, south approach", (16, 10), (20, 10), 1),
    ("river, ground detour", (18, 25), (18, 40), 1),
    ("river, short ground detour", (18, 27), (18, 36), 1),
    ("river, on the left bridge", (7, 25), (7, 40), 1),
    ("river, long ground detour", (18, 20), (18, 44), 1),
    ("river, diagonal ground detour", (10, 28), (25, 36), 1),
    ("near left princess tower", (3, 13), (8, 17), 1),
    ("near king and left princess", (12, 4), (22, 10), 1),
    ("near right princess tower", (26, 16), (32, 12), 2),
)


# ----------------------------------------------------------------------------------
# Fixtures and independent cost/overlay reconstruction
# ----------------------------------------------------------------------------------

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
        towers.append(tower(len(towers) + 1, side, "PrincessTowerLeft", 3500, 6500,
                            1000, False))
        towers.append(tower(len(towers) + 1, side, "PrincessTowerRight", 14500, 6500,
                            1000, False))
    return towers


def _independent_overlay(entities, cost=BUILDING_COST):
    """Stamps tower boxes without calling footprint_overlay.py.

    This follows the documented anchor rule: the box is anchored on the cell edge at
    or after the position, reaches ``collision_radius`` each way, and a box that
    leaves the grid stamps nothing. Cells take the maximum of their present value and
    the cost, so overlapping boxes do not add.
    """
    overlay = [0] * (WIDTH * HEIGHT)
    for entity in entities:
        if entity.type != 5 or not entity.occludes_cells():
            continue
        anchor_x = ((entity.x - 1) // CELL_UNITS) * CELL_UNITS + CELL_UNITS
        anchor_y = ((entity.y - 1) // CELL_UNITS) * CELL_UNITS + CELL_UNITS
        low_x = anchor_x - entity.collision_radius
        low_y = anchor_y - entity.collision_radius
        high_x = anchor_x + entity.collision_radius
        high_y = anchor_y + entity.collision_radius
        if (low_x < 0 or low_y < 0
                or high_x >= WIDTH * CELL_UNITS or high_y >= HEIGHT * CELL_UNITS):
            continue
        first_col = low_x // CELL_UNITS
        last_col = (high_x - 1) // CELL_UNITS
        first_row = low_y // CELL_UNITS
        last_row = (high_y - 1) // CELL_UNITS
        for row in range(first_row, last_row + 1):
            for col in range(first_col, last_col + 1):
                index = row * WIDTH + col
                if cost > overlay[index]:
                    overlay[index] = cost
    return overlay


GRID = CellGrid(MAP, True, BUILDING_COST)
STAMPED = build_overlay(GRID, _standard_towers())
OVERLAY = _independent_overlay(_standard_towers())


def _pathfinding_state(state):
    return state in (S.SPAWN_PATHFIND, S.INGAME_PATHFIND,
                     S.ROUTE_FOLLOWING_ALTERNATE)


def _independent_cell_cost(overlay, col, row, water_permission, lane, state):
    """The documented CellCosts rule, written from the tile flags.

    ``lane`` is accepted for completeness; both road weights are 5 in the standard
    globals, so it cannot change a standard-game answer.
    """
    if not (0 <= col < WIDTH and 0 <= row < HEIGHT):
        return -1
    bits = MAP.bits(col, row)
    if bits & WATER_BIT:
        return G.PATHFINDING_WATER_COST if water_permission else G.PATHFINDING_BLOCKED_COST
    if bits & BLOCKED_BIT:
        return G.PATHFINDING_BLOCKED_COST
    if _pathfinding_state(state):
        # The pathfinding states return before the road and overlay rules.
        return G.PATHFINDING_DEFAULT_COST
    road_id = bits & ROAD_ID_MASK
    if road_id != 0:
        cost = (G.PATHFINDING_MATCHINGROAD_COST if lane == road_id
                else G.PATHFINDING_ROAD_COST)
    else:
        cost = G.PATHFINDING_DEFAULT_COST
    if GRID.active:
        cost = max(cost, overlay[row * WIDTH + col])
    return cost


def _independent_field(overlay, water_permission, lane, state):
    return [_independent_cell_cost(overlay, i % WIDTH, i // WIDTH,
                                   water_permission, lane, state)
            for i in range(WIDTH * HEIGHT)]


def _dijkstra_cost(field, start, goal):
    """Cheapest enter-cost from start to goal over 8-way movement, or None."""
    if start == goal:
        return 0
    infinity = 1 << 60
    distance = [infinity] * len(field)
    distance[start] = 0
    queue = [(0, start)]
    while queue:
        cost, node = heapq.heappop(queue)
        if cost != distance[node]:
            continue
        if node == goal:
            return cost
        col, row = node % WIDTH, node // WIDTH
        for dc, dr, factor in NEIGHBOURS:
            next_col, next_row = col + dc, row + dr
            if not (0 <= next_col < WIDTH and 0 <= next_row < HEIGHT):
                continue
            next_node = next_row * WIDTH + next_col
            enter = field[next_node]
            if enter < 0:
                continue
            candidate = cost + enter * factor
            if candidate < distance[next_node]:
                distance[next_node] = candidate
                heapq.heappush(queue, (candidate, next_node))
    return None


def _route_cost(field, start, route, width=WIDTH):
    """Re-sum a goal-first route excluding the start, validating every step."""
    if route.is_empty():
        return None
    previous = start[1] * width + start[0]
    cost = 0
    for node in reversed(route.to_array()):
        col, row = node % width, node // width
        prev_col, prev_row = previous % width, previous // width
        dc, dr = abs(col - prev_col), abs(row - prev_row)
        if max(dc, dr) != 1:
            raise AssertionError("route step %r -> %r is not adjacent"
                                 % ((prev_col, prev_row), (col, row)))
        enter = field[node]
        if enter < 0:
            raise AssertionError("route enters rejected cell %r" % ((col, row),))
        factor = 10 if dc == 0 or dr == 0 else 14
        cost += enter * factor
        previous = node
    return cost


def _node_cell(node):
    return node % WIDTH, node // WIDTH


def _first_difference(actual, expected):
    for index in range(max(len(actual), len(expected))):
        if index >= len(actual):
            return index, None, expected[index]
        if index >= len(expected):
            return index, actual[index], None
        if actual[index] != expected[index]:
            return index, actual[index], expected[index]
    return None


def _describe_difference(difference):
    if difference is None:
        return "none"
    index, actual, expected = difference
    return "index %d: ours %s, reference %s" % (
        index,
        "end" if actual is None else "%d %r" % (actual, _node_cell(actual)),
        "end" if expected is None else "%d %r" % (expected, _node_cell(expected)),
    )


# ----------------------------------------------------------------------------------
# A literal transcription of the reference search and its heap
# ----------------------------------------------------------------------------------

class _ReferenceHeap:
    """RouteSearchHeap.java: arrival order on insert, right child first on sink."""

    def __init__(self, priority, capacity=16):
        self._priority = priority
        self._nodes = [0] * max(capacity, 1)
        self._size = 0

    def size(self):
        return self._size

    def is_empty(self):
        return self._size == 0

    def append(self, node):
        if self._size == len(self._nodes):
            self._nodes = self._nodes + list(self._nodes)
        self._nodes[self._size] = node
        self._size += 1

    def add(self, node):
        self.append(node)
        self._sift_up(self._size - 1)

    def _sift_up(self, index):
        nodes = self._nodes
        priority = self._priority
        i = index
        while i > 0:
            parent = (i - 1) // 2
            if priority[nodes[i]] >= priority[nodes[parent]]:
                break
            nodes[i], nodes[parent] = nodes[parent], nodes[i]
            i = parent

    def index_of(self, node):
        for i in range(self._size):
            if self._nodes[i] == node:
                return i
        raise RuntimeError("node %d is not in the heap" % node)

    def pop(self):
        top = self._nodes[0]
        last = self._nodes[self._size - 1]
        self._size -= 1
        if self._size > 0:
            self._nodes[0] = last
            self._sift_down()
        return top

    def _sift_down(self):
        nodes = self._nodes
        priority = self._priority
        i = 0
        while True:
            best = i
            right = 2 * i + 2
            left = 2 * i + 1
            if right < self._size and priority[nodes[best]] > priority[nodes[right]]:
                best = right
            if left < self._size and priority[nodes[best]] > priority[nodes[left]]:
                best = left
            if best == i:
                return
            nodes[i], nodes[best] = nodes[best], nodes[i]
            i = best

    def nodes(self):
        return list(self._nodes[:self._size])


def _reference_heuristic(dx, dy, method, accumulated=False):
    if method == 3 and not accumulated:
        return 10 * math.isqrt(dx * dx + dy * dy)
    ax, ay = abs(dx), abs(dy)
    if accumulated or method == 0:
        return 10 * max(ax, ay)
    if method in (1, 2):
        return 10 * max(ax, ay) + 4 * min(ax, ay)
    raise ValueError("unknown heuristic method: %d" % method)


def _reference_search(width, height, field, start, goal, method=METHOD, weight=WEIGHT,
                      refresh=REFRESH, reopen=REOPEN):
    """RouteSearch.java written out directly; returns (goal-first nodes, counters)."""
    cells = width * height
    if len(field) != cells:
        raise ValueError("cost field of %d does not match %dx%d" % (len(field), width, height))
    states = [UNVISITED] * cells
    parents = [0] * cells
    carried = [0] * cells
    priority = [0] * cells
    parents[start] = -1
    parents[goal] = -1
    goal_col, goal_row = goal % width, goal // width
    heap = _ReferenceHeap(priority)
    counters = [0, 0, 0, 0]

    def expand(node):
        col, row = node % width, node // width
        for dc, dr, factor in NEIGHBOURS:
            next_col, next_row = col + dc, row + dr
            if not (0 <= next_col < width and 0 <= next_row < height):
                continue
            target = next_row * width + next_col
            cost = field[target]
            if cost == -1:
                continue
            state = states[target]
            if state == CLOSED and not reopen:
                continue
            if state == OPEN and not refresh:
                continue
            accumulated = carried[node] + cost * factor
            estimate = accumulated + weight * _reference_heuristic(
                goal_col - next_col, goal_row - next_row, method)
            if state != UNVISITED and estimate >= priority[target]:
                continue
            parents[target] = node
            carried[target] = accumulated
            priority[target] = estimate
            if state == OPEN:
                heap._sift_up(heap.index_of(target))
                counters[1] += 1
            else:
                states[target] = OPEN
                heap.add(target)
                if state == CLOSED:
                    counters[2] += 1
                else:
                    counters[0] += 1
                counters[3] = max(counters[3], heap.size())

    # The start expands before it closes; the goal expands before the stop test.
    expand(start)
    states[start] = CLOSED
    if heap.is_empty():
        return [start], counters
    while not heap.is_empty():
        node = heap.pop()
        states[node] = CLOSED
        expand(node)
        if states[goal] == CLOSED:
            break
    route = []
    node = goal
    while parents[node] != -1:
        route.append(node)
        node = parents[node]
        if len(route) > cells:
            raise RuntimeError("reference search produced a parent cycle")
    return route, counters


# ----------------------------------------------------------------------------------
# Movement helpers for the air/flying and jump cases
# ----------------------------------------------------------------------------------

class _RouteQueries:
    """The few movement queries prepare_route asks of the rest of the match."""

    def __init__(self, ground, goal_col, goal_row, search_result):
        self.ground_value = ground
        self.goal = (goal_col, goal_row)
        self.search_result = search_result
        self.search_calls = 0

    def endpoint(self, reference_col, reference_row, radius):
        return (self.goal[0] << 16) | self.goal[1]

    def attack_range(self):
        return 1000

    def ground(self):
        return self.ground_value

    def owner_side(self):
        return 0

    def farther(self):
        return 0

    def search(self, start_col, start_row, goal_col, goal_row, adjust):
        self.search_calls += 1
        return self.search_result

    def search_counter(self):
        return 0


class _Chain:
    def __init__(self):
        self.marks = []
        self.requests = []

    def mark(self, name):
        self.marks.append(name)

    def direction_init(self):
        pass

    def request_state(self, name, state):
        self.marks.append(name)
        self.requests.append(state)


def _prepare(ground, start_cell, goal_cell):
    owner = types.SimpleNamespace(
        x=start_cell[0] * CELL_UNITS + CELL_UNITS // 2,
        y=start_cell[1] * CELL_UNITS + CELL_UNITS // 2,
    )
    reference = ReferencePoint(
        goal_cell[0] * CELL_UNITS + CELL_UNITS // 2,
        goal_cell[1] * CELL_UNITS + CELL_UNITS // 2,
    )
    queries = _RouteQueries(ground, goal_cell[0], goal_cell[1],
                            Route.of(goal_cell[1] * WIDTH + goal_cell[0]))
    chain = _Chain()
    component = MovementState()
    prepare_route(component, owner, GRID, MovementGlobals.for_standard_arena(WIDTH),
                  reference, queries, chain)
    return component, queries, chain


class _JumpChain:
    def __init__(self):
        self.marks = []
        self.requests = []

    def mark(self, name):
        self.marks.append(name)

    def request_state(self, name, state):
        self.marks.append(name)
        self.requests.append(state)


# ----------------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------------

class ReferenceOracleValidationTest(unittest.TestCase):
    """The literal oracle must itself reproduce crforge's Java expectations."""

    def test_heap_insertion_keeps_arrival_order_of_equal_priorities(self):
        heap = _ReferenceHeap([10, 10, 10, 5], 4)
        heap.add(0)
        heap.add(1)
        heap.add(2)
        self.assertEqual(heap.nodes(), [0, 1, 2])
        heap.add(3)
        self.assertEqual(heap.nodes(), [3, 0, 2, 1])

    def test_heap_removal_promotes_the_right_child_on_a_tie(self):
        priority = [20, 10, 10, 30, 30, 30, 30]
        heap = _ReferenceHeap(priority, 7)
        for node in range(7):
            heap.append(node)
        self.assertEqual(heap.pop(), 0)
        self.assertEqual(heap.nodes(), [2, 1, 6, 3, 4, 5])

    def test_tie_field_matches_the_java_route_and_counters(self):
        route, counters = _reference_search(4, 6, TIE_FIELD, 0, 23, 1, 5)
        self.assertEqual(route, [23, 18, 14, 10, 5])
        self.assertEqual(counters, [20, 3, 0, 13])

    def test_tie_field_without_refresh_matches_java(self):
        route, counters = _reference_search(4, 6, TIE_FIELD, 0, 23, 1, 5,
                                            refresh=False)
        self.assertEqual(route, [23, 19, 15, 10, 5])
        self.assertEqual(counters, [19, 0, 0, 12])

    def test_standard_arena_matches_the_java_route_and_counters(self):
        # The Java test uses a building cost of 100, not the match's 50.
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, _standard_towers())
        field = _independent_field(_independent_overlay(_standard_towers(), 100),
                                   False, 1, S.MOVING)
        # The independent field must first agree with the engine's own cost field.
        self.assertEqual(field, cost_field(grid, standard_costs(), S.MOVING, 1,
                                           False, False))
        route, counters = _reference_search(
            WIDTH, HEIGHT, field, 20 * WIDTH + 7, 48 * WIDTH + 6, METHOD, WEIGHT)
        self.assertEqual(len(route), 28)
        self.assertEqual(route[0], 48 * WIDTH + 6)
        self.assertEqual(route[-1], 21 * WIDTH + 7)
        self.assertEqual([_node_cell(n) for n in route[:3]],
                         [(6, 48), (7, 47), (7, 46)])
        self.assertEqual([_node_cell(n) for n in route[-2:]],
                         [(7, 22), (7, 21)])
        self.assertEqual(counters, [121, 0, 0, 66])


class CostFieldTest(unittest.TestCase):
    """The independent cost rule and the engine's cost lookups agree."""

    def test_independent_overlay_matches_the_engine_overlay(self):
        self.assertEqual(OVERLAY, GRID.current)
        self.assertEqual(len(STAMPED), 6)

    def test_cost_fields_match_for_ground_pathfinding_and_water_cases(self):
        for state, lane, water in (
            (S.MOVING, 1, False),
            (S.MOVING, 1, True),
            (S.MOVING, 2, False),
            (S.SPAWN_PATHFIND, 1, False),
            (S.ROUTE_FOLLOWING_ALTERNATE, 0, True),
        ):
            expected = _independent_field(OVERLAY, water, lane, state)
            actual = cost_field(GRID, standard_costs(), state, lane, water, 0)
            self.assertEqual(expected, actual,
                             "state=%r lane=%r water=%r" % (state, lane, water))


class RouteSearchRuleTest(unittest.TestCase):
    """Small synthetic cases that pin the movement and tie rules."""

    def test_diagonal_steps_cost_fourteen_and_beat_two_cardinal_steps(self):
        field = [7, 7, 7, 7]
        result = engine_search(2, 2, field, 0, 3, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertEqual(result.route.to_array(), [3])
        self.assertEqual(_route_cost(field, (0, 0), result.route, 2), 98)

    def test_diagonals_may_cut_between_two_rejected_cardinal_cells(self):
        field = [7, -1, 7,
                 -1, 7, 7,
                 7, 7, 7]
        result = engine_search(3, 3, field, 0, 4, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertEqual(result.route.to_array(), [4])
        self.assertEqual(_route_cost(field, (0, 0), result.route, 3), 98)

    def test_an_equal_cost_tie_keeps_the_parent_set_by_the_start_expansion(self):
        # Direct diagonal, via (1,0), and via (0,1) all cost 70. The reference heap
        # and the strict-improvement test keep the start's direct parent.
        field = [7, 2, 2, 5]
        result = engine_search(2, 2, field, 0, 3, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertEqual(result.route.to_array(), [3])
        self.assertEqual(_route_cost(field, (0, 0), Route.of(3, 1), 2), 70)
        self.assertEqual(_route_cost(field, (0, 0), Route.of(3, 2), 2), 70)

    def test_a_rejected_cell_splits_the_map_and_leaves_no_route(self):
        field = [7, -1, 7,
                 7, -1, 7,
                 7, -1, 7]
        result = engine_search(3, 3, field, 0, 2, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertTrue(result.route.is_empty())
        self.assertEqual(result.counters, [2, 0, 0, 1])

    def test_start_equals_goal_is_empty_on_a_map_with_neighbours(self):
        # The start is closed before the loop, so parents[goal] is already -1 and
        # the loop's stop test sees the goal closed. This is crforge's behaviour.
        field = [7] * 9
        result = engine_search(3, 3, field, 4, 4, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertTrue(result.route.is_empty())

    def test_a_one_cell_map_keeps_its_start_as_the_route(self):
        result = engine_search(1, 1, [7], 0, 0, METHOD, WEIGHT, False,
                               REFRESH, REOPEN, 0)
        self.assertEqual(result.route.to_array(), [0])


class RouteParityTest(unittest.TestCase):
    """Thirty real-map pairs: exact nodes, reference counters and cheapest cost."""

    def test_thirty_pairs_match_the_reference_rule_and_dijkstra(self):
        rows = []
        divergences = []
        for label, start, goal, lane in PARITY_CASES:
            field = _independent_field(OVERLAY, False, lane, S.MOVING)
            start_node = start[1] * WIDTH + start[0]
            goal_node = goal[1] * WIDTH + goal[0]
            expected_route, expected_counters = _reference_search(
                WIDTH, HEIGHT, field, start_node, goal_node, METHOD, WEIGHT)
            result = grid_search(GRID, standard_costs(), S.MOVING, lane, False, 0,
                                 start[0], start[1], goal[0], goal[1], 0)
            difference = _first_difference(result.route.to_array(), expected_route)
            our_cost = _route_cost(field, start, result.route)
            expected_cost = _dijkstra_cost(field, start_node, goal_node)
            rows.append((label, start, goal, our_cost, expected_cost, difference))
            if difference is not None:
                divergences.append("%s %r -> %r: first difference %s"
                                   % (label, start, goal, _describe_difference(difference)))
            if result.counters != expected_counters:
                divergences.append("%s %r -> %r: counters ours %r, reference %r"
                                   % (label, start, goal, result.counters,
                                      expected_counters))
            if our_cost != expected_cost:
                divergences.append("%s %r -> %r: cost ours %r, Dijkstra %r"
                                   % (label, start, goal, our_cost, expected_cost))
        self.assertEqual(divergences, [],
                         "parity divergences:\n" + "\n".join(divergences))
        self.assertEqual(len(rows), 30)

    def test_ground_river_routes_cross_only_on_a_bridge(self):
        field = _independent_field(OVERLAY, False, 1, S.MOVING)
        result = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                             18, 25, 18, 40, 0)
        crosses = [(col, row) for col, row in map(_node_cell, result.route.to_array())
                   if 30 <= row <= 33]
        self.assertTrue(crosses)
        for col, row in crosses:
            # The bridge corridor is the four road columns on each side.
            self.assertIn(col, (5, 6, 7, 8, 27, 28, 29, 30),
                          "ground route crossed the river at %r" % ((col, row),))
        self.assertEqual(_route_cost(field, (18, 25), result.route),
                         _dijkstra_cost(field, 25 * WIDTH + 18, 40 * WIDTH + 18))

    def test_a_goal_inside_a_building_footprint_is_entered_at_the_building_cost(self):
        # (18,5) is in the king tower's stamped box. The route reaches it from the
        # east, paying 50 for the final cell, because a building is expensive and
        # not a rejection.
        field = _independent_field(OVERLAY, False, 1, S.MOVING)
        result = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                             18, 12, 18, 5, 0)
        self.assertEqual(result.route.get(0), 5 * WIDTH + 18)
        self.assertEqual(_route_cost(field, (18, 12), result.route),
                         _dijkstra_cost(field, 12 * WIDTH + 18, 5 * WIDTH + 18))

    def test_pathfinding_states_ignore_the_building_overlay(self):
        moving = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                             13, 5, 22, 5, 0)
        pathfinding = grid_search(GRID, standard_costs(), S.SPAWN_PATHFIND, 1,
                                  False, 0, 13, 5, 22, 5, 0)
        self.assertEqual([_node_cell(n) for n in moving.route.to_array()],
                         [(22, 5), (21, 4), (21, 3), (20, 2), (19, 2), (18, 2),
                          (17, 2), (16, 2), (15, 2), (14, 3), (14, 4)])
        self.assertEqual([_node_cell(n) for n in pathfinding.route.to_array()],
                         [(22, 5), (21, 5), (20, 5), (19, 5), (18, 5), (17, 5),
                          (16, 5), (15, 5), (14, 5)])

    def test_an_off_map_goal_is_refused_without_adjust_and_clamped_with_it(self):
        refused = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                              18, 20, WIDTH, 10, 0)
        self.assertTrue(refused.route.is_empty())
        self.assertEqual(refused.counters, [0, 0, 0, 0])
        nodes = search_wrapper(WIDTH, HEIGHT,
                               lambda col, row: 8 if (0 <= col < WIDTH
                                                      and 0 <= row < HEIGHT) else -1,
                               18, 20, WIDTH, 10, 1)
        self.assertEqual(nodes[1], 10 * WIDTH + 35)
        adjusted = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                               18, 20, WIDTH, 10, 1)
        self.assertEqual(adjusted.route.get(0), 10 * WIDTH + 35)

    def test_a_water_goal_is_expensive_not_unusable(self):
        # A ground unit's water cell costs the blocked weight (50), not -1, so the
        # wrapper does not move a goal in the river and the route enters it.
        field = _independent_field(OVERLAY, False, 1, S.MOVING)
        direct = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                             18, 20, 18, 31, 0)
        adjusted = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                               18, 20, 18, 31, 1)
        self.assertEqual(direct.route, adjusted.route)
        self.assertIn(31 * WIDTH + 18, direct.route.to_array())
        self.assertEqual(_route_cost(field, (18, 20), direct.route),
                         _dijkstra_cost(field, 20 * WIDTH + 18, 31 * WIDTH + 18))


class AirAndJumpTest(unittest.TestCase):
    """Flying units do not search; jump units receive water permission."""

    def test_a_flying_unit_takes_the_goal_cell_directly_over_the_king_footprint(self):
        component, queries, chain = _prepare(0, (13, 5), (18, 5))
        self.assertEqual(component.route.to_array(), [5 * WIDTH + 18])
        self.assertEqual(queries.search_calls, 0)
        self.assertNotIn("search", chain.marks)

    def test_a_ground_unit_in_the_same_spot_does_search(self):
        component, queries, chain = _prepare(1, (13, 5), (18, 5))
        self.assertEqual(queries.search_calls, 1)
        self.assertIn("search", chain.marks)
        self.assertEqual(component.route.to_array(), [5 * WIDTH + 18])

    def test_water_permission_routes_straight_across_the_river(self):
        ground = grid_search(GRID, standard_costs(), S.MOVING, 1, False, 0,
                             18, 27, 18, 36, 0)
        jump = grid_search(GRID, standard_costs(), S.MOVING, 1, True, 0,
                           18, 27, 18, 36, 0)
        ground_cells = [_node_cell(n) for n in ground.route.to_array()]
        jump_cells = [_node_cell(n) for n in jump.route.to_array()]
        self.assertLess(len(jump_cells), len(ground_cells))
        self.assertIn((18, 31), jump_cells)
        self.assertIn((18, 33), jump_cells)
        self.assertFalse([cell for cell in ground_cells if MAP.is_water(*cell)],
                         "a ground route must use a bridge, not enter water")
        for col, row in (cell for cell in ground_cells if 30 <= cell[1] <= 33):
            self.assertIn(col, (5, 6, 7, 8, 27, 28, 29, 30),
                          "ground route crossed the river at %r" % ((col, row),))
        jump_field = _independent_field(OVERLAY, True, 1, S.MOVING)
        self.assertEqual(_route_cost(jump_field, (18, 27), jump.route),
                         _dijkstra_cost(jump_field, 27 * WIDTH + 18, 36 * WIDTH + 18))

    def test_cross_water_by_jumping_targets_the_first_land_cell_beyond_the_river(self):
        # Goal-first route: land at row 36, then water rows 31 and 30. The next
        # waypoint (last) is water, so the jump must replace the route with the
        # first land cell beyond it and request the JUMPING state.
        component = MovementState()
        component.route = Route.of(36 * WIDTH + 18, 31 * WIDTH + 18, 30 * WIDTH + 18)
        owner = types.SimpleNamespace(
            x=18 * CELL_UNITS + CELL_UNITS // 2,
            y=25 * CELL_UNITS + CELL_UNITS // 2,
        )
        chain = _JumpChain()
        cross_water_by_jumping(component, owner,
                               MovementConfig().with_jump(True, 500),
                               MovementGlobals.for_standard_arena(WIDTH),
                               GRID, chain)
        self.assertEqual(component.route.to_array(), [36 * WIDTH + 18])
        self.assertEqual(component.jump_total_distance, 11 * CELL_UNITS)
        self.assertEqual(chain.requests, [S.JUMPING])


if __name__ == "__main__":
    unittest.main()
