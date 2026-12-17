"""The `body` log line: the vision fold's correction of one existing body.

`Bridge.correct_body` / `replay_from_seed` kind `body` (docs/CONTRACT.md). The
vision reconciler (vision/harness/reconcile.py) writes one when a tracked body
the fold has drifted from is still on screen, so the fold is corrected instead
of the body being re-logged as a new play.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from crsim import bridge as B  # noqa: E402

KNIGHT = {"tick": 5, "team": 0, "card": "knight", "tile": (9000, 8000)}


def knights(bridge, team=0):
    return [u for u in bridge.snapshot()["units"]
            if u["card"] == "Knight" and u["team"] == team]


def body(tick, tile, at=None, **extra):
    line = {"t": "body", "kind": "body", "tick": tick, "team": 0, "card": "Knight",
            "tile": tile}
    if at is not None:
        line["at"] = at
    line.update(extra)
    return line


class CorrectBodyTest(unittest.TestCase):

    def test_the_body_nearest_at_moves_to_the_tile_at_the_lines_tick(self):
        before = B.replay_from_seed([KNIGHT], stop_tick=60)
        [unit] = knights(before)
        log = [KNIGHT, body(60, (9500, 10000), at=(unit["x"], unit["y"]))]
        self.assertEqual(knights(B.replay_from_seed(log, stop_tick=59)), knights(
            B.replay_from_seed([KNIGHT], stop_tick=59)))
        [moved] = knights(B.replay_from_seed(log, stop_tick=60))
        self.assertEqual((moved["x"], moved["y"]), (9500, 10000))
        self.assertEqual(moved["unit_id"], unit["unit_id"])
        self.assertEqual(moved["hp"], unit["hp"])
        # It walks on from the new point: the fold no longer has the old one.
        [later] = knights(B.replay_from_seed(log, stop_tick=80))
        self.assertGreater(later["y"], 10000)

    def test_hp_is_written_as_a_fraction(self):
        [unit] = knights(B.replay_from_seed([KNIGHT], stop_tick=60))
        log = [KNIGHT, body(60, (9500, 10000), at=(unit["x"], unit["y"]), hp=0.5)]
        [moved] = knights(B.replay_from_seed(log, stop_tick=60))
        self.assertEqual(moved["hp"], round(0.5 * unit["max"]))

    def test_no_body_near_at_places_a_deployed_one(self):
        log = [KNIGHT, {"t": "body", "kind": "body", "tick": 60, "team": 1,
                        "card": "Skeleton", "tile": (9500, 20000)}]
        units = B.replay_from_seed(log, stop_tick=61).snapshot()["units"]
        [skeleton] = [u for u in units if u["card"] == "Skeleton"]
        self.assertEqual(skeleton["team"], 1)
        self.assertNotIn(skeleton["state"], ("deploying", B.S.DEPLOYING))
        # Two lines naming the same spot place one body, not two (inject's
        # one-tile dedupe), so a repeated correction cannot multiply it.
        twice = log + [dict(log[1], tick=61)]
        units = B.replay_from_seed(twice, stop_tick=62).snapshot()["units"]
        self.assertEqual(sum(u["card"] == "Skeleton" for u in units), 1)

    def test_a_ground_body_is_never_put_on_the_river(self):
        [unit] = knights(B.replay_from_seed([KNIGHT], stop_tick=60))
        log = [KNIGHT, body(60, (9500, 16000), at=(unit["x"], unit["y"]))]
        [kept] = knights(B.replay_from_seed(log, stop_tick=60))
        self.assertEqual((kept["x"], kept["y"]), (unit["x"], unit["y"]))

    def test_a_building_is_never_moved(self):
        cannon = {"tick": 5, "team": 0, "card": "cannon", "tile": (9000, 8000)}
        start = [u for u in B.replay_from_seed([cannon], stop_tick=60).snapshot()["units"]
                 if u["card"] == "Cannon"][0]
        log = [cannon, {"t": "body", "kind": "body", "tick": 60, "team": 0,
                        "card": "Cannon", "tile": (8000, 7000),
                        "at": (start["x"], start["y"])}]
        [after] = [u for u in B.replay_from_seed(log, stop_tick=60).snapshot()["units"]
                   if u["card"] == "Cannon"]
        self.assertEqual((after["x"], after["y"]), (start["x"], start["y"]))

    def test_refusals(self):
        cases = {
            "team 2": body(60, (9500, 10000), team=2),
            "spell": body(60, (9500, 10000), card="fireball"),
            "unknown card": body(60, (9500, 10000), card="skeleton"),
            "tile off arena": body(60, (19000, 10000)),
            "tile not a pair": body(60, (9500,)),
            "at not finite": body(60, (9500, 10000), at=(float("nan"), 1.0)),
            "hp 0": body(60, (9500, 10000), hp=0),
            "hp 1.5": body(60, (9500, 10000), hp=1.5),
            "hp True": body(60, (9500, 10000), hp=True),
        }
        for name, line in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    B.replay_from_seed([KNIGHT, line])

    def test_folding_twice_is_bit_identical(self):
        [unit] = knights(B.replay_from_seed([KNIGHT], stop_tick=60))
        log = [KNIGHT, body(60, (9500, 10000), at=(unit["x"], unit["y"]), hp=0.7),
               {"t": "body", "kind": "body", "tick": 70, "team": 1,
                "card": "Skeleton", "tile": (9500, 20000)}]
        self.assertEqual(B.replay_from_seed(log, stop_tick=200).snapshot(),
                         B.replay_from_seed(log, stop_tick=200).snapshot())


if __name__ == "__main__":
    unittest.main()
