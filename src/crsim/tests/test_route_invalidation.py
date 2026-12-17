"""Building placement invalidates a held route: the crforge flag hand-off and retention rule.

The audit in ``test_reroute.py`` (c0c96c2) measured two defects on the routing path:

* ``Battle.step`` called ``FootprintOverlay.build_overlay`` but never copied
  ``grid.changed`` into ``grid.change_flags``, so ``Movement.prepare_route``'s
  ``overlay_changed`` was always false in a battle and a placed building never
  invalidated a held route.  crforge publishes the copy at
  ``core/src/main/java/org/crforge/core/battle/unit/BattleWorld.java:1362-1363``.
* ``movement.route_retention_affects`` compared old-route cell changes with
  ``current[node] != previous[node]`` instead of crforge's two-case rule at
  ``core/src/main/java/org/crforge/core/pathfinding/move/RouteRetention.java:49-77``:
  the old route crosses a free->occupied cell, or the new route uses an
  occupied->free cell.  An empty route on either side always replaces.

This module pins the corrected behaviour.  All measurements are on the real
``Battle`` with no monkeypatching; a side-0 Knight walks from (3500, 19000) down
the left lane to the side-1 left princess at (3500, 25500), and a side-0 building
is spawned at tick 10 ahead of, on, on the next waypoint of, or behind it.

Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.movement import prepare_route, route_retention_affects
from crsim.route import Route

WIDTH = 36
TICK_PLACE = 10
TICKS = 140

# The Knight's route just before the placement tick: goal first, next waypoint last.
BEFORE = ((7, 48), (7, 47), (7, 46), (7, 45), (7, 44), (7, 43), (7, 42), (7, 41))

# Measured (crforge hand-off) routes after the placement tick.
DETOUR_1000 = ((7, 48), (7, 47), (7, 46), (7, 45), (6, 44), (6, 43), (6, 42), (6, 41))
DETOUR_1500 = ((7, 48), (6, 47), (6, 46), (6, 45), (6, 44), (6, 43), (6, 42), (7, 41))

BASELINE_ARRIVAL = {"Knight": 65, "Minion": 29}
FLYING_ROUTE = ((6, 45),)


def _cells(route):
    """A route's row-major ids as (column, row) pairs, goal first."""
    return tuple((node % WIDTH, node // WIDTH) for node in route.to_array())


def _run(unit_card, building_card, mode, gap, tick_place=TICK_PLACE, ticks=TICKS):
    """One measured walk against the unpatched battle."""
    battle = Battle()
    battle._spawn(0, unit_card, 3500, 19000, deploy_ms=0)
    unit = [u for u in battle.units if u.card == unit_card][0]
    queries = unit.movement_queries

    calls = []
    real_search = queries.search

    def search(*args):
        route = real_search(*args)
        calls.append((tick, _cells(route)))
        return route

    queries.search = search

    before = None
    after = None
    arrival = None
    searched_at_placement = False
    for tick in range(ticks):
        if tick == tick_place:
            entity = unit.entity
            before = _cells(unit.movement.route)
            if mode == "ahead":
                x, y = entity.x, entity.y + gap
            elif mode == "behind":
                x, y = entity.x, entity.y - gap
            elif mode == "on":
                x, y = entity.x, entity.y
            else:
                raise ValueError("unknown placement mode %r" % (mode,))
            battle._spawn(0, building_card, x, y, deploy_ms=0)

        battle.step()
        route = _cells(unit.movement.route)
        searched = any(call_tick == tick for call_tick, _ in calls)
        if tick == tick_place:
            searched_at_placement = searched
        if tick >= tick_place and after is None:
            after = route
        if arrival is None and unit.entity.state == S.ATTACKING:
            arrival = tick

    return {
        "before": before,
        "after": after,
        "searches": tuple(t for t, _ in calls if t >= tick_place),
        "arrival": arrival,
        "searched_at_placement": searched_at_placement,
        "ground": queries.ground(),
        "air": unit.entity.air,
    }


def _baseline(unit_card):
    battle = Battle()
    battle._spawn(0, unit_card, 3500, 19000, deploy_ms=0)
    unit = [u for u in battle.units if u.card == unit_card][0]
    for tick in range(TICKS):
        battle.step()
        if unit.entity.state == S.ATTACKING:
            return tick
    return None


def _reference_retention(current, previous, old_route, new_route):
    """RouteRetention.overlayChangeAffectsRoutes, transcribed literally.

    crforge @ 1f4243c4aec474199ba83edc329b651686c350c6,
    core/src/main/java/org/crforge/core/pathfinding/move/RouteRetention.java:49-77.
    """
    if old_route.is_empty() or new_route.is_empty():
        return True
    for node in old_route.to_array():
        if node < 0 or node >= len(previous) or node >= len(current):
            continue
        if previous[node] != 0:
            continue
        if current[node] > 0:
            return True
    for node in new_route.to_array():
        if node < 0 or node >= len(previous) or node >= len(current):
            continue
        if previous[node] < 1 or current[node] != 0:
            continue
        return True
    return False


# Overlay arrays are eight cells; only the named cells are non-zero.
ZERO = (0,) * 8


def _overlay(**values):
    cells = list(ZERO)
    for index, value in values.items():
        cells[int(index[1:])] = value
    return tuple(cells)


# label, previous overlay, current overlay, old route, new route, expected answer
RETENTION_CASES = (
    ("no change", _overlay(), _overlay(), (2, 3), (2, 3), False),
    ("old route becomes occupied", _overlay(), _overlay(c3=50), (2, 3), (2, 4), True),
    ("old route cell frees, new route avoids it",
     _overlay(c3=50), _overlay(), (2, 3), (2, 4), False),
    ("new route uses a freed cell",
     _overlay(c5=50), _overlay(), (2, 3), (2, 5), True),
    ("new route uses a still occupied cell",
     _overlay(c5=50), _overlay(c5=50), (2, 3), (2, 5), False),
    ("old route cell stays occupied",
     _overlay(c3=50), _overlay(c3=50), (2, 3), (2, 4), False),
    ("new route is empty", _overlay(), _overlay(), (2, 3), (), True),
    ("old route is empty", _overlay(), _overlay(), (), (2,), True),
    ("both routes are empty", _overlay(), _overlay(), (), (), True),
    ("old route has an out-of-range node", _overlay(), _overlay(), (2, 999), (2,), False),
)

# The six cases the audit measured as disagreements before the fix.
FORMER_DISAGREEMENTS = (
    "old route cell frees, new route avoids it",
    "new route uses a freed cell",
    "new route is empty",
    "old route is empty",
    "both routes are empty",
    "old route has an out-of-range node",
)


class RetentionRuleTest(unittest.TestCase):
    """The port's retention rule now answers exactly as the reference transcription."""

    def test_every_case_matches_the_reference_rule(self):
        for label, previous, current, old, new, expected in RETENTION_CASES:
            reference = _reference_retention(
                current, previous, Route.of(*old), Route.of(*new))
            actual = route_retention_affects(
                list(current), list(previous), Route.of(*old), Route.of(*new))
            self.assertEqual(reference, expected, label)
            self.assertEqual(actual, reference, label)

    def test_the_six_former_disagreements_are_resolved(self):
        cases = {case[0]: case for case in RETENTION_CASES}
        found = []
        for label in FORMER_DISAGREEMENTS:
            _, previous, current, old, new, expected = cases[label]
            actual = route_retention_affects(
                list(current), list(previous), Route.of(*old), Route.of(*new))
            if actual != expected:
                found.append(label)
        self.assertEqual(tuple(found), ())

    def test_an_empty_new_route_always_replaces_the_held_route(self):
        old = Route.of(2, 3)
        self.assertTrue(route_retention_affects(
            list(ZERO), list(ZERO), old, Route()))
        # Empty is a change even when the overlays are identical and the saved
        # route's cells did not move.
        self.assertTrue(route_retention_affects(
            list(_overlay(c2=50)), list(_overlay(c2=50)), old, Route()))

    def test_out_of_range_nodes_are_ignored_not_changes(self):
        old = Route.of(2, 999)
        self.assertFalse(route_retention_affects(
            list(ZERO), list(ZERO), old, Route.of(2)))


class _Component:
    def __init__(self, route):
        self.route = route
        self.explicit_x = -1
        self.explicit_y = -1
        self.route_leads_away = 0


class _Owner:
    x = 500
    y = 500


class _Grid:
    width = 8

    def __init__(self, flag):
        self.current = [0] * 64
        self.previous = [0] * 64
        self.change_flags = [flag, 0]


class _Globals:
    friendly_only_occlusions = False
    same_path_epsilon = 1


class _Chain:
    def __init__(self):
        self.marks = []

    def mark(self, name):
        self.marks.append(name)

    def direction_init(self):
        self.marks.append("direction_init")


class _Queries:
    def __init__(self, found):
        self.found = found
        self.searches = 0

    def game_mode_goal(self):
        return (5 << 16) | 7

    def ground(self):
        return 1

    def search(self, *args):
        self.searches += 1
        return self.found

    def search_counter(self):
        pass


class EmptySearchTest(unittest.TestCase):
    """A search that finds nothing vacates the held route through prepare_route."""

    def test_an_empty_search_result_drops_the_saved_route(self):
        saved = Route.of(7 * 8 + 5, 7 * 8 + 6)
        component = _Component(saved)
        queries = _Queries(Route())

        prepare_route(component, _Owner(), _Grid(1), _Globals(), None, queries,
                      _Chain())

        self.assertEqual(queries.searches, 1)
        self.assertTrue(component.route.is_empty())

    def test_the_same_search_keeps_a_route_that_still_fits(self):
        # Control: when the new route is non-empty and no overlay cell it uses
        # changed, the saved route survives.
        saved = Route.of(7 * 8 + 5, 7 * 8 + 6)
        component = _Component(saved)
        queries = _Queries(Route.of(7 * 8 + 5, 7 * 8 + 4))

        prepare_route(component, _Owner(), _Grid(1), _Globals(), None, queries,
                      _Chain())

        self.assertEqual(queries.searches, 1)
        self.assertEqual(component.route, saved)


class BattleFlagHandOffTest(unittest.TestCase):
    """Battle.step publishes the build's per-side changed bits into change_flags."""

    def test_a_placed_building_publishes_its_side_flag(self):
        battle = Battle()
        battle._spawn(0, "Knight", 3500, 19000, deploy_ms=0)
        knight = [u for u in battle.units if u.card == "Knight"][0]
        for _ in range(TICK_PLACE):
            battle.step()
        hash_before = list(battle.grid.hash)
        battle._spawn(0, "Tesla", knight.entity.x, knight.entity.y + 1500,
                      deploy_ms=0)
        battle.step()

        self.assertEqual(battle.grid.changed, [1, 0])
        self.assertEqual(battle.grid.change_flags, [1, 0])
        self.assertIsNot(battle.grid.change_flags, battle.grid.changed)
        self.assertNotEqual(battle.grid.hash[0], hash_before[0])

    def test_the_flag_is_cleared_once_the_overlay_settles(self):
        battle = Battle()
        battle._spawn(0, "Knight", 3500, 19000, deploy_ms=0)
        knight = [u for u in battle.units if u.card == "Knight"][0]
        for _ in range(TICK_PLACE):
            battle.step()
        battle._spawn(0, "Tesla", knight.entity.x, knight.entity.y + 1500,
                      deploy_ms=0)
        battle.step()
        battle.step()

        self.assertEqual(battle.grid.changed, [0, 0])
        self.assertEqual(battle.grid.change_flags, [0, 0])


class GroundPlacementTest(unittest.TestCase):
    """Ground units replan on the placement tick and the published routes hold."""

    @classmethod
    def setUpClass(cls):
        cls.ahead_1000 = _run("Knight", "Tesla", "ahead", 1000)
        cls.ahead_1500 = _run("Knight", "Tesla", "ahead", 1500)
        cls.behind = _run("Knight", "Tesla", "behind", 1500)
        cls.on_unit = _run("Knight", "Tesla", "on", 0)

    def test_a_tesla_ahead_1000_reroutes_on_the_placement_tick(self):
        measured = self.ahead_1000
        self.assertEqual(measured["before"], BEFORE)
        self.assertTrue(measured["searched_at_placement"])
        self.assertEqual(measured["searches"], (10, 23, 32))
        self.assertEqual(measured["after"], DETOUR_1000)
        self.assertNotEqual(measured["after"], measured["before"])
        self.assertEqual(measured["arrival"], 92)

    def test_a_tesla_ahead_1500_reroutes_on_the_placement_tick(self):
        measured = self.ahead_1500
        self.assertEqual(measured["before"], BEFORE)
        self.assertTrue(measured["searched_at_placement"])
        self.assertEqual(measured["searches"], (10, 17, 26))
        self.assertEqual(measured["after"], DETOUR_1500)
        self.assertNotEqual(measured["after"], measured["before"])
        self.assertEqual(measured["arrival"], 79)

    def test_a_building_behind_triggers_a_search_but_keeps_the_route(self):
        measured = self.behind
        self.assertTrue(measured["searched_at_placement"])
        self.assertEqual(measured["searches"], (10,))
        self.assertEqual(measured["after"], BEFORE)
        self.assertEqual(measured["arrival"], 65)

    def test_a_building_on_the_unit_keeps_the_held_route(self):
        measured = self.on_unit
        self.assertTrue(measured["searched_at_placement"])
        self.assertEqual(measured["searches"][:2], (10, 12))
        self.assertEqual(measured["after"], BEFORE)
        self.assertEqual(measured["arrival"], 88)


class FlyingUnitTest(unittest.TestCase):
    """A flying unit never searches, even with the flag published."""

    @classmethod
    def setUpClass(cls):
        cls.measured = {
            mode: _run("Minion", "Tesla", mode, gap)
            for mode, gap in (("ahead", 1500), ("on", 0), ("behind", 1500))
        }

    def test_the_minion_is_air_and_answers_ground_zero(self):
        for mode, measured in self.measured.items():
            self.assertTrue(measured["air"], mode)
            self.assertEqual(measured["ground"], 0, mode)

    def test_no_search_and_the_route_never_changes(self):
        for mode, measured in self.measured.items():
            self.assertEqual(measured["before"], FLYING_ROUTE, mode)
            self.assertEqual(measured["after"], FLYING_ROUTE, mode)
            self.assertEqual(measured["searches"], (), mode)
            self.assertFalse(measured["searched_at_placement"], mode)

    def test_arrival_is_the_plain_walk_tick(self):
        for mode, measured in self.measured.items():
            self.assertEqual(measured["arrival"], BASELINE_ARRIVAL["Minion"], mode)


class ArrivalBaselineTest(unittest.TestCase):
    """The unobstructed walk each obstacle case is compared with."""

    def test_baselines(self):
        for unit, expected in BASELINE_ARRIVAL.items():
            self.assertEqual(_baseline(unit), expected, unit)


if __name__ == "__main__":
    unittest.main()
