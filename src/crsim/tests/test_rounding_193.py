"""Pins the deploy-push positions at tick 193 of the scripted_ladder recording.

The play at tick 190 is ``MegaMinion`` at (3500, 9500); ticks 191 and 192 add
``Minions`` at the same point and ``Tombstone`` at it.  From tick 193 every one
of those bodies is moved only by the push pass (budget 0: they are deploying).

The ``TombstoneHero`` and its ``_visual_dummy`` stand on the same point, so
crforge's ``CharacterSpawns.besideAnotherBuilding``
(core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java:1045-1077
@ 1f4243c4aec474199ba83edc329b651686c350c6) reports the tombstone as beside
another building; ``ContactRule.collides`` then answers 0 for it
(ContactRule.java:98-102), so it neither pushes nor counts in the push average.

The recording pins the consequence.  At tick 193 the MegaMinionHero takes the
push of three neighbours and averages over **three**: the tombstone's single
unit before the per-axis division is dropped with it.  ``(9 / 3) = 3`` moves it
from y=9500 to y=9503, while treating the tombstone as a static neighbour of
mass 0 adds a fourth count and gives ``8 / 4 = 2`` (y=9502).  The Minion at
(3001, 9212) shows the same divisor: its accumulated vector (-262, -150) is
divided by two, not three, and lands at (2870, 9137).  Those ids and the
rectangles below are pinned from the recording.
"""

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from crsim.entity import GridEntity  # noqa: E402
from crsim.movement import beside_another_building  # noqa: E402
from test_harness import plays_from_scenario, replay_battle  # noqa: E402

STREAM = "scripted_ladder"
LEVEL = 11
TICK = 193

# The recording's positions at tick 193, keyed by the replay's stable entity id.
RECORDED_TICK_193 = {
    5000006: (3500, 9503),   # MegaMinionHero, pushed by three neighbours
    5000008: (3500, 10478),  # Minion walking
    5000009: (2870, 9137),   # Minion pushed by two neighbours
    5000010: (3999, 9212),   # Minion still waiting to deploy
}

# Ticks whose whole non-tower board must agree with the recording.  The first
# divergence after the fix is the Tombstone's spawn at 202, not a push.
MATCH_FROM = 193
MATCH_TO = 201

TOWERS = ("KingTower", "PrincessTower")


def _building(x, y, radius, building=True, crown_tower=False):
    entity = GridEntity()
    entity.x = x
    entity.y = y
    entity.collision_radius = radius
    entity.building = building
    entity.crown_tower = crown_tower
    return entity


class BesideAnotherBuildingTest(unittest.TestCase):
    """The contact gate that keeps a building out of the push pass."""

    def test_a_building_beside_its_twin_takes_no_part_in_contact(self):
        twin = _building(3500, 9500, 1000)
        hero = _building(3500, 9500, 1000)
        self.assertTrue(beside_another_building(hero, [twin, hero]))

    def test_a_building_apart_from_the_other_stays_in_contact(self):
        other = _building(3500, 6500, 1000)
        hero = _building(3500, 9500, 1000)  # 3000 apart, gap 1000
        self.assertFalse(beside_another_building(hero, [other, hero]))

    def test_a_troop_is_never_beside_a_building(self):
        troop = _building(3500, 9500, 500, building=False)
        twin = _building(3500, 9500, 1000)
        self.assertFalse(beside_another_building(troop, [twin, troop]))

    def test_a_crown_tower_answers_the_same_rule(self):
        king = _building(9000, 3000, 1400, building=True, crown_tower=True)
        other = _building(9600, 3000, 1000)  # gap 600 - 1000 - 1400 < 0
        self.assertTrue(beside_another_building(king, [other, king]))


class DeployPushTick193Test(unittest.TestCase):
    """Replays the recording to tick 193 and compares the board with it."""

    @classmethod
    def setUpClass(cls):
        battle, frames, scenario, id_to_name = replay_battle(STREAM, LEVEL)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        cls.frames = frames
        cls.boards = {}
        for tick in range(MATCH_TO + 1):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)
            if tick >= MATCH_FROM:
                cls.boards[tick] = {
                    unit.id: (unit.entity.x, unit.entity.y)
                    for unit in battle.units
                    if unit.kind not in ("king", "princess") and not unit.dead
                }

    def test_the_hero_lands_on_the_recorded_pixel(self):
        board = self.boards[TICK]
        for entity_id, position in RECORDED_TICK_193.items():
            self.assertEqual(board[entity_id], position,
                             "entity %d at tick %d" % (entity_id, TICK))

    def test_the_whole_board_matches_through_201(self):
        for tick in range(MATCH_FROM, MATCH_TO + 1):
            recorded = {
                entity["id"]: (entity["x"], entity["y"])
                for entity in self.frames[tick]["entities"]
                if entity.get("row") not in TOWERS + (None,)
            }
            self.assertEqual(self.boards[tick], recorded, "tick %d" % tick)


if __name__ == "__main__":
    unittest.main()
