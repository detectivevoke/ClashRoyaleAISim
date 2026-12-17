# Tests pinned to crforge's own expectations:
#   core/src/test/java/org/crforge/core/battle/BattleRandomTest.java
#   core/src/test/java/org/crforge/core/battle/match/DeckShuffleTest.java
#   core/src/test/java/org/crforge/core/battle/match/HandTest.java
#   core/src/test/java/org/crforge/core/battle/match/MatchSideTest.java
#   core/src/test/java/org/crforge/core/battle/match/TimelineTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle_random import BattleRandom
from crsim.deck_shuffle import order
from crsim.hand import EMPTY, Hand
from crsim.match_side import MatchCard, MatchSide
from crsim.timeline import DEFAULT_TIMELINE, Timeline

MAX_MANA = 10


def plain(name):
    return MatchCard(name, 3)


def eight_plain():
    return [plain("Card%d" % i) for i in range(8)]


def ladder():
    return Timeline(DEFAULT_TIMELINE)


def side():
    match_side = MatchSide(eight_plain(), 6)
    match_side.hand.deal([0, 1, 2, 3, 4, 5, 6, 7])
    return match_side


def elixir_step(full_bar_ms):
    """The elixir a step adds at a full bar time, as crforge's MatchSideTest writes it."""
    return MAX_MANA * 10000 * 50 // full_bar_ms


class BattleRandomTest(unittest.TestCase):
    """Every recorded draw: seven states, six ranges, four draws each."""

    def test_every_recorded_draw(self):
        path = os.path.join(os.path.dirname(__file__), "data", "xorshift32.json")
        with open(path, encoding="utf-8") as stream:
            cases = json.load(stream)["cases"]
        self.assertEqual(len(cases), 42)
        for case in cases:
            random = BattleRandom(case["seed"])
            for k, (value, state) in enumerate(case["draws"]):
                where = "seed %d range %d draw %d" % (case["seed"], case["range"], k)
                self.assertEqual(random.next(case["range"]), value, where + " value")
                self.assertEqual(random.state, state, where + " state")

    def test_range_below_one_draws_nothing(self):
        random = BattleRandom(0)
        self.assertEqual(random.next(0), 0)
        self.assertEqual(random.next(-5), 0)
        self.assertEqual(random.state, 0)


class DeckShuffleTest(unittest.TestCase):
    """The order a deck is dealt in, from the draw that seeds it."""

    def test_the_reference_orders(self):
        # Side 0's draw from the battle source's first state, then side 1's from the next.
        self.assertEqual(order(eight_plain(), 270369), [5, 2, 1, 7, 6, 3, 0, 4])
        self.assertEqual(order(eight_plain(), 67601921), [0, 4, 1, 3, 7, 2, 6, 5])

    def test_an_omitted_card_is_never_opened(self):
        deck = eight_plain()
        deck[2] = MatchCard("Mirror", 1, omit_from_starting_hand=True, mirror=True)
        deck[6] = MatchCard("ElixirCollector", 6, omit_from_starting_hand=True)
        for seed in range(500):
            result = order(deck, seed * 7919)
            self.assertNotIn(2, result[:4])
            self.assertNotIn(6, result[:4])
            self.assertEqual(sorted(result), list(range(8)))

    def test_a_forced_card_is_first(self):
        deck = eight_plain()
        deck[5] = MatchCard("Forced", 3, force_to_starting_hand=True)
        self.assertEqual(order(deck, 12345)[0], 5)

    def test_a_null_index_is_skipped(self):
        deck = eight_plain()
        deck[3] = None
        result = order(deck, 270369)
        self.assertNotIn(3, result)
        self.assertEqual(len(result), 7)


class HandTest(unittest.TestCase):
    """A hand's rearranging, as a search's fork deals again what a player cannot see."""

    def dealt(self):
        hand = Hand()
        hand.deal([0, 1, 2, 3, 4, 5, 6, 7])
        return hand

    def test_a_rearranged_hand_holds_the_same_cards_in_the_given_places(self):
        hand = self.dealt()
        # Slot 1 and the queue's front and back exchange cards.
        hand.rearrange([1, 4, 7], [7, 1, 4])
        self.assertEqual(hand.slots, [0, 7, 2, 3])
        self.assertEqual(hand.queue, [1, 5, 6, 4])

    def test_a_rearrangement_of_other_cards_or_places_is_refused(self):
        hand = self.dealt()
        with self.assertRaises(ValueError):
            hand.rearrange([0, 1], [0, 5])
        with self.assertRaises(ValueError):
            hand.rearrange([8], [0])
        self.assertEqual(hand.slots, [0, 1, 2, 3])

    def test_deal_fills_four_slots_and_queues_the_rest(self):
        hand = self.dealt()
        self.assertEqual(hand.slots, [0, 1, 2, 3])
        self.assertEqual(hand.queue, [4, 5, 6, 7])
        self.assertEqual(hand.cooldown_ms, 0)

    def test_remove_moves_the_card_to_the_back_of_the_queue(self):
        hand = self.dealt()
        self.assertEqual(hand.remove_from_hand(1), 1)
        self.assertEqual(hand.slots, [0, EMPTY, 2, 3])
        self.assertEqual(hand.queue, [4, 5, 6, 7, 1])
        self.assertEqual(hand.remove_from_hand(1), EMPTY)
        self.assertEqual(hand.remove_from_hand(9), EMPTY)


class TimelineTest(unittest.TestCase):
    """The Ladder timeline's boundaries: the elixir rate, the cooldown, overtime, the time up."""

    def test_it_starts_at_one_x(self):
        timeline = ladder()
        timeline.advance(0)
        self.assertTrue(timeline.first_advance)
        self.assertEqual(timeline.full_bar_ms, 28000)
        self.assertEqual(timeline.next_card_cooldown_ms, 1000)
        self.assertEqual(timeline.rate, 0)
        self.assertEqual(timeline.section, 0)

    def test_the_rate_follows_the_battle_time(self):
        second_rate = 120 * 20
        third_rate = second_rate + 120 * 20
        timeline = ladder()
        timeline.advance(second_rate - 1)
        self.assertEqual(timeline.full_bar_ms, 28000)
        timeline.advance(second_rate)
        self.assertEqual(timeline.full_bar_ms, 14000)
        timeline.advance(third_rate - 1)
        self.assertEqual(timeline.rate, 1)
        timeline.advance(third_rate)
        self.assertEqual(timeline.full_bar_ms, 9300)

        second_cooldown = 120 * 20
        third_cooldown = second_cooldown + 120 * 20
        timeline = ladder()
        timeline.advance(second_cooldown - 1)
        self.assertEqual(timeline.next_card_cooldown_ms, 1000)
        timeline.advance(second_cooldown)
        self.assertEqual(timeline.next_card_cooldown_ms, 500)
        timeline.advance(third_cooldown - 1)
        self.assertEqual(timeline.next_card_cooldown_ms, 500)
        timeline.advance(third_cooldown)
        self.assertEqual(timeline.next_card_cooldown_ms, 350)

    def test_equal_crowns_go_into_overtime(self):
        overtime = 180 * 20
        end = overtime + 120 * 20
        timeline = ladder()
        timeline.advance(overtime - 1)
        timeline.advance(overtime)
        self.assertTrue(timeline.overtime())
        self.assertEqual(timeline.section, 1)
        self.assertFalse(timeline.time_up())
        timeline.advance(end - 1)
        self.assertFalse(timeline.time_up())
        timeline.advance(end)
        self.assertTrue(timeline.time_up())

    def test_unequal_crowns_end_at_three_minutes(self):
        overtime = 180 * 20
        timeline = ladder()
        timeline.advance(overtime - 1)
        timeline.set_crowns_equal(False)
        timeline.advance(overtime)
        self.assertFalse(timeline.overtime())
        self.assertEqual(timeline.section, 0)
        self.assertTrue(timeline.time_up())

    def test_a_frozen_timeline_stops(self):
        frozen_at = 120 * 20 - 1
        timeline = ladder()
        timeline.advance(frozen_at)
        timeline.freeze()
        timeline.advance(frozen_at + 1000)
        self.assertEqual(timeline.time_ms, (frozen_at + 1000) * 50)
        self.assertEqual(timeline.rate, 0)

    def test_a_repeated_tick_is_a_no_op(self):
        timeline = ladder()
        timeline.advance(10)
        rate_elapsed = timeline.rate_elapsed_ms
        timeline.advance(10)
        self.assertEqual(timeline.rate_elapsed_ms, rate_elapsed)


class MatchSideTest(unittest.TestCase):
    """A king's elixir and hand over the steps of a match."""

    def test_the_elixir_fills_at_one_x(self):
        step = elixir_step(28000)
        visits = (100000 - 60000 + step - 1) // step
        match_side = side()
        timeline = ladder()
        for tick in range(visits - 1):
            timeline.advance(tick)
            match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.elixir, 60000 + step * (visits - 1))
        timeline.advance(visits - 1)
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.elixir, 100000)
        self.assertEqual(match_side.wasted, 60000 + step * visits - 100000)

    def test_the_elixir_step_follows_the_rate(self):
        match_side = side()
        match_side.play(0)
        timeline = ladder()
        timeline.advance(120 * 20)
        before = match_side.elixir
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.elixir - before, elixir_step(14000))
        timeline.advance((120 + 120) * 20)
        before = match_side.elixir
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.elixir - before, elixir_step(9300))

    def test_a_play_pays_and_cycles(self):
        match_side = side()
        match_side.play(2)
        self.assertEqual(match_side.elixir, 30000)
        self.assertEqual(match_side.whole_elixir(), 3)
        self.assertEqual(match_side.hand.slots, [0, 1, EMPTY, 3])
        self.assertEqual(match_side.hand.queue, [4, 5, 6, 7, 2])

    def test_the_refill_waits_one_cooldown(self):
        match_side = side()
        timeline = ladder()
        timeline.advance(0)
        match_side.play(0)
        match_side.play(1)
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.hand.slots, [4, EMPTY, 2, 3])
        cooldown_ms = 1000
        self.assertEqual(match_side.hand.cooldown_ms, cooldown_ms)
        for _ in range(1, (cooldown_ms + 49) // 50):
            match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.hand.slots, [4, EMPTY, 2, 3])
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.hand.slots, [4, 5, 2, 3])

    def test_an_add_clamps_at_the_cap(self):
        match_side = side()
        match_side.add(10000, MAX_MANA)
        self.assertEqual(match_side.elixir, 70000)
        match_side.add(35000, MAX_MANA)
        self.assertEqual(match_side.elixir, 100000)
        self.assertEqual(match_side.wasted, 5000)

    def test_a_play_never_takes_more_than_there_is(self):
        match_side = side()
        match_side.elixir = 10000
        match_side.play(0)  # cost 3, but only 1 elixir
        self.assertEqual(match_side.elixir, 0)
        self.assertEqual(match_side.spent, 10000)

    def test_a_production_stop_holds_the_elixir(self):
        deck = eight_plain()
        deck[0] = MatchCard("Collector", 6, elixir_production_stop_time_ms=1000)
        match_side = MatchSide(deck, 6)
        match_side.hand.deal([0, 1, 2, 3, 4, 5, 6, 7])
        timeline = ladder()
        timeline.advance(0)
        match_side.play(0)
        self.assertEqual(match_side.production_stop_ms, 1000)
        before = match_side.elixir
        match_side.visit(timeline, MAX_MANA)
        self.assertEqual(match_side.elixir, before)
        self.assertEqual(match_side.production_stop_ms, 950)

    def test_the_last_card_copy_is_made_after_regeneration(self):
        match_side = side()
        timeline = ladder()
        timeline.advance(0)
        self.assertIsNone(match_side.last_played_copy)
        match_side.play(4)
        match_side.visit(timeline, MAX_MANA)
        self.assertIs(match_side.last_played_copy, match_side.deck[4])
        self.assertEqual(match_side.last_played_copy_field, 0)


class EvolutionTest(unittest.TestCase):
    """The evolution count: a Knight whose evolved row costs 2 is plain twice, then evolved."""

    def knight_deck(self):
        evolved = MatchCard("KnightEvolved", 3, dark_elixir_cost=2, form=MatchCard.EVO_FORM)
        knight = MatchCard("Knight", 3, evolved_spells=[evolved])
        deck = [knight] + [plain("Card%d" % i) for i in range(1, 8)]
        return deck

    def test_third_play_is_evolved(self):
        deck = self.knight_deck()
        match_side = MatchSide(deck, 10, slot_flags=[1] + [0] * 7)
        match_side.hand.deal([0, 1, 2, 3, 4, 5, 6, 7])
        fields = []
        for _ in range(4):
            item = match_side.item(0)
            fields.append(item.field)
            match_side.play_item(item)
        self.assertEqual(fields, [0, 0, 1, 0])
        self.assertEqual(match_side.evolution_count(0), 1)

    def test_a_card_outside_the_evolution_slot_never_evolves(self):
        deck = self.knight_deck()
        match_side = MatchSide(deck, 10)
        match_side.hand.deal([0, 1, 2, 3, 4, 5, 6, 7])
        for _ in range(3):
            self.assertEqual(match_side.item(0).field, 0)
            match_side.play(0)
        self.assertEqual(match_side.evolution_count(0), 0)


if __name__ == "__main__":
    unittest.main()
