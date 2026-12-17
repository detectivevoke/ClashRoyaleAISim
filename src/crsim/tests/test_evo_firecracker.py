"""Evo Firecracker: firework areas that burn and slow.

Real-game numbers (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__firecracker_ev1.toml; level 11):
* buff FirecrackerFireworks_EV1: 20 a 250 ms hit -> 51 at level 11 (204 dps; real ~192),
  speed -15%, crown towers -70% -> 16 a hit; one instance per cast (the August
  2023 balance note removed the stacking of intersecting spark areas);
* big area r 2500 for 3000 ms at the impact, 5 small areas r 1200 for 2500 ms
  where the sparks land (5000 out, fanned -32..32 degrees, 10 steps of flight).

The tests run the module through a test-local Battle subclass that installs the
two hooks the development notes asks for in battle.py.
"""

import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim.battle import Battle, Projectile  # noqa: E402
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import firecracker as fc  # noqa: E402


# A point out of every crown tower's reach (>= 10900 from each princess).
MID = (9000, 16000)
# Where a shell's owner stands: out of reach of everything in these tests.
FAR = (1000, 1500)


def _frozen_enemy(battle, card, x, y):
    battle._spawn(1, card, x, y, level=11)
    unit = battle.units[-1]
    unit.entity.movement_active = False
    unit.target.targeting_component_active = False
    return unit


def _shell(battle, owner, start, aim):
    """A shell of the evolved Firecracker that lands on ``aim`` now."""
    projectile = Projectile(battle._new_id(), owner, fc.PROJECTILE, aim[0], aim[1],
                            aim[0], aim[1])
    projectile.evo_start = start
    projectile.evo_cast_id = owner.evo_cast_id
    battle._impact(projectile)
    return projectile


def _hits(battle, unit, ticks):
    """(tick, damage) of every hit-point loss of ``unit`` over the next ticks."""
    out = []
    last = unit.hp.hit_points
    for _ in range(ticks):
        tick = battle.tick
        battle.step()
        if unit.hp.hit_points != last:
            out.append((tick, last - unit.hp.hit_points))
            last = unit.hp.hit_points
    return out


class TestEvoFirecrackerRows(unittest.TestCase):

    def test_cycles_cost_and_rows(self):
        # spells_evolved.Firecracker_EV1 (16.635.8): DarkElixirCost 2, ManaCost 3.
        self.assertEqual((fc.CYCLES, fc.MANA_COST), (2, 3))
        self.assertEqual(fc.EVOLVED_ROW, "Firecracker_EV1")
        self.assertEqual(fc.PROJECTILE, "FirecrackerProjectile_EV1")

    def test_a_buff_hit_is_12_at_level_11(self):
        # Re-pinned 12 -> 51: the row's 20 is the damage of each 250 ms hit (real game about
        # 192 dps at level 11, docs/REAL_EVOLUTIONS.md), not per second.
        self.assertEqual(fc.hit_damage(11), 51)

    def test_the_body_is_the_base_firecracker_with_the_ev1_shell(self):
        battle = evo_battle()
        evo = fc.spawn(battle, 0, 9000, 10000, level=11)
        battle._spawn(0, "Firecracker", 9000, 11000, level=11)
        plain = battle.units[-1]
        self.assertEqual((evo.card, evo.row, evo.projectile),
                         ("Firecracker", "Firecracker_EV1", "FirecrackerProjectile_EV1"))
        self.assertEqual(evo.hp.hit_points, plain.hp.hit_points)
        self.assertEqual(plain.projectile, "FirecrackerProjectile")


class TestEvoFirecrackerSparks(unittest.TestCase):

    def test_five_sparks_fan_5000_beyond_the_aim(self):
        points = fc.spark_points(9000, 10000, 9000, 15000)
        self.assertEqual(len(points), 5)
        # The middle spark flies straight on: 5000 past the aim.
        self.assertEqual(points[2], (9000, 20000))
        # The fan is symmetric about the shot line (+-16, +-32 degrees).
        for left, right in ((0, 4), (1, 3)):
            self.assertEqual(points[left][0] - 9000, 9000 - points[right][0])
            self.assertEqual(points[left][1], points[right][1])
        for x, y in points:
            self.assertAlmostEqual(((x - 9000) ** 2 + (y - 15000) ** 2) ** 0.5, 5000, delta=3)

    def test_a_spark_flies_ten_steps(self):
        # 5000 at 550 a step: after 9 steps 50 remain, arriving on the 10th.
        self.assertEqual(fc.spark_flight_ticks(), 10)


class TestEvoFirecrackerAreas(unittest.TestCase):

    def setUp(self):
        self.battle = evo_battle()
        self.owner = fc.spawn(self.battle, 0, *FAR, level=11)
        self.owner.entity.movement_active = False
        self.owner.target.targeting_component_active = False
        self.knight = _frozen_enemy(self.battle, "Knight", *MID)

    def test_fc1_big_area_burns_11_hits_of_12(self):
        start = (MID[0], MID[1] - 5700)
        impact_tick = self.battle.tick
        _shell(self.battle, self.owner, start, MID)
        hits = _hits(self.battle, self.knight, 100)
        # Applied on the area's 250 ms cadence (first at age 250) for its 3000 ms,
        # each application refreshing the one instance to 400 ms; the instance
        # hits every 5 visits. The area's first update is the tick after the
        # impact, so the first application is at +6 and its first hit at +11.
        # Ported cadence (crforge filterHitDue + countHit); the 16.635.8 row's
        # nominal 51 dps x 3 s is 153, the instance's own clock gives 11 hits.
        self.assertEqual([d for _, d in hits], [51] * 11)
        self.assertEqual(hits[0][0], impact_tick + 11)
        self.assertEqual([t - hits[0][0] for t, _ in hits], list(range(0, 55, 5)))
        self.assertEqual(self.knight.hp.hit_points, self.knight.hp.maximum - 561)  # 11 x 51 (was 11 x 12)

    def test_fc2_the_buff_slows_15_percent_while_it_lives(self):
        _shell(self.battle, self.owner, (MID[0], MID[1] - 5700), MID)
        for _ in range(8):
            self.battle.step()
        self.assertEqual(self.knight.status_multiplier(), 0.85)
        for _ in range(80):
            self.battle.step()
        self.assertEqual(self.knight.status_multiplier(), 1.0)

    def test_overlapping_areas_of_one_cast_do_not_stack(self):
        # Two shells of the same Firecracker on the same point: one instance.
        _shell(self.battle, self.owner, (MID[0], MID[1] - 5700), MID)
        _shell(self.battle, self.owner, (MID[0], MID[1] - 5700), MID)
        hits = _hits(self.battle, self.knight, 100)
        self.assertEqual([d for _, d in hits], [51] * 11)

    def test_two_evolved_firecrackers_stack(self):
        other = fc.spawn(self.battle, 0, FAR[0] + 1000, FAR[1], level=11)
        other.entity.movement_active = False
        other.target.targeting_component_active = False
        _shell(self.battle, self.owner, (MID[0], MID[1] - 5700), MID)
        _shell(self.battle, other, (MID[0], MID[1] - 5700), MID)
        hits = _hits(self.battle, self.knight, 100)
        self.assertEqual([d for _, d in hits], [102] * 11)

    def test_small_areas_appear_where_the_sparks_land(self):
        impact_tick = self.battle.tick
        start = (MID[0], MID[1] - 5700)
        _shell(self.battle, self.owner, start, MID)
        state = self.battle._evo_firecracker
        self.assertEqual(len(state["sparks"]), 5)
        for _ in range(12):
            self.battle.step()
        small = [a for a in state["areas"] if a["name"] == "FirecrackerFireworksSmall_EV1"]
        self.assertEqual(len(small), 5)
        expected = sorted(fc.spark_points(start[0], start[1], MID[0], MID[1]))
        self.assertEqual(sorted((a["x"], a["y"]) for a in small), expected)
        self.assertEqual({a["start_tick"] for a in small}, {impact_tick + 11})
        self.assertEqual({a["radius"] for a in small}, {1200})

    def test_a_knight_under_a_small_area_takes_9_hits(self):
        # The small area lives 2500 ms: applications at ages 250..2250, then the
        # 400 ms tail to 2650, so hits at 500, 750 .. 2500 (the big area's run
        # to 3000 gives 11).
        start = (MID[0], MID[1] - 10700)
        aim = (MID[0], MID[1] - 5000)          # the middle spark lands on MID
        _shell(self.battle, self.owner, start, aim)
        hits = _hits(self.battle, self.knight, 100)
        self.assertEqual([d for _, d in hits], [51] * 9)


class TestEvoFirecrackerTower(unittest.TestCase):

    def test_fc3_a_crown_tower_takes_4_a_hit(self):
        battle = evo_battle()
        owner = fc.spawn(battle, 0, 17000, 1500, level=11)
        owner.entity.movement_active = False
        owner.target.targeting_component_active = False
        tower = [u for u in battle.units if u.kind == "princess" and u.side == 1
                 and u.entity.x < 9000][0]
        _shell(battle, owner, (3500, 19800), (tower.entity.x, tower.entity.y))
        owner.hp.hit_points = owner.hp.maximum * 100  # out-live the tower's shots
        hits = _hits(battle, tower, 100)
        # 51 at -70%, rounded up: 16 (was 4 from the per-second reading).
        self.assertEqual([d for _, d in hits], [16] * 11)


class TestEvoFirecrackerInBattle(unittest.TestCase):

    def test_the_evolved_shot_leaves_its_areas_and_the_plain_one_none(self):
        battle = evo_battle()
        fc.spawn(battle, 0, 9000, 12000, level=11)
        battle._spawn(1, "Knight", 9000, 17000, level=11)
        knight = battle.units[-1]
        for _ in range(60):
            battle.step()
        areas = battle._evo_firecracker["areas"]
        self.assertTrue(any(a["name"] == "FirecrackerFireworksBig_EV1" for a in areas))
        self.assertLess(knight.hp.hit_points, knight.hp.maximum)

        plain = evo_battle()
        plain._spawn(0, "Firecracker", 9000, 12000, level=11)
        plain._spawn(1, "Knight", 9000, 17000, level=11)
        for _ in range(60):
            plain.step()
        self.assertIsNone(getattr(plain, "_evo_firecracker", None))


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
