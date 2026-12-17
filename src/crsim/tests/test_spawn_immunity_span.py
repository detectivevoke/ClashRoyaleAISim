"""A spawn-immune child keeps its immunity for one span, whatever body path made it.

crforge's CharacterEntity.startSpawnImmunity (CharacterEntity.java:1024-1027 @
1f4243c4aec474199ba83edc329b651686c350c6) is the one setter every spawn path
calls (CharacterSpawns.java:805-807, 1195-1196, 1275-1276, 1332-1333), so a
TombstoneHero's three split bodies must hold their immunity exactly as long as
a single body does. The split path set a deadline of +TICK_MS (cleared by the
same tick's cleanup) against +2 * TICK_MS everywhere else.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS


def _made(battle, side, card):
    before = len(battle.units)
    battle._spawn(side, card, 9000, 10000, spawn_immune=True)
    return battle.units[before:]


class SpawnImmunitySpanTest(unittest.TestCase):

    def test_the_split_hero_bodies_match_a_single_body(self):
        single = Battle()
        knight = _made(single, 0, "Knight")
        self.assertEqual(len(knight), 1)
        span = knight[0].spawn_immune_until_ms - single.time_ms
        self.assertEqual(span, 2 * TICK_MS)

        hero = Battle(heroes=("Tombstone",))
        bodies = _made(hero, 0, "Tombstone")
        self.assertEqual([u.row for u in bodies],
                         ["TombstoneHero_visual_dummy", "TombstoneHero",
                          "TombstoneHero_Monster_Passive"])
        for body in bodies:
            self.assertTrue(body.spawn_immune)
            self.assertEqual(body.spawn_immune_until_ms - hero.time_ms, span, body.row)

    def test_both_survive_the_first_cleanup(self):
        # The flag outlives the cleanup of the tick the body is made on, for
        # the split bodies as for a single one.
        for heroes, card in (((), "Knight"), (("Tombstone",), "Tombstone")):
            with self.subTest(card=card, heroes=heroes):
                battle = Battle(heroes=heroes)
                bodies = _made(battle, 0, card)
                battle._cleanup()
                self.assertTrue(all(body.spawn_immune for body in bodies))


if __name__ == "__main__":
    unittest.main()
