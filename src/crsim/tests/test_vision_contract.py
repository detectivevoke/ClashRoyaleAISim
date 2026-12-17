# The vision <-> crsim contract, seen from the simulator side.
#
# docs/CONTRACT.md is the table; the development notes §1.1 and
# docs/BRIDGE_API.md §6.2 are the sources.  The vision-side mirror of this file
# is vision/tests/test_sim_contract.py.
#
# What is pinned here:
#   * every line spelling BRIDGE_API §6.2 accepts folds, using the exact wire
#     lines the vision JSONL writes (§17.3 sample, in crsim game units);
#   * every kind/line type outside that table is refused with a ValueError that
#     names it, and the caller's log is left untouched;
#   * extra wire fields (conf, source, reason, why, ...) are ignored, as the
#     §17.3 sample's "reason" key requires;
#   * the refusals both sides share (team, tick, tile shape, arena bounds);
#   * determinism of a log that uses every kind.
#
# Where docs and code disagree the test follows the docs and is marked
# @unittest.expectedFailure with the disagreement named in its docstring.
#
# vision/harness/events.py (stdlib only, no crsim import) is loaded by path when
# the vision tree is present, so "accepts exactly the vision schema" is checked
# against the vision validator itself; those tests skip without it.

import copy
import hashlib
import importlib.util
import json
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
_REPO = os.path.dirname(_SRC)
sys.path.insert(0, _SRC)

from crsim import bridge as B  # noqa: E402


def _load_vision_events():
    path = os.path.join(_REPO, "vision", "harness", "events.py")
    if not os.path.exists(path):
        return None
    spec = importlib.util.spec_from_file_location("_vision_events_contract", path)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves string annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


VISION = _load_vision_events()


def digest(bridge):
    return hashlib.sha256(json.dumps(bridge.snapshot(), sort_keys=True)
                          .encode("utf-8")).hexdigest()


def fold(lines, **kwargs):
    return B.replay_from_seed(lines, **kwargs)


# The vision §17.3 lines, with the tile already in crsim game units (the x1000
# CrsimBridge applies; docs/CONTRACT.md D8).
PLAY = {"t": "play", "tick": 10, "team": 0, "card": "knight", "tile": [4000.0, 8000.0],
        "conf": 0.81, "source": "vision"}
SPELL = {"t": "spell", "tick": 12, "team": 1, "card": "zap", "tile": [4000.0, 9000.0],
         "conf": 0.44, "source": "inferred", "reason": "tower_hp_drop"}
TOWER = {"t": "match", "tick": 20, "kind": "tower_destroyed", "team": 1, "side": "left"}
OVERTIME = {"t": "match", "tick": 21, "kind": "overtime", "team": 0, "side": None}
MATCH_END = {"t": "match", "tick": 22, "kind": "match_end", "team": 0, "side": None}
REPAIR = {"t": "repair", "tick": 10, "edit": "re-label", "from": "knight",
          "to": "musketeer", "why": "elixir_negative", "accepted": True}
DESYNC = {"t": "desync", "tick": 23, "predicted": 1, "observed": 1, "unmatched": 0}
# §1.1 lines the vision JSONL has no type for yet (D4).
HERO_PLAY = {"tick": 5, "team": 0, "card": "mega-minion", "tile": (9000, 12000)}
ABILITY = {"tick": 30, "kind": "ability", "team": 0, "card": "mega-minion", "slot": 0}
HAND = {"tick": 3, "kind": "hand_change", "team": 0,
        "cards": ["hog-rider", "musketeer", "skeletons", "ice-spirit"]}
# A live screen-read tower HP correction (crsim.rl.live's reconciler).
TOWER_HP = {"t": "tower_hp", "tick": 15, "kind": "tower_hp", "team": 0,
            "side": "right", "fraction": 0.5}
# The bare §1.1 PlayEvent: no t, no kind, card_id + confidence spellings.
BARE_PLAY = {"tick": 10, "team": 0, "card_id": 26000000, "tile": (4000.0, 8000.0),
             "confidence": 0.9, "source": "human"}

EVERY_ACCEPTED_LINE = [PLAY, SPELL, TOWER, OVERTIME, MATCH_END, REPAIR, DESYNC,
                       HERO_PLAY, ABILITY, HAND, TOWER_HP, BARE_PLAY,
                       dict(PLAY, t=None, kind="play", tick=11),
                       dict(SPELL, t=None, kind="spell", tick=13)]


class AcceptedLinesTest(unittest.TestCase):
    """BRIDGE_API §6.2's accepted-line table, line by line."""

    def test_each_accepted_spelling_folds_alone(self):
        alone = {
            "play": [PLAY], "spell": [SPELL], "tower": [TOWER],
            "overtime": [OVERTIME], "match_end": [MATCH_END],
            "repair": [dict(PLAY, tick=5), REPAIR], "desync": [DESYNC],
            "ability": [HERO_PLAY, ABILITY], "hand_change": [HAND],
            "tower_hp": [TOWER_HP],
            "no_t_tower_hp": [{k: v for k, v in TOWER_HP.items() if k != "t"}],
            "bare_play": [BARE_PLAY],
            "kind_play": [dict(PLAY, kind="play")],
            "kind_spell": [dict(SPELL, kind="spell")],
            "no_t_play": [{k: v for k, v in PLAY.items() if k != "t"}],
        }
        for name, lines in alone.items():
            with self.subTest(line=name):
                fold(copy.deepcopy(lines))

    def test_the_whole_vision_log_folds_with_every_documented_effect(self):
        log = copy.deepcopy(EVERY_ACCEPTED_LINE)
        before = copy.deepcopy(log)
        bridge = fold(log)
        snap = bridge.snapshot()
        self.assertEqual(log, before, "the fold must never edit the caller's log")
        self.assertEqual(snap["tick"], 30)          # the ability line is last
        cards = sorted(u["card"] for u in snap["units"])
        # PLAY relabelled by REPAIR; BARE_PLAY is the same card one tile away and
        # tick 11's kind=play line re-injects it (§2.1 dedupe within one tile).
        self.assertIn("Musketeer", cards)
        self.assertIn("MegaMinion", cards)
        self.assertIsNone(snap["towers"]["1:left"])
        self.assertEqual(snap["crowns"][0], 1)
        self.assertAlmostEqual(snap["towers"]["0:right"]["fraction"], 0.5, places=3)
        # An overtime line moves only the section; the rate stays at the
        # timeline's (2x until 240 s, crforge and the real game): phase 1 here.
        self.assertEqual(snap["phase"], 1)
        self.assertEqual(snap["hands"][0], ["HogRider", "Musketeer", "Skeleton",
                                            "IceSpirits"])
        self.assertEqual(set(snap), set(B.SNAPSHOT_KEYS))

    def test_folding_the_full_log_twice_is_bit_identical(self):
        self.assertEqual(digest(fold(copy.deepcopy(EVERY_ACCEPTED_LINE))),
                         digest(fold(copy.deepcopy(EVERY_ACCEPTED_LINE))))
        reversed_log = list(reversed(copy.deepcopy(EVERY_ACCEPTED_LINE)))
        self.assertEqual(digest(fold(copy.deepcopy(EVERY_ACCEPTED_LINE))),
                         digest(fold(reversed_log)))

    def test_extra_wire_fields_are_ignored(self):
        """§17.3 writes ``reason`` on a spell line; unknown fields must not change
        the fold or refuse it."""
        plain = [{k: v for k, v in PLAY.items() if k not in ("conf", "source")},
                 {k: v for k, v in SPELL.items()
                  if k not in ("conf", "source", "reason")}]
        noisy = [dict(PLAY, why="x", track_id=7, extra={"a": 1}),
                 dict(SPELL, reason="tower_hp_drop", note="late")]
        self.assertEqual(digest(fold(plain)), digest(fold(noisy)))


class RefusedLinesTest(unittest.TestCase):
    """Anything outside the table is a ValueError naming it; log untouched."""

    BAD_KINDS = ["repair", "desync", "snapshot", "damage", "killed", "removed",
                 "tower_damage", "inject", "match", "Overtime", "ability_used"]
    BAD_TYPES = ["snapshot", "match", "PLAY", "event"]

    def assert_refused(self, lines, needle=None):
        before = copy.deepcopy(lines)
        with self.assertRaises(ValueError) as caught:
            fold(lines)
        self.assertEqual(lines, before)
        if needle is not None:
            self.assertIn(repr(needle), str(caught.exception))

    def test_unknown_kinds_are_refused_by_name(self):
        for kind in self.BAD_KINDS:
            with self.subTest(kind=kind):
                self.assert_refused([dict(PLAY), {"tick": 30, "kind": kind,
                                                  "team": 0}], kind)

    def test_unknown_line_types_are_refused_by_name(self):
        for line_type in self.BAD_TYPES:
            with self.subTest(t=line_type):
                self.assert_refused([dict(PLAY), {"t": line_type, "tick": 30}],
                                    line_type)

    def test_the_output_bus_cannot_be_fed_back(self):
        bridge = fold([dict(PLAY), dict(DESYNC)])
        records = bridge.drain_events()
        self.assertTrue(records)
        for record in records:
            with self.subTest(kind=record["kind"]):
                self.assert_refused([dict(record)])

    def test_shared_payload_refusals(self):
        cases = {
            "team 2": dict(PLAY, team=2),
            "team True": dict(PLAY, team=True),
            "no team": {k: v for k, v in PLAY.items() if k != "team"},
            "tick -1": dict(PLAY, tick=-1),
            "tick 1.5": dict(PLAY, tick=1.5),
            "tick '3'": dict(PLAY, tick="3"),
            "no tick": {k: v for k, v in PLAY.items() if k != "tick"},
            "tile triple": dict(PLAY, tile=[1.0, 2.0, 3.0]),
            "no tile": {k: v for k, v in PLAY.items() if k != "tile"},
            "no card": {k: v for k, v in PLAY.items() if k != "card"},
            "x out of arena": dict(PLAY, tile=[B.ARENA_WIDTH, 8000.0]),
            "nan tile": dict(PLAY, tile=[float("nan"), 8000.0]),
            "order float": dict(PLAY, order=0.5),
            "tower bad side": dict(TOWER, side="middle"),
            "tower no side": dict(TOWER, side=None),
            "overtime team 3": dict(OVERTIME, team=3),
            "repair kind spelling": {k: v for k, v in dict(REPAIR, kind="repair").items()
                                     if k != "t"},
            "repair edit drop": dict(REPAIR, edit="drop"),
            "desync negative": dict(DESYNC, observed=-1),
            "ability no hero": dict(ABILITY, card="hog-rider"),
            "ability slot -1": dict(ABILITY, slot=-1),
            "hand three cards": dict(HAND, cards=HAND["cards"][:3]),
            "hand off deck": dict(HAND, cards=["wizard"] + HAND["cards"][1:]),
            "tower_hp fraction 0": dict(TOWER_HP, fraction=0),
            "tower_hp fraction 1.5": dict(TOWER_HP, fraction=1.5),
            "tower_hp fraction True": dict(TOWER_HP, fraction=True),
            "tower_hp fraction nan": dict(TOWER_HP, fraction=float("nan")),
            "tower_hp no fraction": {k: v for k, v in TOWER_HP.items()
                                     if k != "fraction"},
            "tower_hp bad side": dict(TOWER_HP, side="middle"),
            "tower_hp team 2": dict(TOWER_HP, team=2),
        }
        for name, line in cases.items():
            with self.subTest(case=name):
                self.assert_refused([dict(PLAY, tick=1), line] if "tick" not in name
                                    else [line])

    def test_an_unknown_card_is_a_key_error_naming_it(self):
        """BRIDGE_API: an unknown spelling raises KeyError naming the card."""
        with self.assertRaises(KeyError) as caught:
            fold([dict(PLAY, card="not-a-card")])
        self.assertIn("not-a-card", str(caught.exception))

    def test_the_arena_bounds_are_game_units_and_exclusive(self):
        corner = fold([dict(PLAY, tile=[B.ARENA_WIDTH - 1, B.ARENA_HEIGHT - 1])])
        [unit] = corner.snapshot()["units"]
        self.assertEqual((unit["x"], unit["y"]), (17999, 31999))
        # A vision 18 x 32 tile is *accepted* as game units (D8): it lands at
        # the corner, it is not refused.
        tiny = fold([dict(PLAY, tile=[4.0, 8.0])])
        [unit] = tiny.snapshot()["units"]
        self.assertEqual((unit["x"], unit["y"]), (4, 8))


class TowerHpLineTest(unittest.TestCase):
    """`tower_hp`: `Bridge.set_tower_hp` at its tick, ordered like every line."""

    @staticmethod
    def fraction(bridge, key="0:right"):
        row = bridge.snapshot()["towers"][key]
        return None if row is None else row["fraction"]

    def test_the_write_lands_at_its_tick_and_not_before(self):
        self.assertEqual(self.fraction(fold([dict(TOWER_HP)], stop_tick=14)), 1.0)
        bridge = fold([dict(TOWER_HP)], stop_tick=15)
        self.assertAlmostEqual(self.fraction(bridge), 0.5, places=3)
        tower = bridge._tower(0, "right")
        self.assertEqual(tower.hp.hit_points, round(0.5 * tower.hp.maximum))

    def test_same_tick_lines_follow_tick_order_line_order(self):
        later = dict(TOWER_HP, fraction=0.8)
        self.assertAlmostEqual(self.fraction(fold([dict(TOWER_HP), later])), 0.8, 3)
        self.assertAlmostEqual(self.fraction(fold([later, dict(TOWER_HP)])), 0.5, 3)
        # `order` beats the line position, as for every other kind.
        self.assertAlmostEqual(
            self.fraction(fold([dict(later, order=1), dict(TOWER_HP)])), 0.8, 3)
        # Written out of order, the log folds like the sorted one.
        early = dict(TOWER_HP, tick=5, fraction=0.9)
        self.assertEqual(digest(fold([dict(TOWER_HP), early])),
                         digest(fold([early, dict(TOWER_HP)])))

    def test_a_fallen_tower_stays_down(self):
        down = {"t": "match", "tick": 10, "kind": "tower_destroyed", "team": 0,
                "side": "right"}
        bridge = fold([down, dict(TOWER_HP)])
        self.assertIsNone(self.fraction(bridge))
        self.assertEqual(bridge.snapshot()["crowns"][1], 1)

    def test_the_log_is_untouched_and_two_folds_agree(self):
        log = [dict(PLAY), dict(TOWER_HP)]
        before = copy.deepcopy(log)
        self.assertEqual(digest(fold(log)), digest(fold(copy.deepcopy(log))))
        self.assertEqual(log, before)

    def test_the_wire_line_round_trips_through_the_vision_schema(self):
        if VISION is None:
            self.skipTest("vision tree absent")
        typed = VISION.from_wire(dict(TOWER_HP))
        self.assertIsInstance(typed, VISION.TowerHpEvent)
        wire = json.loads(VISION.dumps(typed))
        self.assertEqual(wire, TOWER_HP)
        self.assertEqual(VISION.validate(wire), [])
        self.assertEqual(digest(fold([wire])), digest(fold([dict(TOWER_HP)])))


class SourceConfidenceTest(unittest.TestCase):

    def test_a_play_outside_the_section_1_1_source_and_confidence_is_refused(self):
        """DISAGREEMENT D10 (docs vs code; sim should change).

        §1.1 enumerates ``source: "vision" | "human" | "inferred"`` and
        ``confidence`` is a probability; vision/harness/events.validate refuses
        anything else.  BRIDGE_API says every payload is validated before a
        tick is folded, but the fold never reads ``source``/``conf``, so
        ``source="camera"`` and ``conf=7`` fold silently.
        """
        for bad in (dict(PLAY, source="camera"), dict(PLAY, conf=7.0),
                    dict(BARE_PLAY, confidence=-1.0)):
            with self.assertRaises(ValueError):
                fold([bad])


@unittest.skipIf(VISION is None, "vision/harness/events.py is not in this tree")
class VisionValidatorAgreementTest(unittest.TestCase):
    """"Accepts exactly the vision schema": the bridge and events.validate must
    say yes/no to the same lines.  Lines are written in game units for the
    bridge and in 18 x 32 tiles for the validator (the D8 boundary)."""

    @staticmethod
    def as_vision(line):
        line = dict(line)
        tile = line.get("tile")
        if isinstance(tile, (list, tuple)) and len(tile) == 2:
            line["tile"] = [tile[0] / 1000.0, tile[1] / 1000.0]
        return line

    def corpus(self):
        return {
            "play": [PLAY], "spell": [SPELL], "tower": [TOWER],
            "overtime": [OVERTIME], "match_end": [MATCH_END],
            "desync": [DESYNC], "repair": [dict(PLAY, tick=5), REPAIR],
            "ability": [HERO_PLAY, ABILITY], "hand_change": [HAND],
            "tower_hp": [TOWER_HP],
            "tower_hp fraction 0": [dict(TOWER_HP, fraction=0)],
            "tower_hp fraction 1.5": [dict(TOWER_HP, fraction=1.5)],
            "tower_hp no side": [dict(TOWER_HP, side=None)],
            "bare_play": [BARE_PLAY],
            "team 2": [dict(PLAY, team=2)],
            "tick -1": [dict(PLAY, tick=-1)],
            "kind repair": [{k: v for k, v in dict(REPAIR, kind="repair").items()
                             if k != "t"}],
            "t snapshot": [{"t": "snapshot", "tick": 1}],
            "tower no side": [dict(TOWER, side=None)],
            "repair edit drop": [dict(PLAY, tick=5), dict(REPAIR, edit="drop")],
            "source camera": [dict(PLAY, source="camera")],
            "conf 7": [dict(PLAY, conf=7.0)],
        }

    def test_the_section_17_3_sample_validates_on_the_vision_side(self):
        for line in (PLAY, SPELL, TOWER, REPAIR, DESYNC):
            self.assertEqual(VISION.validate(self.as_vision(line)), [], line)

    def test_bridge_and_vision_validator_accept_the_same_lines(self):
        """DISAGREEMENTS D4/D6/D7/D10/D11 in one place (see docs/CONTRACT.md).

        Mismatches measured on 60a2e50: ability, hand_change (D4) and the bare
        §1.1 PlayEvent with no ``t`` (D11) -- vision refuses, bridge folds;
        tower_destroyed without a side (D6) and repair edit=drop (D7) -- vision
        accepts, bridge refuses; source="camera" and conf=7 (D10) -- vision
        refuses, bridge folds.
        """
        mismatches = []
        for name, lines in self.corpus().items():
            vision_ok = all(VISION.validate(self.as_vision(l)) == [] for l in lines)
            try:
                fold(copy.deepcopy(lines))
                bridge_ok = True
            except (ValueError, KeyError):
                bridge_ok = False
            if vision_ok != bridge_ok:
                mismatches.append("%s: vision=%s bridge=%s"
                                  % (name, vision_ok, bridge_ok))
        self.assertEqual(mismatches, [])

    def test_the_lines_both_sides_refuse(self):
        for name in ("team 2", "tick -1", "kind repair"):
            lines = self.corpus()[name]
            self.assertTrue(any(VISION.validate(self.as_vision(l)) for l in lines), name)
            with self.assertRaises(ValueError):
                fold(copy.deepcopy(lines))


if __name__ == "__main__":
    unittest.main(verbosity=2)
