# Evo Furnace (Furnace_EV1 on Furnace_rework): overheat quick spawns while fighting.
#
# Real-game numbers from the shipped 16.635.8 rows (furnace_ev1.toml,
# spells_evolved FirespiritHut_EV1): cycles 2; normal Fire Spirit every 5000 ms,
# the first 1950 ms in; an attack start overheats it: normal spawns pause and,
# from +400 ms, a spirit is lobbed every 2400 ms (200 ms after each firing) to
# 1500 to the side and 1000 behind, alternating sides; 1000 ms of moving ends the
# overheat and holds normal spawns 400 ms more. The card plays the
# Furnace_rework troop (REWORKED_ROWS, 2026-12); these tests use that body
# directly. See src/crsim/evolutions/furnace.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import furnace as fu
from crsim.evolutions._evo_f_kit import tick_effects

HOLD = 200000
X, Y = 9000, 10000


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


def _spirits(battle, side=0):
    return [u for u in battle.units if u.card == "FireSpirits" and u.side == side]


class EvoFurnaceTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.furnace = fu.spawn(self.battle, 0, X, Y, wait_ms=HOLD)
        self.state = self.furnace.evo_state

    def test_constants(self):
        self.assertEqual(fu.CYCLES, 2)
        self.assertEqual(self.furnace.row, "Furnace_rework")
        self.assertEqual(self.furnace.evolved_row, "Furnace_EV1")

    def test_normal_spawns_at_1950_then_every_5000(self):
        _run(self.battle, 12000)
        self.assertEqual(self.state.normal_spawns_ms, [1950, 6950, 11950])
        # (The spirits themselves walk off and burst; only the spawns are counted.)

    def test_overheat_pauses_normal_spawns_and_lobs_every_2400(self):
        fu.on_attack_start(self.battle, self.furnace)
        start = self.battle.time_ms
        _run(self.battle, 6000)
        self.assertEqual(self.state.normal_spawns_ms, [])
        launches = [lob.launch_at_ms - start for lob in self.state.lobs]
        # The quick interval starts at +400 and fires on its first step (counter
        # 0 - 50), the lob leaving 200 ms later: +600. As with every crforge
        # Interval started at 0, the counter keeps the -50 (2400 - 50 = 2350), so
        # the first gap is 2350 ms and every later one 2400 ms.
        self.assertEqual(launches, [600, 2950, 5350])

    def test_lobs_go_behind_alternating_sides(self):
        fu.on_attack_start(self.battle, self.furnace)
        _run(self.battle, 6000)
        targets = [(lob.target_x, lob.target_y) for lob in self.state.lobs]
        # Side 0: team_y_direction -1, so the first is (x + 1500, y - 1000).
        self.assertEqual(targets[0], (X + 1500, Y - 1000))
        self.assertEqual(targets[1], (X - 1500, Y - 1000))
        self.assertEqual(targets[2], (X + 1500, Y - 1000))

    def test_top_side_lobs_go_behind_it_too(self):
        top = fu.spawn(self.battle, 1, X, 24000, wait_ms=HOLD)
        fu.on_attack_start(self.battle, top)
        _run(self.battle, 1000)
        lob = top.evo_state.lobs[0]
        self.assertEqual((lob.target_x, lob.target_y), (X - 1500, 24000 + 1000))

    def test_a_lob_lands_a_fire_spirit(self):
        fu.on_attack_start(self.battle, self.furnace)
        _run(self.battle, 2000)
        lob = self.state.lobs[0]
        self.assertIsNotNone(lob.landed_ms)
        spirit = _spirits(self.battle)[0]
        self.assertEqual((spirit.entity.x, spirit.entity.y), (X + 1500, Y - 1000))

    def test_moving_1000_ms_ends_the_overheat_and_delays_normal_400(self):
        fu.on_attack_start(self.battle, self.furnace)
        _run(self.battle, 1000)
        self.assertTrue(self.state.overheated)
        for _ in range(20):
            self.furnace.entity.x += 10
            self.battle.step()
        self.assertFalse(self.state.overheated)
        self.assertIsNone(self.state.quick_counter_ms)
        stopped = self.battle.time_ms
        self.assertEqual(self.state.delay_normal_until_ms, stopped + 400)
        lobs = len(self.state.lobs)
        _run(self.battle, 5000)
        self.assertEqual(len(self.state.lobs), lobs)
        # The normal counter kept the value it had when the overheat began (1950
        # less the 1000 ms before it), and moves again from stopped + 400.
        self.assertTrue(self.state.normal_spawns_ms)
        self.assertGreaterEqual(self.state.normal_spawns_ms[0], stopped + 400)

    def test_second_attack_start_does_not_restart_the_quick_interval(self):
        fu.on_attack_start(self.battle, self.furnace)
        _run(self.battle, 1000)
        counter = self.state.quick_counter_ms
        fu.on_attack_start(self.battle, self.furnace)
        self.battle.step()
        self.assertEqual(self.state.quick_counter_ms, counter - 50)

    def test_rage_speeds_the_intervals(self):
        self.furnace.apply_status("Rage", 100000, 1.30, 1.30)
        self.assertEqual(fu.interval_step(self.furnace), 65)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
