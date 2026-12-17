"""Evo Battle Ram.

Real-game numbers (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__battleram_ev1.toml; level 11):
* Kamikaze false, KeepChargingAfterAttack true, AttackPushBack 2000: it survives
  its hit, recoils and charges in again;
* BattleRam_EV1_PushBack: 825 ms after the charge completes, enemy ground troops
  within r 1000 of the point 800 ahead are pushed 2000 sideways and hit once for
  83 base (212 at 11; 100 at level 3, crforge BattleChargeTest);
* death drops 2 Barbarian_EV1 on the r 600 ring.

The tests install the hooks of the development notes through a
test-local Battle subclass.
"""

import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim.battle import Battle  # noqa: E402
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.combat import CHARGE_COMPLETE  # noqa: E402
from crsim.evolutions import battle_ram as br  # noqa: E402


def _right_enemy_tower(battle):
    return [u for u in battle.units
            if u.kind == "princess" and u.side == 1 and u.entity.x > 9000][0]


def _tower_hits(battle, ram, tower, ticks):
    hits = []
    last = tower.hp.hit_points
    for _ in range(ticks):
        tick = battle.tick
        battle.step()
        if tower.hp.hit_points != last:
            hits.append((tick, last - tower.hp.hit_points, ram.dead, ram.entity.y))
            last = tower.hp.hit_points
        if ram.dead:
            break
    return hits


class TestEvoBattleRamRows(unittest.TestCase):

    def test_cycles_cost_and_push_damage(self):
        # spells_evolved.BattleRam_EV1 (16.635.8): DarkElixirCost 2, ManaCost 4.
        self.assertEqual((br.CYCLES, br.MANA_COST), (2, 4))
        self.assertEqual(br.push_damage(11), 212)
        # crforge BattleChargeTest: 83 at level 3 of the Common curve is 100.
        self.assertEqual(br.push_damage(3), 100)

    def test_the_body_keeps_the_base_stats(self):
        battle = evo_battle()
        ram = br.spawn(battle, 0, 14500, 17000, level=11)
        self.assertEqual((ram.card, ram.row, ram.hp.hit_points, ram.damage),
                         ("BattleRam", "BattleRam_EV1", 967, 286))
        self.assertFalse(ram.kamikaze)
        self.assertTrue(ram.target.config.keep_charging_after_attack)


class TestEvoBattleRamCharge(unittest.TestCase):

    def test_br1_it_survives_recoils_and_rams_again(self):
        battle = evo_battle()
        ram = br.spawn(battle, 0, 14500, 17000, level=11)
        tower = _right_enemy_tower(battle)
        hits = _tower_hits(battle, ram, tower, 300)
        self.assertGreaterEqual(len(hits), 2)
        first_tick, first_damage, dead_after_first, y_at_hit = hits[0]
        self.assertFalse(dead_after_first)
        # Charge kept through the hit, so the second hit is charged too.
        self.assertEqual(hits[1][1], first_damage)
        # The recoil carries it back along the lane, away from the tower.
        self.assertLess(y_at_hit, tower.entity.y - 2000)

        # The base ram dies on its hit and deals the same charged hit.
        plain = evo_battle()
        plain._spawn(0, "BattleRam", 14500, 17000, level=11)
        base_ram = plain.units[-1]
        base_hits = _tower_hits(plain, base_ram, _right_enemy_tower(plain), 300)
        self.assertEqual(len(base_hits), 1)
        self.assertTrue(base_hits[0][2])
        self.assertEqual(base_hits[0][0], first_tick)
        self.assertEqual(base_hits[0][1], first_damage)

    def test_the_recoil_is_2000_away_from_the_target(self):
        battle = evo_battle()
        ram = br.spawn(battle, 0, 14500, 17000, level=11)
        tower = _right_enemy_tower(battle)
        before = []
        last = tower.hp.hit_points
        for _ in range(200):
            before.append((ram.entity.x, ram.entity.y))
            battle.step()
            if tower.hp.hit_points != last:
                break
        # The recoil is applied in the hit's tick: compare with the position the
        # charge would have left it at, 2000 straight back from the tower.
        self.assertLess(ram.entity.y, before[-1][1] - 1000)
        self.assertGreaterEqual(ram.movement.charge_progress, CHARGE_COMPLETE)


class TestEvoBattleRamPush(unittest.TestCase):

    def _charge_then_knight(self, level=11, offset_x=300):
        """crforge BattleChargeTest.chargeThen: an enemy Knight 300 to the side of
        where the push pass will be centred 16 steps after the charge completes."""
        battle = evo_battle()
        ram = br.spawn(battle, 0, 14500, 9000, level=level)
        completed = None
        for _ in range(200):
            battle.step()
            if ram.movement.charge_progress >= CHARGE_COMPLETE:
                completed = battle.tick - 1
                break
        self.assertIsNotNone(completed)
        y = ram.entity.y + 16 * 120 + 800
        battle._spawn(1, "Knight", ram.entity.x + offset_x, y, level=level)
        knight = battle.units[-1]
        hit_points = []
        widths = []
        for _ in range(30):
            battle.step()
            hit_points.append(knight.hp.hit_points)
            widths.append(knight.entity.x)
        return battle, ram, knight, completed, hit_points, widths

    def test_br2_a_knight_beside_the_path_is_hit_once_for_212_and_pushed_aside(self):
        battle, ram, knight, completed, hit_points, widths = self._charge_then_knight()
        full = knight.hp.maximum
        first = hit_points.index(full - 212)
        # Index i is after the step of tick completed + 1 + i; the run's first
        # pass is completed + 16 (ActionDelay 825 in whole steps), index 15 -
        # the same index crforge BattleChargeTest.theEvolvedRamPushesAndHitsOnce pins.
        self.assertEqual(first, 15)
        self.assertTrue(all(hp == full for hp in hit_points[:first]))
        # Once only, though it stays near the pass for several steps.
        # (a crown tower's 109 shot reaches it at the end of the window)
        self.assertTrue(all(hp == full - 212 for hp in hit_points[first:first + 10]))
        # Pushed to the side it stood on (+x), not along the lane. This Knight is on
        # the right bridge, so the 2000 push is cut at the first water cell: 386.
        # crforge flies the push and pins widths[first + 5] >
        # widths[first - 1] + 500; the engine's instantaneous push gave 467.
        # With the push pass for ATTACKING/STANDING units (crforge runs it in
        # every state) the Knight, now attacking, is also shoved by the bodies
        # it overlaps after the cut push: 531, inside crforge's > 500.
        # The open-field push (2000 exactly) is pinned by the next test.
        self.assertEqual(widths[first] - widths[first - 1], 386)
        self.assertEqual(widths[first + 5] - widths[first - 1], 531)
        self.assertGreater(widths[first + 5], widths[first - 1] + 500)

    def test_the_push_is_to_the_side_the_victim_stands_on(self):
        # One pass, run directly, away from the river: heading +y, the pass is
        # centred 800 ahead; a Knight left of the line goes left, one right goes
        # right, each by 2000.
        battle = evo_battle()
        ram = br.spawn(battle, 0, 9000, 9000, level=11)
        battle._spawn(1, "Knight", 8700, 9800, level=11)
        left = battle.units[-1]
        battle._spawn(1, "Knight", 9300, 9800, level=11)
        right = battle.units[-1]
        entry = battle._evo_battle_ram["rams"][ram.id]
        entry["direction"] = (0, 1)
        entry["run"] = {"start_tick": 0, "pushed": set()}
        br._push_pass(battle, entry)
        self.assertEqual((left.entity.x, left.entity.y), (6700, 9800))
        self.assertEqual((right.entity.x, right.entity.y), (11300, 9800))
        self.assertEqual(left.hp.hit_points, left.hp.maximum - 212)
        # A second pass of the same run hits neither again.
        br._push_pass(battle, entry)
        self.assertEqual(left.hp.hit_points, left.hp.maximum - 212)

    def test_only_enemy_ground_troops_are_pushed(self):
        battle = evo_battle()
        ram = br.spawn(battle, 0, 9000, 9000, level=11)
        battle._spawn(0, "Knight", 9000, 9800, level=11)
        friend = battle.units[-1]
        battle._spawn(1, "Minions", 9000, 9800, level=11)
        flyers = [u for u in battle.units if u.card == "Minion" and u.side == 1]
        entry = battle._evo_battle_ram["rams"][ram.id]
        entry["direction"] = (0, 1)
        entry["run"] = {"start_tick": 0, "pushed": set()}
        br._push_pass(battle, entry)
        self.assertEqual(friend.hp.hit_points, friend.hp.maximum)
        for minion in flyers:
            self.assertEqual(minion.hp.hit_points, minion.hp.maximum)

    def test_level_3_push_deals_100(self):
        _, _, knight, _, hit_points, _ = self._charge_then_knight(level=3)
        self.assertIn(knight.hp.maximum - 100, hit_points)

    def test_no_push_without_the_evolution(self):
        battle = evo_battle()
        battle._spawn(0, "BattleRam", 14500, 9000, level=11)
        ram = battle.units[-1]
        for _ in range(200):
            battle.step()
            if ram.movement.charge_progress >= CHARGE_COMPLETE:
                break
        battle._spawn(1, "Knight", ram.entity.x + 300, ram.entity.y + 16 * 120 + 800,
                      level=11)
        knight = battle.units[-1]
        seen = []
        for _ in range(30):
            battle.step()
            seen.append(knight.hp.maximum - knight.hp.hit_points)
        # Only the base path's damage (a crown tower's 109 shots), no push hit.
        self.assertNotIn(212, [b - a for a, b in zip([0] + seen, seen)])


class TestEvoBattleRamDeath(unittest.TestCase):

    def test_br3_death_drops_two_evolved_barbarians(self):
        battle = evo_battle()
        ram = br.spawn(battle, 0, 9000, 12000, level=11)
        battle.step()
        x, y = ram.entity.x, ram.entity.y
        battle.on_death(ram)
        barbarians = [u for u in battle.units if u.card == "Barbarian"]
        self.assertEqual(len(barbarians), 2)
        self.assertEqual({u.row for u in barbarians}, {"Barbarian_EV1"})
        self.assertEqual(sorted((u.entity.x, u.entity.y) for u in barbarians),
                         sorted(br.death_points(x, y)))
        for point in br.death_points(x, y):
            self.assertAlmostEqual(abs(point[0] - x), 600, delta=1)
        self.assertEqual({u.deploy_countdown for u in barbarians}, {1000})
        self.assertEqual({u.side for u in barbarians}, {0})
        self.assertFalse(any(u.hero_form for u in barbarians))
        # No plain Barbarian is queued as well.
        for _ in range(3):
            battle.step()
        self.assertEqual(len([u for u in battle.units if u.card == "Barbarian"]), 2)

    def test_the_base_ram_still_drops_plain_barbarians(self):
        battle = evo_battle()
        battle._spawn(0, "BattleRam", 9000, 12000, level=11)
        ram = battle.units[-1]
        battle.step()
        battle.on_death(ram)
        battle.step()
        rows = [u.row for u in battle.units if u.card == "Barbarian"]
        self.assertEqual(rows, ["Barbarian", "Barbarian"])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
