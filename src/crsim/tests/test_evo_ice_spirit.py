# Evolved Ice Spirit (evo-g): the wider first freeze and the following crystal's
# second freeze, against the shipped 16.635.8 rows.
#
# Rows (src/crsim/data/tables/csv_logic__characters__icespirits_ev1.toml):
#   IceSpiritsProjectile_EV1  radius 2000, damage 43, Freeze 1100 ms
#   IceSpiritsAOE_EV1         FollowTarget, StayAfterParentDies, life 3000,
#                             HitSpeedOffset 3000, radius 2000, 43, Freeze 1100
# Level 11 Common: 43 -> 110.
#
# The battle is a test-local subclass that installs the two hooks
# the development notes proposes for battle.py, so nothing in battle.py
# changes here.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import PROJECTILES
from crsim.evolutions import ice_spirit as evo


def _spawn(battle, side, card, x, y, **kwargs):
    before = len(battle.units)
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[before]


def _stand(battle, side, card, x, y):
    return _spawn(battle, side, card, x, y, deploy_ms=0, wait_ms=200000)


def _run_until(battle, predicate, limit=200):
    for _ in range(limit):
        if predicate():
            return
        battle.step()
    raise AssertionError("condition not reached")


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


class EvoIceSpiritTest(unittest.TestCase):
    def test_rows(self):
        evolved = PROJECTILES["IceSpiritsProjectile_EV1"]
        base = PROJECTILES["IceSpiritsProjectile"]
        self.assertEqual(evolved["radius"], 2000)
        self.assertEqual(evolved["buff_time"], 1100)
        self.assertEqual(evolved["damage"], 43)
        self.assertEqual(base["radius"], 1500)
        # 1100 since 2026-12 (the live Ice Spirit freeze; the curated row and
        # test_spawners pin the same; was the 2023 1200).
        self.assertEqual(base["buff_time"], 1100)
        self.assertEqual(evo.CYCLES, 2)  # spells_evolved IceSpirits_EV1 DarkElixirCost
        self.assertEqual((evo.LIFE_MS, evo.HIT_OFFSET_MS, evo.RADIUS, evo.FREEZE_MS),
                         (3000, 3000, 2000, 1100))

    def _play(self, battle, evolved=True):
        target = _stand(battle, 1, "Knight", 9000, 17000)
        spirit = _spawn(battle, 0, "IceSpirits", 9000, 14500, deploy_ms=0)
        if evolved:
            battle.evolution.adopt(spirit, evo.CARD)
        _run_until(battle, lambda: target.hp.hit_points < target.hp.maximum)
        return target, spirit

    def test_first_freeze_is_wider_and_shorter(self):
        battle = evo_battle()
        side_knight = _stand(battle, 1, "Knight", 11300, 17000)
        target, spirit = self._play(battle)
        impact_ms = battle.time_ms - 50
        self.assertEqual(target.hp.maximum - target.hp.hit_points, 110)
        self.assertEqual(target.stun_until_ms, impact_ms + 1100)
        # 2300 across: inside the evolved 2000 radius plus the Knight's body,
        # outside the base 1500 one.
        self.assertEqual(side_knight.hp.maximum - side_knight.hp.hit_points, 110)

        base = evo_battle()
        base_side = _stand(base, 1, "Knight", 11300, 17000)
        base_target, _ = self._play(base, evolved=False)
        # (The base freeze time is not pinned here: the curated card_data row
        # says 1100 where the shipped IceSpiritsProjectile row says 1200.)
        self.assertEqual(base_target.hp.maximum - base_target.hp.hit_points, 110)
        self.assertEqual(base_side.hp.hit_points, base_side.hp.maximum)
        self.assertEqual(base.evo_g_effects.get(evo.CARD, []) if hasattr(base, "evo_g_effects")
                         else [], [])

    def test_second_freeze_follows_the_target_3050_ms_later(self):
        battle = evo_battle()
        left_behind = _stand(battle, 1, "Knight", 7000, 17000)
        target, _ = self._play(battle)
        impact_ms = battle.time_ms - 50
        first_left = left_behind.hp.hit_points
        crystal = battle.evo_g_effects[evo.CARD][0]
        # The frozen Knight is carried 4000 across (as a push would) before the
        # crystal's hit: the crystal stands on it, not on the impact point.
        while battle.time_ms < impact_ms + 1000:
            battle.step()
        target.entity.x += 4000
        while battle.time_ms <= impact_ms + 3000:
            battle.step()
        self.assertEqual(target.hp.maximum - target.hp.hit_points, 110)
        battle.step()  # the update whose start is the 3000 ms offset
        self.assertEqual(crystal.hits[0][0], impact_ms + 3050)
        self.assertEqual(target.hp.maximum - target.hp.hit_points, 220)
        self.assertEqual(target.stun_until_ms, impact_ms + 3050 + 1100)
        self.assertEqual((crystal.x, crystal.y), (target.entity.x, target.entity.y))
        # The Knight 2000 behind the impact took the first freeze only.
        self.assertEqual(left_behind.hp.hit_points, first_left)
        battle.step()
        self.assertEqual(battle.evo_g_effects[evo.CARD], [])

    def test_crystal_stays_on_the_last_point_when_the_target_dies(self):
        battle = evo_battle()
        target, _ = self._play(battle)
        impact_ms = battle.time_ms - 50
        crystal = battle.evo_g_effects[evo.CARD][0]
        battle.step()
        last = (target.entity.x, target.entity.y)
        battle.on_death(target)
        newcomer = _stand(battle, 1, "Knight", last[0] + 1000, last[1])
        while battle.time_ms <= impact_ms + 3050:
            battle.step()
        self.assertEqual((crystal.x, crystal.y), last)
        self.assertEqual(newcomer.hp.maximum - newcomer.hp.hit_points, 110)
        self.assertEqual(newcomer.stun_until_ms, impact_ms + 3050 + 1100)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["IceSpirits"]
        self.assertEqual(entry["evolved_row"], "IceSpirits_EV1")
        self.assertEqual(entry["cycles"], 2)
        self.assertIs(entry["on_impact"], evo.on_impact)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
