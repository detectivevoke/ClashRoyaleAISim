# Evo Giant (Giant_EV1): rage areas behind the Giant once it is at half health.
#
# Real-game numbers come from the shipped 16.635.8 rows (giant_ev1.toml and
# ~/.crforge/tables/16.635.8): threshold 50%, an area every 1500 ms placed 2500
# behind the Giant, radius 2000/2500/3000/3500 by the punches landed since rage
# began, each area 1500 ms long giving Rage (+30% move and hit speed) for 1000 ms
# every 300 ms to friendly troops only. See src/crsim/evolutions/giant.py.
#
# The engine has no evolution hook yet, so these tests
# drive the module through a test-local Battle subclass that calls on_tick after
# each engine step.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.evolutions._evo_f_kit import tick_effects
from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import giant

HOLD = 200000  # wait_ms that keeps a body in place for the whole test


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


class EvoGiantTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.giant = giant.spawn(self.battle, 0, 9000, 12000, wait_ms=HOLD)

    def state(self):
        return self.giant.evo_state

    def test_constants_match_the_shipped_rows(self):
        self.assertEqual(giant.CYCLES, 1)
        self.assertEqual(giant.EVOLVED_ROW, "Giant_EV1")
        self.assertEqual(self.giant.hp.maximum, 3968)  # 1550 at level 11, same as base
        self.assertEqual(self.giant.row, "Giant")

    def test_no_rage_above_half_health(self):
        hp = self.giant.hp
        hp.hit_points = hp.maximum // 2 + 1  # 1985 of 3968: 198500 > 198400
        _run(self.battle, 3000)
        self.assertFalse(self.state().rage_started)
        self.assertEqual(self.state().areas, [])

    def test_exactly_half_starts_rage_and_places_the_first_area_behind(self):
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        self.assertTrue(self.state().rage_started)
        self.assertEqual(len(self.state().areas), 1)
        area = self.state().areas[0]
        # Side 0 faces +y, so 2500 behind is y - 2500.
        self.assertEqual((area.x, area.y), (9000, 12000 - 2500))
        self.assertEqual(area.radius, 2000)

    def test_areas_follow_the_interval_and_grow_with_hits(self):
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        _run(self.battle, 1500)
        born = [p[0] for p in self.state().placed]
        # crforge Interval: the counter starts at 0, loses 50 on the first step
        # (-50, fires) and adds 1500 to what is left (1450), so the first gap is
        # 1450 ms and every later one 1500 ms (counter exactly 0 -> 1500).
        self.assertEqual(born[1] - born[0], 1450)
        giant.on_hit(self.battle, self.giant, None)
        giant.on_hit(self.battle, self.giant, None)
        _run(self.battle, 1500)
        self.assertEqual(self.state().placed[-1][3], 3000)
        for _ in range(5):
            giant.on_hit(self.battle, self.giant, None)
        _run(self.battle, 1500)
        self.assertEqual(self.state().placed[-1][3], 3500)
        self.assertEqual([p[3] for p in self.state().placed], [2000, 2000, 3000, 3500])
        born = [p[0] for p in self.state().placed]
        self.assertEqual([b - a for a, b in zip(born, born[1:])], [1450, 1500, 1500])

    def test_hits_before_rage_do_not_count(self):
        for _ in range(4):
            giant.on_hit(self.battle, self.giant, None)
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        self.assertEqual(self.state().areas[-1].radius, 2000)

    def test_rage_reaches_friendly_troops_only(self):
        friend = _spawn(self.battle, 0, "Knight", 9000, 9500, wait_ms=HOLD)
        enemy = _spawn(self.battle, 1, "Knight", 9600, 9500, wait_ms=HOLD)
        far = _spawn(self.battle, 0, "Knight", 9000, 5000, wait_ms=HOLD)
        cannon = _spawn(self.battle, 0, "Cannon", 8000, 9500, wait_ms=HOLD)
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        self.assertAlmostEqual(friend.status_multiplier(), 1.30)
        self.assertAlmostEqual(friend.attack_multiplier(), 1.30)
        self.assertAlmostEqual(self.giant.status_multiplier(), 1.30)
        self.assertEqual(enemy.status_multiplier(), 1.0)
        self.assertEqual(far.status_multiplier(), 1.0)
        self.assertNotIn("Rage", cannon.status_buffs)

    def test_rage_buff_lasts_1000_ms_after_the_last_area_hit(self):
        friend = _spawn(self.battle, 0, "Knight", 9000, 9500, wait_ms=HOLD)
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        hit_ms = self.battle.time_ms
        self.assertEqual(friend.status_buffs["Rage"][0], hit_ms + 1000)

    def test_stun_pauses_the_interval(self):
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        self.giant.stun_until_ms = self.battle.time_ms + 3000
        _run(self.battle, 2900)
        # The first area has expired and no new one was placed while stunned.
        self.assertEqual(self.state().areas, [])
        _run(self.battle, 1600)
        self.assertEqual(len(self.state().areas), 1)

    def test_a_newer_area_inside_an_older_one_kills_it_150_ms_later(self):
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        first = self.state().areas[0]
        first.ends_ms += 10000  # outlive the interval so the overlap rule shows
        _run(self.battle, 1500)
        self.assertEqual(first.kill_at_ms, self.state().areas[-1].born_ms + 150)

    def test_an_area_outlives_the_giant(self):
        friend = _spawn(self.battle, 0, "Knight", 9000, 9500, wait_ms=HOLD)
        self.giant.hp.hit_points = self.giant.hp.maximum // 2
        self.battle.step()
        self.battle.on_death(self.giant)
        _run(self.battle, 600)  # the giant is cleaned up; the area hits at +300, +600
        self.assertTrue(self.giant.removed or self.giant not in self.battle.units)
        self.assertEqual(friend.status_buffs["Rage"][0], 50 + 600 + 1000)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
