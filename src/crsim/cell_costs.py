# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/CellCosts.java
# and CellCostField.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""What one cell costs a unit to enter, and the whole row-major cost array the route
search reads.

The rule is a fixed chain of tests and the order matters, because an earlier branch
hides a later one:

1. A cell outside the map costs -1, which rejects it outright.
2. A water cell costs the water weight when a unit is supplied and either of its two
   water permissions is set, and the blocked weight otherwise. This is tested before
   the blocked bit, so a cell that is both water and blocked follows the water rule.
3. A cell with the blocked bit costs the blocked weight.
4. A unit in one of the three pathfinding states costs every remaining cell the
   default weight. This returns before the road rule, so roads give a pathfinding
   unit no discount.
5. A cell carrying a road costs the matching-road weight when a unit is supplied and
   its lane equals that road, the plain road weight otherwise; a cell with no road
   costs the default weight.
6. While the overlay is active the answer is raised to the overlay's own value for
   that cell - a maximum, not a sum, so an overlay below the base cost changes nothing.

"A unit is supplied" is the ``entity_present`` argument: the same rule is also asked
about a bare cell, and then the water permission, the lane and the pathfinding states
play no part.
"""

from . import globals as _g
from .state import INGAME_PATHFIND, ROUTE_FOLLOWING_ALTERNATE, SPAWN_PATHFIND
from .tilemap import BLOCKED_BIT, ROAD_ID_MASK, WATER_BIT


class CellCosts:
    """The six per-cell weights the route search charges, as one immutable set.

    A cell's weight is multiplied by the step factor of the move that enters it (10
    for a cardinal step, 14 for a diagonal one), so these are relative numbers rather
    than distances. The blocked weight is not a rejection: a blocked cell can still be
    crossed, it simply costs twenty times an ordinary one, which is what makes a unit
    walk to a bridge rather than into the river.
    """

    def __init__(self, water_cost, blocked_cost, building_cost, default_cost,
                 road_cost, matching_road_cost):
        self.water_cost = water_cost
        self.blocked_cost = blocked_cost
        self.building_cost = building_cost
        self.default_cost = default_cost
        self.road_cost = road_cost
        self.matching_road_cost = matching_road_cost


def standard():
    """The costs of the standard game, taken from the globals."""
    return CellCosts(
        _g.PATHFINDING_WATER_COST,
        _g.PATHFINDING_BLOCKED_COST,
        _g.PATHFINDING_BUILDING_COST,
        _g.PATHFINDING_DEFAULT_COST,
        _g.PATHFINDING_ROAD_COST,
        _g.PATHFINDING_MATCHINGROAD_COST,
    )


def _is_pathfinding_state(state):
    """The three states in which every cell costs the default weight."""
    return state == SPAWN_PATHFIND or state == INGAME_PATHFIND or state == ROUTE_FOLLOWING_ALTERNATE


def cell_cost(width, height, col, row, tile_bits, costs, entity_present,
              water_permission, alternate_water_permission, state, lane,
              dynamic_active, occlusion_cost):
    """Cost of one cell for one unit, or -1 when the cell is outside the map."""
    if col < 0 or row < 0 or col >= width or row >= height:
        return -1
    if tile_bits & WATER_BIT:
        may_enter_water = entity_present and (water_permission or alternate_water_permission)
        return costs.water_cost if may_enter_water else costs.blocked_cost
    if tile_bits & BLOCKED_BIT:
        return costs.blocked_cost
    if entity_present and _is_pathfinding_state(state):
        return costs.default_cost
    road_id = tile_bits & ROAD_ID_MASK
    if road_id != 0:
        cost = costs.matching_road_cost if (entity_present and lane == road_id) else costs.road_cost
    else:
        cost = costs.default_cost
    return max(cost, occlusion_cost) if dynamic_active else cost


def cost_lookup(grid, costs, state, lane, water_permission, alternate_water_permission):
    """A cost lookup over a grid for one unit, reading the live tile map and overlay.

    It answers -1 outside the map, which is what the search wrapper's goal adjustment
    tests for.
    """
    width = grid.width
    height = grid.height
    # cell_cost with entity_present=True inlined: the route search asks this once
    # per newly reached cell. Everything but the overlay (grid.current, swapped
    # every tick) and grid.active is fixed for the lookup's life, so it is read
    # once here; the tile words are the static map's own list.
    bits = grid.tile_map._bits
    water = (costs.water_cost if (water_permission or alternate_water_permission)
             else costs.blocked_cost)
    blocked = costs.blocked_cost
    default = costs.default_cost
    road = costs.road_cost
    matching_road = costs.matching_road_cost
    pathfinding = _is_pathfinding_state(state)

    def lookup(col, row):
        if col < 0 or row < 0 or col >= width or row >= height:
            return -1
        index = row * width + col
        tile_bits = bits[index]
        if tile_bits & WATER_BIT:
            return water
        if tile_bits & BLOCKED_BIT:
            return blocked
        if pathfinding:
            return default
        road_id = tile_bits & ROAD_ID_MASK
        if road_id != 0:
            cost = matching_road if lane == road_id else road
        else:
            cost = default
        if grid.active != 0:
            occlusion_cost = grid.current[index]
            return occlusion_cost if occlusion_cost > cost else cost
        return cost

    return lookup


def cost_field(grid, costs, state, lane, water_permission, alternate_water_permission):
    """The whole cost array for one unit, row-major with one entry per cell."""
    lookup = cost_lookup(grid, costs, state, lane, water_permission, alternate_water_permission)
    width = grid.width
    height = grid.height
    field = [0] * (width * height)
    for i in range(len(field)):
        field[i] = lookup(i % width, i // width)
    return field
