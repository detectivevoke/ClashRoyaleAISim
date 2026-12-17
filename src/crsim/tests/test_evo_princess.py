"""Evolved Princess: volleys go icy, plain, icy, plain; the icy arrow (radius 3000) slows its
victims 30% for 1000 ms and leaves a 5500 ms, radius 3000 area re-applying the slow every 300 ms
(capped to the area's end). Rows: data/tables/csv_logic__characters__princess_ev1.toml,
ice_wizard.toml (IceWizardSlowDown); crforge PrincessEvolutionTest."""

import unittest

from evo_test_support import evo_battle, MID_X, hold, spawn

from crsim.evolutions import princess as evo


class PrincessEvoRulesTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((evo.CYCLES, evo.EVOLVED_ROW), (2, "Princess_EV1"))

    def test_volleys_alternate_icy_first(self):
        battle = evo_battle()
        princess = spawn(battle, 0, "Princess", MID_X, 12000, level=11)
        battle.evolution.adopt(princess, evo.CARD)
        firsts = []
        for _ in range(4):
            firsts.append(evo.on_starting_attack(battle, princess))
            evo.on_attack(battle, princess)
            for _ in range(60):  # 3000 ms hit speed
                battle.time_ms += 50
                evo.on_tick(battle, princess)
        icy, plain = "Princess_EV1_FreezeProjectile", "Princess_EV1_Projectile"
        self.assertEqual(firsts, [icy, plain, icy, plain])

    def test_reselect_50_ms_after_the_arrow(self):
        battle = evo_battle()
        princess = spawn(battle, 0, "Princess", MID_X, 12000, level=11)
        battle.evolution.adopt(princess, evo.CARD)
        evo.on_starting_attack(battle, princess)
        evo.on_attack(battle, princess)
        self.assertEqual(evo.current_first_arrow(princess), "Princess_EV1_FreezeProjectile")
        battle.time_ms += 50
        evo.on_tick(battle, princess)
        self.assertEqual(evo.current_first_arrow(princess), "Princess_EV1_Projectile")

    def test_arrow_numbers(self):
        battle = evo_battle()
        princess = spawn(battle, 0, "Princess", MID_X, 12000, level=11)
        self.assertEqual(evo.arrow_damage(princess), 168)
        self.assertEqual((evo.arrow_radius(evo.SPECIAL), evo.arrow_radius(evo.PLAIN)), (3000, 2000))


class PrincessEvoFreezeTest(unittest.TestCase):
    def _scene(self):
        battle = evo_battle()
        princess = spawn(battle, 0, "Princess", MID_X, 10000, level=11)
        battle.evolution.adopt(princess, evo.CARD)
        near = spawn(battle, 1, "Knight", MID_X, 15000, level=11)
        edge = spawn(battle, 1, "Knight", MID_X + 3200, 15000, level=11)  # r 500 overlaps 3000
        far = spawn(battle, 1, "Knight", MID_X + 4000, 15000, level=11)
        own = spawn(battle, 0, "Knight", MID_X, 15500, level=11)
        for unit in (near, edge, far, own):
            hold(unit)
        return battle, princess, near, edge, far, own

    def test_impact_slows_the_radius_for_1000_ms(self):
        battle, princess, near, edge, far, own = self._scene()
        battle.time_ms = 1000
        evo.on_freeze_impact(battle, princess, MID_X, 15000)
        self.assertAlmostEqual(near.status_multiplier(), 0.7)
        self.assertAlmostEqual(near.attack_multiplier(), 0.7)
        self.assertAlmostEqual(edge.status_multiplier(), 0.7)
        self.assertEqual(far.status_multiplier(), 1.0)
        self.assertEqual(own.status_multiplier(), 1.0)

    def test_area_keeps_slowing_for_5500_ms(self):
        battle, princess, near, *_ = self._scene()
        battle.time_ms = 1000
        evo.on_freeze_impact(battle, princess, MID_X, 15000)
        while battle.time_ms < 1000 + 5500 - 50:
            battle.time_ms += 50
            evo.on_tick(battle, princess)
            self.assertAlmostEqual(near.status_multiplier(), 0.7, msg=battle.time_ms)
        # The last application at 6400 is capped to the area's end (6500).
        self.assertEqual(near.status_buffs["IceWizardSlowDown"][0], 6500)
        battle.time_ms = 6550
        evo.on_tick(battle, princess)
        self.assertEqual(near.status_multiplier(), 1.0)
        self.assertEqual(evo._state(princess)["areas"], [])

    def test_real_battle_volleys_follow_the_count(self):
        battle = evo_battle()
        princess = spawn(battle, 0, "Princess", MID_X, 10000, level=11)
        battle.evolution.adopt(princess, evo.CARD)
        golem = spawn(battle, 1, "Golem", MID_X, 17000, level=11)
        hold(golem)
        launches = []

        attack = princess.hit_queries.run_attack_action

        def on_attack(target):
            # Recorded before the battle hands the attack to the module's on_attack.
            launches.append(evo.current_first_arrow(princess))
            attack(target)

        # The engine makes one launch call a volley (3000 ms apart); the entry it records is
        # the one the 50 ms re-selection after the previous volley left.
        princess.hit_queries.run_attack_action = on_attack
        for _ in range(500):
            battle.step()
        self.assertGreaterEqual(len(launches), 4)
        icy, plain = "Princess_EV1_FreezeProjectile", "Princess_EV1_Projectile"
        self.assertEqual(launches[:4], [icy, plain, icy, plain])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
