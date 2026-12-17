# The default-target rule this file measures:
#   crforge core/src/main/java/org/crforge/core/battle/unit/WorldEntity.java
#     registerCandidates(List) puts an opposing side's princess towers in with
#     selection.registerTower, but the king only in with selection.register and as
#     the seed: "The king fills the side's tower slot: it seeds the selection and is
#     no candidate itself." (WorldEntity.java:649-654)
#   crforge core/src/main/java/org/crforge/core/pathfinding/target/DefaultTargetSelection.java
#     selectDefaultTarget: the x-position rule, the LANE_RESTRICTION_TIME_MS = 500
#     lane restriction, the seed's true squared distance as the threshold, and, when
#     LOGIC_XPOS_BASED_TOWER_TARGETING is false, rankCandidates by approximate
#     squared distance.
#   crforge core/src/main/java/org/crforge/core/pathfinding/target/CandidateSelector.java
#     (85-146) and core/src/main/java/org/crforge/core/pathfinding/grid/PathfindingGlobals.java
#     (108-109): EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS = 2000 added to a crown tower's reach.
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import globals as G
from crsim import state as S
from crsim.battle import Battle, TOWER_POSITIONS
from crsim.entity import GridEntity, SpatialIndex
from crsim.fixedmath import approx_distance, squared_distance
from crsim.targeting import (
    DefaultSelectionQueries, DefaultTargetSelection, SelectionChain, TargetView,
    TargetingState, candidate_selector_select,
)
from crsim.targeting_config import TargetingConfig

# A unit's y on its own half, at the river, and the two pinned x offsets.
CENTRE_Y = 10000
RIVER_Y = 16000
# DefaultTargetSelection.LANE_RESTRICTION_TIME_MS: below this elapsed time a unit
# only considers the towers of its own lane.
FRESH_MS = 0
SETTLED_MS = 10000

# (name, x, y, lane assigned by LaneAssignment for the standard map)
PLACEMENTS = (
    ("centre", 9000, CENTRE_Y, 2),
    ("left lane", 3500, CENTRE_Y, 1),
    ("right lane", 14500, CENTRE_Y, 2),
    ("river", 9000, RIVER_Y, 2),
    ("asymmetric", 6000, CENTRE_Y, 1),
)

# Measured distance scores: (|dx|, approxDistance, approxDistance**2).
METRICS = {
    "centre": {
        "left": (5500, 17777, 316021729),
        "right": (5500, 17777, 316021729),
        "king": (0, 19000, 361000000),
        "seed": 361000000,
    },
    "left lane": {
        "left": (0, 15500, 240250000),
        "right": (11000, 20054, 402162916),
        "king": (5500, 21277, 452710729),
        "seed": 391250000,
    },
    "right lane": {
        "left": (11000, 20054, 402162916),
        "right": (0, 15500, 240250000),
        "king": (5500, 21277, 452710729),
        "seed": 391250000,
    },
    "river": {
        "left": (5500, 11777, 138697729),
        "right": (5500, 11777, 138697729),
        "king": (0, 13000, 169000000),
        "seed": 169000000,
    },
    "asymmetric": {
        "left": (2500, 16535, 273406225),
        "right": (8500, 19019, 361722361),
        "king": (3000, 20242, 409738564),
        "seed": 370000000,
    },
}

# The chosen slot with the published x-position rule on, by placement and age.
# "princesses" is the crforge candidate list (the king is only the seed), and
# now this engine's list too; "with king" is the former engine list, kept as a
# hypothetical to pin what registering the king as a candidate would choose.
SETTLED = {
    "centre": {"princesses": "left", "with king": "king"},
    "left lane": {"princesses": "left", "with king": "left"},
    "right lane": {"princesses": "right", "with king": "right"},
    "river": {"princesses": "left", "with king": "king"},
    "asymmetric": {"princesses": "left", "with king": "left"},
}
FRESH = {
    "centre": {"princesses": "right", "with king": "king"},
    "left lane": {"princesses": "left", "with king": "left"},
    "right lane": {"princesses": "right", "with king": "right"},
    "river": {"princesses": "right", "with king": "king"},
    "asymmetric": {"princesses": "left", "with king": "left"},
}
# The same two lists with LOGIC_XPOS_BASED_TOWER_TARGETING off: rankCandidates
# runs instead, and the lane restriction is only a candidate filter, not a rule.
DISTANCE_SETTLED = {
    "centre": {"princesses": "left", "with king": "left"},
    "left lane": {"princesses": "left", "with king": "left"},
    "right lane": {"princesses": "right", "with king": "right"},
    "river": {"princesses": "left", "with king": "left"},
    "asymmetric": {"princesses": "left", "with king": "left"},
}
DISTANCE_FRESH = {
    "centre": {"princesses": "left", "with king": "left"},
    "left lane": {"princesses": "left", "with king": "left"},
    "right lane": {"princesses": "right", "with king": "right"},
    "river": {"princesses": "left", "with king": "left"},
    "asymmetric": {"princesses": "left", "with king": "left"},
}


def knight_config():
    return TargetingConfig.for_unit(1200, 5500, 500, 1200, 700, True, False)


def tower_config():
    return TargetingConfig.tower("PrincessTower", 7500, 7500, 1000, 800, 0, True)


def make_owner(x=9000, y=10000, lane=2):
    entity = GridEntity()
    entity.name = "owner"
    entity.id = 7
    entity.side = 0
    entity.x = x
    entity.y = y
    entity.lane = lane
    entity.collision_radius = 500
    entity.state = S.MOVING
    entity.movement_active = True
    entity.movement_component = True
    entity.targetable = 1
    return entity


def make_crown_tower(x, y, crown=True):
    entity = GridEntity()
    entity.name = "KingTower" if crown else "Tesla"
    entity.id = 5
    entity.side = 1
    entity.x = x
    entity.y = y
    entity.lane = 2
    entity.collision_radius = 1000
    entity.building = True
    entity.crown_tower = crown
    entity.king_candidate = 1 if crown else 0
    entity.targetable = 1
    return entity


def slot_of(view):
    """The tower slot a view stands for, by the real tower geometry."""
    if view is None:
        return None
    if (view.entity.king_candidate & 1) != 0:
        return "king"
    return "left" if view.entity.x < TOWER_POSITIONS[1]["king"][0] else "right"


def metrics_of(view, x, y):
    dx = abs(view.x() - x)
    distance = approx_distance(view.x() - x, view.y() - y)
    return dx, distance, distance * distance


class TowerXRuleTest(unittest.TestCase):
    """Which of the two princess towers and the king a troop falls back to."""

    def setUp(self):
        self.battle = Battle()
        self.towers = {}
        for unit in self.battle.units:
            if unit.side == 1 and unit.kind in ("king", "princess"):
                self.towers[unit.slot] = unit.view
        self.princesses = [self.towers["left"], self.towers["right"]]
        self.with_king = self.princesses + [self.towers["king"]]

    def _unit_at(self, x, y):
        before = len(self.battle.units)
        self.battle._spawn(0, "Knight", x, y)
        return [unit for unit in self.battle.units[before:]
                if unit.card == "Knight"][-1]

    def _choose(self, unit, candidates, x_rule=True, elapsed=SETTLED_MS):
        chain = unit.selection
        unit.entity.delay = elapsed
        saved_towers = chain.registered_towers
        saved_rules = chain.rules
        chain.registered_towers = list(candidates)
        chain.rules = DefaultTargetSelection.Rules(
            x_position_based_tower_targeting=x_rule)
        try:
            chain.begin_tick()
            return chain.default_target()
        finally:
            chain.registered_towers = saved_towers
            chain.rules = saved_rules

    def _candidate_sets(self):
        return (("princesses", self.princesses), ("with king", self.with_king))

    def test_the_pinned_candidate_scores(self):
        for name, x, y, _ in PLACEMENTS:
            expected = METRICS[name]
            for slot in ("left", "right", "king"):
                self.assertEqual(metrics_of(self.towers[slot], x, y),
                                 expected[slot], "%s/%s" % (name, slot))
            self.assertEqual(squared_distance(x, y, self.towers["king"].x(),
                                              self.towers["king"].y()),
                             expected["seed"], name)

    def test_the_candidate_list_and_chosen_target_by_placement(self):
        for name, x, y, lane in PLACEMENTS:
            unit = self._unit_at(x, y)
            self.assertEqual(unit.entity.lane, lane, name)
            # This engine's own registration, observed on the live chain.
            # Re-pinned (was left, right, king): the engine now registers only
            # the princesses as tower candidates and the king as the seed, as
            # crforge WorldEntity.registerCandidates (WorldEntity.java:649-657
            # @ 1f4243c4) does.
            self.assertEqual([slot_of(view) for view in unit.selection.registered_towers],
                             ["left", "right"], name)
            self.assertIs(unit.selection.seed, self.towers["king"], name)
            for label, candidates in self._candidate_sets():
                for age, elapsed, expected in (
                        ("fresh", FRESH_MS, FRESH[name][label]),
                        ("settled", SETTLED_MS, SETTLED[name][label])):
                    chosen = self._choose(unit, candidates, True, elapsed)
                    self.assertEqual(slot_of(chosen), expected,
                                     "%s/%s/%s" % (name, label, age))
                    print("\n  %-10s %-10s %-5s cands=%-14s chosen=%s"
                          % (name, label, age,
                             ",".join(slot_of(view) for view in candidates),
                             slot_of(chosen)))
        print("")

    def test_the_king_in_the_candidate_list_is_a_known_divergence(self):
        """FORMER DIVERGENCE: crforge never registers the king as a candidate.

        WorldEntity.registerCandidates registers it as a view and the seed only.
        This engine once added it with register_tower, so the x-position rule
        could choose the king (dx = 0) at the centre and river; the live chain
        now matches crforge (pinned in the placement test). The "current" lists
        below are that former king-included list, passed in explicitly.
        """
        centre = self._unit_at(9000, CENTRE_Y)
        river = self._unit_at(9000, RIVER_Y)
        king = self.towers["king"]

        for name, unit, x, y in (("centre", centre, 9000, CENTRE_Y),
                                 ("river", river, 9000, RIVER_Y)):
            self.assertEqual(metrics_of(king, x, y), METRICS[name]["king"])
            self.assertEqual(metrics_of(king, x, y)[2], METRICS[name]["seed"])

            crforge = self._choose(unit, self.princesses, True, SETTLED_MS)
            current = self._choose(unit, self.with_king, True, SETTLED_MS)
            self.assertEqual(slot_of(crforge), "left", name)
            self.assertEqual(slot_of(current), "king", name)
            self.assertLess(METRICS[name]["left"][2], METRICS[name]["seed"], name)

            # A fresh unit has the 500 ms lane restriction on: unit lane 2 skips
            # the left princess (lane 1), so crforge takes the right one.
            crforge_fresh = self._choose(unit, self.princesses, True, FRESH_MS)
            current_fresh = self._choose(unit, self.with_king, True, FRESH_MS)
            self.assertEqual(slot_of(crforge_fresh), "right", name)
            self.assertEqual(slot_of(current_fresh), "king", name)
            self.assertEqual(unit.entity.lane, 2, name)

            print("\n  KNOWN %-6s crforge settled=left (score %d < seed %d), "
                  "fresh=right (left filtered by lane<500ms); current=%s "
                  "(king dx=0, score %d == seed)"
                  % (name, METRICS[name]["left"][2], METRICS[name]["seed"],
                     slot_of(current), METRICS[name]["king"][2]))
        print("")

    def test_the_x_position_global_changes_the_answer(self):
        self.assertTrue(G.LOGIC_XPOS_BASED_TOWER_TARGETING)
        self.assertTrue(DefaultTargetSelection.Rules.standard()
                        .x_position_based_tower_targeting)

        centre = self._unit_at(9000, CENTRE_Y)
        river = self._unit_at(9000, RIVER_Y)
        for name, unit in (("centre", centre), ("river", river)):
            for age, elapsed, on_expected, off_expected in (
                    ("fresh", FRESH_MS, "right", "left"),
                    ("settled", SETTLED_MS, "left", "left")):
                on = self._choose(unit, self.princesses, True, elapsed)
                off = self._choose(unit, self.princesses, False, elapsed)
                self.assertEqual(slot_of(on), on_expected,
                                 "%s/%s/on" % (name, age))
                self.assertEqual(slot_of(off), off_expected,
                                 "%s/%s/off" % (name, age))
                print("\n  GLOBAL %-6s %-7s xpos=True -> %-5s xpos=False -> %s"
                      % (name, age, slot_of(on), slot_of(off)))

            # With the king in this engine's list the switch is louder: the x rule
            # takes the king, the distance ranking takes the left princess.
            on = self._choose(unit, self.with_king, True, SETTLED_MS)
            off = self._choose(unit, self.with_king, False, SETTLED_MS)
            self.assertEqual(slot_of(on), "king", name)
            self.assertEqual(slot_of(off), "left", name)
            print("\n  GLOBAL %-6s with king: xpos=True -> king, "
                  "xpos=False -> left" % name)

        for name, x, y, _ in PLACEMENTS:
            unit = self._unit_at(x, y)
            for label, candidates in self._candidate_sets():
                for age, elapsed in (("fresh", FRESH_MS),
                                     ("settled", SETTLED_MS)):
                    expected = (SETTLED if elapsed == SETTLED_MS else FRESH)
                    self.assertEqual(
                        slot_of(self._choose(unit, candidates, True, elapsed)),
                        expected[name][label], "%s/%s/%s/on" % (name, label, age))
                    expected_off = (DISTANCE_SETTLED if elapsed == SETTLED_MS
                                    else DISTANCE_FRESH)
                    self.assertEqual(
                        slot_of(self._choose(unit, candidates, False, elapsed)),
                        expected_off[name][label],
                        "%s/%s/%s/off" % (name, label, age))
        print("")


class CrownTowerSightBonusTest(unittest.TestCase):
    """The +2000 EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS reach, measured at its edge."""

    def _acquire(self, distance, crown=True):
        owner = make_owner()
        state = TargetingState()
        state.owner = owner
        state.config = knight_config()
        state.movement_component_active = True
        tower = TargetView(make_crown_tower(9000, CENTRE_Y + distance, crown),
                           tower_config())
        index = SpatialIndex(36, 64)
        index.rebuild([owner, tower.entity])
        chain = SelectionChain(index, state, 64)
        chain.register(tower)
        # Answer None as the default target so only a candidate the selector
        # actually reaches becomes the reference.
        chain.default_selection_queries = DefaultSelectionQueries(alternate_goal_mode=True)
        candidate_selector_select(state, False, False, chain, chain.outcome)
        return state.reference is tower

    def test_the_bonus_extends_a_crown_towers_reach_from_7000_to_9000(self):
        self.assertEqual(G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS, 2000)
        # sight 5500 + collision radius 500 = 6000, tower radius 1000, crown +2000.
        self.assertTrue(self._acquire(8999))
        self.assertFalse(self._acquire(9000))
        self.assertFalse(self._acquire(9100))
        # Without the crown flag the same reach is radius 1000 + sight 6000 = 7000,
        # inclusive at exactly 7000 because only the spatial query is strict.
        self.assertTrue(self._acquire(6999, crown=False))
        self.assertTrue(self._acquire(7000, crown=False))
        self.assertFalse(self._acquire(7001, crown=False))
        with mock.patch.object(G, "EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS", 0):
            self.assertTrue(self._acquire(6999))
            self.assertFalse(self._acquire(7000))
            self.assertFalse(self._acquire(8999))
        print("\n  CROWN SIGHT: reach 7000 without the bonus, 9000 with it; "
              "crown edge 8999/9000 (query strict), plain building edge 7000/7001")
        print("")


if __name__ == "__main__":
    unittest.main()
