"""Evolved Valkyrie: each swing makes a 500 ms mini tornado (r 5000, pull 300,
42 per 400 ms at level 11) that follows her (src/crsim/evolutions/valkyrie.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.entity import has_flag  # noqa: E402
from crsim.evolutions import valkyrie  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, blind, silence_towers, still, run  # noqa: E402

LEVEL = 11


def scene():
    battle = evo_battle(decks=(("Valkyrie",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    valk = still(evo.spawn_unit(battle, 0, "Valkyrie", 9000, 12000, LEVEL, deploy_ms=0))
    battle.evolution.adopt(valk, valkyrie.CARD)
    return battle, valk


def distance(a, b):
    return ((a.entity.x - b.entity.x) ** 2 + (a.entity.y - b.entity.y) ** 2) ** 0.5


class ValkyrieEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(valkyrie.CYCLES, 2)
        row = valkyrie.tornado_row()
        self.assertEqual((row["radius"], row["life_duration"], row["buff_time"]),
                         (5000, 500, 500))
        buff = row["buff_data"]
        self.assertEqual((buff["damage_per_second"], buff["hit_frequency"],
                          buff["attract_percentage"], buff["crown_tower_damage_percent"]),
                         (42, 400, 300, -70))

    def test_level_eleven_hit(self):
        battle, valk = scene()
        zone = valkyrie.on_attack(battle, valk, None)
        # 42 base dps is 107 at level 11; one 400 ms hit is 42.
        self.assertEqual(zone.damage, 42)
        self.assertEqual(zone.until_ms - battle.time_ms, 500)


class ValkyrieTornadoTest(unittest.TestCase):
    def run_swing(self, swing):
        """An enemy Knight and a friendly Knight around a Valkyrie that cannot
        attack; with ``swing`` one tornado is made at the start."""
        battle, valk = scene()
        # Her own swing would land on the pulled Knight; a zero-damage swing
        # keeps the tornado's hit the only damage.
        valk.damage = 0
        # On the bank, 3500 from her as before (was (9000, 15500), a river cell: a pulled ground
        # unit now keeps BuffPush's stuck mark, which bars water cells to its step, so a
        # Knight standing in the river could not move at all; docs/FUZZ.md F4).
        enemy = blind(evo.spawn_unit(battle, 1, "Knight", 10800, 14999, LEVEL, deploy_ms=0))
        friend = blind(evo.spawn_unit(battle, 0, "Knight", 12500, 12000, LEVEL, deploy_ms=0))
        hp = enemy.hp.hit_points
        if swing:
            zone = valkyrie.on_attack(battle, valk, None)
            self.assertTrue(has_flag(valk.entity, "NO_PUSHED_BY_ENEMY"))
            # The filter reaches enemies only: her own Knight is never pulled.
            reached = battle._zone_targets(zone)
            self.assertIn(enemy, reached)
            self.assertNotIn(friend, reached)
        run(battle, 12)
        return battle, valk, enemy, friend, hp

    def test_a_swing_pulls_an_enemy_and_hits_it_once(self):
        _, valk_a, enemy_a, friend_a, hp_a = self.run_swing(False)
        _, valk_b, enemy_b, friend_b, hp_b = self.run_swing(True)
        # Against the same scene without the swing: pulled in, 42 taken once.
        self.assertLess(distance(valk_b, enemy_b), distance(valk_a, enemy_a) - 100)
        self.assertEqual(hp_a - enemy_a.hp.hit_points, 0)
        self.assertEqual(hp_b - enemy_b.hp.hit_points, 42)

    def test_the_tornado_follows_her(self):
        battle, valk = scene()
        zone = valkyrie.on_attack(battle, valk, None)
        valk.entity.x += 700
        battle.step()
        self.assertEqual((zone.x, zone.y), (valk.entity.x, valk.entity.y))
        # With nothing to swing at, the 500 ms tornado and the 500 ms
        # NO_PUSHED_BY_ENEMY tag both end.
        self.assertTrue(has_flag(valk.entity, "NO_PUSHED_BY_ENEMY"))
        run(battle, 11)
        self.assertFalse(has_flag(valk.entity, "NO_PUSHED_BY_ENEMY"))
        self.assertEqual(valk._evo_i_tornadoes, [])

    def test_her_own_swings_make_the_tornadoes_in_battle(self):
        battle, valk = scene()
        # A Knight in her reach and a Musketeer standing well outside it.
        evo.spawn_unit(battle, 1, "Knight", 9000, 13300, LEVEL, deploy_ms=0)
        # In range of her, so it stands and shoots: only the pull moves it (a
        # still body has speed 0, and the pull is a share of the victim's speed).
        far = evo.spawn_unit(battle, 1, "Musketeer", 12000, 15000, LEVEL, deploy_ms=0)
        before = distance(valk, far)
        made = 0
        for _ in range(120):
            count = len(battle.zones)
            battle.step()
            made += max(0, len(battle.zones) - count)
        self.assertGreaterEqual(made, 2, "one tornado a swing")
        self.assertLess(distance(valk, far), before - 300)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
