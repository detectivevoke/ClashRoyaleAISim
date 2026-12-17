"""Evolved Zap: two full zaps, r 2500 then r 3000 1450 ms later, 192 each at
level 11 with a 500 ms stun (src/crsim/evolutions/zap.py for sources)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.evolutions import zap  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, still, tower, run  # noqa: E402

LEVEL = 11


def scene():
    battle = evo_battle(decks=(("Zap",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    run(battle, 2)
    return battle


class ZapEvoTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(zap.CYCLES, 2)
        self.assertEqual((zap.DAMAGE, zap.TOWER_DAMAGE, zap.FIRST_RADIUS,
                          zap.SECOND_RADIUS, zap.SECOND_DELAY_MS, zap.STUN_MS),
                         (75, 19, 2500, 3000, 1450, 500))
        # RoyaleAPI's launch numbers: the first zap is 192 at level 11.
        self.assertEqual(zap.damage_at(11), 192)
        self.assertEqual(zap.tower_damage_at(11), 48)

    def test_two_zaps_the_second_wider_and_full(self):
        battle = scene()
        near = still(evo.spawn_unit(battle, 1, "Knight", 9000, 16000, LEVEL, deploy_ms=0))
        ring = still(evo.spawn_unit(battle, 1, "Knight", 9000, 18700, LEVEL, deploy_ms=0))
        hp_near, hp_ring = near.hp.hit_points, ring.hp.hit_points
        cast_ms = battle.time_ms
        zap.cast(battle, 0, 9000, 15500, LEVEL)
        # First zap: r 2500 plus a victim radius of 500 reaches only the near
        # Knight; the ring Knight is 3200 away, inside 3000 + 500.
        self.assertEqual(hp_near - near.hp.hit_points, 192)
        self.assertEqual(ring.hp.hit_points, hp_ring)
        self.assertEqual(near.stun_until_ms, cast_ms + 500)
        second = None
        for _ in range(40):
            battle.step()
            if second is None and ring.hp.hit_points < hp_ring:
                second = battle.time_ms - 50
        self.assertEqual(second - cast_ms, 1450)
        self.assertEqual(hp_ring - ring.hp.hit_points, 192)
        self.assertEqual(hp_near - near.hp.hit_points, 384)
        self.assertEqual(evo.pending(battle), [])

    def test_a_crown_tower_takes_the_tower_number_twice(self):
        battle = scene()
        right = tower(battle, 1, "right")
        before = right.hp.hit_points
        zap.cast(battle, 0, right.entity.x, right.entity.y, LEVEL)
        run(battle, 35)
        self.assertEqual(before - right.hp.hit_points, 96)

    def test_own_troops_are_never_zapped(self):
        battle = scene()
        friend = still(evo.spawn_unit(battle, 0, "Knight", 9000, 12000, LEVEL, deploy_ms=0))
        before = friend.hp.hit_points
        zap.cast(battle, 0, 9000, 12000, LEVEL)
        run(battle, 35)
        self.assertEqual(friend.hp.hit_points, before)
        self.assertEqual(friend.stun_until_ms, 0)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
