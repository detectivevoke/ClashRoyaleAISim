"""Evo Cannon against the 16.635.8 rows, level 11.

The battle is the real Battle: spawning ``Cannon_EV1`` makes the evolved body through the
evolution runtime, which calls ``on_deploy``; ``on_tick`` runs at the start of each step
.

Expected numbers (Common curve, level 11 = x2.56, truncated): bomb 102 -> 261 to troops and
buildings, 21 -> 53 to crown towers; radius 2000; push 1000; bombs land 1100 / 1200 / 1300 ms after
the barrage (22 / 24 / 26 ticks); points = offsets x 500 (crforge CannonBarrageRun TILE = 500).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402
from crsim.evolutions import cannon as evo  # noqa: E402
from crsim.state import MOVING  # noqa: E402


def _battle():
    battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(11, 11))
    for unit in battle.units:  # silence every tower for the whole test
        _silence(unit)
    return battle


def _silence(unit):
    """Holds a unit's fire for good: its tick returns before targeting or attacking."""
    unit.target.targeting_component_active = False
    unit.hold_fire = True
    unit.activation_delay_ms = 10 ** 9


def _place(battle, card, x, y, side=0):
    battle._spawn(side, card, x, y)
    unit = [u for u in battle.units if card in (u.card, u.row)][-1]
    unit.deploy_countdown = 0
    unit.wait_countdown = 0
    unit.entity.state = MOVING
    unit.spawn_count = 0  # switch the live spawner off
    unit.target.targeting_component_active = False
    if unit.speed_config is not None:
        unit.speed_config.speed = 0
    return unit


def _evo_cannon(battle, x, y, side=0):
    cannon = _place(battle, evo.EVOLVED_ROW, x, y, side)  # on_deploy: the barrage
    _silence(cannon)  # only the barrage is under test, not its shots
    return cannon


def _fired(battle):
    return getattr(battle, "evo_cannon_fired", [])


BOTTOM_POINTS = [(1500, 12000), (6500, 12000), (11500, 12000), (16500, 12000),
                 (1000, 19000), (5000, 19000), (9000, 19000), (13000, 19000), (17000, 19000)]


class EvoCannonRows(unittest.TestCase):
    def test_cycles_and_damage(self):
        self.assertEqual(evo.CYCLES, 2)
        self.assertEqual(evo.MANA_COST, 3)
        self.assertEqual(evo.bomb_damage(11), 261)
        self.assertEqual(evo.bomb_crown_damage(11), 53)
        self.assertEqual(evo.BOMB_LIFE_MS, (1300, 1100, 1100, 1300, 1300, 1200, 1100, 1200, 1300))

    def test_cn4_points_for_both_sides(self):
        self.assertEqual(evo.bomb_points(0, 10500), BOTTOM_POINTS)
        # crforge BattleBuildingEvoTest.aTopSideBarrageFallsAheadOfIt: a top Cannon at y 21500.
        self.assertEqual(evo.bomb_points(1, 21500),
                         [(x, 21500 - (y - 10500)) for x, y in BOTTOM_POINTS])
        self.assertEqual(evo.bomb_points(1, 21500)[0], (1500, 20000))
        self.assertEqual(evo.bomb_points(1, 21500)[4], (1000, 13000))

    def test_a_bomb_off_the_arena_ends_the_barrage(self):
        # A top Cannon at y 5000: the first four bombs at 3500, the fifth at -3500 ends it.
        self.assertEqual(evo.bomb_points(1, 5000),
                         [(1500, 3500), (6500, 3500), (11500, 3500), (16500, 3500)])


class EvoCannonBattle(unittest.TestCase):
    def test_cn1_nine_impacts_first_at_1100_ms(self):
        battle = _battle()
        _evo_cannon(battle, 9000, 10500)
        self.assertEqual(len(evo._pending(battle)), 9)
        landed = {}
        for _ in range(30):
            battle.step()
            for bomb in _fired(battle):
                landed.setdefault(bomb["index"], bomb["fired_tick"] * 50)
        self.assertEqual(len(_fired(battle)), 9)
        self.assertEqual(min(landed.values()), 1100)
        self.assertEqual([landed[i] for i in range(9)],
                         [1300, 1100, 1100, 1300, 1300, 1200, 1100, 1200, 1300])
        self.assertEqual([(b["x"], b["y"]) for b in sorted(_fired(battle), key=lambda b: b["index"])],
                         BOTTOM_POINTS)

    def test_cn2_a_knight_under_a_bomb_takes_261_and_is_pushed_1000(self):
        battle = _battle()
        _evo_cannon(battle, 9000, 10500)
        knight = _place(battle, "Knight", 6500, 12500, side=1)  # 500 above bomb 1 (fast)
        for _ in range(22):
            battle.step()
        self.assertEqual(knight.hp.hit_points, 1766)
        battle.step()  # tick 22: 1100 ms
        self.assertEqual(knight.hp.hit_points, 1766 - 261)
        self.assertEqual((knight.entity.x, knight.entity.y), (6500, 13500))
        for _ in range(10):
            battle.step()
        # Pushed out of every other bomb's circle: one hit only.
        self.assertEqual(knight.hp.hit_points, 1766 - 261)

    def test_friends_are_not_hit_and_air_is(self):
        battle = _battle()
        _evo_cannon(battle, 9000, 10500)
        friend = _place(battle, "Knight", 11500, 12000, side=0)
        minion = _place(battle, "MegaMinion", 16500, 12000, side=1)  # air, survives 261
        hp = minion.hp.hit_points
        for _ in range(30):
            battle.step()
        self.assertEqual(friend.hp.hit_points, 1766)
        self.assertEqual(hp - minion.hp.hit_points, 261)

    def test_a_building_is_hit_and_not_pushed(self):
        battle = _battle()
        _evo_cannon(battle, 9000, 10500)
        enemy = _place(battle, "Cannon", 9000, 19000, side=1)  # under bomb 6
        _silence(enemy)
        hp = enemy.hp.hit_points
        for _ in range(30):
            battle.step()
        self.assertEqual(hp - enemy.hp.hit_points, 261)
        self.assertEqual((enemy.entity.x, enemy.entity.y), (9000, 19000))

    def test_cn3_a_crown_tower_takes_53_a_bomb(self):
        battle = _battle()
        tower = [u for u in battle.units if u.side == 1 and u.slot == "left"][0]
        before = tower.hp.hit_points
        _evo_cannon(battle, 9000, 17000)  # the 17-tile row lands on y 25500, the towers' line
        for _ in range(30):
            battle.step()
        hits = sum(1 for b in _fired(battle) if tower in b["victims"])
        self.assertGreaterEqual(hits, 1)
        self.assertEqual(before - tower.hp.hit_points, 53 * hits)

    def test_base_cannon_has_no_barrage(self):
        battle = _battle()
        _silence(_place(battle, "Cannon", 9000, 10500))
        knight = _place(battle, "Knight", 6500, 12000, side=1)
        for _ in range(30):
            battle.step()
        self.assertEqual(_fired(battle), [])
        self.assertEqual(knight.hp.hit_points, 1766)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
