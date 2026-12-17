"""Evolved Minion Horde: a minion's first hit-point loss gives it the 3000 ms ghost buff (no
damage, invisible to characters, -33% speed and hit speed), once. Rows:
data/tables/csv_logic__characters__minion_horde_ev1.toml; crforge MinionHordeEvolutionTest."""

import unittest
from unittest import mock

from evo_test_support import evo_battle, MID_X, spawn

from crsim.evolution import registered
from crsim.evolutions import minion_horde as evo


def _record_losses():
    """Records each loss the battle hands to the module's on_damage_taken (the battle
    calls the registered hook itself, the development notes)."""
    hooks = registered(evo.CARD).hooks
    original = hooks["on_damage_taken"]

    def on_damage_taken(battle, unit, amount):
        unit.minion_horde_evo_losses.append((battle.time_ms, amount))
        return original(battle, unit, amount)

    return mock.patch.dict(hooks, {"on_damage_taken": on_damage_taken})


class MinionHordeEvoRulesTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((evo.CYCLES, evo.EVOLVED_ROW, evo.GHOST_TIME_MS), (1, "MinionHorde_EV1", 3000))

    def test_first_loss_only(self):
        battle = evo_battle()
        minion = spawn(battle, 0, "Minion", MID_X, 13000, level=11)
        battle.evolution.adopt(minion, evo.CARD)
        battle.time_ms = 1000
        evo.on_damage_taken(battle, minion, 50)
        self.assertTrue(evo.is_ghost(battle, minion))
        self.assertAlmostEqual(minion.status_multiplier(), 0.67)
        self.assertAlmostEqual(minion.attack_multiplier(), 0.67)
        battle.time_ms = 3999
        self.assertTrue(evo.damage_forbidden(battle, minion))
        battle.time_ms = 4000
        self.assertFalse(evo.is_ghost(battle, minion))
        self.assertEqual(minion.status_multiplier(), 1.0)
        evo.on_damage_taken(battle, minion, 50)
        self.assertFalse(evo.is_ghost(battle, minion))

    def test_invisible_to_characters_while_ghost(self):
        battle = evo_battle()
        minion = spawn(battle, 0, "Minion", MID_X, 13000, level=11)
        archer = spawn(battle, 1, "Archer", MID_X, 17000, level=11)
        battle.evolution.adopt(minion, evo.CARD)
        asker = archer.entity
        self.assertTrue(minion.view.accepts_attacker(asker, False))
        evo.on_damage_taken(battle, minion, 10)
        self.assertFalse(minion.view.accepts_attacker(asker, False))
        self.assertTrue(minion.view.accepts_attacker(None, False))


class MinionHordeEvoBattleTest(unittest.TestCase):
    def test_archer_hits_then_nothing_lands_for_3000_ms(self):
        with _record_losses():
            battle = evo_battle()
            minion = spawn(battle, 0, "Minion", MID_X, 14000, level=11)
            battle.evolution.adopt(minion, evo.CARD)
            minion.minion_horde_evo_losses = []
            spawn(battle, 1, "Archer", MID_X, 19000, level=11)
            for _ in range(600):
                if minion.dead or len(minion.minion_horde_evo_losses) >= 2:
                    break
                battle.step()
        losses = minion.minion_horde_evo_losses
        self.assertGreaterEqual(len(losses), 2, losses)
        first = losses[0][0]
        self.assertEqual(minion.minion_horde_evo["ghost_until_ms"], first + 3000)
        self.assertGreaterEqual(losses[1][0], first + 3000)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
