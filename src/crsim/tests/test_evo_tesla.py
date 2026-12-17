# Evolved Tesla: the expanding stun ring.
#
# Real game: on deploy and on each resurface a pulse grows to 6 tiles over 1.5 s, hitting
# each enemy once for 148 (53 to crown towers) and a 0.5 s stun (Supercell May 2026 notes,
# Pulse Damage 174 -> 148; RoyaleAPI Tesla Evolution March 2024). Rows:
# data/tables/csv_logic__characters__tesla_ev1.toml. The reach ticks are crforge
# BattleBuildingEvoTest.theRingReachesByDistance / aCrownTowerTakesItsOwnDamage @ 1f4243c4.
#
# The geometry tests drive the ring by hand (units stand still); the battle test spawns
# Tesla_EV1 in the real Battle, whose evolution runtime calls the hooks
#.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import TICK_MS, Battle
from crsim.evolutions import tesla as evo


def place(battle, side, card, x, y):
    battle._spawn(side, card, x, y, level=11)
    return battle.units[-1]


def advance(battle, ticks):
    """Ticks the ring alone: the battle clock moves, nothing else does."""
    for _ in range(ticks):
        battle.tick += 1
        battle.time_ms = battle.tick * TICK_MS
        evo.tick_rings(battle)


class RadiusTest(unittest.TestCase):
    def test_the_radius_grows_from_1_to_6000_over_1500_ms(self):
        self.assertEqual(evo.radius_now(1500), 1)
        self.assertEqual(evo.radius_now(1100), 1601)   # update 8
        self.assertEqual(evo.radius_now(750), 3001)    # update 15
        self.assertEqual(evo.radius_now(500), 4001)    # update 20
        self.assertEqual(evo.radius_now(0), 6000)
        self.assertEqual(evo.radius_now(-50), 6000)

    def test_the_rows_numbers_at_level_11(self):
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 9000, 16000)
        ring = evo.AppearRing(battle, tesla)
        self.assertEqual(ring.damage(False), 148)
        self.assertEqual(ring.damage(True), 53)
        self.assertEqual(evo.CYCLES, 2)
        self.assertEqual(evo.EVOLVED_ROW, "Tesla_EV1")


class RingReachTest(unittest.TestCase):
    def test_ts1_the_ring_reaches_each_enemy_once_by_distance(self):
        # crforge theRingReachesByDistance: E1 8, M 15, C 20, C2 17, E4 21, E2 28.
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 9000, 16000)
        units = {
            "E1": place(battle, 1, "Knight", 9000, 18000),
            "M": place(battle, 1, "Minion", 12500, 16000),
            "C": place(battle, 1, "Cannon", 9000, 11500),
            "E2": place(battle, 1, "Knight", 15000, 16000),
            "E3": place(battle, 1, "Knight", 9000, 22600),
            "F": place(battle, 0, "Knight", 9000, 14500),
            "E4": place(battle, 1, "Knight", 4499, 16000),
            "C2": place(battle, 1, "Cannon", 12000, 19000),
        }
        ring = evo.on_deploy(battle, tesla)
        advance(battle, 45)
        reached = {name: ring.reached[u.id] for name, u in units.items()
                   if u.id in ring.reached}
        self.assertEqual(reached, {"E1": 8, "M": 15, "C": 20, "C2": 17, "E4": 21, "E2": 28})
        self.assertEqual(evo.rings(battle), [])

    def test_ts2_a_reached_knight_takes_148_and_is_stunned_500_ms(self):
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 9000, 16000)
        knight = place(battle, 1, "Knight", 9000, 18000)
        full = knight.hp.hit_points
        evo.on_deploy(battle, tesla)
        advance(battle, 8)
        self.assertEqual(knight.hp.hit_points, full)      # reached, not yet hit
        advance(battle, 1)
        self.assertEqual(knight.hp.hit_points, full - 148)
        self.assertEqual(knight.stun_until_ms, 9 * TICK_MS + 500)
        advance(battle, 30)
        self.assertEqual(knight.hp.hit_points, full - 148)  # once only

    def test_ts3_a_princess_tower_takes_53_and_is_stunned_ten_ticks(self):
        # crforge aCrownTowerTakesItsOwnDamage: reached on 20, 53 on 21, stunned 21..30.
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 3500, 20500)
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
                 and u.entity.x == 3500][0]
        full = tower.hp.hit_points
        ring = evo.on_deploy(battle, tesla)
        advance(battle, 20)
        self.assertEqual(ring.reached, {tower.id: 20})
        self.assertEqual(tower.hp.hit_points, full)
        advance(battle, 1)
        self.assertEqual(full - tower.hp.hit_points, 53)
        stunned = [t for t in range(21, 33) if tower.stun_until_ms > t * TICK_MS]
        self.assertEqual(stunned, list(range(21, 31)))

    def test_a_friend_is_never_hit(self):
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 9000, 16000)
        friend = place(battle, 0, "Knight", 9000, 14500)
        full = friend.hp.hit_points
        ring = evo.on_deploy(battle, tesla)
        advance(battle, 40)
        self.assertNotIn(friend.id, ring.reached)
        self.assertEqual(friend.hp.hit_points, full)
        self.assertEqual(friend.stun_until_ms, 0)


class ResurfaceTest(unittest.TestCase):
    def test_ts4_the_ring_fires_again_after_a_hide_and_resurface(self):
        battle = Battle()
        tesla = place(battle, 0, "Tesla", 9000, 16000)
        knight = place(battle, 1, "Knight", 9000, 18000)
        full = knight.hp.hit_points
        evo.on_deploy(battle, tesla)
        advance(battle, 40)
        self.assertEqual(knight.hp.hit_points, full - 148)
        self.assertIsNone(evo.on_tick(battle, tesla))     # still up: nothing
        tesla.hidden = True
        self.assertIsNone(evo.on_tick(battle, tesla))     # hiding: nothing
        tesla.hidden = False
        ring = evo.on_tick(battle, tesla)                 # resurfacing: a new ring
        self.assertIsNotNone(ring)
        advance(battle, 9)
        self.assertEqual(knight.hp.hit_points, full - 296)


class BattleHookTest(unittest.TestCase):
    def test_the_hooked_battle_pulses_on_deploy(self):
        battle = Battle()
        battle._spawn(0, evo.EVOLVED_ROW, 9000, 16000, level=11)
        knight = place(battle, 1, "Knight", 9000, 18000)
        full = knight.hp.hit_points
        for _ in range(9):
            battle.step()
        # The ring was made on tick 0 and reached the Knight on update 8; the buff lands on
        # tick 9, the tenth step.
        self.assertEqual(knight.hp.hit_points, full)
        battle.step()
        self.assertEqual(knight.hp.hit_points, full - 148)
        self.assertGreater(knight.stun_until_ms, battle.time_ms)

    def test_a_plain_tesla_does_not_pulse(self):
        battle = Battle()
        battle._spawn(0, "Tesla", 9000, 16000, level=11)
        knight = place(battle, 1, "Knight", 9000, 18000)
        full = knight.hp.hit_points
        for _ in range(12):
            battle.step()
        self.assertEqual(knight.hp.hit_points, full)
        self.assertEqual(knight.stun_until_ms, 0)


class RegisterTest(unittest.TestCase):
    def test_register_names_the_card_row_cycles_and_hooks(self):
        calls = []

        class Registry:
            def register(self, card, **fields):
                calls.append((card, fields))

        evo.register(Registry())
        self.assertEqual(calls, [("Tesla", {
            "evolved_row": "Tesla_EV1", "cycles": 2, "on_deploy": evo.on_deploy,
            "on_tick": evo.on_tick, "on_battle_tick": evo.tick_rings})])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
