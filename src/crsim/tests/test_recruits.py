# Two gaps closed in the spell/death spawn paths:
#
#   * RoyalDelivery's card row names Recruit on its death columns, but the card
#     is played through RoyalDeliveryProjectile, whose own spawn columns name
#     DeliveryRecruit (1 body, deploy 250 ms).  crforge spawns a projectile
#     row's characters at the impact (ProjectileFlight.impact ->
#     CharacterSpawns.impactSpawn @ 1f4243c4aec474199ba83edc329b651686c350c6),
#     not through death columns, so that is the body measured here.
#   * BattleWorld.DEATH_SPAWN_IMMUNE_FIRST_TICK (BattleWorld.java:242 shared by
#     CharacterSpawns.java:805-807) protects a death spawn's child on its first
#     tick in play.  Before this, a spell landing on the same tick could kill the
#     child instantly.
#
# GoblinBarrel's GoblinBarrelSpell row names BarrelGoblin, but no CARDS/ALL_CARDS
# row exists for that name, and crforge's impactSpawn refuses a character row
# without hit points (CharacterSpawns.java:446-453).  It is therefore not
# expressible from the shipped data and is left alone.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, PROJECTILES


# Measured from the play below (16.635.8 rows, level 11):
#   RoyalDelivery played at (9500, 14500) on tick 0 (a tile centre: play_card
#   places through deploy_mask, which moved the old (9000, 14500) aim there)
#   RoyalDeliveryProjectile reaches the point on tick 3
#   DeliveryRecruit is made on tick 4 at the impact point
#   its row's Hitpoints column at level 11 is 547
RECRUIT_TICK = 61  # Royal Delivery waits its 3 s deploy (wiki Deploy Time 3 sec) before it lands (was 4)
RECRUIT_TILE = (9500, 14500)
RECRUIT_HP = 547


def new_battle(card):
    return Battle(decks=((card,) * 8, ("Skeleton",) * 8))


def arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


class RoyalDeliveryRecruitTest(unittest.TestCase):
    def test_the_projectile_row_names_the_body_the_impact_makes(self):
        # The card row names Recruit on its death columns; the projectile row
        # (the path play_card actually launches) names DeliveryRecruit.
        self.assertEqual(CARDS["RoyalDelivery"]["death_spawn_character"], "Recruit")
        projectile = PROJECTILES["RoyalDeliveryProjectile"]
        self.assertEqual(projectile["spawn_character"], "DeliveryRecruit")
        self.assertEqual(projectile["spawn_character_count"], 1)
        self.assertEqual(projectile["spawn_character_deploy_time"], 250)

    def test_playing_royal_delivery_spawns_one_recruit_on_the_impact_tile(self):
        battle = new_battle("RoyalDelivery")
        arm(battle, 0, "RoyalDelivery")
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *RECRUIT_TILE))

        seen = []
        for tick in range(1, 90):
            battle.step()
            for unit in battle.units:
                if unit.side == 0 and unit.card == "DeliveryRecruit":
                    if not seen:
                        seen.append((tick, unit.card, unit.row,
                                     unit.entity.x, unit.entity.y,
                                     unit.hp.hit_points if unit.hp else None,
                                     getattr(unit, "spawn_immune", False)))

        self.assertEqual(len(seen), 1)
        tick, card, row, x, y, hp, immune = seen[0]
        self.assertEqual(tick, RECRUIT_TICK)
        self.assertEqual((x, y), RECRUIT_TILE)
        self.assertEqual(card, "DeliveryRecruit")
        self.assertEqual(row, "DeliveryRecruit")
        self.assertEqual(hp, RECRUIT_HP)
        # crforge's impact child is not a death spawn: impactSpawn does not call
        # startSpawnImmunity (CharacterSpawns.java:438-525).
        self.assertFalse(immune)


class DeathSpawnFirstTickImmunityTest(unittest.TestCase):
    """A death spawn's children cannot be hit on the tick they are made."""

    def _children(self):
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        battle._spawn(1, "BattleRam", 9000, 22000)
        ram = [u for u in battle.units if u.side == 1 and u.card == "BattleRam"][-1]
        battle.on_death(ram)                    # queues two Barbarians
        battle.step()                           # tick 1: they are made
        return battle, [u for u in battle.units
                        if u.side == 1 and u.card == "Barbarian"]

    def test_tick_one_refuses_tick_two_allows_and_the_flag_clears(self):
        battle, children = self._children()
        self.assertEqual(len(children), 2)
        child = children[0]
        self.assertTrue(child.spawn_immune)

        # Tick 1: a spell landing on the children deals nothing.
        before = child.hp.hit_points
        battle.deal_area_damage(battle.find_king(0), child.entity.x, child.entity.y,
                                100, 10, 0, battle._new_id())
        self.assertEqual(child.hp.hit_points, before)

        # Tick 2: the immunity has expired. The flag is gone and the same hit
        # lands.
        battle.step()
        self.assertFalse(child.spawn_immune)
        before = child.hp.hit_points
        battle.deal_area_damage(battle.find_king(0), child.entity.x, child.entity.y,
                                100, 10, 0, battle._new_id())
        self.assertEqual(child.hp.hit_points, before - 10)

        # It is not a permanent immunity: a later tick still takes damage.
        for _ in range(5):
            battle.step()
        before = child.hp.hit_points
        battle.deal_area_damage(battle.find_king(0), child.entity.x, child.entity.y,
                                100, 10, 0, battle._new_id())
        self.assertEqual(child.hp.hit_points, before - 10)


if __name__ == "__main__":
    unittest.main()
