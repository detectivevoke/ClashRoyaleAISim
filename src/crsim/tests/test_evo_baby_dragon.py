# Evo Baby Dragon (BabyDragon_EV1): the tailwind each attack places ahead of it.
#
# Real-game numbers from the shipped 16.635.8 rows (baby_dragon_ev1.toml): wind
# 8000 x 9000 centred 1500 ahead, 6000 ms life reset by each attack, 2000 ms stay
# after the dragon dies, every 50 ms a 100 ms buff: enemies 70% speed, allies 130%
# (the evolved dragon ignores its own ally buff), characters only.
# See src/crsim/evolutions/baby_dragon.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import baby_dragon as bd
from crsim.evolutions._evo_f_kit import tick_effects

HOLD = 200000


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


class EvoBabyDragonTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.dragon = bd.spawn(self.battle, 0, 9000, 12000, wait_ms=HOLD)

    def test_constants(self):
        self.assertEqual(bd.CYCLES, 2)
        self.assertEqual(self.dragon.hp.maximum, 1152)  # base 450 at level 11

    def test_wind_sits_1500_ahead_toward_the_enemy(self):
        wind = bd.on_attack(self.battle, self.dragon, None)
        self.assertEqual((wind.x, wind.y), (9000, 13500))
        top = bd.spawn(self.battle, 1, 9000, 20000, wait_ms=HOLD)
        wind = bd.on_attack(self.battle, top, None)
        self.assertEqual((wind.x, wind.y), (9000, 18500))

    def test_enemies_slowed_allies_sped_dragon_ignores_its_own_buff(self):
        enemy = _spawn(self.battle, 1, "Knight", 9000, 15000, wait_ms=HOLD)
        ally = _spawn(self.battle, 0, "Knight", 10000, 13000, wait_ms=HOLD)
        bd.on_attack(self.battle, self.dragon, None)
        self.battle.step()
        self.assertAlmostEqual(enemy.status_multiplier(), 0.70)
        self.assertAlmostEqual(ally.status_multiplier(), 1.30)
        self.assertEqual(self.dragon.status_multiplier(), 1.0)
        self.assertEqual(enemy.status_buffs[bd.ENEMY_BUFF][0], self.battle.time_ms + 100)

    def test_box_edges(self):
        # Box x in [5000, 13000), y in [9000, 18000) around (9000, 13500); a Knight
        # is a 500 square, near sides inclusive, far sides strict.
        inside = _spawn(self.battle, 1, "Knight", 13000 + 499, 13500, wait_ms=HOLD)
        outside = _spawn(self.battle, 1, "Knight", 13000 + 500, 13500, wait_ms=HOLD)
        beyond = _spawn(self.battle, 1, "Knight", 9000, 18000 + 500, wait_ms=HOLD)
        bd.on_attack(self.battle, self.dragon, None)
        self.battle.step()
        self.assertAlmostEqual(inside.status_multiplier(), 0.70)
        self.assertEqual(outside.status_multiplier(), 1.0)
        self.assertEqual(beyond.status_multiplier(), 1.0)

    def test_buildings_are_not_characters(self):
        cannon = _spawn(self.battle, 1, "Cannon", 9000, 15000, wait_ms=HOLD)
        bd.on_attack(self.battle, self.dragon, None)
        self.battle.step()
        self.assertEqual(cannon.status_buffs, {})

    def test_wind_lasts_6000_ms_and_an_attack_gives_its_life_back(self):
        wind = bd.on_attack(self.battle, self.dragon, None)
        _run(self.battle, 3000)
        again = bd.on_attack(self.battle, self.dragon, None)
        self.assertIs(again, wind)
        self.assertEqual(wind.countdown_ms, 6000)
        _run(self.battle, 6000)
        self.assertFalse(wind.ended)
        _run(self.battle, 100)
        self.assertTrue(wind.ended)
        fresh = bd.on_attack(self.battle, self.dragon, None)
        self.assertIsNot(fresh, wind)
        self.assertEqual(self.dragon.evo_state.winds_made, 2)

    def test_dragon_death_cuts_the_wind_to_2000_ms_in_place(self):
        enemy = _spawn(self.battle, 1, "Knight", 9000, 15000, wait_ms=HOLD)
        wind = bd.on_attack(self.battle, self.dragon, None)
        self.battle.step()
        self.battle.on_death(self.dragon)
        point = (wind.x, wind.y)
        self.battle.step()
        self.assertTrue(wind.parent_gone)
        self.assertLessEqual(wind.countdown_ms, 2000)
        _run(self.battle, 1900)
        self.assertFalse(wind.ended)
        self.assertEqual((wind.x, wind.y), point)
        self.assertAlmostEqual(enemy.status_multiplier(), 0.70)
        _run(self.battle, 200)
        self.assertTrue(wind.ended)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
