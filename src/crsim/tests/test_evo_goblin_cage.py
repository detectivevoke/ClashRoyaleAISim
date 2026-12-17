# Evolved Goblin Cage (evo-g): the arm's capture of one ground troop, the hold
# and its hits, and the release on the cage's death, against the shipped
# 16.635.8 rows and crforge CaptureRun.
#
# Rows (src/crsim/data/tables/csv_logic__characters__goblin_cage_ev1.toml):
#   GoblinCage_EV1_CaptureUnit  CaptureRadius 3000, 1 unit, ground troops,
#     DragDelay 100, TimePausedWhenGrabbing 500, CaptureDragTime 300,
#     HideDistance 200, CaptureCooldown 300, HitFrequency 1000,
#     DamagePerHit 143 (366 at level 11), incapacitate -100 while held.
#
# Measured timeline (capture tick C, the step after the claim):
#   C + 100   drag delay reached: the hit timer starts at the cage's hit speed
#   C + 600   pause over: the eased drag starts
#   C + 900   drag time over: put on the cage, hidden
#   C + 1100  first hit (timer reaches 1000 on C + 1050, hits on the next step)
#   then one hit every 1000 ms.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import CARDS
from crsim.evolutions import goblin_cage as evo


def _spawn(battle, side, card, x, y, **kwargs):
    before = len(battle.units)
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[before]


def _cage(battle):
    cage = _spawn(battle, 0, "GoblinCage", 9000, 12000)
    battle.evolution.adopt(cage, evo.CARD)
    return cage


def _events(run, kind):
    return [entry for entry in run.log if entry[1] == kind]


def _step_until(battle, predicate, limit=400):
    for _ in range(limit):
        if predicate():
            return
        battle.step()
    raise AssertionError("condition not reached in %d steps" % limit)


def _untargetable(unit):
    return bool(unit.entity.flags & unit.entity.flag_bits.untargetable)


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


class EvoGoblinCageTest(unittest.TestCase):
    def test_rows(self):
        cage = CARDS["GoblinCage"]
        brawler = CARDS["GoblinBrawler"]
        self.assertEqual((cage["hitpoints"], cage["life_time"], cage["death_spawn_character"]),
                         (305, 20000, "GoblinBrawler"))
        self.assertEqual((brawler["hitpoints"], brawler["damage"]), (438, 132))
        self.assertEqual(evo.CYCLES, 2)  # spells_evolved GoblinCage_EV1 DarkElixirCost
        self.assertEqual(evo.columns(11).damage_per_hit, 366)

    def test_capture_drag_hold_and_hits(self):
        battle = evo_battle()
        cage = _cage(battle)
        giant = _spawn(battle, 1, "Giant", 9000, 16000, deploy_ms=0)
        second = _spawn(battle, 1, "Giant", 11000, 16500, deploy_ms=0)
        run = cage.evo_goblin_cage
        for _ in range(140):
            battle.step()
        captures = _events(run, "capture")
        self.assertEqual(len(captures), 1)  # NumberOfUnitsToCapture 1
        capture_ms, _, captured_id = captures[0]
        self.assertEqual(captured_id, giant.id)  # the nearest
        # No claim while the cage deploys (1000 ms): the claim is on the first
        # step with its targeting on, the capture on the next.
        self.assertGreaterEqual(capture_ms, 1000)
        self.assertEqual(_events(run, "complete")[0][0], capture_ms + 900)
        hits = [t for t, _, _ in _events(run, "hit")]
        self.assertEqual(hits[:3], [capture_ms + 1100, capture_ms + 2100, capture_ms + 3100])
        self.assertEqual(giant.hp.maximum - giant.hp.hit_points, 366 * len(hits))
        self.assertEqual((giant.entity.x, giant.entity.y), (cage.entity.x, cage.entity.y))
        self.assertTrue(_untargetable(giant))
        self.assertGreater(giant.stun_until_ms, battle.time_ms + 90000)
        self.assertFalse(_untargetable(second))

    def test_air_troops_are_not_taken(self):
        battle = evo_battle()
        cage = _cage(battle)
        _spawn(battle, 1, "Minions", 9000, 14000, deploy_ms=0, wait_ms=200000)
        for _ in range(60):
            battle.step()
        self.assertEqual(cage.evo_goblin_cage.log, [])

    def test_death_releases_the_troop_and_lets_out_the_brawler(self):
        battle = evo_battle()
        cage = _cage(battle)
        giant = _spawn(battle, 1, "Giant", 9000, 16000, deploy_ms=0)
        run = cage.evo_goblin_cage
        _step_until(battle, lambda: _events(run, "complete"))
        battle.step()
        battle.on_death(cage)
        self.assertEqual(run.captured, [])
        self.assertIsNone(giant.evo_g_captor)
        self.assertFalse(_untargetable(giant))
        self.assertEqual(giant.stun_until_ms, 0)
        self.assertEqual((giant.entity.x, giant.entity.y), (9000, 12000))
        self.assertEqual([e[2] for e in battle.pending_spawns], ["GoblinBrawler"])

    def test_a_killed_captive_starts_the_cooldown_then_the_arm_grabs_again(self):
        battle = evo_battle()
        cage = _cage(battle)
        knight = _spawn(battle, 1, "Knight", 9000, 14500, deploy_ms=0)
        other = _spawn(battle, 1, "Knight", 10500, 14000, deploy_ms=0, wait_ms=200000)
        run = cage.evo_goblin_cage
        _step_until(battle, lambda: _events(run, "capture"))
        battle.on_death(knight)
        battle.step()  # forgotten: cooldown 300
        self.assertEqual(run.captured, [])
        self.assertEqual(run.cooldown_ms, 250)
        _step_until(battle, lambda: len(_events(run, "capture")) >= 2)
        dead_ms = _events(run, "capture")[0][0] + 50
        self.assertEqual(_events(run, "capture")[1][2], other.id)
        # 300 ms of cooldown (6 steps), a claim step, then the capture.
        self.assertEqual(_events(run, "capture")[1][0], dead_ms + 350)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["GoblinCage"]
        self.assertEqual((entry["evolved_row"], entry["cycles"]), ("GoblinCage_EV1_TEMPNAME", 2))
        self.assertIs(entry["on_death"], evo.on_death)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
