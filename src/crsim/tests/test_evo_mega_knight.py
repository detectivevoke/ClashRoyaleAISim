"""Evo Mega Knight: every second attack is an uppercut (push 4000 home, 900 ms knock, root).

Numbers: the development notes 1.3.2 (MK1-MK3), the 16.635.8 rows in
src/crsim/data/tables/csv_logic__characters__mega_knight_ev1.toml, crforge UppercutRun /
KnockbackRun (tick structure). The battle's evolution runtime dispatches the hooks.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.entity import has_flag
from crsim.evolutions import mega_knight as mk
from crsim.fixedmath import isqrt
from crsim.tests.evo_test_support import evo_battle, deploy_evolved


def _scene(victim="Knight"):
    battle = evo_battle()
    unit = deploy_evolved(battle, mk, 0, 9000, 12000, deploy_ms=0)
    battle._spawn(1, victim, 9000, 13600, level=11, deploy_ms=0)
    return battle, unit, battle.units[-1]


def _run_to_hit(battle, victim, hits):
    """Steps until the victim has taken ``hits`` melee hits; returns the tick of the last."""
    seen = 0
    hp = victim.hp.hit_points
    for _ in range(400):
        tick = battle.tick
        battle.step()
        if victim.hp.hit_points < hp:
            seen += 1
            hp = victim.hp.hit_points
            if seen == hits:
                return tick
    raise AssertionError("only %d hits landed" % seen)


class EvoMegaKnightRows(unittest.TestCase):

    def test_cycles_row_and_base_stats(self):
        battle, unit, _ = _scene()
        self.assertEqual(mk.CYCLES, 1)
        self.assertEqual(unit.card, "MegaKnight")
        self.assertEqual(unit.row, "MegaKnight_EV1")
        self.assertEqual(unit.hp.maximum, 3993)
        self.assertEqual(unit.damage, 268)
        self.assertFalse(unit.hero_form)

    def test_arc_rises_to_the_top_and_falls(self):
        heights, height, counter = [], 0, mk.KNOCK_MS
        while True:
            height = mk.arc(mk.KNOCK_MS, mk.KNOCK_HEIGHT, counter, height)
            heights.append(height)
            if counter <= 0:
                break
            counter -= 50
        self.assertEqual(len(heights), 19)
        self.assertEqual(heights[0], 1687)
        self.assertEqual(max(heights), 8148)          # crforge's 32-bit arc overshoots 8000
        self.assertLess(heights[-1], 0)               # floored at 0 on the body


class EvoMegaKnightUppercut(unittest.TestCase):

    def test_mk1_first_hit_leaves_the_target_second_knocks_it_4000_home(self):
        battle, unit, knight = _scene()
        knight.speed_config.speed = 0       # it stands, so the push alone moves it
        _run_to_hit(battle, knight, 1)
        self.assertEqual(unit.evo_state.uppercuts, 0)
        self.assertFalse(knight.entity.air)
        self.assertFalse(has_flag(unit.entity, "NO_ATTACK"))
        before = (knight.entity.x, knight.entity.y)
        battle2_hp = knight.hp.hit_points
        for _ in range(400):
            tick = battle.tick
            battle.step()
            if knight.hp.hit_points < battle2_hp:
                break
            before = (knight.entity.x, knight.entity.y)
        hit = tick
        self.assertEqual(unit.evo_state.uppercuts, 1)
        _, knock = battle.evo_knocks[knight.id]
        (fx, fy), (tx, ty) = knock.pushed_from, knock.pushed_to
        # crforge PushbackRequest: target = owner + 4000 * d / isqrt(|d|^2), d = owner - point,
        # with the point 50 behind the owner. The short vector's truncated length overshoots:
        # the game's own arithmetic, not an engine error.
        battle_now = (fx, fy)
        self.assertEqual(battle_now, before)
        dx, dy = tx - fx, ty - fy
        self.assertTrue(4000 <= isqrt(dx * dx + dy * dy) <= 4100, (dx, dy))
        self.assertEqual((tx, ty), (7368, 17273))     # from (9000, 13600) toward (3500, 25500)
        self.assertGreater(dy, 0, "toward its own (side 1) towers")
        airborne = [hit] if knight.entity.air else []
        root = []
        held = [hit] if has_flag(unit.entity, "NO_ATTACK") else []
        for _ in range(40):
            tick = battle.tick
            battle.step()
            if knight.entity.air:
                airborne.append(tick)
            if has_flag(knight.entity, "NO_MOVE_ALLOW_ATTRACT"):
                root.append(tick)
            if has_flag(unit.entity, "NO_ATTACK"):
                held.append(tick)
        # FORCE_IS_AIR from the push through the update with 150 ms left: 17 ticks in the air.
        self.assertEqual(airborne, list(range(hit, hit + 17)))
        self.assertEqual(knight.entity.z, 0)
        self.assertFalse(has_flag(knight.entity, "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS"))
        # The 400 ms root, 1000 ms after the knock group starts (tags act the tick after).
        self.assertEqual(root, list(range(hit + 20, hit + 28)))
        # The Mega Knight is held through the 1000 ms follow-up delay while it keeps the target.
        self.assertEqual(held, list(range(hit, hit + 21)))

    def test_mk3_no_damage_while_the_target_is_in_the_air(self):
        battle, unit, knight = _scene()
        hit = _run_to_hit(battle, knight, 2)
        hp = knight.hp.hit_points
        while battle.tick <= hit + 19:
            battle.step()
            self.assertEqual(knight.hp.hit_points, hp)

    def test_every_second_attack_only(self):
        battle, unit, golem = _scene("Golem")
        golem.speed_config.speed = 0
        attacks, counter = 0, unit.evo_state.counter
        for _ in range(300):
            battle.step()
            if unit.evo_state.counter != counter:
                counter = unit.evo_state.counter
                attacks += 1
                self.assertEqual(unit.evo_state.uppercuts, attacks // 2)
        self.assertGreaterEqual(attacks, 4)

    def test_a_building_is_not_uppercut_and_the_mega_knight_is_not_held(self):
        battle = evo_battle()
        unit = deploy_evolved(battle, mk, 0, 9000, 12000, deploy_ms=0)
        battle._spawn(1, "Cannon", 9000, 14000, level=11, deploy_ms=0)
        cannon = battle.units[-1]
        _run_to_hit(battle, cannon, 2)
        self.assertEqual(unit.evo_state.counter, 0)
        self.assertEqual(unit.evo_state.uppercuts, 0)
        battle.step()
        self.assertFalse(has_flag(unit.entity, "NO_ATTACK"))

    def test_a_no_pushback_target_is_not_knocked(self):
        battle, unit, knight = _scene()
        _run_to_hit(battle, knight, 1)
        knight.entity.flags |= knight.entity.flag_bits.no_pushback
        before = None
        hp = knight.hp.hit_points
        for _ in range(400):
            before = (knight.entity.x, knight.entity.y)
            battle.step()
            if knight.hp.hit_points < hp:
                break
        battle.step()
        self.assertFalse(knight.entity.air)
        self.assertFalse(has_flag(unit.entity, "NO_ATTACK"))


class EvoMegaKnightDeploy(unittest.TestCase):

    # MegaKnight_EV1_appear is EXT of MegaKnightAppear (base 168), so the evolved splash is the
    # base one: 430 at level 11 (CONTENT_PLAN 1.3.2; wiki Special Damage). Written as an
    # expectedFailure against 8fbaa77 (engine dealt 218); main now deals 430, marker removed.
    def test_mk2_deploy_splash_is_430(self):
        battle = evo_battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8), levels=(11, 11))
        side = battle.sides[0]
        side.elixir = 100000
        index = battle._deck_index(0, "MegaKnight")
        side.hand.slots[0] = index
        side.deck[index].cost = battle._cost("MegaKnight")
        battle._spawn(1, "Knight", 9000, 9500, level=11, deploy_ms=200000)
        knight = battle.units[-1]
        battle.play_card(0, "MegaKnight", 9000, 8000)
        for _ in range(60):
            battle.step()
            if knight.hp.hit_points < knight.hp.maximum:
                break
        self.assertEqual(knight.hp.maximum - knight.hp.hit_points, 430)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
