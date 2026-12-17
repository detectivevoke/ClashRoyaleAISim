# crforge's loaded mass for rows that publish Mass = 0.
#
# Engine: Unit.__init__ reads a row's Mass, and falls back to
# UnitRecords.loadedMass for a zero:
#   (r * r / 250) * r / 62500, in Java int order, clamped to 1..20
# Source: core/src/main/java/org/crforge/core/battle/UnitRecords.java
#   @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
#
# The King (r 1400) and Princess (r 1000) towers publish Mass = 0 and are
# clamped to 20; the Cannon and BombTower (r 600) load 13 and the Tesla
# (r 500) loads 8. Before this fix every one of them carried mass 0, so the
# King contributed a zero push term to its neighbours and the three Skeletons
# first diverged at tick 396 of the real_ladder fold.
#
# Rows with a written mass keep it: the fallback only fires on a zero.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Unit


def tower(battle, side, slot):
    for unit in battle.units:
        if unit.side == side and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def placed_mass(battle, card):
    """The mass a freshly built unit of this card carries."""
    kind = "building" if card in ("Tesla", "Cannon", "BombTower") else "troop"
    unit = Unit(battle, battle._new_id(), 0, kind, 4000, 12000, card)
    return unit.entity.collision_radius, unit.entity.mass


class LoadedMassTableTest(unittest.TestCase):
    def test_towers_load_the_clamped_twenty(self):
        battle = Battle(king_levels=(11, 11))
        for side in range(2):
            for slot in ("left", "right"):
                princess = tower(battle, side, slot)
                self.assertEqual(princess.entity.collision_radius, 1000)
                self.assertEqual(princess.entity.mass, 20,
                                 "PrincessTower side %d %s" % (side, slot))
            king = tower(battle, side, "king")
            self.assertEqual(king.entity.collision_radius, 1400)
            self.assertEqual(king.entity.mass, 20, "KingTower side %d" % side)

    def test_zero_mass_buildings_load_the_integer_formula(self):
        battle = Battle(king_levels=(11, 11))
        for card, radius, mass in (("Tesla", 500, 8),
                                   ("Cannon", 600, 13),
                                   ("BombTower", 600, 13)):
            self.assertEqual(placed_mass(battle, card), (radius, mass), card)

    def test_written_masses_are_left_alone(self):
        battle = Battle(king_levels=(11, 11))
        for card, radius, mass in (("Knight", 500, 6),
                                   ("Giant", 750, 18),
                                   ("Golem", 750, 20)):
            self.assertEqual(placed_mass(battle, card), (radius, mass), card)


class LoadedMassPushTest(unittest.TestCase):
    """A King with a loaded mass is a real push neighbour."""

    def displacement(self, king_mass):
        battle = Battle(levels=(11, 11), king_levels=(11, 11))
        king = battle.find_king(0)
        if king_mass is not None:
            king.entity.mass = king_mass
        # A Skeleton overlapping the King, still deploying, so only the push
        # pass can move it. The King's own written mass is 0; loaded it is 20.
        battle._spawn(0, "Skeleton", king.entity.x, king.entity.y + 1600)
        skeleton = battle.units[-1]
        start = (skeleton.entity.x, skeleton.entity.y)
        battle.step()
        return start, (skeleton.entity.x, skeleton.entity.y)

    def test_a_loaded_king_pushes_a_neighbour_a_measured_150_units(self):
        start, end = self.displacement(None)
        self.assertEqual(start, (9000, 4600))
        self.assertEqual(end, (9000, 4750))
        self.assertEqual(end[1] - start[1], 150)

    def test_the_zero_mass_control_is_the_old_one_unit_drift(self):
        # The pre-fix behaviour: mass 0 makes the push term zero. The push
        # pass still adds its +1 floor, so the Skeleton creeps one unit.
        start, end = self.displacement(0)
        self.assertEqual(start, (9000, 4600))
        self.assertEqual(end, (9000, 4601))


if __name__ == "__main__":
    unittest.main()
