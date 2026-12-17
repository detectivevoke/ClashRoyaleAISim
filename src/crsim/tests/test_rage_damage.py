"""Rage deals its one-shot damage to enemies on cast (SpawnAreaEffectObject).

Real game: Rage damages enemy troops and towers where it lands (Supercell
June 2026 balance notes: crown tower damage 54 -> 45). Game data: the Rage
area effect's SpawnAreaEffectObject is RageDamage, a 1 ms OnlyEnemies area
with its own damage; the Lumberjack's BarbarianRage spawns
BarbarianRageDamage the same way.

The level-11 numbers are the current real game's: 179 to a troop (wiki Cards
table: 179 at level 11, 286 at level 16) and 45 to a crown tower (Supercell
"June Balance Changes 2026": "Rage: 54 -> 45", a 30% -> 25% share). The shipped
RageDamage row (120 base, -70) predates the 2025 changes and gave 192 / 58.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402

FREEZE_MS = 600000


class RageDamageTest(unittest.TestCase):
    def test_rage_hits_enemies_once_and_spares_its_own_side(self):
        battle = Battle(decks=(("Knight",) * 8, ("Rage",) + ("Knight",) * 7))
        battle._spawn(1, "Knight", 9000, 14000, wait_ms=FREEZE_MS)
        battle._spawn(0, "Knight", 9500, 14000, wait_ms=FREEZE_MS)
        own = [u for u in battle.units if u.card == "Knight" and u.side == 1][-1]
        foe = [u for u in battle.units if u.card == "Knight" and u.side == 0][-1]
        full = own.hp.hit_points
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Rage")
        self.assertTrue(battle.play_card(1, "Rage", 9000, 14000))
        # Rage acts after its RageBottle's 500 ms deploy (10 ticks).
        for _ in range(15):
            battle.step()
        hit = full - foe.hp.hit_points
        self.assertGreater(hit, 0)
        self.assertEqual(own.hp.hit_points, full)
        for _ in range(100):
            battle.step()
        # One shot only, not a damage over time.
        self.assertEqual(full - foe.hp.hit_points, hit)


    def test_level_11_hit_is_the_current_real_number(self):
        battle = Battle(decks=(("Golem",) * 8, ("Rage",) + ("Knight",) * 7))
        battle._spawn(0, "Golem", 9000, 14000, wait_ms=FREEZE_MS)
        foe = [u for u in battle.units if u.card == "Golem" and u.side == 0][-1]
        full = foe.hp.hit_points
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Rage")
        self.assertTrue(battle.play_card(1, "Rage", 9000, 14000))
        # Rage acts after its RageBottle's 500 ms deploy (10 ticks).
        for _ in range(15):
            battle.step()
        self.assertEqual(full - foe.hp.hit_points, 179)

    def test_level_11_crown_tower_hit_is_45(self):
        battle = Battle(decks=(("Knight",) * 8, ("Rage",) + ("Knight",) * 7))
        tower = [u for u in battle.units if u.side == 0 and u.kind == "princess"
                 and u.entity.x == 3500][0]
        full = tower.hp.hit_points
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Rage")
        self.assertTrue(battle.play_card(1, "Rage", 3500, 6500))
        # Rage acts after its RageBottle's 500 ms deploy (10 ticks).
        for _ in range(15):
            battle.step()
        self.assertEqual(full - tower.hp.hit_points, 45)


if __name__ == "__main__":
    unittest.main()
