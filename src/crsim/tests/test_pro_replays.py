"""Pro replay parsing (crsim.rl.pro_replays) on rows in the IL_Replay_1115 format."""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from crsim.rl import pro_replays as P  # noqa: E402

HOG = ["hog-rider", "musketeer", "knight", "cannon", "ice-spirit", "skeletons",
       "fireball", "the-log"]
OPP = ["goblin-drill", "furnace", "dart-goblin", "skeleton-barrel", "wall-breakers-ev1",
       "mini-pekka-hero", "the-log", "fireball"]


def _replay(result="victory"):
    deck = lambda keys: [{"card_key": k, "level": 16} for k in keys]  # noqa: E731
    payload = {"battle": {"team": {"players": [{"deck": deck(HOG)}]},
                          "opponent": {"players": [{"deck": deck(OPP)}]}}}
    return {"replay_tag": "t1", "payload_json": json.dumps(payload), "result": result,
            "team_crowns": 3, "opponent_crowns": 0, "ranked_league": "Ultimate Champion"}


def _act(i, tick, side, key, x, y, kind="play_card"):
    return {"replay_tag": "t1", "source_index": i, "replay_tick_20hz": tick, "side": side,
            "kind": kind, "card_key": key, "native_x": x, "native_y": y}


class ProReplayTest(unittest.TestCase):
    def test_forms_split(self):
        self.assertEqual(P.split_form("wall-breakers-ev1"), ("wall-breakers", "evo"))
        self.assertEqual(P.split_form("mini-pekka-hero"), ("mini-pekka", "hero"))
        self.assertEqual(P.split_form("the-log"), ("the-log", ""))
        for k in HOG + OPP:
            self.assertIsNotNone(P.resolve(k), k)

    def test_a_card_of_several_bodies_is_not_one_body(self):
        from crsim.battle import Battle
        for key, bodies in (("barbarians", 5), ("bats", 5), ("royal-recruits", 6),
                            ("skeleton-army", 15), ("minion-horde", 6), ("goblin-gang", 6),
                            ("wall-breakers-ev1", 2)):
            b = Battle(decks=((P.resolve(key),) * 8, ("Knight",) * 8))
            for _ in range(95):
                b.step()
            b.sides[0].elixir = 100000
            before = b.next_id
            self.assertTrue(b.play_card(0, P.resolve(key), 9000, 9000), key)
            for _ in range(25):
                b.step()
            new = [u for u in b.units if u.id >= before and u.kind == "troop"]
            self.assertEqual(len(new), bodies, key)

    def test_the_pro_decks_are_whole_cards(self):
        import os
        path = os.path.join(os.path.dirname(P.__file__), "data", "pro_decks.json")
        with open(path, encoding="utf8") as f:
            for deck in json.load(f)["decks"]:
                self.assertEqual(sorted(deck["cards"]),
                                 sorted(P.resolve(k) for k in deck["slug"].split(",")))

    def test_game_parses_in_order_with_sides(self):
        acts = [_act(1, 233, "opponent", "furnace", 8499, 26500),
                _act(0, 175, "team", "hog-rider", 3500, 14500),
                _act(2, 300, "team", None, None, None, kind="activate_ability")]
        g = P.parse_game(_replay(), acts)
        self.assertIsNotNone(g)
        self.assertEqual(g.winner, 0)
        self.assertEqual([(p.tick, p.side) for p in g.plays], [(175, 0), (233, 1)])
        self.assertEqual(g.plays[0].card, "HogRider")
        self.assertTrue(P.has_card(g, 0))
        self.assertFalse(P.has_card(g, 1))

    def test_a_card_outside_the_deck_rejects_the_game(self):
        acts = [_act(0, 175, "team", "goblin-drill", 3000, 23000)]
        self.assertIsNone(P.parse_game(_replay(), acts))

    def test_defeat_is_side_one(self):
        self.assertEqual(P.parse_game(_replay("defeat"), []).winner, 1)


class RedriveTest(unittest.TestCase):
    def test_plays_land_and_every_step_is_recorded(self):
        import tempfile
        from crsim.rl import az as _az
        opp = ["giant", "musketeer", "knight", "cannon", "ice-spirit", "skeletons",
               "fireball", "the-log"]
        deck = lambda keys: [{"card_key": k, "level": 16} for k in keys]  # noqa: E731
        payload = {"battle": {"team": {"players": [{"deck": deck(HOG)}]},
                              "opponent": {"players": [{"deck": deck(opp)}]}}}
        row = {"replay_tag": "t2", "payload_json": json.dumps(payload), "result": "defeat"}
        acts = [_act(0, 200, "team", "knight", 9000, 10000),
                _act(1, 260, "opponent", "giant", 9000, 24000),
                _act(2, 400, "team", "hog-rider", 3500, 14500),
                _act(3, 420, "opponent", "skeletons", 3500, 25000),
                _act(4, 600, "team", "the-log", 3500, 12000)]
        for a in acts:
            a["replay_tag"] = "t2"
        g = P.parse_game(row, acts)
        self.assertIsNotNone(g)
        with tempfile.TemporaryDirectory() as d:
            w = _az.ShardWriter(d, "t", flush_every=10 ** 9)
            out = P.redrive(g, 0, writer=w)
            rows = w.rows
        self.assertEqual(out["me"]["played"], 3)
        self.assertEqual(out["opp"]["played"], 2)
        self.assertEqual(len(rows), out["me"]["steps"])
        played = [r for r in rows if int(r[3][0]) != 0]
        self.assertEqual(len(played), 3)
        self.assertTrue(all(r[5] == -1.0 for r in rows))   # the recorded defeat


if __name__ == "__main__":
    unittest.main()
