# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/TileMap.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The static cell map of an arena: one flag word per 500-unit routing cell.

Cells are addressed by column (x, to the right) and row (y, counted from the top of
the map as the data lists it) and are stored row-major, so a cell's id is
``row * width + column``. This is the same id space routes use.

Only the low seven bits of each published value take part in routing:

- bits 0-1: road id (lane), 0 for none
- bit 4: not placeable (arena corners and the king tower footprint)
- bit 5: water
- bit 6: blocked (unused on the standard map)

Higher bits exist in the published data for a few cells but no routing rule reads
them, so they are masked away at construction. Instances are immutable.
"""

from ._tilemap_data import TILEMAP_1V1, TILEMAP_HEIGHT, TILEMAP_WIDTH

# Side length of one routing cell in game units.
CELL_UNITS = 500

# Mask of the bits that take part in routing.
ROUTING_BITS_MASK = 0x7F

# Bit mask of the road id (lane) carried by a cell.
ROAD_ID_MASK = 0x3

# Bit set on cells where a card may not be deployed.
NOT_PLACEABLE_BIT = 1 << 4

# Bit set on water cells.
WATER_BIT = 1 << 5

# Bit set on cells that are blocked outright.
BLOCKED_BIT = 1 << 6

_STANDARD_1V1 = None


class TileMap:
    """The static cell map of an arena."""

    def __init__(self, width, height, raw_values):
        if width <= 0 or height <= 0:
            raise ValueError("tile map must be at least 1x1, got %dx%d" % (width, height))
        if len(raw_values) != width * height:
            raise ValueError("expected %d cell values, got %d" % (width * height, len(raw_values)))
        self._width = width
        self._height = height
        self._bits = [v & ROUTING_BITS_MASK for v in raw_values]
        self._road_cells = _road_cells(width, height, self._bits)

    @property
    def width(self):
        return self._width

    @property
    def height(self):
        return self._height

    def width_units(self):
        return self._width * CELL_UNITS

    def height_units(self):
        return self._height * CELL_UNITS

    def bits(self, col, row):
        """The routing flag word of a cell: the published value masked to its low seven bits."""
        if not self.contains(col, row):
            raise IndexError("cell (%d, %d) is outside the map" % (col, row))
        return self._bits[row * self._width + col]

    def contains(self, col, row):
        return 0 <= col < self._width and 0 <= row < self._height

    def index(self, col, row):
        """Row-major cell id of a column and row, without a bounds check."""
        return row * self._width + col

    def col_of(self, index):
        return index % self._width

    def row_of(self, index):
        return index // self._width

    def road_id(self, col, row):
        """Road id (lane) of a cell, 0 when the cell carries no road."""
        return self.bits(col, row) & ROAD_ID_MASK

    def is_water(self, col, row):
        return (self.bits(col, row) & WATER_BIT) != 0

    def is_not_placeable(self, col, row):
        return (self.bits(col, row) & NOT_PLACEABLE_BIT) != 0

    def road_cells(self):
        """The road cells in the lane search's order: three entries a cell (col, row, road id)."""
        return self._road_cells


def _road_cells(width, height, bits):
    """The road cells of a map in scan order, columns outer and rows inner."""
    roads = []
    for col in range(width):
        for row in range(height):
            road_id = bits[row * width + col] & ROAD_ID_MASK
            if road_id >= 1:
                roads.append(col)
                roads.append(row)
                roads.append(road_id)
    return roads


def standard_1v1():
    """The standard 1v1 arena map, 36 by 64 cells; built once and shared."""
    global _STANDARD_1V1
    if _STANDARD_1V1 is None:
        _STANDARD_1V1 = TileMap(TILEMAP_WIDTH, TILEMAP_HEIGHT, TILEMAP_1V1)
    return _STANDARD_1V1
