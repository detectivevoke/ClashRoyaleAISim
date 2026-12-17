# Conformance tests for the perception-bridge *contract*:
# the development notes §1.1 (event schema), §2 (API),
# §6.2 (event-log fold) and §6.3 (counterfactual search).
#
# The companion `test_bridge.py` pins the individual §2 methods.  This file
# pins the shared schema the vision stack writes against: every event kind, what
# a duplicate/out-of-order/replayed event does, the exact observation payload,
# and the inject-path edge cases.  Nothing here edits the engine; it measures
# `src/crsim/bridge.py` only.
#
# A conformance matrix lives in the class docstrings (kind -> producer,
# consumer, required fields, duplicate/out-of-order behaviour).  Kinds the
# requirements do *not* define (ability, hand/deck changes, repair/desync log
# lines, the output-bus records) are tested as loud refusals, not silently
# widened.

import copy
import hashlib
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim import state as S

HOG_DECK = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
            "FireballSpell", "LogProjectileRolling")


def digest(bridge):
    """SHA-256 of a JSON snapshot: the bit-identity measure used throughout."""
    return hashlib.sha256(json.dumps(bridge.snapshot(), sort_keys=True).encode("utf-8")).hexdigest()


def units_of(bridge, card):
    return [u for u in bridge.snapshot()["units"] if u["card"] == card]


def snapshot_unit(bridge, unit_id):
    return next(u for u in bridge.snapshot()["units"] if u["unit_id"] == unit_id)


class PlayEventTest(unittest.TestCase):
    """`play` (a §1.1 PlayEvent has no `kind`; `t:"play"`/`"spell"` are aliases).

    Producer: vision spawn gate (or a human correction).  Consumer:
    `replay_from_seed` -> `Bridge.inject`.  Required: tick, team, card/card_id,
    tile (or x/y); optional deploy_ticks/order.  Applied at its tick, after the
    step to that tick.  A duplicate at the same tile is idempotent through
    `_find_live`; a spell duplicate is deduped by `_pending_has`.
    """

    EVENTS = [
        {"tick": 10, "team": 0, "card_id": "Knight", "tile": (3500.0, 24000.0)},
        {"tick": 10, "team": 1, "card": "Musketeer", "tile": (5000.0, 8000.0)},
        {"tick": 40, "team": 0, "card": "HogRider", "tile": (14500.0, 24000.0)},
    ]

    def test_append_fold_observation_carries_the_play(self):
        bridge = B.replay_from_seed(self.EVENTS, seed=11)
        snap = bridge.observation()
        self.assertEqual(snap["tick"], 40)
        knights = units_of(bridge, "Knight")
        musketeers = units_of(bridge, "Musketeer")
        hogs = units_of(bridge, "HogRider")
        self.assertEqual(len(knights), 1)
        self.assertEqual(len(musketeers), 1)
        self.assertEqual(len(hogs), 1)
        # The fold ends at the last event's tick, so the bodies injected before
        # it have had time to move; the last play is still exactly on its tile.
        self.assertLessEqual(abs(knights[0]["x"] - 3500), B.TILE)
        self.assertLessEqual(abs(knights[0]["y"] - 24000), B.TILE)
        self.assertLessEqual(abs(musketeers[0]["x"] - 5000), B.TILE)
        self.assertLessEqual(abs(musketeers[0]["y"] - 8000), B.TILE)
        self.assertEqual((hogs[0]["x"], hogs[0]["y"]), (14500, 24000))
        self.assertEqual(knights[0]["team"], 0)
        self.assertEqual(musketeers[0]["team"], 1)
        self.assertEqual(knights[0]["row"], "Knight")
        self.assertEqual(knights[0]["side"], 0)

    def test_the_vision_plan_t_aliases_are_plays(self):
        for line_type in ("play", "spell"):
            bridge = B.replay_from_seed(
                [{"t": line_type, "tick": 5, "team": 0, "card": "Knight",
                  "tile": (3500, 24000), "conf": 0.9, "source": "vision"}],
                seed=11)
            self.assertEqual([u["card"] for u in bridge.snapshot()["units"]], ["Knight"])

    def test_a_play_without_team_card_or_tile_is_refused(self):
        base = {"tick": 5, "team": 0, "card": "Knight", "tile": (3500, 24000)}
        for missing in ("team", "card", "tile"):
            event = dict(base)
            del event[missing]
            with self.assertRaises(ValueError, msg=missing):
                B.replay_from_seed([event])

    def test_a_spell_play_creates_no_body(self):
        for card in ("Zap", "Fireball", "FireballSpell", "LogProjectileRolling"):
            bridge = B.replay_from_seed(
                [{"tick": 5, "team": 0, "card": card, "tile": (3500, 25000)}],
                seed=11)
            self.assertEqual(units_of(bridge, card), [], card)
            self.assertEqual(bridge.snapshot()["units"], [], card)


class DuplicateTest(unittest.TestCase):
    """Duplicate/replayed events: the fold must not double-apply a record.

    * `play`:   one body (`_find_live` within one tile, same team/card).
    * `spell`:  one queued effect (`_pending_has` at the same tick/tile).
    * `tower_destroyed`: one crown (the tower is already gone on the second).
    * `match_end`/`overtime`: no-op both times.
    """

    def test_folding_the_same_log_twice_is_bit_identical(self):
        first = B.replay_from_seed(PlayEventTest.EVENTS, seed=11)
        second = B.replay_from_seed(PlayEventTest.EVENTS, seed=11)
        self.assertEqual(digest(first), digest(second))
        self.assertEqual(first.snapshot(), second.snapshot())

    def test_a_duplicate_play_does_not_duplicate_the_body(self):
        event = {"tick": 10, "team": 0, "card": "Knight", "tile": (3500.0, 24000.0)}
        one = B.replay_from_seed([event], seed=11)
        two = B.replay_from_seed([event, dict(event)], seed=11)
        self.assertEqual(digest(one), digest(two))
        self.assertEqual(len(units_of(two, "Knight")), 1)
        one.step(30)
        two.step(30)
        self.assertEqual(digest(one), digest(two))

    def test_a_duplicate_spell_does_not_deal_its_damage_twice(self):
        event = {"tick": 10, "team": 0, "card": "Fireball",
                 "tile": (3500.0, 25500.0)}
        one = B.replay_from_seed([event], seed=11)
        two = B.replay_from_seed([event, dict(event)], seed=11)
        # Fireball is a projectile spell, so the queue is pending_spawns.
        self.assertEqual(len(one.battle.pending_spawns), 1)
        self.assertEqual(len(two.battle.pending_spawns), 1)
        one.step(40)
        two.step(40)
        left_one = one.snapshot()["towers"]["1:left"]
        left_two = two.snapshot()["towers"]["1:left"]
        self.assertEqual(left_one["hp"], left_two["hp"])
        self.assertLess(left_one["fraction"], 1.0, "the Fireball never landed")

    def test_a_duplicate_tower_destroyed_adds_one_crown(self):
        event = {"tick": 5, "kind": "tower_destroyed", "team": 1, "side": "left"}
        one = B.replay_from_seed([event])
        two = B.replay_from_seed([event, dict(event)])
        self.assertEqual(one.snapshot()["crowns"], {0: 1, 1: 0})
        self.assertEqual(two.snapshot()["crowns"], {0: 1, 1: 0})
        self.assertEqual(digest(one), digest(two))

    def test_duplicate_match_end_and_overtime_are_idempotent(self):
        for kind in ("match_end", "overtime"):
            event = {"tick": 12, "kind": kind, "team": 0, "side": None}
            one = B.replay_from_seed([event], seed=3)
            two = B.replay_from_seed([event, dict(event)], seed=3)
            self.assertEqual(one.battle.tick, 12)
            self.assertEqual(two.battle.tick, 12)
            self.assertEqual(digest(one), digest(two))
        overtime = B.replay_from_seed(
            [{"tick": 12, "kind": "overtime", "team": 0, "side": None}], seed=3)
        # bridge-tools G4: overtime moves the section only; the rate keeps the
        # clock's 1x at tick 12, as crforge's Timeline does (was phase 3).
        self.assertTrue(overtime.battle.timeline.overtime(),
                        "overtime must force the timeline's overtime section")
        self.assertEqual(overtime.phase(), 1)


class ControlEventTest(unittest.TestCase):
    """The §1.1 control lines grow beyond the two original event types.

    * `ability`: the line names the hero card (declaring it a hero form, so its
      plays spawn the hero row) and addresses the body by `unit_id` or `slot`;
      a duplicate activation is a no-op because the charge is spent.
    * `hand_change`: four cards from the deck force the slots; the queue is the
      rest of the deck in its existing order.
    * `t: repair`: re-label the latest earlier matching play before folding.
    * `t: desync`: a diagnostic annotation with no board effect.
    """

    def test_ability_folds_and_a_duplicate_is_idempotent(self):
        log = [
            {"tick": 5, "team": 0, "card": "MegaMinion", "tile": (9000, 12000)},
            # Re-pinned (was no enemy and the line at tick 30): the ability
            # system refuses the Mega Minion's warp until its mark has an enemy
            # target, picked 1500 ms after the hero's start.
            {"tick": 5, "order": 1, "team": 1, "card": "Knight",
             "tile": (9000, 20000)},
            {"tick": 60, "kind": "ability", "team": 0, "card": "MegaMinion",
             "slot": 0},
        ]
        one = B.replay_from_seed(log, seed=3)
        self.assertEqual(one.battle.tick, 60)
        unit = [u for u in one.battle.units if u.card == "MegaMinion"][0]
        self.assertTrue(unit.hero_form)
        self.assertEqual(unit.row, "MegaMinionHero")
        self.assertEqual(unit.ability_charges, 0)
        self.assertEqual(unit.entity.state, S.CASTING)
        two = B.replay_from_seed(log + [dict(log[-1])], seed=3)
        self.assertEqual(digest(one), digest(two))

    def test_hand_change_folds_and_a_duplicate_is_idempotent(self):
        cards = ["Knight", "Musketeer", "Cannon", "Skeleton"]
        log = [{"tick": 3, "kind": "hand_change", "team": 0, "cards": cards}]
        one = B.replay_from_seed(log, seed=3)
        self.assertEqual(sorted(one.get_hand(0)), sorted(cards))
        self.assertEqual(sorted(one.snapshot()["hands"][0]), sorted(cards))
        two = B.replay_from_seed(log + [dict(log[0])], seed=3)
        self.assertEqual(digest(one), digest(two))

    def test_a_repair_relabels_the_earlier_play(self):
        log = [
            {"tick": 5, "team": 0, "card": "Knight", "tile": (9000, 12000)},
            {"t": "repair", "tick": 20, "edit": "re-label", "from": "Knight",
             "to": "Musketeer", "accepted": True},
        ]
        repaired = B.replay_from_seed(log, seed=3)
        self.assertEqual([u["card"] for u in repaired.snapshot()["units"]],
                         ["Musketeer"])

    def test_a_desync_line_is_a_no_op(self):
        base = B.replay_from_seed(
            [{"tick": 5, "team": 0, "card": "Knight", "tile": (9000, 12000)}],
            seed=3, stop_tick=20)
        annotated = B.replay_from_seed(
            [{"tick": 5, "team": 0, "card": "Knight", "tile": (9000, 12000)},
             {"t": "desync", "tick": 20, "predicted": 6, "observed": 4,
              "unmatched": 2}],
            seed=3, stop_tick=20)
        self.assertEqual(digest(base), digest(annotated))


class OrderAndTickTest(unittest.TestCase):
    """Out-of-order logs are normalised by (tick, order); bad ticks fail loudly.

    `order` is the only tiebreak for events on one tick.  A negative or
    non-integer tick is not clamped: the clock cannot rewind, so it raises.
    """

    def test_a_reversed_log_folds_like_the_sorted_log(self):
        events = [
            {"tick": 20, "team": 0, "card": "Knight", "tile": (3500, 24000)},
            {"tick": 5, "team": 1, "card": "Musketeer", "tile": (14500, 8000)},
            {"tick": 12, "team": 0, "card": "Cannon", "tile": (5000, 20000)},
        ]
        forward = B.replay_from_seed(events, seed=3)
        reverse = B.replay_from_seed(list(reversed(events)), seed=3)
        self.assertEqual(digest(forward), digest(reverse))

    def test_order_tiebreaks_same_tick_events(self):
        a = {"tick": 10, "order": 1, "team": 0, "card": "Knight",
             "tile": (3500, 24000)}
        b = {"tick": 10, "order": 0, "team": 0, "card": "Cannon",
             "tile": (5000, 20000)}
        first = B.replay_from_seed([a, b], seed=3)
        second = B.replay_from_seed([b, a], seed=3)
        self.assertEqual(digest(first), digest(second))

    def test_a_negative_tick_is_refused_not_clamped(self):
        with self.assertRaises(ValueError):
            B.replay_from_seed([{"tick": -5, "team": 0, "card": "Knight",
                                 "tile": (1, 1)}])

    def test_a_bad_tick_or_order_is_refused(self):
        for event in (
            {"tick": 1.5, "team": 0, "card": "Knight", "tile": (1, 1)},
            {"tick": True, "team": 0, "card": "Knight", "tile": (1, 1)},
            {"team": 0, "card": "Knight", "tile": (1, 1)},
            {"tick": 1, "order": 2.5, "team": 0, "card": "Knight", "tile": (1, 1)},
        ):
            with self.assertRaises(ValueError, msg=event):
                B.replay_from_seed([event])

    def test_every_unknown_kind_fails_loudly(self):
        # The output-bus records are not inputs, `repair`/`desync` are `t:` line
        # types rather than §1.1 kinds, and a typo has no kind at all.  None may
        # be silently folded as a play.  (`ability`/`hand_change` *are* §1.1
        # kinds now; their payload validation is covered by their own tests.)
        for kind in ("repair", "desync", "damage", "killed", "tower_damage",
                     "removed", "inject", "unit_death", "teleport", ""):
            with self.assertRaises(ValueError, msg=kind) as caught:
                B.replay_from_seed([{"tick": 1, "kind": kind, "team": 0}])
            self.assertIn(repr(kind), str(caught.exception))

    def test_malformed_repair_and_desync_lines_are_refused(self):
        # `t: repair|desync` are folded kinds now; a line missing their payload
        # is still loud and must not touch the log.
        for line in (
            {"t": "repair", "tick": 5, "team": 0, "card": "Knight",
             "tile": (1, 1)},
            {"t": "desync", "tick": 5, "team": 0, "card": "Knight",
             "tile": (1, 1)},
        ):
            before = copy.deepcopy(line)
            with self.assertRaises(ValueError, msg=line):
                B.replay_from_seed([line])
            self.assertEqual(line, before)

    def test_a_tower_destroyed_event_needs_a_known_team_and_side(self):
        for event in (
            {"tick": 5, "kind": "tower_destroyed", "team": 1},
            {"tick": 5, "kind": "tower_destroyed", "team": 1, "side": "middle"},
            {"tick": 5, "kind": "tower_destroyed", "team": 7, "side": "left"},
        ):
            with self.assertRaises(ValueError, msg=event):
                B.replay_from_seed([event])


class StopTickTest(unittest.TestCase):
    """`stop_tick` truncates the fold; an event exactly at it is applied."""

    EVENTS = [
        {"tick": 10, "team": 0, "card": "Knight", "tile": (3500, 24000)},
        {"tick": 20, "team": 0, "card": "Cannon", "tile": (5000, 20000)},
    ]

    def test_stop_tick_truncates_at_the_boundary(self):
        cases = {
            0: (0, []),
            10: (10, ["Knight"]),
            15: (15, ["Knight"]),
            20: (20, ["Cannon", "Knight"]),
            50: (50, ["Cannon", "Knight"]),
        }
        for stop, (tick, cards) in cases.items():
            bridge = B.replay_from_seed(self.EVENTS, seed=11, stop_tick=stop)
            self.assertEqual(bridge.battle.tick, tick, stop)
            self.assertEqual(sorted(u["card"] for u in bridge.snapshot()["units"]),
                             cards, stop)

    def test_a_negative_stop_tick_is_refused(self):
        with self.assertRaises(ValueError):
            B.replay_from_seed(self.EVENTS, stop_tick=-1)


class SeedAndForkTest(unittest.TestCase):
    """`seed` is reproducible and a fork is fully independent.

    Mutating a fork must not touch the parent's units, `views`, RNG or seed;
    stepping it must not move the parent's clock, projectiles or tower HP.
    """

    EVENTS = [
        {"tick": 4, "team": 0, "card": "Knight", "tile": (3500.0, 24300.0)},
        {"tick": 8, "team": 1, "card": "Musketeer", "tile": (5000.0, 8000.0)},
    ]

    def test_same_seed_folds_identically_and_a_different_seed_diverges(self):
        first = B.replay_from_seed(self.EVENTS, seed=7)
        second = B.replay_from_seed(self.EVENTS, seed=7)
        other = B.replay_from_seed(self.EVENTS, seed=8)
        self.assertEqual(digest(first), digest(second))
        self.assertNotEqual(digest(first), digest(other))

    def test_mutating_a_fork_cannot_touch_the_parent(self):
        parent = B.replay_from_seed(self.EVENTS, seed=7)
        parent.step(5)
        before = digest(parent)
        before_views = set(parent.battle.views)
        before_rng = parent.battle.random.state
        before_units = [(u.id, u.entity.x, u.entity.y, u.hp.hit_points if u.hp else 0)
                        for u in parent.battle.units]

        child = parent.fork()
        self.assertEqual(digest(child), before)
        self.assertIsNot(child.battle, parent.battle)
        self.assertIsNot(child.battle.views, parent.battle.views)
        for unit in child.battle.units:
            self.assertIs(child.battle.view_unit(unit.view), unit)
        for unit in parent.battle.units:
            self.assertIs(parent.battle.view_unit(unit.view), unit)

        # Mutate every class of child state the parent shares by accident if a
        # deep copy, a bound sink or a views map is wrong.
        child.inject(0, "Cannon", 5000, 20000, deploy_ticks=20)
        child.set_tower_hp(1, "left", 0.25)
        child.battle.units[0].entity.x = 123
        child.battle.units[0].hp.hit_points = 1
        child.battle.pending_spells.append((0, 0, "Poison", 1, 1))
        child.battle.random.next(1000)
        child.seed_value = 99
        child.step(30)
        child.drain_events()

        self.assertEqual(digest(parent), before)
        self.assertEqual(set(parent.battle.views), before_views)
        self.assertEqual(parent.battle.random.state, before_rng)
        self.assertEqual([(u.id, u.entity.x, u.entity.y,
                           u.hp.hit_points if u.hp else 0)
                          for u in parent.battle.units], before_units)
        self.assertEqual(parent.seed_value, 7)
        self.assertIs(parent.battle.view_unit(parent.battle.units[0].view),
                      parent.battle.units[0])

    def test_a_fork_does_not_share_a_projectile_in_flight(self):
        parent = B.Bridge(seed=7)
        parent.inject(0, "Fireball", 3500, 25500)
        parent.step(1)
        self.assertTrue(parent.battle.projectiles, "no projectile to fork")
        parent_tower = parent.snapshot()["towers"]["1:left"]["hp"]
        projectile = parent.battle.projectiles[0]
        before = (projectile.x, projectile.y, projectile.damage, set(projectile.hit_ids))
        child = parent.fork()
        child.step(80)
        self.assertEqual((projectile.x, projectile.y, projectile.damage,
                          set(projectile.hit_ids)), before)
        self.assertEqual(parent.snapshot()["towers"]["1:left"]["hp"], parent_tower)
        self.assertNotEqual(child.snapshot()["towers"]["1:left"]["hp"], parent_tower)


class CounterfactualTest(unittest.TestCase):
    """§6.3: searching edits leaves the observed frame, log and parent untouched."""

    TRUTH = [
        {"tick": 10, "team": 0, "card": "Knight", "tile": (3500.0, 24000.0)},
        {"tick": 30, "team": 0, "card": "Cannon", "tile": (5000.0, 20000.0)},
    ]

    def test_the_parent_and_inputs_are_restored_exactly(self):
        parent = B.replay_from_seed(self.TRUTH, seed=5)
        observed = parent.snapshot()
        parent_hash = digest(parent)
        parent_fields = copy.deepcopy(parent.snapshot())
        wrong = [dict(self.TRUTH[0]),
                 {"tick": 30, "team": 0, "card": "Cannon", "tile": (11000.0, 12000.0)}]
        alternatives = [(1, self.TRUTH[1])]
        events_before = copy.deepcopy(wrong)
        alternatives_before = copy.deepcopy(alternatives)
        observed_before = copy.deepcopy(observed)

        best, distance, results = B.counterfactual(observed, wrong, alternatives, seed=5)
        self.assertEqual(best, (1, self.TRUTH[1]))
        self.assertEqual(distance, 0.0)
        self.assertEqual(len(results), 1)
        self.assertEqual(wrong, events_before)
        self.assertEqual(alternatives, alternatives_before)
        self.assertEqual(observed, observed_before)
        self.assertEqual(digest(parent), parent_hash)
        self.assertEqual(parent.snapshot(), parent_fields)

    def test_a_json_round_tripped_observation_is_accepted(self):
        """The vision stack reads frames from JSON; tower keys arrive as strings."""
        observed = json.loads(json.dumps(B.replay_from_seed(self.TRUTH, seed=5).snapshot()))
        wrong = [self.TRUTH[0], {"tick": 30, "team": 0, "card": "Cannon",
                                 "tile": (11000.0, 12000.0)}]
        best, distance, _ = B.counterfactual(observed, wrong, [(1, self.TRUTH[1])], seed=5)
        self.assertEqual(best, (1, self.TRUTH[1]))
        self.assertEqual(distance, 0.0)


class ObservationTest(unittest.TestCase):
    """§2.11/§1.1: one JSON-serialisable observation with the pinned key set."""

    def payload(self):
        bridge = B.Bridge(seed=3)
        bridge.inject(0, "Knight", 3500.4, 24000.9, deploy_ticks=0)
        bridge.inject(1, "Musketeer", 14500.2, 8000.7, deploy_ticks=10)
        bridge.step(3)
        return bridge, bridge.observation()

    def test_the_top_level_key_set_is_pinned(self):
        _, snap = self.payload()
        self.assertEqual(set(snap), B.SNAPSHOT_KEYS)
        self.assertEqual(set(snap), {
            "tick", "towers", "units", "hands", "queue", "elixir", "phase",
            "crowns", "game_over", "winner",
        })

    def test_the_payload_is_json_serialisable_and_round_trips(self):
        _, snap = self.payload()
        blob = json.dumps(snap, sort_keys=True)
        again = json.loads(blob)
        self.assertEqual(again["tick"], snap["tick"])
        self.assertEqual(again["towers"]["0:left"], snap["towers"]["0:left"])
        self.assertEqual(again["units"], [
            {k: (list(v) if isinstance(v, tuple) else v) for k, v in unit.items()}
            for unit in snap["units"]
        ])
        self.assertIsInstance(snap["towers"], B.TowerTable)
        self.assertIsInstance(blob, str)

    def test_every_tower_row_carries_hp_side_and_slot(self):
        _, snap = self.payload()
        self.assertEqual(set(snap["towers"]), {
            "0:left", "0:right", "0:king", "1:left", "1:right", "1:king"})
        for key, row in snap["towers"].items():
            team, side = key.split(":")
            self.assertEqual(set(row), B.TOWER_KEYS)
            self.assertEqual(row["team"], int(team))
            self.assertEqual(row["side"], side)
            self.assertEqual(row["slot"], side)
            self.assertGreater(row["hp"], 0)
            self.assertAlmostEqual(row["fraction"], row["hp"] / row["max"], delta=1e-9)
            # The §1.1 tuple spelling still reads the same row.
            self.assertIs(snap["towers"][(int(team), side)], row)

    def test_every_unit_row_carries_row_side_position_hp_and_state(self):
        _, snap = self.payload()
        self.assertTrue(snap["units"])
        for unit in snap["units"]:
            self.assertEqual(set(unit), B.UNIT_KEYS)
            self.assertEqual(unit["row"], unit["card"])
            self.assertEqual(unit["side"], unit["team"])
            self.assertEqual(unit["position"], (unit["x"], unit["y"]))
            self.assertEqual(unit["position"], (int(unit["x"]), int(unit["y"])))
            self.assertIn(unit["state"], (S.STANDING, S.DEPLOYING, S.MOVING,
                                          S.ATTACKING, S.CASTING,
                                          S.WAITING_TO_DEPLOY, S.SPAWN_PATHFIND,
                                          S.INGAME_PATHFIND))
            self.assertAlmostEqual(unit["fraction"], unit["hp"] / unit["max"], delta=1e-9)
            self.assertIsInstance(unit["level"], int)
            self.assertGreaterEqual(unit["level"], 1)

    def test_crowns_elixir_hand_and_queue_are_present(self):
        _, snap = self.payload()
        self.assertEqual(set(snap["hands"]), {0, 1})
        self.assertEqual(len(snap["hands"][0]), 4)
        self.assertEqual(len(snap["hands"][1]), 4)
        self.assertEqual(set(snap["queue"]), {0, 1})
        self.assertEqual(set(snap["crowns"]), {0, 1})
        self.assertEqual(set(snap["elixir"]), {0, 1})
        self.assertIn(snap["phase"], (1, 2, 3))
        self.assertIsInstance(snap["game_over"], bool)

    def test_a_destroyed_tower_is_a_json_null(self):
        bridge = B.Bridge(seed=3)
        bridge.destroy_tower(1, "left")
        snap = bridge.observation()
        self.assertIsNone(snap["towers"]["1:left"])
        self.assertEqual(json.loads(json.dumps(snap))["towers"]["1:left"], None)


class InjectionTest(unittest.TestCase):
    """§2.1: both teams, elapsed deploy offsets, bounds, unknown cards.

    A spell injection is queued (effect) and returns `None`; it never creates a
    body.  Body injection returns a unit id and is idempotent within one tile.
    """

    def test_both_teams_and_elapsed_deploy_offsets(self):
        bridge = B.Bridge()
        left = bridge.inject(0, "Knight", 3500, 24000, deploy_ticks=0)
        right = bridge.inject(1, "Knight", 3500, 8000, deploy_ticks=20)
        self.assertIsNotNone(left)
        self.assertIsNotNone(right)
        self.assertEqual({u["team"] for u in units_of(bridge, "Knight")}, {0, 1})
        fresh = snapshot_unit(bridge, left)
        ready = snapshot_unit(bridge, right)
        self.assertEqual(fresh["state"], S.DEPLOYING)
        self.assertNotEqual(ready["state"], S.DEPLOYING)
        self.assertEqual(
            [u for u in bridge.battle.units if u.id == left][0].deploy_countdown, 1000)
        self.assertEqual(
            [u for u in bridge.battle.units if u.id == right][0].deploy_countdown, 0)

    def test_partial_and_over_elapsed_deploy_ticks(self):
        partial = B.Bridge()
        unit_id = partial.inject(0, "Knight", 3500, 24000, deploy_ticks=10)
        unit = [u for u in partial.battle.units if u.id == unit_id][0]
        self.assertEqual(unit.deploy_countdown, 500)
        over = B.Bridge()
        unit_id = over.inject(0, "Knight", 3500, 24000, deploy_ticks=1000)
        unit = [u for u in over.battle.units if u.id == unit_id][0]
        self.assertEqual(unit.deploy_countdown, 0)
        self.assertNotEqual(unit.entity.state, S.DEPLOYING)

    def test_deploy_ticks_must_be_a_non_negative_integer(self):
        for bad in (-1, 1.5, True):
            with self.assertRaises(ValueError, msg=bad):
                B.Bridge().inject(0, "Knight", 3500, 24000, deploy_ticks=bad)

    def test_reinjection_is_idempotent_and_never_resets_the_deploy(self):
        bridge = B.Bridge()
        unit_id = bridge.inject(0, "Knight", 9000, 19000, deploy_ticks=20)
        bridge.step(5)
        unit = [u for u in bridge.battle.units if u.id == unit_id][0]
        moved = (unit.entity.x, unit.entity.y)
        self.assertNotEqual(moved, (9000, 19000))

        again = bridge.inject(0, "Knight", unit.entity.x, unit.entity.y, deploy_ticks=0)
        self.assertEqual(again, unit_id)
        self.assertEqual(len(units_of(bridge, "Knight")), 1)
        # A frame that understates the elapsed time must not put it back into
        # the deploy second (§2.1's 317 HP subsidy).
        self.assertEqual(unit.deploy_countdown, 0)
        self.assertNotEqual(unit.entity.state, S.DEPLOYING)

    def test_reinjection_may_shorten_a_pending_deploy_timer(self):
        bridge = B.Bridge()
        unit_id = bridge.inject(0, "Knight", 3500, 24000, deploy_ticks=0)
        unit = [u for u in bridge.battle.units if u.id == unit_id][0]
        self.assertEqual(unit.deploy_countdown, 1000)
        bridge.inject(0, "Knight", 3500, 24000, deploy_ticks=10)
        self.assertEqual(unit.deploy_countdown, 500)

    def test_the_arena_bounds_are_exclusive_and_nan_is_refused(self):
        bridge = B.Bridge()
        self.assertIsNotNone(bridge.inject(0, "Knight", 0, 0))
        for x, y in ((B.ARENA_WIDTH, 0), (0, B.ARENA_HEIGHT), (-1, 0),
                     (0, -1), (math.nan, 0), (0, math.inf)):
            with self.assertRaises(ValueError, msg=(x, y)):
                B.Bridge().inject(0, "Knight", x, y)

    def test_an_unknown_card_raises_with_its_name(self):
        with self.assertRaises(KeyError) as caught:
            B.Bridge().inject(0, "NotACard", 3500, 24000)
        self.assertIn("NotACard", str(caught.exception))
        with self.assertRaises(KeyError) as caught:
            B.Bridge().inject(0, 99999999, 3500, 24000)
        self.assertIn("99999999", str(caught.exception))

    def test_a_float_tile_is_truncated_to_engine_units(self):
        bridge = B.Bridge()
        unit_id = bridge.inject(0, "Knight", 3500.9, 24000.2)
        unit = snapshot_unit(bridge, unit_id)
        self.assertEqual((unit["x"], unit["y"]), (3500, 24000))
        self.assertEqual(unit["position"], (3500, 24000))


class LevelTest(unittest.TestCase):
    """`inject` picks the level the caller's gamedata-keyed table names.

    `card_levels` is keyed by the gamedata card name, but `inject` may receive an
    id, a display name or a resolved row (`GoblinHut` -> `GoblinHut_Rework`).
    All three spellings must reach the same level instead of falling back to the
    side default, and `observation()["units"][*]["level"]` must publish it.
    """

    def test_goblinhut_by_name_and_id_are_level_11_with_1180_hp(self):
        for card in ("GoblinHut", B.card_id("GoblinHut")):
            bridge = B.Bridge(levels=(11, 11))
            bridge.inject(0, card, 9000, 10000)
            unit = [u for u in bridge.battle.units if u.row == "GoblinHut_Rework"][0]
            self.assertEqual((unit.level, unit.hp.maximum), (11, 1180))
            row = [u for u in bridge.observation()["units"]
                   if u["unit_id"] == unit.id][0]
            self.assertEqual(row["level"], 11)
            self.assertEqual(row["max"], 1180)

    def test_an_alias_finds_the_gamedata_level_entry(self):
        levels = ({"GoblinHut": 5}, {})
        for card in ("GoblinHut", B.card_id("GoblinHut")):
            bridge = B.Bridge(levels=(11, 11), card_levels=levels)
            bridge.inject(0, card, 9000, 10000)
            unit = [u for u in bridge.battle.units if u.row == "GoblinHut_Rework"][0]
            self.assertEqual((unit.level, unit.hp.maximum), (5, 673), card)
            row = [u for u in bridge.observation()["units"]
                   if u["unit_id"] == unit.id][0]
            self.assertEqual(row["level"], 5)

    def test_an_unknown_alias_still_raises(self):
        for card in ("GoblinHut_Nope", "NotACard"):
            with self.assertRaises(KeyError) as caught:
                B.Bridge().inject(0, card, 9000, 10000)
            self.assertIn(card, str(caught.exception))


class SpellInjectionTest(unittest.TestCase):
    """Spell injection queues an effect, never a body.

    This is the same rule `Battle.play_card` uses: a card in `SPELL_CARDS` is
    its own spell row, not the body `resolve_card_row` maps it to ("Rage" ->
    "RageBottle").  The curated deck rows FireballSpell/LogProjectileRolling are
    projectile rows and go through the spawn path.
    """

    def test_rage_by_name_is_the_same_effect_as_its_numeric_id(self):
        by_name = B.Bridge(seed=5)
        self.assertIsNone(by_name.inject(0, "Rage", 9000, 15000))
        by_name.step(10)
        by_id = B.Bridge(seed=5)
        self.assertIsNone(by_id.inject(0, 28000002, 9000, 15000))
        by_id.step(10)
        self.assertEqual([z.card for z in by_name.battle.zones], ["Rage"])
        self.assertEqual(
            [(z.card, z.x, z.y, z.until_ms) for z in by_name.battle.zones],
            [(z.card, z.x, z.y, z.until_ms) for z in by_id.battle.zones])
        self.assertEqual(digest(by_name), digest(by_id))
        self.assertFalse([u for u in by_name.battle.units if "Bottle" in u.card])

    def test_zap_and_fireball_create_no_body_and_land(self):
        for card in ("Zap", "Fireball", "FireballSpell", "LogProjectileRolling"):
            bridge = B.Bridge(seed=11)
            before = bridge.snapshot()["towers"]["1:left"]["hp"]
            self.assertIsNone(bridge.inject(0, card, 3500, 25500))
            self.assertEqual(units_of(bridge, card), [])
            self.assertFalse([u for u in bridge.battle.units
                              if u.kind not in ("king", "princess")])
            bridge.step(80)
            after = bridge.snapshot()["towers"]["1:left"]["hp"]
            self.assertLess(after, before, "%s dealt no tower damage" % card)

    def test_a_float_tile_spell_does_not_crash_the_fixed_point_engine(self):
        bridge = B.Bridge(seed=11)
        before = bridge.snapshot()["towers"]["1:left"]["hp"]
        bridge.inject(0, "Fireball", 3500.0, 25500.0)
        self.assertEqual(bridge.battle.pending_spawns[0][3:5], (3500, 25500))
        bridge.step(40)
        self.assertLess(bridge.snapshot()["towers"]["1:left"]["hp"], before)


class TowerControlTest(unittest.TestCase):
    """§2.6: tower team/side typos fail loudly; a repeat destroy is idempotent."""

    def test_a_bad_team_or_side_is_refused(self):
        for call in (lambda b: b.set_tower_hp(2, "left", 0.5),
                     lambda b: b.set_tower_hp(0, "middle", 0.5),
                     lambda b: b.destroy_tower(2, "left"),
                     lambda b: b.destroy_tower(0, "middle")):
            with self.assertRaises(ValueError):
                call(B.Bridge())

    def test_destroying_twice_adds_one_crown_and_one_bus_event(self):
        bridge = B.Bridge()
        self.assertTrue(bridge.destroy_tower(1, "left"))
        self.assertFalse(bridge.destroy_tower(1, "left"))
        self.assertEqual(bridge.snapshot()["crowns"], {0: 1, 1: 0})
        events = [e for e in bridge.drain_events() if e["kind"] == "tower_destroyed"]
        self.assertEqual(events, [{"tick": 0, "kind": "tower_destroyed",
                                   "team": 1, "side": "left"}])


class EventBusTest(unittest.TestCase):
    """§2.10: the output bus names every record it promises, JSON-serialisably.

    These records are output only; feeding any of them back to the fold is an
    unknown kind and is covered by `OrderAndTickTest`.
    """

    def test_injection_is_recorded(self):
        bridge = B.Bridge()
        bridge.inject(0, "Knight", 3500.4, 24000.6, deploy_ticks=20)
        events = [e for e in bridge.drain_events() if e["kind"] == "inject"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["team"], 0)
        self.assertEqual(events[0]["card"], "Knight")
        self.assertEqual(events[0]["tile"], (3500, 24000))
        self.assertEqual(events[0]["deploy_ticks"], 20)
        self.assertIn("card_id", events[0])
        json.dumps(events[0])

    def test_a_tower_fall_emits_its_damage_and_destruction(self):
        bridge = B.Bridge()
        bridge.set_tower_hp(1, "left", 0.001)
        bridge.inject(0, "HogRider", 3500, 25000, deploy_ticks=20)
        bridge.step(60)
        events = bridge.drain_events()
        destroyed = [e for e in events if e["kind"] == "tower_destroyed"]
        self.assertEqual(len(destroyed), 1)
        self.assertEqual((destroyed[0]["team"], destroyed[0]["side"]),
                         (1, "left"))
        self.assertIsInstance(destroyed[0]["tick"], int)
        final = [e for e in events if e["kind"] == "tower_damage"
                 and e["team"] == 1 and e["side"] == "left" and e["hp"] == 0]
        self.assertEqual(len(final), 1)
        self.assertEqual(bridge.snapshot()["crowns"], {0: 1, 1: 0})

    def test_a_removed_unit_is_reported_with_its_identity(self):
        bridge = B.Bridge()
        bridge.inject(0, "Knight", 9000, 16000, deploy_ticks=20)
        bridge.inject(1, "Skeleton", 9000, 16500, deploy_ticks=20)
        bridge.step(80)
        events = bridge.drain_events()
        kills = [e for e in events if e["kind"] == "killed"
                 and e["card_id"] == B.card_id("Skeleton")]
        removals = [e for e in events if e["kind"] == "removed"]
        self.assertTrue(kills, events)
        self.assertTrue(removals, events)
        self.assertEqual(kills[0]["team"], 1)
        json.dumps(events)

    def test_match_end_is_emitted_once(self):
        bridge = B.Bridge()
        bridge.destroy_tower(1, "king")
        bridge.step(20)
        first = [e for e in bridge.drain_events() if e["kind"] == "match_end"]
        self.assertEqual(len(first), 1)
        self.assertTrue(bridge.battle.game_over)
        bridge.step(20)
        self.assertEqual([e for e in bridge.drain_events()
                          if e["kind"] == "match_end"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
