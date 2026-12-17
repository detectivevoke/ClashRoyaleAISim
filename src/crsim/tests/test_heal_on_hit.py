# Audit: the area effect a Battle Healer's direct hit makes, and the heal its
# buff gives the own troops in its radius.
#
# Method: as test_status_effects.py - spawn the bodies with wait_ms=200000 so
# the friendly knights stand still, stun the one enemy knight so only the
# healer hits, step 50 ms ticks until the healer's first hit lands (the hit
# creates the area effect), then measure every heal tick until the effect's
# buff tail has run out.
#
# The shipped 16.635.8 rows (card_data_all):
#   BattleHealer.area_effect_on_hit = BattleHealerHeal
#   BattleHealerHeal                = radius 3000, life_duration 50,
#                                     buff_time 1000, only_own_troops
#   BattleHealerAll                 = 40 heal/s, hit_frequency 250,
#                                     allowed_over_heal_perc 0, stacking
#
# At card level 11 the Common BattleHealerAll heal is 102/s, so one buff hit
# is 102 * 250 / 1000 = 25 and the 1000 ms buff hits four times: 100 per attack
# (wiki: 4 x 25). Re-pinned 2026-12-01 (data-shipped) from the 2023 row:
# radius 4000 and a Rare 48/s (122/s, 4 x 30); the shipped AEO's 1000 ms life is
# not taken (generate_card_data.INTERNAL_AEO_KEEP_LIFE).
#
# Measured (level 11), one landed hit:
#   body                                   before  after  gain  rule
#   -------------------------------------  ------  -----  ----  ----------------
#   friendly Knight, full (1766/1766)        1766   1766     0  no over-heal
#   friendly Knight, half (766/1766)          766    866   100  4 x 25
#   friendly Knight, 1666/1766               1666   1766   100  capped at max
#   friendly Knight clone (1666/1766)        1666   1666     0  clone refused
#   friendly Knight outside the radius       1766   1766     0  radius 3000
#   enemy Knight (stunned, one hit taken)    1498   1498     0  own troops only
#   Battle Healer, full (1920/1920)          1920   1920     0  no over-heal
#
# Rule source, crforge @ 1f4243c4aec474199ba83edc329b651686c350c6:
#   unit/WorldEntity.java:797-803   directHitDealt - each direct hit makes the
#                                   row's AreaEffectOnHit where it stands
#   unit/BattleWorld.java:1161-1179 areaEffectOnHit - at the unit's point, its
#                                   side and packed level; admitted at the
#                                   tick's closing cleanup
#   unit/AreaEffectEntity.java:863-884  the filter/circle buff application
#   unit/BuffComponent.java overTime/countHit - the heal every hit frequency
#   pathfinding/combat/Healing.java  takeHeal, the over-heal cap
#   unit/AreaEffectEntity.java:379-392  a healing buff refuses a clone

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, SPELLS


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


class BattleHealerHealOnHitTest(unittest.TestCase):
    def test_row_publishes_the_hit_area_effect_and_the_heal_buff(self):
        data = CARDS["BattleHealer"]
        effect = SPELLS["BattleHealerHeal"]
        buff = effect["buff_data"]

        self.assertEqual(data["area_effect_on_hit"], "BattleHealerHeal")
        self.assertEqual(effect["radius"], 3000)
        self.assertEqual(effect["life_duration"], 50)
        self.assertEqual(effect["buff_time"], 1000)
        self.assertTrue(effect["only_own_troops"])
        self.assertEqual(buff["heal_per_second"], 40)
        self.assertEqual(buff["hit_frequency"], 250)
        self.assertEqual(buff["allowed_over_heal_perc"], 0)
        self.assertTrue(buff["enable_stacking"])

        battle = Battle()
        healer = _spawn(battle, 0, "BattleHealer", 9000, 14500, deploy_ms=0)
        self.assertEqual(healer.heal_on_hit, "BattleHealerHeal")
        self.assertEqual(healer.heal_on_hit_radius, 3000)
        self.assertEqual(healer.heal_on_hit_row["buff"], "BattleHealerAll")

    def test_a_landed_hit_heals_own_troops_in_the_radius(self):
        battle = Battle()
        healer = _spawn(battle, 0, "BattleHealer", 9000, 14500, deploy_ms=0)
        full = _spawn(battle, 0, "Knight", 10000, 14500, wait_ms=200000)
        half = _spawn(battle, 0, "Knight", 11000, 14500, wait_ms=200000)
        near_full = _spawn(battle, 0, "Knight", 12000, 14500, wait_ms=200000)
        # Moved in from (12500, 14500), which the 3000 radius no longer reaches.
        clone = _spawn(battle, 0, "Knight", 11500, 14000, wait_ms=200000)
        outside = _spawn(battle, 0, "Knight", 9000, 9800, wait_ms=200000)
        enemy = _spawn(battle, 1, "Knight", 9000, 16500, deploy_ms=0)
        enemy.stun_until_ms = 10 ** 9
        # The healer's spawn heal (test_troop_mechanics_a.BattleHealerSpawnHealTest)
        # is set aside: this test measures the hit heal alone.
        battle.zones = [z for z in battle.zones if z.card != "BattleHealerSpawnHeal"]

        half.hp.hit_points -= 1000
        near_full.hp.hit_points -= 100
        clone.hp.hit_points -= 100
        clone.is_clone = True
        self.assertEqual(
            [u.hp.hit_points for u in (full, half, near_full, clone, outside)],
            [1766, 766, 1666, 1666, 1766])
        self.assertEqual(healer.hp.hit_points, 1920)

        # The first hit lands and creates the effect where the healer stands.
        while not battle.zones:
            battle.step()
        zone = battle.zones[0]
        self.assertEqual(zone.card, "BattleHealerHeal")
        # Where the healer stands: 1 left of its spawn point, because the
        # Knight placed 1000 away touches it and the push pass (which runs for
        # an attacking unit too, as crforge) adds its minimum 1-unit push.
        self.assertEqual((zone.x, zone.y), (healer.entity.x, healer.entity.y))
        self.assertEqual((zone.x, zone.y), (8999, 14500))
        self.assertEqual(zone.radius, 3000)
        self.assertEqual(zone.heal, 25)
        self.assertEqual(zone.over_heal, 0)
        self.assertTrue(zone.only_own)
        # The effect is admitted at the cleanup and first updates next tick:
        # its clock starts one tick after the hit, so its first heal is 300 ms
        # after the hit (crforge BattleWorld.areaEffectOnHit).
        self.assertEqual(zone.next_heal_ms, battle.time_ms + 250)

        after_hit = [u.hp.hit_points for u in (full, half, near_full, clone, outside)]
        enemy_after_hit = enemy.hp.hit_points
        self.assertEqual(after_hit, [1766, 766, 1666, 1666, 1766])
        # One 268 hit: the healer's damage, not a heal.
        self.assertEqual(enemy_after_hit, 1498)

        gains = []
        previous = half.hp.hit_points
        while battle.zones:
            battle.step()
            if half.hp.hit_points != previous:
                gains.append(half.hp.hit_points - previous)
                previous = half.hp.hit_points

        self.assertEqual(gains, [25, 25, 25, 25])
        # near_full stands 3000 away, on the radius edge, and is still healed.
        self.assertEqual(
            [u.hp.hit_points for u in (full, half, near_full, clone, outside)],
            [1766, 866, 1766, 1666, 1766])
        self.assertEqual(enemy.hp.hit_points, enemy_after_hit)
        self.assertEqual(healer.hp.hit_points, 1920)

    def test_a_hit_out_of_range_makes_no_area_effect(self):
        battle = Battle()
        _spawn(battle, 0, "BattleHealer", 9000, 14500, deploy_ms=0)
        _spawn(battle, 1, "Knight", 9000, 22000, deploy_ms=0)
        for _ in range(40):
            battle.step()
        self.assertEqual(battle.zones, [])


if __name__ == "__main__":
    unittest.main()
