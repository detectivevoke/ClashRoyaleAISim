# Evolved Giant Snowball (evo-g): the 4-tile roll, its once-per-object hit and
# slow, and the troops it carries and drops, against the shipped 16.635.8 rows
# and crforge RollingRun / CaptureRun.
#
# Rows (src/crsim/data/tables/csv_logic__characters__snowball_ev1.toml):
#   SnowballSpell_EV1_rolling_projectile  Speed 300, DistanceY 4000, Radius 2500,
#     BuffOnHit snowball_spell_ev1_hit 3000 ms (70 dps, HitFrequency -1: one
#     hit, 179 at level 11; 18 per hit to crown towers, 46; -35%)
#   SnowballSpell_EV1_capture_unit  radius 2500, troops only, drag 300,
#     hide distance 100, -100 while held, -35% for 3000 ms on release
#
# Test-local Battle subclass installs the tick hook in the development notes.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import PROJECTILES
from crsim.evolutions import giant_snowball as evo


def _stand(battle, side, card, x, y):
    before = len(battle.units)
    battle._spawn(side, card, x, y, deploy_ms=0, wait_ms=200000)
    return battle.units[before]


def _roll_out(battle, roll, limit=40):
    for _ in range(limit):
        if roll.done:
            return
        battle.step()
    raise AssertionError("roll did not end")


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


class EvoGiantSnowballTest(unittest.TestCase):
    def test_rows(self):
        self.assertEqual(PROJECTILES["SnowballSpell"]["radius"], 2500)
        self.assertEqual(evo.CYCLES, 2)  # spells_evolved Snowball_EV1 DarkElixirCost
        self.assertEqual((evo.SPEED, evo.DISTANCE_Y, evo.RADIUS, evo.BUFF_MS, evo.SLOW_PERCENT),
                         (300, 4000, 2500, 3000, 35))
        roll = evo.Roll(Battle(), 0, 9000, 19000, 11)
        self.assertEqual((roll.damage, roll.tower_damage), (179, 46))

    def test_destination_by_side_and_walked_back_off_the_map(self):
        battle = Battle()
        self.assertEqual(evo.Roll(battle, 0, 9000, 19000, 11).destination_y, 23000)
        self.assertEqual(evo.Roll(battle, 1, 9000, 19000, 11).destination_y, 15000)
        # 30500 + 4000 is past the 32000 edge: walked back 100 at a time.
        self.assertEqual(evo.Roll(battle, 0, 9000, 30500, 11).destination_y, 31900)

    def test_roll_hits_once_carries_and_drops(self):
        battle = evo_battle()
        carried = _stand(battle, 1, "Knight", 9000, 20000)
        far = _stand(battle, 1, "Knight", 9000, 24800)
        beyond = _stand(battle, 1, "Knight", 9000, 26500)
        start = battle.time_ms
        roll = evo.on_impact(battle, 0, 9000, 19000, 11)
        _roll_out(battle, roll)
        # 4000 at 300 a step: 13 moves and the arrival, on the 14th update after
        # the landing tick.
        self.assertEqual(roll.end_ms, start + 14 * 50)
        self.assertEqual((roll.x, roll.y), (9000, 23000))
        # One hit each, however many steps it stood in the circle.
        self.assertEqual(carried.hp.maximum - carried.hp.hit_points, 179)
        self.assertEqual(far.hp.maximum - far.hp.hit_points, 179)
        self.assertEqual(far.status_buffs["snowball_spell_ev1_hit"][1], 0.65)
        # Carried: let go near where the ball stopped (one step behind it, as
        # the capture steps before the roll), unheld, slowed 3000 ms from there.
        self.assertIn(carried, roll.released)
        # 1800 past the end: reached on the last steps, so hit and caught too.
        self.assertIn(far, roll.released)
        # 3500 past it: beyond 2500 plus the Knight's body, never touched.
        self.assertEqual(beyond.hp.hit_points, beyond.hp.maximum)
        self.assertNotIn(beyond, roll.released)
        self.assertGreater(carried.entity.y, 22000)
        self.assertEqual(carried.stun_until_ms, 0)
        self.assertIsNone(carried.evo_g_captor)
        self.assertEqual(carried.status_buffs["snowball_spell_ev1_after_release"],
                         (roll.end_ms + 3000, 0.65, 0.65))

    def test_crown_tower_takes_46_and_buildings_are_not_carried(self):
        battle = evo_battle()
        tower = next(u for u in battle.units if u.kind == "princess" and u.side == 1
                     and u.entity.x == 3500)
        cannon = _stand(battle, 1, "Cannon", 3500, 21500)
        roll = evo.on_impact(battle, 0, 3500, 20000, 11)
        _roll_out(battle, roll)
        self.assertEqual(tower.hp.maximum - tower.hp.hit_points, 46)
        self.assertEqual(cannon.hp.maximum - cannon.hp.hit_points, 179)
        self.assertNotIn(cannon, roll.released)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["Snowball"]
        self.assertEqual((entry["evolved_row"], entry["cycles"]), ("Snowball_EV1", 2))
        self.assertIs(entry["on_impact"], evo.on_impact)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
