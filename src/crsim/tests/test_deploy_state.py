# Pins the InitialDelay port against the recorded Minions stagger and the
# surrounding rule order in crforge InitialDelay.java @
# 1f4243c4aec474199ba83edc329b651686c350c6.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.deploy import DEPLOYING, WAITING, select


class InitialDelayTest(unittest.TestCase):
    def test_a_row_with_no_deploy_time_starts_nowhere(self):
        self.assertEqual(select(0, 1, 0, 100, 0, False, 0), (-1, -1))
        self.assertEqual(select(2, 3, 0, 100, 0, False, 0), (-1, -1))

    def test_the_first_unit_of_a_staggered_card_deploys_at_once(self):
        # Minions: summonDeployDelay 100 ms. Index 0 has no wait.
        self.assertEqual(select(0, 3, 1000, 100, 0, False, 0), (DEPLOYING, -1))
        self.assertEqual(select(1, 3, 1000, 100, 0, False, 0), (WAITING, 100))
        self.assertEqual(select(2, 3, 1000, 100, 0, False, 0), (WAITING, 200))

    def test_a_listed_character_waits_its_list_entry_first(self):
        # The list entry wins over the index rule.
        self.assertEqual(select(2, 3, 1000, 100, 0, False, 450), (WAITING, 450))
        self.assertEqual(select(0, 3, 1000, 100, 0, False, 450), (WAITING, 450))

    def test_a_building_first_unit_waits_the_card_stagger(self):
        self.assertEqual(select(0, 2, 1000, 300, 0, True, 0), (WAITING, 300))
        self.assertEqual(select(1, 2, 1000, 300, 0, True, 0), (WAITING, 300))

    def test_the_second_group_counts_from_one(self):
        # index 3 is the second unit of a 2-primary card's second group.
        self.assertEqual(select(2, 2, 1000, 0, 500, False, 0), (WAITING, 500))
        self.assertEqual(select(3, 2, 1000, 0, 500, False, 0), (WAITING, 1000))

    def test_the_first_groups_stagger_beats_the_second_groups(self):
        # index 2 is past a primary count of 1, but the summon stagger is checked
        # first and gives 200 ms.
        self.assertEqual(select(2, 1, 1000, 100, 500, False, 0), (WAITING, 200))

    def test_no_stagger_deploys_at_once(self):
        self.assertEqual(select(4, 4, 1000, 0, 0, False, 0), (DEPLOYING, -1))


class PlayTickStaggerTest(unittest.TestCase):
    """All children exist on the play tick; the stagger is a WAITING countdown."""

    def _play(self, card, x, y):
        from crsim.battle import Battle
        battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
        self.assertTrue(battle.play_card(0, card, x, y))
        battle.step()
        return battle

    def test_minions_all_exist_at_the_play_tick_and_two_wait(self):
        battle = self._play("Minions", 9000, 10000)
        minions = [u for u in battle.units if u.card == "Minion"]
        self.assertEqual(len(minions), 3)
        states = sorted(u.entity.state for u in minions)
        # index 0 deploys at once; indices 1 and 2 wait 100 ms and 200 ms.
        self.assertEqual(states, [4, 11, 11])
        waits = sorted(u.wait_countdown for u in minions if u.entity.state == 11)
        # The first tick has already counted 50 ms off each wait.
        self.assertEqual(waits, [50, 150])

    def test_the_minions_formation_radius_falls_back_to_500(self):
        battle = self._play("Minions", 9500, 10500)
        xs = sorted(u.entity.x for u in battle.units if u.card == "Minion")
        ys = sorted(u.entity.y for u in battle.units if u.card == "Minion")
        # Three bodies on a 1000-unit ring widened by Formation's 577/500 rule:
        # 500 * 577 / 500 = 577, not three bodies on one point.  Played on the
        # tile centre (9500, 10500): play_card places through deploy_mask, which
        # snaps a (flying) troop to its tile centre (was aimed at (9000, 10000)).
        self.assertGreater(len(set(zip(xs, ys))), 1)
        for unit in [u for u in battle.units if u.card == "Minion"]:
            distance = math.hypot(unit.entity.x - 9500, unit.entity.y - 10500)
            self.assertAlmostEqual(distance, 577, delta=3)

    def test_goblin_gang_staggers_every_child_after_the_first(self):
        battle = self._play("GoblinGang", 9000, 10000)
        bodies = [u for u in battle.units
                  if u.card in ("Goblin", "SpearGoblin")]
        self.assertEqual(len(bodies), 6)
        waits = sorted(u.wait_countdown for u in bodies if u.entity.state == 11)
        self.assertEqual(len(waits), 5)
        # 100*index minus the first tick, for indices 1..5.
        self.assertEqual(waits, [50, 150, 250, 350, 450])


class DeathSpawnTest(unittest.TestCase):
    """crforge makes death children on the dying tick; deploy time is a countdown."""

    def _death(self, row, x, y):
        from crsim.battle import Battle
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle._spawn(1, row, x, y)
        dying = [u for u in battle.units if u.side == 1 and u.card == row][-1]
        battle.on_death(dying)
        battle.step()
        return battle, dying, [u for u in battle.units
                               if u.side == 1 and u.card != row
                               and u.kind not in ("king", "princess")]

    def test_lava_pups_are_made_on_the_death_tick_and_fly_out(self):
        battle, hound, pups = self._death("LavaHound", 9000, 16000)
        self.assertEqual(len(pups), 6)
        self.assertTrue(all(u.entity.state == 1 for u in pups))  # MOVING
        # The first step already flew them 250 of the 2500-unit ring.
        self.assertTrue(all(u.movement.block_countdown > 0 for u in pups))
        for _ in range(1):
            battle.step()
        for unit in pups:
            distance = math.hypot(unit.entity.x - 9000, unit.entity.y - 16000)
            self.assertGreater(distance, 250)
            self.assertLess(distance, 800)
        # Fly until the budget is spent; the last flight tick lands on the ring.
        for _ in range(20):
            if not any(u.movement.block_countdown for u in pups):
                break
            battle.step()
        for unit in pups:
            distance = math.hypot(unit.entity.x - 9000, unit.entity.y - 16000)
            self.assertAlmostEqual(distance, 2500, delta=150)

    def test_a_battle_ram_barbarian_deploys_for_its_death_deploy_time(self):
        battle, ram, children = self._death("BattleRam", 9000, 16000)
        self.assertEqual(len(children), 2)
        self.assertTrue(all(u.entity.state == 4 for u in children))  # DEPLOYING
        # 1000 ms of deploy, one 50 ms tick already taken.
        self.assertTrue(all(u.deploy_countdown == 950 for u in children))

    def test_a_tombstone_skeleton_walks_at_once(self):
        battle, tomb, children = self._death("Tombstone", 9000, 16000)
        self.assertEqual(len(children), 4)
        self.assertTrue(all(u.entity.state == 1 for u in children))
        self.assertTrue(all(u.deploy_countdown == 0 for u in children))


if __name__ == "__main__":
    unittest.main()
