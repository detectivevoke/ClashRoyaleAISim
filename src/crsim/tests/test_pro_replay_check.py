# tools/pro_replay_check.py on a made-up recorded game: the row's conversion into the
# engine's frame, the replay and the scoring. No dataset needed.

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import pro_replay_check as P  # noqa: E402

DECK = ("knight-hero", "hog-rider", "musketeer-ev1", "cannon", "skeletons", "ice-spirit",
        "fireball", "the-log")


def event(tick, side, key, x, y, flip=0):
    e = {"replay_tick_20hz": tick, "side": side, "source_fields": {"data_i": flip},
         "kind": "play_card" if key else "ability"}
    if key:
        e["card_key"] = key
        e["coordinates"] = {"native_world_units": {"x": x, "y": y}}
    return e


def player(princess):
    return {"deck": [{"card_key": k, "level": 16} for k in DECK],
            "tower_card": {"card_key": "tower-princess", "level": 16},
            "source_final_tower_hp": {"king": 7728, "princess0": princess[0],
                                      "princess1": princess[1]}}


def recorded(events, team=(4858, 4858), opponent=(4858, 4858), crowns=(0, 0), end=1200):
    row = {"replay_tag": "made-up", "battle_type": "pathOfLegend"}
    payload = {"events": events,
               "battle": {"team": {"crowns": crowns[0], "players": [player(team)]},
                          "opponent": {"crowns": crowns[1], "players": [player(opponent)]}},
               "replay": {"duration": {"timeline_seconds": (end + P.END_MARKER) / 20}}}
    game, reason = P.convert(row, payload)
    assert reason is None, reason
    return game


class ConvertTest(unittest.TestCase):
    def test_a_flipped_game_is_rotated(self):
        game = recorded([event(100, "team", "hog-rider", 3500, 20500, flip=1)], crowns=(1, 0))
        self.assertEqual(game["events"], [[100, 1, "hog-rider", 14500, 11500]])
        self.assertEqual(game["winner"], 1)
        self.assertEqual(game["end"], 1200)

    def test_a_multi_body_card_keeps_its_own_name(self):
        self.assertEqual(P.deck_name("skeletons"), "Skeletons")
        self.assertEqual(P.deck_name("bats"), "Bats")


class ReplayTest(unittest.TestCase):
    def test_a_lone_hog_rider(self):
        game = recorded([event(200, "team", "hog-rider", 14500, 14500)])
        result = P.Driver(game).run().result()
        self.assertEqual(result["clues"], [])
        self.assertEqual(result["hp"][0], [7728, 4858, 4858])
        self.assertEqual(result["hp"][1][:2], [7728, 4858])
        self.assertLess(result["hp"][1][2], 4858)
        again = P.Driver(game).run().result()
        self.assertEqual(again["hp"], result["hp"])

    def test_impossible_inputs_are_recorded_and_let_through(self):
        game = recorded([event(120, "team", "hog-rider", 3500, 14500),
                         event(121, "team", "musketeer", 3500, 12500),
                         event(122, "team", "fireball", 3500, 25500),
                         event(125, "team", None, 0, 0)])
        driver = P.Driver(game).run()
        kinds = [clue[1] for clue in driver.result()["clues"]]
        self.assertIn("elixir", kinds)
        self.assertTrue(any(kind.startswith("ability") for kind in kinds))


class ScoreTest(unittest.TestCase):
    def test_the_recorded_result_scores_full(self):
        game = recorded([event(200, "team", "hog-rider", 14500, 14500)],
                        opponent=(4858, 3000), team=(1000, 0), crowns=(0, 1))
        result = {"winner": 1, "crowns": [0, 1],
                  "hp": [[7728, 0, 1000], [7728, 4858, 3000]]}
        scores = P.score(game, result)   # the fallen lane is not recorded: either one fits
        self.assertTrue(scores["winner"] and scores["crowns"] and scores["all5"])
        self.assertEqual(scores["hp"], 0)

    def test_a_pocket_play_names_the_fallen_lane(self):
        game = recorded([event(900, "opponent", "knight", 3500, 11500)],
                        team=(1000, 0), crowns=(0, 1))
        self.assertEqual(P.pocket_lanes(game), {(0, 1): 900})
        wrong = {"winner": 1, "crowns": [0, 1], "hp": [[7728, 1000, 0], [7728, 4858, 4858]]}
        self.assertGreater(P.score(game, wrong)["hp"], 0)


if __name__ == "__main__":
    unittest.main()
