# Audit: the spell status effects the engine had no model for: Poison, Tornado,
# Earthquake, Rage and Freeze.
#
# Method: inject the spell into Battle.pending_spells, spawn the victim with
# wait_ms=200000 so it cannot walk out of the zone, and step 50 ms ticks until
# the measured moment. The numbers below are the rows' own (16.635.8) and the
# level-11 scaling the battle already uses for spell damage.
#
#   spell       row life  buff_time  tick      measured effect
#   ----------  --------  ---------  --------  ---------------------------------
#   Freeze      4000      4000       72 dmg    stun until cast+4000, 184 damage
#   Poison      8000      1000      57 dps    8 x 145 = 1160 to a Knight, 0.85
#   Tornado     1050      500       106 dps   2 x 135 = 270, pull to the centre
#   Earthquake  3000      1000      39 dps    3 x 99 = 297 troop, 3 x 346 = 1038
#                                             building (350% share), 0.50 speed
#   Rage        6000      2000      none      own troops 1.35, enemies 1.00
#   Zap         1         500       75 dmg    stun until cast+500
#
# The row's damage columns are base values and _stat scales them by the card's
# level/rarity: Poison's 57 dps becomes 145 at level 11, Earthquake's 39 becomes
# 99, Tornado's 106 becomes 271 per second (135 per 500 ms tick). Every assertion
# below is the measured current behaviour.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import SPELLS

# A point in side 0's half that is out of range of both princess towers and out
# of the river, so a planted victim is only ever touched by the spell.
NEUTRAL = (9000, 14500)


def _advance(battle, until_ms):
    """Steps until the battle clock has processed ``until_ms``."""
    while battle.time_ms < until_ms:
        battle.step()


def _cast(battle, side, card, x, y):
    battle.pending_spells.append((battle.time_ms, side, card, x, y))


class SpellRowTest(unittest.TestCase):
    def test_area_spell_rows_carry_the_buff_payload(self):
        # A spell row's damage outside a zone is on buff_data: Poison and
        # Earthquake have top-level damage 0, and Poison's -70 crown share only
        # exists on the buff.
        # Re-pinned 2026-12: spell rows read the shipped AEO/BUFF tables (real game > crforge).
        # Freeze 3.5 s / 58 (VH 2026-09-08), Rage 4.5 s, 1000 ms buff, RageDamage 70.
        rows = {
            "Freeze": (3500, 3000, 58, "Freeze", 3500, 0, False),
            "Poison": (8000, 3500, 0, "Poison", 1000, 250, False),
            "Tornado": (1050, 5500, 0, "Tornado", 500, 50, False),
            "Earthquake": (3000, 3500, 0, "Earthquake", 1000, 100, False),
            # Rage's own row carries no damage since data-shipped (2026-12-01): its
            # 179 is the spawned RageDamage row (70), landed once by
            # battle._area_object_damage; the copy on Rage dealt it twice.
            "Rage": (4500, 3000, 0, "Rage", 1000, 300, True),
        }
        for card, (life, radius, damage, buff, buff_time, hit_speed, only_own) in rows.items():
            row = SPELLS[card]
            self.assertEqual(row["life_duration"], life, card)
            self.assertEqual(row["radius"], radius, card)
            self.assertEqual(row["damage"], damage, card)
            self.assertEqual(row["buff"], buff, card)
            self.assertEqual(row["buff_time"], buff_time, card)
            self.assertEqual(row["hit_speed"], hit_speed, card)
            self.assertEqual(row["only_own_troops"], only_own, card)
            self.assertIsInstance(row["buff_data"], dict, card)

        freeze = SPELLS["Freeze"]["buff_data"]
        self.assertEqual(freeze["speed_multiplier"], -100)
        self.assertEqual(freeze["hit_speed_multiplier"], -100)
        self.assertEqual(freeze["spawn_speed_multiplier"], -100)

        poison = SPELLS["Poison"]["buff_data"]
        self.assertEqual(poison["damage_per_second"], 36)  # shipped BUFF.Poison (2023: 57)
        self.assertEqual(poison["hit_frequency"], 1000)
        self.assertEqual(poison["speed_multiplier"], -15)
        self.assertEqual(poison["crown_tower_damage_percent"], -78)
        self.assertTrue(poison["enable_stacking"])

        tornado = SPELLS["Tornado"]["buff_data"]
        self.assertEqual(tornado["damage_per_second"], 60)  # shipped BUFF.Tornado (2023: 106 / 500 / -83)
        self.assertEqual(tornado["hit_frequency"], 550)
        self.assertEqual(tornado["crown_tower_damage_percent"], -70)
        self.assertEqual(tornado["attract_percentage"], 360)
        self.assertEqual(tornado["push_speed_factor"], 100)
        self.assertTrue(tornado["controlled_by_parent"])

        quake = SPELLS["Earthquake"]["buff_data"]
        self.assertEqual(quake["damage_per_second"], 32)  # shipped BUFF.Earthquake (2023: 39 / -35)
        self.assertEqual(quake["hit_frequency"], 1000)
        self.assertEqual(quake["building_damage_percent"], 350)
        self.assertEqual(quake["crown_tower_damage_percent"], -40)
        self.assertEqual(quake["speed_multiplier"], -50)
        self.assertFalse(SPELLS["Earthquake"]["hits_air"])

        rage = SPELLS["Rage"]["buff_data"]
        # Live Rage is +30% (shipped BUFF.Rage 130; the 2023 row said 135).
        self.assertEqual(rage["speed_multiplier"], 130)
        self.assertEqual(rage["hit_speed_multiplier"], 130)
        self.assertEqual(rage["spawn_speed_multiplier"], 130)
        self.assertFalse(rage["enable_stacking"])

        self.assertEqual(SPELLS["Zap"]["buff_time"], 500)


class PoisonTest(unittest.TestCase):
    def test_eight_ticks_over_eight_seconds(self):
        battle = Battle()
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        knight = [u for u in battle.units if u.card == "Knight"][-1]
        start = knight.hp.hit_points
        self.assertEqual(start, 1766)
        _cast(battle, 0, "Poison", *NEUTRAL)

        # Level-11 Poison: shipped 36 dps scaled to 92 (was the 2023 57 -> 145),
        # one tick per 1000 ms, eight ticks over the 8000 ms life.
        losses = []
        previous = start
        for tick in range(8):
            _advance(battle, 1050 + 1000 * tick)
            losses.append(previous - knight.hp.hit_points)
            previous = knight.hp.hit_points
        self.assertEqual(losses, [92] * 8)
        self.assertEqual(start - knight.hp.hit_points, 736)
        self.assertEqual(knight.hp.hit_points, 1030)

        _advance(battle, 8100)
        self.assertEqual(len(battle.zones), 0)

    def test_slow_is_85_percent(self):
        battle = Battle()
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        knight = [u for u in battle.units if u.card == "Knight"][-1]
        _cast(battle, 0, "Poison", *NEUTRAL)
        _advance(battle, 1050)

        self.assertAlmostEqual(knight.status_multiplier(), 0.85)
        self.assertEqual(knight.slow_until_ms, 2000)
        # Knight's 60-unit budget becomes 51 while the 15% slow is live.
        self.assertEqual(knight.movement_queries.speed_budget(), 51)
        # An ally standing in its own zone would be untouched; without the
        # zone the budget is the plain row speed.
        _advance(battle, 9000)
        self.assertEqual(knight.status_multiplier(), 1.0)
        self.assertEqual(knight.movement_queries.speed_budget(), 60)


class EarthquakeTest(unittest.TestCase):
    def test_building_takes_350_percent_and_slow_is_half(self):
        battle = Battle()
        battle._spawn(1, "InfernoTower", 9000, 14500, wait_ms=200000)
        battle._spawn(1, "Knight", 10400, 14500, wait_ms=200000)
        tower = [u for u in battle.units if u.card == "InfernoTower"][-1]
        knight = [u for u in battle.units if u.card == "Knight"][-1]
        tower_start = tower.hp.hit_points
        knight_start = knight.hp.hit_points
        self.assertEqual(tower_start, 1748)
        self.assertEqual(knight_start, 1766)
        _cast(battle, 0, "Earthquake", 9700, 14500)
        _advance(battle, 3050)

        # Three ticks at the shipped 32 dps scaled to 81 (was the 2023 39 -> 99).
        # A building takes the 350% share: 81 * 350 // 100 = 283 per tick,
        # 283 * 3 = 849. The troop takes the plain 81 * 3 = 243.
        self.assertEqual(tower_start - tower.hp.hit_points, 849)
        self.assertEqual(knight_start - knight.hp.hit_points, 243)
        self.assertAlmostEqual(knight.status_multiplier(), 0.5)
        self.assertEqual(knight.movement_queries.speed_budget(), 30)


class RageTest(unittest.TestCase):
    def test_rage_played_from_hand_reaches_the_zone(self):
        # Rage's summon alias is its dropped bottle (RageBottle), so a spell
        # must go into pending_spells under its card row or the cast is a no-op.
        battle = Battle(decks=(("Rage",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Rage")
        self.assertTrue(battle.play_card(0, "Rage", *NEUTRAL))
        # The zone is made when the RageBottle's 500 ms deploy is over.
        for _ in range(11):
            battle.step()
        self.assertEqual([zone.card for zone in battle.zones], ["Rage"])

    def test_buffs_own_troops_and_not_enemies(self):
        battle = Battle()
        battle._spawn(0, "Knight", 9000, 14500, wait_ms=200000)
        battle._spawn(1, "Knight", 9800, 14500, wait_ms=200000)
        own = [u for u in battle.units if u.card == "Knight" and u.side == 0][-1]
        enemy = [u for u in battle.units if u.card == "Knight" and u.side == 1][-1]
        _cast(battle, 0, "Rage", 9000, 14500)
        _advance(battle, 150)

        # Rage's live 130 speed multiplier (shipped BUFF.Rage; the 2023 row
        # said 135) is 130% of normal: 60 -> 78. The enemy inside the same
        # circle stays at 60 and is never stunned by the buff_time.
        self.assertAlmostEqual(own.status_multiplier(), 1.3)
        self.assertEqual(own.movement_queries.speed_budget(), 78)
        self.assertEqual(own.stun_until_ms, 0)
        self.assertEqual(enemy.status_multiplier(), 1.0)
        self.assertEqual(enemy.movement_queries.speed_budget(), 60)
        self.assertEqual(enemy.stun_until_ms, 0)

    def test_raged_knight_walks_further_in_two_seconds(self):
        def endpoint(rage):
            battle = Battle()
            battle._spawn(0, "Knight", 9000, 20000)
            if rage:
                _cast(battle, 0, "Rage", 9000, 20000)
            knight = [u for u in battle.units if u.card == "Knight"
                      and u.side == 0][-1]
            _advance(battle, 2000)
            return (knight.entity.x, knight.entity.y)

        # Same seed, same spawn, same 2000 ms: only the Rage zone differs.
        # Distances from (9000, 20000): normal 1182.97, raged with the live
        # 130% Rage (was 1.35x / (10297, 20934) on the 2023 row).
        self.assertEqual(endpoint(False), (9977, 20667))
        self.assertEqual(endpoint(True), (10248, 20894))


class FreezeTest(unittest.TestCase):
    def test_stuns_for_three_and_a_half_seconds(self):
        battle = Battle()
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        knight = [u for u in battle.units if u.card == "Knight"][-1]
        start = knight.hp.hit_points
        self.assertEqual(start, 1766)
        _cast(battle, 0, "Freeze", *NEUTRAL)
        battle.step()

        # Freeze's cast damage is the shipped 58 scaled to 148 and its buff_time
        # is the live 3500 ms freeze (Supercell 2026-09-08; the 2023 row was
        # 72 -> 184 for 4000 ms), applied as the stun the movement pass honours.
        self.assertEqual(battle.time_ms, 50)
        self.assertEqual(knight.stun_until_ms, 3500)
        self.assertEqual(start - knight.hp.hit_points, 148)
        self.assertEqual(knight.movement_queries.speed_budget(), 0)

        _advance(battle, 3450)
        self.assertEqual(knight.movement_queries.speed_budget(), 0)
        _advance(battle, 3550)
        self.assertEqual(knight.movement_queries.speed_budget(), 60)


class TornadoTest(unittest.TestCase):
    def test_pulls_enemies_to_the_centre_for_84(self):
        battle = Battle()
        battle._spawn(0, "Knight", 8000, 14500, wait_ms=200000)
        battle._spawn(1, "Knight", 10000, 14500, wait_ms=200000)
        own = [u for u in battle.units if u.card == "Knight" and u.side == 0][-1]
        enemy = [u for u in battle.units if u.card == "Knight" and u.side == 1][-1]
        start = enemy.hp.hit_points
        self.assertEqual(start, 1766)
        _cast(battle, 0, "Tornado", 9000, 14500)
        _advance(battle, 1250)

        # The shipped BUFF.Tornado ticks every 550 ms at 60 dps (153 at level
        # 11): 84 a tick, the real per-hit number. The zone's 1050 ms life holds
        # one tick at 550 ms (the 2023 row ticked 500 ms: 2 x 135 = 270). The
        # pull walks the victim from the 1000-unit offset to the centre; the
        # caster's own Knight is untouched by both the damage and the pull.
        self.assertEqual(start - enemy.hp.hit_points, 84)
        self.assertEqual((enemy.entity.x, enemy.entity.y), (9000, 14500))
        self.assertEqual(math.dist((enemy.entity.x, enemy.entity.y), (9000, 14500)), 0.0)
        self.assertEqual((own.entity.x, own.entity.y), (8000, 14500))
        self.assertEqual(len(battle.zones), 0)


if __name__ == "__main__":
    unittest.main()
