"""The first walking step of the three Skeletons in the real_ladder recording.

The `Skeletons` play lands on tick 367 and the three units deploy side by side.
On tick 387 they take their first step along the route to the left princess, and
the middle one used to veer away from its two siblings: the port never seeded a
new unit's facing, so at the first movement visit ``dir`` was ``(0, 0)``. The
avoidance pass then placed its neighbour query on the unit itself instead of one
facing vector ahead, and a co-moving sibling had ``dot == 0`` instead of
``dot > 0``, so it was counted as a blocker and steered the unit sideways.

This test pins the measured first step. Source: crforge @
1f4243c4aec474199ba83edc329b651686c350c6, CharacterEntity.createView (spawn
facing) and AvoidanceHandler.avoidance (query point and heading comparison).
"""

import gzip
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.tests.hand_support import force_card
from crsim.battle import Battle
from crsim.replay_commands import plays_from_scenario
from crsim.scenario_levels import card_levels, hero_cards

DATA = os.path.join(os.path.dirname(__file__), "data", "replays")
GAMEDATA = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                        "crsim", "data", "legacy", "gamedata.json")
SKELETONS = (5000007, 5000008, 5000009)
DEPLOYED = {
    5000007: (7499, 30749),
    5000008: (6578, 31142),
    5000009: (8419, 31144),
}
FIRST_STEP = {
    5000007: (7459, 30669),
    5000008: (6654, 31097),
    5000009: (8342, 31099),
}


def load_replay(name):
    with gzip.open(os.path.join(DATA, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def scenario_battle(name, level):
    with open(os.path.join(DATA, name + "_scenario.json"), encoding="utf-8") as stream:
        scenario = json.load(stream)
    with open(GAMEDATA, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    id_to_name = {c["id"]: c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    frames = load_replay(name)
    battle = Battle(levels=(level, level), king_levels=(level, level), id_base=4999999,
                    card_levels=card_levels(scenario, id_to_name, gamedata),
                    heroes=hero_cards(frames))
    for side in range(2):
        first = frames[0]["sides"][side]
        battle.sides[side].hand.slots = list(first["hand"])
        battle.sides[side].hand.queue = list(first["queue"])
    return battle, scenario, id_to_name, frames


class FirstStepTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        battle, scenario, id_to_name, frames = scenario_battle("real_ladder", 16)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        for tick in range(388):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].elixir = 100000
                force_card(battle, side, card, 0)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            battle.step()
            if tick == 386:
                cls.deployed = {u.id: (u.entity.x, u.entity.y)
                                for u in battle.units if u.id in SKELETONS}
            if tick == 387:
                cls.stepped = {u.id: (u.entity.x, u.entity.y)
                               for u in battle.units if u.id in SKELETONS}
                cls.blends = {u.id: u.movement.avoidance_blend
                              for u in battle.units if u.id in SKELETONS}
                cls.states = {u.id: u.entity.state
                              for u in battle.units if u.id in SKELETONS}

    def test_the_three_skeletons_stand_together_before_the_step(self):
        self.assertEqual(self.deployed, DEPLOYED)

    def test_the_first_step_of_each_skeleton_matches_the_recording(self):
        self.assertEqual(self.stepped, FIRST_STEP)

    def test_a_co_moving_sibling_does_not_start_an_avoidance_blend(self):
        # Every sibling walks the same route; the avoidance pass must skip the
        # others by their heading (dot > 0), not treat them as blockers.
        self.assertEqual(self.blends, {5000007: 0, 5000008: 0, 5000009: 0})
        self.assertEqual(self.states, {5000007: 1, 5000008: 1, 5000009: 1})

    def test_the_first_step_is_the_measured_displacement(self):
        for unit_id in SKELETONS:
            (x0, y0), (x1, y1) = DEPLOYED[unit_id], FIRST_STEP[unit_id]
            self.assertEqual(self.stepped[unit_id], (x1, y1),
                             "unit %d stepped (%d, %d)" % (unit_id, x1 - x0, y1 - y0))


if __name__ == "__main__":
    unittest.main()
