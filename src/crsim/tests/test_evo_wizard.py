"""Evolved Wizard: shield 176 at level 11, a 3000-radius blast of 281 with a
3000 push when it breaks (src/crsim/evolutions/wizard.py for sources)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import UnitDamageQueries  # noqa: E402
from crsim.combat import DamageApplication  # noqa: E402
from crsim.evolutions import wizard  # noqa: E402
from crsim.evolutions import _evo_i_support as evo  # noqa: E402
from crsim.tests.evo_test_support import evo_battle, silence_towers, still, run  # noqa: E402

LEVEL = 11


def hit(battle, victim, attacker, amount):
    result = DamageApplication.damage(victim.hp, amount, 0, 0, 0,
                                      UnitDamageQueries(victim, attacker, battle._new_id()))
    if result.died:
        battle.on_death(victim)


def scene():
    battle = evo_battle(decks=(("Wizard",) * 8, ("Knight",) * 8))
    silence_towers(battle)
    wiz = still(evo.spawn_unit(battle, 0, "Wizard", 3500, 12000, LEVEL, deploy_ms=0))
    battle.evolution.adopt(wiz, wizard.CARD)
    return battle, wiz


class WizardEvoRowTest(unittest.TestCase):
    def test_shipped_numbers(self):
        self.assertEqual(wizard.CYCLES, 1)
        self.assertEqual((wizard.SHIELD_HITPOINTS, wizard.BLAST_DAMAGE,
                          wizard.BLAST_RADIUS, wizard.BLAST_PUSHBACK), (69, 110, 3000, 3000))

    def test_level_eleven_shield_and_blast(self):
        # 176 is the real game's level-11 shield after the 192 -> 176 nerf.
        self.assertEqual(wizard.shield_at(11), 176)
        self.assertEqual(wizard.shield_at(1), 69)
        self.assertEqual(wizard.blast_damage_at(11), 281)

    def test_deploy_puts_the_shield_on_and_keeps_the_card(self):
        _, wiz = scene()
        self.assertEqual((wiz.hp.shield, wiz.hp.shield_maximum), (176, 176))
        self.assertEqual(wiz.hp.hit_points, 755)
        self.assertEqual((wiz.card, wiz.row), ("Wizard", "Wizard_EV1"))


class WizardShieldBlastTest(unittest.TestCase):
    def test_a_hit_short_of_the_shield_blasts_nothing(self):
        battle, wiz = scene()
        knight = still(evo.spawn_unit(battle, 1, "Knight", 3500, 14000, LEVEL, deploy_ms=0))
        before = knight.hp.hit_points
        hit(battle, wiz, knight, 175)
        run(battle, 3)
        self.assertEqual(wiz.hp.shield, 1)
        self.assertEqual(knight.hp.hit_points, before)

    def test_the_break_blasts_and_pushes_enemies_inside_three_tiles_only(self):
        battle, wiz = scene()
        near = still(evo.spawn_unit(battle, 1, "Knight", 3500, 14000, LEVEL, deploy_ms=0))
        far = still(evo.spawn_unit(battle, 1, "Knight", 3500, 16500, LEVEL, deploy_ms=0))
        friend = still(evo.spawn_unit(battle, 0, "Knight", 4500, 12000, LEVEL, deploy_ms=0))
        hp_near, hp_far, hp_friend = (near.hp.hit_points, far.hp.hit_points,
                                      friend.hp.hit_points)
        wiz_hp = wiz.hp.hit_points
        hit(battle, wiz, near, 500)
        # The excess past the shield is lost (crforge BattleShieldLostTest).
        self.assertEqual((wiz.hp.shield, wiz.hp.hit_points), (0, wiz_hp))
        y_before = near.entity.y
        battle.step()
        self.assertEqual(hp_near - near.hp.hit_points, 281)
        self.assertEqual(far.hp.hit_points, hp_far)
        self.assertEqual(friend.hp.hit_points, hp_friend)
        # Pushed straight away from the Wizard by the row's 3000.
        self.assertGreaterEqual(near.entity.y - y_before, 2900)
        # Once: later ticks blast nothing more.
        run(battle, 10)
        self.assertEqual(hp_near - near.hp.hit_points, 281)

    def test_a_kill_with_the_shield_up_only_breaks_it_and_still_blasts(self):
        battle, wiz = scene()
        near = still(evo.spawn_unit(battle, 1, "Knight", 3500, 14000, LEVEL, deploy_ms=0))
        hp_near = near.hp.hit_points
        hit(battle, wiz, near, 100000)
        self.assertFalse(wiz.dead)
        battle.step()
        self.assertEqual(hp_near - near.hp.hit_points, 281)

    def test_an_attacking_knight_breaks_the_shield_in_battle(self):
        battle, wiz = scene()
        knight = evo.spawn_unit(battle, 1, "Knight", 3500, 14500, LEVEL, deploy_ms=0)
        start = knight.hp.hit_points
        blasted = None
        for tick in range(200):
            battle.step()
            if blasted is None and start - knight.hp.hit_points >= 281:
                blasted = tick
        self.assertIsNotNone(blasted, "the Knight's hits break the shield and take the blast")


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
