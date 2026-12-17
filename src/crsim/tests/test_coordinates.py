# Pins crsim's timebase and arena geometry, and the conversion to the perception
# frame. The measurements behind these numbers are written up in docs/COORDINATES.md.
#
# The perception-side constants are the vision stack's contract as stated in
# the development notes section 4.2: an 18 x 32 grid, y = 0 at the
# observer's back row, and an arena rectangle of x 50-668 / y 103-981 in a
# 720 x 1280 display. They are repeated here on purpose so that a change on either
# side of the boundary fails a test instead of drifting silently.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS, TOWER_POSITIONS, WIDTH, HEIGHT
from crsim.card_data import CARDS
from crsim.tilemap import CELL_UNITS, standard_1v1

# One game "tile" (the unit the old BattleState API and the RL observation use).
TILE_UNITS = 1000.0
ARENA_COLS = 18
ARENA_ROWS = 32
ARENA_UNITS_X = ARENA_COLS * TILE_UNITS      # 18000
ARENA_UNITS_Y = ARENA_ROWS * TILE_UNITS      # 32000

# The perception frame: display pixels, observer's own back row at the bottom.
DISPLAY_W = 720
DISPLAY_H = 1280
ARENA_LEFT = 50.0
ARENA_RIGHT = 668.0
ARENA_TOP = 103.0
ARENA_BOTTOM = 981.0
PIXELS_PER_TILE_X = (ARENA_RIGHT - ARENA_LEFT) / ARENA_COLS   # 34.333...
PIXELS_PER_TILE_Y = (ARENA_BOTTOM - ARENA_TOP) / ARENA_ROWS   # 27.4375

# The river's dry decks, in 500-unit routing cells: columns 5-8 and 27-30.
BRIDGE_CELL_COLUMNS = tuple(range(5, 9)) + tuple(range(27, 31))
RIVER_CELL_ROWS = (30, 31, 32, 33)


# ---------------------------------------------------------------------------
# The boundary conversion. These two functions are the contract; they are test
# code on purpose (the engine stays in game units, perception stays in pixels).
# ---------------------------------------------------------------------------

def crsim_units_to_perception_px(x, y, observer_side=0):
    """Canonical crsim game units -> perception display pixels (720 x 1280).

    ``observer_side`` is the player whose screen the frame came from. Side 0 sees
    the canonical map as it is. Side 1's screen is the canonical map rotated 180
    degrees, so both axes flip before the rectangle mapping.
    """
    if observer_side == 1:
        x = ARENA_UNITS_X - x
        y = ARENA_UNITS_Y - y
    px = ARENA_LEFT + (x / TILE_UNITS) * PIXELS_PER_TILE_X
    py = ARENA_BOTTOM - (y / TILE_UNITS) * PIXELS_PER_TILE_Y
    return px, py


def perception_px_to_crsim_units(px, py, observer_side=0):
    """Perception display pixels -> canonical crsim game units. Inverse of the above."""
    x = ((px - ARENA_LEFT) / PIXELS_PER_TILE_X) * TILE_UNITS
    y = ((ARENA_BOTTOM - py) / PIXELS_PER_TILE_Y) * TILE_UNITS
    if observer_side == 1:
        x = ARENA_UNITS_X - x
        y = ARENA_UNITS_Y - y
    return x, y


class TimebaseTest(unittest.TestCase):
    """Section 4.1: one tick is 50 ms, and it is the only seconds/ticks boundary."""

    def test_the_tick_constant_is_fifty_milliseconds_and_twenty_ticks_make_a_second(self):
        self.assertEqual(TICK_MS, 50)
        self.assertEqual(1000 // TICK_MS, 20)
        self.assertEqual(1000 % TICK_MS, 0)

    def test_battle_time_is_tick_times_fifty_after_every_step(self):
        battle = Battle()
        self.assertEqual(battle.tick, 0)
        self.assertEqual(battle.time_ms, 0)
        for expected_tick in (1, 2, 37, 100):
            while battle.tick < expected_tick:
                battle.step()
            self.assertEqual(battle.tick, expected_tick)
            self.assertEqual(battle.time_ms, battle.tick * TICK_MS)
            self.assertEqual(battle.time_ms, expected_tick * 50)
        self.assertEqual(battle.time_ms, 5000)

    def test_step_ignores_its_dt_argument_and_advances_exactly_one_tick(self):
        battle = Battle()
        # The argument exists for the old seconds API's call shape only: passing a
        # different dt must not change the clock.
        battle.step(dt=0.5)
        self.assertEqual((battle.tick, battle.time_ms), (1, 50))
        battle.step(dt=1e-9)
        self.assertEqual((battle.tick, battle.time_ms), (2, 100))

    def test_a_ten_hertz_attack_cooldown_is_not_the_crsim_tick_rate(self):
        # The game publishes attack cooldowns in seconds at 10/s (Knight 12 ticks /
        # 1.2 s); the shipped stats store the same interval in milliseconds. That
        # 10/s reading must never be used to step crsim, which runs at 20/s.
        self.assertEqual(CARDS["Knight"]["hit_speed"], 1200)
        self.assertEqual(1200 // TICK_MS, 24)   # crsim steps at 20/s
        self.assertEqual(1200 // 100, 12)       # the game's published 10/s ticks
        self.assertNotEqual(TICK_MS, 100)


class ArenaGeometryTest(unittest.TestCase):
    """Section 4.2: the arena as the code actually stores it."""

    def setUp(self):
        self.tile_map = standard_1v1()

    def test_the_arena_is_eighteen_by_thirty_two_tiles_of_a_thousand_units(self):
        self.assertEqual(CELL_UNITS, 500)
        self.assertEqual((self.tile_map.width, self.tile_map.height), (36, 64))
        self.assertEqual((WIDTH, HEIGHT), (36, 64))
        self.assertEqual((self.tile_map.width_units(), self.tile_map.height_units()),
                         (18000, 32000))
        # 36 x 64 routing cells at 500 units == 18 x 32 tiles at 1000 units.
        self.assertEqual(self.tile_map.width_units() / TILE_UNITS, ARENA_COLS)
        self.assertEqual(self.tile_map.height_units() / TILE_UNITS, ARENA_ROWS)

    def test_the_river_is_the_four_routing_rows_around_the_arena_midpoint(self):
        water_rows = {row for row in range(self.tile_map.height)
                      if any(self.tile_map.is_water(col, row)
                             for col in range(self.tile_map.width))}
        self.assertEqual(sorted(water_rows), list(RIVER_CELL_ROWS))
        # Four 500-unit rows: y in [15000, 17000), centred on y = 16000.
        self.assertEqual(RIVER_CELL_ROWS[0] * CELL_UNITS, 15000)
        self.assertEqual((RIVER_CELL_ROWS[-1] + 1) * CELL_UNITS, 17000)
        self.assertEqual(ARENA_UNITS_Y / 2, 16000)
        # In tile rows that is 15 and 16, and the centre is tile row 16.0.
        self.assertEqual({row // 2 for row in water_rows}, {15, 16})

    def test_the_bridges_are_the_only_dry_columns_across_the_river(self):
        for row in RIVER_CELL_ROWS:
            dry = tuple(col for col in range(self.tile_map.width)
                        if not self.tile_map.is_water(col, row))
            self.assertEqual(dry, BRIDGE_CELL_COLUMNS,
                             "row %d dry columns" % row)
        # Deck edges 5 and 9, so the left centre is routing column 7.0 = 3500
        # units = tile 3.5; the right centre is column 29.0 = 14500 = tile 14.5.
        for dry in (BRIDGE_CELL_COLUMNS[:4], BRIDGE_CELL_COLUMNS[4:]):
            self.assertEqual((dry[0] + dry[-1] + 1) / 2.0 * CELL_UNITS,
                             {5: 3500.0, 27: 14500.0}[dry[0]])

    def test_the_six_towers_stand_at_the_measured_cells_and_units(self):
        expected = {
            0: {"king": (9000, 3000), "left": (3500, 6500), "right": (14500, 6500)},
            1: {"king": (9000, 29000), "left": (3500, 25500), "right": (14500, 25500)},
        }
        self.assertEqual(TOWER_POSITIONS, expected)
        cells = {
            0: {"king": (18, 6), "left": (7, 13), "right": (29, 13)},
            1: {"king": (18, 58), "left": (7, 51), "right": (29, 51)},
        }
        for side in (0, 1):
            for slot, (x, y) in expected[side].items():
                self.assertEqual((x // CELL_UNITS, y // CELL_UNITS), cells[side][slot])
                self.assertEqual((x / TILE_UNITS, y / TILE_UNITS),
                                 (cells[side][slot][0] / 2.0,
                                  cells[side][slot][1] / 2.0))
        # The kings sit on the centre column and y = 3 / 29 tiles; the princesses
        # sit on the bridge centre columns 3.5 / 14.5.
        self.assertEqual(TOWER_POSITIONS[0]["king"][0], ARENA_UNITS_X / 2)
        self.assertEqual(TOWER_POSITIONS[0]["left"][0], 3500)
        self.assertEqual(TOWER_POSITIONS[0]["right"][0], 14500)

    def test_side_one_towers_are_the_side_zero_towers_mirrored_through_the_centre(self):
        mirror = lambda point: (ARENA_UNITS_X - point[0], ARENA_UNITS_Y - point[1])
        self.assertEqual(mirror(TOWER_POSITIONS[0]["king"]), TOWER_POSITIONS[1]["king"])
        # The princess slots are side-relative, so the 180-degree rotation swaps
        # left and right even though the geometry is symmetric.
        self.assertEqual(mirror(TOWER_POSITIONS[0]["left"]), TOWER_POSITIONS[1]["right"])
        self.assertEqual(mirror(TOWER_POSITIONS[0]["right"]), TOWER_POSITIONS[1]["left"])

    def test_side_zero_owns_the_low_y_half_and_side_one_the_high_half(self):
        battle = Battle()
        self.assertTrue(battle.can_place_troop(0, 9000, 10000))
        self.assertFalse(battle.can_place_troop(0, 9000, 20000))
        self.assertTrue(battle.can_place_troop(1, 9000, 22000))
        self.assertFalse(battle.can_place_troop(1, 9000, 10000))
        # Neither side may deploy into the river band itself.
        self.assertFalse(battle.can_place_troop(0, 9000, 15500))
        self.assertFalse(battle.can_place_troop(1, 9000, 16500))


class FrameConversionTest(unittest.TestCase):
    """Section 4.2: perception pixels <-> crsim game units, and its landmarks."""

    LANDMARKS = (
        ("king_side_0", (9000, 3000)),
        ("king_side_1", (9000, 29000)),
        ("left_bridge", (3500, 16000)),
        ("right_bridge", (14500, 16000)),
    )

    def test_perception_pixels_and_crsim_units_round_trip_for_the_landmarks(self):
        for observer in (0, 1):
            for name, (x, y) in self.LANDMARKS:
                with self.subTest(observer=observer, landmark=name):
                    px, py = crsim_units_to_perception_px(x, y, observer)
                    back_x, back_y = perception_px_to_crsim_units(px, py, observer)
                    self.assertAlmostEqual(back_x, x, delta=1.0)
                    self.assertAlmostEqual(back_y, y, delta=1.0)

    def test_perception_grid_landmarks_land_within_one_tile_of_the_crsim_landmarks(self):
        # The perception grid gives tile coordinates, not pixels: 18 x 32 with the
        # observer's back row at y = 0 and the river at y = 16.
        cases = {
            0: (  # observer side 0 sees the canonical map
                ((9.0, 3.0), (9000, 3000)),     # own king
                ((9.0, 29.0), (9000, 29000)),   # enemy king
                ((4.0, 16.0), (3500, 16000)),   # left bridge, half a tile off
                ((14.0, 16.0), (14500, 16000)),  # right bridge
            ),
            1: (  # observer side 1 sees the 180-degree rotation
                ((9.0, 3.0), (9000, 29000)),
                ((9.0, 29.0), (9000, 3000)),
                ((4.0, 16.0), (14500, 16000)),
                ((14.0, 16.0), (3500, 16000)),
            ),
        }
        for observer, pairs in cases.items():
            for (tx, ty), (x, y) in pairs:
                with self.subTest(observer=observer, tile=(tx, ty)):
                    px = ARENA_LEFT + tx * PIXELS_PER_TILE_X
                    py = ARENA_BOTTOM - ty * PIXELS_PER_TILE_Y
                    got = perception_px_to_crsim_units(px, py, observer)
                    self.assertAlmostEqual(got[0], x, delta=TILE_UNITS)
                    self.assertAlmostEqual(got[1], y, delta=TILE_UNITS)

    def test_the_display_rectangle_puts_the_landmarks_at_known_pixels(self):
        self.assertEqual(PIXELS_PER_TILE_X, 618.0 / 18)
        self.assertEqual(PIXELS_PER_TILE_Y, 878.0 / 32)
        expected = {
            "own_king": ((9000, 3000), (359.0, 898.6875)),
            "enemy_king": ((9000, 29000), (359.0, 185.3125)),
            "left_bridge": ((3500, 16000), (170.16666666666666, 542.0)),
            "right_bridge": ((14500, 16000), (547.8333333333334, 542.0)),
        }
        for name, ((x, y), (want_px, want_py)) in expected.items():
            with self.subTest(landmark=name):
                px, py = crsim_units_to_perception_px(x, y, observer_side=0)
                self.assertAlmostEqual(px, want_px, delta=1e-6)
                self.assertAlmostEqual(py, want_py, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
