# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/FootprintOverlay.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Builds the dynamic cost overlay: the per-tick layer that makes a building's cells
expensive to route through.

The build runs once per tick, before any component pass, over the match's live entity
list in creation order. Every entity that is of the routing virtual type and answers
that it occludes has a square box stamped around it at the grid's building cost, and
its id is folded into a running hash of its own side. Afterwards each side's change
flag says whether that side's hash differs from the previous build's, which is what
route retention consults to decide whether a cached route may be kept.

The flags therefore react to **which** occluders exist and in what order, not to
where they are: a building that appears or disappears raises its side's flag for one
tick, while a building that merely moves does not.

An entity answers that it occludes when it is a building, or when its row sets
IsOccluder and it has no movement component or its movement component found it, on
the last pass, where its tick began: such a character stamps while it stands still.

The end-of-tick rotation that turns the overlay just built into the previous one is
:meth:`CellGrid.swap` and belongs to the tick driver, not to this class.
"""

from .fixedmath import div, i32
from .tilemap import CELL_UNITS

# Virtual type of the entities the build considers; everything else is skipped.
ROUTING_ENTITY_TYPE = 5

# Number of sides that carry a hash and a change flag.
SIDES = 2

# How far the running hash is rotated right before each id is folded in.
HASH_ROTATION = 31

# Constant added to every id folded into the running hash.
HASH_ID_OFFSET = 9


def rasterize(grid, x, y, half_width, half_height, cost):
    """Stamps one square box into the current overlay and records its cell bounds.

    The box is anchored on the cell edge at or after the position, not on the
    position itself, so two entities less than a cell apart can stamp the same cells.
    From that anchor the box reaches ``half_width`` to the left and right and
    ``half_height`` up and down. If any side of the box would leave the grid nothing
    is stamped at all, not even the part that fits, and the footprint is not recorded.

    Cells take the larger of their present value and ``cost``, so overlapping
    footprints do not add up.

    Returns the packed cell bounds of the stamped box, or None when the box leaves
    the grid.
    """
    width = grid.width
    height = grid.height
    anchor_x = div(x - 1, CELL_UNITS) * CELL_UNITS + CELL_UNITS
    low_x = anchor_x - half_width
    if low_x < 0:
        return None
    anchor_y = div(y - 1, CELL_UNITS) * CELL_UNITS + CELL_UNITS
    low_y = anchor_y - half_height
    if low_y < 0:
        return None
    high_x = anchor_x + half_width
    if high_x >= width * CELL_UNITS:
        return None
    high_y = anchor_y + half_height
    if high_y >= height * CELL_UNITS:
        return None
    last_col = div(high_x - 1, CELL_UNITS)
    first_col = low_x // CELL_UNITS
    first_row = low_y // CELL_UNITS
    last_row = div(high_y - 1, CELL_UNITS)
    packed = pack_footprint(first_col, last_col, first_row, last_row)
    grid.footprints.append(packed)
    if first_row > last_row or first_col > last_col:
        return packed
    overlay = grid.current
    cells = last_col - first_col + 1
    stamp = [cost] * cells
    for start in range(first_row * width + first_col, last_row * width + first_col + 1, width):
        if max(overlay[start:start + cells]) <= cost:
            overlay[start:start + cells] = stamp
            continue
        for index in range(start, start + cells):
            if cost > overlay[index]:
                overlay[index] = cost
    return packed


def build_overlay(grid, entities):
    """Rebuilds the overlay for one tick from the match's live entity list.

    The list must be in creation order, because the per-side hash folds ids in that
    order and two different orders of the same ids hash differently.

    When dynamic occlusions are disabled nothing is stamped, the overlay stays
    inactive and both hashes are set to zero - which itself raises the change flags
    once, on the first build after the feature was last on.

    Returns the footprints stamped by this build, in entity order, excluding entities
    whose box left the grid.
    """
    grid.footprints = []
    stamped = []
    hashes = [0] * SIDES
    if grid.dynamic_enabled() == 0:
        _update_flags(grid, hashes)
        return stamped
    grid.footprint_counter = 0
    grid.active = 1
    for entity in entities:
        if entity.type != ROUTING_ENTITY_TYPE:
            continue
        if not entity.occludes_cells():
            continue
        radius = entity.collision_radius
        packed = rasterize(grid, entity.x, entity.y, radius, radius, grid.building_cost)
        if packed is not None:
            stamped.append(packed)
        side = entity.side
        if 0 <= side <= SIDES - 1:
            hashes[side] = i32(_rotate_right(i32(hashes[side]), HASH_ROTATION)
                               + entity.id + HASH_ID_OFFSET)
    _update_flags(grid, hashes)
    return stamped


def _rotate_right(value, distance):
    """Java ``Integer.rotateRight``: rotates the 32-bit pattern right by ``distance``."""
    value &= 0xFFFFFFFF
    return ((value >> distance) | (value << (32 - distance))) & 0xFFFFFFFF


def _update_flags(grid, hashes):
    """Stores the new per-side hashes and raises the change flag of every side whose hash moved."""
    previous_hashes = grid.hash
    changed = [0] * SIDES
    for side in range(SIDES):
        changed[side] = 1 if hashes[side] != previous_hashes[side] else 0
    grid.hash = [hashes[0], hashes[1]]
    grid.changed = changed


def pack_footprint(first_col, last_col, first_row, last_row):
    """Packs the cell bounds of a footprint.

    The four bytes are, from the top, the first column, the last column, the first
    row and the last row. Stored as an unsigned 32-bit value so the ``>>>``-style
    unpackers below read it back exactly as the reference does.
    """
    return ((last_col << 16) | (first_col << 24) | (first_row << 8) | last_row) & 0xFFFFFFFF


def footprint_first_col(packed):
    """Leftmost column a packed footprint covers."""
    return (packed >> 24) & 0xFF


def footprint_last_col(packed):
    """Rightmost column a packed footprint covers."""
    return (packed >> 16) & 0xFF


def footprint_first_row(packed):
    """Topmost row a packed footprint covers."""
    return (packed >> 8) & 0xFF


def footprint_last_row(packed):
    """Bottommost row a packed footprint covers."""
    return packed & 0xFF
