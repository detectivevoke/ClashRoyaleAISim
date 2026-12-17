"""Evo Lumberjack (RageBarbarian_EV1): death rage, rage damage and the ghost.

The engine hooks are not in battle.py yet; a
test-local Battle subclass installs them. Numbers are level 11 from the shipped
16.635.8 rows (crsim/evolutions/lumberjack.py docstring has the sources).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import TICK_MS, Battle, Unit
from crsim import shared_tables
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import lumberjack as lj

# The evolved rows are added to the shared generated tables at run time
# (crsim/shared_tables.install_row); leave them as this module found them.
setUpModule, tearDownModule = shared_tables.module_fixture()

FREEZE_MS = 200000


def new_battle():
    return evo_battle(decks=(("Lumberjack",) * 8, ("Knight",) * 8))


def body(battle, side, card, x, y, row=None, frozen=False):
    lj.ensure_rows()
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, card,
                row_override=row, deploy_ms=0, wait_ms=FREEZE_MS if frozen else 0)
    unit.hero_form = False
    unit.ability_charges = 0
    battle._register(unit)
    return unit


def evolved(battle, x=9000, y=12000, side=0):
    unit = body(battle, side, "RageBarbarian", x, y, row=lj.EVOLVED_ROW, frozen=True)
    # The battle's evolution runtime dispatches its hooks (the death bottle).
    return battle.evolution.adopt(unit, lj.CARD)


def step(battle, ticks):
    for _ in range(ticks):
        battle.step()


def hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def rage_zones(battle):
    return [z for z in battle.zones if z.card == lj.RAGE_AREA_CARD]


def tower(battle, side, slot):
    return [u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot][0]


class ShippedNumbersTest(unittest.TestCase):
    def test_the_rows_publish_the_real_game_numbers(self):
        n = lj.shipped()
        self.assertEqual(lj.CYCLES, 2)
        self.assertEqual(n["death_area_effect"], "RageBarbarianEvoDummyForSpawn")
        self.assertEqual(n["bottle_deploy_ms"], 500)
        self.assertEqual((n["rage_radius"], n["rage_life_ms"], n["rage_buff_ms"],
                          n["rage_period_ms"]), (3000, 5500, 1000, 300))
        self.assertTrue(n["rage_cap_to_area"])
        self.assertEqual((n["rage_speed_percent"], n["rage_hit_speed_percent"]), (130, 130))
        self.assertEqual((n["rage_damage_base"], n["rage_tower_damage_base"]), (70, 18))
        self.assertEqual(n["ghost_hitpoints"], 1)
        self.assertEqual(n["ghost_crown_percent"], -50)
        self.assertEqual(n["ghost_life_ms"], 5500)
        self.assertIn("Rage", n["ghost_ignores"])

    def test_the_evolved_body_has_the_base_stats(self):
        battle = new_battle()
        evo = evolved(battle)
        base = body(battle, 0, "RageBarbarian", 9000, 10000, frozen=True)
        self.assertEqual(evo.hp.maximum, base.hp.maximum)
        self.assertEqual(evo.damage, 256)
        self.assertEqual(evo.card, "RageBarbarian")
        self.assertEqual(evo.row, "RageBarbarian_EV1")


class DeathRageTest(unittest.TestCase):
    def test_lj1_rage_and_ghost_appear_together_when_the_bottle_breaks(self):
        battle = new_battle()
        evo = evolved(battle)
        x, y = evo.entity.x, evo.entity.y
        died = battle.time_ms
        battle.on_death(evo)
        step(battle, 10)          # the bottle deploys for 500 ms
        self.assertEqual(rage_zones(battle), [])
        self.assertEqual(lj.ghosts(battle), [])
        battle.step()             # the step at death + 500 ms
        self.assertEqual(battle.time_ms - TICK_MS, died + 500)
        zones = rage_zones(battle)
        ghosts = lj.ghosts(battle)
        self.assertEqual(len(zones), 1)
        self.assertEqual(len(ghosts), 1)
        self.assertEqual((zones[0].x, zones[0].y), (x, y))
        ghost = ghosts[0]
        self.assertEqual((ghost.entity.x, ghost.entity.y), (x, y))
        self.assertEqual((ghost.card, ghost.row, ghost.side), ("RageBarbarian", lj.GHOST_ROW, 0))
        self.assertEqual(zones[0].radius, 3000)
        self.assertEqual(zones[0].until_ms, died + 500 + 5500)

    def test_the_rage_hits_enemies_once_for_179(self):
        battle = new_battle()
        evo = evolved(battle)
        near = body(battle, 1, "Knight", 9000, 14000, frozen=True)
        far = body(battle, 1, "Knight", 9000, 16500, frozen=True)
        friend = body(battle, 0, "Knight", 10000, 12000, frozen=True)
        start_near, start_far, start_friend = hp(near), hp(far), hp(friend)
        battle.on_death(evo)
        # Measured as the bottle breaks, before the ghost (deploying 1000 ms)
        # can swing at anyone.
        step(battle, 11)
        self.assertEqual(start_near - hp(near), 179)
        self.assertEqual(start_far - hp(far), 0)
        self.assertEqual(start_friend - hp(friend), 0)

    def test_the_rage_buffs_friends_at_130_percent_but_never_the_ghost(self):
        battle = new_battle()
        evo = evolved(battle)
        friend = body(battle, 0, "Knight", 10000, 12000, frozen=True)
        battle.on_death(evo)
        step(battle, 12)
        ghost = lj.ghosts(battle)[0]
        self.assertAlmostEqual(friend.attack_multiplier(), 1.30)
        self.assertAlmostEqual(friend.status_multiplier(), 1.30)
        for _ in range(40):
            battle.step()
            if ghost.dead:
                break
            self.assertEqual(ghost.attack_multiplier(), 1.0)
            self.assertNotIn("Rage", ghost.status_buffs)

    def test_a_plain_lumberjack_drops_nothing_by_default(self):
        battle = new_battle()
        plain = body(battle, 0, "RageBarbarian", 9000, 12000, frozen=True)
        battle.on_death(plain)
        step(battle, 40)
        self.assertEqual(rage_zones(battle), [])
        self.assertEqual(lj.ghosts(battle), [])

    def test_the_base_bottle_is_available_without_a_ghost(self):
        battle = new_battle()
        plain = body(battle, 0, "RageBarbarian", 9000, 12000, frozen=True)
        plain.dead = True
        lj.on_death(battle, plain, include_base=True)
        step(battle, 12)
        self.assertEqual(len(rage_zones(battle)), 1)
        self.assertEqual(lj.ghosts(battle), [])


class GhostTest(unittest.TestCase):
    def _ghost(self, battle, x=9000, y=12000):
        evo = evolved(battle, x, y)
        battle.on_death(evo)
        step(battle, 11)
        return lj.ghosts(battle)[0]

    def test_lj2_the_ghost_takes_no_damage_and_is_never_targeted(self):
        battle = new_battle()
        ghost = self._ghost(battle)
        enemy = body(battle, 1, "Knight", 9000, 13000)
        start = hp(ghost)
        battle.deal_area_damage(enemy, ghost.entity.x, ghost.entity.y, 2500, 689, 159,
                                battle._new_id(), True, True)
        self.assertEqual(hp(ghost), start)
        self.assertFalse(ghost.dead)
        for _ in range(100):
            battle.step()
            if ghost.dead:
                break
            for unit in battle.units:
                reference = unit.target.reference
                self.assertFalse(reference is not None and reference is ghost.view,
                                 "%s targeted the ghost" % unit.row)

    def test_lj3_the_ghost_is_gone_within_its_5500_ms(self):
        battle = new_battle()
        ghost = self._ghost(battle)
        made = battle.time_ms - TICK_MS
        for _ in range(130):
            battle.step()
            if ghost.dead:
                break
        self.assertTrue(ghost.dead)
        self.assertLessEqual(battle.time_ms - TICK_MS - made, 5450)

    def test_a_ghost_kept_in_rage_dies_with_its_life_controller(self):
        battle = new_battle()
        ghost = self._ghost(battle)
        made = battle.time_ms - TICK_MS
        died = None
        for _ in range(130):
            # A fresh friendly rage under the ghost every step keeps it raged.
            lj.make_rage_area(battle, 0, ghost.entity.x, ghost.entity.y, 11, ghost,
                              1000, 2000, 1000, 300)
            battle.step()
            if ghost.dead:
                died = battle.time_ms - TICK_MS
                break
        self.assertEqual(died - made, 109 * TICK_MS)

    def test_a_ghost_that_leaves_the_rage_dies_when_the_last_rage_lapses(self):
        battle = new_battle()
        ghost = self._ghost(battle)
        zone = rage_zones(battle)[0]
        outside_since = None
        for _ in range(130):
            battle.step()
            if ghost.dead:
                break
            dx = ghost.entity.x - zone.x
            dy = ghost.entity.y - zone.y
            inside = dx * dx + dy * dy <= (zone.radius + ghost.entity.collision_radius) ** 2
            if not inside and outside_since is None:
                outside_since = battle.time_ms - TICK_MS
        self.assertTrue(ghost.dead)
        died = battle.time_ms - TICK_MS
        self.assertIsNotNone(outside_since, "the ghost never left its rage")
        # The last Rage it took lasts at most 1000 ms; the area refreshes every 300.
        self.assertLessEqual(died - outside_since, 1000 + 300)
        self.assertLess(died, zone.until_ms)

    def test_lj4_the_ghost_hits_a_crown_tower_for_128_and_a_troop_for_256(self):
        battle = new_battle()
        princess = tower(battle, 1, "right")
        start = hp(princess)
        ghost = self._ghost(battle, 14500, 23300)
        drops = []
        last = hp(princess)
        for _ in range(110):
            battle.step()
            now = hp(princess)
            if now != last:
                drops.append(last - now)
            last = now
            if ghost.dead:
                break
        # The rage's one hit (46 to a crown tower) came as the bottle broke.
        self.assertEqual(start - (hp(princess) + sum(drops)), 46)
        self.assertTrue(drops)
        self.assertEqual(set(drops), {128})

        battle = new_battle()
        # Out of both side-0 princess towers' reach (9000 from (3500|14500, 6500)).
        ghost = self._ghost(battle, 9000, 13500)
        knight = body(battle, 1, "Knight", 9000, 14700, frozen=True)
        drops = []
        last = hp(knight)
        for _ in range(80):
            battle.step()
            now = hp(knight)
            if now != last:
                drops.append(last - now)
            last = now
            if ghost.dead or knight.dead:
                break
        self.assertTrue(drops)
        self.assertEqual(set(drops), {256})


class RegisterTest(unittest.TestCase):
    def test_register_names_the_card_row_and_hooks(self):
        calls = []

        class Registry:
            def register(self, card, **info):
                calls.append((card, info))

        lj.register(Registry())
        self.assertEqual(len(calls), 1)
        card, info = calls[0]
        self.assertEqual(card, "RageBarbarian")
        self.assertEqual(info["evolved_row"], "RageBarbarian_EV1")
        self.assertEqual(info["cycles"], 2)
        self.assertIs(info["on_death"], lj.on_death)
        self.assertIs(info["on_tick"], lj.on_tick)


if __name__ == "__main__":
    unittest.main()
