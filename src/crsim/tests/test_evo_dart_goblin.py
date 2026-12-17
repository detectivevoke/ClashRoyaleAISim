# Evo Dart Goblin (BlowdartGoblin_EV1): the stacking poison.
#
# Real-game numbers from the shipped 16.635.8 rows (blowdart_goblin_evo.toml):
# darts 1, 4 and 7 are special and raise the poison to stacks 1-3; a poison
# cloud (r 1500) on the target at the first hit and every 1000 ms after, for
# the target's life (3000 ms after the last dart on a crown tower); the poison
# deals 25/50/120 base a second (64/128/307 at level 11), 25% on a crown tower.
# crforge BlowdartDartSelectRun / BlowdartControllerRun / BlowdartDamageRun.
# See src/crsim/evolutions/dart_goblin.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import dart_goblin as dg
from crsim.evolutions._evo_f_kit import tick_effects

HOLD = 200000
X, Y = 9000, 20000


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


class EvoDartGoblinTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.goblin = dg.spawn(self.battle, 0, X, 13000, wait_ms=HOLD)
        self.target = _spawn(self.battle, 1, "Golem", X, Y, wait_ms=HOLD)

    def throw(self, n=1, target=None):
        target = target or self.target
        picks = []
        for _ in range(n):
            picks.append(dg.select_projectile(self.battle, self.goblin, target))
            dg.on_dart_hit(self.battle, self.goblin, target)
        return picks

    def poison_run(self, victim=None):
        victim = victim or self.target
        return self.battle.evo_dart_poison.get((victim.id, self.goblin.id))

    def test_constants(self):
        self.assertEqual(dg.CYCLES, 2)
        self.assertEqual([dg.poison_amount(11, i, self.target) for i in range(3)], [64, 128, 307])

    def test_darts_1_4_7_are_special_and_raise_the_stack(self):
        picks = self.throw(9)
        special = [i + 1 for i, p in enumerate(picks) if p == dg.SPECIAL_PROJECTILE]
        self.assertEqual(special, [1, 4, 7])
        controller = dg.controller_on(self.battle, self.target, self.goblin)
        self.assertTrue(controller.maxed)
        self.assertEqual(controller.level_index(), 2)

    def test_stack_index_by_dart(self):
        indexes = []
        for _ in range(7):
            self.throw(1)
            indexes.append(dg.controller_on(self.battle, self.target, self.goblin).level_index())
        self.assertEqual(indexes, [0, 0, 0, 1, 1, 1, 2])

    def test_one_dart_poisons_64_a_second_for_the_targets_life(self):
        before = self.target.hp.hit_points
        self.throw(1)
        _run(self.battle, 6000)
        run = self.poison_run()
        self.assertIsNotNone(run)
        amounts = [a for _, a in run.dealt]
        self.assertGreaterEqual(len(amounts), 5)
        self.assertTrue(all(a == 64 for a in amounts))
        # The cloud dropped at the hit (t=0) first hits at 250 ms; the damage run
        # it starts deals on its clock's 1000 ms: t=1250, then every 1000 ms.
        self.assertEqual(run.dealt[0][0], 1250)
        gaps = [b[0] - a[0] for a, b in zip(run.dealt, run.dealt[1:])]
        self.assertTrue(all(g == 1000 for g in gaps))
        self.assertEqual(before - self.target.hp.hit_points, 64 * len(amounts))
        _run(self.battle, 10000)
        self.assertGreaterEqual(len(run.dealt), 15)

    def test_seventh_dart_poisons_307(self):
        self.throw(7)
        _run(self.battle, 3000)
        amounts = [a for _, a in self.poison_run().dealt]
        self.assertEqual(amounts[-1], 307)

    def test_cloud_spreads_to_enemies_within_1500(self):
        near = _spawn(self.battle, 1, "Knight", X + 1999, Y, wait_ms=HOLD)
        far = _spawn(self.battle, 1, "Knight", X + 2000 + 600 + 1, Y, wait_ms=HOLD)
        friend = _spawn(self.battle, 0, "Knight", X, Y + 1000, wait_ms=HOLD)
        self.throw(1)
        _run(self.battle, 2000)
        self.assertIsNotNone(self.poison_run(near))
        self.assertLess(near.hp.hit_points, near.hp.maximum)
        self.assertIsNone(self.poison_run(far))
        self.assertIsNone(self.poison_run(friend))  # its HP is a tower's business here

    def test_crown_tower_takes_a_quarter_and_stops_3000_ms_after_the_last_dart(self):
        tower = [u for u in self.battle.units if u.kind == "princess" and u.side == 1][0]
        self.throw(1, target=tower)
        _run(self.battle, 2000)
        run = self.poison_run(tower)
        self.assertEqual({a for _, a in run.dealt}, {16})
        _run(self.battle, 4000)
        controller = dg.controller_on(self.battle, tower, self.goblin)
        self.assertIsNone(controller)
        self.assertIsNone(self.poison_run(tower))

    def test_poison_ends_with_the_target(self):
        self.throw(1)
        _run(self.battle, 1500)
        self.battle.on_death(self.target)
        _run(self.battle, 2000)
        self.assertIsNone(dg.controller_on(self.battle, self.target, self.goblin))


class TickEffectsTest(unittest.TestCase):
    def test_an_effect_added_during_a_pass_is_kept_and_starts_next_pass(self):
        from crsim.evolutions._evo_f_kit import add_effect
        battle = Battle()
        ticks = []

        class Child:
            def tick(self, battle):
                ticks.append("child")
                return True

        class Parent:
            def tick(self, battle):
                ticks.append("parent")
                add_effect(battle, Child())
                return False

        add_effect(battle, Parent())
        tick_effects(battle)
        self.assertEqual(ticks, ["parent"])
        tick_effects(battle)
        self.assertEqual(ticks, ["parent", "child"])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
