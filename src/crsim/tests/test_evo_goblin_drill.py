# Evolved Goblin Drill (evo-g): the first-appear damage, the hides at 66% and
# 33%, the Goblins they drop and the ring walk round the enemy princess tower,
# against the shipped 16.635.8 rows and crforge GoblinDrillRelocateRun.
#
# Rows (src/crsim/data/tables/csv_logic__characters__goblin_drill_ev1.toml):
#   GoblinDrill_EV1_relocate  HideTime 1000, HideHpThresholds [66, 33],
#                             distance-based, StepsToMove 5 (loader default)
#   GoblinDrillDamageArea     33 / 8 crown (84 / 20 at level 11), r 2000, push 1000;
#                             crown damage 0 live (Supercell notes 4 Aug 2026)
#   Hide_Group  2 Goblins (RelativeX -1, +1, 50 ms in, deploy 500)
#   Hide_Group2 1 Goblin  (RelativeX -1)
#
# Side 0's drill on the ring of side 1's left princess tower (3500, 25500),
# half tile (7, 51). Ring index 0 is (-5, +5): (1000, 28000). Forward 5 steps
# ends at (2, 46) = (1000, 23000), 400 half-tile units squared from the king's
# (18, 58); backward ends at (12, 56), 40 from it: so the drill walks forward.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import CARDS
from crsim.evolutions import _evo_g_common as common
from crsim.evolutions import goblin_drill as evo


def _drill(battle, x=1000, y=28000, side=0):
    # The enemy towers are held (stunned) so their shots do not move the
    # drill's hit points across a threshold behind the test's back.
    for tower in battle.units:
        if tower.kind in ("princess", "king"):
            tower.stun_until_ms = 10 ** 9
    drill = common.spawn_row_unit(battle, side, "building", x, y, "GoblinDrill", "GoblinDrill",
                                  11, deploy_ms=0)
    battle.evolution.adopt(drill, evo.CARD)
    return drill


def _stand(battle, side, card, x, y):
    before = len(battle.units)
    battle._spawn(side, card, x, y, deploy_ms=0, wait_ms=200000)
    return battle.units[before]


def _untargetable(unit):
    return bool(unit.entity.flags & unit.entity.flag_bits.untargetable)


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


class EvoGoblinDrillTest(unittest.TestCase):
    def test_rows(self):
        row = CARDS["GoblinDrill"]
        self.assertEqual((row["hitpoints"], row["life_time"], row["death_spawn_count"],
                          row["death_spawn_character"]), (513, 10000, 2, "Goblin"))
        self.assertEqual(evo.CYCLES, 2)  # spells_evolved GoblinDrill_EV1 DarkElixirCost
        self.assertEqual((evo.HIDE_TIME_MS, evo.THRESHOLDS, evo.STEPS_TO_MOVE),
                         (1000, (66, 33), 5))

    def test_first_appear_damage_and_push(self):
        battle = evo_battle()
        knight = _stand(battle, 1, "Knight", 2500, 25000)
        # Ring index 2 (-5, +1) of side 1's left tower: (1000, 26000), whose
        # 2000 circle reaches the tower's square.
        drill = _drill(battle, x=1000, y=26000)
        self.assertEqual(drill.hp.maximum, 1313)
        self.assertEqual(knight.hp.maximum - knight.hp.hit_points, 84)
        self.assertGreater(common.distance(knight.entity.x, knight.entity.y, 1000, 26000),
                           common.distance(2500, 25000, 1000, 26000))
        tower = next(u for u in battle.units if u.kind == "princess" and u.side == 1
                     and u.entity.x == 3500)
        # Re-pinned 20 -> 0: Supercell balance notes 4 Aug 2026, Goblin Drill "Tower Spawn
        # Damage Removed" (the shipped row's TowerDamage 8 = 20 at level 11 predates it).
        self.assertEqual(tower.hp.maximum - tower.hp.hit_points, 0)

    def test_ring_start_and_direction(self):
        battle = evo_battle()
        run = _drill(battle).evo_goblin_drill
        self.assertEqual((run.index, run.backward), (0, False))
        # Index 10 (+5, -5) of the same tower: (12, 46). Forward ends at (12, 56),
        # 6*6 + 2*2 = 40 from the king; backward at (2, 46), 16*16 + 12*12 = 400:
        # backward is farther, so it walks backward.
        other = _drill(evo_battle(), x=6000, y=23000).evo_goblin_drill
        self.assertEqual((other.index, other.backward), (10, True))
        evo.advance(other)
        self.assertEqual((other.index, other.x, other.y), (5, 2, 46))
        nowhere = _drill(evo_battle(), x=9000, y=20000).evo_goblin_drill
        self.assertEqual(nowhere.index, -1)

    def test_hide_at_66_percent(self):
        battle = evo_battle()
        drill = _drill(battle)
        run = drill.evo_goblin_drill
        battle.step()
        # The building's life decay takes 7 a tick (1313 over 10000 ms) before
        # the run reads the share.
        drill.hp.hit_points = 890  # 883 after the decay: 67%
        battle.step()
        self.assertEqual(run.hides, [])
        drill.hp.hit_points = 874  # 867 after the decay: 66%
        battle.step()
        hide_ms = battle.time_ms - 50
        self.assertEqual(run.hides, [(hide_ms, (1000, 28000))])
        self.assertEqual(drill.entity.state, S.SPAWN_PATHFIND)
        self.assertTrue(_untargetable(drill))
        held = drill.spawn_elapsed
        # Hide_Group: two Goblins queued 50 ms in, RelativeX -1 and +1 (side 0
        # steps -500), deploy 500. The spawn's own placement then separates the
        # two overlapping bodies.
        queued = sorted((e[0], e[2], e[3], e[4], e[7]) for e in battle.pending_spawns)
        self.assertEqual(queued, [(hide_ms + 50, "Goblin", 500, 28000, 500),
                                  (hide_ms + 50, "Goblin", 1500, 28000, 500)])
        battle.step()
        goblins = [u for u in battle.units if u.card == "Goblin" and u.side == 0]
        self.assertEqual(len(goblins), 2)
        # Made at the tick's start and counted down once in the same tick.
        self.assertEqual([g.deploy_countdown for g in goblins], [450, 450])
        while battle.time_ms < hide_ms + 900:
            battle.step()
        self.assertEqual((drill.entity.x, drill.entity.y), (1000, 28000))
        battle.step()  # timer 100: the move
        self.assertEqual((drill.entity.x, drill.entity.y), (1000, 23000))
        self.assertEqual(drill.spawn_elapsed, held)
        battle.step()
        self.assertEqual(drill.entity.state, S.SPAWN_PATHFIND)
        battle.step()  # hide + 1000: up again, deploying
        self.assertEqual(drill.entity.state, S.DEPLOYING)
        self.assertEqual(drill.deploy_countdown, 1000)
        self.assertFalse(_untargetable(drill))
        self.assertEqual(run.phase, 3)

    def test_second_hide_drops_one_goblin_and_walks_on(self):
        battle = evo_battle()
        drill = _drill(battle)
        run = drill.evo_goblin_drill
        battle.step()
        drill.hp.hit_points = 867
        for _ in range(23):
            battle.step()
        drill.hp.hit_points = 433  # 32%
        # Still deploying: the hide waits for the deploy to end.
        for _ in range(10):
            battle.step()
        self.assertEqual(len(run.hides), 1)
        while len(run.hides) < 2:
            battle.step()
        before = len([u for u in battle.units if u.card == "Goblin" and u.side == 0])
        battle.step()
        after = len([u for u in battle.units if u.card == "Goblin" and u.side == 0])
        self.assertEqual(after - before, 1)
        for _ in range(20):
            battle.step()
        self.assertEqual((drill.entity.x, drill.entity.y), (6000, 23000))
        self.assertEqual(run.phase, 5)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["GoblinDrill"]
        self.assertEqual((entry["evolved_row"], entry["cycles"]), ("GoblinDrill_EV1", 2))


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
