"""Evolved Royal Hogs: fly until the first hit or 99% HP, fall for 500 ms,
land as the grounded row and hit ground enemies in r 2000 for 43 at level 11
(src/crsim/evolutions/royal_hogs.py for sources)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.entity import has_flag  # noqa: E402
from crsim.evolutions import royal_hogs  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, still, tower, run  # noqa: E402

LEVEL = 11


def run_hog(towers_attack, ticks=400):
    battle = evo_battle(decks=(("RoyalHogs",) * 8, ("Knight",) * 8))
    if not towers_attack:
        silence_towers(battle)
    hog = evo.spawn_unit(battle, 0, "RoyalHog", 14500, 21000, LEVEL)
    battle.evolution.adopt(hog, royal_hogs.CARD)
    right = tower(battle, 1, "right")
    hits = []
    air = []
    previous = right.hp.hit_points
    for tick in range(ticks):
        battle.step()
        if right.hp.hit_points < previous:
            hits.append((tick, previous - right.hp.hit_points))
        previous = right.hp.hit_points
        air.append(hog.entity.air)
        if hog.dead:
            break
    return battle, hog, hits, air


class RoyalHogsEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(royal_hogs.CYCLES, 2)
        self.assertEqual((royal_hogs.FLYING_HEIGHT, royal_hogs.FALL_AT_PERCENT,
                          royal_hogs.TRANSITION_MS, royal_hogs.LANDING_RADIUS,
                          royal_hogs.LANDING_DAMAGE), (4000, 99, 500, 2000, 17))
        self.assertEqual(royal_hogs.fall_steps(), 10)

    def test_level_eleven_landing_is_the_may_2026_number(self):
        # Supercell, May 2026 balance changes: landing damage 84 -> 43.
        self.assertEqual(royal_hogs.landing_damage_at(11), 43)

    def test_deploy_flies_at_4000(self):
        battle = evo_battle(decks=(("RoyalHogs",) * 8, ("Knight",) * 8))
        hog = evo.spawn_unit(battle, 0, "RoyalHog", 14500, 21000, LEVEL)
        battle.evolution.adopt(hog, royal_hogs.CARD)
        self.assertTrue(hog.entity.air)
        self.assertEqual(hog.entity.z, 4000)
        self.assertEqual((hog.card, hog.row), ("RoyalHog", "RoyalHog_EV1"))


class RoyalHogsFallTest(unittest.TestCase):
    def test_the_first_hit_drops_the_hog(self):
        _, hog, hits, air = run_hog(towers_attack=False)
        self.assertGreaterEqual(len(hits), 4)
        first_tick, first_damage = hits[0]
        self.assertEqual(first_damage, hog.damage)
        self.assertEqual(first_damage, 74)
        self.assertTrue(air[first_tick - 1], "flying until the hit")
        # Lands fall_steps + 1 after the hit; its area hits the tower a step later.
        self.assertEqual(hits[1], (first_tick + 10 + 1 + 1, 43))
        own = [hits[0]] + hits[2:]
        for a, b in zip(own, own[1:]):
            self.assertEqual(b[0] - a[0], 1200 // 50)
            self.assertEqual(b[1], 74)
        self.assertEqual(hog.row, "RoyalHog_EV1_Grounded")
        self.assertFalse(air[-1], "held on the ground layer")
        self.assertTrue(has_flag(hog.entity, "UNIT_CUSTOM_TAG_1"))

    def test_a_tower_shot_under_99_percent_drops_it_before_it_attacks(self):
        battle, hog, hits, air = run_hog(towers_attack=True)
        self.assertTrue(hog._evo_i_landed)
        land_tick = hog._evo_i_land_ms // 50
        own = [tick for tick, damage in hits if damage == 74]
        self.assertTrue(own, "the hog reaches the tower")
        # The landing came before its first own hit on the tower.
        self.assertLess(land_tick, own[0] + 1)

    def test_the_landing_hits_ground_enemies_only(self):
        battle = evo_battle(decks=(("RoyalHogs",) * 8, ("Knight",) * 8))
        silence_towers(battle)
        hog = still(evo.spawn_unit(battle, 0, "RoyalHog", 9000, 16000, LEVEL, deploy_ms=0))
        battle.evolution.adopt(hog, royal_hogs.CARD)
        ground = still(evo.spawn_unit(battle, 1, "Knight", 9000, 17500, LEVEL, deploy_ms=0))
        flyer = still(evo.spawn_unit(battle, 1, "Minions", 9000, 15000, LEVEL, deploy_ms=0))
        outside = still(evo.spawn_unit(battle, 1, "Knight", 9000, 19000, LEVEL, deploy_ms=0))
        hp = (ground.hp.hit_points, flyer.hp.hit_points, outside.hp.hit_points)
        self.assertTrue(royal_hogs.start_fall(battle, hog))
        self.assertFalse(royal_hogs.start_fall(battle, hog), "the fall runs once")
        # Started before the step at T: lands at T + 550, hits at T + 600.
        run(battle, 12)
        self.assertEqual(ground.hp.hit_points, hp[0])
        run(battle, 1)
        self.assertEqual(hp[0] - ground.hp.hit_points, 43)
        self.assertEqual(flyer.hp.hit_points, hp[1])
        self.assertEqual(outside.hp.hit_points, hp[2])
        self.assertFalse(hog.entity.air)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
