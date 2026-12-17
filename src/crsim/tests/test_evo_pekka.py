"""Evolved P.E.K.K.A: a kill heals it after the soul's 700 ms flight, by the victim's row hit
points at level 11 (below 990 / below 1990 / more: 168 / 320 / 606 at level 11), with over-heal
to 150% of maximum. Rows: data/tables/csv_logic__characters__pekka_ev1.toml. crforge
BattlePekkaEvoTest holds the same tiers and the 700/50-step delay."""

import unittest

from evo_test_support import evo_battle, MID_X, hold, spawn

from crsim.evolutions import pekka as evo


class Registry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **kwargs):
        self.entries[card] = kwargs


class PekkaEvoRulesTest(unittest.TestCase):
    def test_constants_match_the_rows(self):
        self.assertEqual(evo.CYCLES, 1)
        self.assertEqual(evo.EVOLVED_ROW, "Pekka_EV1")
        self.assertEqual(evo.SOUL_FLIGHT_MS, 700)
        self.assertEqual(evo.OVER_HEAL_PERCENT, 150)

    def test_tier_bounds(self):
        self.assertEqual(evo.heal_tier(989)[0], "PekkaEV1_HealMin")
        self.assertEqual(evo.heal_tier(990)[0], "PekkaEV1_HealMed")
        self.assertEqual(evo.heal_tier(1989)[0], "PekkaEV1_HealMed")
        self.assertEqual(evo.heal_tier(1990)[0], "PekkaEV1_HealMax")

    def test_victims_read_by_row_at_level_11(self):
        battle = evo_battle()
        knight = spawn(battle, 1, "Knight", MID_X, 15000, level=9)
        skeleton = spawn(battle, 1, "Skeleton", MID_X, 15000)
        giant = spawn(battle, 1, "Giant", MID_X, 15000)
        # The row's level-11 value whatever level the victim was played at.
        self.assertEqual(evo.victim_context_hitpoints(knight), (1766, 0))
        self.assertEqual(evo.victim_context_hitpoints(skeleton)[0], 81)
        self.assertEqual(evo.victim_context_hitpoints(giant)[0], 3968)
        tower = [u for u in battle.units if u.kind == "princess"][0]
        self.assertEqual(evo.victim_context_hitpoints(tower)[0], 3052)

    def test_heal_amounts_at_level_11(self):
        battle = evo_battle()
        pekka = spawn(battle, 0, "Pekka", MID_X, 13000, level=11)
        self.assertEqual([evo.heal_amount(pekka, t[2]) for t in evo.TIERS], [430, 819, 1551])
        # Re-pinned from 168 / 320 / 606: the real game heals 430 / 819 / 1551 at level 11
        # (Supercell Feb 2026); the module now scales the heal as the game does.

    def test_register(self):
        registry = Registry()
        evo.register(registry)
        self.assertEqual(registry.entries["Pekka"]["cycles"], 1)
        self.assertIs(registry.entries["Pekka"]["on_kill"], evo.on_kill)


class PekkaEvoBattleTest(unittest.TestCase):
    def _scene(self, victim_card):
        battle = evo_battle()
        pekka = spawn(battle, 0, "Pekka", MID_X, 13000, level=11)
        battle.evolution.adopt(pekka, evo.CARD)
        victim = spawn(battle, 1, victim_card, MID_X, 15000, level=11)
        hold(victim)
        self.kill_times = []

        # The battle hands the kill to the module's on_kill itself; record its time.
        deal = pekka.hit_queries.deal_damage

        def dealt(target, damage, hit_id, direction_x, direction_y):
            victim = battle.view_unit(target) if target is not None else None
            alive = victim is not None and not victim.dead
            deal(target, damage, hit_id, direction_x, direction_y)
            if alive and victim.dead:
                self.kill_times.append(battle.time_ms)

        pekka.hit_queries.deal_damage = dealt
        return battle, pekka, victim

    def _kill(self, battle, victim):
        for _ in range(400):
            if victim.dead:
                return battle.time_ms
            battle.step()
        self.fail("victim not killed")

    def test_skeleton_kill_gives_the_least_heal_after_the_flight(self):
        battle, pekka, victim = self._scene("Skeleton")
        self._kill(battle, victim)
        killed_ms = self.kill_times[0]
        maximum = pekka.hp.maximum
        self.assertEqual(pekka.hp.hit_points, maximum)
        seen_ms = None
        for _ in range(40):
            battle.step()
            if evo.carried_buff(pekka) == "PekkaEV1_HealMin":
                seen_ms = battle.time_ms
                break
        self.assertEqual(seen_ms - killed_ms, evo.SOUL_FLIGHT_MS)
        battle.step()
        # Full P.E.K.K.A over-heals by the one 430 heal (cap 150% of maximum; was 168, re-pinned
        # to the real game's 430 at level 11).
        self.assertEqual(pekka.hp.hit_points, maximum + 430)

    def test_knight_kill_gives_the_middle_heal(self):
        battle, pekka, victim = self._scene("Knight")
        self._kill(battle, victim)
        names = set()
        for _ in range(20):
            battle.step()
            names.add(evo.carried_buff(pekka))
        self.assertIn("PekkaEV1_HealMed", names)
        self.assertNotIn("PekkaEV1_HealMin", names)
        self.assertNotIn("PekkaEV1_HealMax", names)

    def test_overheal_capped_at_150_percent(self):
        battle = evo_battle()
        pekka = spawn(battle, 0, "Pekka", MID_X, 13000, level=11)
        battle.time_ms = 0
        pekka.hp.hit_points = pekka.hp.maximum * 3 // 2 - 100
        state = evo._state(pekka)
        state["heals"].append((0, 606))
        evo.on_tick(battle, pekka)
        self.assertEqual(pekka.hp.hit_points, pekka.hp.maximum * 3 // 2)

    def test_dead_pekka_drops_its_souls(self):
        battle, pekka, victim = self._scene("Skeleton")
        self._kill(battle, victim)
        battle.on_death(pekka)
        battle.step()
        self.assertEqual(evo._state(pekka)["souls"], [])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
