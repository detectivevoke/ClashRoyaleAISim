# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/CellGrid.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Per-match routing state of one arena: the static cell map plus the dynamic cost
overlay that buildings stamp into.

This is a plain data holder. The overlay builder writes ``current``, ``footprints``,
``hash``, ``changed`` and ``active``; the cell tests, route preparation and the grid
move read them. No routing rule lives here.

Two overlays are kept. ``current`` is the one being built or just built for this tick
and ``previous`` is the one from the tick before; route preparation compares them to
decide whether a cached route is still good. :meth:`swap` performs the end-of-tick
rotation. ``hash`` and ``changed`` hold one entry per side (0 and 1).
Overlay arrays are row-major with one entry per cell, so a cell's slot is
``row * width + column``, the same id space routes use.
"""

from ._cext import zero_list as _c_zero_list
from .route_search import _Buffers

SIDES = 2

_ZERO_ROWS = {}


def _zeros(cells):
    """A shared all-zero list of ``cells`` entries, copied from (never written)."""
    zeros = _ZERO_ROWS.get(cells)
    if zeros is None:
        zeros = _ZERO_ROWS[cells] = [0] * cells
    return zeros


class CellGrid:
    def __init__(self, tile_map, dynamic_occlusions, building_cost):
        self.tile_map = tile_map
        self.width = tile_map.width
        self.height = tile_map.height
        self.dynamic_occlusions_enabled = dynamic_occlusions
        self.building_cost = building_cost
        cells = self.width * self.height
        self.current = [0] * cells
        self.previous = [0] * cells
        self.hash = [0] * SIDES
        self.changed = [0] * SIDES
        self.change_flags = [0] * SIDES
        self.footprints = []
        # Counter the overlay builder resets to zero at the start of every build that
        # stamps footprints. Nothing on the build path increments it; it is kept so the
        # builder can reproduce the reset.
        self.footprint_counter = 0
        # 1 once a build with occlusions enabled has run this tick, 0 otherwise.
        self.active = 0
        # The route search's working arrays for this arena, reused by every search the
        # battle runs, one at a time.
        self.search_buffers = _Buffers()

    def dynamic_enabled(self):
        """``dynamic_occlusions_enabled`` as the 0 or 1 the overlay tests compare against."""
        return 1 if self.dynamic_occlusions_enabled else 0

    def tiles(self, col, row):
        """Routing flag word of a cell, from the static cell map."""
        return self.tile_map.bits(col, row)

    def water(self, col, row):
        """1 when a cell is water, 0 otherwise."""
        return (self.tile_map.bits(col, row) >> 5) & 1

    def index(self, col, row):
        """Row-major cell id of a column and row."""
        return row * self.width + col

    def swap(self):
        """Rotates the overlays at the end of a tick.

        The overlay just built becomes the previous one and the older one, zeroed,
        becomes the current overlay, ready for the next build. The two arrays are
        reused tick after tick, so the rotation allocates nothing.
        """
        older = self.previous
        self.previous = self.current
        if _c_zero_list is not None:
            _c_zero_list(older)
        else:
            older[:] = _zeros(len(older))
        self.current = older
