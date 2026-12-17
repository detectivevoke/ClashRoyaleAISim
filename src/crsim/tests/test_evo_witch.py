"""Evo Witch: soul-drain heal from her first wave only, overheal 173%, interval waves.

Numbers: the development notes 1.3.1 (WE1-WE4), the 16.635.8 rows in
src/crsim/data/tables/csv_logic__characters__witch_ev1.toml, crforge BattleWitchEvoTest
(heal tick - death tick = 21). The battle's evolution runtime dispatches the hooks.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.evolutions import witch
from crsim.tests.evo_test_support import evo_battle, deploy_evolved

MAX_HP_L11 = 839          # 328 x 2.56, truncated
HEAL_L11 = 153            # 1200 x 2.56 = 3072, x 50 / 1000
CAP_L11 = 1451            # 839 x 173 / 100


def _scene():
    battle = evo_battle()
    witch_unit = deploy_evolved(battle, witch, 0, 9000, 6000)
    witch_unit.speed_config.speed = 0          # she stands, out of every tower's reach
    return battle, witch_unit


def _healing_skeletons(battle, witch_unit):
    for _ in range(80):
        battle.step()
        own = witch_unit.evo_state.own_children
        if len(own) == 4:
            wave = [u for u in battle.units if u.id in own]
            for skeleton in wave:
                # They stand too, so no tower kills one and heals her behind the test's back.
                skeleton.speed_config.speed = 0
            return wave
    raise AssertionError("the healing wave never came")


class EvoWitchRows(unittest.TestCase):

    def test_cycles_and_row(self):
        self.assertEqual(witch.CYCLES, 1)
        self.assertEqual(witch.EVOLVED_ROW, "Witch_EV1")

    def test_heal_per_skeleton_by_level(self):
        self.assertEqual(witch.heal_amount(11), HEAL_L11)
        self.assertEqual(witch.heal_amount(14), 203)    # 1200 x 3.39 = 4068 -> 203
        self.assertEqual(witch.heal_amount(15), 223)    # 1200 x 3.72 = 4464 -> 223

    def test_evolved_body_keeps_card_and_base_stats(self):
        battle, unit = _scene()
        self.assertEqual(unit.card, "Witch")
        self.assertEqual(unit.row, "Witch_EV1")
        self.assertEqual(unit.hp.maximum, MAX_HP_L11)
        self.assertFalse(unit.hero_form)
        self.assertEqual(unit.ability_charges, 0)


class EvoWitchHeal(unittest.TestCase):

    def test_we1_one_heal_a_soul_flight_after_the_death(self):
        battle, unit = _scene()
        skeletons = _healing_skeletons(battle, unit)
        unit.hp.hit_points = 500
        skeletons[0].hp.hit_points = 0
        death_tick = battle.tick
        battle.step()                                   # the death slot runs this tick
        for _ in range(witch.HEAL_DELAY_TICKS - 1):
            self.assertEqual(unit.hp.hit_points, 500)
            battle.step()
        self.assertEqual(battle.tick - 1, death_tick + 20)
        self.assertEqual(unit.hp.hit_points, 500)
        battle.step()                                   # tick death + 21
        self.assertEqual(unit.hp.hit_points, 500 + HEAL_L11)
        for _ in range(40):
            battle.step()
        self.assertEqual(unit.hp.hit_points, 500 + HEAL_L11, "one heal per death")

    def test_we2_overheal_caps_at_173_percent(self):
        battle, unit = _scene()
        skeletons = _healing_skeletons(battle, unit)
        self.assertEqual(unit.hp.hit_points, MAX_HP_L11)
        for skeleton in skeletons:
            skeleton.hp.hit_points = 0
        peak = 0
        for _ in range(40):
            battle.step()
            peak = max(peak, unit.hp.hit_points)
        self.assertEqual(peak, CAP_L11)
        self.assertEqual(unit.hp.hit_points, min(CAP_L11, MAX_HP_L11 + 4 * HEAL_L11))

    def test_we3_interval_skeleton_death_heals_nothing(self):
        battle, unit = _scene()
        _healing_skeletons(battle, unit)
        while not unit.evo_state.spawns_due:
            battle.step()
        before = {u.id for u in battle.units}
        battle.step()
        interval = [u for u in battle.units if u.id not in before and u.card == "Skeleton"]
        self.assertEqual(len(interval), 4)
        unit.hp.hit_points = 500
        for skeleton in interval:
            skeleton.hp.hit_points = 0
        for _ in range(40):
            battle.step()
        self.assertEqual(unit.hp.hit_points, 500)

    def test_dead_witch_takes_no_heal_and_enemy_skeleton_counts_nothing(self):
        battle, unit = _scene()
        skeletons = _healing_skeletons(battle, unit)
        battle._spawn(1, "Skeleton", 9000, 9000, level=11, deploy_ms=200000)
        enemy = battle.units[-1]
        unit.hp.hit_points = 500
        enemy.hp.hit_points = 0
        for _ in range(30):
            battle.step()
        self.assertEqual(unit.hp.hit_points, 500)
        skeletons[0].hp.hit_points = 0
        battle.step()
        unit.hp.hit_points = 0                          # she dies while the soul flies
        for _ in range(30):
            battle.step()
        self.assertTrue(unit.dead)


class EvoWitchWaves(unittest.TestCase):

    def test_we4_one_healing_wave_then_ordinary_waves_every_7s(self):
        battle, unit = _scene()
        placed = battle.tick
        own_seen = set()
        waves = []
        seen = {u.id for u in battle.units}
        for _ in range(30 * 20):
            battle.step()
            own_seen.update(unit.evo_state.own_children)
            new = [u for u in battle.units if u.id not in seen and u.card == "Skeleton"]
            seen.update(u.id for u in battle.units)
            interval = [u for u in new if u.id not in unit.evo_state.own_children]
            if interval:
                waves.append((battle.tick - 1 - placed, len(interval)))
        self.assertEqual(len(own_seen), 4, "exactly one healing wave in 30 s")
        # Interval run starts 20 ticks after placement; 7000 / 50 = 140 steps to the first
        # firing (re-pinned from 8000 / 160: the real game's first wave is at 8 s), 140
        # between firings; each wave lands the tick after it fires.
        self.assertEqual(waves[:4], [(160, 4), (300, 4), (440, 4), (580, 4)][:len(waves[:4])])
        self.assertEqual(len(waves), 4)                 # 160, 300, 440, 580 inside 600 ticks

    def test_freeze_holds_the_interval(self):
        battle, unit = _scene()
        for _ in range(100):
            battle.step()
        counter = unit.evo_state.counter
        unit.apply_status("Freeze", battle.time_ms + 1000, 0.0, 0.0)
        battle.step()
        self.assertEqual(unit.evo_state.counter, counter)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
