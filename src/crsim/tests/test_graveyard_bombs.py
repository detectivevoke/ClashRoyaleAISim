# The two mechanics that the shipped area tables publish but the engine used to
# drop entirely:
#
#   * Graveyard / SkeletonKingGraveyard carry a *spawn schedule* in
#     cards_stats_spell.json (character, interval, initial delay, ring radii,
#     lifetime) and the generator never copied those columns, so playing the
#     Graveyard spawned nothing.
#   * The bomb rows (GiantSkeletonBomb, BalloonBomb, BombTowerBomb) carry
#     death_damage / death_damage_radius / death_push_back and the generator
#     dropped those too, so they were inert 0-HP tokens.
#
# This file pins the data first, then the behaviour. Both used to fail.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, SPELLS, resolve


def new_battle(*cards):
    deck = tuple(cards) or ("Knight",)
    return Battle(decks=(deck * 8, ("Knight",) * 8))


def arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def spawned(battle, side, card, x, y):
    battle._spawn(side, card, x, y)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


class GraveyardDataTest(unittest.TestCase):
    def test_the_graveyard_rows_publish_their_spawn_schedule(self):
        # Re-pinned 2026-12 (real game > crforge): the card plays the shipped
        # AEO.Graveyard_rework, 9000 ms with 12 Skeletons from 2200 ms, written
        # as a 567 ms cadence (the 2023 row: 9500 ms, 500 ms, 15 Skeletons).
        graveyard = SPELLS["Graveyard"]
        self.assertEqual(graveyard["spawn_character"], "Skeleton")
        self.assertEqual(graveyard["spawn_interval"], 567)
        self.assertEqual(graveyard["spawn_initial_delay"], 2200)
        self.assertEqual(graveyard["spawn_min_radius"], 3000)
        self.assertEqual(graveyard["radius"], 4000)
        self.assertEqual(graveyard["life_duration"], 9000)
        self.assertEqual(
            1 + (graveyard["life_duration"] - graveyard["spawn_initial_delay"])
            // graveyard["spawn_interval"],
            12,
        )

        champion = SPELLS["SkeletonKingGraveyard"]
        self.assertEqual(champion["spawn_character"], "SkeletonKingSkeleton")
        self.assertEqual(champion["spawn_interval"], 250)
        self.assertEqual(champion["spawn_initial_delay"], 250)


class GraveyardSpawnTest(unittest.TestCase):
    def test_the_graveyard_spawns_twelve_skeletons_on_its_ring(self):
        battle = new_battle("Graveyard")
        arm(battle, 0, "Graveyard")
        self.assertTrue(battle.play_card(0, "Graveyard", 9500, 16500))
        battle.step()
        # The row says the first one waits spawn_initial_delay (2200 ms).
        for _ in range(43):  # 2150 ms
            battle.step()
        self.assertEqual([u for u in battle.units if u.card == "Skeleton"], [])
        arrivals = {}
        for tick in range(6000):
            before = {u.id for u in battle.units if u.card == "Skeleton"}
            battle.step()
            for unit in battle.units:
                if unit.card == "Skeleton" and unit.id not in arrivals:
                    arrivals[unit.id] = battle.time_ms
                    # Every skeleton lands in the ring the row publishes:
                    # spawn_min_radius .. radius (3000 .. 4000) of the cast point, the tile
                    # centre the deploy mask lands it on (was aimed at (9000, 16000)).
                    distance = math.hypot(unit.entity.x - 9500, unit.entity.y - 16500)
                    self.assertGreaterEqual(distance, 2900)
                    self.assertLessEqual(distance, 4100)
            if len(arrivals) == 12:
                break
        self.assertEqual(len(arrivals), 12)
        # The cast resolves on the first 50 ms tick, so the row's 2200 ms delay
        # lands on the engine's 2250 ms tick.
        self.assertEqual(min(arrivals.values()), 2250)

    def test_the_skeleton_balloon_drops_a_container_of_seven(self):
        battle = new_battle("Knight")
        balloon = spawned(battle, 0, "SkeletonBalloon", 9000, 16000)
        battle.on_death(balloon)  # used to raise KeyError on SkeletonContainerNew
        # The barrel deploys at 600 ms, dies at once and releases seven Skeletons
        # after their own 500 ms deploy; check before the enemy towers cut them down.
        for _ in range(50):
            battle.step()
        self.assertEqual(len([u for u in battle.units if u.card == "Skeleton"]), 7)


class DeathDamageDataTest(unittest.TestCase):
    def test_every_bomb_row_publishes_its_blast(self):
        expected = {
            # 2026-12-01: first-level damage from the shipped AEO rows (the
            # 2023 columns were 334 / 150 / 105); level 11 is 688 / 240 / 222.
            "GiantSkeletonBomb": (269, 3000, 1800),
            "BalloonBomb": (94, 3000, 0),
            "BombTowerBomb": (87, 3000, 0),
            "SkeletonContainer": (64, 2000, 1000),  # AEO.SkeletonBalloonExplosion (was 52)
        }
        for row, (damage, radius, push) in expected.items():
            entry = CARDS[row]
            self.assertEqual(entry.get("death_damage"), damage, row)
            self.assertEqual(entry.get("death_damage_radius"), radius, row)
            self.assertEqual(entry.get("death_push_back", 0), push, row)

    def test_the_skeleton_barrels_container_resolves(self):
        # SkeletonBalloon's death names crforge's "SkeletonContainerNew"; the
        # shipped building table calls the same row "SkeletonContainer".
        self.assertEqual(resolve("SkeletonContainerNew"), "SkeletonContainer")
        self.assertEqual(CARDS["SkeletonContainer"]["death_spawn_count"], 7)
        self.assertEqual(CARDS["SkeletonContainer"]["death_spawn_character"], "Skeleton")


class DeathDamageTest(unittest.TestCase):
    def _blast(self, row, victim_card="Knight"):
        battle = new_battle("GiantSkeletonBomb")
        bomb = spawned(battle, 0, row, 9000, 16000)
        victim = spawned(battle, 1, victim_card, 9000, 17500)  # 1500 <= 3000
        far = spawned(battle, 1, victim_card, 9000, 21000)     # 5000 > 3000
        before = victim.hp.hit_points
        far_before = far.hp.hit_points
        battle.on_death(bomb)
        return battle, victim, far, before, far_before

    def test_giant_skeleton_bomb_damages_enemies_in_its_radius(self):
        battle, victim, far, before, far_before = self._blast("GiantSkeletonBomb")
        self.assertLess(victim.hp.hit_points, before)
        # AEO first level 269, level-scaled since 2026-12-01 (data-shipped):
        # 688 at level 11 (wiki "688 (Death)"; was the raw 269, before that 334).
        self.assertEqual(before - victim.hp.hit_points, 688)
        self.assertEqual(far.hp.hit_points, far_before)

    def test_balloon_bomb_damages_enemies_in_its_radius(self):
        _, victim, _, before, _ = self._blast("BalloonBomb")
        # AEO first level 94, level-scaled since 2026-12-01 (data-shipped):
        # 240 at level 11 (wiki; was the raw 94, before that 150).
        self.assertEqual(before - victim.hp.hit_points, 240)

    def test_a_bomb_does_not_damage_its_own_side(self):
        battle = new_battle("GiantSkeletonBomb")
        bomb = spawned(battle, 0, "GiantSkeletonBomb", 9000, 16000)
        friend = spawned(battle, 0, "Knight", 9000, 17500)
        before = friend.hp.hit_points
        battle.on_death(bomb)
        self.assertEqual(friend.hp.hit_points, before)

    def test_the_giant_skeleton_bomb_pushes_its_victims(self):
        battle, victim, _, _, _ = self._blast("GiantSkeletonBomb")
        # Death push back 1800 away from the blast, up the lane.
        self.assertGreater(victim.entity.y, 17500)


if __name__ == "__main__":
    unittest.main()
