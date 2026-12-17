# A spell projectile's impact makes the characters its projectile row publishes.
#
# crforge ProjectileFlight.impact @
# 1f4243c4aec474199ba83edc329b651686c350c6:
#
#     // The impact's character spawn: its children in formation around the impact point.
#     if (data.spawnCharacterCount() >= 1) {
#       world.getSpawns().impactSpawn(p, px, py);
#     }
#
# (core/src/main/java/org/crforge/core/battle/projectile/ProjectileFlight.java:
# 535-538).  CharacterSpawns.impactSpawn reads SpawnCharacter,
# SpawnCharacterCount and SpawnCharacterDeployTime from that projectile row and
# makes each child at the impact point in the card formation, held a 250-unit
# margin inside the arena; the deploy time is the child's DEPLOYING countdown,
# and the child is added after the hit, so the same impact cannot damage it
# (CharacterSpawns.java:438-525).  A child row with no hit points is refused
# (CharacterSpawns.java:446-453).
#
# The shipped rows measured here:
#   data/tables/csv_logic__characters__royaldeliveryarea.toml
#     [PROJECTILE.RoyalDeliveryProjectile] SpawnCharacter = "DeliveryRecruit"
#     SpawnCharacterCount = 1, SpawnCharacterDeployTime = 250
#   data/tables/csv_logic__characters__goblinbarrelspell.toml
#     [PROJECTILE.GoblinBarrelSpell] SpawnCharacter = "BarrelGoblin"
#     SpawnCharacterCount = 3, SpawnCharacterDeployTime = 1100
#     [EXT.BarrelGoblin] Base = "CHARACTER.Goblin"
#
# crforge derives its tables, so CharacterData "BarrelGoblin" already carries
# what it inherits from CHARACTER.Goblin (UnitRecords.java:248-249); the
# generated Python table here keeps only the base "Goblin" row, so the impact
# follows that one EXT link.  All three bodies are therefore Goblin rows.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import PROJECTILES

# Measured from the plays below (16.635.8 rows, the default deck level 11).
# Tile centres: play_card places through deploy_mask, which lands a spell (and
# the Goblin Barrel, searched as its goblin) on its tile centre; the old aims
# (9000, 14500) landed on (9500, 14500).
DELIVERY_TILE = (9500, 14500)
# Re-pinned 2026-12-01 (projectile-mech): Royal Delivery waits its 3 s deploy (wiki Deploy Time 3 sec) before it lands
# (was impact 150 ms, born tick 4, moving at 400 ms).
DELIVERY_IMPACT_TIME = 3000     # dropped on its tile after the 3 s deploy
DELIVERY_BORN_TICK = 61         # 50 ms after the impact: the next _tick_spawns
DELIVERY_HP = 547
DELIVERY_MOVING_TIME = 3250     # 250 ms after the impact

BARREL_TILE = (9500, 14500)
BARREL_IMPACT_TIME = 1450       # GoblinBarrelSpell speed 400 from the King
BARREL_BORN_TICK = 30
BARREL_HP = 202
BARREL_MOVING_TIME = 2550       # 1100 ms after the impact
BARREL_SIDE1_TILE = (9000, 15500)


def new_battle(card, side=0):
    decks = (((card,) * 8, ("Skeleton",) * 8) if side == 0
             else (("Skeleton",) * 8, (card,) * 8))
    return Battle(decks=decks)


def arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def born(battle, side, ticks, exclude=()):
    """Steps and returns (tick, time, unit, deploy_at_birth, hp_at_birth)."""
    known = {u.id for u in battle.units}
    made = []
    for tick in range(1, ticks + 1):
        battle.step()
        for unit in battle.units:
            if unit.id in known or unit.side != side or unit.card in exclude:
                continue
            known.add(unit.id)
            made.append((tick, battle.time_ms, unit, unit.deploy_countdown,
                         unit.hp.hit_points if unit.hp else 0))
    return made


class ProjectileRowTest(unittest.TestCase):
    def test_the_projectile_rows_publish_their_impact_children(self):
        delivery = PROJECTILES["RoyalDeliveryProjectile"]
        self.assertEqual(delivery["spawn_character"], "DeliveryRecruit")
        self.assertEqual(delivery["spawn_character_count"], 1)
        self.assertEqual(delivery["spawn_character_deploy_time"], 250)

        barrel = PROJECTILES["GoblinBarrelSpell"]
        self.assertEqual(barrel["spawn_character"], "BarrelGoblin")
        self.assertEqual(barrel["spawn_character_count"], 3)
        self.assertEqual(barrel["spawn_character_deploy_time"], 1100)


class RoyalDeliveryImpactSpawnTest(unittest.TestCase):
    def test_one_recruit_is_made_on_the_impact_tile_with_its_deploy_countdown(self):
        battle = new_battle("RoyalDelivery")
        arm(battle, 0, "RoyalDelivery")
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *DELIVERY_TILE))

        made = born(battle, 0, DELIVERY_BORN_TICK + 1,
                    exclude=("PrincessTower", "KingTower"))
        self.assertEqual(len(made), 1)
        tick, time_ms, recruit, deploy, hp = made[0]
        self.assertEqual(tick, DELIVERY_BORN_TICK)
        self.assertEqual(time_ms - 50, DELIVERY_IMPACT_TIME)
        self.assertEqual(recruit.card, "DeliveryRecruit")
        self.assertEqual(recruit.row, "DeliveryRecruit")
        self.assertEqual((recruit.entity.x, recruit.entity.y), DELIVERY_TILE)
        self.assertEqual(hp, DELIVERY_HP)
        self.assertEqual(deploy, 200)  # 250 - one tick

        # The countdown is the published 250 ms, counted from the impact tick.
        while recruit.entity.state == S.DEPLOYING:
            battle.step()
        self.assertEqual(battle.time_ms, DELIVERY_MOVING_TIME)
        self.assertEqual(recruit.deploy_countdown, 0)

    def test_the_same_impact_cannot_make_the_child_twice(self):
        battle = new_battle("RoyalDelivery")
        arm(battle, 0, "RoyalDelivery")
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *DELIVERY_TILE))
        battle.step()  # the projectile is in flight
        projectile = battle.projectiles[0]
        battle._impact(projectile)
        battle._impact(projectile)
        self.assertEqual(len(battle.pending_spawns), 1)
        self.assertTrue(projectile.impact_spawn_done)

    def test_the_child_is_made_after_the_blast_and_reaches_full_hp(self):
        battle = new_battle("RoyalDelivery")
        # A body that the blast kills on the impact tick.
        battle._spawn(1, "Skeleton", *DELIVERY_TILE)
        skeleton = [u for u in battle.units
                    if u.side == 1 and u.card == "Skeleton"][-1]
        arm(battle, 0, "RoyalDelivery")
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *DELIVERY_TILE))

        # Step to the impact tick: the skeleton dies, the recruit is only queued.
        while not any(entry[2] == "DeliveryRecruit"
                      for entry in battle.pending_spawns):
            battle.step()
        self.assertTrue(skeleton.dead)
        self.assertFalse([u for u in battle.units
                          if u.card == "DeliveryRecruit"])
        battle.step()
        recruit = [u for u in battle.units if u.card == "DeliveryRecruit"][0]
        self.assertEqual(recruit.hp.hit_points, DELIVERY_HP)
        self.assertFalse(getattr(recruit, "spawn_immune", False))


class GoblinBarrelImpactSpawnTest(unittest.TestCase):
    def _barrel_bodies(self, side, tile):
        battle = new_battle("GoblinBarrel", side)
        arm(battle, side, "GoblinBarrel")
        self.assertTrue(battle.play_card(side, "GoblinBarrel", *tile))
        made = born(battle, side, 40, exclude=("PrincessTower", "KingTower"))
        return battle, made

    def test_three_goblins_are_made_around_the_impact_with_1100_ms_deploy(self):
        battle, made = self._barrel_bodies(0, BARREL_TILE)
        self.assertEqual(len(made), 3)
        for tick, time_ms, goblin, deploy, hp in made:
            self.assertEqual(tick, BARREL_BORN_TICK)
            self.assertEqual(time_ms - 50, BARREL_IMPACT_TIME)
            self.assertEqual(goblin.card, "Goblin")
            self.assertEqual(goblin.row, "Goblin")
            self.assertEqual(hp, BARREL_HP)
            self.assertEqual(deploy, 1050)  # 1100 - one tick
            # The multi-child formation widens around the impact point.
            self.assertLessEqual(abs(goblin.entity.x - BARREL_TILE[0]), 1000)
            self.assertLessEqual(abs(goblin.entity.y - BARREL_TILE[1]), 1000)

        goblin = made[0][2]
        while goblin.entity.state == S.DEPLOYING:
            battle.step()
        self.assertEqual(battle.time_ms, BARREL_MOVING_TIME)

    def test_the_enemy_side_makes_its_own_three_goblins(self):
        battle, made = self._barrel_bodies(1, BARREL_SIDE1_TILE)
        self.assertEqual(len(made), 3)
        self.assertTrue(all(unit.side == 1 for _, _, unit, _, _ in made))
        self.assertEqual([u for u in battle.units
                          if u.side == 0 and u.card == "Goblin"], [])
        for _, _, _, deploy, _ in made:
            self.assertEqual(deploy, 1050)


class NoSpawnImpactTest(unittest.TestCase):
    def test_a_spell_projectile_without_a_spawn_character_makes_nothing(self):
        self.assertNotIn("spawn_character", PROJECTILES["FireballSpell"])
        battle = new_battle("Fireball")
        arm(battle, 0, "Fireball")
        self.assertTrue(battle.play_card(0, "Fireball", *DELIVERY_TILE))
        known = {u.id for u in battle.units}
        for _ in range(60):
            battle.step()
            if not battle.projectiles:
                break
        self.assertEqual(battle.projectiles, [])
        self.assertEqual([u.card for u in battle.units if u.id not in known], [])
        self.assertEqual(battle.pending_spawns, [])


if __name__ == "__main__":
    unittest.main()
