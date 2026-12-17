# Evo Executioner (AxeMan_EV1): strong axe near the thrower, push on the way out.
#
# Real-game numbers from the shipped 16.635.8 rows (axeman_ev1.toml): strong 94
# base (240 at level 11) when the target's edge is within 2500 of the axe's start,
# else 70 base (179); a strong hit in the first 750 ms (half PingpongVisualTime)
# pushes the target 1000 away from the start. crforge ExecutionerRun.java.
# See src/crsim/evolutions/executioner.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import executioner as ex
from crsim.evolutions._evo_f_kit import tick_effects

HOLD = 200000
X, Y = 9000, 19000  # past the river, out of every tower's reach; pushes stay on land


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


class EvoExecutionerTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.exe = ex.spawn(self.battle, 0, X, Y, wait_ms=HOLD)

    def knight(self, dy, **kwargs):
        return _spawn(self.battle, 1, "Knight", X, Y + dy, wait_ms=HOLD, **kwargs)

    def test_constants(self):
        self.assertEqual(ex.CYCLES, 1)
        self.assertEqual(ex.hit_damage(11, 0, 0, self.knight(5000)), 179)
        self.assertEqual(ex.hit_damage(11, X, Y, self.knight(2000)), 240)

    def test_strong_edge_rule(self):
        # A Knight's radius is 500: centre 2999 away is edge 2499 (strong), 3000 is
        # edge 2500 (not strong: the rule is strictly below 2500).
        near = self.knight(2999)
        edge = _spawn(self.battle, 1, "Knight", X + 3000, Y, wait_ms=HOLD)
        self.assertTrue(ex.is_strong(X, Y, near))
        self.assertFalse(ex.is_strong(X, Y, edge))

    def test_strong_hit_on_the_way_out_pushes_1000(self):
        near = self.knight(2000)
        before = near.hp.hit_points
        amount, strong = ex.strike(self.battle, self.exe, 11, X, Y, near, 0)
        self.assertTrue(strong)
        self.assertEqual(amount, 240)
        self.assertEqual(before - near.hp.hit_points, 240)
        self.assertEqual((near.entity.x, near.entity.y), (X, Y + 3000))

    def test_strong_hit_on_the_way_back_does_not_push(self):
        near = self.knight(2000)
        ex.strike(self.battle, self.exe, 11, X, Y, near, 750)
        self.assertEqual((near.entity.x, near.entity.y), (X, Y + 2000))

    def test_plain_hit_does_not_push(self):
        far = self.knight(4000)
        amount, strong = ex.strike(self.battle, self.exe, 11, X, Y, far, 0)
        self.assertFalse(strong)
        self.assertEqual(amount, 179)
        self.assertEqual((far.entity.x, far.entity.y), (X, Y + 4000))

    def test_a_thrown_axe_hits_each_enemy_once_each_way(self):
        near = self.knight(2000)
        far = self.knight(4000)
        axe = ex.on_attack(self.battle, self.exe, far)
        _run(self.battle, 2000)
        self.assertTrue(axe.done)
        by_victim = {}
        for _, victim, damage, strong, leg in axe.log:
            by_victim.setdefault(victim, []).append((leg, damage, strong))
        # The near Knight takes a strong hit going out, is pushed to 3000, and the
        # axe coming back meets it again; there its edge is 2500: a plain hit.
        self.assertEqual(by_victim[near.id], [("out", 240, True), ("back", 179, False)])
        self.assertEqual(by_victim[far.id], [("out", 179, False), ("back", 179, False)])

    def test_heavy_unit_ignoring_pushback_is_not_pushed(self):
        golem = _spawn(self.battle, 1, "Giant", X, Y + 2000, wait_ms=HOLD)
        ex.strike(self.battle, self.exe, 11, X, Y, golem, 0)
        self.assertEqual((golem.entity.x, golem.entity.y), (X, Y + 2000))


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
