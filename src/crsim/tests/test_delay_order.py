"""The targeting visit reads the elapsed time from before its own step.

crforge DefaultTargetSelection.java:56-60/194-195 defines ``elapsedMs`` as the
time before this tick's state visit adds its step. The lane-restriction branch
(``elapsed_ms < LANE_RESTRICTION_TIME_MS``, 500) therefore covers the first ten
walking visits: elapsed 0, 50, ... 450. The port incremented ``entity.delay``
before calling ``TargetingVisit.targeting_visit``, so the visit saw 50, ... 500
and the window opened one tick early (on the tenth visit instead of the
eleventh).

This pins the boundary on a real battle: a fresh unit at elapsed 450 still sees
only a lane-consistent princess tower, while at 500 and 550 the nearer
lane-crossing tower is allowed to win. Source: crforge @
1f4243c4aec474199ba83edc329b651686c350c6.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit
from crsim.targeting import LANE_RESTRICTION_TIME_MS


class DelayOrderTest(unittest.TestCase):
    def setUp(self):
        self.battle = Battle()
        # The side-1 princess towers become the two default candidates: the
        # lane-consistent one at x=7000 (lane 1) and the lane-crossing one at
        # x=5500 (lane 2), which is 500 units nearer in x. The king at
        # (9000, 29000) stays the seed, far enough away not to be chosen.
        self.left = [u for u in self.battle.units
                     if u.side == 1 and u.slot == "left"][0]
        self.right = [u for u in self.battle.units
                      if u.side == 1 and u.slot == "right"][0]
        self.left.entity.x, self.left.entity.y = 7000, 25500
        self.left.entity.lane = 1
        self.right.entity.x, self.right.entity.y = 5500, 25500
        self.right.entity.lane = 2
        self.unit = Unit(self.battle, self.battle._new_id(), 0, "troop",
                         6000, 10000, "Knight")
        self.unit.entity.state = S.MOVING
        self.battle._register(self.unit)
        self.battle._rebuild_index()
        self.assertEqual(self.unit.entity.lane, 1)

    def visit(self, elapsed_ms):
        """One targeting visit with the unit's pre-step elapsed time pinned."""
        self.unit.entity.x, self.unit.entity.y = 6000, 10000
        self.unit.entity.delay = elapsed_ms
        self.unit.target.reference = None
        self.unit.target.previous_reference = None
        self.battle._rebuild_index()
        self.battle._tick_unit(self.unit)
        return self.unit.target.reference

    def chosen(self, elapsed_ms):
        reference = self.visit(elapsed_ms)
        self.assertIsNotNone(reference)
        return reference.entity.lane

    def test_the_lane_window_opens_at_500_not_at_the_tenth_visit(self):
        self.assertEqual(LANE_RESTRICTION_TIME_MS, 500)
        # Before 500 the lane-crossing tower is skipped, so the lane-consistent
        # tower at x=7000 wins even though it is further away in x.
        self.assertEqual(self.chosen(450), 1)
        # At and past 500 the x-position rule may take the nearer crossing one.
        self.assertEqual(self.chosen(500), 2)
        self.assertEqual(self.chosen(550), 2)

    def test_the_visit_sees_the_pre_step_elapsed_time(self):
        seen = []
        original = self.unit.selection.default_target

        def recording_default_target():
            seen.append(self.unit.entity.delay)
            return original()

        self.unit.selection.default_target = recording_default_target
        self.visit(450)
        # The visit read 450; only the end of the tick added its own 50 ms.
        self.assertEqual(seen, [450])
        self.assertEqual(self.unit.entity.delay, 500)


if __name__ == "__main__":
    unittest.main()
