"""The optional C speedups (crsim/_cext) answer exactly as the pure-Python loops.

The C module is optional (python tools/build_cext.py builds it). Without it the
side-by-side tests skip and only the loader and pin tests run. With it, each C entry
point is run against the Python loop it replaces on seeded random inputs, and the
loader is shown to refuse a module built from another source or ABI.

The pins at the bottom hash the Python loops the C code mirrors: when one changes,
mirror the change in speedups.c, bump ABI_VERSION in speedups.c and _cext/__init__.py,
rebuild, and re-pin here with the reason.
"""

import hashlib
import contextlib
import inspect
import os
import random
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from collections import Counter  # noqa: E402
from unittest import mock  # noqa: E402

import native_compare  # noqa: E402
from crsim import battle as battle_module  # noqa: E402
from crsim import cell_grid as cell_grid_module  # noqa: E402
from crsim import footprint_overlay  # noqa: E402
from crsim import movement as movement_module  # noqa: E402
from crsim import reference_endpoint  # noqa: E402
from crsim import _cext  # noqa: E402
from crsim import entity as entity_module  # noqa: E402
from crsim import fixedmath  # noqa: E402
from crsim import globals as G  # noqa: E402
from crsim import match_side as match_side_module  # noqa: E402
from crsim import route_search as route_search_module  # noqa: E402
from crsim import targeting as targeting_module  # noqa: E402
from crsim import timeline as timeline_module  # noqa: E402
from crsim.entity import EntityFlags, GridEntity, SpatialIndex, SpatialQuery  # noqa: E402
from crsim.route_search import _Buffers, _Run  # noqa: E402
from crsim.targeting import (  # noqa: E402
    MODE_RECHECK, MODE_TAKE, STATE_MOVING, AttackRange, DefaultSelectionQueries,
    DefaultTargetSelection, RangeTest, SelectionChain,
    TargetPriority, TargetView, TargetingState, ValidatorQueries, _select_python,
    reference_validator_validate,
)
from crsim.targeting_config import (  # noqa: E402
    NO_OVERRIDE, NONE_ENTRY, AttackSequenceEntry, TargetingConfig,
)

C_LOADED = _cext.route_search is not None


def python_search(width, height, costs, lookup, start, goal, method, weight, acc, refresh,
                  reopen, budget):
    buffers = _Buffers()
    field = list(costs) if costs is not None else buffers.unpriced_cost_field(width * height)
    result = _Run(width, height, field, lookup, start, goal, method, weight, acc, refresh,
                  reopen, buffers).run(budget)
    return list(result.route._nodes), list(result.counters), result.remaining_budget


def outcome(search, args):
    """The search's answer as a tuple, or the exception it raised as (type, message)."""
    try:
        got = search(*args)
    except (RuntimeError, ValueError) as e:
        return type(e), str(e)
    return tuple(got)


def random_field(rng, width, height):
    walls = rng.random() * 0.4
    return [-1 if rng.random() < walls else rng.choice((1, 1, 1, 2, 5, 40, 1000, 2 ** 30))
            for _ in range(width * height)]


@unittest.skipUnless(C_LOADED, "C speedups not loaded: " + _cext.STATUS)
class RouteSearchCTest(unittest.TestCase):
    def test_matches_python_on_random_fields(self):
        rng = random.Random(20261201)
        for case in range(1500):
            width = rng.randint(1, 14)
            height = rng.randint(1, 14)
            field = random_field(rng, width, height)
            cells = width * height
            start = rng.randrange(cells)
            goal = rng.randrange(cells)
            acc = rng.random() < 0.3
            method = rng.choice((0, 1, 2))
            weight = rng.choice((0, 1, 5, 10, 2 ** 20))
            refresh = rng.random() < 0.7
            reopen = rng.random() < 0.4
            budget = rng.choice((0, 0, 1, 3, 17))
            use_lookup = rng.random() < 0.5
            asked = []

            def lookup(c, r, field=field, width=width, asked=asked):
                asked.append((c, r))
                return field[r * width + c]
            args = (width, height, None if use_lookup else field,
                    lookup if use_lookup else None, start, goal, method, weight, acc,
                    refresh, reopen, budget)
            want = outcome(python_search, args)
            want_asked = list(asked)
            del asked[:]
            got = outcome(_cext.route_search, args)
            self.assertEqual(got, want, "case %d" % case)
            # Cells are priced in the same order, each once.
            self.assertEqual(asked, want_asked, "case %d" % case)

    def test_standard_arena_searches_match(self):
        from crsim import globals as G
        from crsim.cell_costs import cost_lookup, standard as standard_costs
        from crsim.cell_grid import CellGrid
        from crsim.footprint_overlay import build_overlay
        from crsim.tests.test_conformance_routing import standard_towers
        from crsim.tilemap import standard_1v1
        from crsim import state as S
        grid = CellGrid(standard_1v1(), True, 100)
        build_overlay(grid, standard_towers())
        rng = random.Random(7)
        for _ in range(300):
            lane = rng.choice((0, 1))
            water = rng.choice((0, 1))
            lookup = cost_lookup(grid, standard_costs(), S.MOVING, lane, water, 0)
            start = rng.randrange(36 * 64)
            goal = rng.randrange(36 * 64)
            args = (36, 64, None, lookup, start, goal, G.PATHFINDING_HEURISTIC_METHOD,
                    G.PATHFINDING_DEFAULTHEURISTIC_COST, not G.NEW_PATHFINDING_CODE,
                    G.PATHFINDING_REFRESH_OPENNODES, G.PATHFINDING_REOPEN_CLOSEDNODES, 0)
            got = _cext.route_search(*args)
            self.assertEqual((got[0], got[1], got[2]), python_search(*args))

    def test_errors_match(self):
        with self.assertRaises(ValueError):
            _cext.route_search(4, 4, None, lambda c, r: 1, 0, 16, 1, 5, False, True, False, 0)

        def boom(c, r):
            raise KeyError("lookup failed")
        with self.assertRaises(KeyError):
            _cext.route_search(4, 4, None, boom, 0, 15, 1, 5, False, True, False, 0)

    def test_search_with_lookup_uses_c(self):
        calls = []
        real = route_search_module._c_search

        def spy(*args):
            calls.append(args)
            return real(*args)
        route_search_module._c_search = spy
        try:
            result = route_search_module.search_with_lookup(
                4, 4, lambda c, r: 1, 0, 15, 1, 5, False, True, False, 0, _Buffers())
        finally:
            route_search_module._c_search = real
        self.assertEqual(len(calls), 1)
        self.assertEqual(result.route._nodes,
                         python_search(4, 4, None, lambda c, r: 1, 0, 15, 1, 5, False, True,
                                       False, 0)[0])


def random_entities(rng, count):
    entities = []
    for i in range(count):
        e = GridEntity()
        e.x = rng.randint(-2000, 20000)
        e.y = rng.randint(-2000, 34000)
        e.side = rng.choice((0, 1, 100, 3, -2))
        e.collision_radius = rng.choice((0, 1, 300, 500, 1200, 46341))
        e.type = rng.randint(0, 5)
        e.movement_active = rng.random() < 0.5
        e.crown_tower = rng.random() < 0.1
        entities.append(e)
    return entities


@unittest.skipUnless(C_LOADED, "C speedups not loaded: " + _cext.STATUS)
class SpatialQueryCTest(unittest.TestCase):
    def _python(self, index, query):
        saved = entity_module._c_spatial_query
        entity_module._c_spatial_query = None
        try:
            result = index.query(query)
        finally:
            entity_module._c_spatial_query = saved
        index.release(result)
        return result

    def test_matches_python_on_random_boards(self):
        rng = random.Random(1201)
        for case in range(400):
            index = SpatialIndex(18, 32)
            entities = random_entities(rng, rng.randint(0, 60))
            index.rebuild(entities)
            for _ in range(25):
                query = SpatialQuery(rng.randint(-3000, 21000), rng.randint(-3000, 35000),
                                     rng.choice((0, 1, 500, 1500, 4000, 12000, 50000)), 0,
                                     rng.random() < 0.3, False,
                                     rng.choice((0, 0, 1, 2, 5, 63, -1)),
                                     rng.choice((-1, -1, 0, 1, 2)))
                want = self._python(index, query)
                got = index.query(query)
                index.release(got)
                self.assertEqual([id(e) for e in got], [id(e) for e in want], "case %d" % case)
            # Entities move after the index was built: the query reads them live.
            for e in entities:
                e.x += rng.randint(-600, 600)
                e.y += rng.randint(-600, 600)
            query = SpatialQuery(9000, 16000, 6000, 0, True, False, 0, -1)
            got = index.query(query)
            index.release(got)
            self.assertEqual([id(e) for e in got],
                             [id(e) for e in self._python(index, query)], "moved %d" % case)

    def _state(self, index):
        if index._boxes is not None:                 # the C rebuild leaves the buckets empty
            index._fill_buckets()
        return (index.cells, index._touched, [id(e) for e in index.entities],
                dict(index._slots), index.populated, index._columns)

    def test_rebuild_and_columns_match_python(self):
        rng = random.Random(1203)
        c_index, py_index = SpatialIndex(18, 32), SpatialIndex(18, 32)
        for case in range(1500):
            entities = random_entities(rng, rng.randint(0, 50))
            for e in entities:
                e.collision_radius = rng.choice((0, 1, 300, 500, 1200, 3000))
                if rng.random() < 0.1:
                    e.x = rng.randint(-5000, 25000)
            if entities and rng.random() < 0.2:
                entities.append(rng.choice(entities))        # inserted twice
            c_index.rebuild(list(entities))
            saved = entity_module._c_index_rebuild
            entity_module._c_index_rebuild = None
            try:
                py_index.rebuild(list(entities))
            finally:
                entity_module._c_index_rebuild = saved
            self.assertEqual(self._state(c_index), self._state(py_index), "case %d" % case)
            saved = entity_module._c_index_columns
            entity_module._c_index_columns = None
            try:
                want = py_index._build_columns()
            finally:
                entity_module._c_index_columns = saved
            got = c_index._build_columns()
            self.assertEqual(got, want, "case %d" % case)
            self.assertEqual([[id(b) for _, b in col] for col in got],
                             [[id(c_index.cells[cx * c_index.high + cy]) for cy, _ in col]
                              for cx, col in enumerate(got)])

    def test_candidate_views_match_python(self):
        # SelectionChain.candidates fused in C (index_views): the query, kings_last and
        # the id -> view map, against the Python query and _views_of.
        rng = random.Random(1204)
        for case in range(800):
            index = SpatialIndex(18, 32)
            entities = random_entities(rng, rng.randint(0, 40))
            index.rebuild(entities)
            views = {id(e): (None if rng.random() < 0.05 else TargetView(e, None))
                     for e in entities if rng.random() < 0.9}
            chain = SelectionChain(index, TargetingState(), 64)
            chain.views = views
            for _ in range(10):
                x, y = rng.randint(-3000, 21000), rng.randint(-3000, 35000)
                radius = rng.choice((0, 1, 500, 1500, 4000, 9000, 50000))
                exclude = rng.choice((-1, 0, 1, 2))
                if rng.random() < 0.05:
                    index.free_result_lists = 0
                got = _cext.index_views(index, views, x, y, radius, exclude)
                pool = index.free_result_lists
                saved = (entity_module._c_spatial_query, targeting_module._c_index_views)
                entity_module._c_spatial_query = None
                try:
                    want = chain._views_of(index.query(
                        SpatialQuery(x, y, radius, 0, True, False, 0, exclude)))
                finally:
                    entity_module._c_spatial_query = saved[0]
                self.assertIsNot(got, NotImplemented)
                self.assertEqual([id(v) for v in got], [id(v) for v in want], "case %d" % case)
                self.assertEqual(index.free_result_lists, pool)
                index.free_result_lists = 10

    def test_slot_reads_follow_a_patched_class(self):
        # The C reads cache a __slots__ member's offset per type version: a class
        # attribute patched afterwards (a property here) must be seen.
        index = SpatialIndex(18, 32)
        entities = random_entities(random.Random(9), 6)
        for i, e in enumerate(entities):
            e.id = i
            e.collision_radius = 400
            e.crown_tower = False
            e.x, e.y, e.side = 8000 + 300 * i, 15000 + 250 * i, i & 1
        index.rebuild(entities)
        views = {id(e): TargetView(e, None) for e in entities}
        args = (index, views, 9000, 16000, 5000, -1)
        before = [v.entity.id for v in _cext.index_views(*args)]
        self.assertEqual(sorted(before), list(range(6)))
        with mock.patch.object(GridEntity, "crown_tower", property(lambda self: self.id == 2)):
            patched = [v.entity.id for v in _cext.index_views(*args)]
        self.assertEqual(patched, [i for i in before if i != 2] + [2])
        self.assertEqual([v.entity.id for v in _cext.index_views(*args)], before)

    def test_rebuild_falls_back_untouched(self):
        index = SpatialIndex(18, 32)
        entities = random_entities(random.Random(4), 8)
        for e in entities:
            e.collision_radius = 500
        index.rebuild(entities)
        before = self._state(index)
        entities[3].x = 2 ** 40                      # outside +-2^30: Python's job
        self.assertFalse(_cext.index_rebuild(index, entities))
        self.assertEqual(self._state(index), before)
        index.rebuild(entities)                     # the Python rebuild takes over
        self.assertEqual(len(index.entities), 8)

    def test_out_of_range_input_falls_back(self):
        index = SpatialIndex(18, 32)
        entities = random_entities(random.Random(3), 10)
        for e in entities:
            e.collision_radius = 500
            e.x = 9000
            e.y = 16000
        index.rebuild(entities)
        query = SpatialQuery(9000, 16000, 40000, 0, False, False, 0, -1)
        columns = index._columns if index._columns is not None else index._build_columns()
        args = (columns, index.entities, 0, index.width - 1, 0, index.high - 1, 9000, 16000)
        self.assertIsNotNone(_cext.spatial_query(*args, 40000, 0, -1))
        self.assertIsNone(_cext.spatial_query(*args, 2 ** 40, 0, -1))
        self.assertIsNone(_cext.spatial_query(*args, 40000, 2 ** 70, -1))
        self.assertEqual(len(_cext.spatial_query(*args, 40000, 0, -1)), 10)
        entities[0].x = 2 ** 33
        self.assertIsNone(_cext.spatial_query(*args, 40000, 0, -1))
        entities[0].x = 9000.0
        self.assertIsNone(_cext.spatial_query(*args, 40000, 0, -1))
        entities[0].x = 9001
        got = index.query(query)
        index.release(got)
        self.assertEqual(got, self._python(index, query))

# -- targeting (ABI 2) ---------------------------------------------------------------

_BIG = (0, 1, 250, 500, 1200, 5500, 46341, 2 ** 31, -3)


def _rand_config(rng, kind):
    """A TargetingConfig with random columns (kind "attacker" or "target")."""
    pick = rng.random
    values = dict(
        config_key=rng.choice((None, "unit", "HeistStorage3", "tower", "KingTower")),
        range=rng.choice((0, 500, 1200, 5000, 6500, 1200, 500, 6500, 2 ** 31)),
        minimum_range=rng.choice((0, 0, 0, 1, 3500, -2)),
        special_range=rng.choice((0, 0, 0, 1, 3000)),
        collision_radius=rng.choice((0, 300, 500, 1000)),
        sight_range=rng.choice((0, 5500, 7500)),
        sight_range_for_characters=rng.choice((0, 0, 0, 0, 0, 1, 7500, 2 ** 40)),
        sight_clip=rng.choice((0, 0, 1000, 2000, 30000)),
        sight_clip_side=rng.choice((0, 0, 0, 500, 3000)),
        attack_sequence_mode=rng.choice((0, 0, 0, 3)),
        target_lowest_hp=pick() < 0.1,
        is_building=pick() < 0.25,
        is_summoner_tower=pick() < 0.2,
        building_target=pick() < 0.3,
        target_only_buildings=pick() < 0.25,
        target_only_troops=pick() < 0.1,
        target_only_towers=pick() < 0.1,
        target_only_king_tower=pick() < 0.05,
        do_not_target_towers=pick() < 0.1,
        attacks_ground=pick() < 0.85,
        attacks_air=pick() < 0.6,
        suck_elixir_speed=rng.choice((0, 0, 0, 1)),
        dash_count=rng.choice((0, 0, 0, 2)),
        ignore_targets_with_buff=pick() < 0.2,
        deprioritize_targets_with_buff=pick() < 0.5,
        has_projectile=pick() < 0.5,
        dash_cooldown=rng.choice((0, 0, 0, 800)),
        dash_max_range=rng.choice((0, 3500, 6000)),
        attack_sequence_step_before_start=rng.choice((-1, 0, 1)),
    )
    length = rng.choice((0, 1, 1, 2))
    values["attack_sequence_step_ids"] = [rng.choice((0, 1, 2, -1)) for _ in range(length)]
    values["attack_sequence_entries"] = [
        rng.choice((None, NONE_ENTRY, AttackSequenceEntry(
            range_override=rng.choice((NO_OVERRIDE, 0, 3000)),
            minimum_range_override=rng.choice((NO_OVERRIDE, 0, 1, 2000)))))
        for _ in range(rng.choice((0, 1, 2)))]
    values["attack_sequence_length"] = length
    if rng.random() < 0.02:
        values["range"] = 1500.0          # not an int: C must hand back
    return TargetingConfig(**values)


def _rand_grid_entity(rng, ident):
    e = GridEntity()
    e.id = ident
    e.side = rng.choice((0, 1, 0, 1, 100, 3, -2))
    e.type = rng.choice((5, 5, 5, 3, 1, 0))
    big = rng.random() < 0.05
    e.x = rng.randint(-60000, 60000) if big else rng.randint(0, 18000)
    e.y = rng.randint(-60000, 60000) if big else rng.randint(0, 32000)
    e.collision_radius = rng.choice((0, 300, 500, 1000, 46341))
    e.alive = rng.random() < 0.9
    e.building = rng.random() < 0.25
    e.air = rng.random() < 0.25
    e.crown_tower = rng.random() < 0.15
    e.king_candidate = rng.choice((0, 0, 1, 2, 3))
    e.targetable = rng.choice((1, 1, 1, 0, 3))
    e.state = rng.choice((0, 1, 2, 4, 5, 7, 9, 12))
    e.deploy_countdown = rng.choice((0, 0, 50))
    e.squared_distance_reduction = rng.choice((0, 0, 0, 10 ** 6, 10 ** 8))
    e.pending_damage_amount = rng.choice((0, 0, 0, 0, 120))
    e.pending_damage_duration_ms = rng.choice((0, 300, 900))
    e.flags = rng.choice((0, 0, 0, 1 << 51, 1 << 60, (1 << 51) | 3, 2 ** 64 + 5))
    if rng.random() < 0.05:
        e.flag_bits = EntityFlags.none()
    if rng.random() < 0.01:
        e.x = 9000.5                       # not an int: C must hand back
    return e


def _rand_view(rng, ident):
    view = TargetView(_rand_grid_entity(rng, ident),
                      None if rng.random() < 0.2 else _rand_config(rng, "target"))
    view.hit_points = rng.choice((0, 1, 100, 3000))
    view.hit_points_present = rng.random() < 0.9
    view.buff_component_present = rng.random() < 0.3
    view.hidden_countdown_ms = rng.choice((0, 0, 0, 0, 50))
    if rng.random() < 0.2:
        view.summoner_tower_entity = not view.summoner_tower_entity
    roll = rng.random()
    if roll < 0.1:
        view.acceptance = lambda asker, area: asker.side == 0
    elif roll < 0.15:
        view.acceptance = lambda asker, area: 0     # a falsy non-bool answer
    return view


def _rand_state(rng, views):
    t = TargetingState()
    t.owner = _rand_grid_entity(rng, 999)
    t.owner.alive = True
    if rng.random() < 0.2 and views:
        t.owner = rng.choice(views).entity        # the owner among the candidates
    t.config = _rand_config(rng, "attacker")
    t.alive_check_bypass = rng.random() < 0.1
    t.hit_target_ids = [v.entity.id for v in views if rng.random() < 0.1]
    t.reference = rng.choice(views) if views and rng.random() < 0.6 else None
    t.special_load_pending = rng.random() < 0.1
    t.attack_sequence_index = rng.choice((-1, 0, 0, 1, 5))
    t.movement_component_active = rng.random() < 0.5
    return t


class _QueriesWithAnswers(ValidatorQueries):
    """Deterministic answers for the queries the C validator hands back to Python."""

    def attack_sequence_rejects(self, target):
        return target.entity.id % 3 == 0

    def unkillable(self, target):
        return target.entity.id % 5 == 0

    def pending_damage_accepted(self, target, amount):
        return target.entity.id % 2 == 0


class _PyQueries:
    """What the Python selector loop asks: the Python validator, the buff query."""

    def __init__(self, t, vq):
        self.t = t
        self.vq = vq

    def validate(self, candidate, mode):
        return reference_validator_validate(self.t, candidate, mode, self.vq)

    def carries_deprioritizing_buff(self, candidate):
        return candidate.entity.id % 2 == 1


@unittest.skipUnless(C_LOADED, "C speedups not loaded: " + _cext.STATUS)
class TargetingCTest(unittest.TestCase):
    QUERIES = (ValidatorQueries(), _QueriesWithAnswers())

    def test_validator_matches_python(self):
        rng = random.Random(20261202)
        decided = 0
        for case in range(6000):
            views = [_rand_view(rng, i) for i in range(rng.randint(1, 6))]
            t = _rand_state(rng, views)
            vq = rng.choice(self.QUERIES)
            for view in views + [None]:
                mode = rng.choice((MODE_TAKE, MODE_RECHECK, 3))
                want = reference_validator_validate(t, view, mode, vq)
                got = _cext.target_validate(t, view, mode)
                if got is None:
                    continue
                decided += 1
                self.assertIs(type(got), type(want), "case %d" % case)
                self.assertEqual(got, want, "case %d" % case)
        self.assertGreater(decided, 20000)

    def test_selector_loop_matches_python(self):
        rng = random.Random(1202)
        decided = 0
        for case in range(5000):
            views = [_rand_view(rng, i) for i in range(rng.randint(0, 12))]
            t = _rand_state(rng, views)
            vq = rng.choice(self.QUERIES)
            queries = _PyQueries(t, vq)
            sight = rng.choice((0, 5500, 7800, 5500, 7800, 6000, 2 ** 31))
            minimum = rng.choice((0, 0, 1, 3800))
            building_extra = rng.choice((0, 0, 500))
            crown_extra = rng.choice((2000, 0))
            use_all = rng.random() < 0.15
            buildings_only = rng.random() < 0.1
            try:
                want = _select_python(t, views, sight, minimum, building_extra, crown_extra,
                                      use_all, buildings_only, queries)
            except TypeError:      # a float column: C must hand the loop back
                want = TypeError
            got = _cext.target_scan(t, views, sight, minimum, building_extra, crown_extra,
                                    use_all, buildings_only, reference_validator_validate, vq,
                                    queries.carries_deprioritizing_buff)
            if got is NotImplemented:
                continue
            decided += 1
            self.assertIs(got, want, "case %d" % case)
        self.assertGreater(decided, 2500)

    def test_reference_in_range_matches_python(self):
        rng = random.Random(212)
        decided = 0
        saved = targeting_module._c_in_range
        try:
            for case in range(6000):
                views = [_rand_view(rng, i) for i in range(rng.randint(1, 4))]
                t = _rand_state(rng, views)
                target = rng.choice(views)
                extension = rng.choice((0, 25, 500, 1000))
                add = rng.random() < 0.8
                closer = rng.choice((500, 500, 0))
                targeting_module._c_in_range = None
                with mock.patch.object(G, "ADD_CHARACTER_RANGE_TO_RADIUS", add), \
                        mock.patch.object(G, "LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER",
                                          closer):
                    try:
                        want = RangeTest.reference_in_range(t, target, extension)
                    except TypeError:
                        want = TypeError
                got = _cext.reference_in_range(t, target, extension, add, closer, STATE_MOVING)
                if got is None:
                    continue
                decided += 1
                self.assertIs(got, want, "case %d" % case)
        finally:
            targeting_module._c_in_range = saved
        self.assertGreater(decided, 4000)

    def test_default_target_matches_python(self):
        rng = random.Random(122)
        decided = 0
        rules = DefaultTargetSelection.Rules(x_position_based_tower_targeting=True)
        queries = DefaultSelectionQueries.standard1v1()
        for case in range(5000):
            towers = [_rand_view(rng, i) for i in range(rng.choice((0, 1, 2, 3, 4, 6)))]
            for view in towers:
                view.entity.lane = rng.choice((0, 1, 2))
            t = _rand_state(rng, towers)
            vq = rng.choice(self.QUERIES)
            seed = rng.choice(towers + [None, None]) if rng.random() < 0.8 else _rand_view(rng, 77)
            ux, uy = rng.randint(0, 18000), rng.randint(0, 32000)
            lane = rng.choice((0, 1, 2))
            elapsed = rng.choice((0, 100, 499, 500, 5000))
            try:
                want = DefaultTargetSelection.select_default_target(
                    ux, uy, lane, elapsed, 64, seed, towers, rules, queries,
                    lambda c: reference_validator_validate(t, c, MODE_TAKE, vq))
            except TypeError:      # a float column: C must hand back
                want = TypeError
            got = _cext.default_target_xpos(t, seed, towers, ux, uy, lane, elapsed,
                                            reference_validator_validate, vq)
            if got is NotImplemented:
                continue
            decided += 1
            self.assertIs(got, want, "case %d" % case)
        self.assertGreater(decided, 4000)

    def test_chain_uses_c_only_for_standard_answers(self):
        class Overriding(ValidatorQueries):
            def owner_ignores(self, target_id):
                return True
        self.assertTrue(targeting_module._c_validator_ok(ValidatorQueries()))
        self.assertTrue(targeting_module._c_validator_ok(_QueriesWithAnswers()))
        self.assertFalse(targeting_module._c_validator_ok(Overriding()))
        rng = random.Random(5)
        views = [_rand_view(rng, i) for i in range(4)]
        for view in views:
            view.entity.side = 1
            view.entity.alive = True
            view.entity.flags = 0
        t = _rand_state(rng, [])
        t.owner.side = 0
        chain = SelectionChain(None, t, 64, validator_queries=Overriding())
        for view in views:
            self.assertFalse(chain.validate(view, MODE_TAKE))


class VisitCTest(unittest.TestCase):
    """Whole component visits, each run in C and in Python on live games."""

    # Meta-deck pairs: ground swarms and a building target, fliers, chargers.
    PAIRS = ((0, 3), (2, 12), (5, 11))

    def _games(self, compare, env_steps=100):
        from crsim.env import CrsimEnv
        from crsim.rl.decks import META_DECKS, slot_flags
        total = Counter()
        for seed, pair in enumerate(self.PAIRS):
            decks = [META_DECKS[i] for i in pair]
            rng = random.Random(seed)
            with compare() as counts:
                env = CrsimEnv(decks=[d.cards for d in decks], opponent="random", strict=True,
                               slot_flags=[slot_flags(d.cards, d.evolutions) for d in decks])
                obs, _ = env.reset(seed=seed)
                for _ in range(env_steps):
                    legal = [a for a, ok in enumerate(obs["action_mask"]) if ok and a]
                    obs, _, over, cut, _ = env.step(
                        rng.choice(legal) if legal and rng.random() < 0.6 else 0)
                    if over or cut:
                        break
            total.update(counts)
        return total

    @unittest.skipUnless(C_LOADED, _cext.STATUS)
    def test_movement_visits_match_python(self):
        counts = self._games(native_compare.compare_movement)
        self.assertGreater(counts["c"], 3000)
        self.assertLess(counts["python"], counts["c"] // 10)

    @unittest.skipUnless(C_LOADED, _cext.STATUS)
    def test_targeting_visits_match_python(self):
        counts = self._games(native_compare.compare_targeting)
        self.assertGreater(counts["c"], 6000)
        self.assertLess(counts["python"], counts["c"] // 10)

    @unittest.skipUnless(C_LOADED, _cext.STATUS)
    def test_the_comparison_sees_a_wrong_visit(self):
        """A C visit that also moves one timer is reported."""
        native = battle_module._c_targeting_visit

        def wrong(battle, unit, entity, *globals_):
            done = native(battle, unit, entity, *globals_)
            if done:
                unit.target.load_timer_ms += 1
            return done

        with mock.patch.object(battle_module, "_c_targeting_visit", wrong):
            with self.assertRaisesRegex(AssertionError, "load_timer_ms"):
                self._games(native_compare.compare_targeting, env_steps=20)


class LoaderTest(unittest.TestCase):
    def fake(self, abi, sha):
        module = types.ModuleType("crsim._cext._speedups")
        module.ABI_VERSION = abi
        module.SOURCE_SHA256 = sha
        module.route_search = module.spatial_query = lambda *a: None
        return module

    def test_refuses_stale_or_foreign_builds(self):
        good = _cext.source_sha256()
        self.assertEqual(_cext.check(self.fake(_cext.ABI_VERSION, good)), "loaded")
        self.assertTrue(_cext.check(self.fake(_cext.ABI_VERSION, "0" * 64)).startswith("refused"))
        self.assertTrue(_cext.check(self.fake(_cext.ABI_VERSION + 1, good)).startswith("refused"))
        self.assertTrue(_cext.check(types.ModuleType("x")).startswith("refused"))

    def test_pure_python_switch(self):
        import subprocess
        env = dict(os.environ, CRSIM_PURE_PYTHON="1")
        src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
        out = subprocess.run(
            [sys.executable, "-c", "import crsim._cext as c, crsim.entity as e, "
             "crsim.route_search as r; print(c.STATUS, e._c_spatial_query, r._c_search)"],
            cwd=src, env=env, capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, "disabled by CRSIM_PURE_PYTHON None None")

    def test_loaded_module_matches_source(self):
        if not C_LOADED:
            self.skipTest(_cext.STATUS)
        from crsim._cext import _speedups
        self.assertEqual(_speedups.SOURCE_SHA256, _cext.source_sha256())
        self.assertEqual(_speedups.ABI_VERSION, _cext.ABI_VERSION)


def _source_hash(*objects):
    text = "".join(inspect.getsource(o) for o in objects).replace("\r\n", "\n")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class MirroredPythonPinTest(unittest.TestCase):
    """speedups.c mirrors these Python loops. A change here must be mirrored there,
    ABI_VERSION bumped (speedups.c and _cext/__init__.py), the module rebuilt and the
    pin updated with the reason."""

    def test_route_search_loop_pin(self):
        self.assertEqual(_source_hash(_Run.run, route_search_module._neighbour_table,
                                      route_search_module.search_with_lookup),
                         "7cb60be6b2851ca8")

    def test_spatial_query_pin(self):
        # Re-pinned (ABI 2, perf-rl): _build_columns gained its C call; rebuild and
        # clear joined the pin with index_rebuild. Re-pinned (ABI 5): _boxes, _fill_buckets.
        self.assertEqual(_source_hash(SpatialIndex.query, SpatialIndex._build_columns,
                                      SpatialIndex.insert, SpatialIndex.clear,
                                      SpatialIndex.rebuild, SpatialIndex._fill_buckets),
                         "26c6ba76ce3b7cd3")

    def test_targeting_pin(self):
        # ABI 2 (perf-rl): target_validate, target_scan, reference_in_range,
        # default_target_xpos and index_views (SelectionChain.candidates).
        self.assertEqual(_source_hash(
            reference_validator_validate, targeting_module.shared_validate,
            targeting_module._pending_damage_rule, targeting_module._accepted,
            targeting_module._air_only_gate, targeting_module._ucmp, _select_python,
            TargetPriority.priority, TargetView, ValidatorQueries, RangeTest.reference_in_range,
            RangeTest.range_test, AttackRange.attack_range, AttackRange.min_range,
            AttackRange.sequence_entry, TargetingConfig.entry, TargetingConfig.step_id,
            entity_module.team, entity_module.untouchable, fixedmath.squared_distance,
            fixedmath.guarded_sum_of_squares, fixedmath.i32,
            DefaultTargetSelection.select_default_target, SelectionChain.default_target,
            SelectionChain.validate, targeting_module.candidate_selector_select,
            fixedmath.approx_distance, SelectionChain.candidates, SelectionChain._views_of,
            SpatialIndex.release),
            "a6f970ad404f76f4")

    def test_targeting_visit_pin(self):
        # ABI 4: targeting_visit (Battle._targeting_visit up to the tick a hit lands).
        t, b = targeting_module, battle_module
        self.assertEqual(_source_hash(
            b.Battle._targeting_visit, b.Unit._scale_attack_time, b.Unit.attack_multiplier,
            t.TargetingVisit, t.TargetingQueries, t.SelectionQueries, t.TargetingState,
            t.StateSetter, t.SightRange, t.AttackTimerAdvance, t.reference_setter_set,
            t.ensure_attack_sequence_config, t.ensure_dash_row_config, t._plain_jump_height,
            t._row_attack_sequence, t._c_validator_ok, SelectionChain,
            TargetingConfig.attack_start_delay_at, fixedmath.div_or_zero),
            "e2a9a8e1872e4477")

    def test_movement_pin(self):
        # ABI 3: movement_visit (Battle._movement_visit for a unit that is not a rider).
        m, b = movement_module, battle_module
        self.assertEqual(_source_hash(
            b.Battle._movement_visit, b.UnitMovementQueries, b.BattleNeighbours,
            b._searched_route, b.Unit.status_multiplier, b.Unit._refresh_status,
            m.MovementGates, m.MovementChain, m.MovementQueries, m.AlignedStaticCheck,
            m.SpeedBudget, m.beside_another_building, m.collides, m.avoidable, m.charge_post_move,
            m.grid_move, m.direction_init, m.cross_water_by_jumping, m.prepare_route,
            m.select_waypoint, m.displacement, m.avoidance, m.push_pass, m.route_follow,
            m._tail_displace, m._substep_loop, m.movement_visit,
            reference_endpoint.select_endpoint_in_bounds, fixedmath.normalize,
            fixedmath.guarded_distance, fixedmath.div_or_zero),
            "11c8f3d95bf1b3ab")

class StepCTest(unittest.TestCase):
    """units_tick, overlay_build, zero_list and units_settled against Battle.step's loops."""

    NAMES = ((battle_module, "_c_units_tick"), (battle_module, "_c_overlay_build"),
             (battle_module, "_c_units_settled"), (battle_module, "_c_units_undecayed"),
             (battle_module, "_c_undecided"), (cell_grid_module, "_c_zero_list"),
             (match_side_module, "_c_side_visit"), (timeline_module, "_c_clock_advance"))

    def _digests(self, seed, evolved):
        from crsim.env import CrsimEnv
        from crsim.rl.decks import META_DECKS, slot_flags
        from test_fork_fidelity import _tick_hash
        rng = random.Random(seed)
        decks = [META_DECKS[(seed * k + 5) % len(META_DECKS)] for k in (1, 7)]
        flags = tuple(slot_flags(d.cards, d.evolutions) for d in decks) if evolved else None
        env = CrsimEnv(decks=tuple(d.cards for d in decks), opponent="random", agent_team=0,
                       strict=True, slot_flags=flags)
        obs, _ = env.reset(seed=seed)
        out = []
        for _ in range(160):
            legal = [a for a, ok in enumerate(obs["action_mask"]) if ok and a]
            obs, _, over, cut, _ = env.step(
                rng.choice(legal) if legal and rng.random() < 0.4 else 0)
            grid = env.bridge.battle.grid
            out.append((_tick_hash(env.bridge.battle), hash(tuple(grid.previous)),
                        grid.footprints, grid.hash, grid.changed, grid.change_flags))
            if over or cut:
                break
        return out

    def test_steps_match_python(self):
        for seed in range(6):
            got = self._digests(seed, seed % 2 == 0)
            with contextlib.ExitStack() as stack:
                for module, name in self.NAMES:
                    stack.enter_context(mock.patch.object(module, name, None))
                want = self._digests(seed, seed % 2 == 0)
            self.assertEqual(got, want, "seed %d" % seed)

    def test_step_pin(self):
        # ABI 6: the Python that the step section stands in for.
        b, clock = battle_module.Battle, timeline_module.Timeline
        self.assertEqual(_source_hash(b.step, b._tick_unit, b._cleanup, b._is_dead_token,
                                      footprint_overlay.build_overlay, footprint_overlay.rasterize,
                                      GridEntity.occludes_cells, cell_grid_module.CellGrid.swap,
                                      b._tick_decay, b._check_win, b.find_king, clock.advance,
                                      clock._advance_section, clock._advance_rate,
                                      clock._advance_cooldown, match_side_module.MatchSide,
                                      match_side_module.Hand.refill),
                         "06d240a28c43aa52")


if __name__ == "__main__":
    unittest.main()
