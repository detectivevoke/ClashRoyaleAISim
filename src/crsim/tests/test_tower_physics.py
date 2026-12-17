"""Pinned physics facts for tower HP, King Tower activation and the timeout tiebreak.

Verifies the claims in the development notes:

* 3.1  Tower HP is level-dependent; compare HP fractions, never absolutes.
* 3.2  The King Tower is dormant until it is damaged or a Princess Tower falls.
* 3.11 The real game's timeout tiebreak compares HP *fractions*; crsim compares
        absolute HP.

Every test here is a measurement against crsim's own battle engine, not against the
reference document.  The 3.2 tests failed before the King-dormancy fix (the
`activation_delay_ms = -1` sentinel in battle.py) and now pin the fixed behaviour.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS
from crsim.combat import DamageApplication, DamageQueries


def tower(battle, side, slot):
    """The live crown tower of one side in one slot."""
    for unit in battle.units:
        if unit.side == side and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def hp_fraction(unit):
    """A tower's current HP as a fraction of its own maximum, as the snapshot contract
    requires.  This is level-independent: a full tower is 1.0 at every level."""
    return unit.hp.hit_points / unit.hp.maximum


class TowerScalingTest(unittest.TestCase):
    """3.1: tower HP is level-dependent, so every cross-source comparison is a fraction."""

    # Real game values cited in the requirements doc: Princess Tower 1750 at level 4 and
    # 1890 at level 5; the reference engine's level 9 is Princess 2534 / King 4008.
    # The King's level-4/5 rows are not cited in the doc; they come from the same
    # tower-HP compounding rule that reproduces the cited values exactly.
    EXPECTED = {
        4: (1750, 2904),
        5: (1890, 3096),
        9: (2534, 4008),
        11: (3052, 4824),
    }

    def test_princess_and_king_hp_scale_with_level_and_reproduce_the_real_game_rows(self):
        for level, (princess_hp, king_hp) in self.EXPECTED.items():
            battle = Battle(king_levels=(level, level))
            for side in range(2):
                for slot in ("left", "right"):
                    self.assertEqual(tower(battle, side, slot).hp.maximum, princess_hp,
                                     "PrincessTower level %d" % level)
                self.assertEqual(tower(battle, side, "king").hp.maximum, king_hp,
                                 "KingTower level %d" % level)

    def test_a_full_tower_is_the_same_fraction_at_every_level_but_a_different_absolute(self):
        maxima = {}
        for level in self.EXPECTED:
            battle = Battle(king_levels=(level, level))
            princess = tower(battle, 0, "left")
            king = tower(battle, 0, "king")
            self.assertEqual(hp_fraction(princess), 1.0)
            self.assertEqual(hp_fraction(king), 1.0)
            maxima[level] = (princess.hp.maximum, king.hp.maximum)
        absolutes = sorted(maxima.values())
        self.assertEqual(absolutes, [maxima[level] for level in sorted(maxima)])
        # The doc's real-game pair: Princess 1750 at level 4, 1890 at level 5.  Absolute
        # HP rises 8%, while both towers are 1.0 of their own maximum.
        self.assertEqual((maxima[4][0], maxima[5][0]), (1750, 1890))
        self.assertAlmostEqual(maxima[5][0] / maxima[4][0], 1890 / 1750)

    def test_cross_level_absolute_comparison_can_pick_the_wrong_loser(self):
        # Level 4 at 1700/1750 = 97.1% is healthier than level 5 at 1750/1890 = 92.6%,
        # but its absolute HP is *lower*.  A bridge that compares absolutes across levels
        # would call the level-4 tower the more damaged one.
        battle = Battle(king_levels=(4, 5))
        low_level = tower(battle, 0, "left")
        high_level = tower(battle, 1, "left")
        low_level.hp.hit_points = 1700
        high_level.hp.hit_points = 1750
        self.assertLess(low_level.hp.hit_points, high_level.hp.hit_points)
        self.assertGreater(hp_fraction(low_level), hp_fraction(high_level))
        self.assertAlmostEqual(hp_fraction(low_level), 1700 / 1750, places=6)
        self.assertAlmostEqual(hp_fraction(high_level), 1750 / 1890, places=6)

    def test_absolute_hp_is_a_safe_comparison_only_within_one_level(self):
        # test_replay.py builds every replay with the same level on both sides
        # (lines 38, 51, 151, 209, 296), so its absolute HP assertions compare like for
        # like.  This test pins the property those assertions rely on.
        for level in (1, 11, 16):
            battle = Battle(levels=(level, level), king_levels=(level, level))
            for slot in ("left", "right", "king"):
                self.assertEqual(tower(battle, 0, slot).hp.maximum,
                                 tower(battle, 1, slot).hp.maximum,
                                 "level %d %s" % (level, slot))

    def test_to_dict_exposes_max_hp_so_a_caller_can_form_the_fraction(self):
        battle = Battle(king_levels=(4, 4))
        princess = tower(battle, 0, "left")
        princess.hp.hit_points = 875
        row = princess.to_dict()
        self.assertEqual(row["max_hp"], 1750)
        self.assertAlmostEqual(row["hp"] / row["max_hp"], 0.5)


class KingActivationTest(unittest.TestCase):
    """3.2: the King is dormant until damaged or until a Princess falls, then 3.3 s."""

    ACTIVATION_MS = 3300
    ACTIVATION_TICKS = ACTIVATION_MS // TICK_MS  # 66

    @staticmethod
    def dormant_battle_with_a_target_in_king_range():
        """An untouched battle plus a target the King can see but which cannot act for
        100 s (it stays in WAITING_TO_DEPLOY), so the King's own state is the only
        thing that can produce a King projectile."""
        battle = Battle()
        battle._spawn(0, "Knight", 9000, 27500, wait_ms=100000)
        return battle, battle.find_king(1)

    def test_an_undamaged_king_with_both_princesses_alive_does_not_fire(self):
        battle, king = self.dormant_battle_with_a_target_in_king_range()
        princesses = [tower(battle, 1, "left"), tower(battle, 1, "right")]
        king_shots = 0
        for _ in range(300):
            battle.step()
            king_shots += sum(1 for shot in battle.projectiles if shot.owner is king)
        self.assertTrue(king.hold_fire)
        self.assertFalse(king.target.targeting_component_active)
        self.assertIsNone(king.target.reference)
        self.assertEqual(king_shots, 0)
        self.assertEqual(king.hp.hit_points, king.hp.maximum)
        self.assertFalse(any(princess.dead for princess in princesses))

    def test_the_king_activates_3300_ms_after_being_damaged(self):
        battle = Battle()
        king = tower(battle, 1, "king")
        for _ in range(100):
            battle.step()
        self.assertTrue(king.hold_fire, "King must still be dormant before the damage")
        self.assertFalse(king.target.targeting_component_active)
        DamageApplication.damage(king.hp, 100, 0, 0, 0, DamageQueries())
        start_ms = battle.time_ms
        woke_ms = self._wait_for_activation(battle, king)
        self.assertEqual(woke_ms - start_ms, self.ACTIVATION_MS)
        self.assertTrue(king.target.targeting_component_active)

    def test_the_king_activates_3300_ms_after_a_princess_falls(self):
        battle = Battle()
        king = tower(battle, 1, "king")
        for _ in range(100):
            battle.step()
        self.assertTrue(king.hold_fire, "King must still be dormant before the Princess falls")
        battle.on_death(tower(battle, 1, "left"))
        start_ms = battle.time_ms
        woke_ms = self._wait_for_activation(battle, king)
        self.assertEqual(woke_ms - start_ms, self.ACTIVATION_MS)
        self.assertTrue(king.target.targeting_component_active)

    def _wait_for_activation(self, battle, king):
        for _ in range(200):
            battle.step()
            if not king.hold_fire:
                return battle.time_ms
        self.fail("King never activated")

    def test_the_activation_timer_it_does_arm_is_exactly_3300_ms(self):
        # Already correct: when the timer is armed before the King's first tick (here by
        # a Princess falling), it expires after exactly 66 ticks.  This pins the delay
        # arithmetic that the tests above reuse.
        battle = Battle()
        king = tower(battle, 1, "king")
        battle.on_death(tower(battle, 1, "left"))
        start_ms = battle.time_ms
        steps = 0
        for _ in range(200):
            battle.step()
            steps += 1
            if not king.hold_fire:
                break
        self.assertFalse(king.hold_fire)
        self.assertEqual(steps, self.ACTIVATION_TICKS)
        self.assertEqual(battle.time_ms - start_ms, self.ACTIVATION_MS)


class TiebreakTest(unittest.TestCase):
    """3.11: the tiebreak is driven by absolute HP, not by HP fractions."""

    @staticmethod
    def battle_at_timeout(king_levels=(11, 11), hp=None):
        """A battle one tick before the end of overtime, with selected tower HP set."""
        battle = Battle(king_levels=king_levels)
        for (side, slot), value in (hp or {}).items():
            tower(battle, side, slot).hp.hit_points = value
        battle.tick = 6000
        battle.time_ms = 300000
        return battle

    def run_until_over(self, battle, limit=1000):
        for _ in range(limit):
            battle.step()
            if battle.game_over:
                return
        self.fail("the tiebreak did not end the match within %d ticks" % limit)

    def test_the_drain_step_is_chosen_from_absolute_hp(self):
        # The published step table is in absolute HP, and lowest_tower() reads absolute
        # HP.  These two towers are at similar fractions (32.8% / 34.3%) but different
        # levels, and the step is read from the lower absolute HP, not the fraction.
        battle = self.battle_at_timeout(king_levels=(11, 4),
                                        hp={(0, "left"): 1000, (1, "left"): 600})
        self.assertEqual(battle.lowest_tower(), 600)
        # 600 absolute is in the "under 1000" band (40/tick); as fractions these are
        # 32.8% and 34.3%, which the table has no notion of.
        self.assertEqual(battle.drain_step(battle.lowest_tower()), 40)
        self.assertEqual(hp_fraction(tower(battle, 0, "left")), 1000 / 3052)
        self.assertEqual(hp_fraction(tower(battle, 1, "left")), 600 / 1750)

    def test_at_equal_levels_the_loser_can_differ_between_absolute_and_fraction(self):
        # Equal levels, but the King's maximum (4824) differs from a Princess's (3052):
        # side 0's King is at 62.2%, side 1's left Princess at 95.0%.  The fractional
        # rule makes side 0 lose; crsim's absolute rule kills side 1's Princess first.
        battle = self.battle_at_timeout(
            hp={(0, "king"): 3000, (1, "left"): 2900})
        self.assertLess(hp_fraction(tower(battle, 0, "king")),
                        hp_fraction(tower(battle, 1, "left")))
        self.assertLess(tower(battle, 1, "left").hp.hit_points,
                        tower(battle, 0, "king").hp.hit_points)
        self.run_until_over(battle)
        self.assertEqual(battle.winner, 0)

    def test_unequal_level_towers_can_flip_the_tiebreak_winner(self):
        # Level 11 side 0 at 2000/3052 = 65.5%; level 4 side 1 at 1700/1750 = 97.1%.
        # Fractions say side 0 is the more damaged and must lose; absolute HP says
        # side 1's 1700 is the global minimum, so crsim destroys it first and side 0 wins.
        battle = self.battle_at_timeout(
            king_levels=(11, 4), hp={(0, "left"): 2000, (1, "left"): 1700})
        self.assertLess(hp_fraction(tower(battle, 0, "left")),
                        hp_fraction(tower(battle, 1, "left")))
        self.assertLess(tower(battle, 1, "left").hp.hit_points,
                        tower(battle, 0, "left").hp.hit_points)
        self.run_until_over(battle)
        self.assertEqual(battle.winner, 0)


if __name__ == "__main__":
    unittest.main()
