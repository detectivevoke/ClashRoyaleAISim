"""Economy and card-breadth invariants: costs, hands, elixir and the match clock.

Covers, as measurements against the shipped tables and the engine's own play
path:

* every card in ``gamedata.json`` that publishes a ``manaCost`` has a
  ``cost()`` equal to it, never 0 and never the 99 sentinel, and ``can_play``
  flips exactly at that cost;
* over 500 seeded battles the hand is always four distinct in-range slots and
  hand + queue is always exactly the deck's 8 indices (no card lost or
  duplicated), and a played card re-enters the hand on the fifth draw;
* the elixir rate is 1x for the first 120 s, 2x from 120 s and 3x from 240 s,
  that a cast on a boundary pays exactly ``cost * 10000`` and the following
  tick uses the new rate, and that ``Bridge.step`` with no opponent spends
  nothing;
* the match clock: unequal crowns end at 180 s, equal crowns enter overtime to
  300 s and then drain, and ``continue_after_end`` advances the simulation
  without changing the winner;
* an instant spell cycles a slot and is recorded in ``plays``, while an
  unaffordable or off-hand card neither cycles nor is recorded;
* the 8-card Hog Cycle deck's costs and a hash of the full shipped cost table.

Every test is deterministic.  The 500-battle hand sweep drives
``MatchSide.play`` and ``Hand.refill`` -- the exact calls ``Battle.step`` makes
-- directly, so the sweep is fast; one separate test drives the same cycle
through ``Battle.play_card``/``Battle.step``.

The rates follow the shipped Ladder row: 1x to 120 s, 2x to 240 s and 3x from
240 s, so the 180 s overtime start still pays 2x.
``test_reference_overtime_is_two_x_until_240_seconds`` pins that from
battle_timelines row Default (data version 16.635.8) and crforge Timeline.java
@ 1f4243c4aec474199ba83edc329b651686c350c6. A deck that
repeats a card name plays the copy that is in the hand: ``Battle._deck_index``
reads the hand before the deck, so that bug is a plain passing test now.
"""

import hashlib
import json
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim.battle import Battle, HOG_CYCLE_2_8, MAX_MANA, TICK_MS
from crsim.card_data import COST
from crsim.card_data_all import cost, resolve

GAMEDATA_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "crsim", "data", "legacy", "gamedata.json")

# Cards that publish a cost but cannot be placed by Battle.play_card: the four
# rows test_card_names.py documents as unspawnable, plus the Goblinstein row
# whose summon names a doctor row that is not shipped.
UNPLAYABLE = frozenset({
    "TriWizards", "SuperKnight", "SkeletonWarriors_SpookyChess",
    "GoblinRocketSilo", "Goblinstein",
})

# The pinned SHA-256 of the 142 (shipped name, cost()) rows, sorted.  It is the
# same digest as the shipped (name, manaCost) table; see the hash test.
SHIPPED_COST_TABLE_HASH = "fb32290a66c68cfc888321138c62978ddc127ad50854c15f7813b9e645c9f30a"
# Costs the real game changed after this 2023 catalogue (real game > the 2023
# dump; generate_card_data.py REAL_CARD_COST_OVERRIDES): Void (DarkMagic) was
# reworked to 5 elixir on 2026-08-04. cost() therefore hashes to its own pin.
REAL_COST_CHANGES = {"DarkMagic": (3, 5)}
ENGINE_COST_TABLE_HASH = "d8a035ba9642f2de209f29f070343cff21ed168467d37641539cee907b0309cc"
SHIPPED_CARD_COUNT = 146
SHIPPED_MANA_COST_COUNT = 142

# Phase boundaries in ticks (50 ms) and the regeneration a step at that tick
# adds, from MAX_MANA * 500000 // full_bar_ms.
PHASE_TICKS = ((0, 0, 178), (2400, 1, 357), (4800, 2, 537))


def shipped_cards():
    """Every named card in the shipped client catalogue."""
    with open(GAMEDATA_PATH, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    return [card for card in gamedata["items"]["spells"] if card.get("name")]


def playable_pool():
    """One shipped name per resolved row, excluding rows that cannot be placed."""
    pool = {}
    for card in shipped_cards():
        name = card["name"]
        if card.get("manaCost") is None or name in UNPLAYABLE:
            continue
        pool.setdefault(resolve(name), name)
    return sorted(pool.values())


def force_hand(side, indices):
    """Puts the given deck indices in the four slots and the rest in the queue."""
    side.hand.slots = list(indices)
    side.hand.queue = [k for k in range(len(side.deck)) if k not in indices]
    side.hand.cooldown_ms = 0


def align(battle, tick):
    """Moves a battle to an absolute tick, loading the timeline as a step would."""
    battle.tick = tick
    battle.time_ms = tick * TICK_MS
    battle.timeline.set_crowns_equal(battle.crowns_equal())
    battle.timeline.advance(tick)


def battle_at(tick):
    battle = Battle()
    align(battle, tick)
    return battle


def hand_problem(side):
    """None when the hand covers the deck exactly once, else a description."""
    hand = side.hand
    deck_len = len(side.deck)
    if len(hand.slots) != 4:
        return "hand has %d slots, not four" % (len(hand.slots),)
    held = [index for index in hand.slots if index >= 0]
    if len(held) != len(set(held)):
        return "duplicate slot indices %r" % (hand.slots,)
    indices = held + list(hand.queue)
    out_of_range = [index for index in indices if not 0 <= index < deck_len]
    if out_of_range:
        return "indices outside the %d-card deck: %r" % (deck_len, out_of_range)
    if sorted(indices) != list(range(deck_len)):
        return "hand+queue %r is not the deck %r" % (indices, list(range(deck_len)))
    return None


def kill_princess(battle, side):
    princess = [unit for unit in battle.units
                if unit.side == side and unit.kind == "princess"
                and unit.slot == "left"][0]
    battle.on_death(princess)


class ShippedCostBreadthTest(unittest.TestCase):
    """Task 1: cost() and can_play over every card that publishes a manaCost."""

    @classmethod
    def setUpClass(cls):
        cls.cards = shipped_cards()
        cls.costed = [card for card in cls.cards if card.get("manaCost") is not None]

    def test_every_shipped_card_cost_matches_the_shipped_mana_cost(self):
        self.assertEqual(len(self.cards), SHIPPED_CARD_COUNT)
        self.assertEqual(len(self.costed), SHIPPED_MANA_COST_COUNT)
        # The four costless rows are tower-loadout cards, not playable cards.
        self.assertEqual(
            sorted(card["name"] for card in self.cards
                   if card.get("manaCost") is None),
            ["King_CannonTowers", "King_ChefTowers", "King_KnifeTowers",
             "King_PrincessTowers"])
        for card in self.costed:
            name = card["name"]
            value = cost(name)
            old, new = REAL_COST_CHANGES.get(name, (card["manaCost"], card["manaCost"]))
            self.assertEqual(card["manaCost"], old, name)
            self.assertEqual(value, new, name)
            self.assertNotIn(value, (0, 99), "%s is priced at %d" % (name, value))

    def test_can_play_flips_exactly_at_the_card_cost(self):
        failures = []
        for card in self.costed:
            name = card["name"]
            value = cost(name)
            if name == "MergeMaiden":
                # The Spirit Empress plays the option the elixir held reaches: 6 mounted,
                # else 3 on foot (card_effects.spirit_empress_option), and play_card
                # charges that. can_play follows it since fuzz S4 (2026-12-02), so the
                # flip is at the cheapest option, 3, not the catalogue's 6.
                value = 3
            battle = Battle(decks=((name,) * 8, ("Knight",) * 8), seed=0xC0DE)
            force_hand(battle.sides[0], [0, 1, 2, 3])
            battle.sides[0].elixir = (value - 1) * 10000
            below = battle.can_play(0, name)
            battle.sides[0].elixir = value * 10000
            at_cost = battle.can_play(0, name)
            if below or not at_cost:
                failures.append((name, value, below, at_cost))
        self.assertEqual(failures, [],
                         "can_play did not flip at cost (name, cost, below, at): %r"
                         % (failures[:10],))


class ShippedCostTableHashTest(unittest.TestCase):
    """Task 6: pin the whole shipped cost table, not just the Hog Cycle deck."""

    def test_full_shipped_cost_table_hash_is_pinned(self):
        rows = sorted((card["name"], cost(card["name"]))
                      for card in shipped_cards()
                      if card.get("manaCost") is not None)
        self.assertEqual(len(rows), SHIPPED_MANA_COST_COUNT)
        payload = json.dumps(rows, separators=(",", ":"), sort_keys=True).encode("utf-8")
        self.assertEqual(hashlib.sha256(payload).hexdigest(), ENGINE_COST_TABLE_HASH)

        shipped = sorted((card["name"], card["manaCost"])
                         for card in shipped_cards()
                         if card.get("manaCost") is not None)
        shipped_payload = json.dumps(shipped, separators=(",", ":"),
                                     sort_keys=True).encode("utf-8")
        self.assertEqual(hashlib.sha256(shipped_payload).hexdigest(),
                         SHIPPED_COST_TABLE_HASH)
        # cost() differs from the shipped table only by the real-game changes.
        self.assertEqual(
            [(name, (paid, ours)) for (name, paid), (_, ours) in zip(shipped, rows)
             if paid != ours],
            sorted(REAL_COST_CHANGES.items()),
            "cost() has diverged from the shipped manaCost table")


class HogCycleCostTest(unittest.TestCase):
    """Task 6: the 2.8 Hog Cycle deck's eight costs and their sum."""

    def test_hog_cycle_deck_costs_are_pinned(self):
        self.assertEqual(
            HOG_CYCLE_2_8,
            ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton",
             "Cannon", "FireballSpell", "LogProjectileRolling"))
        battle = Battle()
        engine_costs = [battle._cost(name) for name in HOG_CYCLE_2_8]
        self.assertEqual(engine_costs, [4, 3, 4, 1, 1, 3, 4, 2])
        self.assertEqual(sum(engine_costs), 22)
        self.assertEqual([card.cost for card in battle.sides[0].deck], engine_costs)
        self.assertEqual([COST[name] for name in HOG_CYCLE_2_8], engine_costs)


class HandDeckInvariantTest(unittest.TestCase):
    """Task 2: four slots, the deck multiset, and the five-card return."""

    CYCLES = 12

    def test_500_seeded_battles_never_lose_or_duplicate_a_deck_card(self):
        rng = random.Random(0x5EED5EED)
        pool = playable_pool()
        self.assertGreaterEqual(len(pool), 100)

        for number in range(500):
            deck0 = tuple(rng.sample(pool, 8))
            deck1 = tuple(rng.sample(pool, 8))
            battle = Battle(decks=(deck0, deck1), seed=0xB00000 + number)
            pending = [{}, {}]
            draws = [0, 0]

            for side_index in (0, 1):
                side = battle.sides[side_index]
                side.elixir = 100000
                problem = hand_problem(side)
                if problem is not None:
                    self.fail("battle %d side %d deal: %s"
                              % (number, side_index, problem))

            for cycle in range(self.CYCLES):
                for side_index in (0, 1):
                    side = battle.sides[side_index]
                    side.elixir = 100000
                    hand = side.hand
                    if any(index < 0 for index in hand.slots):
                        self.fail("battle %d side %d cycle %d: a slot was empty "
                                  "before the play: %r"
                                  % (number, side_index, cycle, hand.slots))
                    slot = cycle % 4
                    index = hand.slots[slot]
                    if index in pending[side_index]:
                        self.fail("battle %d side %d: index %d played again before "
                                  "it returned" % (number, side_index, index))
                    pending[side_index][index] = draws[side_index]

                    side.play(index)
                    problem = hand_problem(side)
                    if problem is not None:
                        self.fail("battle %d side %d after play: %s"
                                  % (number, side_index, problem))
                    self.assertEqual(hand.queue[-1], index,
                                     "play did not append the card to the queue")
                    self.assertEqual(len(hand.queue), 5,
                                     "a play must leave four cards ahead of the played one")

                    refilled = hand.refill(0)
                    self.assertEqual(refilled, slot,
                                     "refill filled %r, not the played slot %r"
                                     % (refilled, slot))
                    drawn = hand.slots[refilled]
                    position = draws[side_index]
                    draws[side_index] += 1
                    if drawn in pending[side_index]:
                        played_at = pending[side_index].pop(drawn)
                        self.assertEqual(
                            position, played_at + 4,
                            "battle %d side %d: deck index %d returned on draw %d "
                            "after being played at draw count %d, not five cards later"
                            % (number, side_index, drawn, position, played_at))
                    problem = hand_problem(side)
                    if problem is not None:
                        self.fail("battle %d side %d after refill: %s"
                                  % (number, side_index, problem))

            # Drain what is still in flight: every card played above must come
            # back on the fifth draw, with no card left pending.
            for side_index in (0, 1):
                side = battle.sides[side_index]
                while pending[side_index]:
                    side.elixir = 100000
                    hand = side.hand
                    index = hand.slots[0]
                    if index in pending[side_index]:
                        self.fail("battle %d side %d drained index %d before it "
                                  "returned" % (number, side_index, index))
                    side.play(index)
                    problem = hand_problem(side)
                    if problem is not None:
                        self.fail("battle %d side %d drain play: %s"
                                  % (number, side_index, problem))
                    refilled = hand.refill(0)
                    self.assertEqual(refilled, 0)
                    drawn = hand.slots[refilled]
                    position = draws[side_index]
                    draws[side_index] += 1
                    if drawn in pending[side_index]:
                        played_at = pending[side_index].pop(drawn)
                        self.assertEqual(
                            position, played_at + 4,
                            "battle %d side %d: deck index %d returned on draw %d "
                            "after being played at draw count %d, not five cards later"
                            % (number, side_index, drawn, position, played_at))
                    problem = hand_problem(side)
                    if problem is not None:
                        self.fail("battle %d side %d drain refill: %s"
                                  % (number, side_index, problem))
                self.assertEqual(pending[side_index], {})
                self.assertEqual(
                    tuple(card.name for card in side.deck),
                    deck0 if side_index == 0 else deck1,
                    "the deck itself changed during the battle")

    def test_a_battle_tick_refills_the_played_slot_without_losing_a_card(self):
        battle = Battle()
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [0, 1, 2, 3])
        self.assertIsNone(hand_problem(side))

        first = side.hand.slots[0]
        name = side.deck[first].name
        self.assertTrue(battle.play_card(0, name, 3500, 10000))
        self.assertEqual(side.hand.slots[0], -1)
        self.assertEqual(len(side.hand.queue), 5)
        self.assertEqual(side.hand.queue[-1], first)
        self.assertIsNone(hand_problem(side))

        # The cooldown is idle, so the first tick fills the slot.
        ticks = 0
        while side.hand.slots[0] == -1:
            battle.step()
            ticks += 1
            self.assertLess(ticks, 60)
            self.assertIsNone(hand_problem(side))
        self.assertEqual(ticks, 1)

        draws = [side.hand.slots[0]]
        for _ in range(4):
            index = side.hand.slots[0]
            card = side.deck[index].name
            side.elixir = 100000
            self.assertTrue(battle.play_card(0, card, 3500, 10000))
            self.assertIsNone(hand_problem(side))
            ticks = 0
            while side.hand.slots[0] == -1:
                battle.step()
                ticks += 1
                self.assertLess(ticks, 60)
                self.assertIsNone(hand_problem(side))
            draws.append(side.hand.slots[0])

        self.assertEqual(draws.index(first), 4,
                         "the first card returned on draw %d, not the fifth"
                         % (draws.index(first) + 1,))
        self.assertIsNone(hand_problem(side))
        self.assertEqual(sorted(side.hand.slots + side.hand.queue),
                         [0, 1, 2, 3, 4, 5, 6, 7])


class ElixirRateBreadthTest(unittest.TestCase):
    """Task 3: rates, boundary casts, exact spending and a passive Bridge."""

    def _gain(self, tick):
        battle = battle_at(tick)
        battle.sides[0].elixir = 10000
        battle.sides[1].elixir = 10000
        battle.step()
        return battle, battle.sides[0].elixir - 10000, battle.sides[1].elixir - 10000

    def test_rate_is_one_x_for_the_first_120_seconds(self):
        for tick in (0, 600, 2399):
            battle, gain, other = self._gain(tick)
            self.assertEqual(battle.timeline.rate, 0, "tick %d" % tick)
            self.assertEqual(gain, 178, "tick %d" % tick)
            self.assertEqual(other, 178, "tick %d" % tick)

    def test_rate_is_two_x_from_120_seconds(self):
        for tick in (2400, 3000, 4799):
            battle, gain, other = self._gain(tick)
            self.assertEqual(battle.timeline.rate, 1, "tick %d" % tick)
            self.assertEqual(gain, 357, "tick %d" % tick)
            self.assertEqual(other, 357, "tick %d" % tick)

    def test_rate_is_three_x_from_240_seconds(self):
        for tick in (4800, 5400, 5999):
            battle, gain, other = self._gain(tick)
            self.assertEqual(battle.timeline.rate, 2, "tick %d" % tick)
            self.assertEqual(gain, 537, "tick %d" % tick)
            self.assertEqual(other, 537, "tick %d" % tick)

    def test_overtime_before_240s_is_pinned_at_two_x(self):
        """KNOWN DIVERGENCE: the 180-240 s overtime runs at 2x, not 3x.

        DEFAULT_TIMELINE.rate_lengths is [120, 120, 60], so the rate index only
        reaches 2 at 240 s even though section 2 (overtime) starts at 180 s.
        This pins what the engine does today; the spec test below is expected
        to fail until the timeline row or its reading is fixed.
        """
        battle, gain, _ = self._gain(3600)  # 180 s
        self.assertTrue(battle.timeline.overtime())
        self.assertEqual(battle.timeline.rate, 1)
        self.assertEqual(gain, 357)

    def test_reference_overtime_is_two_x_until_240_seconds(self):
        """The Default row puts 3x at 240 s, not at the 180 s overtime start.

        crforge core/src/main/java/org/crforge/core/battle/match/Timeline.java @
        1f4243c4aec474199ba83edc329b651686c350c6 reads the rate lengths from the
        Ladder game mode's battle_timelines row, Default (shipped data version
        16.635.8): ElixirRateLength 120,120,60 with SectionLength 180,120. Its
        TimelineTest pins 2x at tick 2400 (120 s) and 3x at tick 4800 (240 s),
        so overtime at 180 s is 2x and 3x starts at 240 s and holds through the
        300 s tiebreaker.
        """
        for tick, rate, gain in (
                (3600, 1, 357),   # 180.00 s, overtime starts at 2x
                (4799, 1, 357),   # 239.95 s, still overtime at 2x
                (4800, 2, 537),   # 240.00 s, 3x starts
                (6000, 2, 537)):  # 300.00 s, the tiebreaker keeps 3x
            battle, left, right = self._gain(tick)
            self.assertTrue(battle.timeline.overtime(), "tick %d" % tick)
            self.assertEqual(battle.timeline.rate, rate, "tick %d" % tick)
            self.assertEqual(left, gain, "tick %d" % tick)
            self.assertEqual(right, gain, "tick %d side 1" % tick)

    def test_a_cast_at_each_phase_boundary_pays_cost_and_keeps_the_new_rate(self):
        # (tick, phase, regeneration the following tick should use)
        for tick, rate, expected_gain in PHASE_TICKS:
            battle = battle_at(tick)
            self.assertEqual(battle.timeline.rate, rate, "tick %d" % tick)
            side = battle.sides[0]
            side.elixir = 100000
            force_hand(side, [0, 1, 2, 3])
            name = side.deck[side.hand.slots[0]].name
            value = battle._cost(name)

            spent_before = side.spent
            elixir_before = side.elixir
            self.assertTrue(battle.play_card(0, name, 3500, 10000), "tick %d" % tick)
            self.assertEqual(side.spent - spent_before, value * 10000,
                             "tick %d" % tick)
            self.assertEqual(elixir_before - side.elixir, value * 10000,
                             "tick %d" % tick)

            after_play = side.elixir
            battle.step()
            self.assertEqual(side.elixir - after_play, expected_gain,
                             "tick %d used the wrong post-boundary rate" % tick)

    def test_spending_is_exact_to_the_ten_thousandth(self):
        # (elixir held, expected elixir left); a fractional elixir remainder
        # must survive a whole-elixir affordability check untouched.
        for held, expected_left in ((49999, 9999), (40000, 0)):
            battle = battle_at(0)
            side = battle.sides[0]
            side.elixir = held
            force_hand(side, [0, 1, 2, 3])
            name = side.deck[side.hand.slots[0]].name
            value = battle._cost(name)
            self.assertTrue(battle.play_card(0, name, 3500, 10000))
            self.assertEqual(side.elixir, expected_left)
            self.assertEqual(side.spent, value * 10000)

    def test_bridge_step_with_no_opponent_spends_nothing(self):
        bridge = B.Bridge()
        starts = [bridge.battle.sides[side].elixir for side in (0, 1)]
        bridge.step(200)
        for side_index in (0, 1):
            side = bridge.battle.sides[side_index]
            self.assertEqual(side.spent, 0)
            self.assertEqual(side.elixir, starts[side_index] + 200 * 178)
            self.assertLessEqual(side.elixir, MAX_MANA * 10000)
        self.assertEqual(bridge.battle.plays, [])
        self.assertEqual(
            [unit for unit in bridge.battle.units
             if unit.kind not in ("king", "princess")], [])


class MatchClockBreadthTest(unittest.TestCase):
    """Task 4: the 180 s decision, overtime to 300 s, and the drain."""

    def test_unequal_crowns_end_at_180_seconds_for_the_leading_side(self):
        for leading, loser in ((0, 1), (1, 0)):
            battle = Battle()
            kill_princess(battle, loser)
            self.assertFalse(battle.game_over)
            self.assertIsNone(battle.winner)
            align(battle, 3600)
            battle.step()
            self.assertTrue(battle.game_over)
            self.assertEqual(battle.winner, leading)
            self.assertEqual(battle.crowns(leading), 1)
            self.assertEqual(battle.crowns(loser), 0)

    def test_unequal_crowns_do_not_end_before_180_seconds(self):
        battle = Battle()
        kill_princess(battle, 1)
        align(battle, 3599)
        battle.step()
        self.assertFalse(battle.game_over)
        self.assertIsNone(battle.winner)
        battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

    def test_equal_crowns_enter_overtime_at_180_seconds(self):
        battle = Battle()
        align(battle, 3600)
        battle.step()
        self.assertFalse(battle.game_over)
        self.assertIsNone(battle.winner)
        self.assertTrue(battle.timeline.overtime())
        self.assertFalse(battle.tiebreaker)

    def test_equal_crowns_reach_300_seconds_then_the_tiebreaker_drains(self):
        battle = Battle()
        # Re-pinned: an equal board now draws on the tiebreaker's first drain
        # step (crforge lowestTied); side 1's left princess 1 HP lower keeps
        # it draining. The end is then side 0's win by the crown.
        [u for u in battle.units if u.side == 1 and u.slot == "left"][0].hp.hit_points -= 1
        align(battle, 5999)  # 299.95 s
        battle.step()
        self.assertFalse(battle.game_over)
        self.assertIsNone(battle.winner)
        self.assertFalse(battle.tiebreaker)

        before = battle.lowest_tower()
        battle.step()  # 300.00 s
        self.assertFalse(battle.game_over)
        self.assertIsNone(battle.winner)
        self.assertTrue(battle.tiebreaker)
        self.assertLess(battle.lowest_tower(), before)

        for _ in range(400):
            battle.step()
            if battle.game_over:
                break
        self.assertTrue(battle.game_over)
        # Was None (both kings drained down together, a 3-3 draw); the lower
        # princess now falls first and decides it (the equal-board draw is
        # test_overtime_breadth's).
        self.assertEqual(battle.winner, 0)

    def test_continue_after_end_advances_but_keeps_the_winner(self):
        battle = Battle()
        kill_princess(battle, 1)
        align(battle, 3600)
        battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        tick = battle.tick
        moment = battle.time_ms

        battle.step()  # the default refuses to simulate an ended match
        self.assertEqual(battle.tick, tick)
        self.assertEqual(battle.time_ms, moment)
        self.assertEqual(battle.winner, 0)

        battle.step(continue_after_end=True)
        self.assertEqual(battle.tick, tick + 1)
        self.assertEqual(battle.time_ms, moment + TICK_MS)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        for _ in range(5):
            battle.step(continue_after_end=True)
        self.assertEqual(battle.winner, 0)


class CycleBreadthTest(unittest.TestCase):
    """Task 5: an instant spell cycles; refused plays do nothing."""

    DECK = ("Zap", "Knight", "Archer", "Giant", "Cannon", "Skeleton",
            "Arrows", "Musketeer")

    def test_an_instant_spell_cycles_and_is_recorded_in_plays(self):
        battle = Battle(decks=(self.DECK, self.DECK), seed=0x5A17)
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [0, 1, 2, 3])
        value = battle._cost("Zap")

        before = list(battle.plays)
        # Aimed at a tile centre: play_card places through deploy_mask, which
        # lands a spell on its clamped tile centre (raw (9000, 24000) became
        # (9500, 24500) in plays and pending_spells).
        self.assertTrue(battle.play_card(0, "Zap", 9500, 24500))
        self.assertEqual(len(battle.plays), len(before) + 1)
        self.assertEqual(battle.plays[-1], (0, 0, "Zap", 9500, 24500))
        self.assertEqual(side.hand.slots[0], -1)
        self.assertEqual(side.hand.queue[-1], 0)
        self.assertEqual(len(side.hand.queue), 5)
        self.assertEqual(side.spent, value * 10000)
        self.assertEqual(side.elixir, 100000 - value * 10000)
        self.assertEqual(battle.pending_spells, [(0, 0, "Zap", 9500, 24500)])

        battle.step()
        self.assertEqual(battle.pending_spells, [])
        self.assertIsNone(hand_problem(side))

    def test_unaffordable_and_off_hand_cards_do_not_cycle_or_record(self):
        battle = Battle(decks=(self.DECK, self.DECK), seed=0x5A18)
        side = battle.sides[0]
        side.elixir = 100000
        force_hand(side, [0, 1, 2, 3])

        off_hand = side.deck[4].name  # Cannon is in the queue, not the hand
        self.assertEqual(off_hand, "Cannon")
        plays = list(battle.plays)
        slots = list(side.hand.slots)
        queue = list(side.hand.queue)
        self.assertFalse(battle.can_play(0, off_hand))
        self.assertFalse(battle.play_card(0, off_hand, 3500, 10000))
        self.assertEqual(battle.plays, plays)
        self.assertEqual(side.hand.slots, slots)
        self.assertEqual(side.hand.queue, queue)
        self.assertEqual(side.spent, 0)

        side.elixir = (battle._cost("Zap") - 1) * 10000
        repeated_slots = list(side.hand.slots)
        repeated_queue = list(side.hand.queue)
        self.assertFalse(battle.can_play(0, "Zap"))
        self.assertFalse(battle.play_card(0, "Zap", 9500, 24500))
        self.assertEqual(battle.plays, plays)
        self.assertEqual(side.hand.slots, repeated_slots)
        self.assertEqual(side.hand.queue, repeated_queue)
        self.assertEqual(side.spent, 0)


class DeckDuplicateSlotTest(unittest.TestCase):
    """A deck that repeats a card's name plays the copy that is in the hand."""

    def test_a_card_in_hand_is_playable_even_if_the_deck_repeats_its_name(self):
        """Battle._deck_index reads the hand before the deck.

        With a deck of eight Knights and deck index 4 dealt into slot 0,
        can_play and play_card used to look at deck index 0, find it queued and
        refuse the play.  The hand-aware lookup resolves the copy in slot 0, so
        the play lands and cycles that slot.
        """
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), seed=1)
        side = battle.sides[0]
        side.elixir = 100000
        side.hand.slots = [4, 1, 2, 3]
        side.hand.queue = [0, 5, 6, 7]
        self.assertTrue(battle.can_play(0, "Knight"))
        self.assertTrue(battle.play_card(0, "Knight", 3500, 10000))
        self.assertEqual(side.hand.slots, [-1, 1, 2, 3])
        self.assertEqual(side.hand.queue[-1], 4)


if __name__ == "__main__":
    unittest.main()
