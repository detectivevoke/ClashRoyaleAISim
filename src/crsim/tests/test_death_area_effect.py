"""A dead Lumberjack drops a Rage (death area effect through its bottle).

Real game: when the Lumberjack dies it drops a Rage spell where it fell
(CR wiki "Lumberjack"). Game data (src/crsim/data/tables/
csv_logic__characters__rage_barbarian.toml): RageBarbarian's DeathAreaEffect
RageBarbarianDummyForSpawn spawns a RageBarbarianBottle (DeployTime 500), whose
DeathAreaEffect is BarbarianRage, a Rage buff for the own troops.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS  # noqa: E402

FREEZE_MS = 600000


def _battle():
    deck0 = ("Lumberjack",) + ("Knight",) * 7
    deck1 = ("Rocket",) + ("Knight",) * 7
    return Battle(decks=(deck0, deck1))


class LumberjackRageTest(unittest.TestCase):
    def _kill(self):
        battle = _battle()
        battle._spawn(0, "Lumberjack", 9000, 12000, wait_ms=FREEZE_MS)
        lumberjack = [u for u in battle.units if u.card == "Lumberjack"][-1]
        battle._spawn(0, "Knight", 9000, 11000, wait_ms=FREEZE_MS)
        ally = [u for u in battle.units if u.card == "Knight" and u.side == 0][-1]
        lumberjack.hp.hit_points = 1
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Rocket")
        self.assertTrue(battle.play_card(1, "Rocket", 9000, 12000))
        for _ in range(80):
            battle.step()
            if lumberjack.dead:
                break
        self.assertTrue(lumberjack.dead)
        return battle, lumberjack, ally

    def test_the_bottle_breaks_into_a_rage_for_its_side(self):
        battle, lumberjack, ally = self._kill()
        death = battle.tick
        zone = None
        for _ in range(40):
            battle.step()
            zones = [z for z in battle.zones if z.card == "Rage"]
            if zones:
                zone = zones[0]
                break
        self.assertIsNotNone(zone, "no Rage after the Lumberjack died")
        self.assertEqual(zone.side, 0)
        self.assertEqual(getattr(zone, "row", None), "BarbarianRage")
        # The bottle's 500 ms deploy (+ its spawn tick) before the Rage lands.
        self.assertLessEqual((battle.tick - death) * TICK_MS, 600)
        self.assertGreaterEqual((battle.tick - death) * TICK_MS, 500)
        battle.step()
        battle.step()
        self.assertGreater(ally.attack_multiplier(), 1.0)


if __name__ == "__main__":
    unittest.main()
