# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/ReferenceEndpoint.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Which cell a unit walks to in order to reach its target.

This is not where the unit will stand when it attacks; it is the cell the route search
is asked to reach. The scan covers a square of cells around the target's own cell,
reaching ``range / 500 + 1`` cells each way and clipped to the map. Rows are visited
from low to high. Within a row, columns are visited left to right while the unit
stands strictly left of the arena's centre line and right to left otherwise, so a
unit exactly on the centre line scans right to left.

A cell qualifies when the cell-acceptance test takes it and its centre is within
``range`` of the target, measured centre to centre. Qualifying cells are then ranked:

- rank 2, the preferred rank, for an ordinary cell;
- rank 1 for a cell the unit would rather not stop on.

Which cells fall to rank 1 depends on two published rules and on a per-unit flag. For
a ground unit water is rank 1, and so is a cell covered by a building footprint while
the ground-avoid-buildings rule is on. For a unit whose flag is set, the
flying-no-water rule being on makes every cell rank 2; with that rule off, water is
rank 1 again. A higher rank always wins; within a rank the cell closest to the
**unit** wins, and the first cell reached wins a tie.

Rank 1 is a preference, not a rejection. The acceptance test that could reject a cell
is asked with a flag that makes it take every cell inside the map.

The result packs the column in the high half and the row in the low half, which is
the opposite orientation from a relocated position's. Unpack with
:func:`unpack_col` and :func:`unpack_row`.
"""

from .tilemap import CELL_UNITS

# The preferred rank: a cell with nothing against it.
RANK_PLAIN = 2

# The rank of a cell the unit would rather not stop on.
RANK_AVOIDED = 1


class Destination:
    """Where the caller was told to go.

    The two numbers are cell coordinates on the ordinary branch but raw **world**
    coordinates on the fallback branch, which is why the branch is reported.
    """

    def __init__(self, x, y, fallback):
        self.x = x
        self.y = y
        self.fallback = fallback

    def __repr__(self):
        return "Destination(x=%d, y=%d, fallback=%r)" % (self.x, self.y, self.fallback)


def every_cell_in_bounds(width, height):
    """The cell acceptance the routing code actually supplies: every cell inside the map."""
    return lambda col, row: 1 if (0 <= col < width and 0 <= row < height) else 0


def select_endpoint(width, height, unit_x, unit_y, target_col, target_row, range_,
                    avoidance_rule_flag, flying_no_water, ground_avoid_buildings,
                    accepted, target_distance_squared, water_bit, overlay_blocked,
                    visitor=None):
    """Chooses the cell a unit should walk to in order to reach its target.

    Returns the chosen cell packed as ``(col << 16) | row``, or -1 when no cell
    qualified.
    """
    extent = range_ // CELL_UNITS + 1
    low_col = max(target_col - extent, 0)
    high_col = min(target_col + extent, width - 1)
    low_row = max(target_row - extent, 0)
    high_row = min(target_row + extent, height - 1)
    use_water_rank = (not avoidance_rule_flag) or (not flying_no_water)
    use_overlay_rank = (not avoidance_rule_flag) and ground_avoid_buildings
    # A unit exactly on the centre line scans right to left, because the test is strict.
    left_to_right = unit_x < width * (CELL_UNITS // 2)

    best = -1
    best_rank = 0
    best_distance = 0x7FFFFFFF
    for row in range(low_row, high_row + 1):
        columns = high_col - low_col + 1
        for step in range(columns):
            col = low_col + step if left_to_right else high_col - step
            if visitor is not None:
                visitor(col, row)
            if accepted(col, row) == 0:
                continue
            centre_x = col * CELL_UNITS + CELL_UNITS // 2
            centre_y = row * CELL_UNITS + CELL_UNITS // 2
            distance = (centre_x - unit_x) * (centre_x - unit_x) + (centre_y - unit_y) * (centre_y - unit_y)
            # Once the best is of the preferred rank, a cell no nearer to the unit cannot
            # beat it, whatever its distance to the target and its rank: its tests are
            # skipped, a speed choice only. The acceptance test above is still asked of
            # every cell, as it may be stateful.
            if best_rank == RANK_PLAIN and distance >= best_distance:
                continue
            if target_distance_squared(centre_x, centre_y) > range_ * range_:
                continue
            if use_water_rank:
                if water_bit(col, row) != 0:
                    rank = RANK_AVOIDED
                elif use_overlay_rank and overlay_blocked(col, row) != 0:
                    rank = RANK_AVOIDED
                else:
                    rank = RANK_PLAIN
            else:
                rank = RANK_AVOIDED if (use_overlay_rank and overlay_blocked(col, row) != 0) else RANK_PLAIN
            if rank > best_rank or (rank == best_rank and distance < best_distance):
                best = (col << 16) | row
                best_rank = rank
                best_distance = distance
    if best_distance == 0x7FFFFFFF:
        return -1
    # The cell that won is offered to the acceptance test once more and the answer is
    # discarded. It is kept because the test may be stateful.
    accepted(best >> 16, best & 0xFFFF)
    return best


def select_endpoint_in_bounds(width, height, unit_x, unit_y, target_col, target_row,
                              range_, use_water_rank, use_overlay_rank, target_x, target_y,
                              bits, bits_width, overlay, overlay_width):
    """:func:`select_endpoint` for the acceptance the routing code supplies.

    The same ranking with the stock answers inlined: every scanned cell is inside the
    map (the square is clipped), so ``every_cell_in_bounds`` accepts each one and is
    stateless, and the final re-ask is dropped. Water is bit 5 of the static ``bits``
    word, the overlay is the row-major ``overlay`` list. Rows and columns are visited
    from the unit outwards, so the walk ends at the first cell farther than a preferred
    one already held; among equals the cell ``select_endpoint`` reaches first (lowest
    row, then its column order) wins. Same answer as ``select_endpoint``.
    """
    half = CELL_UNITS // 2
    extent = range_ // CELL_UNITS + 1
    low_col = max(target_col - extent, 0)
    high_col = min(target_col + extent, width - 1)
    low_row = max(target_row - extent, 0)
    high_row = min(target_row + extent, height - 1)
    if low_col > high_col:
        return -1
    range_squared = range_ * range_
    # (squared distance to the unit, place in select_endpoint's order, cell,
    # squared distance to the target), nearest to the unit first.
    sign = 1 if unit_x < width * half else -1
    columns = []
    for col in range(low_col, high_col + 1):
        centre = col * CELL_UNITS + half
        to_target = (centre - target_x) * (centre - target_x)
        if to_target <= range_squared:
            columns.append(((centre - unit_x) * (centre - unit_x), sign * col, col, to_target))
    columns.sort()
    rows = []
    for row in range(low_row, high_row + 1):
        centre = row * CELL_UNITS + half
        to_target = (centre - target_y) * (centre - target_y)
        if to_target <= range_squared:
            rows.append(((centre - unit_y) * (centre - unit_y), row, to_target))
    rows.sort()
    best = -1
    best_rank = 0
    best_distance = 0x7FFFFFFF
    best_row = best_order = 0
    for dy_unit, row, dy_target in rows:
        if best_rank == RANK_PLAIN and dy_unit > best_distance:
            break
        bits_row = row * bits_width
        overlay_row = row * overlay_width
        for dx_unit, order, col, dx_target in columns:
            distance = dx_unit + dy_unit
            if best_rank == RANK_PLAIN and distance > best_distance:
                break
            if dx_target + dy_target > range_squared:
                continue
            if use_water_rank and (bits[bits_row + col] >> 5) & 1:
                rank = RANK_AVOIDED
            elif use_overlay_rank and overlay[overlay_row + col] != 0:
                rank = RANK_AVOIDED
            else:
                rank = RANK_PLAIN
            if rank > best_rank or (rank == best_rank and (
                    distance < best_distance or (distance == best_distance
                                                 and (row, order) < (best_row, best_order)))):
                best = (col << 16) | row
                best_rank = rank
                best_distance = distance
                best_row = row
                best_order = order
    if best_distance == 0x7FFFFFFF:
        return -1
    return best


def reference_endpoint_and_fallback(packed, target_world_x, target_world_y):
    """Turns a packed endpoint into the destination its caller uses.

    A negative packed value means "no endpoint was found". The caller then reads the
    target's **world** position into the same two registers the cell would have gone
    into, without converting it to cells. That is surprising, and it is what the
    standard game does, so it is not normalised here; ``fallback`` says which branch
    was taken.
    """
    if packed < 0:
        return Destination(target_world_x, target_world_y, True)
    return Destination(unpack_col(packed), unpack_row(packed), False)


def unpack_col(packed):
    """The column of a packed endpoint, which lives in the high half."""
    return packed >> 16


def unpack_row(packed):
    """The row of a packed endpoint, which lives in the low half."""
    return packed & 0xFFFF
