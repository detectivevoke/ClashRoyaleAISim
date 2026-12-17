"""`plays_from_scenario`: every recorded command gets the side that played it.

bridge-tools G6.  Commands landing on one tick used to be paired with that
tick's new entities by list position.  An effect-only spell spawns no body, so
it took the next command's body (or another unit's spawn) and that body's side.
"""

import gzip
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.replay_commands import plays_from_scenario

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "replays")
GAMEDATA = os.path.join(os.path.dirname(os.path.dirname(HERE)), "crsim", "data", "legacy", "gamedata.json")

ARROWS, KNIGHT, FIREBALL = 28000001, 26000000, 28000000
NAMES = {ARROWS: "Arrows", KNIGHT: "Knight", FIREBALL: "Fireball"}


def command(tick, card, x, y):
    return {"c": {"t": tick - 1, "px": x, "py": y, "sel": {"os": card}}}


def frame(entities, hands=((0, 1, 2, 3), (0, 1, 2, 3))):
    return {"entities": entities,
            "sides": [{"hand": list(hands[0])}, {"hand": list(hands[1])}]}


def scenario(commands, deck0, deck1):
    return {"cmd": commands,
            "battle": {"deck0": {"sp": [{"d": d} for d in deck0]},
                       "deck1": {"sp": [{"d": d} for d in deck1]}}}


class SyntheticSameTickTest(unittest.TestCase):
    def test_an_effect_only_spell_does_not_take_the_next_commands_body(self):
        # Team 0 casts Arrows on its own half while team 1 places a Knight;
        # both decks hold both cards, and the hands do not say who played what.
        deck = [ARROWS, KNIGHT, FIREBALL, 26000001]
        frames = [frame([]),
                  frame([{"id": 10, "row": "Knight", "side": 1, "x": 3500, "y": 22000},
                         {"id": 11, "row": None, "side": 0, "x": 3500, "y": 9500}])]
        plays, _ = plays_from_scenario(
            frames,
            scenario([command(1, ARROWS, 3500, 9500), command(1, KNIGHT, 3500, 22000)],
                     deck, deck),
            NAMES)
        # Before G6: Arrows took the Knight's body (side 1) and the Knight fell
        # back to new[0], also side 1, so the cast was given to the wrong team.
        self.assertEqual(plays[1], [(0, "Arrows", 3500, 9500),
                                    (1, "Knight", 3500, 22000)])

    def test_the_deck_decides_a_card_only_one_side_holds(self):
        frames = [frame([]),
                  frame([{"id": 20, "row": "Knight", "side": 1, "x": 3500, "y": 22000}])]
        plays, _ = plays_from_scenario(
            frames,
            scenario([command(1, ARROWS, 3500, 25500)],
                     [ARROWS, 1, 2, 3], [KNIGHT, 4, 5, 6]),
            NAMES)
        # A spell cast on the enemy half, beside an unrelated new body.
        self.assertEqual(plays[1], [(0, "Arrows", 3500, 25500)])

    def test_the_hands_decide_a_mirror_card(self):
        deck = [ARROWS, KNIGHT, FIREBALL, 26000001]
        frames = [frame([]),
                  frame([], hands=((0, 1, 2, 3), (4, 1, 2, 3)))]
        plays, _ = plays_from_scenario(
            frames, scenario([command(1, ARROWS, 3500, 9500)], deck, deck), NAMES)
        self.assertEqual(plays[1], [(1, "Arrows", 3500, 9500)])

    def test_with_no_evidence_the_half_decides(self):
        deck = [ARROWS, KNIGHT, FIREBALL, 26000001]
        frames = [frame([]), frame([])]
        plays, _ = plays_from_scenario(
            frames, scenario([command(1, ARROWS, 3500, 9500),
                              command(1, FIREBALL, 3500, 25500)], deck, deck), NAMES)
        self.assertEqual(plays[1], [(0, "Arrows", 3500, 9500),
                                    (1, "Fireball", 3500, 25500)])


class RecordingSidesTest(unittest.TestCase):
    """Every recorded play's side is the side whose frame hand lost the card."""

    @classmethod
    def setUpClass(cls):
        with open(GAMEDATA, encoding="utf-8") as stream:
            cls.names = {int(c["id"]): c["name"] for c in json.load(stream)["items"]["spells"]
                         if c.get("id") is not None and c.get("name")}

    def load(self, name):
        with open(os.path.join(DATA, name + "_scenario.json"), encoding="utf-8") as stream:
            plan = json.load(stream)
        with gzip.open(os.path.join(DATA, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
            frames = [json.loads(line) for line in stream]
        return plan, frames

    def test_every_play_matches_the_hand_that_lost_the_card(self):
        for name in ("knight", "real_ladder", "scripted_ladder"):
            plan, frames = self.load(name)
            plays, _ = plays_from_scenario(frames, plan, self.names)
            decks = [[entry["d"] for entry in plan["battle"]["deck%d" % s]["sp"]]
                     for s in (0, 1)]
            checked = 0
            for tick, entries in plays.items():
                for side, card, _x, _y in entries:
                    card_id = next(cid for cid, n in self.names.items()
                                   if n == card and (cid in decks[0] or cid in decks[1]))
                    index = decks[side].index(card_id)
                    with self.subTest(recording=name, tick=tick, card=card):
                        self.assertIn(index, frames[tick - 1]["sides"][side]["hand"])
                        self.assertNotIn(index, frames[tick]["sides"][side]["hand"])
                    checked += 1
            self.assertGreater(checked, 0)

    def test_scripted_ladder_arrows_are_team_zeros(self):
        # Before G6 both casts were given to team 1, whose deck has no Arrows.
        plan, frames = self.load("scripted_ladder")
        plays, _ = plays_from_scenario(frames, plan, self.names)
        self.assertIn((0, "Arrows", 3500, 25500), plays[808])
        self.assertIn((0, "Arrows", 3500, 25500), plays[2325])


if __name__ == "__main__":
    unittest.main()
