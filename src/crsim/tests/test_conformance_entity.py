"""Conformance: crforge pathfinding GridEntityStateTest and GridEntityTest ported 1:1.

Mirrors crforge core/src/test/java/org/crforge/core/pathfinding/ @ 1f4243c4. Entity state
numbering and gate masks are decoded engine internals: "real-game: unverified" throughout.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.entity import GridEntity


def states_in(mask):
    return [s for s in range(S.MAX_STATE + 1) if S.in_mask(s, mask)]


class GridEntityStateConformanceTest(unittest.TestCase):
    # GridEntityStateTest.java:19 stateValuesAreConsecutive
    # real-game: unverified (engine-internal)
    def test_state_values_are_consecutive(self):
        names = ["STANDING", "MOVING", "ATTACKING", "DASHING", "DEPLOYING", "JUMPING", "SPAWN_PATHFIND",
                 "INGAME_PATHFIND", "CLONE_SETUP", "MORPHING", "CASTING", "WAITING_TO_DEPLOY",
                 "FOLLOWING_REMOVED", "FOLLOWING_REMOVED_BUILDING", "COMPONENTS_DISABLED",
                 "ROUTE_FOLLOWING_ALTERNATE", "ABILITY_FOLLOW_UP"]
        for value, name in enumerate(names):
            self.assertEqual(getattr(S, name), value, name)
        self.assertEqual(S.MAX_STATE, 16)

    # GridEntityStateTest.java:41 speedZeroStatesAreStandingAttackingDeployingCastingAndTheFollowingPair
    # real-game: unverified
    def test_speed_zero_states(self):
        self.assertEqual(states_in(S.SPEED_ZERO_STATES), [0, 2, 4, 10, 12, 13])

    # GridEntityStateTest.java:46 facingGateAddsCloneSetupToTheSpeedZeroStates
    # real-game: unverified
    def test_facing_gate(self):
        self.assertEqual(states_in(S.FACING_GATE_MASK), [0, 2, 4, 8, 10, 12, 13])

    # GridEntityStateTest.java:51 avoidanceGateCoversTheStatesThatSteerThemselves
    # real-game: unverified
    def test_avoidance_gate(self):
        self.assertEqual(states_in(S.AVOIDANCE_GATE_MASK), [0, 2, 3, 5, 6, 7, 8, 10, 12, 13])

    # GridEntityStateTest.java:57 pushGateCoversSpawnPathfindCloneSetupAndTheFollowingPair
    # real-game: unverified
    def test_push_gate(self):
        self.assertEqual(states_in(S.PUSH_GATE_MASK), [6, 8, 12, 13])

    # GridEntityStateTest.java:62 delaySkipCoversDeployingSpawnPathfindAndWaitingToDeploy
    # real-game: unverified
    def test_delay_skip(self):
        self.assertEqual(states_in(S.DELAY_SKIP_MASK), [4, 6, 11])

    # GridEntityStateTest.java:67 statesAboveThirteenAreNeverGated
    # real-game: unverified
    def test_states_above_thirteen_are_never_gated(self):
        for st in range(14, S.MAX_STATE + 1):
            for mask in (S.SPEED_ZERO_STATES, S.FACING_GATE_MASK, S.AVOIDANCE_GATE_MASK, S.PUSH_GATE_MASK,
                         S.DELAY_SKIP_MASK):
                self.assertFalse(S.in_mask(st, mask))

    # GridEntityStateTest.java:78 negativeStatesAreNeverGated
    # real-game: unverified
    def test_negative_states_are_never_gated(self):
        self.assertFalse(S.in_mask(-1, S.SPEED_ZERO_STATES))


class GridEntityConformanceTest(unittest.TestCase):
    # GridEntityTest.java:17 aNewEntityIsAliveOfTypeFive
    # real-game: unverified
    def test_a_new_entity_is_alive_of_type_five(self):
        e = GridEntity()
        self.assertTrue(e.alive)
        self.assertEqual(e.type, 5)
        self.assertEqual(e.state, S.STANDING)
        self.assertEqual(e.flags, 0)
        self.assertEqual(e.pending_flags, 0)

    # GridEntityTest.java:27 flagsHoldBitsAboveThirtyTwo
    # real-game: unverified
    def test_flags_hold_bits_above_thirty_two(self):
        e = GridEntity()
        e.flags = (1 << 58) | (1 << 53)
        self.assertNotEqual(e.flags & (1 << 58), 0)
        self.assertNotEqual(e.flags & (1 << 53), 0)
        self.assertEqual(e.flags & (1 << 52), 0)

    # GridEntityTest.java:40 pendingFlagsAreSeparateFromFlags
    # real-game: unverified
    def test_pending_flags_are_separate(self):
        e = GridEntity()
        e.pending_flags = 1 << 51
        self.assertEqual(e.flags, 0)
        self.assertEqual(e.pending_flags, 1 << 51)

    # GridEntityTest.java:48 positionAndFacingRoundTrip
    # real-game: unverified
    def test_position_and_facing_round_trip(self):
        e = GridEntity()
        (e.id, e.name, e.side, e.x, e.y, e.z, e.dir_x, e.dir_y, e.collision_radius, e.mass, e.lane,
         e.deploy_countdown, e.movement_active) = (7, "Knight", 0, 3500, 10000, 0, 81, 243, 500, 6, 1, 1000, True)
        self.assertEqual((e.name, e.x, e.y, e.dir_x, e.dir_y, e.collision_radius, e.lane, e.deploy_countdown,
                          e.movement_active), ("Knight", 3500, 10000, 81, 243, 500, 1, 1000, True))

    # GridEntityTest.java:76 aTowerIsABuildingThatOccludesAndDoesNotMove
    # real-game: unverified
    def test_a_tower_is_a_building_that_occludes(self):
        t = GridEntity()
        t.building = t.occludes = t.crown_tower = True
        t.collision_radius = 1400
        self.assertTrue(t.building and t.occludes and t.crown_tower)
        self.assertFalse(t.air)
        self.assertFalse(t.movement_active)


if __name__ == "__main__":
    unittest.main()
