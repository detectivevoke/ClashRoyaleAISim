"""The battle-start deploy cooldown (LOGIC_BATTLE_START_COOLDOWN, 4500 ms).

The value is the shipped client global LOGIC_BATTLE_START_COOLDOWN = 4500
(globals.json; 7000 for 2v2), and crforge's LadderMatch.gate refuses every play
while tick < 4500 / 50 = 90 (code 0x16, LadderMatch.java:1040-1043 @ 1f4243c4).
The gate is opt-in (Battle(start_cooldown=True)) because most unit tests play a
card on tick 0; the default battle is unchanged.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from crsim.battle import START_COOLDOWN_MS, TICK_MS, Battle  # noqa: E402

DECK = ("Knight", "Archers", "Fireball", "Arrows", "Giant", "Musketeer",
        "MiniPekka", "Valkyrie")


def _battle(**kwargs):
    return Battle(decks=(DECK, DECK), **kwargs)


def _hand_card(battle, side=0):
    for card in DECK:
        if battle.can_play(side, card):
            return card
    return None


class StartCooldownTest(unittest.TestCase):
    def test_cooldown_is_ninety_ticks(self):
        self.assertEqual(START_COOLDOWN_MS // TICK_MS, 90)

    def test_gated_battle_refuses_a_play_before_tick_90(self):
        battle = _battle(start_cooldown=True)
        for _ in range(89):
            battle.step()
        self.assertEqual(battle.tick, 89)
        # can_play agrees with the gate, so a legality mask built on it does too.
        self.assertIsNone(_hand_card(battle))
        side = battle.sides[0]
        card = side.deck[side.hand.slots[0]].name
        self.assertGreaterEqual(battle.whole_elixir(0), battle._cost(card))
        units = len(battle.units)
        self.assertFalse(battle.play_card(0, card, 9000, 10000))
        self.assertEqual(len(battle.units), units)
        self.assertEqual(len(battle.pending_spawns), 0)

    def test_gated_battle_accepts_the_play_at_tick_90(self):
        battle = _battle(start_cooldown=True)
        while battle.tick < 90:
            battle.step()
        card = _hand_card(battle)
        self.assertIsNotNone(card)
        self.assertTrue(battle.play_card(0, card, 9000, 10000))

    def test_default_battle_is_not_gated(self):
        battle = _battle()
        card = _hand_card(battle)
        self.assertIsNotNone(card)
        self.assertEqual(battle.tick, 0)
        self.assertTrue(battle.play_card(0, card, 9000, 10000))


if __name__ == "__main__":
    unittest.main()
