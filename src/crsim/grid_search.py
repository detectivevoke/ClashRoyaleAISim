# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/RouteSearchWrapper.java
# and GridSearchService.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""What happens between "route me from this cell to that cell" and the route search
itself, plus the one-whole-route-query entry point.

The wrapper does three things, in order: the start cell is validated, a goal the unit
could not enter is moved to the nearest cell it can, and both cells are turned into
row-major node ids. If any of the three fails the caller is told there is no route
rather than being handed a search that cannot succeed.

The goal adjustment scans a square window around the goal whose half-size is the
straight-line cell distance from the start to the goal, clipped to the map. Inside
that window it keeps the usable cell closest to the original goal in squared cell
distance, rows ascending and columns ascending, first one winning a tie. A window
with no width or no height, or with no usable cell in it, gives up.

The service composes the cost lookup, the wrapper and the search with the standard
game's settings: the published heuristic method and weight, the accumulating mode off
while the newer route search is in force, open nodes refreshed, closed nodes not
reopened, and no expansion budget.
"""

from . import globals as _g
from .cell_costs import cost_lookup
from .fixedmath import i32, isqrt
from .route import Route
from .route_search import RouteSearchResult, search_with_lookup

# The budget route preparation passes: none, so the search expands as many nodes as it needs.
UNLIMITED_BUDGET = 0


def start_is_valid(width, height, col, row, flags, water_bit=None, shortcut=False):
    """Whether a unit may start a route from the given cell.

    Route preparation always asks with a flag of zero, and then only the bounds test
    applies: every cell inside the map is a valid start, water and building footprints
    included. With the low bit of the flag set the cell's water bit rejects the start
    instead, unless the shortcut applies.
    """
    if col < 0 or row < 0 or col >= width or row >= height:
        return False
    if shortcut:
        return True
    if flags & 1:
        return water_bit(col, row) == 0
    return True


def search_wrapper(width, height, cost, start_col, start_row, goal_col, goal_row, adjust,
                   start_valid=None):
    """Validates the start, adjusts the goal and converts both to node ids.

    Returns ``(start_node, goal_node)`` or ``None`` when there is no route to look for.
    """
    if start_valid is None:
        start_valid = start_is_valid(width, height, start_col, start_row, 0, None, False)
    if not start_valid:
        return None
    col = goal_col
    row = goal_row
    if cost(col, row) == -1 and (adjust & 1) != 0:
        reach = isqrt(i32(i32((col - start_col) * (col - start_col))
                          + i32((row - start_row) * (row - start_row))))
        low_col = _clip_window_edge(col - reach, width)
        low_row = _clip_window_edge(row - reach, height)
        high_col = _clip_window_edge(col + reach, width)
        high_row = _clip_window_edge(row + reach, height)
        if high_col <= low_col or high_row <= low_row:
            return None
        best = 0x7FFFFFFF
        best_col = -1
        best_row = -1
        for scan_row in range(low_row, high_row):
            for scan_col in range(low_col, high_col):
                distance = i32(
                    i32((scan_col - col) * (scan_col - col))
                    + i32((scan_row - row) * (scan_row - row))
                )
                if cost(scan_col, scan_row) != -1 and distance < best:
                    best = distance
                    best_col = scan_col
                    best_row = scan_row
        if best_col == -1:
            return None
        col = best_col
        row = best_row
    if cost(col, row) == -1:
        return None
    return (start_row * width + start_col, row * width + col)


def _clip_window_edge(edge, extent):
    """Clips one edge of the adjustment window: an edge at or below zero becomes zero,
    otherwise it is capped at the map's extent."""
    return min(edge, extent) if edge > 0 else 0


def search(grid, costs, state, lane, water_permission, alternate_water_permission,
           start_col, start_row, goal_col, goal_row, adjust):
    """One whole route query, the way route preparation asks for it.

    Returns a :class:`RouteSearchResult`. When the wrapper gives up, the result holds
    an empty route, zeroed counters and the budget unspent.
    """
    lookup = cost_lookup(grid, costs, state, lane, water_permission, alternate_water_permission)
    nodes = search_wrapper(grid.width, grid.height, lookup, start_col, start_row,
                           goal_col, goal_row, adjust)
    if nodes is None:
        return RouteSearchResult(Route(), [0, 0, 0, 0], UNLIMITED_BUDGET)
    # The grid's own working arrays: a search clears them first, and nothing it answers
    # refers to them, so every search of the battle reuses them.
    return search_with_lookup(
        grid.width,
        grid.height,
        lookup,
        nodes[0],
        nodes[1],
        _g.PATHFINDING_HEURISTIC_METHOD,
        _g.PATHFINDING_DEFAULTHEURISTIC_COST,
        not _g.NEW_PATHFINDING_CODE,
        _g.PATHFINDING_REFRESH_OPENNODES,
        _g.PATHFINDING_REOPEN_CLOSEDNODES,
        UNLIMITED_BUDGET,
        grid.search_buffers,
    )


def route(grid, costs, state, lane, water_permission, alternate_water_permission,
          start_col, start_row, goal_col, goal_row, adjust):
    """Routes a unit from one cell to another.

    Returns the route, goal first with the next waypoint last, or an empty route when
    there is none.
    """
    return search(grid, costs, state, lane, water_permission, alternate_water_permission,
                  start_col, start_row, goal_col, goal_row, adjust).route
