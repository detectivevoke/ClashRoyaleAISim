"""Evolved Royal Recruits: once the shield breaks, the Prince charge with a
250 charge range, 2x speed and a 266 charged hit at level 11
(src/crsim/evolutions/royal_recruits.py for sources)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import UnitDamageQueries  # noqa: E402
from crsim.combat import DamageApplication  # noqa: E402
from crsim.entity import has_flag  # noqa: E402
from crsim.evolutions import royal_recruits  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, tower, run  # noqa: E402

LEVEL = 11


def scene(evolved=True):
    battle = evo_battle(decks=(("RoyalRecruits",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    recruit = evo.spawn_unit(battle, 0, "Recruit", 3500, 12000, LEVEL, deploy_ms=0)
    if evolved:
        battle.evolution.adopt(recruit, royal_recruits.CARD)
    return battle, recruit


def break_shield(battle, recruit):
    attacker = battle.find_king(1)
    DamageApplication.damage(recruit.hp, 10000, 0, 0, 0,
                             UnitDamageQueries(recruit, attacker, battle._new_id()))


def first_tower_hit(battle, ticks=400):
    left = tower(battle, 1, "left")
    previous = left.hp.hit_points
    for tick in range(ticks):
        battle.step()
        if left.hp.hit_points < previous:
            return tick, previous - left.hp.hit_points
        previous = left.hp.hit_points
    return None, 0


class RoyalRecruitsEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(royal_recruits.CYCLES, 1)
        self.assertEqual((royal_recruits.CHARGE_RANGE, royal_recruits.CHARGE_SPEED_MULTIPLIER,
                          royal_recruits.DAMAGE_SPECIAL), (250, 200, 104))
        self.assertEqual(royal_recruits.charged_damage_at(11), 266)

    def test_level_eleven_body(self):
        _, recruit = scene()
        self.assertEqual((recruit.hp.shield, recruit.damage), (240, 133))
        self.assertEqual((recruit.card, recruit.row), ("Recruit", "Recruit_EV1"))


class RoyalRecruitsChargeTest(unittest.TestCase):
    def test_no_charge_while_the_shield_holds(self):
        battle, recruit = scene()
        run(battle, 60)
        self.assertEqual(recruit.movement.charge_progress, -1)
        tick, damage = first_tower_hit(battle)
        self.assertEqual(damage, 133)

    def test_the_break_starts_a_charge_that_doubles_speed_and_hits_for_266(self):
        battle, recruit = scene()
        run(battle, 5)
        break_shield(battle, recruit)
        self.assertEqual(recruit.hp.shield, 0)
        battle.step()
        self.assertEqual(recruit.movement_config.charge_range, 250)
        complete = None
        for tick in range(120):
            battle.step()
            if recruit.movement.charge_progress >= 10000:
                complete = tick
                break
        # 60 a step adds 60 * 1000 / 250 = 240: 42 moving steps (the step
        # after the break and 41 more) complete the 2500-unit charge.
        self.assertEqual(complete, 40)
        self.assertTrue(has_flag(recruit.entity, "CHARGING"))
        battle.step()
        self.assertTrue(recruit.target.charge_strike)
        self.assertEqual(recruit.movement_queries.speed_budget(), 120)
        tick, damage = first_tower_hit(battle)
        self.assertEqual(damage, 266)
        # The hit spends the charge.
        self.assertLess(recruit.movement.charge_progress, 10000)

    def test_a_plain_recruit_never_charges(self):
        battle, recruit = scene(evolved=False)
        run(battle, 5)
        break_shield(battle, recruit)
        run(battle, 80)
        self.assertEqual(recruit.movement.charge_progress, -1)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
