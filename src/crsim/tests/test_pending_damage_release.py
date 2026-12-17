"""Damage "on its way" to a unit is gone once nothing flies: a leftover hides it from the towers."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from crsim import env as E
from crsim.rl import az_loop as L


class ReleaseTest(unittest.TestCase):
    def _after(self, card, deck):
        env = E.CrsimEnv(decks=(deck, L.HOG_2_8), opponent=None, agent_team=0, max_ticks=7200)
        env.reset(seed=1)
        battle = env.bridge.battle
        for _ in range(100):
            battle.step()
        for side, name, y in ((0, card, 13000), (1, "Knight", 18500)):
            s = battle.sides[side]
            s.elixir = 100000
            s.hand.slots[0] = next(i for i, c in enumerate(s.deck) if c.name == name)
            self.assertTrue(battle.play_card(side, name, 3500, y))
        shots = 0
        for _ in range(400):
            battle.step()
            shots += any(p.name.startswith(("Bowler", "EliteArcher")) for p in battle.projectiles)
            if not battle.projectiles:
                for u in battle.units:
                    if u.hp is not None and not u.dead:
                        self.assertEqual(u.entity.pending_damage_amount, 0, (battle.tick, u.row))
        self.assertGreater(shots, 0)

    def test_bowler(self):
        self._after("Bowler", ("Bowler",) + tuple(c for c in L.HOG_2_8 if c != "HogRider"))

    def test_magic_archer(self):
        self._after("EliteArcher", ("EliteArcher",) + tuple(c for c in L.HOG_2_8 if c != "HogRider"))


if __name__ == "__main__":
    unittest.main()
