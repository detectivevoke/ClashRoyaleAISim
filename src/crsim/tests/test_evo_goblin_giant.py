# Evolved Goblin Giant (evo-g): the half-health trigger and the 2.2 s Goblin
# spawner behind it, against the shipped 16.635.8 rows.
#
# Rows (src/crsim/data/tables/csv_logic__characters__goblin_giant_ev1.toml):
#   GoblinGiant_EV1_trigger_at_health  ActionRunActionAtHealth [50, 50, 50]
#   GoblinGiant_EV1_continuous_spawn   ActionInterval 2200, StartCounterAt 0,
#                                      AffectedBySpawnSpeed, PauseTag NO_SUMMON
#   GoblinGiant_EV1_spawn_forward      ActionSpawnToLocation Goblin, MirroredY -5
#
# Test-local Battle subclass installs the tick hook in the development notes.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import CARDS
from crsim.evolutions import goblin_giant as evo


def _giant(battle, side=0, x=9000, y=8000):
    before = len(battle.units)
    battle._spawn(side, "GoblinGiant", x, y, deploy_ms=0, wait_ms=200000)
    giant = battle.units[before]
    battle.evolution.adopt(giant, evo.CARD)
    battle.step()
    return giant


def _half(giant):
    giant.hp.hit_points = giant.hp.maximum // 2


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


class EvoGoblinGiantTest(unittest.TestCase):
    def test_rows(self):
        self.assertEqual(CARDS["GoblinGiant"]["hitpoints"], 1215)
        self.assertEqual(CARDS["Goblin"]["deploy_time"], 1000)
        self.assertEqual(evo.CYCLES, 1)  # spells_evolved GoblinGiant_EV1 DarkElixirCost
        self.assertEqual((evo.HEALTH_PERCENT, evo.INTERVAL_MS, evo.START_COUNTER_MS,
                          evo.MIRRORED_Y_HALF_TILES), (50, 2200, 0, -5))

    def test_trigger_is_at_exactly_half(self):
        battle = evo_battle()
        giant = _giant(battle)
        self.assertEqual(giant.hp.maximum, 3110)
        giant.hp.hit_points = 1556
        for _ in range(5):
            battle.step()
        self.assertIsNone(giant.evo_goblin_giant.triggered_ms)
        giant.hp.hit_points = 1555
        battle.step()
        self.assertEqual(giant.evo_goblin_giant.triggered_ms, battle.time_ms - 50)

    def test_goblins_every_2200_ms_behind_the_giant(self):
        for side, behind in ((0, 8000 - 2500), (1, 8000 + 2500)):
            battle = evo_battle()
            giant = _giant(battle, side=side)
            _half(giant)
            battle.step()
            trigger = giant.evo_goblin_giant.triggered_ms
            for _ in range(95):
                battle.step()
            spawned = giant.evo_goblin_giant.spawned
            # StartCounterAt 0: the first update takes 50 off 0 and fires, leaving
            # 2150 on the counter, so the spawns are 2200 apart from the trigger's
            # next tick (crforge Interval adds the interval to what is left).
            self.assertEqual([t for t, _ in spawned],
                             [trigger + 50, trigger + 2200, trigger + 4400])
            first = spawned[0][1]
            self.assertEqual(first.card, "Goblin")
            self.assertEqual(first.side, side)
            self.assertEqual(first.level, giant.level)
            last = spawned[-1][1]
            self.assertEqual((last.entity.x, last.entity.y), (9000, behind))

    def test_a_freeze_holds_the_interval_and_a_heal_does_not_stop_it(self):
        battle = evo_battle()
        giant = _giant(battle)
        _half(giant)
        battle.step()
        trigger = giant.evo_goblin_giant.triggered_ms
        battle.step()  # first Goblin at trigger + 50
        giant.stun_until_ms = battle.time_ms + 1000
        giant.hp.hit_points = giant.hp.maximum
        for _ in range(80):
            battle.step()
        times = [t for t, _ in giant.evo_goblin_giant.spawned]
        self.assertEqual(times, [trigger + 50, trigger + 50 + 1000 + 2150])

    def test_death_ends_the_spawner(self):
        battle = evo_battle()
        giant = _giant(battle)
        _half(giant)
        battle.step()
        battle.step()
        battle.on_death(giant)
        for _ in range(60):
            battle.step()
        self.assertEqual(len(giant.evo_goblin_giant.spawned), 1)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["GoblinGiant"]
        self.assertEqual((entry["evolved_row"], entry["cycles"]), ("GoblinGiant_EV1", 1))


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
