"""Deck dealing and hand cycling against crforge and its recorded battles.

Sources, all read at the commit cited below:

* ``core/src/main/java/org/crforge/core/battle/match/DeckShuffle.java`` - the
  order a deck is dealt in (the MT19937 variant, four draws before the held
  cards return, the rest after them);
* ``core/src/main/java/org/crforge/core/battle/match/Hand.java`` - four slots,
  the queue and the refill cooldown;
* ``core/src/main/java/org/crforge/core/battle/match/LadderMatch.java`` - the
  deal: ``draw = random.next(0x0fffffff)`` then
  ``DeckShuffle.order(deck, draw + playerWords[side])``, side 0 first;
* ``core/src/main/java/org/crforge/core/battle/unit/Standard1v1Battle.java`` -
  each player's data is handed over *before* the deal and draws once when it
  lists one choice;
* ``core/src/main/java/org/crforge/core/battle/replay/ReplayBattle.java`` and
  ``ReplayScenario.java`` - a replay's seed, its two ``addPlayerData`` calls,
  and each side's player word as the low word of ``battle.avatarN.accountID``.

@ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

The strongest evidence is frame 0 of the checked-in recording scenarios: the
setup above reproduces both sides' opening hand and queue, and the reference
random state after it, for all three recordings.  The Knight recording's play
at tick 220 then cycles the recorded preview into slot 2, exactly as frame 221
shows.  ``Battle`` (and ``Bridge``) take optional ``player_words`` for that
setup: the two player-data draws, then each side's draw plus its word.  Without
them the historical seed path (one draw a side, ``draw + side``) is unchanged,
so seeded runs keep their deal.
"""

import gzip
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim import deck_shuffle as deck_shuffle_module
from crsim.battle import Battle
from crsim.battle_random import BattleRandom
from crsim.deck_shuffle import DeckShuffle, order
from crsim.hand import EMPTY, Hand
from crsim.match_side import MatchCard

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GAMEDATA_PATH = os.path.join(SRC, "crsim", "data", "legacy", "gamedata.json")
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "replays")

# LadderMatch.SHUFFLE_BOUND and the choices one player-data entry lists
# (ReplayScenario.NO_EMOTES_CHOICES).
SHUFFLE_BOUND = 0x0FFFFFFF
PLAYER_DATA_CHOICES = 1

# The three checked-in recordings, their levels and frame counts that matter.
RECORDINGS = ("knight", "real_ladder", "scripted_ladder")
LEVELS = {"knight": 1, "real_ladder": 16, "scripted_ladder": 11}

# The Knight recording's deck, map from the scenario's item ids to row names.
KNIGHT_DECK = ("Knight", "Archer", "Goblins", "Giant", "Minions",
               "Musketeer", "Fireball", "Arrows")

# Each recording's reference setup, pinned: the scenario seed, each side's
# player word (avatar accountID.lo), the one shuffle draw each side takes, and
# the deal order the two frames show (hand then queue).
RECORDING_DEALS = {
    "knight": {
        "seed": 1131,
        "words": (1, 2),
        "draws": (198274799, 141195116),
        "orders": ((7, 1, 0, 2, 5, 4, 3, 6), (5, 6, 7, 3, 0, 1, 4, 2)),
    },
    "real_ladder": {
        "seed": -1551160212,
        "words": (16271, 23073),
        "draws": (111936649, 27395213),
        "orders": ((7, 4, 2, 0, 3, 1, 6, 5), (7, 6, 1, 2, 4, 0, 3, 5)),
    },
    "scripted_ladder": {
        "seed": 1,
        "words": (0, 0),
        "draws": (204722216, 255525865),
        "orders": ((1, 4, 5, 7, 6, 2, 3, 0), (0, 4, 7, 6, 3, 1, 2, 5)),
    },
}

# The Knight recording's deal, replayed as slot 0 plays: the queue after each
# of twenty plays, the played card now at the back.
KNIGHT_QUEUE_AFTER_TWENTY_PLAYS = (
    (5, 4, 3, 6, 7), (4, 3, 6, 7, 5), (3, 6, 7, 5, 4), (6, 7, 5, 4, 3),
    (7, 5, 4, 3, 6), (5, 4, 3, 6, 7), (4, 3, 6, 7, 5), (3, 6, 7, 5, 4),
    (6, 7, 5, 4, 3), (7, 5, 4, 3, 6), (5, 4, 3, 6, 7), (4, 3, 6, 7, 5),
    (3, 6, 7, 5, 4), (6, 7, 5, 4, 3), (7, 5, 4, 3, 6), (5, 4, 3, 6, 7),
    (4, 3, 6, 7, 5), (3, 6, 7, 5, 4), (6, 7, 5, 4, 3), (7, 5, 4, 3, 6),
)

# Every 201-seed deal, both sides, as (seed, side, hand, queue).
SEED_SWEEP_DIGEST = "f9ed3252c065ff30512344a767876d6db54fd3a54a6033dd606e0d920ec6efc4"

_CARD_NAMES = None


def card_names():
    """The shipped id -> row name map the replay scenarios use."""
    global _CARD_NAMES
    if _CARD_NAMES is None:
        with open(GAMEDATA_PATH, encoding="utf-8") as stream:
            gamedata = json.load(stream)
        _CARD_NAMES = {int(card["id"]): card["name"]
                       for card in gamedata["items"]["spells"]
                       if card.get("id") is not None and card.get("name")}
    return _CARD_NAMES


def scenario(name):
    with open(os.path.join(DATA, name + "_scenario.json"), encoding="utf-8") as stream:
        return json.load(stream)


def frames(name):
    with gzip.open(os.path.join(DATA, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def decks_of(plan):
    names = card_names()
    return tuple(tuple(names[card["d"]] for card in plan["battle"]["deck%d" % side]["sp"])
                 for side in (0, 1))


def words_of(plan):
    return tuple(plan["battle"]["avatar%d" % side]["accountID.lo"] for side in (0, 1))


def reference_deal(plan):
    """The reference setup's deals: two player-data draws, then one draw a side.

    Returns each side's deck order and shuffle draw, and the random source
    after the deal.
    """
    decks = decks_of(plan)
    words = words_of(plan)
    random = BattleRandom(plan["rndSeed"])
    for _ in range(2):
        random.next(PLAYER_DATA_CHOICES)
    orders = []
    draws = []
    for side in (0, 1):
        draw = random.next(SHUFFLE_BOUND)
        cards = [MatchCard(name, 3) for name in decks[side]]
        orders.append(order(cards, draw + words[side]))
        draws.append(draw)
    return decks, words, orders, draws, random


def names_of(deck, indices):
    return [deck[index].name for index in indices]


class ReferenceDealProtocolTest(unittest.TestCase):
    """The replay setup: two player-data draws, then one shuffle draw a side."""

    def test_the_two_player_data_draws_come_before_the_shuffles(self):
        for name in RECORDINGS:
            plan = scenario(name)
            with self.subTest(recording=name):
                random = BattleRandom(plan["rndSeed"])
                for _ in range(2):
                    self.assertEqual(random.next(PLAYER_DATA_CHOICES), 0)
                for _ in range(2):
                    random.next(SHUFFLE_BOUND)
                self.assertEqual(random.state & 0xFFFFFFFF,
                                 frames(name)[0]["rng"],
                                 "the reference state after setup")

    def test_each_recording_frame_zero_is_the_reference_deal(self):
        for name in RECORDINGS:
            plan = scenario(name)
            expected = RECORDING_DEALS[name]
            decks, words, orders, draws, random = reference_deal(plan)
            first = frames(name)[0]
            with self.subTest(recording=name):
                self.assertEqual(plan["rndSeed"], expected["seed"])
                self.assertEqual(words, expected["words"])
                self.assertEqual(tuple(draws), expected["draws"])
                self.assertEqual(tuple(tuple(o) for o in orders), expected["orders"])
                self.assertEqual(random.state & 0xFFFFFFFF, first["rng"])
                for side in (0, 1):
                    self.assertEqual(list(orders[side][:4]),
                                     list(first["sides"][side]["hand"]),
                                     "%s side %d hand" % (name, side))
                    self.assertEqual(list(orders[side][4:]),
                                     list(first["sides"][side]["queue"]),
                                     "%s side %d queue" % (name, side))
                    self.assertEqual(sorted(orders[side]), list(range(8)))

    def test_the_knight_deck_maps_from_the_scenarios_item_ids(self):
        self.assertEqual(decks_of(scenario("knight")), (KNIGHT_DECK, KNIGHT_DECK))


class BattleSeedSweepTest(unittest.TestCase):
    """Seeds 0..200: the deal is one bounded draw a side, then the deck order."""

    def test_seeds_zero_to_two_hundred_deal_one_draw_a_side(self):
        rows = []
        for seed in range(201):
            battle = Battle(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=seed)
            random = BattleRandom(seed)
            for side in (0, 1):
                draw = random.next(SHUFFLE_BOUND)
                expected = order(battle.sides[side].deck, draw + side)
                hand = battle.sides[side].hand
                self.assertEqual(list(hand.slots), expected[:4],
                                 "seed %d side %d slots" % (seed, side))
                self.assertEqual(list(hand.queue), expected[4:],
                                 "seed %d side %d queue" % (seed, side))
                self.assertEqual(sorted(hand.slots + hand.queue), list(range(8)))
                rows.append((seed, side, tuple(hand.slots), tuple(hand.queue)))
            # The deal takes exactly the two shuffle draws, no more.
            self.assertEqual(battle.random.state, random.state, "seed %d" % seed)
        payload = repr(rows).encode("utf-8")
        self.assertEqual(hashlib.sha256(payload).hexdigest(), SEED_SWEEP_DIGEST)

    def test_a_seed_deals_the_same_hand_each_time_and_each_side_its_own_draw(self):
        for seed in (0, 1, 7, 1131, 200):
            first = Battle(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=seed)
            second = Battle(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=seed)
            with self.subTest(seed=seed):
                for side in (0, 1):
                    self.assertEqual(first.sides[side].hand.slots,
                                     second.sides[side].hand.slots)
                    self.assertEqual(first.sides[side].hand.queue,
                                     second.sides[side].hand.queue)
            # Side 1 is seeded with the second draw, not the first.
            random = BattleRandom(seed)
            first_draw = random.next(SHUFFLE_BOUND)
            second_draw = random.next(SHUFFLE_BOUND)
            deck = first.sides[1].deck
            self.assertEqual(list(first.sides[1].hand.slots),
                             order(deck, second_draw + 1)[:4])
            if first_draw != second_draw:
                self.assertNotEqual(list(first.sides[1].hand.slots),
                                    order(deck, first_draw + 1)[:4])


class ShuffleAlgorithmTest(unittest.TestCase):
    """DeckShuffle line for line: seeding, tempering, draws and modulo."""

    def plain(self, count=8):
        return [MatchCard("Card%d" % k, 3) for k in range(count)]

    def test_the_reference_orders(self):
        self.assertEqual(order(self.plain(), 270369), [5, 2, 1, 7, 6, 3, 0, 4])
        self.assertEqual(order(self.plain(), 67601921), [0, 4, 1, 3, 7, 2, 6, 5])

    def test_the_draws_that_compose_the_reference_order(self):
        # The draws the first four positions are picked with, bounds 8..5.
        generator = DeckShuffle(270369)
        self.assertEqual([generator.next(bound) for bound in (8, 7, 6, 5)],
                         [5, 2, 1, 4])
        generator = DeckShuffle(67601921)
        self.assertEqual([generator.next(bound) for bound in (8, 7, 6, 5)],
                         [0, 3, 0, 1])

    def test_order_draws_only_for_cards_that_are_not_forced(self):
        def draw_count(deck):
            class Counting(DeckShuffle):
                calls = 0

                def next(self, bound):
                    Counting.calls += 1
                    return super().next(bound)

            original = deck_shuffle_module.DeckShuffle
            deck_shuffle_module.DeckShuffle = Counting
            try:
                order(deck, 12345)
            finally:
                deck_shuffle_module.DeckShuffle = original
            return Counting.calls

        plain = self.plain()
        forced_two = [MatchCard("Card%d" % k, 3, force_to_starting_hand=k < 2)
                      for k in range(8)]
        forced_four = [MatchCard("Card%d" % k, 3, force_to_starting_hand=k < 4)
                       for k in range(8)]
        omitted_two = [MatchCard("Card%d" % k, 3, omit_from_starting_hand=k in (2, 6))
                       for k in range(8)]
        self.assertEqual(draw_count(plain), 8)
        self.assertEqual(draw_count(forced_two), 6)
        self.assertEqual(draw_count(forced_four), 4)
        # An omitted card returns to the rest and can be drawn after the four.
        self.assertEqual(draw_count(omitted_two), 8)

    def test_a_bound_below_one_draws_nothing(self):
        generator = DeckShuffle(5)
        words = list(generator.words)
        index = generator.index
        self.assertEqual(generator.next(0), 0)
        self.assertEqual(generator.next(-3), 0)
        self.assertEqual(generator.index, index)
        self.assertEqual(generator.words, words)

    def test_every_draw_is_below_its_bound_and_the_word_wraps(self):
        generator = DeckShuffle(123456)
        for step in range(624):
            for bound in (1, 2, 7, 8, 1000):
                value = generator.next(bound)
                self.assertGreaterEqual(value, 0)
                self.assertLess(value, bound)
        self.assertEqual(generator.index, 0)
        self.assertLess(generator.next(1000), 1000)

    def test_orders_are_permutations_for_two_hundred_seeds(self):
        deck = self.plain()
        for seed in range(200):
            result = order(deck, seed)
            self.assertEqual(sorted(result), list(range(8)), "seed %d" % seed)
            self.assertEqual(order(deck, seed), result, "seed %d is not deterministic" % seed)

    def test_a_null_deck_index_is_skipped(self):
        deck = self.plain()
        deck[3] = None
        result = order(deck, 270369)
        self.assertNotIn(3, result)
        self.assertEqual(len(result), 7)


class KnightCycleTest(unittest.TestCase):
    """The Knight recording's deal, and the cycle its frame 221 shows."""

    @classmethod
    def setUpClass(cls):
        cls.plan = scenario("knight")
        cls.decks, cls.words, cls.orders, cls.draws, _ = reference_deal(cls.plan)
        cls.frames = frames("knight")

    def dealt(self):
        hand = Hand()
        hand.deal(self.orders[0])
        return hand

    def test_the_deal_is_the_recorded_frame_zero(self):
        first = self.frames[0]["sides"][0]
        self.assertEqual(list(self.orders[0][:4]), first["hand"])
        self.assertEqual(list(self.orders[0][4:]), first["queue"])
        hand = self.dealt()
        self.assertEqual(hand.slots, [7, 1, 0, 2])
        self.assertEqual(hand.queue, [5, 4, 3, 6])
        self.assertEqual(hand.cooldown_ms, 0)

    def test_the_recorded_play_cycles_the_recorded_preview(self):
        hand = self.dealt()
        # Frame 220: slot 2 holds deck index 0 (the Knight), the preview is 5.
        self.assertEqual(hand.slots, [7, 1, 0, 2])
        self.assertEqual(hand.queue[0], 5)
        self.assertEqual(hand.remove_from_hand(2), 0)
        self.assertEqual(hand.slots, [7, 1, EMPTY, 2])
        self.assertEqual(hand.queue, [5, 4, 3, 6, 0])
        # The refill draws the preview into the emptied slot and restarts the
        # cooldown the recording shows at frame 221 (1000 ms).
        self.assertEqual(hand.refill(1000), 2)
        self.assertEqual(hand.slots, [7, 1, 5, 2])
        self.assertEqual(hand.queue, [4, 3, 6, 0])
        self.assertEqual(hand.cooldown_ms, 1000)
        frame = self.frames[221]["sides"][0]
        self.assertEqual(hand.slots, frame["hand"])
        self.assertEqual(hand.queue, frame["queue"])
        self.assertEqual(frame["refill_ms"], 1000)

    def test_the_battle_replays_the_recorded_hand_and_the_cycle(self):
        battle = Battle(decks=self.decks, levels=(1, 1), king_levels=(1, 1),
                        seed=self.plan["rndSeed"])
        for side in (0, 1):
            battle.sides[side].hand.deal(self.orders[side])
        for tick in range(221):
            if tick:
                battle.step()
            frame = self.frames[tick]
            for side in (0, 1):
                self.assertEqual(battle.sides[side].hand.slots,
                                 frame["sides"][side]["hand"],
                                 "tick %d side %d" % (tick, side))
                self.assertEqual(battle.sides[side].hand.queue,
                                 frame["sides"][side]["queue"],
                                 "tick %d side %d queue" % (tick, side))
        # The recorded command runs at tick 220; the step reaches frame 221.
        self.assertEqual(battle.tick, 220)
        self.assertTrue(battle.play_card(0, "Knight", 3499, 14500))
        battle.step()
        self.assertEqual(battle.tick, 221)
        frame = self.frames[221]["sides"][0]
        self.assertEqual(battle.sides[0].hand.slots, frame["hand"])
        self.assertEqual(battle.sides[0].hand.queue, frame["queue"])
        self.assertEqual(battle.sides[0].hand.cooldown_ms, frame["refill_ms"])
        self.assertEqual(battle.sides[0].elixir, frame["elixir"])

    def test_twenty_plays_pin_the_queue(self):
        hand = self.dealt()
        queues = []
        for _ in range(20):
            played = hand.slots[0]
            preview = hand.queue[0]
            self.assertEqual(hand.remove_from_hand(0), played)
            self.assertEqual(hand.queue[-1], played, "the played card is at the back")
            queues.append(tuple(hand.queue))
            self.assertEqual(hand.refill(0), 0)
            self.assertEqual(hand.slots[0], preview, "the refill draws the preview")
            self.assertEqual(tuple(hand.queue), queues[-1][1:])
        self.assertEqual(tuple(queues), KNIGHT_QUEUE_AFTER_TWENTY_PLAYS)

    def test_five_plays_return_the_hand_to_its_deal(self):
        hand = self.dealt()
        slots = list(hand.slots)
        queue = list(hand.queue)
        first = hand.slots[0]
        drawn = [first]
        for _ in range(5):
            hand.remove_from_hand(0)
            self.assertEqual(hand.refill(0), 0)
            drawn.append(hand.slots[0])
        # The played card is back after the other four cards, and the whole
        # eight-card deck has cycled: the hand is the deal again.
        self.assertEqual(drawn, [7, 5, 4, 3, 6, 7])
        self.assertEqual(hand.slots, slots)
        self.assertEqual(hand.queue, queue)
        self.assertIn(first, hand.slots)

    def test_remove_leaves_an_empty_or_out_of_range_slot_alone(self):
        hand = self.dealt()
        hand.remove_from_hand(0)
        self.assertEqual(hand.remove_from_hand(0), EMPTY)
        self.assertEqual(hand.remove_from_hand(-1), EMPTY)
        self.assertEqual(hand.remove_from_hand(4), EMPTY)
        self.assertEqual(hand.slots, [EMPTY, 1, 0, 2])
        self.assertEqual(hand.queue, [5, 4, 3, 6, 7])


class SetHandTest(unittest.TestCase):
    """Forcing slots: the queue keeps its cycle order, RNG untouched.

    Re-pinned 2026-12-01 for bridge G1 (ff77fc0, "set_hand keeps the existing
    queue order"): the queue used to be rebuilt in deck order. Now the cards
    already queued keep their order (minus the forced ones) and each slot card
    the forced hand displaced joins the back in slot order, as a played card
    would. ff77fc0 verified this against all six recording/side frame-0
    queues. Seed 1131 deals slots [3, 5, 7, 4] and queue [1, 2, 0, 6]; forcing
    deck indices 0-3 leaves queue [6] + displaced [5, 7, 4].
    """

    def test_forced_slots_keep_the_existing_queue_order(self):
        bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=1131)
        state = bridge.battle.random.state
        wanted = ["Knight", "Archer", "Goblins", "Giant"]
        self.assertEqual(bridge.battle.sides[0].hand.slots, [3, 5, 7, 4])
        self.assertEqual(bridge.battle.sides[0].hand.queue, [1, 2, 0, 6])
        self.assertTrue(bridge.set_hand(0, wanted))
        self.assertEqual(bridge.get_hand(0), wanted)
        # Was the deck's remaining order ["Minions", "Musketeer", "Fireball",
        # "Arrows"] before G1.
        self.assertEqual(bridge.get_queue(0),
                         ["Fireball", "Musketeer", "Arrows", "Minions"])
        self.assertEqual(bridge.battle.random.state, state,
                         "set_hand must not consume the battle's random source")
        self.assertEqual([card.name for card in bridge.battle.sides[0].deck],
                         list(KNIGHT_DECK))

    def test_forcing_the_same_four_twice_is_idempotent(self):
        bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=1131)
        wanted = ["Fireball", "Giant", "Knight", "Arrows"]
        self.assertTrue(bridge.set_hand(0, wanted))
        once = (list(bridge.get_hand(0)), list(bridge.get_queue(0)))
        self.assertTrue(bridge.set_hand(0, wanted))
        self.assertEqual((bridge.get_hand(0), bridge.get_queue(0)), once)

    def test_unknown_and_duplicate_cards_are_refused_unchanged(self):
        bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=1131)
        hand = list(bridge.get_hand(0))
        queue = list(bridge.get_queue(0))
        state = bridge.battle.random.state
        self.assertFalse(bridge.set_hand(0, ["Knight", "Archer", "Goblins", "HogRider"]))
        self.assertFalse(bridge.set_hand(0, ["Knight", "Knight", "Goblins", "Giant"]))
        with self.assertRaises(ValueError):
            bridge.set_hand(0, ["Knight", "Archer", "Goblins"])
        self.assertEqual(bridge.get_hand(0), hand)
        self.assertEqual(bridge.get_queue(0), queue)
        self.assertEqual(bridge.battle.random.state, state)

    def test_a_forced_hand_is_what_the_next_refill_reads(self):
        bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=1131)
        self.assertTrue(bridge.set_hand(0, ["Knight", "Archer", "Goblins", "Giant"]))
        self.assertTrue(bridge.note_played_card(0, "Knight"))
        battle = bridge.battle
        # G1 (ff77fc0) queue order, was [4, 5, 6, 7, 0] / Minions refill.
        self.assertEqual(battle.sides[0].hand.queue,
                         [6, 5, 7, 4, 0])
        battle.step()  # the cooldown is idle, so the preview refills at once
        self.assertEqual(bridge.get_hand(0),
                         ["Fireball", "Archer", "Goblins", "Giant"])
        self.assertEqual(battle.sides[0].hand.queue, [5, 7, 4, 0])


class BridgeInitialHandTest(unittest.TestCase):
    """The bridge's opening hand against each recording's frame 0."""

    def test_the_bridge_deals_the_order_of_its_two_seed_draws(self):
        # The current Battle seed path: one draw a side, seeded with draw+side.
        for seed in (0, 1131, 1):
            bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=seed)
            random = BattleRandom(seed)
            for side in (0, 1):
                draw = random.next(SHUFFLE_BOUND)
                deck = bridge.battle.sides[side].deck
                expected = order(deck, draw + side)
                self.assertEqual(bridge.get_hand(side), names_of(deck, expected[:4]))
                self.assertEqual(bridge.get_queue(side), names_of(deck, expected[4:]))

    def test_the_knight_bridge_hand_is_frame_zero(self):
        """``player_words`` reproduces the reference setup for the Knight deck."""
        plan = scenario("knight")
        decks = decks_of(plan)
        bridge = B.Bridge(decks=decks, seed=plan["rndSeed"],
                          player_words=words_of(plan))
        first = frames("knight")[0]
        for side in (0, 1):
            self.assertEqual(bridge.get_hand(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["hand"]))
            self.assertEqual(bridge.get_queue(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["queue"]))
        self.assertEqual(bridge.battle.random.state & 0xFFFFFFFF, first["rng"])

    def test_the_real_ladder_bridge_hand_is_frame_zero(self):
        """The pinned real-ladder setup: two draws, then draw + accountID.lo."""
        plan = scenario("real_ladder")
        decks = decks_of(plan)
        bridge = B.Bridge(decks=decks, seed=-1551160212,
                          player_words=(16271, 23073))
        first = frames("real_ladder")[0]
        for side in (0, 1):
            self.assertEqual(bridge.get_hand(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["hand"]))
            self.assertEqual(bridge.get_queue(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["queue"]))
        # The reference random state after the setup, 1638007943.
        self.assertEqual(bridge.battle.random.state & 0xFFFFFFFF, first["rng"])
        self.assertEqual(first["rng"], 1638007943)

    def test_the_scripted_ladder_bridge_is_frame_zero(self):
        """The scripted recording's zero words still take the two data draws."""
        plan = scenario("scripted_ladder")
        decks = decks_of(plan)
        bridge = B.Bridge(decks=decks, seed=1, player_words=(0, 0))
        first = frames("scripted_ladder")[0]
        for side in (0, 1):
            self.assertEqual(bridge.get_hand(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["hand"]))
            self.assertEqual(bridge.get_queue(side),
                             names_of(bridge.battle.sides[side].deck,
                                      first["sides"][side]["queue"]))
        self.assertEqual(bridge.battle.random.state & 0xFFFFFFFF, first["rng"])
        self.assertEqual(first["rng"], 3502570521)

    def test_the_bridge_random_state_is_after_two_shuffle_draws(self):
        plan = scenario("knight")
        bridge = B.Bridge(decks=(KNIGHT_DECK, KNIGHT_DECK), seed=plan["rndSeed"])
        random = BattleRandom(plan["rndSeed"])
        for _ in range(2):
            random.next(SHUFFLE_BOUND)
        self.assertEqual(bridge.battle.random.state, random.state)


if __name__ == "__main__":
    unittest.main()
