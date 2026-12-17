# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/Relocation.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Moving a point off water, used when a unit is pushed or placed onto the river.

The point is first clamped 250 units inside every edge of the arena. If its cell is
not water it is returned as it stands. Otherwise the neighbourhood is scanned for the
nearest dry point: rows 500 units apart around the point's own y and columns from 2250
units left of it to 2750 units right of it, all measured at cell centres. The
candidate with the smallest approximate distance from the clamped point wins, and the
first one found wins a tie. If none qualifies, the clamped point is returned unchanged
even though it is on water.

A reference y narrows the rows: rows strictly below the point when the reference lies
below it, rows above when it lies above, and all eleven rows when the two are equal or
when the reference is -1. The caller uses this to keep a unit on the side of the river
it came from.

**Packing.** The result packs x in the low half and y in the high half, which is the
opposite orientation from the endpoint scan's. Always unpack with :func:`unpack_x`
and :func:`unpack_y` rather than by hand.
"""

from .fixedmath import approx_distance, div, i32
from .tilemap import CELL_UNITS

# Distance kept from every arena edge when the point is clamped.
EDGE_MARGIN = 250

# Lowest row offset scanned, in rows of one cell.
ROW_SPAN = 5

# Leftmost column offset scanned, in game units, before the 3250-unit recentring.
COLUMN_SCAN_START = -5500

# Offset added to a scanned column to place it at a cell centre right of the point.
COLUMN_RECENTRE = 3250


def relocate(width, height, x, y, reference_y, water):
    """Moves a point off water, or leaves it where it is.

    ``water`` is a callable ``(col, row) -> int`` answering 1 for a water cell.
    Returns the new position packed as ``x | (y << 16)``.
    """
    clamped_x = min(max(x, EDGE_MARGIN), width * CELL_UNITS - EDGE_MARGIN)
    clamped_y = min(max(y, EDGE_MARGIN), height * CELL_UNITS - EDGE_MARGIN)
    start_col = div(clamped_x, CELL_UNITS)
    start_row = div(clamped_y, CELL_UNITS)
    if (water(start_col, start_row) & 1) == 0:
        return pack(clamped_x, clamped_y)

    if reference_y == -1:
        first_row_offset = -ROW_SPAN
        last_row_offset = ROW_SPAN
    elif clamped_y < reference_y:
        first_row_offset = 1
        last_row_offset = ROW_SPAN
    else:
        first_row_offset = -ROW_SPAN
        last_row_offset = 0 if clamped_y > reference_y else ROW_SPAN

    best = 0x7FFFFFFF
    best_x = clamped_x
    best_y = clamped_y
    for row_offset in range(first_row_offset, last_row_offset + 1):
        candidate_y = row_offset * CELL_UNITS + clamped_y + EDGE_MARGIN
        if candidate_y < 0:
            continue
        dy = candidate_y - clamped_y
        candidate_row = div(candidate_y, CELL_UNITS)
        dx = COLUMN_SCAN_START
        while dx < 0:
            candidate_x = clamped_x + dx + COLUMN_RECENTRE
            if candidate_x < 0:
                dx += CELL_UNITS
                continue
            if candidate_x >= width * CELL_UNITS or candidate_y >= height * CELL_UNITS:
                dx += CELL_UNITS
                continue
            if (water(div(candidate_x, CELL_UNITS), candidate_row) & 1) != 0:
                dx += CELL_UNITS
                continue
            distance = approx_distance(dx + COLUMN_RECENTRE, dy)
            if distance < best:
                best = distance
                best_y = candidate_y
                best_x = candidate_x
            dx += CELL_UNITS
    return pack(best_x, best_y)


def pack(x, y):
    """Packs a relocated position as ``x | (y << 16)`` (Java int semantics)."""
    return i32(x | (y << 16))


def unpack_x(packed):
    """The x of a position packed by :func:`relocate`, which lives in the low half."""
    return packed & 0xFFFF


def unpack_y(packed):
    """The y of a position packed by :func:`relocate`, which lives in the high half.

    The shift is arithmetic, matching how the movement code reads the value back.
    """
    return packed >> 16
