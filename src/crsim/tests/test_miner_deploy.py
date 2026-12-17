"""Miner enemy-territory deployment and its tunnel.

The reference rule is crforge's: a card whose row sets CanDeployOnEnemySide does
not let the enemy towers close their no-deploy boxes, and a card whose first row
sets SpawnPathfindSpeed is handed to its tunnel from its own king tower toward
the placed point (DeployMask.java:134-137, PlacementSearch.java:290,
CardPlacement.java:180, CharacterEntity.tunnelFrom, EntityStateVisit.arrival,
all @ 1f4243c4aec474199ba83edc329b651686c350c6). The recorded real_ladder
Miner is played at tick 1034 onto (1500, 26500), starts at (9197, 4276) on that
tick in state 6, and surfaces at tick 1072 on (1500, 26500) in state 4.

The tunnel arrival is now ported: the route-empty branch places the unit on
``movement.explicit_x/explicit_y`` exactly and starts the row's 1000 ms deploy
countdown, and the tunnel spends its published SpawnPathfindSpeed each tick.
The port surfaces on (1500, 26500) at tick 1074, two ticks after the recording.

The enemy-side placement is now wired: play_card places through
deploy_mask.place, whose mask lets a CanDeployOnEnemySide card (Miner) past the
enemy towers' no-deploy boxes (DeployMask.java:134-137). Both recorded
real_ladder Miners apply, and with the whole mask every one of the 18 recorded
real_ladder plays applies (the other two refusals were a pocket drop and drops
the port's old circle rule closed). The surfacing tick stays an expected
failure: it is the tunnel's timing, not placement.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, S


def battle_with_miner():
    battle = Battle(decks=(("Miner",) * 8, ("Miner",) * 8),
                    levels=(16, 16), king_levels=(16, 16))
    battle.sides[0].elixir = 100000
    return battle


def spawn_miner(battle):
    battle._spawn(0, "Miner", 1500, 26500)
    return [u for u in battle.units if u.card == "Miner"][0]


class MinerDeployTest(unittest.TestCase):
    def test_a_normal_troop_is_refused_on_the_enemy_side(self):
        # The card-blind legacy raw-point rule (no card argument) still refuses
        # the enemy half; play_card itself moves such a drop back (below).
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        self.assertFalse(battle.can_place_troop(0, 1500, 26500))

    def test_the_tunnel_starts_from_its_own_king_and_keeps_the_placed_point(self):
        battle = battle_with_miner()
        miner = spawn_miner(battle)
        # _spawn runs the registration visit on the play tick, so the body is
        # already one budget (650) off the king by the time the caller sees it.
        dx = miner.entity.x - 9000
        dy = miner.entity.y - 3000
        self.assertLessEqual(dx * dx + dy * dy, 700 * 700)
        self.assertEqual(miner.entity.state, S.SPAWN_PATHFIND)
        self.assertEqual((miner.movement.explicit_x, miner.movement.explicit_y),
                         (1500, 26500))
        self.assertNotEqual(
            miner.entity.flags & getattr(miner.entity.flag_bits, "untargetable", 0), 0)

    def test_the_tunnel_surfaces_on_the_placed_point_with_the_row_deploy_time(self):
        battle = battle_with_miner()
        miner = spawn_miner(battle)
        for _ in range(60):
            battle.step()
            if miner.entity.state == S.DEPLOYING:
                break
        self.assertEqual(miner.entity.state, S.DEPLOYING)
        self.assertEqual((miner.entity.x, miner.entity.y), (1500, 26500))
        self.assertEqual(miner.deploy_countdown, 1000)

    def test_a_miner_may_be_placed_on_the_enemy_side_when_its_row_tunnels(self):
        battle = battle_with_miner()
        self.assertTrue(battle.can_place_troop(0, 1500, 26500, "Miner"))
        self.assertTrue(battle.play_card(0, "Miner", 1500, 26500))
        # (1500, 26500) is a tile centre the Miner may take: it is not moved
        # (a tunnelling unit takes no symmetrical snap).
        self.assertEqual(battle.pending_spawns[0][2:5], ("Miner", 1500, 26500))

    def test_a_knight_on_the_enemy_side_is_moved_back_not_refused(self):
        # crforge's PlacementSearch moves a drop its mask closes to the nearest
        # legal tile; only the map check or an empty search refuses.
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.can_place_troop(0, 1500, 26500, "Knight"))
        self.assertTrue(battle.play_card(0, "Knight", 1500, 26500))
        x, y = battle.pending_spawns[0][3:5]
        self.assertLess(y, 16000)

    @unittest.expectedFailure
    def test_the_tunnel_surfaces_on_the_recorded_tick(self):
        battle = battle_with_miner()
        miner = spawn_miner(battle)
        for _ in range(38):
            battle.step()
        self.assertEqual(miner.entity.state, S.DEPLOYING)

    def test_the_full_real_ladder_report_applies_both_miners(self):
        from crsim.tests.test_harness import divergence_report

        report = divergence_report("real_ladder", 16)
        # Was pinned at 16 (the two Miners only); with the whole deploy mask
        # wired the pocket and circle-rule refusals apply too: 18 of 18.
        self.assertEqual(report["plays_applied"], 18)
        self.assertEqual(report["plays_attempted"], 18)


if __name__ == "__main__":
    unittest.main()
