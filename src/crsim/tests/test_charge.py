# Charge (Prince family) measured on the shipped rows and against crforge's
# charge bookkeeping:
#   core/src/main/java/org/crforge/core/pathfinding/move/ChargeBookkeeping.java
#   core/src/main/java/org/crforge/core/pathfinding/move/SpeedBudget.java
#   core/src/main/java/org/crforge/core/battle/unit/GridStateSetter.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
#
# A charge is walked, not triggered by a range check: progress grows by
# step * 1000 / ChargeRange while the unit is in the moving state, completes at
# 10000, doubles the walk speed through ChargeSpeedMultiplier and turns the next
# attack into the row's DamageSpecial. A stun's zero-speed step resets it, and a
# lost reference clears the strike-now byte.
#
# Measured 2026-11-30 at battle level 11 (50 ms ticks, 1000 arena units/tile).

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS
from crsim.entity import has_flag

TICK_MS = 50
LEVEL = 11

# The four playable charge rows. The card "RamRider" resolves to the row "Ram".
# Re-pinned 2026-12 (real game > crforge): the shipped 16.635.8 rows
# (src/crsim/data/tables) publish Prince ChargeRange 250 / DamageSpecial 306,
# Dark Prince 300 / 208, Battle Ram 300 / 224 and Ram 250 / 212 (Common
# bases); the 2023 dump had 300/490, 350/310, 300/270, 300/440.
ROWS = {
    # damage_special re-pinned to the shipped tables' level-one values
    # (2023 client JSON 490/310/270/440 -> 306/208/224/212); they level to the
    # real game's 783/532/573/542 at level 11 (test_troop_mech_b).
    # charge_range re-pinned to the shipped tables (troop-mech-c): prince.toml
    # 250, dark_prince.toml 300, ram_rider.toml [Ram] 250 = wiki Charge Range
    # 2.5 / 3 / 2.5 tiles (the 2023 rows held 300 / 350 / 300).
    "Prince": (250, 200, 306),
    "DarkPrince": (300, 200, 208),
    "BattleRam": (300, 200, 224),
    "RamRider": (250, 200, 212),
}
ROW_OF_CARD = {"RamRider": "Ram"}


def spawned(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, deploy_ms=0, **kwargs)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def left_princess(battle):
    return next(u for u in battle.units if u.side == 1 and u.slot == "left")


def scaled_row_damage(unit, row, key):
    return _stat(CARDS[row][key], LEVEL, _rarity(unit.row), 1)


class ChargeRowWiringTest(unittest.TestCase):
    """The columns reach the two configs on the first movement visit."""

    def test_published_columns(self):
        for card, (range_, multiplier, special) in ROWS.items():
            row = ROW_OF_CARD.get(card, card)
            self.assertEqual((CARDS[row]["charge_range"],
                              CARDS[row]["charge_speed_multiplier"],
                              CARDS[row]["damage_special"]),
                             (range_, multiplier, special), card)

    def test_first_visit_wires_range_speed_and_zero_progress(self):
        for card, (range_, multiplier, _) in ROWS.items():
            row = ROW_OF_CARD.get(card, card)
            battle = Battle(decks=((row,) * 8, ("Knight",) * 8))
            unit = spawned(battle, 0, row, 3500, 12000)
            # The battle builds the configs without the row's charge columns.
            self.assertEqual(unit.movement_config.charge_range, 0, card)
            battle.step()
            self.assertEqual(unit.movement_config.charge_range, range_, card)
            self.assertEqual(unit.speed_config.charge_speed_multiplier, multiplier, card)
            # One 60-unit moving step adds 60 * 1000 / ChargeRange.
            self.assertEqual(unit.movement.charge_progress, 60000 // range_, card)

    def test_a_row_without_a_charge_keeps_no_charge(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        unit = spawned(battle, 0, "Knight", 3500, 12000)
        for _ in range(5):
            battle.step()
        self.assertEqual(unit.movement.charge_progress, -1)
        self.assertEqual(unit.speed_config.charge_speed_multiplier, 100)


class PrinceChargeTest(unittest.TestCase):
    """The measured walk: 42 steps of 60 to complete 2500 units, then 120 a step."""

    def battle(self):
        battle = Battle(decks=(("Prince",) * 8, ("Knight",) * 8))
        prince = spawned(battle, 0, "Prince", 3500, 10000)
        tower = left_princess(battle)
        return battle, prince, tower

    def test_charge_completion_speed_strike_and_charged_hit(self):
        battle, prince, tower = self.battle()
        start = (prince.entity.x, prince.entity.y)
        complete_tick = None
        charged_tick = None
        drop = 0
        previous = tower.hp.hit_points
        for tick in range(1, 160):
            battle.step()
            drop = previous - tower.hp.hit_points
            previous = tower.hp.hit_points
            if complete_tick is None and prince.movement.charge_progress >= 10000:
                complete_tick = tick
                complete_position = (prince.entity.x, prince.entity.y)
                self.assertTrue(has_flag(prince.entity, "CHARGING"))
                self.assertFalse(prince.target.charge_strike)
            elif complete_tick is not None and prince.target.charge_strike:
                self.assertEqual(prince.movement_queries.speed_budget(), 120)
            if drop > 5:
                charged_tick = tick
                break
        # Re-pinned with the shipped ChargeRange 250 (was 50 / 129; troop-mech-c).
        self.assertEqual(complete_tick, 42)
        self.assertEqual(charged_tick, 125)
        # 42 moving steps of 60 complete the 10 * 250 unit charge (was 50 steps
        # of the 2023 10 * 300; troop-mech-c).
        walked = ((complete_position[0] - start[0]) ** 2
                  + (complete_position[1] - start[1]) ** 2) ** 0.5
        self.assertGreater(walked, 2400)
        self.assertLess(walked, 2600)
        # The charged hit is DamageSpecial scaled like the ordinary damage.
        charged = scaled_row_damage(prince, "Prince", "damage_special")
        self.assertEqual(drop, charged)
        self.assertEqual(prince.damage, 391)
        self.assertGreater(drop, prince.damage)
        # The hit spends the charge.
        self.assertEqual(prince.movement.charge_progress, 0)
        self.assertFalse(prince.target.charge_strike)

    def test_a_stun_resets_a_charge(self):
        battle, prince, _ = self.battle()
        for _ in range(10):
            battle.step()
        # 10 steps of 60 * 1000 / 250 (was / 300 = 2000; troop-mech-c).
        self.assertEqual(prince.movement.charge_progress, 2400)
        prince.stun_until_ms = battle.time_ms + 1000
        battle.step()
        self.assertEqual(prince.movement.charge_progress, 0)
        self.assertFalse(has_flag(prince.entity, "CHARGING"))

    def test_a_dead_reference_clears_the_strike(self):
        battle, prince, tower = self.battle()
        while prince.movement.charge_progress < 10000:
            battle.step()
        battle.step()
        self.assertTrue(prince.target.charge_strike)
        battle.on_death(tower)
        battle.step()
        self.assertFalse(prince.target.charge_strike)
        # The cancellation zeroes the charge; the same tick's walk starts it again
        # from the bottom, so it is far from complete rather than still full.
        self.assertLess(prince.movement.charge_progress, 1000)


class OtherChargeRowsTest(unittest.TestCase):
    """DarkPrince's area hit, BattleRam's kamikaze hit, and the Ram row."""

    def test_dark_prince_pays_its_special_damage_in_an_area(self):
        battle = Battle(decks=(("DarkPrince",) * 8, ("Knight",) * 8))
        unit = spawned(battle, 0, "DarkPrince", 3500, 10000)
        tower = left_princess(battle)
        previous = tower.hp.hit_points
        while unit.movement.charge_progress < 10000:
            battle.step()
        drop = 0
        for _ in range(120):
            battle.step()
            drop = previous - tower.hp.hit_points
            previous = tower.hp.hit_points
            if drop > 5:
                break
        self.assertEqual(drop, scaled_row_damage(unit, "DarkPrince", "damage_special"))
        self.assertEqual(CARDS["DarkPrince"]["area_damage_radius"], 1100)

    def test_battle_ram_dies_on_its_charged_kamikaze_hit(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        unit = spawned(battle, 0, "BattleRam", 3500, 11000)
        tower = left_princess(battle)
        previous = tower.hp.hit_points
        charged = scaled_row_damage(unit, "BattleRam", "damage_special")
        for _ in range(200):
            battle.step()
            drop = previous - tower.hp.hit_points
            previous = tower.hp.hit_points
            if drop > 5:
                break
        self.assertTrue(unit.dead)
        self.assertEqual(drop, charged)

    def test_the_ram_card_row_charges(self):
        # The playable card "RamRider" resolves to the character row "Ram" (the row
        # named RamRider is its rider spawner). battle.Unit reads CARDS[card] first,
        # so spawning the card spelling picks the spawner row; the row itself is the
        # charge unit this engine moves.
        battle = Battle(decks=(("Ram",) * 8, ("Knight",) * 8))
        unit = spawned(battle, 0, "Ram", 3500, 10000)
        battle.step()
        self.assertEqual(unit.row, "Ram")
        # Shipped ram_rider.toml [Ram] ChargeRange 250 (was 300; troop-mech-c).
        self.assertEqual(unit.movement_config.charge_range, 250)
        self.assertEqual(unit.speed_config.charge_speed_multiplier, 200)
        self.assertEqual(unit.movement.charge_progress, 240)


if __name__ == "__main__":
    unittest.main()
