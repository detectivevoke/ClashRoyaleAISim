# Audit: the MinimumRange column, from the shipped row to the target a live
# battle actually takes.
#
# Reference
# ---------
# crforge `AttackRange.minRange` reads the config's MinimumRange, lets the active
# attack sequence step override it, and adds the owner's own collision radius
# when the minimum is positive under ADD_CHARACTER_RANGE_TO_RADIUS.
# `RangeTest.rangeTest` then requires the target to sit at or beyond
# `target radius + minimum range`, and `CandidateSelector` applies that test to
# each candidate on its own (`if (minimum >= 1 && !rangeTest(..., true))
# continue;`), so a candidate inside the ring is passed over without rejecting
# the whole selection. Ported at
#   crforge core/src/main/java/org/crforge/core/pathfinding/target/AttackRange.java,
#   RangeTest.java, CandidateSelector.java @
#   1f4243c4aec474199ba83edc329b651686c350c6
# The port's targeting.py already implements both pieces; the missing link was
# TargetingConfig.for_unit, which never received the row's column.
#
# Measured 2026-11-30 at Battle level 11 (50 ms ticks), frozen Knight victim at
# (9000, 16000 + distance), attacker at (9000, 16000). "acquired" means the
# victim's HP fell, or the attacker's first reference was the victim (GoblinCannon
# acquires but its row deals 0). Before the wiring all four rows took the Knight
# at every distance; after it they pass over every distance inside the ring and
# take the princess tower instead.
#
#   attacker             d=500  1000   3400   3500   3600   7500
#   ------------------  -----  -----  -----  -----  -----  -----
#   Mortar             before  yes    yes    yes    yes    yes    yes
#                      after   no     no     no     no     no     yes (266)
#   Mortar_Owned       before  yes    yes    yes    yes    yes    yes
#                      after   no     no     no     no     no     yes (266)
#   BarbarianLauncher  before  yes    yes    yes    yes    yes    yes
#                      after   no     no     no     no     no     yes (2)
#   GoblinCannon       before  yes    yes    yes    yes    yes    yes
#                      after   no     no     no     no     no     yes (0)
#   Knight (melee)     before  yes    yes    yes    yes    yes    yes
#                      after   yes    yes    yes    yes    yes    yes (202)
#
# The ring boundary is target radius 500 + MinimumRange 3500 + the owner's own
# collision radius (Mortar/BarbarianLauncher/GoblinCannon 600 -> 4600,
# Mortar_Owned 1000 -> 5000), inclusive. Measured at 4599/4600 and 4999/5000.

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import CARDS  # noqa: E402
from crsim.targeting import (  # noqa: E402
    MODE_TAKE, AttackRange, reference_validator_validate,
)

FREEZE_MS = 200000
DISTANCES = (500, 1000, 3400, 3500, 3600, 7500)

# The four rows that publish MinimumRange 3500: (range, minimum_range, collision_radius).
MIN_RANGE_ROWS = {
    "BarbarianLauncher": (11500, 3500, 600),
    "GoblinCannon": (22000, 3500, 600),
    "Mortar": (11500, 3500, 600),
    "Mortar_Owned": (20000, 3500, 1000),
}

# Measured after the wiring: (acquired, damage, first reference).
MEASURED_AFTER = {
    "Mortar": {
        500: (False, 0, "PrincessTower"), 1000: (False, 0, "PrincessTower"),
        3400: (False, 0, "PrincessTower"), 3500: (False, 0, "PrincessTower"),
        3600: (False, 0, "PrincessTower"), 7500: (True, 266, "Knight"),
    },
    "Mortar_Owned": {
        500: (False, 0, "PrincessTower"), 1000: (False, 0, "PrincessTower"),
        3400: (False, 0, "PrincessTower"), 3500: (False, 0, "PrincessTower"),
        3600: (False, 0, "PrincessTower"), 7500: (True, 266, "Knight"),
    },
    "BarbarianLauncher": {
        500: (False, 0, "PrincessTower"), 1000: (False, 0, "PrincessTower"),
        3400: (False, 0, "PrincessTower"), 3500: (False, 0, "PrincessTower"),
        3600: (False, 0, "PrincessTower"), 7500: (True, 2, "Knight"),
    },
    "GoblinCannon": {
        500: (False, 0, "PrincessTower"), 1000: (False, 0, "PrincessTower"),
        3400: (False, 0, "PrincessTower"), 3500: (False, 0, "PrincessTower"),
        3600: (False, 0, "PrincessTower"), 7500: (True, 0, "Knight"),
    },
}


def _new_unit(battle, side, card, x, y, wait_ms=0):
    """Spawns one card and returns its Unit (the last body carrying that card)."""
    before = len(battle.units)
    battle._spawn(side, card, x, y, wait_ms=wait_ms)
    for unit in battle.units[before:]:
        if unit.card == card:
            return unit
    raise AssertionError("_spawn(%r) created no unit" % (card,))


def _measure(card, distance, limit=200):
    """(acquired, damage, first reference) against a frozen Knight `distance` away."""
    battle = Battle()
    victim = _new_unit(battle, 1, "Knight", 9000, 16000 + distance, wait_ms=FREEZE_MS)
    before = victim.hp.hit_points
    unit = _new_unit(battle, 0, card, 9000, 16000)
    first_reference = None
    for _ in range(limit):
        battle.step()
        if first_reference is None and unit.target.reference is not None:
            first_reference = unit.target.reference.entity.name
        after = victim.hp.hit_points if victim.hp is not None else 0
        if after < before:
            return True, before - after, first_reference
    return first_reference == victim.entity.name, 0, first_reference


class MinimumRangeConfigTest(unittest.TestCase):
    def test_every_publishing_row_carries_its_minimum_range(self):
        self.assertEqual(
            {name for name, row in CARDS.items() if row.get("minimum_range")},
            set(MIN_RANGE_ROWS))
        for name, (raw_range, declared_min, radius) in MIN_RANGE_ROWS.items():
            battle = Battle()
            unit = _new_unit(battle, 0, name, 9000, 16000)
            self.assertEqual(unit.config.range, raw_range, name)
            self.assertEqual(unit.config.minimum_range, declared_min, name)
            self.assertEqual(unit.config.collision_radius, radius, name)
            # AttackRange.min_range adds the owner's own radius to a positive minimum.
            self.assertEqual(AttackRange.min_range(unit.target), declared_min + radius, name)
        print("\nMIN RANGE CONFIG: %s" % MIN_RANGE_ROWS)

    def test_melee_rows_keep_a_zero_minimum_and_still_acquire(self):
        knight_row = CARDS["Knight"]
        self.assertEqual(knight_row.get("minimum_range", 0), 0)
        battle = Battle()
        knight = _new_unit(battle, 0, "Knight", 9000, 16000)
        self.assertEqual(knight.config.minimum_range, 0)
        self.assertEqual(AttackRange.min_range(knight.target), 0)
        measured = {distance: _measure("Knight", distance) for distance in DISTANCES}
        # The knight's own first reference can be the default target (a crown
        # tower); what matters here is that the melee zero-minimum unit still
        # acquires and hits the frozen victim at every distance.
        self.assertEqual({distance: (acquired, damage)
                          for distance, (acquired, damage, _) in measured.items()},
                         {distance: (True, 202) for distance in DISTANCES})
        print("\nMELEE: minimum=0, Knight acquires and deals 202 at %s" % (DISTANCES,))


class MinimumRangeAcquisitionTest(unittest.TestCase):
    def test_the_four_publishing_rows_at_six_distances(self):
        measured = {name: {distance: _measure(name, distance) for distance in DISTANCES}
                    for name in MIN_RANGE_ROWS}
        self.assertEqual(measured, MEASURED_AFTER)
        print("\nMIN RANGE ACQUISITION:")
        for name, row in measured.items():
            print("  %-18s %s" % (name, row))

    def test_the_ring_boundary_is_inclusive(self):
        # target radius 500 + minimum 3500 + owner radius, inclusive: the candidate
        # is passed over one unit inside and taken at the boundary.
        for name, (_, declared_min, radius) in MIN_RANGE_ROWS.items():
            boundary = 500 + declared_min + radius
            self.assertEqual((_measure(name, boundary - 1)[0], _measure(name, boundary)[0]),
                             (False, True), name)
        print("\nBOUNDARY: 4599/4600 (radius 600) and 4999/5000 (Mortar_Owned) -> "
              "inside skipped, boundary taken")

    def test_a_close_candidate_is_passed_over_not_the_selection(self):
        # The Knight at 1000 is inside the 4600 ring; the selector must skip that
        # candidate and keep looking, not abandon the visit. The Musketeer at 5000
        # stands outside the ring and behind the Knight.
        battle = Battle()
        knight = _new_unit(battle, 1, "Knight", 9000, 17000, wait_ms=FREEZE_MS)
        musketeer = _new_unit(battle, 1, "Musketeer", 9000, 21000, wait_ms=FREEZE_MS)
        mortar = _new_unit(battle, 0, "Mortar", 9000, 16000)
        knight_before, musketeer_before = knight.hp.hit_points, musketeer.hp.hit_points
        references = []
        for _ in range(300):
            battle.step()
            if mortar.target.reference is not None:
                references.append(mortar.target.reference.entity.name)
        self.assertIn("Musketeer", references)
        self.assertEqual(knight.hp.hit_points, knight_before)
        self.assertLess(musketeer.hp.hit_points, musketeer_before)
        print("\nPER-CANDIDATE SKIP: references=%s, Knight damage=0, Musketeer damage=%d"
              % (sorted(set(references)), musketeer_before - musketeer.hp.hit_points))

    def test_a_lone_close_candidate_is_not_attacked(self):
        # With no candidate outside the ring, the visit falls back to the default
        # target (the princess tower); the close Knight is never hit.
        battle = Battle()
        knight = _new_unit(battle, 1, "Knight", 9000, 17000, wait_ms=FREEZE_MS)
        before = knight.hp.hit_points
        mortar = _new_unit(battle, 0, "Mortar", 9000, 16000)
        references = set()
        for _ in range(120):
            battle.step()
            if mortar.target.reference is not None:
                references.add(mortar.target.reference.entity.name)
        self.assertNotIn("Knight", references)
        self.assertIn("PrincessTower", references)
        self.assertEqual(knight.hp.hit_points, before)
        print("\nLONE CLOSE CANDIDATE: references=%s, Knight damage=0" % sorted(references))


class TargetOnlyTroopsTest(unittest.TestCase):
    def test_fisherbarrel_carries_its_target_only_troops_flag(self):
        self.assertIs(CARDS["Fisherbarrel"]["target_only_troops"], True)
        battle = Battle()
        unit = _new_unit(battle, 0, "Fisherbarrel", 9000, 16000)
        self.assertIs(unit.config.target_only_troops, True)
        # The row has 0 range and 0 hitpoints, so only the validator can be measured.
        self.assertEqual(unit.config.range, 0)
        self.assertIsNone(unit.hp)
        print("\nTARGET ONLY TROOPS: Fisherbarrel config=True (range 0, hp None)")

    def test_fisherbarrel_rejects_buildings_and_towers_at_the_validator(self):
        battle = Battle()
        barrel = _new_unit(battle, 0, "Fisherbarrel", 9000, 16000)
        knight = _new_unit(battle, 1, "Knight", 9000, 17000, wait_ms=FREEZE_MS)
        tesla = _new_unit(battle, 1, "Tesla", 9000, 17500, wait_ms=FREEZE_MS)
        princess = next(u for u in battle.units
                        if u.side == 1 and u.kind == "princess" and u.slot == "left")
        self.assertIs(reference_validator_validate(barrel.target, knight.view, MODE_TAKE), True)
        self.assertIs(reference_validator_validate(barrel.target, tesla.view, MODE_TAKE), False)
        self.assertIs(reference_validator_validate(barrel.target, princess.view, MODE_TAKE), False)
        print("TARGET ONLY TROOPS: validator accepts Knight, rejects Tesla and PrincessTower")

    def test_ram_rider_resolves_to_the_ram_body_which_does_not_publish_it(self):
        # RamRider publishes target_only_troops, but its body is the resolved `Ram`
        # row, which publishes target_only_buildings and not this column. The data
        # therefore cannot exercise the flag through RamRider, and its measured
        # behaviour must stay the buildings/towers body it already was.
        self.assertIs(CARDS["RamRider"]["target_only_troops"], True)
        row = CARDS["Ram"]
        self.assertIs(row.get("target_only_troops", False), False)
        self.assertIs(row["target_only_buildings"], True)
        battle = Battle()
        unit = _new_unit(battle, 0, "RamRider", 9000, 16000)
        if unit.entity.attached:
            # riders.py makes the Ram's attached rider (row RamRider, card name
            # RamRider) first; the body under test is the Ram it rides.
            unit = unit.rider_parent
        self.assertEqual(unit.row, "Ram")
        self.assertIs(unit.config.target_only_buildings, True)
        self.assertIs(unit.config.target_only_troops, False)
        print("\nTARGET ONLY TROOPS: RamRider resolves to Ram (target_only_buildings), "
              "column unavailable on the body")


if __name__ == "__main__":
    unittest.main()
