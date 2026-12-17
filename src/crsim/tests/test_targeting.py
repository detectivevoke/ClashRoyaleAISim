# Tests pinned to crforge's own expectations:
#   core/src/test/java/org/crforge/core/pathfinding/target/RangeTestTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/AttackTimerAdvanceTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/TargetingVisitTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/ReferenceSetterTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/TargetPriorityTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/CandidateSelectorTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/DefaultTargetSelectionTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/MultiTargetLookupTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.entity import GridEntity, SpatialIndex
from crsim.targeting import (
    MODE_TAKE, NO_SEQUENCE_STEP, AttackRange, AttackTimerAdvance, DefaultSelectionQueries,
    DefaultTargetSelection, RangeTest, SelectionChain, SightRange, StateSetter, TargetPriority,
    TargetView, TargetingOutcome, TargetingQueries, TargetingState,
    TargetingVisit, SelectionQueries, reference_setter_set, reference_validator_validate,
)
from crsim.targeting_config import AttackSequenceEntry, TargetingConfig, TargetingGlobals


def knight_config():
    return TargetingConfig.for_unit(1200, 5500, 500, 1200, 700, True, False)


def tower_config():
    return TargetingConfig.tower("PrincessTower", 7500, 7500, 1000, 800, 0, True)


def make_owner(x=3500, y=10000, radius=500, side=0):
    entity = GridEntity()
    entity.name = "owner"
    entity.id = 7
    entity.side = side
    entity.x = x
    entity.y = y
    entity.collision_radius = radius
    entity.state = S.MOVING
    entity.movement_active = True
    entity.movement_component = True
    entity.targetable = 1
    return entity


def make_tower(x=3500, y=25500, radius=1000, side=1, king=False):
    entity = GridEntity()
    entity.name = "PrincessTower_1_1"
    entity.id = 5
    entity.side = side
    entity.x = x
    entity.y = y
    entity.collision_radius = radius
    entity.building = True
    entity.crown_tower = True
    entity.king_candidate = 1 if king else 0
    entity.targetable = 1
    return entity


def make_knight():
    owner = make_owner()
    t = TargetingState()
    t.owner = owner
    t.config = knight_config()
    t.movement_component_active = True
    return t, owner


class Movement:
    def __init__(self):
        self.pushback_in_flight = 0
        self.block_countdown = 0
        self.attack_pushback = 0
        self.dash_time_ms = 0
        # Mirrors movement.MovementState: targeting_visit counts the dash
        # immunity window down off the movement component.
        self.dash_immune_ms = 0
        self.dash_immune_active = False


class VisitQueries(TargetingQueries):
    """A hit sink and selection that answer from the test, as in TargetingVisitTest."""

    def __init__(self, t):
        self.t = t
        self.hits = []
        self.selection = None
        self.selection_calls = 0
        self.action_saw_step = []
        self.next_step = 0
        self.nothing_lands = False
        self.setter = StateSetter.guarded()

    def on_starting_attack(self):
        self.action_saw_step.append(self.t.attack_sequence_index)

    def next_attack_sequence_step(self, attack_timer_ms):
        return self.next_step

    def run_selection(self):
        self.selection_calls += 1
        return self.selection

    def validate_reference(self, mode):
        return reference_validator_validate(self.t, self.t.reference, mode)

    def hit_sink(self):
        def sink(target, sequence_index, extra, last):
            self.hits.append([sequence_index, extra, 1 if last else 0])
            return self.nothing_lands
        return sink

    def state_setter(self):
        return self.setter


class RangeTestTest(unittest.TestCase):
    def setUp(self):
        self.knight, self.owner = make_knight()
        self.owner.y = 10000
        self.tower = TargetView(make_tower(), tower_config())

    def test_attack_range_includes_the_collision_radius(self):
        self.assertEqual(AttackRange.attack_range(self.knight), 1700)
        self.assertEqual(AttackRange.min_range(self.knight), 0)
        self.assertEqual(AttackRange.attack_range_with_radius(self.knight), 1700)

    def test_the_accessor_needs_the_component(self):
        self.knight.targeting_component_active = False
        self.assertEqual(AttackRange.attack_range_with_radius(self.knight), 0)

    def test_the_range_test_uses_the_target_radius(self):
        threshold = (1000 + 1700) * (1000 + 1700)
        self.assertEqual(threshold, 7290000)
        self.assertEqual(RangeTest.squared_distance(3500, 25500, 3731, 22854), 7054677)
        self.assertTrue(RangeTest.range_test(self.tower, 3731, 22854, 1700, 0, False))
        self.assertEqual(RangeTest.squared_distance(3500, 25500, 3731, 22800), 7343361)
        self.assertFalse(RangeTest.range_test(self.tower, 3731, 22800, 1700, 0, False))

    def test_squared_distance_saturates(self):
        self.assertEqual(RangeTest.squared_distance(0, 0, 46341, 0), 0x7FFFFFFF)
        self.assertEqual(RangeTest.squared_distance(0, 0, 46340, 0), 46340 * 46340)

    def test_reference_in_range_uses_the_owner_position(self):
        self.owner.x = 3731
        self.owner.y = 22700
        self.assertFalse(RangeTest.reference_in_range(self.knight, self.tower, 0))
        self.assertFalse(RangeTest.reference_in_range(self.knight, self.tower, 25))
        self.assertTrue(RangeTest.reference_in_range(self.knight, self.tower, 500))
        self.owner.y = 22800
        self.assertFalse(RangeTest.reference_in_range(self.knight, self.tower, 0))
        self.assertTrue(RangeTest.reference_in_range(self.knight, self.tower, 25))

    def test_a_positive_minimum_range_rejects_close_targets(self):
        self.knight.config = self.knight.config.copy(minimum_range=3000)
        self.assertEqual(AttackRange.min_range(self.knight), 3500)
        self.assertFalse(RangeTest.range_test(self.tower, 3500, 24000, 9000, 3500, False))
        self.assertTrue(RangeTest.range_test(self.tower, 3500, 20000, 9000, 3500, False))
        self.assertFalse(RangeTest.range_test(self.tower, 3500, 20000, 1700, 3500, False))

    def test_the_inner_only_flag_drops_the_outer_test(self):
        self.assertTrue(RangeTest.range_test(self.tower, 3500, 0, 1700, 3500, True))
        self.assertTrue(RangeTest.range_test(self.tower, 3500, 0, 1700, 0, True))
        self.assertFalse(RangeTest.range_test(self.tower, 3500, 25500, 1700, 3500, True))

    def test_a_continuous_damage_attacker_walks_closer(self):
        self.knight.config = self.knight.config.copy(attack_sequence_mode=1)
        self.owner.state = S.MOVING
        self.assertEqual(AttackRange.attack_range(self.knight), 1200)
        self.owner.state = S.ATTACKING
        self.assertEqual(AttackRange.attack_range(self.knight), 1700)

    def test_sequence_step_overrides_the_range(self):
        self.knight.config = self.knight.config.copy(
            attack_sequence_entries=[AttackSequenceEntry(300, 900, -1, 100)])
        self.assertEqual(AttackRange.attack_range(self.knight), 800)
        self.assertEqual(AttackRange.min_range(self.knight), 1400)

    def test_a_special_load_uses_the_special_range(self):
        self.knight.config = self.knight.config.copy(special_range=4000)
        self.knight.special_load_pending = True
        self.assertEqual(AttackRange.attack_range(self.knight), 4500)

    def test_sight_range(self):
        self.assertEqual(SightRange.sight_range(self.knight), 5500)


class AttackTimerAdvanceTest(unittest.TestCase):
    def setUp(self):
        owner = GridEntity()
        owner.name = "owner"
        self.cfg = knight_config()
        self.t = TargetingState()
        self.t.owner = owner
        self.t.config = self.cfg
        tower = TargetView(make_tower(), tower_config())
        tower.entity.name = "tower"
        self.tower = tower
        self.queries = TargetingQueries()
        self.queries.attack_timers_held = lambda: False
        self.queries.scale_time_step = lambda base: base

    def advance(self):
        AttackTimerAdvance.advance(self.t, self.cfg, self.queries)

    def test_a_full_load_is_credited_at_the_start(self):
        self.t.reference = self.tower
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 750)
        self.assertEqual(self.t.load_timer_ms, 700)
        self.assertTrue(self.t.hit_in_progress_without_reference)

    def test_a_partly_recharged_load_is_credited_in_part(self):
        self.t.reference = self.tower
        self.t.load_timer_ms = 500
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 250)
        self.assertEqual(self.t.load_timer_ms, 700)
        self.assertFalse(self.t.hit_in_progress_without_reference)

    def test_a_full_credit_without_a_reference_leaves_the_flag(self):
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 750)
        self.assertFalse(self.t.hit_in_progress_without_reference)

    def test_a_running_attack_only_steps(self):
        self.t.attack_timer_ms = 750
        self.t.load_timer_ms = 650
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 800)
        self.assertEqual(self.t.load_timer_ms, 650)

    def test_a_long_load_with_a_short_countdown_is_cleared(self):
        self.cfg = self.cfg.copy(load_time=1500)
        self.t.config = self.cfg
        self.t.reference = self.tower
        self.t.load_timer_ms = 1000
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 50)
        self.assertEqual(self.t.load_timer_ms, 0)
        self.assertTrue(self.t.hit_in_progress_without_reference)

    def test_a_long_load_with_a_long_countdown_ends_the_advance(self):
        self.cfg = self.cfg.copy(load_time=1500)
        self.t.config = self.cfg
        self.t.reference = self.tower
        self.t.load_timer_ms = 1300
        self.t.hit_in_progress_without_reference = True
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 0)
        self.assertEqual(self.t.load_timer_ms, 1300)
        self.assertFalse(self.t.hit_in_progress_without_reference)

    def test_a_held_battle_clears_the_attack_time(self):
        self.queries.attack_timers_held = lambda: True
        self.t.attack_timer_ms = 600
        self.t.load_timer_ms = 300
        self.t.hit_in_progress_without_reference = True
        self.t.attack_time_rounded_up = True
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 0)
        self.assertEqual(self.t.load_timer_ms, 300)
        self.assertFalse(self.t.hit_in_progress_without_reference)
        self.assertFalse(self.t.attack_time_rounded_up)

    def test_a_step_under_one_moves_nothing(self):
        self.queries.scale_time_step = lambda base: 0
        self.t.attack_timer_ms = 600
        self.t.hit_in_progress_without_reference = True
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 600)
        self.assertFalse(self.t.hit_in_progress_without_reference)

    def test_the_step_follows_the_sequence_steps_multiplier(self):
        self.cfg = self.cfg.copy(
            attack_sequence_length=2, attack_sequence_step_ids=[0, 1],
            attack_sequence_entries=[AttackSequenceEntry(-1, -1, -1, 200),
                                     AttackSequenceEntry(-1, -1, -1, -3)])
        self.t.config = self.cfg
        self.t.attack_timer_ms = 600
        self.t.attack_sequence_index = 0
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 700)
        self.t.attack_sequence_index = 1
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 700)
        self.t.attack_sequence_index = NO_SEQUENCE_STEP
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 750)

    def test_the_instant_hit_rounds_up_once(self):
        self.t.instant_hit = True
        self.t.attack_timer_ms = 750
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 1200)
        self.assertFalse(self.t.charge_strike)
        self.assertFalse(self.t.instant_hit)
        self.assertTrue(self.t.attack_time_rounded_up)
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 1250)
        self.assertFalse(self.t.attack_time_rounded_up)

    def test_the_charge_strike_skips_the_load(self):
        self.t.charge_strike = True
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 1200)
        self.assertEqual(self.t.load_timer_ms, 0)

    def test_a_running_burst_takes_the_step(self):
        self.t.attack_timer_ms = 600
        self.t.burst_progress_ms = 50
        self.advance()
        self.assertEqual(self.t.burst_progress_ms, 100)
        self.assertEqual(self.t.attack_timer_ms, 650)
        self.cfg = self.cfg.copy(burst_affect_animation=True)
        self.t.config = self.cfg
        self.advance()
        self.assertEqual(self.t.burst_progress_ms, 150)
        self.assertEqual(self.t.attack_timer_ms, 650)
        self.t.burst_progress_ms = 0
        self.advance()
        self.assertEqual(self.t.burst_progress_ms, 0)
        self.assertEqual(self.t.attack_timer_ms, 700)

    def test_an_attack_start_delay_holds_the_timer(self):
        self.t.attack_start_delay_ms = 100
        self.advance()
        self.assertEqual(self.t.attack_timer_ms, 0)
        self.assertEqual(self.t.attack_start_delay_ms, 50)


class TargetingVisitTest(unittest.TestCase):
    def setUp(self):
        self.t, self.unit = make_knight()
        self.unit.y = 24000
        self.tower = TargetView(make_tower(y=25500), tower_config())
        self.movement = Movement()
        self.outcome = TargetingOutcome()
        self.queries = VisitQueries(self.t)
        self.queries.selection = self.tower

    def visit(self):
        self.outcome.clear()
        TargetingVisit.targeting_visit(self.t, self.unit, self.movement, self.queries,
                                       self.outcome)

    def test_the_leading_countdowns_step(self):
        self.t.load_timer_ms = 700
        self.t.retarget_cooldown_ms = 100
        self.visit()
        self.assertEqual(self.t.load_timer_ms, 650)
        self.assertEqual(self.t.retarget_cooldown_ms, 50)

    def test_countdowns_do_not_go_negative(self):
        self.queries.selection = None
        self.visit()
        self.assertEqual(self.t.load_timer_ms, 0)
        self.assertEqual(self.t.retarget_cooldown_ms, 0)

    def test_the_three_skipped_states(self):
        for state_ in (S.SPAWN_PATHFIND, S.INGAME_PATHFIND, S.MORPHING):
            self.t.reference = None
            self.unit.state = state_
            self.visit()
            self.assertIsNone(self.t.reference, "state %d" % state_)
            self.assertEqual(self.queries.selection_calls, 0)

    def test_a_unit_without_a_target_reselects(self):
        self.unit.y = 10000
        self.visit()
        self.assertEqual(self.queries.selection_calls, 1)
        self.assertIs(self.t.reference, self.tower)
        self.assertTrue(self.outcome.resume_requested)
        self.assertEqual(self.unit.state, S.MOVING)

    def test_the_action_runs_before_the_sequence_steps(self):
        self.t.config = self.t.config.copy(
            attack_sequence_mode=2, attack_sequence_length=2, attack_sequence_step_ids=[0, 1],
            attack_sequence_entries=[AttackSequenceEntry(), AttackSequenceEntry()])
        self.t.reference = self.tower
        self.queries.next_step = 1
        self.visit()
        self.assertEqual(self.queries.action_saw_step, [0])
        self.assertEqual(self.t.attack_sequence_index, 1)

    def test_a_unit_in_range_attacks(self):
        self.t.reference = self.tower
        self.visit()
        self.assertEqual(self.unit.state, S.ATTACKING)
        self.assertEqual(self.t.attack_timer_ms, 750)
        self.assertEqual(self.t.load_timer_ms, 700)
        self.assertEqual(self.queries.selection_calls, 0)
        self.assertEqual(self.queries.hits, [])

    def test_the_first_hit_lands_on_the_tenth_visit(self):
        self.t.reference = self.tower
        for _ in range(9):
            self.visit()
        self.assertEqual(self.t.attack_timer_ms, 1150)
        self.assertEqual(self.queries.hits, [])
        self.visit()
        self.assertEqual(self.t.attack_timer_ms, 1200)
        self.assertEqual(len(self.queries.hits), 1)
        self.assertEqual(self.queries.hits[0], [-1, 0, 1])

    def test_a_partly_recharged_load_is_credited_only_that_part(self):
        self.t.reference = self.tower
        self.t.load_timer_ms = 550
        self.visit()
        self.assertEqual(self.t.attack_timer_ms, 250)
        for _ in range(18):
            self.visit()
        self.assertEqual(self.queries.hits, [])
        self.visit()
        self.assertEqual(self.t.attack_timer_ms, 1200)
        self.assertEqual(len(self.queries.hits), 1)

    def test_the_lock_goes_through_the_state_setter(self):
        requested = []
        class RecordingSetter:
            def __init__(self):
                self.requested = []

            def set_state(self, entity, new_state):
                self.requested.append(new_state)

        setter = RecordingSetter()
        self.queries.setter = setter
        self.t.reference = self.tower
        self.visit()
        self.assertEqual(setter.requested, [S.ATTACKING])
        self.assertEqual(self.unit.state, S.MOVING)
        self.assertEqual(self.t.attack_timer_ms, 750)

    def test_a_dead_target_is_given_up(self):
        self.t.reference = self.tower
        self.visit()
        self.assertEqual(self.unit.state, S.ATTACKING)
        self.assertTrue(self.t.hit_in_progress_without_reference)
        self.tower.entity.alive = False
        self.queries.selection = None
        self.visit()
        self.assertIsNone(self.t.reference)
        self.assertFalse(self.outcome.resume_requested)
        self.assertEqual(self.unit.state, S.ATTACKING)
        self.assertEqual(self.t.attack_timer_ms, 800)
        for _ in range(8):
            self.visit()
        self.assertEqual(len(self.queries.hits), 1)
        self.assertFalse(self.t.hit_in_progress_without_reference)
        self.visit()
        self.assertTrue(self.outcome.resume_requested)
        self.assertEqual(self.t.attack_timer_ms, 0)

    def test_clearing_the_reference_asks_for_a_route(self):
        self.t.reference = self.tower
        self.t.attack_timer_ms = 600
        TargetingVisit.clear_reference(self.t, self.unit, self.outcome)
        self.assertIsNone(self.t.reference)
        self.assertIs(self.t.previous_reference, self.tower)
        self.assertTrue(self.outcome.route_preparation_requested)
        self.assertEqual(self.t.attack_timer_ms, 600)

    def test_clearing_resets_the_attack_when_the_column_says_so(self):
        self.t.config = self.t.config.copy(reset_hit_timer_when_no_target=True)
        self.t.reference = self.tower
        self.t.attack_timer_ms = 600
        self.t.hit_in_progress = True
        TargetingVisit.clear_reference(self.t, self.unit, self.outcome)
        self.assertEqual(self.t.attack_timer_ms, 0)
        self.assertFalse(self.t.hit_in_progress)

    def test_wind_up_is_reloaded_when_the_target_is_lost(self):
        self.t.config = self.t.config.copy(load_first_hit=True)
        self.t.reference = self.tower
        self.t.attack_timer_ms = 600
        TargetingVisit.clear_reference(self.t, self.unit, self.outcome)
        self.assertEqual(self.t.attack_timer_ms, 0)
        self.assertEqual(self.t.load_timer_ms, 700)

    def test_pushback_stops_the_attack(self):
        self.t.reference = self.tower
        self.movement.pushback_in_flight = 1
        self.visit()
        self.assertEqual(self.unit.state, S.MOVING)
        self.assertEqual(self.t.attack_timer_ms, 0)

    def test_selection_can_be_skipped_once(self):
        self.unit.y = 10000
        self.t.skip_selection_next_visit = True
        self.visit()
        self.assertEqual(self.queries.selection_calls, 0)
        self.assertFalse(self.t.skip_selection_next_visit)
        self.visit()
        self.assertEqual(self.queries.selection_calls, 1)

    def test_a_visit_hold_returns_early(self):
        self.unit.y = 10000
        self.t.visit_hold_ms = 150
        self.visit()
        self.assertEqual(self.t.visit_hold_ms, 100)
        self.assertEqual(self.queries.selection_calls, 0)

    def test_the_wind_up_follows_whether_the_hit_landed(self):
        self.t.globals = TargetingGlobals(
            range_extension_to_keep_target=25, attack_finish_time_ms=250,
            preserve_target_if_hit_started=True, current_target_ignores_pending_damage=True,
            compare_using_hit_started=True, clear_special_load_on_reference_loss=True,
            load_first_hit_reset_timer_when_zapped=True, load_first_hit_reset_timer_after_attack=True,
            load_first_hit_keep_loaded_after_discard=True, pending_damage_ignore_if_duration_less=600,
            cancel_hit_from_long_distance=True, cancel_hit_from_long_distance_range=1500)
        self.t.config = self.t.config.copy(load_first_hit=True)
        self.t.reference = self.tower
        self.t.attack_timer_ms = 1150
        self.queries.nothing_lands = True
        self.visit()
        self.assertEqual(len(self.queries.hits), 1)
        self.assertEqual(self.t.load_timer_ms, 0)
        self.t.clear_attack()
        self.t.attack_timer_ms = 1150
        self.queries.nothing_lands = False
        self.visit()
        self.assertEqual(self.t.load_timer_ms, 700)


class ReferenceSetterTest(unittest.TestCase):
    def setUp(self):
        owner = make_owner(y=24000)
        self.t = TargetingState()
        self.t.owner = owner
        self.t.config = knight_config().copy(has_on_starting_attack_action=True)
        self.tower = TargetView(make_tower(y=25500), tower_config())
        self.outcome = TargetingOutcome()

        class RecordingQueries(SelectionQueries):
            def __init__(self):
                self.action_runs = 0

            def validate(self, candidate, mode):
                return True

            def on_starting_attack(self):
                self.action_runs += 1

        self.queries = RecordingQueries()

    def store(self, reference):
        reference_setter_set(self.t, reference, False, True, False, self.queries, self.outcome)

    def test_the_action_runs_again_for_a_target_already_in_range(self):
        self.t.attack_timer_ms = 400
        self.store(self.tower)
        self.assertEqual(self.queries.action_runs, 1)
        self.assertEqual(self.t.attack_timer_ms, 400)

    def test_no_action_before_the_attack_has_started(self):
        self.t.attack_timer_ms = 0
        self.store(self.tower)
        self.assertEqual(self.queries.action_runs, 0)

    def test_no_action_without_an_action_column(self):
        self.t.config = self.t.config.copy(has_on_starting_attack_action=False)
        self.t.attack_timer_ms = 400
        self.store(self.tower)
        self.assertEqual(self.queries.action_runs, 0)

    def test_the_wind_up_column_clears_the_attack_instead(self):
        self.t.config = self.t.config.copy(load_after_retarget=True)
        self.t.attack_timer_ms = 400
        self.store(self.tower)
        self.assertEqual(self.queries.action_runs, 0)
        self.assertEqual(self.t.attack_timer_ms, 0)

class TargetPriorityTest(unittest.TestCase):
    def attacker(self):
        t = TargetingState()
        t.owner = GridEntity()
        t.config = TargetingConfig.for_unit(1200, 7500, 750, 1500, 1000, True, False).copy(
            target_only_buildings=True)
        return t

    def troop(self, building_target):
        entity = GridEntity()
        entity.targetable = 1
        config = knight_config().copy(building_target=building_target)
        return TargetView(entity, config)

    def test_prefers_a_building(self):
        entity = GridEntity()
        entity.building = True
        building = TargetView(entity, tower_config())
        self.assertEqual(TargetPriority.priority(self.attacker(), building, SelectionQueries()),
                         TargetPriority.PREFERRED)

    def test_prefers_a_troop_marked_as_a_building_target(self):
        self.assertEqual(TargetPriority.priority(self.attacker(), self.troop(True),
                                                 SelectionQueries()), TargetPriority.PREFERRED)

    def test_does_not_prefer_an_ordinary_troop(self):
        self.assertEqual(TargetPriority.priority(self.attacker(), self.troop(False),
                                                 SelectionQueries()), TargetPriority.ORDINARY)


class DefaultTargetSelectionTest(unittest.TestCase):
    def test_x_position_rule_picks_the_nearest_lane_tower(self):
        owner = make_owner(x=3500, y=10000)
        owner.lane = 1
        left = make_tower(x=3500, y=25500)
        left.lane = 1
        right = make_tower(x=14500, y=25500)
        right.lane = 2
        king = make_tower(x=9000, y=29000, king=True)
        king.lane = 1
        views = [TargetView(v, tower_config()) for v in (left, right, king)]
        seed = views[2]
        chosen = DefaultTargetSelection.select_default_target(
            owner.x, owner.y, owner.lane, 10000, 64, seed, views[:2],
            DefaultTargetSelection.Rules(), DefaultSelectionQueries.standard1v1(),
            lambda candidate: True)
        self.assertIs(chosen, views[0])

    def test_lane_restriction_keeps_a_fresh_unit_to_its_lane(self):
        owner = make_owner(x=3500, y=10000)
        owner.lane = 1
        left = make_tower(x=3500, y=25500)
        left.lane = 1
        right = make_tower(x=4500, y=25500)
        right.lane = 2
        views = [TargetView(v, tower_config()) for v in (left, right)]
        seed = TargetView(make_tower(x=9000, y=29000, king=True), tower_config())
        chosen = DefaultTargetSelection.select_default_target(
            owner.x, owner.y, owner.lane, 100, 64, seed, views,
            DefaultTargetSelection.Rules(), DefaultSelectionQueries.standard1v1(),
            lambda candidate: True)
        self.assertIs(chosen, views[0])


class SelectionChainTest(unittest.TestCase):
    def test_a_chain_selects_a_tower_with_no_other_candidates(self):
        t, owner = make_knight()
        owner.y = 10000
        owner.lane = 1
        tower_entity = make_tower(y=25500)
        tower_entity.lane = 1
        tower = TargetView(tower_entity, tower_config())
        king_entity = make_tower(y=29000, king=True)
        king_entity.lane = 1
        king = TargetView(king_entity, tower_config())
        index = SpatialIndex(36, 64)
        index.rebuild([owner, tower_entity, king_entity])
        chain = SelectionChain(index, t, 64)
        chain.register_tower(tower)
        chain.register_tower(king)
        chain.seed = king
        chain.begin_tick()
        chosen = chain.run_selection()
        self.assertIs(chosen, tower)
        self.assertIs(t.reference, tower)

    def test_a_chain_validates_a_friendly_target_as_false(self):
        t, owner = make_knight()
        friend = TargetView(make_owner(side=0), knight_config())
        chain = SelectionChain(SpatialIndex(36, 64), t, 64)
        self.assertFalse(chain.validate(friend, MODE_TAKE))


if __name__ == "__main__":
    unittest.main()
