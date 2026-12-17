"""Building placement on a walking unit's path: the full placement table.

The experiment is a real 1v1 :class:`~crsim.battle.Battle` with one side-0 Knight at
(3500, 19000), walking down the left lane to the side-1 left princess at (3500, 25500).
At tick 10 a side-0 Tesla or Cannon is spawned either ahead of the Knight, on it,
on its next waypoint, or behind it.  The Knight's route after the placement tick,
every search tick and its first attacking tick are recorded.

History.  This module was the c0c96c2 audit: it ran every case twice, ``as is``
and with crforge's ``BattleWorld.java:1362-1363`` flag hand-off monkeypatched in,
and pinned the defects (no ``change_flags`` hand-off; a retention rule that
disagreed with ``RouteRetention.java:49-77`` on six cases).  3abdf64 fixed both in
the engine.  The unpatched battle now produces exactly the hand-off table below
for every case (measured: patched and unpatched runs are identical, field for
field), so the ``as is`` table and the monkeypatch are gone.  The parts that moved
to ``test_route_invalidation.py``:

* retention rule vs the literal reference transcription, including the six former
  disagreements and the empty-new-route case -> ``RetentionRuleTest``,
  ``EmptySearchTest``;
* the battle publishing ``changed`` into ``change_flags`` -> ``BattleFlagHandOffTest``;
* flying units never searching -> ``FlyingUnitTest``; baselines ->
  ``ArrivalBaselineTest``.

What stays here is the placement table that file does not cover: Tesla at 500,
2500 and on the next waypoint, and all four Cannon cases.

Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
  core/src/main/java/org/crforge/core/battle/unit/BattleWorld.java:1362-1363
      changeFlags is the copy of the overlay build's changed bits.
  core/src/main/java/org/crforge/core/pathfinding/move/RoutePreparation.java:97-119
      overlayChanged is read from changeFlags[ownerSide] and forces a search.
  core/src/main/java/org/crforge/core/pathfinding/move/RouteRetention.java:49-77
      keep the held route unless the old route crosses a free->occupied cell or the
      new route uses an occupied->free cell; an empty route always replaces.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle

WIDTH = 36
TICK_PLACE = 10
TICKS = 140

# The Knight's route just before the placement tick: goal first, next waypoint last.
BEFORE = ((7, 48), (7, 47), (7, 46), (7, 45), (7, 44), (7, 43), (7, 42), (7, 41))

# Routes after the placement tick.
DETOUR_500 = ((7, 48), (7, 47), (7, 46), (6, 45), (6, 44), (6, 43), (6, 42), (6, 41))
DETOUR_1000 = ((7, 48), (7, 47), (7, 46), (7, 45), (6, 44), (6, 43), (6, 42), (6, 41))
DETOUR_1500 = ((7, 48), (6, 47), (6, 46), (6, 45), (6, 44), (6, 43), (6, 42), (7, 41))
DETOUR_2500 = ((7, 48), (6, 47), (6, 46), (6, 45), (6, 44), (7, 43), (7, 42), (7, 41))
# Cannon's collision radius is 600 against Tesla's 500, so its box is wider.
CANNON_AHEAD = ((7, 48), (6, 47), (5, 46), (5, 45), (5, 44), (5, 43), (5, 42), (5, 41))
CANNON_NEAR = CANNON_AHEAD + ((5, 40),)

# (after placement, search ticks from the placement tick on, arrival tick,
#  route replaced at placement).  These are the c0c96c2 "reference hand-off"
# values; since 3abdf64 the unpatched battle reproduces them exactly.
EXPECTED = {
    ("Knight", "Tesla", "ahead", 500): (DETOUR_500, (10, 24, 32), 101, True),
    ("Knight", "Tesla", "ahead", 1000): (DETOUR_1000, (10, 23, 32), 92, True),
    ("Knight", "Tesla", "ahead", 1500): (DETOUR_1500, (10, 17, 26), 79, True),
    ("Knight", "Tesla", "ahead", 2500): (DETOUR_2500, (10, 35, 44), 81, True),
    ("Knight", "Tesla", "on", 0): (BEFORE, (10, 12, 15), 88, False),
    ("Knight", "Tesla", "waypoint", 0): (DETOUR_1000, (10, 12, 21), 78, True),
    ("Knight", "Tesla", "behind", 1500): (BEFORE, (10,), 65, False),
    ("Knight", "Cannon", "ahead", 1500): (CANNON_AHEAD, (10, 14, 23), 79, True),
    ("Knight", "Cannon", "on", 0): (CANNON_NEAR, (10, 12, 16), 95, True),
    ("Knight", "Cannon", "waypoint", 0): (CANNON_NEAR, (10, 13, 22), 79, True),
    ("Knight", "Cannon", "behind", 1500): (BEFORE, (10,), 65, False),
}

BASELINE_ARRIVAL_KNIGHT = 65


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

    previous_route = None
    before = None
    after = None
    arrival = None
    searched_at_placement = False
    vacated_at_placement = False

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
            elif mode == "waypoint":
                node = unit.movement.route.last()
                row = node // WIDTH
                col = node - row * WIDTH
                x, y = col * 500 + 250, row * 500 + 250
            else:
                raise ValueError("unknown placement mode %r" % (mode,))
            battle._spawn(0, building_card, x, y, deploy_ms=0)

        battle.step()
        route = _cells(unit.movement.route)
        searched = any(call_tick == tick for call_tick, _ in calls)

        if tick >= tick_place:
            if after is None:
                after = route
            if tick == tick_place:
                searched_at_placement = searched
                vacated_at_placement = (not searched and route != previous_route)
        if arrival is None and unit.entity.state == S.ATTACKING:
            arrival = tick
        previous_route = route

    return {
        "before": before,
        "after": after,
        "searches": tuple(t for t, _ in calls if t >= tick_place),
        "search_routes": tuple(r for t, r in calls if t >= tick_place),
        "arrival": arrival,
        "searched_at_placement": searched_at_placement,
        "vacated_at_placement": vacated_at_placement,
    }


class PlacementTableTest(unittest.TestCase):
    """Every ground placement case, on the battle as it stands."""

    @classmethod
    def setUpClass(cls):
        cls.measured = {key: _run(*key) for key in EXPECTED}

    def test_a_ground_unit_searches_on_the_placement_tick(self):
        # The published change flag forces the search (RoutePreparation.java:97-119),
        # so no case vacates a waypoint without searching any more.
        for key in EXPECTED:
            self.assertTrue(self.measured[key]["searched_at_placement"], key)
            self.assertFalse(self.measured[key]["vacated_at_placement"], key)

    def test_route_after_placement_and_search_ticks(self):
        for key, expected in EXPECTED.items():
            after, searches, arrival, replaced = expected
            measured = self.measured[key]
            self.assertEqual(measured["before"], BEFORE, key)
            self.assertEqual(measured["after"], after, key)
            self.assertEqual(measured["searches"], searches, key)
            self.assertEqual(measured["after"] != measured["before"], replaced, key)

    def test_arrival_ticks(self):
        for key, expected in EXPECTED.items():
            self.assertEqual(self.measured[key]["arrival"], expected[2], key)

    def test_a_building_ahead_replaces_the_route_at_the_placement_tick(self):
        for gap, route in ((500, DETOUR_500), (1000, DETOUR_1000),
                           (1500, DETOUR_1500), (2500, DETOUR_2500)):
            measured = self.measured[("Knight", "Tesla", "ahead", gap)]
            self.assertEqual(measured["searches"][0], TICK_PLACE, gap)
            self.assertEqual(measured["after"], route, gap)
            self.assertNotEqual(measured["after"], measured["before"], gap)

    def test_a_building_behind_is_searched_but_the_route_is_retained(self):
        for building in ("Tesla", "Cannon"):
            measured = self.measured[("Knight", building, "behind", 1500)]
            self.assertEqual(measured["searches"], (TICK_PLACE,), building)
            self.assertEqual(measured["after"], BEFORE, building)
            self.assertEqual(measured["arrival"], BASELINE_ARRIVAL_KNIGHT, building)

    def test_a_tesla_on_the_unit_does_not_replace_the_route_at_placement(self):
        # The old route does not include the unit's own cell, so RouteRetention
        # keeps it even though the search ran.  The push pass then shoves the unit
        # sideways; the endpoint follows it and the route is replanned two ticks
        # later.  The rejected search result differs from the held route.
        measured = self.measured[("Knight", "Tesla", "on", 0)]
        self.assertEqual(measured["searches"][:2], (TICK_PLACE, 12))
        self.assertEqual(measured["after"], BEFORE)
        self.assertNotEqual(measured["search_routes"][0], measured["after"])
        self.assertEqual(measured["arrival"], 88)

    def test_a_cannon_on_the_unit_replaces_the_route(self):
        # Unlike the Tesla, the Cannon placed on the unit replaces the held route on
        # the placement tick (measured; the Cannon's collision radius is 600
        # against the Tesla's 500, so its stamped box is wider).
        measured = self.measured[("Knight", "Cannon", "on", 0)]
        self.assertEqual(measured["after"], CANNON_NEAR)


class CannonTest(unittest.TestCase):
    """Cannon is a routing building in this tree and follows the same rule."""

    def test_the_shipped_cannon_row_occludes(self):
        battle = Battle()
        battle._spawn(0, "Cannon", 3500, 19000, deploy_ms=0)
        cannon = [u for u in battle.units if u.card == "Cannon"][0]
        self.assertTrue(cannon.entity.building)
        self.assertTrue(cannon.entity.occludes_cells())


if __name__ == "__main__":
    unittest.main()
