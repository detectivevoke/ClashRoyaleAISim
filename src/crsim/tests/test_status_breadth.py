# Audit: the buff families the area-effect zone model had left out: heal over
# time (Heal / HealSpirit), Clone, the enable_stacking refresh rule, and
# Tornado's AttractPercentage pull.
#
# Method: as test_status_effects.py - inject the spell into Battle.pending_spells,
# spawn the victim with wait_ms=200000 so it cannot walk out of the zone, and
# step 50 ms ticks until the measured moment. Every number below is the shipped
# 16.635.8 row read from card_data_all.SPELLS and the level-11 CARD_DAMAGE
# scaling battle.py already applies to spell numbers.
#
#   family     row         measured (level 11)
#   ---------  ----------  -------------------------------------------------
#   Heal       Heal        94 hps -> 47 per 500 ms hit, 5 hits = 235
#   Heal       HealSpirit  401 hps -> 100 per 250 ms hit, 4 hits = 400 (one hit
#                          of the area on impact; re-pinned 2026-12-01, was the
#                          client JSON's 189 hps cast as a zone: 8 x 120 = 960)
#   Clone      Clone       one clone per own troop, 1/1 HP, level 11
#   stacking   Rage        one instance refreshed (enable_stacking false)
#              Poison      two instances, speed still 0.85 (max slow)
#   Tornado    Tornado     360 attract * 100 push factor * speed 60
#                          -> 216 units per tick toward the centre
#
# Ported from crforge @ 1f4243c4aec474199ba83edc329b651686c350c6:
#   unit/HitQueue.java:2108 dealBuffHeal
#   BuffComponent.java:371-404 (apply/refresh, enableStacking)
#   BuffInstance.java:191-206 (a hit every hitFrequency)
#   pathfinding/combat/Healing.java (the over-heal cap)
#   unit/CharacterSpawns.java:1662-1722 and unit/CharacterEntity.java:1117-1147
#     (a clone has 1 hit point and no shield)
#   pathfinding/move/BuffPush.java (AttractPercentage * PushSpeedFactor)
#   unit/AreaEffectEntity.java:379-392 (a healing buff refuses a clone)

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Projectile
from crsim.card_data_all import SPELLS

NEUTRAL = (9000, 14500)


def _advance(battle, until_ms):
    while battle.time_ms < until_ms:
        battle.step()


def _cast(battle, side, card, x, y):
    battle.pending_spells.append((battle.time_ms, side, card, x, y))


def _spawn(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=200000)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


class HealZoneTest(unittest.TestCase):
    def test_heal_row_heals_own_troops_for_235(self):
        heal = SPELLS["Heal"]
        buff = heal["buff_data"]
        self.assertEqual(heal["life_duration"], 2000)
        self.assertEqual(heal["radius"], 4000)
        self.assertEqual(heal["buff"], "Heal")
        self.assertEqual(heal["buff_time"], 500)
        self.assertTrue(heal["only_own_troops"])
        self.assertEqual(buff["heal_per_second"], 37)
        self.assertEqual(buff["hit_frequency"], 500)
        self.assertEqual(buff["allowed_over_heal_perc"], 0)
        self.assertTrue(buff["enable_stacking"])

        battle = Battle()
        knight = _spawn(battle, 0, "Knight", *NEUTRAL)
        knight.hp.hit_points -= 1200
        start = knight.hp.hit_points
        self.assertEqual(start, 566)
        _cast(battle, 0, "Heal", *NEUTRAL)

        # 37 hps at level 11 is 94, a 500 ms hit is 47. The zone's last tick
        # re-applies the 500 ms buff, so five hits land, the last at 2550.
        gains = []
        previous = start
        for tick in range(5):
            _advance(battle, 550 + 500 * tick)
            gains.append(knight.hp.hit_points - previous)
            previous = knight.hp.hit_points
        self.assertEqual(gains, [47] * 5)
        self.assertEqual(knight.hp.hit_points, 801)
        self.assertEqual(knight.hp.hit_points - start, 235)
        _advance(battle, 2600)
        self.assertEqual(len(battle.zones), 0)

    def test_heal_caps_at_the_row_over_heal_share(self):
        battle = Battle()
        knight = _spawn(battle, 0, "Knight", *NEUTRAL)
        knight.hp.hit_points -= 100
        self.assertEqual(knight.hp.hit_points, 1666)
        _cast(battle, 0, "Heal", *NEUTRAL)
        _advance(battle, 2600)
        # allowed_over_heal_perc is 0: the 235 of heals stops at 1766, not 1901.
        self.assertEqual(knight.hp.hit_points, 1766)
        self.assertEqual(knight.hp.maximum, 1766)

    def test_healspirit_row_is_the_card_area_effect(self):
        spirit = SPELLS["HealSpirit"]
        buff = spirit["buff_data"]
        self.assertEqual(spirit["life_duration"], 1000)
        self.assertEqual(spirit["radius"], 2500)
        self.assertEqual(spirit["buff_time"], 1000)
        # Re-pinned 2026-12-01 (heal-spirit): 157, the 16.635.8 table's
        # BUFF.HealSpiritBuff (the client JSON row said 189), and HitSpeed 0.
        self.assertEqual(spirit["hit_speed"], 0)
        self.assertEqual(buff["heal_per_second"], 157)
        self.assertEqual(buff["hit_frequency"], 250)
        self.assertEqual(buff["allowed_over_heal_perc"], 0)

        battle = Battle()
        knight = _spawn(battle, 0, "Knight", *NEUTRAL)
        knight.hp.hit_points -= 1200
        start = knight.hp.hit_points
        # The area is what HealSpiritProjectile's impact makes
        # (Battle._impact_area_effect): one hit, then the 1000 ms buff.
        spirit_unit = _spawn(battle, 0, "HealSpirit", NEUTRAL[0], NEUTRAL[1] - 3000)
        shot = Projectile(0, spirit_unit, "HealSpiritProjectile", *NEUTRAL, *NEUTRAL)
        shot.x, shot.y = NEUTRAL
        battle._impact_area_effect(shot)
        _advance(battle, 2100)

        # 157 hps at level 11 is 401, a 250 ms hit is 100: four hits, 400 (real
        # game "400 (Healing)", "4 pulses every 1 second"). Was 960: the cast
        # path re-applied the client row's 189 hps for 2 s (8 x 120).
        self.assertEqual(knight.hp.hit_points - start, 400)
        self.assertEqual(knight.hp.hit_points, 966)


class CloneTest(unittest.TestCase):
    def test_clone_row_spawns_one_clone_per_own_troop(self):
        clone_row = SPELLS["Clone"]
        buff = clone_row["buff_data"]
        self.assertTrue(clone_row["clone"])
        self.assertTrue(buff["clone"])
        self.assertEqual(clone_row["radius"], 3000)
        self.assertEqual(clone_row["life_duration"], 1000)
        self.assertEqual(clone_row["buff_time"], 500)
        self.assertEqual(buff["speed_multiplier"], -100)

        battle = Battle()
        knight = _spawn(battle, 0, "Knight", 9000, 14500)
        musketeer = _spawn(battle, 0, "Musketeer", 9500, 14500)
        enemy = _spawn(battle, 1, "Knight", 9100, 14500)
        _cast(battle, 0, "Clone", 9200, 14500)
        # The clone is made on its original's point; within the same step it
        # is already ATTACKING the adjacent enemy and the push pass shoves it
        # off the original it overlaps (crforge runs the push in every state),
        # so the creation point is captured at registration.
        created = {}
        register = battle._register

        def capture(unit):
            if unit.is_clone:
                created[unit.id] = (unit.entity.x, unit.entity.y)
            return register(unit)
        battle._register = capture
        battle.step()
        del battle._register

        clones = [u for u in battle.units if u.is_clone]
        self.assertEqual(len(clones), 2)
        self.assertEqual([c.card for c in clones], ["Knight", "Musketeer"])
        # CharacterEntity.markClone: 1 hit point, no shield, the Clone spell's
        # level 11; the original keeps its own HP and is not stunned by the
        # Clone buff's -100 speed (the Clone path does not apply a status).
        for clone in clones:
            self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
            self.assertEqual(clone.hp.shield, 0)
            self.assertEqual(clone.level, 11)
            self.assertEqual(clone.side, 0)
        self.assertEqual([created[c.id] for c in clones],
                         [(knight.entity.x, knight.entity.y),
                          (musketeer.entity.x, musketeer.entity.y)])
        self.assertEqual((knight.hp.hit_points, knight.hp.maximum), (1766, 1766))
        self.assertFalse(enemy.is_clone)
        self.assertEqual(knight.stun_until_ms, 0)

        # A second Clone clones the two originals again, never the clones.
        _cast(battle, 0, "Clone", 9200, 14500)
        _advance(battle, 150)
        self.assertEqual(len([u for u in battle.units if u.is_clone]), 4)


class StackingTest(unittest.TestCase):
    def test_rage_refreshes_its_single_instance(self):
        battle = Battle()
        knight = _spawn(battle, 0, "Knight", *NEUTRAL)
        _cast(battle, 0, "Rage", *NEUTRAL)
        _advance(battle, 100)
        _cast(battle, 0, "Rage", *NEUTRAL)
        _advance(battle, 1100)

        self.assertFalse(SPELLS["Rage"]["buff_data"]["enable_stacking"])
        self.assertEqual(len(knight.status_buffs), 1)
        self.assertEqual(list(knight.status_buffs), ["Rage"])
        # real game > crforge (2026-12): Rage buff is +30% (multipliers 130); was 1.35
        self.assertAlmostEqual(knight.status_multiplier(), 1.30)
        # real game > crforge (2026-12): Knight 60 x 1.30 Rage; was 81
        self.assertEqual(knight.movement_queries.speed_budget(), 78)

    def test_poison_stacks_but_keeps_the_largest_slow(self):
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", *NEUTRAL)
        _cast(battle, 0, "Poison", *NEUTRAL)
        _advance(battle, 100)
        _cast(battle, 0, "Poison", *NEUTRAL)
        _advance(battle, 650)

        self.assertTrue(SPELLS["Poison"]["buff_data"]["enable_stacking"])
        # Two zones are two sources, so two instances are listed; SpeedBudget
        # keeps one 15% slow, not 0.85 * 0.85.
        self.assertEqual(len(knight.status_buffs), 2)
        self.assertEqual([name for name, _ in knight.status_buffs], ["Poison", "Poison"])
        self.assertAlmostEqual(knight.status_multiplier(), 0.85)
        self.assertEqual(knight.movement_queries.speed_budget(), 51)

    def test_one_poison_zone_refreshes_its_own_instance(self):
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", *NEUTRAL)
        _cast(battle, 0, "Poison", *NEUTRAL)
        _advance(battle, 1050)
        self.assertEqual(len(knight.status_buffs), 1)
        self.assertAlmostEqual(knight.status_multiplier(), 0.85)


class TornadoAttractTest(unittest.TestCase):
    def test_attract_percentage_moves_a_knight_216_per_tick(self):
        tornado = SPELLS["Tornado"]
        buff = tornado["buff_data"]
        self.assertEqual(buff["attract_percentage"], 360)
        self.assertEqual(buff["push_speed_factor"], 100)
        self.assertEqual(buff["lateral_push_percentage"], 0)
        self.assertEqual(buff["push_mass_factor"], 0)
        self.assertEqual(buff["attract_min_angle"], 0)
        self.assertEqual(buff["attract_max_angle"], 0)
        self.assertEqual(tornado["life_duration"], 1050)

        battle = Battle()
        enemy = _spawn(battle, 1, "Knight", 10000, 14500)
        _cast(battle, 0, "Tornado", 9000, 14500)

        # 100 * 360 * 60 / 100 = 21600 hundredths, / 100 = 216 units of pull.
        battle.step()
        self.assertEqual((enemy.entity.x, enemy.entity.y), (9784, 14500))
        self.assertEqual(math.dist((enemy.entity.x, enemy.entity.y), (9000, 14500)), 784.0)
        battle.step()
        self.assertEqual((enemy.entity.x, enemy.entity.y), (9568, 14500))

        # The last step stops on the centre rather than leaping past it.
        _advance(battle, 250)
        self.assertEqual((enemy.entity.x, enemy.entity.y), (9000, 14500))


if __name__ == "__main__":
    unittest.main()
