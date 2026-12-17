"""Crown accounting for a fallen King and the building flag of every body.

crforge derives a side's crowns from the enemy's towers rather than storing a
per-death tally: `LadderMatch.crowns` (LadderMatch.java:899-918
@ 1f4243c4aec474199ba83edc329b651686c350c6) answers 3 once the other side's
King is dead, else 2 minus the princess towers still listed.  A placed building
also copies its row's IsBuilding into the target view (`CharacterEntity.
targetingConfig`, CharacterEntity.java:2292-2303 at the same commit), so a
Cannon's TargetingConfig.is_building agrees with `entity.building`; only the
crown towers keep `crown_tower_target`.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, UnitDamageQueries
from crsim.combat import DamageApplication, DamageQueries

TOWER_SHOT = 109          # level-11 crown tower shot
FREEZE_MS = 500000


def tower(battle, side, slot):
    kind = "king" if slot == "king" else "princess"
    for unit in battle.units:
        if unit.side == side and unit.kind == kind and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def kill(battle, unit):
    """Take the unit's last hit point through the engine's death path."""
    unit.hp.hit_points = 1
    result = DamageApplication.damage(unit.hp, TOWER_SHOT, 0, 0, 0, DamageQueries())
    if not result.died:
        raise AssertionError("%s survived the killing hit" % unit.card)
    battle.on_death(unit)


def step_to_end(battle, limit=20):
    for _ in range(limit):
        battle.step()
        if battle.game_over:
            return
    raise AssertionError("the match did not end after the King fell")


class KingDeathCrownsTest(unittest.TestCase):
    """A dead King is always three crowns, whatever the Princesses did."""

    def _assert_three_crowns(self, side, princesses):
        battle = Battle()
        for slot in ("left", "right")[:princesses]:
            kill(battle, tower(battle, side, slot))
        self.assertEqual(battle.crowns_lost[side], princesses)
        kill(battle, tower(battle, side, "king"))
        step_to_end(battle)
        self.assertEqual(battle.crowns_lost[side], 3,
                         "%d princess(es) then a King must be three crowns" % princesses)
        self.assertEqual(battle.crowns(1 - side), 3)
        self.assertEqual(battle.crowns(side), 0)
        self.assertEqual(battle.winner, 1 - side)
        self.assertTrue(battle.game_over)

    def test_a_king_death_after_no_princess_awards_three_crowns(self):
        for side in (0, 1):
            with self.subTest(side=side):
                self._assert_three_crowns(side, 0)

    def test_a_king_death_after_one_princess_awards_three_crowns(self):
        for side in (0, 1):
            with self.subTest(side=side):
                self._assert_three_crowns(side, 1)

    def test_a_king_death_after_two_princesses_awards_three_crowns(self):
        for side in (0, 1):
            with self.subTest(side=side):
                self._assert_three_crowns(side, 2)

    def test_crowns_and_winner_agree_on_a_real_king_kill(self):
        # The engine's own path: a Knight takes the 1-HP level-11 King.
        battle = Battle()
        king = tower(battle, 1, "king")
        king.hp.hit_points = 1
        battle._spawn(0, "Knight", 9000, 27400, deploy_ms=0)
        step_to_end(battle, limit=200)
        self.assertTrue(king.dead)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.crowns_lost, [0, 3])
        self.assertEqual((battle.crowns(0), battle.crowns(1)), (3, 0))
        self.assertEqual(battle.winner, 0)

    def test_a_princess_death_adds_exactly_one_crown(self):
        battle = Battle()
        kill(battle, tower(battle, 1, "left"))
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertEqual(battle.crowns(0), 1)
        kill(battle, tower(battle, 1, "right"))
        self.assertEqual(battle.crowns_lost, [0, 2])
        self.assertEqual(battle.crowns(0), 2)
        self.assertFalse(battle.game_over)

    def test_a_same_tick_princess_and_king_kill_does_not_double_count(self):
        # One area effect kills both Princesses and the King in a single pass:
        # the princesses are counted first, then the King's three replace them.
        battle = Battle()
        for slot in ("left", "right", "king"):
            tower(battle, 1, slot).hp.hit_points = 1
        battle.deal_area_damage(battle.find_king(0), 9000, 15000, 30000,
                                1000, 1000, battle._new_id())
        self.assertEqual(battle.crowns_lost, [0, 3])
        step_to_end(battle)
        self.assertEqual(battle.crowns(0), 3)
        self.assertEqual(battle.winner, 0)

    def test_a_king_death_before_a_princess_in_the_same_tick_stays_three(self):
        battle = Battle()
        kill(battle, tower(battle, 1, "king"))
        self.assertEqual(battle.crowns_lost, [0, 3])
        kill(battle, tower(battle, 1, "left"))
        self.assertEqual(battle.crowns_lost, [0, 3],
                         "a later Princess death must not push 3 crowns to 4")


class BuildingFlagTest(unittest.TestCase):
    """The target view's building flag follows the entity's."""

    @staticmethod
    def _battle_with_units():
        battle = Battle()
        battle._spawn(0, "Cannon", 7500, 16000, wait_ms=FREEZE_MS)
        battle._spawn(0, "Knight", 9000, 16000, wait_ms=FREEZE_MS)
        cannon = [u for u in battle.units if u.side == 0 and u.card == "Cannon"][-1]
        knight = [u for u in battle.units if u.side == 0 and u.card == "Knight"][-1]
        return battle, cannon, knight

    def test_a_placed_cannon_is_a_building_in_its_config_but_not_a_crown_tower(self):
        battle, cannon, knight = self._battle_with_units()
        self.assertTrue(cannon.entity.building)
        self.assertTrue(cannon.config.is_building)
        self.assertTrue(cannon.view.building())
        self.assertFalse(cannon.view.crown_tower_target)
        self.assertFalse(cannon.entity.crown_tower)
        self.assertFalse(UnitDamageQueries(cannon, None, 0).crown_tower_target())
        self.assertFalse(knight.entity.building)
        self.assertFalse(knight.config.is_building)

    def test_every_units_config_agrees_with_its_entity_building_flag(self):
        battle, cannon, knight = self._battle_with_units()
        for unit in battle.units:
            self.assertEqual(unit.config.is_building, unit.entity.building, unit.card)
            self.assertEqual(unit.view.building(), unit.entity.building, unit.card)
            self.assertEqual(unit.view.crown_tower_target, unit.entity.crown_tower, unit.card)

    def test_the_crown_towers_are_unchanged(self):
        battle, cannon, knight = self._battle_with_units()
        princess = tower(battle, 0, "left")
        king = battle.find_king(0)
        for unit in (princess, king):
            self.assertTrue(unit.entity.building, unit.card)
            self.assertTrue(unit.config.is_building, unit.card)
            self.assertTrue(unit.view.building(), unit.card)
            self.assertTrue(unit.view.crown_tower_target, unit.card)
            self.assertTrue(UnitDamageQueries(unit, None, 0).crown_tower_target())
        self.assertFalse(princess.config.is_summoner_tower)
        self.assertTrue(king.config.is_summoner_tower)


if __name__ == "__main__":
    unittest.main()
