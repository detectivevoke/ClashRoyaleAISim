"""The Golden Knight's Dashing Dash through Battle.activate_ability.

Shipped row [ABILITY.GoldenKnightChain]: ManaCost 1, the chain of up to
DashCount dashes. Real game: 1 elixir, single-use per deployment since
Supercell's final August balance changes (2026-08-04: every ability but Boss
Bandit's is single-use); the row publishes no Cooldown. The command runs through
the shared ability system (abilities.py, champion_abilities.py).
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from crsim.battle import Battle  # noqa: E402
from crsim.match_side import SCALE  # noqa: E402


def _ready_knight(enemy=True):
    battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
    battle._spawn(0, "GoldenKnight", 9000, 16000)
    knight = [u for u in battle.units if u.side == 0 and u.row == "GoldenKnight"][-1]
    victim = None
    if enemy:
        battle._spawn(1, "Knight", 9000, 19000, wait_ms=100000)
        victim = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
    for _ in range(40):  # past the 1000 ms deploy
        battle.step()
    return battle, knight, victim


class GoldenKnightAbilityTest(unittest.TestCase):
    def test_ability_dashes_and_costs_one_elixir(self):
        battle, knight, victim = _ready_knight()
        before = battle.sides[0].elixir
        hp = victim.hp.hit_points
        self.assertTrue(battle.activate_ability(knight.id))
        self.assertEqual(before - battle.sides[0].elixir, 1 * SCALE)
        for _ in range(20):
            battle.step()
        self.assertLess(victim.hp.hit_points, hp)

    def test_ability_is_single_use(self):
        # Re-pinned (was a 13 s cooldown, the pre-August-2026 card): the ability
        # is single-use (Supercell, 2026-08-04) and the row has no Cooldown.
        battle, knight, _ = _ready_knight()
        self.assertTrue(battle.activate_ability(knight.id))
        battle.step()
        self.assertFalse(battle.activate_ability(knight.id))
        self.assertEqual(knight.ability_charges, 0)
        self.assertEqual(knight.ability_cooldown_until_ms, battle.time_ms - 50)
        for _ in range(400):  # well past the old 13 s
            battle.step()
        self.assertFalse(battle.activate_ability(knight.id))

    def test_no_enemy_holds_the_ability_pending(self):
        # Re-pinned (was "refused, nothing spent"): with no enemy in reach the
        # real game takes the elixir and holds the ability pending with a speed
        # boost until an enemy comes within 5.5 tiles (theriagames.com Golden
        # Knight guide; [BUFF.GoldenKnightCharge] while ABILITY_PENDING).
        battle, knight, _ = _ready_knight(enemy=False)
        before = battle.sides[0].elixir
        self.assertTrue(battle.activate_ability(knight.id))
        self.assertEqual(before - battle.sides[0].elixir, 1 * SCALE)
        battle.step()
        self.assertTrue(knight.ability_pending)


if __name__ == "__main__":
    unittest.main()
