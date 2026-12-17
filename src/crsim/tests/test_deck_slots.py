# Deck-slot resolution for a deck that repeats a card's name.
#
# A hand holds deck indices, and a deck may name the same card more than once
# (eight Knights, two copies of a spell). Legality and cycling are properties
# of the copy that is in the hand: the first matching deck index may sit in the
# queue while another copy occupies a slot, and a play must find the copy that
# is actually in hand. With several copies in hand the lowest slot wins, so the
# choice is deterministic. A play always cycles that slot, and the copy the slot
# held returns to the hand after it has worked through the queue.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, HOG_CYCLE_2_8


def force_hand(side, slots, queue):
    """Puts exact deck indices into the hand, bypassing the draw."""
    side.hand.slots = list(slots)
    side.hand.queue = list(queue)


class DuplicateDeckPlayTest(unittest.TestCase):
    """The measured bug: the first deck occurrence is not the card in hand."""

    def test_a_card_in_hand_plays_when_the_first_deck_index_is_in_the_queue(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), seed=1)
        side = battle.sides[0]
        side.elixir = 100000
        # Deck index 4 sits in slot 0; deck indices 0, 5, 6 and 7 are queued.
        force_hand(side, [4, 1, 2, 3], [0, 5, 6, 7])

        self.assertTrue(battle.can_play(0, "Knight"))
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        # The slot that held the card cycles; the rest of the hand is untouched.
        self.assertEqual(side.hand.slots, [-1, 1, 2, 3])
        self.assertEqual(side.hand.queue, [0, 5, 6, 7, 4])
        self.assertEqual(side.spent, battle._cost("Knight") * 10000)

    def test_several_copies_in_hand_play_the_lowest_slot(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), seed=2)
        side = battle.sides[0]
        side.elixir = 100000
        # Every slot is a Knight: deck indices 5, 1, 7 and 2.
        force_hand(side, [5, 1, 7, 2], [0, 3, 4, 6])

        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        self.assertEqual(side.hand.slots, [-1, 1, 7, 2])
        self.assertEqual(side.hand.queue, [0, 3, 4, 6, 5])
        self.assertEqual(battle._deck_index(0, "Knight"), 1)  # slot 1 is lowest now

    def test_a_copy_only_in_the_queue_is_still_not_playable(self):
        deck = ("Knight", "Archer") * 4
        battle = Battle(decks=(deck, deck), seed=3)
        side = battle.sides[0]
        side.elixir = 100000
        # Four Archers in the hand; every Knight is queued.
        force_hand(side, [1, 3, 5, 7], [0, 2, 4, 6])
        before_slots = list(side.hand.slots)
        before_queue = list(side.hand.queue)

        self.assertEqual(battle._deck_index(0, "Knight"), 0)
        self.assertFalse(battle.can_play(0, "Knight"))
        self.assertFalse(battle.play_card(0, "Knight", 3500, 10000))
        self.assertEqual(side.hand.slots, before_slots)
        self.assertEqual(side.hand.queue, before_queue)
        self.assertEqual(side.spent, 0)

    def test_the_played_copy_returns_on_the_fifth_draw(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), seed=4)
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [4, 1, 2, 3], [0, 5, 6, 7])
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        # The queue behind the play is 0, 5, 6, 7 (then 4), so 4 is the fifth draw.
        self.assertEqual(side.hand.queue, [0, 5, 6, 7, 4])

        draws = 0
        while side.hand.slot_of(4) < 0 and battle.tick < 400:
            queued = len(side.hand.queue)
            battle.step()
            if len(side.hand.queue) < queued:
                # A refill draws the queue's front; reopen the slot it filled by
                # playing that Knight, as a player working through the hand does.
                draws += 1
                if draws < 5:
                    self.assertNotIn(4, side.hand.slots)
                    side.elixir = 100000
                    self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        self.assertEqual(draws, 5)
        self.assertIn(4, side.hand.slots)

    def test_a_unique_deck_resolves_each_card_to_its_own_index(self):
        battle = Battle(decks=(HOG_CYCLE_2_8, HOG_CYCLE_2_8), seed=5)
        for position, name in enumerate(HOG_CYCLE_2_8):
            self.assertEqual(battle._deck_index(0, name), position, name)
        # A hand-set unique card still plays its own slot.
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [5, 1, 2, 3], [0, 4, 6, 7])
        self.assertTrue(battle.play_card(0, "Cannon", 3500, 10000))
        self.assertEqual(side.hand.slots, [-1, 1, 2, 3])
        self.assertEqual(side.hand.queue[-1], 5)


class DisplayNameSlotTest(unittest.TestCase):
    """A display name and an alias still land on the hand's copy."""

    def test_the_log_display_name_plays_the_log_slot(self):
        deck = ("Knight",) * 7 + ("LogProjectileRolling",)
        battle = Battle(decks=(deck, deck), seed=6)
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [7, 1, 2, 3], [0, 4, 5, 6])

        self.assertTrue(battle.can_play(0, "The Log"))
        self.assertTrue(battle.play_card(0, "The Log", 9000, 16000))
        self.assertEqual(side.hand.slots, [-1, 1, 2, 3])
        self.assertEqual(side.hand.queue[-1], 7)
        battle.step()
        self.assertEqual(len(battle.projectiles), 1)
        self.assertEqual(battle.projectiles[0].name, "LogProjectileRolling")

    def test_a_body_card_display_name_plays_its_duplicated_slot(self):
        deck = ("GoblinBarrel",) * 8
        battle = Battle(decks=(deck, deck), seed=7)
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [6, 1, 2, 3], [0, 4, 5, 7])

        self.assertTrue(battle.play_card(0, "Goblin Barrel", 9000, 16000))
        self.assertEqual(side.hand.slots, [-1, 1, 2, 3])
        self.assertEqual(side.hand.queue[-1], 6)


if __name__ == "__main__":
    unittest.main()
