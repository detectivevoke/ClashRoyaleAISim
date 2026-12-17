"""A folded play makes the same board as the played card (CONTRACT D2, D3, D5).

The vision log folds through ``Bridge.inject_play`` (bridge-contract, 94ec3ec).
These tests pin it against ``Battle.play_card`` tick by tick on the 2.8 Hog
Cycle deck the RL environment plays (vision-e2e).  Before D2/D3/D5 the fold placed one
body for every card (a ``skeletons`` line made one Skeleton, the played card
makes three) and resolved the vision keys ``the-log`` / ``fireball`` to the
generated ``Log`` / ``Fireball`` rows, not the curated deck rows the 2.8 Hog
Cycle plays (``LogProjectileRolling`` / ``FireballSpell``): a folded Log hit a
tower for a different amount than the played one, and ``set_hand`` refused
the keys.  These tests compare the fold with ``Battle.play_card`` itself.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.bridge import Bridge  # noqa: E402

HOG_HAND = ("HogRider", "Musketeer", "Cannon", "IceSpirits", "Knight", "Skeleton",
            "FireballSpell", "LogProjectileRolling")


def board(battle):
    return sorted((u.side, u.card, u.entity.x, u.entity.y,
                   u.hp.hit_points if u.hp else 0, u.entity.state)
                  for u in battle.units if not u.dead and not u.removed)


def played_and_folded(row, key, x, y, team=0, ticks=80):
    """(played board, folded board) after every step from the play on."""
    # play_card on tick 0: opt out of the battle-start lock (MATCH_RULES M8).
    played, folded = Bridge(start_cooldown=False), Bridge()
    played.step(40)
    folded.step(40)
    played.battle.sides[team].elixir = 100000
    others = [c for c in HOG_HAND if c != row][:3]
    assert played.set_hand(team, [row] + others)
    assert played.battle.play_card(team, row, x, y, 0)
    _when, _side, _card, px, py = played.battle.plays[-1]
    folded.inject_play(team, key, px, py)
    trace = []
    for _ in range(ticks):
        played.step()
        folded.step()
        trace.append((board(played.battle), board(folded.battle)))
    return trace


class FormationTest(unittest.TestCase):

    def test_a_skeletons_line_folds_to_the_three_played_skeletons(self):
        for team, (x, y) in ((0, (3500, 10500)), (1, (14500, 21500))):
            for played, folded in played_and_folded("Skeleton", "skeletons", x, y, team):
                self.assertEqual(played, folded)
            skeletons = [u for u in folded if u[1] == "Skeleton"]
            self.assertEqual(len(skeletons), 3)

    def test_a_one_body_card_is_still_one_body(self):
        for played, folded in played_and_folded("Knight", "knight", 3500, 10500):
            self.assertEqual(played, folded)
        self.assertEqual(len([u for u in folded if u[1] == "Knight"]), 1)

    def test_skeleton_army_is_its_own_card_not_the_decks_skeletons(self):
        """``skeleton-army`` and the deck's ``Skeleton`` resolve to one body row."""
        bridge = Bridge()
        bridge.inject_play(1, "skeleton-army", 9000, 20000)
        self.assertEqual(len([u for u in bridge.battle.units if u.card == "Skeleton"]), 15)

    def test_a_reinjected_body_is_not_a_second_formation(self):
        bridge = Bridge()
        bridge.inject_play(0, "skeletons", 3500, 10500)
        bridge.inject_play(0, "skeletons", 3500, 10500)
        self.assertEqual(len([u for u in bridge.battle.units if u.card == "Skeleton"]), 3)

    def test_the_raw_inject_api_still_places_one_body(self):
        """BRIDGE_API §2.1: ``inject`` without ``formation`` is one observed body."""
        bridge = Bridge()
        bridge.inject(0, "skeletons", 3500, 10500)
        self.assertEqual(len([u for u in bridge.battle.units if u.card == "Skeleton"]), 1)

    def test_the_fold_places_the_formation(self):
        """``replay_from_seed``: one play line is one card play."""
        from crsim.bridge import replay_from_seed
        bridge = replay_from_seed([{"tick": 10, "team": 1, "card": "skeleton-army",
                                    "tile": (9000, 20000)}], stop_tick=12)
        self.assertEqual(len([u for u in bridge.battle.units if u.card == "Skeleton"]), 15)


class DeckSpellingTest(unittest.TestCase):

    def test_the_log_key_folds_as_the_decks_log(self):
        for played, folded in played_and_folded("LogProjectileRolling", "the-log", 3500, 24000,
                                                ticks=60):
            self.assertEqual(played, folded)

    def test_the_fireball_key_folds_as_the_decks_fireball(self):
        for played, folded in played_and_folded("FireballSpell", "fireball", 3500, 25500,
                                                ticks=60):
            self.assertEqual(played, folded)

    def test_a_folded_fireball_flies_with_the_decks_damage(self):
        """``fireball`` folds as the deck's FireballSpell, not the generated
        Fireball row's projectile the key alone resolves to. Both are 688 since
        the curated row reads the shipped Common 269 (data-shipped 2026-12; was
        the 2023 Rare 325 = 689; wiki 688)."""
        # play_card on tick 0: opt out of the battle-start lock (MATCH_RULES M8).
        played, folded = Bridge(start_cooldown=False), Bridge()
        played.battle.sides[1].elixir = 100000
        played.battle.start_cooldown = False
        self.assertTrue(played.set_hand(1, ["FireballSpell", "HogRider", "Knight", "Cannon"]))
        self.assertTrue(played.battle.play_card(1, "FireballSpell", 9500, 6500, 0))
        folded.inject_play(1, "fireball", 9500, 6500)
        played.step()
        folded.step()
        shot = lambda b: [(p.name, p.damage) for p in b.battle.projectiles]  # noqa: E731
        self.assertEqual(shot(folded), shot(played))
        self.assertEqual(shot(folded), [("FireballSpell", 688)])

    def test_set_hand_takes_the_vision_keys(self):
        bridge = Bridge()
        self.assertTrue(bridge.set_hand(0, ["fireball", "the-log", "skeletons", "ice-spirit"]))
        self.assertEqual(bridge.get_hand(0)[:2], ["FireballSpell", "LogProjectileRolling"])



if __name__ == "__main__":
    unittest.main()
