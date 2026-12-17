# Goblinstein's two-body play.
#
# The shipped card data spells the second summon "Goblinstein_doctor", but the
# CHARACTER row it refers to is "goblinstein_doctor" (the same key crforge's own
# table uses). Before the alias, play_card charged and cycled the card, queued
# both children, and the play tick then raised KeyError: 'Goblinstein_doctor'
# in Unit.__init__ because no row matched.
#
# These tests pin the fix: the doctor resolves to the real row, both bodies are
# created on the play tick at their measured formation points, they carry the
# level-11 scaled HP from the shipped rows, the elixir is charged once, and the
# battle survives 200 further ticks.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, SPAWN_ALL, resolve

# A tile centre: play_card places through deploy_mask, which snaps a troop to
# its tile centre (was (9000, 10000); the bodies moved +500 with it).
TILE_X, TILE_Y = 9500, 10500


def play_goblinstein():
    """Play Goblinstein at the fixed centre tile with exactly ten elixir."""
    battle = Battle(decks=(("Goblinstein",) * 8, ("Knight",) * 8), levels=(11, 11))
    battle.sides[0].elixir = 10 * 10000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, "Goblinstein")
    before = {unit.id for unit in battle.units}
    played = battle.play_card(0, "Goblinstein", TILE_X, TILE_Y)
    return battle, before, played


class GoblinsteinTest(unittest.TestCase):
    def test_the_card_data_doctor_name_resolves_to_the_shipped_row(self):
        # The row itself is published; only the card-data spelling was missing.
        self.assertEqual(SPAWN_ALL["Goblinstein"]["children"],
                         [("Goblinstein", 1, 0), ("Goblinstein_doctor", 1, 0)])
        self.assertNotIn("Goblinstein_doctor", CARDS)
        self.assertIn("goblinstein_doctor", CARDS)
        self.assertEqual(resolve("Goblinstein_doctor"), "goblinstein_doctor")
        row = CARDS["goblinstein_doctor"]
        self.assertEqual(row["hitpoints"], 282)
        self.assertEqual(row["hit_speed"], 1800)
        self.assertEqual(row["projectile"], "prj_goblinstein_doctor")

    def test_play_queues_both_children_and_charges_the_elixir_once(self):
        battle, before, played = play_goblinstein()
        self.assertTrue(played)
        self.assertEqual(len(battle.pending_spawns), 2)
        self.assertEqual({unit.id for unit in battle.units}, before)
        # The 5-elixir cost was taken exactly once (50000 in ten-thousandths).
        self.assertEqual(battle.sides[0].spent, 5 * 10000)
        self.assertEqual(battle.sides[0].elixir, 5 * 10000)
        self.assertEqual(battle.sides[0].deploy_counter, 1)

    def test_the_play_tick_creates_parent_and_doctor_with_their_real_rows(self):
        battle, before, played = play_goblinstein()
        self.assertTrue(played)
        battle.step()
        units = [unit for unit in battle.units if unit.id not in before]
        self.assertEqual(tuple(unit.card for unit in units),
                         ("Goblinstein", "Goblinstein_doctor"))
        # The card-data spelling is kept on card; row is the real CHARACTER row.
        self.assertEqual(tuple(unit.row for unit in units),
                         ("Goblinstein", "goblinstein_doctor"))
        self.assertEqual(tuple(unit.level for unit in units), (11, 11))
        self.assertEqual(tuple(unit.hp.maximum for unit in units), (2240, 721))
        self.assertEqual(tuple((unit.entity.state, unit.wait_countdown,
                                unit.deploy_countdown) for unit in units),
                         ((4, 0, 950), (4, 0, 950)))
        self.assertEqual(tuple((unit.entity.x, unit.entity.y) for unit in units),
                         ((9500, 14000), (9500, 7000)))

    def test_two_hundred_ticks_do_not_raise_and_do_not_charge_again(self):
        battle, _, played = play_goblinstein()
        self.assertTrue(played)
        for _ in range(200):
            battle.step()
        self.assertEqual(battle.time_ms, 200 * 50)
        self.assertEqual(battle.sides[0].spent, 5 * 10000)
        self.assertEqual(battle.sides[0].deploy_counter, 1)
        bodies = [unit for unit in battle.units
                  if unit.card in ("Goblinstein", "Goblinstein_doctor")]
        self.assertEqual(len(bodies), 2)
        self.assertTrue(all(unit.hp.alive for unit in bodies))
        self.assertEqual(bodies[1].row, "goblinstein_doctor")


if __name__ == "__main__":
    unittest.main()
