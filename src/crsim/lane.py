# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/LaneAssignment.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Which road (lane) a world position belongs to.

The answer is the road id of the road cell nearest to the position's own cell,
measured in squared cell distance, with ties going to the first cell in column-major
order (columns outer, rows inner). A map with no road cells, or with no columns,
answers 0.

A second form takes a reference position, which is where a card was dropped. It runs
the same nearest-road search a second time from the reference's column and, when both
searches agree and the position and the reference lie on opposite halves of the arena
in the direction from the position to the reference, swaps the two lane ids so the
unit is assigned to the far lane rather than the near one. A reference of -1, or a
set flag, skips all of that.

A unit's lane is written once when it is created and never recomputed.
"""

from .fixedmath import div
from .tilemap import CELL_UNITS, ROAD_ID_MASK


def road_cells(width, height, tiles):
    """The road cells of a map in scan order, columns outer and rows inner.

    Three entries a cell: its column, its row and its road id. A cell with no road
    takes no part in either search, so a search over these alone answers as one over
    the whole map.
    """
    roads = []
    for col in range(width):
        for row in range(height):
            road_id = tiles.bits(col, row) & ROAD_ID_MASK
            if road_id >= 1:
                roads.append(col)
                roads.append(row)
                roads.append(road_id)
    return roads


def nearest_road(roads, col, row):
    """Road id of the road cell nearest to a given cell, 0 when the map carries no road.

    Distance is squared cell distance. The scan runs columns outer and rows inner and
    keeps the first cell at the best distance, so a tie is decided by that order and
    not by direction.
    """
    best = 0
    best_distance = 0x7FFFFFFF
    for i in range(0, len(roads), 3):
        dx = roads[i] - col
        dy = roads[i + 1] - row
        distance = dy * dy + dx * dx
        if distance < best_distance:
            best = roads[i + 2]
            best_distance = distance
    return best


def lane(map_, x, y, reference_x, flag):
    """Road id (lane) of a world position.

    ``map_`` is a :class:`~crsim.tilemap.TileMap`; its width is the halves' source.
    ``reference_x`` is a second position's x in game units, or -1 for the plain
    search. ``flag``: when its low bit is set the reference is ignored, as if it were -1.
    """
    return _lane(map_.road_cells(), map_.width, x, y, reference_x, flag)


def _lane(roads, half_source, x, y, reference_x, flag):
    col = div(x, CELL_UNITS)
    row = div(y, CELL_UNITS)
    if reference_x == -1 or (flag & 1) != 0:
        return nearest_road(roads, col, row)
    # The position's column is recomputed five units to the right for the halves
    # comparison only.
    shifted_col = div(x + 5, CELL_UNITS)
    reference_col = div(reference_x, CELL_UNITS)
    half = div(half_source, 2)

    nearest_to_position = 0
    distance_to_position = 0x7FFFFFFF
    nearest_to_reference = -1
    distance_to_reference = 0x7FFFFFFF
    opposite_halves = False

    for i in range(0, len(roads), 3):
        scan_col = roads[i]
        scan_row = roads[i + 1]
        road_id = roads[i + 2]
        dy2 = (scan_row - row) * (scan_row - row)
        distance_from_reference = dy2 + (scan_col - reference_col) * (scan_col - reference_col)
        distance_from_position = dy2 + (scan_col - col) * (scan_col - col)
        if distance_from_reference < distance_to_reference:
            nearest_to_reference = road_id
            distance_to_reference = distance_from_reference
        # An equal distance still refreshes the halves flag, although it does not take
        # the road.
        closer = distance_from_position <= distance_to_position
        if distance_from_position < distance_to_position:
            nearest_to_position = road_id
            distance_to_position = distance_from_position
        if closer and not opposite_halves:
            # Once set the flag is never cleared again.
            if reference_x > x:
                opposite_halves = reference_col > half and shifted_col <= half
            elif reference_x == x:
                opposite_halves = False
            else:
                opposite_halves = reference_col < half and shifted_col >= half

    if opposite_halves and nearest_to_position == nearest_to_reference:
        if nearest_to_reference == 1:
            return 2
        return 1 if nearest_to_reference == 2 else nearest_to_reference
    return nearest_to_position
