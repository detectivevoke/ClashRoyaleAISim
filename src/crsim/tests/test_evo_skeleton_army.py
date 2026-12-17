"""Evolved Skeleton Army: 15 soldiers and a shielded General (81 + 81 at level
11) behind them; a soldier dying while he lives returns as an untargetable,
undamageable spectral; his death kills the spectrals
(src/crsim/evolutions/skeleton_army.py for sources)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import UnitDamageQueries  # noqa: E402
from crsim.combat import DamageApplication  # noqa: E402
from crsim.entity import has_flag  # noqa: E402
from crsim.evolutions import skeleton_army  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, still, run  # noqa: E402

LEVEL = 11


def scene():
    battle = evo_battle(decks=(("SkeletonArmy",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    army = skeleton_army.deploy(battle, 0, 3500, 10000, LEVEL)
    return battle, army


def kill(battle, unit):
    """Kills through a shield: a kill with the shield up only breaks it."""
    attacker = battle.find_king(1)
    for _ in range(2):
        DamageApplication.kill(unit.hp, UnitDamageQueries(unit, attacker, battle._new_id()))
        if unit.hp.hit_points < 1:
            battle.on_death(unit)
            return


def spectrals(battle):
    return [u for u in battle.units if getattr(u, "_evo_i_role", None) == "spectral"
            and not u.dead]


class SkeletonArmyEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(skeleton_army.CYCLES, 2)
        self.assertEqual((skeleton_army.SOLDIERS, skeleton_army.SUMMON_RADIUS,
                          skeleton_army.GENERAL_OFFSET, skeleton_army.GENERAL_SHIELD,
                          skeleton_army.SPECTRAL_HITPOINTS, skeleton_army.SPECTRAL_SPEED),
                         (15, 400, (0, 1000), 32, 1, 60))

    def test_the_play_makes_fifteen_soldiers_then_the_general_behind(self):
        battle, army = scene()
        self.assertEqual(len(army.soldiers), 15)
        self.assertTrue(all(s.card == "Skeleton" for s in army.soldiers))
        general = army.general
        self.assertIs(battle.units[-1], general)
        # The offset (0, 1000) negated for the bottom side: behind the army.
        self.assertEqual((general.entity.x, general.entity.y), (3500, 9000))
        # RoyaleAPI: the General has 81 HP and an 81 shield at level 11.
        self.assertEqual((general.hp.hit_points, general.hp.shield), (81, 81))
        self.assertEqual(general.damage, 81)
        points = {(s.entity.x, s.entity.y) for s in army.soldiers}
        self.assertGreater(len(points), 10, "spread on the ring, not stacked")


class SkeletonArmySpectralTest(unittest.TestCase):
    def test_a_soldier_killed_while_the_general_lives_leaves_a_spectral(self):
        battle, army = scene()
        run(battle, 25)
        soldier = army.soldiers[3]
        point = (soldier.entity.x, soldier.entity.y)
        kill(battle, soldier)
        made = spectrals(battle)
        self.assertEqual(len(made), 1)
        ghost = made[0]
        self.assertEqual((ghost.entity.x, ghost.entity.y), point)
        self.assertEqual((ghost.side, ghost.hp.hit_points, ghost.speed_config.speed),
                         (0, 1, 60))
        self.assertTrue(has_flag(ghost.entity, "UNTARGETABLE"))
        self.assertTrue(has_flag(ghost.entity, "HIDDEN"))
        # An area hit passes it by.
        king = battle.find_king(1)
        evo.area_hit(battle, king, ghost.entity.x, ghost.entity.y, 1000, 500, 500)
        self.assertEqual(ghost.hp.hit_points, 1)
        self.assertFalse(ghost.dead)

    def test_the_generals_death_kills_every_spectral(self):
        battle, army = scene()
        run(battle, 25)
        for soldier in army.soldiers[:4]:
            kill(battle, soldier)
        self.assertEqual(len(spectrals(battle)), 4)
        kill(battle, army.general)
        self.assertEqual(spectrals(battle), [])
        run(battle, 2)
        self.assertEqual(spectrals(battle), [])

    def test_no_spectral_once_the_general_is_dead(self):
        battle, army = scene()
        run(battle, 25)
        kill(battle, army.general)
        kill(battle, army.soldiers[0])
        self.assertEqual(spectrals(battle), [])

    def test_an_enemy_kills_a_soldier_in_battle_and_a_ghost_returns(self):
        battle, army = scene()
        still(evo.spawn_unit(battle, 1, "Musketeer", 3500, 16000, LEVEL, deploy_ms=0))
        for _ in range(400):
            battle.step()
            if spectrals(battle):
                break
        made = spectrals(battle)
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].side, 0)
        self.assertFalse(army.general.dead)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
