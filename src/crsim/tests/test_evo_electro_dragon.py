# Evo Electro Dragon (electro_dragon_ev1): the chain that keeps bouncing.
#
# Real-game numbers from the shipped 16.635.8 rows (electro_dragon_ev1.toml):
# hops 1-3 are 75 base (192 at level 11) with a 500 ms stun, hop 4 on is 25 base
# (64 at level 11) with no stun; chain range 4000; from the third hop the search
# skips crown towers; the last two targets are skipped first, then only the
# previous one; the run ends at the next attack. See
# src/crsim/evolutions/electro_dragon.py.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import electro_dragon as ed
from crsim.evolutions._evo_f_kit import card_hitpoints, tick_effects

HOLD = 200000
Y = 16000  # out of every crown tower's reach


def _spawn(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[-1]


def _run(battle, ms):
    for _ in range(ms // 50):
        battle.step()


class EvoElectroDragonTest(unittest.TestCase):
    def setUp(self):
        self.battle = evo_battle()
        self.battle.evo_chain_log = []
        self.dragon = ed.spawn(self.battle, 0, 9000, 13000, wait_ms=HOLD)

    def knight(self, x, y=Y):
        return _spawn(self.battle, 1, "Knight", x, y, wait_ms=HOLD)

    def hits(self):
        return [(victim, damage) for _, victim, damage, _ in self.battle.evo_chain_log]

    def test_constants(self):
        self.assertEqual(ed.CYCLES, 1)
        self.assertEqual(self.dragon.hp.maximum, card_hitpoints(410, 11))  # base row's HP

    def test_three_targets_then_the_bounce_continues_at_25_base(self):
        a, b, c = self.knight(5000), self.knight(8000), self.knight(11000)
        ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 2000)
        order = [victim for victim, _ in self.hits()]
        # After c the two last (b, c) are skipped first; a is 6000 from c, out of
        # range, so the search falls back to skipping only c and finds b; from b,
        # skipping (c, b), it finds a.
        self.assertEqual(order[:6], [a.id, b.id, c.id, b.id, a.id, b.id])
        damages = [damage for _, damage in self.hits()]
        self.assertEqual(damages[:3], [192, 192, 192])
        self.assertTrue(all(d == 64 for d in damages[3:]))
        self.assertGreater(len(order), 3)

    def test_first_three_hops_stun_later_hops_do_not(self):
        a, b = self.knight(5000), self.knight(8000)
        ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 250)
        self.assertGreater(a.stun_until_ms, self.battle.time_ms)
        a.stun_until_ms = 0
        b.stun_until_ms = 0
        run = self.dragon.evo_state.run
        while run.hops < 5:
            self.battle.step()
        _run(self.battle, 1000)
        self.assertLessEqual(a.stun_until_ms, self.battle.time_ms)
        self.assertLessEqual(b.stun_until_ms, self.battle.time_ms)

    def test_two_targets_ping_pong(self):
        a, b = self.knight(5000), self.knight(8000)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 1500)
        self.assertEqual(run.targets[:5], [a.id, b.id, a.id, b.id, a.id])

    def test_single_target_gets_one_hop(self):
        a = self.knight(5000)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 1000)
        self.assertTrue(run.ended)
        self.assertEqual(run.targets, [a.id])
        self.assertEqual(self.hits(), [(a.id, 192)])

    def test_chain_range_is_4000_centre_to_centre(self):
        a = self.knight(5000)
        out = self.knight(9001)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 500)
        self.assertEqual(run.targets, [a.id])
        self.assertTrue(run.ended)
        edge = self.knight(9000, Y + 100)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 300)
        self.assertNotIn(out.id, run.targets)

    def test_third_hop_skips_crown_towers(self):
        tower = [u for u in self.battle.units if u.kind == "princess" and u.side == 1][0]
        tx, ty = tower.entity.x, tower.entity.y
        a = _spawn(self.battle, 1, "Knight", tx, ty - 3000, wait_ms=HOLD)
        b = _spawn(self.battle, 1, "Knight", tx, ty - 6000, wait_ms=HOLD)
        run = ed.on_attack(self.battle, self.dragon, b)
        _run(self.battle, 600)
        # hop 1: b; hop 2 (towers allowed): a (3000) is nearer than the tower (6000
        # from b is out of range anyway); hop 3 from a: the tower is 3000 away but
        # skipped, so the chain goes back to b.
        self.assertEqual(run.targets[:3], [b.id, a.id, b.id])
        self.assertNotIn(tower.id, run.targets)

    def test_second_hop_may_hit_a_tower(self):
        tower = [u for u in self.battle.units if u.kind == "princess" and u.side == 1][0]
        tx, ty = tower.entity.x, tower.entity.y
        a = _spawn(self.battle, 1, "Knight", tx, ty - 3000, wait_ms=HOLD)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 600)
        self.assertEqual(run.targets[:2], [a.id, tower.id])

    def test_next_attack_ends_the_run(self):
        a, b = self.knight(5000), self.knight(8000)
        first = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 300)
        second = ed.on_attack(self.battle, self.dragon, b)
        self.assertTrue(first.ended)
        _run(self.battle, 100)
        self.assertEqual(second.targets[0], b.id)

    def test_dragon_death_ends_the_run(self):
        a, b = self.knight(5000), self.knight(8000)
        run = ed.on_attack(self.battle, self.dragon, a)
        _run(self.battle, 300)
        self.battle.on_death(self.dragon)
        self.battle.step()
        self.assertTrue(run.ended)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
