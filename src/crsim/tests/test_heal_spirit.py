# Heal Spirit (card id 28000016, client card key "Heal"): real game, a Rare
# 1-elixir troop that jumps on its target; the landing deals small area damage to
# enemies and heals friendly troops in an area.
#
# Real numbers (level 11): 215 HP, 110 area damage (radius 1.5), heal 400 in 4
# pulses over 1 s, radius 2.5 (src/crsim/data/real_game/real_game_stats.json:
# wiki Cards table "Special Damage 400 (Healing)", card page "4 pulses every 1
# second", "Time Between Pulses 0.25 sec", heal "Radius 2.5").
# Rows: 16.635.8 csv_logic__characters__healspirit.toml (CHARACTER HealSpirit,
# PROJECTILE HealSpiritProjectile SpawnAreaEffectObject HealSpirit, AEO
# HealSpirit radius 2500 HitSpeed 0 BuffTime 1000, BUFF HealSpiritBuff
# HealPerSecond 157 HitFrequency 250 -> 401/s at level 11 -> 100 a pulse).
#
# Before 2026-12-01 the card key "Heal" (and id 28000016) played the retired
# 2016-2020 Heal spell (a 4-tile heal zone, no body) and the HealSpirit troop's
# jump healed nothing.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.bridge import card_name
from crsim.card_data_all import SPELL_CARDS
from crsim.deploy_mask import card_rules

TICK_MS = 50
SPELLINGS = ("Heal", "Heal Spirit", "heal-spirit", "HealSpirit", "healspirit")


def _battle(card):
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    battle.sides[0].elixir = 100000
    return battle


def _new(battle, before):
    return [u for u in battle.units if u.id not in before]


class HealSpiritCardTest(unittest.TestCase):

    def test_every_spelling_plays_one_heal_spirit(self):
        spellings = SPELLINGS + (card_name(28000016),)
        for card in spellings:
            with self.subTest(card=card):
                battle = _battle(card)
                before = {u.id for u in battle.units}
                elixir = battle.sides[0].whole_elixir()
                self.assertTrue(battle.play_card(0, card, 9000, 12000))
                battle.step()
                bodies = _new(battle, before)
                self.assertEqual([u.row for u in bodies], ["HealSpirit"])
                self.assertEqual(bodies[0].hp.maximum, 215)
                self.assertTrue(bodies[0].kamikaze)
                self.assertEqual(elixir - battle.sides[0].whole_elixir(), 1)

    def test_heal_is_no_spell_card(self):
        self.assertNotIn("Heal", SPELL_CARDS)
        rules = card_rules("Heal")
        self.assertFalse(rules.spell)
        self.assertFalse(rules.enemy_ok)
        self.assertEqual(rules.unit_name, "HealSpirit")

    def test_heal_lands_on_its_own_side(self):
        # A troop card asked for the enemy side is moved to the nearest legal
        # tile of its own (crforge CardPlacement); the retired spell landed there.
        battle = _battle("Heal")
        before = {u.id for u in battle.units}
        self.assertTrue(battle.play_card(0, "Heal", 9000, 25000))
        battle.step()
        spirit = _new(battle, before)[0]
        self.assertLess(spirit.entity.y, 15500)


class HealSpiritJumpTest(unittest.TestCase):

    def _jump(self):
        """A Heal Spirit jumps on a stationary enemy Golem; two hurt friendly
        Golems wait beside it, one inside the 2.5-tile area and one outside."""
        battle = _battle("HealSpirit")
        battle._spawn(1, "Golem", 9000, 14000, deploy_ms=60000)
        enemy =[u for u in battle.units if u.side == 1 and u.row == "Golem"][0]
        battle._spawn(0, "Golem", 9000, 13600, deploy_ms=60000)
        battle._spawn(0, "Golem", 13000, 14000, deploy_ms=60000)
        friends = [u for u in battle.units if u.side == 0 and u.row == "Golem"]
        near = min(friends, key=lambda u: abs(u.entity.x - 9000))
        far = max(friends, key=lambda u: abs(u.entity.x - 9000))
        for friend in friends:
            friend.hp.hit_points = 500
        self.assertTrue(battle.play_card(0, "Heal", 9000, 12000))
        return battle, enemy, near, far

    def test_heals_friendly_troops_400_in_four_pulses(self):
        battle, _, near, far = self._jump()
        pulses = []
        last = near.hp.hit_points
        for _ in range(4000 // TICK_MS):
            battle.step()
            if near.hp.hit_points > last:
                pulses.append((battle.time_ms, near.hp.hit_points - last))
            last = near.hp.hit_points
        self.assertEqual([amount for _, amount in pulses], [100, 100, 100, 100])
        self.assertEqual([t - pulses[0][0] for t, _ in pulses], [0, 250, 500, 750])
        self.assertEqual(near.hp.hit_points, 900)
        # Outside the 2.5-tile area: no heal.
        self.assertEqual(far.hp.hit_points, 500)

    def test_landing_damages_enemies(self):
        battle, enemy, _, _ = self._jump()
        start = enemy.hp.hit_points
        for _ in range(4000 // TICK_MS):
            battle.step()
        self.assertEqual(start - enemy.hp.hit_points, 110)

    def test_heal_area_heals_no_enemy(self):
        battle, enemy, _, _ = self._jump()
        enemy.hp.hit_points = 500
        for _ in range(4000 // TICK_MS):
            battle.step()
        self.assertEqual(enemy.hp.hit_points, 500 - 110)


if __name__ == "__main__":
    unittest.main()
