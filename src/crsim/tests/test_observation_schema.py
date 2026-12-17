"""Tests for the observation contract the vision stack reads.

the development notes §1.1 (Snapshot) and §2 (API surface).

These tests pin what `Bridge.observation()` / `Bridge.snapshot()` actually
return: the exact key sets, the exact value types, JSON-serialisability of
every board shape the bridge can be in, and the identity of units and towers
across ticks. Nothing here changes the engine or the bridge; the gaps this
file measures are reported, not fixed.

The literal below was MEASURED, not invented: it is
`json.loads(json.dumps(B.Bridge(seed=0x12345678).snapshot()))` after
`inject(0, "Knight", 3500, 15000, deploy_ticks=20)` and `step(3)`.

MEASURED EXAMPLE PAYLOAD (JSON, tick 3)
```json
{
  "crowns": {"0": 0, "1": 0},
  "elixir": {"0": 6, "1": 6},
  "game_over": false,
  "hands": {
    "0": ["IceSpirits", "Musketeer", "Cannon", "HogRider"],
    "1": ["Skeleton", "LogProjectileRolling", "IceSpirits", "Knight"]
  },
  "phase": 1,
  "queue": {
    "0": ["Skeleton", "Knight", "LogProjectileRolling", "FireballSpell"],
    "1": ["Cannon", "HogRider", "Musketeer", "FireballSpell"]
  },
  "tick": 3,
  "towers": {
    "0:king": {"fraction": 1.0, "hp": 4824, "max": 4824,
               "side": "king", "slot": "king", "team": 0},
    "0:left": {"fraction": 1.0, "hp": 3052, "max": 3052,
               "side": "left", "slot": "left", "team": 0},
    "0:right": {"fraction": 1.0, "hp": 3052, "max": 3052,
                "side": "right", "slot": "right", "team": 0},
    "1:king": {"fraction": 1.0, "hp": 4824, "max": 4824,
               "side": "king", "slot": "king", "team": 1},
    "1:left": {"fraction": 1.0, "hp": 3052, "max": 3052,
               "side": "left", "slot": "left", "team": 1},
    "1:right": {"fraction": 1.0, "hp": 3052, "max": 3052,
                "side": "right", "slot": "right", "team": 1}
  },
  "units": [
    {"attached": false, "card": "Knight", "card_id": 26000000, "fraction": 1.0,
     "hp": 1766, "level": 11, "max": 1766, "position": [3547, 15170],
     "row": "Knight", "side": 0, "state": 1, "team": 0,
     "unit_id": 7, "x": 3547, "y": 15170}
  ],
  "winner": null
}
```

Measured gaps (pinned by
`RequirementsTest.test_state_missing_from_the_observation_is_pinned`, reported
not fixed):
  * tower row: no "alive"; a destroyed tower is the key `"team:side"` mapped
    to JSON null in a table that always has all six keys.
  * unit row: no "air" or "building" (`level` is present); `unit_id` is the id,
    `team` and `side` are both the team index (the tower row's "side" is a slot
    name).
  * observation: no "time"/"time_ms" (only `tick`, with TICK_MS = 50),
    and no projectiles, zones, pending spawns/spells.
  * unit: no deploy_countdown, stun/status, target or attack timer, so the
    next tick is not recomputable from the observation alone.
  * hand: row names, not card ids; no refill cooldown. `elixir` is the whole
    bar truncated to int, not §1.1's float. `FireballSpell` and
    `LogProjectileRolling` have no shipped card id at all (`_safe_card_id` is
    None), so those hand entries could not be expressed as §1.1 ids.

JSON safety was measured: every value is JSON-native except `position`, a
2-tuple (serialised as an array), and the int dict keys of `hands`, `queue`,
`elixir` and `crowns` (json.dumps stringifies them). `towers` is a
`TowerTable`, a dict subclass; it serialises as an object.
"""

import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim.match_side import SCALE

# The contract, copied literally so a change in bridge.py cannot silently
# redefine the test's expectation.
TOP_LEVEL_KEYS = frozenset((
    "tick", "towers", "units", "hands", "queue", "elixir", "phase",
    "crowns", "game_over", "winner",
))
TOWER_TABLE_KEYS = frozenset((
    "0:left", "0:right", "0:king",
    "1:left", "1:right", "1:king",
))
TOWER_ROW_KEYS = frozenset(("team", "side", "slot", "hp", "max", "fraction"))
UNIT_ROW_KEYS = frozenset((
    "unit_id", "card_id", "card", "row", "team", "side", "x", "y", "position",
    "hp", "max", "fraction", "state", "level", "attached",
))

# What the task's schema asks a consumer to be able to read. These are the
# fields the vision stack needs; the missing ones are asserted below so the gap
# is a failing test the day it changes rather than a silent divergence.
REQUIRED_TOWER_FIELDS = frozenset(("side", "slot", "hp", "alive"))
REQUIRED_UNIT_FIELDS = frozenset((
    "id", "card", "row", "side", "x", "y", "hp", "state", "air", "building",
    "level",
))
# `id` is present under the snapshot's own name.
UNIT_FIELD_ALIASES = {"id": "unit_id"}

# State the engine has and the observation drops. Pinned as a set so adding a
# field is a deliberate contract change with a test update.
EXPECTED_GAPS = frozenset((
    "tower.alive",
    "tower.hold_fire",
    "tower.activation_delay_ms",
    "unit.air",
    "unit.building",
    "unit.deploy_countdown",
    "unit.stun_until_ms",
    "unit.status_buffs",
    "unit.attack_timer_ms",
    "unit.reference",
    "observation.time_ms",
    "projectiles",
    "zones",
    "pending_spawns",
    "pending_spells",
    "hand.cooldown_ms",
    "hands.card_ids",
    "elixir.fraction",
))


def strict_dumps(value):
    """json.dumps that refuses NaN/Infinity and proves homogeneous sortable keys."""
    return json.dumps(value, sort_keys=True, allow_nan=False)


def measured_example():
    """The JSON block from the module docstring, parsed back to Python."""
    doc = __doc__ or ""
    tail = doc.split("MEASURED EXAMPLE PAYLOAD", 1)[1]
    block = tail.split("```json", 1)[1].split("```", 1)[0]
    return json.loads(block)


def unit_board():
    """A board with a walking troop, an air troop and a building."""
    # The fixture plays the Cannon on tick 0, so it opts out of the real
    # battle-start lock (MATCH_RULES M8) that Bridge applies by default.
    bridge = B.Bridge(seed=0x12345678, start_cooldown=False)
    # deploy_ticks=0 keeps the Knight in DEPLOYING, so the state the observation
    # cannot carry (deploy_countdown) is actually live in the fixture.
    bridge.inject(0, "Knight", 3500, 15000, deploy_ticks=0)
    bridge.inject(0, "Minion", 5000, 14000, deploy_ticks=20)
    # play_card is the engine's building path; inject("Cannon") makes a troop.
    if not bridge.battle.play_card(0, "Cannon", 6000, 14000):
        raise AssertionError("Cannon could not be played from the opening hand")
    bridge.step(1)
    return bridge


def spell_board():
    """A board with a live zone, a projectile in flight and a pending spawn."""
    bridge = B.Bridge()
    bridge.inject(0, "FireballSpell", 9000, 25500)
    bridge.step(1)                     # spawns the Fireball projectile
    bridge.inject(1, "Poison", 3500, 6500)
    bridge.step(1)                     # creates the Poison zone
    bridge.inject(1, "FireballSpell", 3500, 6500)
    return bridge                      # third spell still in pending_spawns


def full_board():
    """Units, towers, a zone, a projectile and a pending spawn in one snapshot."""
    bridge = unit_board()
    bridge.inject(0, "FireballSpell", 9000, 25500)
    bridge.step(1)
    bridge.inject(1, "Poison", 3500, 6500)
    bridge.step(1)
    bridge.inject(1, "FireballSpell", 3500, 6500)
    return bridge


def tower_row(snapshot, team, side):
    return snapshot["towers"]["%d:%s" % (team, side)]


class SchemaTestCase(unittest.TestCase):
    def assert_type(self, value, expected, label):
        self.assertIs(type(value), expected,
                      "%s: %r has type %s" % (label, value, type(value).__name__))

    def assert_json_round_trip(self, snapshot, label):
        text = strict_dumps(snapshot)
        parsed = json.loads(text)
        self.assertEqual(strict_dumps(parsed), text, "%s: JSON is not stable" % label)
        self.assertEqual(set(parsed), set(snapshot), "%s: keys changed" % label)
        return parsed


class KeySetTest(SchemaTestCase):
    """§1.1 / §2.11 — one observation shape, pinned key by key."""

    def test_top_level_key_set_is_exact(self):
        for label, bridge in (("fresh", B.Bridge()),
                              ("units", unit_board()),
                              ("spells", spell_board()),
                              ("full", full_board())):
            snapshot = bridge.observation()
            self.assertEqual(set(snapshot), set(TOP_LEVEL_KEYS), label)
        # The bridge's own declared contract must agree with the measurement.
        self.assertEqual(set(B.SNAPSHOT_KEYS), set(TOP_LEVEL_KEYS))

    def test_top_level_value_types(self):
        snapshot = unit_board().snapshot()
        self.assert_type(snapshot["tick"], int, "tick")
        self.assert_type(snapshot["towers"], B.TowerTable, "towers")
        self.assert_type(snapshot["units"], list, "units")
        self.assert_type(snapshot["hands"], dict, "hands")
        self.assert_type(snapshot["queue"], dict, "queue")
        self.assert_type(snapshot["elixir"], dict, "elixir")
        self.assert_type(snapshot["phase"], int, "phase")
        self.assert_type(snapshot["crowns"], dict, "crowns")
        self.assert_type(snapshot["game_over"], bool, "game_over")
        self.assertIn(type(snapshot["winner"]), (int, type(None)), "winner")
        self.assertIn(snapshot["phase"], (1, 2, 3))
        self.assertIn(snapshot["game_over"], (True, False))

    def test_tower_table_keys_and_row_types(self):
        bridge = B.Bridge()
        snapshot = bridge.snapshot()
        self.assertEqual(set(snapshot["towers"]), set(TOWER_TABLE_KEYS))
        for key in TOWER_TABLE_KEYS:
            team_text, side_text = key.split(":")
            row = snapshot["towers"][key]
            self.assert_type(row, dict, key)
            self.assertEqual(set(row), set(TOWER_ROW_KEYS), key)
            self.assert_type(row["team"], int, key + ".team")
            self.assert_type(row["side"], str, key + ".side")
            self.assert_type(row["slot"], str, key + ".slot")
            self.assert_type(row["hp"], int, key + ".hp")
            self.assert_type(row["max"], int, key + ".max")
            self.assert_type(row["fraction"], float, key + ".fraction")
            self.assertEqual(row["team"], int(team_text), key)
            self.assertEqual(row["side"], side_text, key)
            self.assertEqual(row["slot"], side_text, key)
            self.assertGreater(row["max"], 0)
            self.assertAlmostEqual(row["fraction"], row["hp"] / row["max"],
                                   delta=1e-12)
        # A tuple lookup is still accepted although JSON sees "team:side".
        self.assertEqual(snapshot["towers"][(0, "left")],
                         snapshot["towers"]["0:left"])

    def test_unit_row_keys_and_value_types(self):
        bridge = unit_board()
        snapshot = bridge.snapshot()
        units = {row["card"]: row for row in snapshot["units"]}
        self.assertEqual(set(units), {"Knight", "Minion", "Cannon"})
        for card, row in units.items():
            self.assertEqual(set(row), set(UNIT_ROW_KEYS), card)
            self.assert_type(row["unit_id"], int, card + ".unit_id")
            self.assert_type(row["card_id"], int, card + ".card_id")
            self.assert_type(row["card"], str, card + ".card")
            self.assert_type(row["row"], str, card + ".row")
            self.assert_type(row["team"], int, card + ".team")
            self.assert_type(row["side"], int, card + ".side")
            self.assert_type(row["x"], int, card + ".x")
            self.assert_type(row["y"], int, card + ".y")
            self.assert_type(row["position"], tuple, card + ".position")
            self.assert_type(row["hp"], int, card + ".hp")
            self.assert_type(row["max"], int, card + ".max")
            self.assert_type(row["fraction"], float, card + ".fraction")
            self.assert_type(row["state"], int, card + ".state")
            self.assert_type(row["level"], int, card + ".level")
            self.assertEqual(row["team"], row["side"], card)
            self.assertEqual(row["position"], (row["x"], row["y"]), card)
            self.assertGreaterEqual(row["state"], 0)
            self.assertLessEqual(row["state"], 16)  # state.MAX_STATE
            self.assertAlmostEqual(row["fraction"], row["hp"] / row["max"],
                                   delta=1e-12)
        # `card` and `row` are the same spelling for these rows; the id is numeric.
        for card, row in units.items():
            self.assertEqual(row["card"], row["row"], card)

    def test_hand_queue_deck_shape(self):
        bridge = B.Bridge()
        snapshot = bridge.snapshot()
        self.assertEqual(set(snapshot["hands"]), {0, 1})
        self.assertEqual(set(snapshot["queue"]), {0, 1})
        for team in (0, 1):
            hand = snapshot["hands"][team]
            queue = snapshot["queue"][team]
            self.assert_type(hand, list, "hands[%d]" % team)
            self.assert_type(queue, list, "queue[%d]" % team)
            self.assertEqual(len(hand), 4)
            self.assertEqual(len(hand) + len(queue), 8)  # the eight-card deck
            for entry in hand + queue:
                # Names, not §1.1 card ids: a string is what `get_hand` returns.
                self.assert_type(entry, str, "hand/queue entry")
            ids = [B._safe_card_id(entry) for entry in hand + queue]
            # FireballSpell and LogProjectileRolling name no shipped card id.
            self.assertEqual(ids.count(None), 2,
                             "two id-less rows per eight-card deck")
            self.assertTrue(any(type(card_id) is int and card_id > 0
                                for card_id in ids))

    def test_crowns_elixir_phase_and_clock_types(self):
        bridge = B.Bridge()
        bridge.step(3)
        snapshot = bridge.snapshot()
        self.assert_type(snapshot["tick"], int, "tick")
        self.assertEqual(snapshot["tick"], bridge.battle.tick)
        self.assertEqual(bridge.battle.time_ms, snapshot["tick"] * B.TICK_MS)
        # There is no clock field in seconds or milliseconds; tick is the only one.
        self.assertNotIn("time", snapshot)
        self.assertNotIn("time_ms", snapshot)
        for name in ("crowns", "elixir"):
            mapping = snapshot[name]
            self.assertEqual(set(mapping), {0, 1}, name)
            for team in (0, 1):
                self.assert_type(mapping[team], int, "%s[%d]" % (name, team))
        self.assertEqual(snapshot["crowns"][0], bridge.battle.crowns(0))
        self.assertEqual(snapshot["crowns"][1], bridge.battle.crowns(1))
        self.assertEqual(snapshot["elixir"][0], bridge.battle.whole_elixir(0))
        self.assertEqual(snapshot["elixir"][1], bridge.battle.whole_elixir(1))
        self.assert_type(snapshot["phase"], int, "phase")
        self.assertEqual(snapshot["phase"], bridge.phase())

    def test_elixir_is_truncated_to_whole_numbers(self):
        bridge = B.Bridge()
        bridge.step(3)
        snapshot = bridge.snapshot()
        # The engine keeps ten-thousandths; the observation drops the remainder.
        self.assertNotEqual(bridge.battle.sides[0].elixir % SCALE, 0)
        self.assertEqual(snapshot["elixir"][0], bridge.battle.whole_elixir(0))
        self.assert_type(snapshot["elixir"][0], int, "elixir[0]")

    def test_tower_and_unit_side_mean_different_things(self):
        """Both rows have a "side"; the tower's is a slot name, the unit's a team."""
        snapshot = B.Bridge().snapshot()
        self.assert_type(tower_row(snapshot, 0, "left")["side"], str, "tower.side")
        bridge = unit_board()
        row = [r for r in bridge.snapshot()["units"] if r["card"] == "Knight"][0]
        self.assert_type(row["side"], int, "unit.side")
        self.assertEqual(row["side"], row["team"])


class RequestedFieldTest(SchemaTestCase):
    """Task schema: which requested fields exist, and which are missing."""

    def test_requested_tower_fields_have_exactly_one_gap(self):
        present = set(TOWER_ROW_KEYS)
        missing = set(REQUIRED_TOWER_FIELDS) - present
        self.assertEqual(missing, {"alive"},
                         "tower.alive must stay a documented gap")

    def test_requested_unit_fields_have_exactly_two_gaps(self):
        present = set(UNIT_ROW_KEYS) | set(UNIT_FIELD_ALIASES)
        missing = set(REQUIRED_UNIT_FIELDS) - present
        self.assertEqual(missing, {"air", "building"},
                         "unit air/building must stay documented gaps")
        # `id` is spelled unit_id; the raw name is absent.
        self.assertIn("unit_id", UNIT_ROW_KEYS)
        self.assertNotIn("id", UNIT_ROW_KEYS)

    def test_destroyed_tower_is_a_null_row_in_the_same_table(self):
        bridge = B.Bridge()
        before = bridge.snapshot()
        self.assertNotIn(None, before["towers"].values())
        self.assertTrue(bridge.destroy_tower(1, "left"))
        after = bridge.observation()
        # The table still has all six keys: the identity survives, the row is null.
        self.assertEqual(set(after["towers"]), set(TOWER_TABLE_KEYS))
        self.assertIsNone(after["towers"]["1:left"])
        self.assertEqual(after["towers"][(1, "left")], None)
        self.assertIsNotNone(after["towers"]["1:right"])
        self.assertIsNotNone(after["towers"]["0:left"])
        for key in TOWER_TABLE_KEYS - {"1:left"}:
            self.assertEqual(after["towers"][key], before["towers"][key], key)
        parsed = self.assert_json_round_trip(after, "destroyed tower")
        self.assertIn("1:left", parsed["towers"])
        self.assertIsNone(parsed["towers"]["1:left"])
        # No `alive` flag exists: null-in-a-fixed-six-key table is the whole signal.
        self.assertNotIn("alive", TOWER_ROW_KEYS)


class JsonTest(SchemaTestCase):
    """Every board shape must survive a strict json.dumps."""

    def test_fresh_board_is_json_safe(self):
        snapshot = B.Bridge().snapshot()
        parsed = self.assert_json_round_trip(snapshot, "fresh")
        self.assertEqual(parsed["units"], [])
        self.assertEqual(set(parsed["towers"]), set(TOWER_TABLE_KEYS))

    def test_zones_pending_spawns_and_projectiles_are_json_safe(self):
        bridge = spell_board()
        self.assertTrue(bridge.battle.zones, "a Poison zone must be live")
        self.assertTrue(bridge.battle.projectiles, "a Fireball must be in flight")
        self.assertTrue(bridge.battle.pending_spawns, "a third spell must be queued")
        snapshot = bridge.observation()
        parsed = self.assert_json_round_trip(snapshot, "spells")
        # They are not in the observation at all: the JSON is safe because the
        # engine objects are dropped, not because they were serialised.
        for name in ("zones", "projectiles", "pending_spawns", "pending_spells"):
            self.assertNotIn(name, snapshot)
            self.assertNotIn(name, parsed)

    def test_folded_log_is_json_safe(self):
        events = [
            {"tick": 5, "team": 0, "card_id": "Knight",
             "tile": (3500.0, 24000.0)},
            {"tick": 5, "team": 1, "card": "Musketeer",
             "tile": (5000.0, 8000.0)},
            {"tick": 20, "kind": "tower_destroyed", "team": 1, "side": "left"},
            {"tick": 30, "team": 0, "card": "HogRider",
             "tile": (14500.0, 24000.0)},
        ]
        bridge = B.replay_from_seed(events, seed=11)
        snapshot = bridge.observation()
        parsed = self.assert_json_round_trip(snapshot, "folded log")
        self.assertTrue(parsed["units"], "the folded board must have bodies")
        self.assertIsNone(parsed["towers"]["1:left"])
        # Folding and serialising twice gives byte-identical JSON.
        second = B.replay_from_seed(events, seed=11)
        self.assertEqual(strict_dumps(snapshot), strict_dumps(second.snapshot()))

    def test_post_game_over_board_is_json_safe(self):
        bridge = B.Bridge()
        bridge.destroy_tower(1, "left")
        bridge.destroy_tower(1, "right")
        bridge.destroy_tower(1, "king")
        bridge.step(1)
        snapshot = bridge.observation()
        self.assertTrue(snapshot["game_over"])
        self.assertEqual(snapshot["winner"], 0)
        self.assertEqual(snapshot["crowns"][0], 3)
        for side in ("left", "right", "king"):
            self.assertIsNone(snapshot["towers"]["1:%s" % side])
        parsed = self.assert_json_round_trip(snapshot, "post game over")
        self.assertTrue(parsed["game_over"])
        self.assertEqual(parsed["winner"], 0)

    def test_json_native_value_types_are_pinned(self):
        snapshot = full_board().observation()
        bad = []
        tuples = []
        non_string_keys = set()

        def walk(value, path):
            if value is None or type(value) in (bool, int, str):
                return
            if type(value) is float:
                if not math.isfinite(value):
                    bad.append(path)
                return
            if isinstance(value, tuple):
                tuples.append(path)
                walk(list(value), path)
                return
            if isinstance(value, list):
                for index, item in enumerate(value):
                    walk(item, "%s[%d]" % (path, index))
                return
            if isinstance(value, dict):
                for key, item in value.items():
                    if type(key) is not str:
                        non_string_keys.add(path)
                    walk(item, ("%s.%s" % (path, key)) if path else str(key))
                return
            bad.append(path)

        walk(snapshot, "")
        self.assertEqual(bad, [], "values json cannot represent: %r" % (bad,))
        # The only non-native value is each unit's 2-tuple position.
        self.assertEqual(len(tuples), len(snapshot["units"]))
        for path in tuples:
            self.assertTrue(path.endswith(".position"), path)
        # The only non-string object keys are the int team keys; json stringifies them.
        self.assertEqual(non_string_keys, {"hands", "queue", "elixir", "crowns"})
        # Strict dumps (no NaN/Infinity) succeeds and is stable across a round trip.
        parsed = self.assert_json_round_trip(snapshot, "full")
        self.assert_type(parsed["towers"], dict, "parsed towers")
        self.assertNotIsInstance(parsed["towers"], B.TowerTable)
        for team in (0, 1):
            self.assertIn(str(team), parsed["hands"])
            self.assertEqual(parsed["hands"][str(team)], snapshot["hands"][team])
            self.assertIsInstance(parsed["units"][0]["position"], list)
            self.assertEqual(parsed["units"][0]["position"],
                             list(snapshot["units"][0]["position"]))


class IdentityTest(SchemaTestCase):
    """Task 3 — stable ids and tower keys, unambiguous destruction."""

    def test_unit_id_is_stable_while_alive(self):
        bridge = B.Bridge(seed=0x12345678)
        unit_id = bridge.inject(0, "Knight", 3500, 15000, deploy_ticks=20)
        identities = set()
        positions = set()
        for _ in range(8):
            bridge.step(1)
            rows = [row for row in bridge.observation()["units"]
                    if row["unit_id"] == unit_id]
            self.assertEqual(len(rows), 1)
            row = rows[0]
            identities.add((row["unit_id"], row["card"], row["row"], row["team"]))
            positions.add((row["x"], row["y"]))
        self.assertEqual(identities,
                         {(unit_id, "Knight", "Knight", 0)})
        self.assertGreater(len(positions), 1, "the Knight must actually walk")

    def test_a_fork_reports_the_same_unit_ids(self):
        bridge = B.Bridge()
        bridge.inject(0, "Knight", 3500, 15000, deploy_ticks=20)
        bridge.step(5)
        parent = bridge.observation()
        child = bridge.fork().observation()
        self.assertEqual(parent["units"], child["units"])
        self.assertEqual(parent["towers"], child["towers"])

    def test_unit_ids_are_not_reused_after_death(self):
        bridge = B.Bridge()
        skeleton = bridge.inject(0, "Skeleton", 3500, 22000, deploy_ticks=20)
        bridge.step(100)
        self.assertFalse([row for row in bridge.observation()["units"]
                          if row["unit_id"] == skeleton])
        knight = bridge.inject(0, "Knight", 3500, 15000, deploy_ticks=20)
        self.assertGreater(knight, skeleton)
        self.assertNotEqual(knight, skeleton)

    def test_tower_keys_and_rows_are_stable_across_ticks_and_forks(self):
        bridge = B.Bridge()
        first = bridge.observation()
        bridge.step(200)
        later = bridge.observation()
        child = bridge.fork().observation()
        self.assertEqual(set(first["towers"]), set(TOWER_TABLE_KEYS))
        self.assertEqual(set(later["towers"]), set(TOWER_TABLE_KEYS))
        self.assertEqual(set(child["towers"]), set(TOWER_TABLE_KEYS))
        for key in TOWER_TABLE_KEYS:
            team, side = key.split(":")
            for snapshot in (first, later, child):
                row = snapshot["towers"][key]
                self.assertEqual(row["team"], int(team), key)
                self.assertEqual(row["side"], side, key)
                self.assertEqual(row["slot"], side, key)
        self.assertEqual(later["towers"], child["towers"])


class RequirementsTest(SchemaTestCase):
    """§1.1 Snapshot fields, and the engine state the observation cannot carry."""

    def test_requirements_snapshot_fields_are_present(self):
        bridge = unit_board()
        snapshot = bridge.observation()
        self.assert_type(snapshot["tick"], int, "tick")
        self.assertTrue(snapshot["towers"])
        self.assertTrue(snapshot["units"])
        for team in (0, 1):
            self.assertIn(team, snapshot["hands"])
            self.assertIn(team, snapshot["elixir"])
        self.assertIn(snapshot["phase"], (1, 2, 3))
        for row in snapshot["units"]:
            # §1.1 units = (unit_id, card_id, team, x, y, hp_fraction)
            self.assertIn("unit_id", row)
            self.assertIn("card_id", row)
            self.assertIn("team", row)
            self.assertIn("x", row)
            self.assertIn("y", row)
            self.assertIn("fraction", row)
            self.assertGreaterEqual(row["fraction"], 0.0)
            self.assertLessEqual(row["fraction"], 1.0)
        for key in TOWER_TABLE_KEYS:
            row = snapshot["towers"][key]
            if row is not None:
                self.assertGreaterEqual(row["fraction"], 0.0)
                self.assertLessEqual(row["fraction"], 1.0)

    def test_state_missing_from_the_observation_is_pinned(self):
        bridge = full_board()
        snapshot = bridge.observation()
        units = {row["card"]: row for row in snapshot["units"]}
        self.assertEqual(set(units), {"Knight", "Minion", "Cannon"})
        engine_units = {unit.card: unit for unit in bridge.battle.units
                        if unit.card in units}
        knight = engine_units["Knight"]
        minion = engine_units["Minion"]
        cannon = engine_units["Cannon"]
        # The engine really distinguishes these; the observation does not.
        self.assertNotEqual(minion.entity.air, knight.entity.air)
        self.assertTrue(cannon.entity.building)
        self.assertGreater(knight.deploy_countdown, 0)
        self.assertEqual(knight.level, 11)
        self.assertTrue(bridge.battle.projectiles)
        self.assertTrue(bridge.battle.zones)
        self.assertTrue(bridge.battle.pending_spawns)
        self.assertTrue(hasattr(bridge.battle.sides[0].hand, "cooldown_ms"))
        self.assertTrue(hasattr(knight, "stun_until_ms"))
        self.assertTrue(hasattr(knight, "status_buffs"))
        self.assertTrue(hasattr(knight.target, "attack_timer_ms"))
        self.assertTrue(hasattr(knight.target, "reference"))

        gaps = set()
        for row in units.values():
            for missing in ("air", "building", "deploy_countdown",
                            "stun_until_ms", "status_buffs", "attack_timer_ms",
                            "reference"):
                if missing not in row:
                    gaps.add("unit." + missing)
        for key in TOWER_TABLE_KEYS:
            row = snapshot["towers"][key]
            if row is None:
                continue
            for missing in ("alive", "hold_fire", "activation_delay_ms"):
                if missing not in row:
                    gaps.add("tower." + missing)
        if "time_ms" not in snapshot:
            gaps.add("observation.time_ms")
        for name in ("projectiles", "zones", "pending_spawns", "pending_spells"):
            if name not in snapshot:
                gaps.add(name)
        if "cooldown_ms" in bridge.battle.sides[0].hand.__slots__:
            gaps.add("hand.cooldown_ms")
        if all(type(entry) is str for entry in snapshot["hands"][0]):
            gaps.add("hands.card_ids")
        if type(snapshot["elixir"][0]) is int:
            gaps.add("elixir.fraction")
        self.assertEqual(gaps, set(EXPECTED_GAPS),
                         "the documented observation gaps changed")


class MeasuredExampleTest(SchemaTestCase):
    """The docstring payload is the measured tick-3 board, not an invention."""

    def test_documented_example_key_sets(self):
        example = measured_example()
        self.assertEqual(set(example), set(TOP_LEVEL_KEYS))
        self.assertEqual(set(example["towers"]), set(TOWER_TABLE_KEYS))
        self.assertTrue(example["units"])
        for row in example["units"]:
            self.assertEqual(set(row), set(UNIT_ROW_KEYS))
        for row in example["towers"].values():
            self.assertEqual(set(row), set(TOWER_ROW_KEYS))

    def test_documented_example_is_reproducible(self):
        bridge = B.Bridge(seed=0x12345678)
        bridge.inject(0, "Knight", 3500, 15000, deploy_ticks=20)
        bridge.step(3)
        measured = json.loads(strict_dumps(bridge.snapshot()))
        self.assertEqual(measured, measured_example())
        self.assertEqual(bridge.snapshot()["tick"], 3)
        self.assertEqual(measured["units"][0]["card"], "Knight")
        self.assertEqual(measured["units"][0]["unit_id"], 7)


if __name__ == "__main__":
    unittest.main()
