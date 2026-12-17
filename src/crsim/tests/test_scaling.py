# Tests pinned to crforge's own expectations:
#   core/src/test/java/org/crforge/core/pathfinding/combat/LevelScalingTest.java
#   core/src/test/java/org/crforge/core/pathfinding/combat/PackedLevelTest.java
#   core/src/test/java/org/crforge/core/pathfinding/combat/HitPointsTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import scaling
from crsim.hit_points import HitPoints
from crsim.scaling import COMMON, RARE, PackedLevel, scale

GLOBALS = scaling.STANDARD

# A Common entity at level 11: ten steps up.
LEVEL_11 = PackedLevel.from_level(11, COMMON)


def iterated_tower(base, level, early):
    """The tower rule as a floating-point iteration: early growth up to level 9, then 1.10."""
    multiplier = 100
    for i in range(1, level):
        multiplier = int(multiplier * (early if i < 9 else 1.10))
    return int(base * multiplier / 100.0)


class PackedLevelTest(unittest.TestCase):
    def test_a_level_is_rebased_on_the_rarity(self):
        self.assertEqual(PackedLevel.from_level(11, COMMON), 10)
        self.assertEqual(PackedLevel.from_level(11, RARE), 0x208)
        self.assertEqual(PackedLevel.from_level(11, scaling.EPIC), 0x505)
        self.assertEqual(PackedLevel.from_level(11, scaling.LEGENDARY), 0x802)
        self.assertEqual(PackedLevel.from_level(11, scaling.CHAMPION), 0xA00)
        self.assertEqual(PackedLevel.from_level(1, COMMON), 0)

    def test_a_level_below_the_first_is_floored(self):
        self.assertEqual(PackedLevel.from_level(2, scaling.LEGENDARY), 0x800)
        self.assertEqual(PackedLevel.steps(0x800), 0)

    def test_a_packed_level_is_rebased(self):
        self.assertEqual(PackedLevel.pack(0x208, RARE), 0x208)
        self.assertEqual(PackedLevel.pack(0x208, COMMON), 10)
        self.assertEqual(PackedLevel.pack(0x503, RARE), 0x206)

    def test_the_fields_read_back(self):
        self.assertEqual(PackedLevel.steps(0x208), 8)
        self.assertEqual(PackedLevel.relative_level(0x208), 2)
        self.assertEqual(PackedLevel.level(0x208), 11)
        self.assertEqual(PackedLevel.level(10), 11)
        self.assertEqual(PackedLevel.steps(0x80), -128)

    def test_a_level_below_one_is_refused(self):
        with self.assertRaises(ValueError):
            PackedLevel.from_level(0, COMMON)


class LevelScalingTest(unittest.TestCase):
    def test_the_knight_at_level_eleven(self):
        self.assertEqual(scale(GLOBALS, 79, LEVEL_11, scaling.CARD_DAMAGE, COMMON), 202)
        self.assertEqual(scale(GLOBALS, 690, LEVEL_11, scaling.CARD_HITPOINTS, COMMON), 1766)

    def test_the_towers_at_level_eleven(self):
        self.assertEqual(scale(GLOBALS, 1400, LEVEL_11, scaling.TOWER_HITPOINTS, COMMON), 3052)
        self.assertEqual(scale(GLOBALS, 2400, LEVEL_11, scaling.KING_HITPOINTS, COMMON), 4824)
        self.assertEqual(scale(GLOBALS, 50, LEVEL_11, scaling.TOWER_DAMAGE, COMMON), 109)
        self.assertEqual(scale(GLOBALS, 50, LEVEL_11, scaling.KING_DAMAGE, COMMON), 109)

    def test_the_card_rule_is_the_iterated_floor(self):
        for rarity in scaling.PUBLISHED:
            multiplier = 100
            for steps in range(1, rarity.level_count):
                multiplier += multiplier // 10
                packed = (rarity.relative_level << 8) | steps
                self.assertEqual(
                    scale(GLOBALS, 1000, packed, scaling.CARD_HITPOINTS, rarity),
                    1000 * multiplier // 100,
                    "%s, %d steps" % (rarity.name, steps))

    def test_one_step_below_the_first_level(self):
        below_first = PackedLevel.king(0, COMMON)
        self.assertEqual(PackedLevel.steps(below_first), -1)
        for mode in (scaling.KING_HITPOINTS, scaling.KING_DAMAGE,
                     scaling.TOWER_HITPOINTS, scaling.TOWER_DAMAGE):
            self.assertEqual(scale(GLOBALS, 1234, below_first, mode, COMMON), 1234)
        self.assertEqual(scale(GLOBALS, 0, below_first, scaling.CARD_DAMAGE, COMMON), 0)
        with self.assertRaises(NotImplementedError):
            scale(GLOBALS, 1234, below_first, scaling.CARD_DAMAGE, COMMON)

    def test_a_kings_level_packs(self):
        for level in range(1, 17):
            self.assertEqual(PackedLevel.king(level, COMMON), PackedLevel.from_level(level, COMMON))
        self.assertEqual(PackedLevel.king(0, COMMON), 0xFF)
        with self.assertRaises(ValueError):
            PackedLevel.king(-1, COMMON)

    def test_past_the_last_level_the_table_is_read(self):
        self.assertEqual(COMMON.multiplier(15), 450)
        self.assertEqual(scale(GLOBALS, 1000, 16, scaling.CARD_HITPOINTS, COMMON), 4500)

    def test_the_tower_rule_at_the_published_values(self):
        for level in range(1, 17):
            packed = PackedLevel.from_level(level, COMMON)
            self.assertEqual(scale(GLOBALS, 2400, packed, scaling.KING_HITPOINTS, COMMON),
                             iterated_tower(2400, level, 1.07))
            self.assertEqual(scale(GLOBALS, 1400, packed, scaling.TOWER_HITPOINTS, COMMON),
                             iterated_tower(1400, level, 1.08))
            self.assertEqual(scale(GLOBALS, 50, packed, scaling.KING_DAMAGE, COMMON),
                             iterated_tower(50, level, 1.08))
            self.assertEqual(scale(GLOBALS, 50, packed, scaling.TOWER_DAMAGE, COMMON),
                             iterated_tower(50, level, 1.08))

    def test_the_base_comes_back_unscaled(self):
        self.assertEqual(scale(GLOBALS, 123, 0x200, scaling.CARD_DAMAGE, RARE), 123)
        self.assertEqual(scale(GLOBALS, 123, LEVEL_11, scaling.NONE, COMMON), 123)
        self.assertEqual(scale(GLOBALS, 123, LEVEL_11, scaling.CARD_DAMAGE, None), 123)

    def test_the_cap_moves_with_the_rarity(self):
        self.assertEqual(scale(GLOBALS, 2400, LEVEL_11, scaling.KING_HITPOINTS, None), 4824)
        self.assertEqual(scale(GLOBALS, 1400, 0x20A, scaling.TOWER_HITPOINTS, RARE), 3164)

    def test_the_edges_of_the_compounding(self):
        self.assertEqual(scale(GLOBALS, 1, 100, scaling.TOWER_HITPOINTS, COMMON), 11247)
        self.assertEqual(scale(GLOBALS, 7, 100, scaling.KING_HITPOINTS, COMMON), 72711)
        self.assertEqual(scale(GLOBALS, 1, 127, scaling.TOWER_HITPOINTS, COMMON), 147394)
        self.assertEqual(scale(GLOBALS, 7, 127, scaling.KING_HITPOINTS, COMMON), 952751)
        self.assertEqual(scale(GLOBALS, 1400, 0x80, scaling.TOWER_HITPOINTS, COMMON), 1400)

    def test_the_hit_points_getter(self):
        self.assertEqual(scaling.hitpoints(GLOBALS, 2400, LEVEL_11, COMMON, True, False), 4824)
        self.assertEqual(scaling.hitpoints(GLOBALS, 1400, LEVEL_11, COMMON, False, True), 3052)
        self.assertEqual(scaling.hitpoints(GLOBALS, 690, LEVEL_11, COMMON, False, False), 1766)

    def test_the_damage_getter(self):
        self.assertEqual(scaling.damage(GLOBALS, 50, LEVEL_11, COMMON, True, False, None), 109)
        self.assertEqual(scaling.damage(GLOBALS, 50, LEVEL_11, COMMON, False, True, None), 109)
        self.assertEqual(scaling.damage(GLOBALS, 79, LEVEL_11, COMMON, False, False, None), 202)
        self.assertEqual(scaling.damage(GLOBALS, 79, LEVEL_11, COMMON, False, False, lambda: 45), 202)
        self.assertEqual(scaling.damage(GLOBALS, 0, LEVEL_11, COMMON, False, False, lambda: 45), 45)
        self.assertEqual(scaling.damage(GLOBALS, 0, LEVEL_11, COMMON, False, False, lambda: 0), 0)
        self.assertEqual(scaling.damage(GLOBALS, 0, LEVEL_11, COMMON, False, False, None), 0)


class HitPointsTest(unittest.TestCase):
    def test_created_at_the_maximum(self):
        hp = HitPoints(3052)
        self.assertEqual(hp.hit_points, 3052)
        self.assertEqual(hp.maximum, 3052)
        self.assertEqual(hp.team_pool(0), 3052)
        self.assertEqual(hp.team_pool(1), 3052)
        self.assertEqual(hp.last_hit_heading, 0)
        self.assertEqual(hp.shield, 0)
        self.assertEqual(hp.shield_maximum, 0)
        self.assertEqual(hp.dedupe_ids, [])

    def test_a_non_positive_maximum_is_refused(self):
        with self.assertRaises(ValueError):
            HitPoints(0)

    def test_the_alive_test(self):
        hp = HitPoints(10)
        self.assertTrue(hp.alive())
        self.assertTrue(HitPoints.alive_or_none(hp))
        hp.hit_points = 1
        self.assertTrue(hp.alive())
        hp.hit_points = 0
        self.assertFalse(hp.alive())
        hp.hit_points = -5
        self.assertFalse(hp.alive())
        self.assertTrue(HitPoints.alive_or_none(None))

    def test_the_removal_test(self):
        hp = HitPoints(10)
        self.assertFalse(HitPoints.removable(False, hp))
        self.assertTrue(HitPoints.removable(True, hp))
        hp.hit_points = 0
        self.assertTrue(HitPoints.removable(False, hp))
        self.assertFalse(HitPoints.removable(False, None))
        self.assertTrue(HitPoints.removable(True, None))

    def test_the_dedupe_list(self):
        hp = HitPoints(10)
        self.assertFalse(hp.is_dedupe_listed(7))
        hp.list_dedupe(7, 120)
        hp.list_dedupe(9, 121)
        self.assertTrue(hp.is_dedupe_listed(7))
        self.assertEqual(hp.dedupe_ids, [7, 9])
        self.assertEqual(hp.dedupe_tick(7), 120)
        hp.refresh_dedupe(7, 130)
        self.assertEqual(hp.dedupe_tick(7), 130)
        self.assertEqual(hp.dedupe_tick(9), 121)
        with self.assertRaises(ValueError):
            hp.dedupe_tick(8)

    def test_the_team_pools(self):
        hp = HitPoints(10)
        hp.set_team_pool(1, 4)
        self.assertEqual(hp.team_pool(0), 10)
        self.assertEqual(hp.team_pool(1), 4)

    def test_the_decay(self):
        lives = [
            (824, 30000, 137, 602),
            (322, 30000, 53, 608),
            (529, 30000, 88, 602),
            (207, 30000, 34, 609),
            (847, 29000, 146, 581),
            (1313, 10000, 656, 201),
        ]
        for maximum, lifetime, step, visits_expected in lives:
            hp = HitPoints(maximum)
            hp.decay_step = HitPoints.decay_step_of(maximum, lifetime)
            self.assertEqual(hp.decay_step, step, "step for %d" % maximum)
            visits = 1
            while not hp.decay():
                visits += 1
            self.assertEqual(visits, visits_expected, "visits for %d" % maximum)
            self.assertEqual(hp.hit_points, 0)
            self.assertEqual(hp.decay_carry, 0)
        self.assertEqual(HitPoints.decay_step_of(824, 0), 0)

    def test_the_decay_carries(self):
        hp = HitPoints(824)
        hp.decay_step = 137
        self.assertFalse(hp.decay())
        self.assertEqual(hp.hit_points, 823)
        self.assertEqual(hp.decay_carry, 37)
        hp.decay()
        self.assertEqual(hp.hit_points, 822)
        self.assertEqual(hp.decay_carry, 74)
        hp.decay()
        self.assertEqual(hp.hit_points, 820)
        self.assertEqual(hp.decay_carry, 11)


if __name__ == "__main__":
    unittest.main()
