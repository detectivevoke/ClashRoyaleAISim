"""Evolved Wall Breakers: a kill leaves a runner (Wallbreaker_mini) and a
barrel blast (192, r 2000, 96 to crown towers at level 11); its own attack on
a building leaves nothing (src/crsim/evolutions/wall_breakers.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import UnitDamageQueries  # noqa: E402
from crsim.combat import DamageApplication  # noqa: E402
from crsim.evolutions import wall_breakers  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, still, tower, run  # noqa: E402

LEVEL = 11


def scene(x, y, freeze=False):
    battle = evo_battle(decks=(("Wallbreakers",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    breaker = evo.spawn_unit(battle, 0, "Wallbreaker", x, y, LEVEL, deploy_ms=0)
    if freeze:
        still(breaker)
    battle.evolution.adopt(breaker, wall_breakers.CARD)
    return battle, breaker


def kill(battle, unit):
    attacker = battle.find_king(1)
    result = DamageApplication.damage(unit.hp, 100000, 0, 0, 0,
                                      UnitDamageQueries(unit, attacker, battle._new_id()))
    if result.died:
        battle.on_death(unit)


def runners(battle, side=0):
    return [u for u in battle.units if u.card == "Wallbreaker_mini" and u.side == side
            and not u.dead]


class WallBreakersEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(wall_breakers.CYCLES, 2)
        self.assertEqual((wall_breakers.BARREL_DAMAGE, wall_breakers.BARREL_RADIUS,
                          wall_breakers.BARREL_CROWN_PERCENT), (75, 2000, -50))
        self.assertEqual(wall_breakers.barrel_damage_at(11), 192)

    def test_level_eleven_body(self):
        _, breaker = scene(14500, 19000)
        self.assertEqual((breaker.hp.hit_points, breaker.row), (330, "Wallbreaker_EV1"))


class WallBreakersKilledTest(unittest.TestCase):
    def test_a_kill_leaves_a_runner_and_the_barrel_blast(self):
        battle, breaker = scene(9000, 16000, freeze=True)
        near = still(evo.spawn_unit(battle, 1, "Knight", 9000, 17500, LEVEL, deploy_ms=0))
        far = still(evo.spawn_unit(battle, 1, "Knight", 9000, 19000, LEVEL, deploy_ms=0))
        friend = still(evo.spawn_unit(battle, 0, "Knight", 10000, 16000, LEVEL, deploy_ms=0))
        hp = (near.hp.hit_points, far.hp.hit_points, friend.hp.hit_points)
        kill(battle, breaker)
        made = runners(battle)
        self.assertEqual(len(made), 1)
        runner = made[0]
        self.assertEqual((runner.entity.x, runner.entity.y), (9000, 16000))
        self.assertEqual(runner.hp.hit_points, 163)
        self.assertTrue(runner.kamikaze)
        self.assertTrue(runner.config.target_only_buildings)
        run(battle, 2)
        self.assertEqual(hp[0] - near.hp.hit_points, 192)
        self.assertEqual(far.hp.hit_points, hp[1])
        self.assertEqual(friend.hp.hit_points, hp[2])

    def test_the_barrel_hits_a_crown_tower_for_half(self):
        battle, breaker = scene(14500, 24000, freeze=True)
        right = tower(battle, 1, "right")
        before = right.hp.hit_points
        kill(battle, breaker)
        run(battle, 2)
        self.assertEqual(before - right.hp.hit_points, 96)

    def test_the_runner_goes_on_to_blow_up_on_a_tower(self):
        battle, breaker = scene(14500, 19000, freeze=True)
        right = tower(battle, 1, "right")
        kill(battle, breaker)
        runner = runners(battle)[0]
        before = right.hp.hit_points
        for _ in range(300):
            battle.step()
            if runner.dead:
                break
        self.assertTrue(runner.dead)
        run(battle, 20)  # its bomb is a projectile still in flight
        # The runner's WallbreakerMiniProjectile: 72 base, 184 at level 11.
        self.assertEqual(before - right.hp.hit_points, 184)

    def test_its_own_attack_on_a_tower_leaves_nothing(self):
        battle, breaker = scene(14500, 22000)
        right = tower(battle, 1, "right")
        before = right.hp.hit_points
        for _ in range(300):
            battle.step()
            if breaker.dead:
                break
        run(battle, 20)
        self.assertTrue(breaker.dead)
        self.assertEqual(before - right.hp.hit_points, 302)
        self.assertEqual(runners(battle), [])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
