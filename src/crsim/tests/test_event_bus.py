# The observation event bus: what `Bridge.observation()` exposes as deltas.
#
# The bridge has two different streams and they are easy to confuse:
#
#   * `observation()` / `snapshot()` is an *absolute* frame: tick, towers,
#     units, hands, queue, elixir, crowns, game_over, winner.  It has no event
#     list, so two observations must be diffed by the caller.
#   * `drain_events()` is the §2.10 *delta* bus: records appended by `inject`,
#     `destroy_tower` and every stepped tick, consumed and cleared by `drain`.
#
# This file pins the delta bus on one synthetic, deterministic match.  The match
# is small enough that every event can be listed literally: injection, unit
# damage, a unit kill, two princess falls, a king fall and match end.  The table
# below pins each record's tick, entity id and complete payload; the state tests
# then prove the record describes a real change on the board, not just a log
# line.  Finally the bus is folded back onto the initial observation and the
# folded state is compared with every frame.
#
# The gaps this file measures (printed by the last test class):
#   * no `spawned` record: `inject` is the only creation line and its payload
#     has no `unit_id`, `hp` or `max`, so the caller has to keep `inject`'s
#     return value to link the event to a body;
#   * no `ability`, `hand_change`, `overtime`, `play` or `spell` record: those
#     are §1.1 *input* kinds, folded by `replay_from_seed`, never emitted here;
#   * the bus cannot be fed back to `replay_from_seed`: `inject`, `damage`,
#     `killed`, `removed` and `tower_damage` are all unknown to the input fold.

import json
import os
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from crsim import bridge as B  # noqa: E402

TOWER_KINDS = ("king", "princess")
SEED = 11
LEVEL = 11

# The bus kinds this synthetic match actually emits.
EMITTED_KINDS = frozenset((
    "inject", "damage", "killed", "removed",
    "tower_damage", "tower_destroyed", "match_end",
))

# Kinds the task names as part of the observation bus.
TASK_NAMED_KINDS = frozenset((
    "spawned", "killed", "removed", "tower_destroyed", "ability", "match_end",
))

# Kinds §1.1 lets an *input* log carry through `replay_from_seed` (a PlayEvent
# spells play/spell, and has no `kind` at all in its canonical form).
FOLD_INPUT_KINDS = frozenset((
    "play", "spell", "tower_destroyed", "match_end", "overtime",
    "ability", "hand_change",
))

# Exact payload key set per emitted kind.  This is the observation contract for
# the delta bus, kept separate from the Snapshot key set in bridge.py.
PAYLOAD_KEYS = {
    "inject": frozenset(("tick", "kind", "team", "card_id", "card", "tile",
                         "deploy_ticks", "spell")),
    "damage": frozenset(("tick", "kind", "unit_id", "team", "card_id",
                         "amount", "hp")),
    "killed": frozenset(("tick", "kind", "unit_id", "team", "card_id")),
    "removed": frozenset(("tick", "kind", "unit_id", "team", "card_id")),
    "tower_damage": frozenset(("tick", "kind", "team", "side", "amount", "hp")),
    "tower_destroyed": frozenset(("tick", "kind", "team", "side")),
    "match_end": frozenset(("tick", "kind", "team", "side")),
}


# ---------------------------------------------------------------------------
# the synthetic match
# ---------------------------------------------------------------------------

def run_synthetic_match(seed=SEED):
    """A 46-tick match that exercises every emitted bus kind.

    Tick 0: both teams' bodies are injected; team 1's princesses and King start
    at a few HP so a single hit fells them later.  Team 0's left Knight fights a
    Skeleton, which supplies the unit damage/kill records.  The left and right
    Knights fell both princess towers (ticks 34 and 10), then a Hog Rider fells
    the King at tick 46 and the match ends.

    Events and snapshots are drained after every tick, so the returned mapping is
    exactly the stream a caller consuming the bus would see.
    """
    bridge = B.Bridge(levels=(LEVEL, LEVEL), king_levels=(LEVEL, LEVEL), seed=seed)
    bridge.set_tower_hp(1, "left", 0.002)
    bridge.set_tower_hp(1, "right", 0.002)
    bridge.set_tower_hp(1, "king", 0.001)

    tower_ids = {unit.id: (unit.side, unit.slot)
                 for unit in bridge.battle.units if unit.kind in TOWER_KINDS}
    injections = []

    def inject(team, card, x, y):
        unit_id = bridge.inject(team, card, x, y, deploy_ticks=20)
        unit = [u for u in bridge.battle.units if u.id == unit_id][0]
        injections.append({
            "id": unit_id, "team": team, "card": card, "tile": (x, y),
            "hp": unit.hp.hit_points, "max": unit.hp.maximum,
        })
        return unit_id

    inject(0, "Knight", 3500, 24300)
    inject(0, "Knight", 14500, 24300)
    inject(1, "Skeleton", 3500, 23800)

    events = {0: bridge.drain_events()}
    snapshots = {0: bridge.snapshot()}
    final_tick = 0
    hog_tick = None
    for _ in range(1, 120):
        bridge.step(1)
        tick = bridge.battle.tick
        snapshot = bridge.snapshot()
        if (hog_tick is None and snapshot["towers"]["1:left"] is None
                and snapshot["towers"]["1:right"] is None):
            hog_tick = tick
            inject(0, "HogRider", 9000, 27500)
            snapshot = bridge.snapshot()
        events[tick] = bridge.drain_events()
        snapshots[tick] = snapshot
        final_tick = tick
        if bridge.battle.game_over:
            break

    return {
        "bridge": bridge,
        "events": events,
        "snapshots": snapshots,
        "injections": injections,
        "tower_ids": tower_ids,
        "hog_tick": hog_tick,
        "final_tick": final_tick,
    }


_SCENARIO = None


def synthetic_match():
    global _SCENARIO
    if _SCENARIO is None:
        _SCENARIO = run_synthetic_match()
    return _SCENARIO


def event_stream(scenario):
    return [event for tick in sorted(scenario["events"])
            for event in scenario["events"][tick]]


def units(snapshot):
    return {unit["unit_id"]: unit for unit in snapshot["units"]}


def tower_hp(snapshot, team, side):
    row = snapshot["towers"]["%d:%s" % (team, side)]
    return None if row is None else row["hp"]


# Expected stream, verbatim: (tick, kind, entity id, payload).  A tower's
# entity id is the tower body's unit id (4/5/6); an `inject`'s entity id is the
# value `inject` returned (the payload itself has no id); match_end has none.
EXPECTED_EVENT_TABLE = (
    (0, "inject", 7, {
        "team": 0, "card_id": B.card_id("Knight"), "card": "Knight",
        "tile": (3500, 24300), "deploy_ticks": 20, "spell": False}),
    (0, "inject", 8, {
        "team": 0, "card_id": B.card_id("Knight"), "card": "Knight",
        "tile": (14500, 24300), "deploy_ticks": 20, "spell": False}),
    (0, "inject", 9, {
        "team": 1, "card_id": B.card_id("Skeleton"), "card": "Skeleton",
        "tile": (3500, 23800), "deploy_ticks": 20, "spell": False}),

    (10, "killed", 5, {"unit_id": 5, "team": 1, "card_id": None}),
    (10, "removed", 5, {"unit_id": 5, "team": 1, "card_id": None}),
    (10, "killed", 9, {
        "unit_id": 9, "team": 1, "card_id": B.card_id("Skeleton")}),
    (10, "removed", 9, {
        "unit_id": 9, "team": 1, "card_id": B.card_id("Skeleton")}),
    (10, "tower_damage", 5, {
        "team": 1, "side": "right", "amount": 6, "hp": 0}),
    (10, "tower_destroyed", 5, {"team": 1, "side": "right"}),

    # 17 -> 18: the attacking Knight is now pushed off the princess tower it
    # overlaps (push pass in every state, as crforge), so the shot lands a
    # tick later; the second shot 33 -> 34 likewise.
    (18, "damage", 7, {
        "unit_id": 7, "team": 0, "card_id": B.card_id("Knight"),
        "amount": 109, "hp": 1657}),
    (34, "damage", 7, {
        "unit_id": 7, "team": 0, "card_id": B.card_id("Knight"),
        "amount": 109, "hp": 1548}),

    (34, "killed", 4, {"unit_id": 4, "team": 1, "card_id": None}),
    (34, "removed", 4, {"unit_id": 4, "team": 1, "card_id": None}),
    (34, "tower_damage", 4, {
        "team": 1, "side": "left", "amount": 6, "hp": 0}),
    (34, "tower_destroyed", 4, {"team": 1, "side": "left"}),
    (34, "inject", 10, {  # 10, not 12: shots take no entity id (crforge kind bands)
        "team": 0, "card_id": B.card_id("HogRider"), "card": "HogRider",
        "tile": (9000, 27500), "deploy_ticks": 20, "spell": False}),

    (46, "killed", 6, {"unit_id": 6, "team": 1, "card_id": None}),
    (46, "removed", 6, {"unit_id": 6, "team": 1, "card_id": None}),
    (46, "tower_damage", 6, {
        "team": 1, "side": "king", "amount": 5, "hp": 0}),
    (46, "tower_destroyed", 6, {"team": 1, "side": "king"}),
    (46, "match_end", None, {"team": 0, "side": None}),
)


def observed_event_table(scenario):
    """The stream in EXPECTED_EVENT_TABLE's shape (full payloads, ids attached)."""
    injections = iter(scenario["injections"])
    by_tower = {(team, side): unit_id
                for unit_id, (team, side) in scenario["tower_ids"].items()}
    rows = []
    for event in event_stream(scenario):
        kind = event["kind"]
        entity_id = event.get("unit_id")
        if kind in ("tower_damage", "tower_destroyed"):
            entity_id = by_tower[(event["team"], event["side"])]
        elif kind == "inject":
            entity_id = next(injections)["id"]
        payload = {key: value for key, value in event.items()
                   if key not in ("tick", "kind")}
        rows.append((event["tick"], kind, entity_id, payload))
    return tuple(rows)


# ---------------------------------------------------------------------------
# enumeration: every kind, tick, entity and payload key
# ---------------------------------------------------------------------------

class ObservationDeltaChannelTest(unittest.TestCase):
    def test_observation_is_an_absolute_frame_and_drain_is_the_delta_channel(self):
        scenario = synthetic_match()
        bridge = scenario["bridge"]
        observation = bridge.observation()
        self.assertEqual(observation, bridge.snapshot())
        self.assertEqual(frozenset(observation), B.SNAPSHOT_KEYS)
        self.assertNotIn("events", observation)
        # The scenario consumed the bus tick by tick; nothing is left behind.
        self.assertEqual(bridge.drain_events(), [])


class EventTableTest(unittest.TestCase):
    def test_every_event_kind_tick_entity_and_payload_is_pinned(self):
        self.maxDiff = None
        scenario = synthetic_match()
        observed = observed_event_table(scenario)
        self.assertEqual(observed, EXPECTED_EVENT_TABLE)
        self.assertEqual({row[1] for row in observed}, set(EMITTED_KINDS))
        print("\nEVENT TABLE (tick, kind, entity, payload):")
        for row in observed:
            print("  %s" % (row,))

    def test_payload_keys_are_exact_and_json_serialisable(self):
        scenario = synthetic_match()
        stream = event_stream(scenario)
        for event in stream:
            self.assertEqual(frozenset(event), PAYLOAD_KEYS[event["kind"]],
                             event)
        json.dumps(stream)  # tuples in `tile` become JSON arrays; no objects
        round_tripped = json.loads(json.dumps(stream))
        self.assertEqual([e["kind"] for e in round_tripped],
                         [e["kind"] for e in stream])

    def test_injections_name_a_body_only_through_the_callers_return_value(self):
        scenario = synthetic_match()
        inject_events = [event for event in event_stream(scenario)
                         if event["kind"] == "inject"]
        self.assertEqual(len(inject_events), len(scenario["injections"]))
        self.assertEqual([record["id"] for record in scenario["injections"]],
                         [7, 8, 9, 10])  # shots take no entity id
        for event, record in zip(inject_events, scenario["injections"]):
            self.assertNotIn("unit_id", event)
            self.assertNotIn("hp", event)
            self.assertNotIn("max", event)
            tick = event["tick"]
            row = units(scenario["snapshots"][tick]).get(record["id"])
            self.assertIsNotNone(row, "injected id %d is not on the board"
                                 % record["id"])
            self.assertEqual((row["team"], row["card"], row["x"], row["y"]),
                             (record["team"], record["card"]) + record["tile"])
            self.assertEqual((row["hp"], row["max"]),
                             (record["hp"], record["max"]))

    def test_the_bus_never_emits_the_spawn_and_ability_kinds(self):
        scenario = synthetic_match()
        kinds = {event["kind"] for event in event_stream(scenario)}
        self.assertEqual(kinds, set(EMITTED_KINDS))
        missing_from_task = TASK_NAMED_KINDS - kinds
        missing_from_fold_input = FOLD_INPUT_KINDS - kinds
        self.assertEqual(missing_from_task, {"spawned", "ability"})
        self.assertEqual(missing_from_fold_input,
                         {"play", "spell", "overtime", "ability", "hand_change"})
        print("\nMISSING BUS KINDS (named by the task): %s"
              % sorted(missing_from_task))
        print("MISSING BUS KINDS (foldable §1.1 input): %s"
              % sorted(missing_from_fold_input))
        print("GAP: a spawn is only an `inject` line, with no unit_id/hp/max; "
              "there is no `spawned` record. Ability activation, hand changes, "
              "overtime and play/spell lines never appear on the output bus.")


# ---------------------------------------------------------------------------
# every event must describe a real state change
# ---------------------------------------------------------------------------

class EventStateChangeTest(unittest.TestCase):
    def test_damage_matches_the_hp_delta_on_the_board(self):
        scenario = synthetic_match()
        damage = [event for event in event_stream(scenario)
                  if event["kind"] == "damage"]
        self.assertTrue(damage)
        for event in damage:
            tick = event["tick"]
            before = units(scenario["snapshots"][tick - 1])[event["unit_id"]]
            after = units(scenario["snapshots"][tick])[event["unit_id"]]
            self.assertGreater(event["amount"], 0)
            self.assertEqual(before["hp"] - event["amount"], event["hp"], event)
            self.assertEqual(after["hp"], event["hp"], event)

    def test_every_kill_and_removal_reaches_zero_and_leaves_the_board(self):
        scenario = synthetic_match()
        stream = event_stream(scenario)
        killed = [event for event in stream if event["kind"] == "killed"]
        removed = [event for event in stream if event["kind"] == "removed"]
        self.assertTrue(killed)
        self.assertEqual(Counter(e["unit_id"] for e in killed),
                         Counter(e["unit_id"] for e in removed))
        for event in killed:
            tick = event["tick"]
            unit_id = event["unit_id"]
            before = scenario["snapshots"][tick - 1]
            after = scenario["snapshots"][tick]
            if unit_id in scenario["tower_ids"]:
                team, side = scenario["tower_ids"][unit_id]
                self.assertGreater(tower_hp(before, team, side), 0)
                self.assertIsNone(tower_hp(after, team, side))
                self.assertIsNone(event["card_id"])
                # The tower body's death is mirrored by exactly one tower event.
                tower_events = [
                    e for e in stream
                    if e["kind"] == "tower_destroyed" and e["tick"] == tick
                    and (e["team"], e["side"]) == (team, side)]
                self.assertEqual(len(tower_events), 1)
            else:
                row = units(before).get(unit_id)
                self.assertIsNotNone(row)
                self.assertGreater(row["hp"], 0)
                self.assertNotIn(unit_id, units(after),
                                 "a killed id must be gone at its tick")
                self.assertEqual(event["card_id"], row["card_id"])
                # There is no final `damage` record for a body removed in the
                # same step, unlike a tower's tower_damage{hp: 0}.  If one is
                # ever emitted, it must agree that the HP reached zero.
                for same_tick_damage in [
                        e for e in stream
                        if e["kind"] == "damage" and e["tick"] == tick
                        and e["unit_id"] == unit_id]:
                    self.assertEqual(same_tick_damage["hp"], 0)
        for event in removed:
            tick = event["tick"]
            unit_id = event["unit_id"]
            before = scenario["snapshots"][tick - 1]
            after = scenario["snapshots"][tick]
            if unit_id in scenario["tower_ids"]:
                team, side = scenario["tower_ids"][unit_id]
                self.assertIsNotNone(tower_hp(before, team, side))
                self.assertIsNone(tower_hp(after, team, side))
            else:
                self.assertIn(unit_id, units(before))
                self.assertNotIn(unit_id, units(after))

    def test_a_tower_event_removes_the_tower_and_moves_crowns_once(self):
        scenario = synthetic_match()
        stream = event_stream(scenario)
        destroyed = [event for event in stream
                     if event["kind"] == "tower_destroyed"]
        self.assertEqual([(e["team"], e["side"]) for e in destroyed],
                         [(1, "right"), (1, "left"), (1, "king")])
        # One destruction record per tower side, ever.
        self.assertEqual(Counter((e["team"], e["side"]) for e in destroyed),
                         Counter({(1, "right"): 1, (1, "left"): 1,
                                  (1, "king"): 1}))

        crown_state = dict(scenario["snapshots"][0]["crowns"])
        destruction_ticks = {event["tick"] for event in destroyed}
        for tick in range(1, scenario["final_tick"] + 1):
            before = scenario["snapshots"][tick - 1]
            after = scenario["snapshots"][tick]
            if tick not in destruction_ticks:
                # Crowns only move on a destruction tick (this 46-tick match
                # never reaches the overtime drain).
                self.assertEqual(after["crowns"], before["crowns"], tick)
                continue
            # A destruction tick carries one tower_damage{hp: 0} per tower.
            for event in [e for e in destroyed if e["tick"] == tick]:
                team, side = event["team"], event["side"]
                self.assertIsNotNone(tower_hp(before, team, side))
                self.assertIsNone(tower_hp(after, team, side))
                final_damage = [
                    e for e in stream
                    if e["kind"] == "tower_damage" and e["tick"] == tick
                    and (e["team"], e["side"]) == (team, side)]
                self.assertEqual(len(final_damage), 1)
                self.assertEqual(final_damage[0]["hp"], 0)
                self.assertEqual(final_damage[0]["amount"],
                                 tower_hp(before, team, side))
                winner = 1 - team
                if side == "king":
                    # The engine makes a felled King three crowns, however many
                    # princesses stand (battle.Battle.on_death).
                    crown_state[winner] = 3
                else:
                    crown_state[winner] = min(2, crown_state[winner] + 1)
            self.assertEqual(after["crowns"], crown_state, tick)

        self.assertEqual(crown_state, {0: 3, 1: 0})
        self.assertEqual(scenario["snapshots"][scenario["final_tick"]]["crowns"],
                         {0: 3, 1: 0})

    def test_match_end_matches_game_over_and_winner(self):
        scenario = synthetic_match()
        stream = event_stream(scenario)
        ends = [event for event in stream if event["kind"] == "match_end"]
        self.assertEqual(len(ends), 1)
        event = ends[0]
        self.assertEqual((event["tick"], event["team"], event["side"]),
                         (46, 0, None))
        self.assertIs(event, stream[-1])
        before = scenario["snapshots"][event["tick"] - 1]
        after = scenario["snapshots"][event["tick"]]
        self.assertFalse(before["game_over"])
        self.assertTrue(after["game_over"])
        self.assertEqual(after["winner"], event["team"])
        self.assertEqual(scenario["final_tick"], event["tick"])


# ---------------------------------------------------------------------------
# no duplicates; draining is destructive
# ---------------------------------------------------------------------------

class NoDuplicateEventTest(unittest.TestCase):
    @staticmethod
    def _signature(event):
        kind = event["kind"]
        if kind in ("killed", "removed"):
            return (kind, event["unit_id"])
        if kind == "tower_destroyed":
            return (kind, event["team"], event["side"])
        if kind == "match_end":
            return (kind,)
        if kind == "tower_damage":
            return (kind, event["tick"], event["team"], event["side"])
        if kind == "damage":
            return (kind, event["tick"], event["unit_id"])
        if kind == "inject":
            return (kind, event["tick"], event["team"], event["card"],
                    tuple(event["tile"]))
        raise AssertionError("unhandled kind %r" % (kind,))

    def test_no_record_is_emitted_twice(self):
        scenario = synthetic_match()
        stream = event_stream(scenario)
        signatures = [self._signature(event) for event in stream]
        duplicates = [key for key, count in Counter(signatures).items()
                      if count > 1]
        self.assertEqual(duplicates, [])
        ticks = [event["tick"] for event in stream]
        self.assertEqual(ticks, sorted(ticks))

    def test_draining_returns_the_stream_and_clears_the_bus(self):
        scenario = synthetic_match()
        bridge = scenario["bridge"]
        self.assertEqual(bridge.drain_events(), [])
        self.assertEqual(bridge.drain_events(), [])
        # The scenario already consumed each tick; every recorded tick drained
        # exactly one list, and the union is the table above.
        self.assertEqual(sum(len(events) for events in
                             scenario["events"].values()), 21)


# ---------------------------------------------------------------------------
# the bus folds back to every observed frame
# ---------------------------------------------------------------------------

def fold_bus_events(scenario):
    """Apply the delta bus to the tick-0 observation, checking every tick.

    The fold starts from an absolute frame because the bus has no `spawned`
    record: the initial bodies are in `snapshots[0]`, and the caller's `inject`
    return values (the sidecar) supply the id and starting HP of later bodies.
    Every other transition is event-driven.
    """
    base = scenario["snapshots"][0]
    model = {
        "tick": 0,
        "units": {unit["unit_id"]: unit["hp"] for unit in base["units"]},
        "towers": {key: (row["hp"] if row else None)
                   for key, row in base["towers"].items()},
        "crowns": dict(base["crowns"]),
        "game_over": base["game_over"],
        "winner": base["winner"],
    }

    injections = iter(scenario["injections"])
    for event in scenario["events"][0]:
        if event["kind"] == "inject":
            record = next(injections)
            if record["id"] not in model["units"]:
                raise AssertionError("tick-0 injection missing from baseline")

    for tick in range(1, scenario["final_tick"] + 1):
        for event in scenario["events"].get(tick, []):
            kind = event["kind"]
            if kind == "inject":
                record = next(injections)
                if record["id"] not in units(scenario["snapshots"][tick]):
                    raise AssertionError("injected id not on the tick-%d board"
                                         % tick)
                model["units"][record["id"]] = record["hp"]
            elif kind == "damage":
                unit_id = event["unit_id"]
                expected = model["units"][unit_id] - event["amount"]
                if expected != event["hp"]:
                    raise AssertionError("damage ledger disagrees: %r" % (event,))
                model["units"][unit_id] = event["hp"]
            elif kind == "killed":
                unit_id = event["unit_id"]
                if unit_id in scenario["tower_ids"]:
                    team, side = scenario["tower_ids"][unit_id]
                    key = "%d:%s" % (team, side)
                    if model["towers"][key] is None:
                        raise AssertionError("tower killed twice: %r" % (event,))
                else:
                    if model["units"][unit_id] <= 0:
                        raise AssertionError("unit killed twice: %r" % (event,))
                    model["units"][unit_id] = 0
            elif kind == "removed":
                unit_id = event["unit_id"]
                if unit_id not in scenario["tower_ids"]:
                    if unit_id not in model["units"]:
                        raise AssertionError("removal of an unknown unit")
                    del model["units"][unit_id]
            elif kind == "tower_damage":
                key = "%d:%s" % (event["team"], event["side"])
                if model["towers"][key] - event["amount"] != event["hp"]:
                    raise AssertionError("tower damage disagrees: %r" % (event,))
                model["towers"][key] = event["hp"]
            elif kind == "tower_destroyed":
                key = "%d:%s" % (event["team"], event["side"])
                if model["towers"][key] is None:
                    raise AssertionError("tower destroyed twice: %r" % (event,))
                # tower_damage{hp: 0} arrives first and leaves the entry at 0;
                # this record is the removal, so only a second *destroyed* (or
                # an already-removed tower) is the duplicate.
                model["towers"][key] = None
                winner = 1 - event["team"]
                if event["side"] == "king":
                    model["crowns"][winner] = 3
                else:
                    model["crowns"][winner] = min(2, model["crowns"][winner] + 1)
            elif kind == "match_end":
                if model["game_over"]:
                    raise AssertionError("match_end emitted twice")
                model["game_over"] = True
                model["winner"] = event["team"]
            else:
                raise AssertionError("unhandled kind %r" % (kind,))

        model["tick"] = tick
        snapshot = scenario["snapshots"][tick]
        folded_units = {unit_id: hp for unit_id, hp in model["units"].items()
                        if hp > 0}
        board_units = {unit_id: unit["hp"]
                       for unit_id, unit in units(snapshot).items()}
        if folded_units != board_units:
            raise AssertionError("tick %d units: %r != %r"
                                 % (tick, folded_units, board_units))
        folded_towers = dict(model["towers"])
        board_towers = {
            key: (row["hp"] if row else None)
            for key, row in snapshot["towers"].items()}
        if folded_towers != board_towers:
            raise AssertionError("tick %d towers: %r != %r"
                                 % (tick, folded_towers, board_towers))
        for key in ("crowns", "game_over", "winner"):
            if model[key] != snapshot[key]:
                raise AssertionError("tick %d %s: %r != %r"
                                     % (tick, key, model[key], snapshot[key]))
    return model


class BusFoldTest(unittest.TestCase):
    def test_the_bus_folds_back_to_every_frame(self):
        scenario = synthetic_match()
        model = fold_bus_events(scenario)
        self.assertEqual(model["tick"], scenario["final_tick"])
        self.assertEqual(model["crowns"], {0: 3, 1: 0})
        self.assertTrue(model["game_over"])
        self.assertEqual(model["winner"], 0)
        # Folding the same stream twice consumes it identically.
        self.assertEqual(fold_bus_events(scenario), model)

    def test_replaying_the_same_actions_reproduces_the_stream(self):
        first = run_synthetic_match()
        second = run_synthetic_match()
        self.assertEqual(first["events"], second["events"])
        self.assertEqual(first["snapshots"], second["snapshots"])
        self.assertEqual([record["id"] for record in first["injections"]],
                         [record["id"] for record in second["injections"]])
        self.assertEqual(fold_bus_events(first), fold_bus_events(second))

    def test_the_output_bus_is_not_a_foldable_input_log(self):
        # Only tower_destroyed/match_end overlap between the output bus and the
        # §1.1 input namespace; the rest are output-only.
        for kind in ("inject", "damage", "killed", "removed", "tower_damage"):
            with self.assertRaises(ValueError) as raised:
                B.replay_from_seed([{"tick": 0, "kind": kind}])
            self.assertIn("unsupported event kind", str(raised.exception))
        self.assertFalse({"killed", "removed", "damage", "tower_damage",
                          "inject"} & FOLD_INPUT_KINDS)
        print("\nGAP: replay_from_seed cannot consume the output bus; it accepts "
              "only the §1.1 input kinds %s." % sorted(FOLD_INPUT_KINDS))


if __name__ == "__main__":
    unittest.main(verbosity=2)
