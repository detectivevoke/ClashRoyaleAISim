# Evo Electro Giant (ElectroGiant_EV1): the level-draining pulse.
#
# Real-game numbers from the shipped 16.635.8 rows (electro_giant_ev1.toml,
# ~/.crforge/tables/16.635.8): interval 6000 ms, counter starting at 2500 after a
# 250 ms group delay, half the hit-speed rate a step (50; 65 under Rage), paused by
# a stun; the pulse grows from r 1 to r 6000 over 550 ms, hits each enemy once,
# deals 0 and lowers a non-crown-tower's level by 1 per pulse, hit points keeping
# their share. crforge ElectroGiantEvolutionTest checks the same rules.
# See src/crsim/evolutions/electro_giant.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.evolutions._evo_f_kit import tick_effects
from crsim.battle import Battle, _rarity
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import electro_giant as eg
from crsim.evolutions._evo_f_kit import card_hitpoints

HOLD = 200000


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


def _musketeer_max(level):
    return card_hitpoints(282, level, _rarity("Musketeer"))


class EvoElectroGiantTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.giant = eg.spawn(self.battle, 0, 9000, 12000, wait_ms=HOLD)

    def test_constants(self):
        self.assertEqual(eg.CYCLES, 1)
        self.assertEqual(self.giant.hp.maximum, card_hitpoints(1544, 11))

    def test_pulse_radius_grows_from_1_to_6000_over_550_ms(self):
        pulse = eg.Pulse(0, 0, 0, 0)
        radii = []
        for _ in range(11):
            pulse.countdown_ms -= 50
            radii.append(pulse.radius())
        self.assertEqual(radii[0], 6000 - 500 * 5999 // 550)
        self.assertEqual(radii[-1], 6000)
        self.assertEqual(radii, sorted(radii))

    def test_first_pulse_at_2750_ms_then_every_6000(self):
        _run(self.battle, 15000)
        fired = self.giant.evo_state.fired_ms
        self.assertEqual(len(fired), 3)
        # Placed at t=0; on_tick runs after each step, so the first tick it sees is
        # t=50. Delay 250 -> counter 2500 set at t=250, 50 off per tick from t=300,
        # fires at t=250+2500.
        self.assertEqual(fired[0], 2750)
        self.assertEqual(fired[1] - fired[0], 6000)
        self.assertEqual(fired[2] - fired[1], 6000)

    def test_counter_steps_50_normally_and_65_under_rage(self):
        self.assertEqual(eg.counter_step(self.battle, self.giant), 50)
        self.giant.apply_status("Rage", self.battle.time_ms + 5000, 1.30, 1.30)
        self.assertEqual(eg.counter_step(self.battle, self.giant), 65)

    def test_stun_holds_the_counter(self):
        _run(self.battle, 500)
        before = self.giant.evo_state.counter_ms
        self.giant.stun_until_ms = self.battle.time_ms + 1000
        _run(self.battle, 900)
        self.assertEqual(self.giant.evo_state.counter_ms, before)

    def test_each_pulse_lowers_an_enemy_level_and_full_hp_follows(self):
        musketeer = _spawn(self.battle, 1, "Musketeer", 9000, 17000, wait_ms=HOLD)
        self.assertEqual(musketeer.level, 11)
        self.assertEqual(musketeer.hp.maximum, _musketeer_max(11))
        _run(self.battle, 2750 + 550)
        self.assertEqual(musketeer.level, 10)
        self.assertEqual(musketeer.hp.maximum, _musketeer_max(10))
        self.assertEqual(musketeer.hp.hit_points, _musketeer_max(10))
        _run(self.battle, 6000)
        self.assertEqual(musketeer.level, 9)
        self.assertEqual(musketeer.hp.maximum, _musketeer_max(9))
        self.assertEqual(musketeer.hp.hit_points, _musketeer_max(9))

    def test_damage_follows_the_new_level(self):
        knight = _spawn(self.battle, 1, "Knight", 9000, 15000, wait_ms=HOLD)
        before = knight.damage
        eg.apply_debuff(self.battle, knight)
        self.assertEqual(knight.level, 10)
        self.assertLess(knight.damage, before)

    def test_an_evolved_body_keeps_hit_points(self):
        # Its row is not in the generated tables; its maximum used to become 0 (found by
        # tools/pro_replay_check.py: an Evo Goblin Drill crashed on the division).
        battle = Battle()
        unit = battle.evolution.spawn_unit(1, "Knight_EV1", 9000, 20000, level=11)
        full = unit.hp.maximum
        eg.change_level(battle, unit, -1)
        self.assertEqual(unit.level, 10)
        self.assertEqual(unit.hp.maximum, card_hitpoints(690, 10))
        self.assertLess(unit.hp.maximum, full)

    def test_damaged_unit_keeps_its_share(self):
        knight = _spawn(self.battle, 1, "Knight", 9000, 15000, wait_ms=HOLD)
        knight.hp.hit_points = knight.hp.maximum // 2
        old_max = knight.hp.maximum
        share = knight.hp.hit_points * 100000 // old_max
        eg.apply_debuff(self.battle, knight)
        self.assertEqual(knight.hp.hit_points, knight.hp.maximum * share // 100000)

    def test_crown_tower_and_friends_are_left_alone(self):
        friend = _spawn(self.battle, 0, "Knight", 9500, 12000, wait_ms=HOLD)
        towers = [u for u in self.battle.units if u.kind == "princess" and u.side == 1]
        tower = towers[0]
        tower_max = tower.hp.maximum
        eg.apply_debuff(self.battle, tower)
        self.assertEqual(tower.level, 11)
        self.assertEqual(tower.hp.maximum, tower_max)
        _run(self.battle, 3500)
        self.assertEqual(friend.level, 11)

    def test_out_of_reach_is_not_hit(self):
        far = _spawn(self.battle, 1, "Knight", 9000, 12000 + 6000 + 600, wait_ms=HOLD)
        near = _spawn(self.battle, 1, "Knight", 9000, 12000 + 6000 + 400, wait_ms=HOLD)
        _run(self.battle, 3500)
        self.assertEqual(far.level, 11)
        self.assertEqual(near.level, 10)

    def test_one_hit_per_pulse(self):
        knight = _spawn(self.battle, 1, "Knight", 9000, 13000, wait_ms=HOLD)
        _run(self.battle, 3500)
        self.assertEqual(knight.level, 10)

    def test_level_floor(self):
        knight = _spawn(self.battle, 1, "Knight", 9000, 13000, wait_ms=HOLD, level=1)
        eg.apply_debuff(self.battle, knight)
        self.assertEqual(knight.level, 1)

    def test_removal_gives_levels_back(self):
        knight = _spawn(self.battle, 1, "Knight", 9000, 15000, wait_ms=HOLD)
        full = knight.hp.maximum
        eg.apply_debuff(self.battle, knight)
        eg.apply_debuff(self.battle, knight)
        self.assertEqual(knight.level, 9)
        eg.remove_debuff(self.battle, knight)
        self.assertEqual(knight.level, 11)
        self.assertEqual(knight.hp.maximum, full)

    def test_a_pulse_outlives_the_giant(self):
        far = _spawn(self.battle, 1, "Knight", 9000, 17000, wait_ms=HOLD)
        _run(self.battle, 2750)
        self.assertEqual(len(self.giant.evo_state.pulses), 1)
        self.battle.on_death(self.giant)
        _run(self.battle, 550)
        self.assertEqual(far.level, 10)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
