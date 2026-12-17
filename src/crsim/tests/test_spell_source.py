"""A spell's source is its side's King Tower, even once that king has fallen.

Regression for the scripted_ladder replay crash: the recordings keep playing
after a king falls (the replay steps with continue_after_end), and side 0's
Arrows were cast with ``owner`` None, so the area impact raised
``AttributeError: 'NoneType' object has no attribute 'target'`` in
Battle.deal_area_damage. crforge's spell projectiles are cast by the side's
King Tower (BattleWorld.castProjectiles @ 1f4243c4).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402

DECK = ("Arrows", "Zap", "Knight", "Fireball", "Giant", "Musketeer", "Valkyrie", "HogRider")


def _fallen_king_battle():
    battle = Battle(decks=(DECK, DECK), seed=1)
    battle.step()
    king = battle.find_king(0)
    king.hp.hit_points = 0
    battle.on_death(king)
    battle.step(continue_after_end=True)
    assert battle.find_king(0) is None
    battle.sides[0].elixir = 100000
    return battle


class SpellSourceTest(unittest.TestCase):
    def test_play_card_arrows_after_the_king_fell(self):
        battle = _fallen_king_battle()
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Arrows")
        self.assertTrue(battle.play_card(0, "Arrows", 9000, 20000))
        for _ in range(80):
            battle.step(continue_after_end=True)  # crashed on the impact

    def test_bridge_spawn_path_arrows_after_the_king_fell(self):
        battle = _fallen_king_battle()
        # The bridge queues a projectile spell on pending_spawns, as play_card does.
        battle.pending_spawns.append((battle.time_ms, 0, "Arrows", 9000, 20000, 11, 0))
        battle.step(continue_after_end=True)
        owners = [p.owner for p in battle.projectiles]
        self.assertTrue(owners)
        self.assertTrue(all(o is not None and o.side == 0 and o.kind == "king" for o in owners))
        for _ in range(80):
            battle.step(continue_after_end=True)

    def test_instant_spell_after_the_king_fell_still_hits(self):
        battle = _fallen_king_battle()
        battle._spawn(1, "Knight", 9000, 20000, deploy_ms=0)
        knight = [u for u in battle.units if u.card == "Knight"][-1]
        before = knight.hp.hit_points
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Zap")
        self.assertTrue(battle.play_card(0, "Zap", knight.entity.x, knight.entity.y))
        for _ in range(10):
            battle.step(continue_after_end=True)
        self.assertLess(knight.hp.hit_points, before)


if __name__ == "__main__":
    unittest.main()
