# Pinned to crforge's Ladder battle timeline and its clock tests:
#   core/src/main/java/org/crforge/core/battle/match/Timeline.java
#   core/src/main/java/org/crforge/core/battle/match/BattleTimeline.java
#   core/src/test/java/org/crforge/core/battle/match/TimelineTest.java
#   core/src/test/java/org/crforge/core/battle/match/MatchSideTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
#
# The row is battle_timelines row "Default" (the row Ladder's game_modes record
# names: BattleTimeline=Default), data version 16.635.8, content_sha
# 062a11e0500c03cc041f123413b1ef1846b539a4:
#
#   ElixirRateLength      120, 120, 60   (seconds)
#   ElixirFullBarMS       28000, 14000, 9300
#   SectionLength         180, 120       (seconds: Normal then Overtime)
#   SectionType           Normal, Overtime
#
# So the rates are 1x for 0-120 s, 2x for 120-240 s and 3x from 240 s on.
# Overtime starts at 180 s but does not itself raise the rate: the row's
# ElixirRateLength moves the index at 120 s and 240 s, and crforge's
# TimelineTest pins 2x at tick 2400 and 3x at tick 4800 ("2x on 2400 and 3x on
# 4800", crforge's docs/battle-core-tests.md at the commit above). The 3x phase lasts to
# the end, so the 300 s tiebreaker also pays 3x.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, MAX_MANA, TICK_MS
from crsim.timeline import DEFAULT_TIMELINE, Timeline

# The per-tick elixir a side adds, as crforge's MatchSideTest computes it:
# MAX_MANA * 500000 // ElixirFullBarMS, in ten-thousandths of elixir.
GAIN = tuple(MAX_MANA * 500000 // bar for bar in DEFAULT_TIMELINE.full_bar_ms)

# (tick, rate index, per-tick gain, overtime). 119.95 s is tick 2399, 120 s is
# 2400, and so on; every candidate boundary is covered on both sides, and the
# last entries cover the tiebreaker past 300 s.
BOUNDARIES = (
    (0, 0, GAIN[0], False),        # 0.00 s
    (2399, 0, GAIN[0], False),     # 119.95 s
    (2400, 1, GAIN[1], False),     # 120.00 s
    (3599, 1, GAIN[1], False),     # 179.95 s
    (3600, 1, GAIN[1], True),      # 180.00 s, overtime starts at 2x
    (4799, 1, GAIN[1], True),      # 239.95 s
    (4800, 2, GAIN[2], True),      # 240.00 s, 3x starts
    (5999, 2, GAIN[2], True),      # 299.95 s
    (6000, 2, GAIN[2], True),      # 300.00 s, tiebreaker starts
    (6019, 2, GAIN[2], True),      # 300.95 s
    (9000, 2, GAIN[2], True),      # 450.00 s, the tiebreaker's rate
)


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


def _unequal(battle):
    """Side 1's left princess 1 HP lower: the tiebreaker is not lowestTied."""
    [u for u in battle.units if u.side == 1 and u.kind == "princess"
     and u.slot == "left"][0].hp.hit_points -= 1
    return battle


def force_hand(side, indices):
    """Puts the given deck indices in the four slots and the rest in the queue."""
    side.hand.slots = list(indices)
    side.hand.queue = [k for k in range(len(side.deck)) if k not in indices]
    side.hand.cooldown_ms = 0


class DefaultRowTest(unittest.TestCase):
    """The port's default row is the shipped Default row, value for value."""

    def test_row_matches_the_shipped_default_timeline(self):
        self.assertEqual(DEFAULT_TIMELINE.name, "Default")
        self.assertEqual(DEFAULT_TIMELINE.starting_elixir, 6)
        self.assertEqual(DEFAULT_TIMELINE.rate_lengths, [120, 120, 60])
        self.assertEqual(DEFAULT_TIMELINE.full_bar_ms, [28000, 14000, 9300])
        self.assertEqual(DEFAULT_TIMELINE.section_lengths, [180, 120])
        self.assertEqual(DEFAULT_TIMELINE.cooldown_lengths, [120, 120, 60])
        self.assertEqual(DEFAULT_TIMELINE.cooldown_ms, [1000, 500, 350])

    def test_rate_lengths_sum_to_the_three_minute_regular_and_overtime_clock(self):
        # The clock's sections end at 180 s and 300 s; the rate phases end at
        # 120 s, 240 s and 300 s. They are different boundaries.
        section_end = sum(DEFAULT_TIMELINE.section_lengths)
        rate_end = sum(DEFAULT_TIMELINE.rate_lengths)
        self.assertEqual(section_end, 300)
        self.assertEqual(rate_end, 300)
        self.assertEqual(DEFAULT_TIMELINE.rate_lengths[0], 120)
        self.assertEqual(DEFAULT_TIMELINE.rate_lengths[0] +
                         DEFAULT_TIMELINE.rate_lengths[1], 240)


class StartingElixirTest(unittest.TestCase):
    """The real game's starting elixir, reconciled (docs/REAL_GAME_MECHANICS.md E1).

    Wikipedia and the Fandom wiki say 5: that is the 2016-17 client's globals
    START_MANA=5 (apk 1.7.0 and 2.2.1 csv_logic/globals.csv; 2.2.1 also adds
    LOGIC_BATTLE_START_COOLDOWN=3500). The live client reads the game mode's battle
    timeline instead: row "Default" has StartingElixir 6 in every RoyaleAPI
    cr-api-data dump from 2020-02-11 to 2023-10-18 and in crforge's 16.635.8 tables
    (BattleRecords.java:270), while its DoubleElixir/TripleElixir rows keep 0, the
    wiki's "0 in increased-production modes". Elixir is produced from the first tick,
    through the 4500 ms start cooldown, so the first deployable moment holds 7.60.
    A pinned invariant: the engine already did this; the test keeps it from moving.
    """

    def test_six_at_the_start(self):
        battle = Battle()
        self.assertEqual(DEFAULT_TIMELINE.starting_elixir, 6)
        self.assertEqual(battle.sides[0].elixir, 6 * 10000)
        self.assertEqual(battle.whole_elixir(0), 6)

    def test_seven_at_the_first_deployable_tick(self):
        from crsim.battle import START_COOLDOWN_MS
        battle = Battle()
        open_tick = START_COOLDOWN_MS // TICK_MS
        self.assertEqual(open_tick, 90)
        for _ in range(open_tick):
            battle.step()
        # Production runs through the start cooldown: 90 steps of 178.
        self.assertEqual(battle.sides[0].elixir, 6 * 10000 + open_tick * GAIN[0])
        self.assertEqual(battle.whole_elixir(0), 7)


class TimelineRateBoundaryTest(unittest.TestCase):
    """The rate index and the full bar on every boundary tick."""

    def test_rate_and_full_bar_on_every_boundary(self):
        for tick, rate, gain, overtime in BOUNDARIES:
            timeline = Timeline(DEFAULT_TIMELINE)
            timeline.advance(tick)
            self.assertEqual(timeline.rate, rate, "tick %d" % tick)
            self.assertEqual(timeline.full_bar_ms, DEFAULT_TIMELINE.full_bar_ms[rate],
                             "tick %d" % tick)
            self.assertEqual(timeline.overtime(), overtime, "tick %d" % tick)

    def test_advancing_one_tick_at_a_time_steps_exactly_on_the_boundary(self):
        timeline = Timeline(DEFAULT_TIMELINE)
        seen = {}
        for tick in range(0, 6001):
            timeline.advance(tick)
            if tick in (2399, 2400, 4799, 4800):
                seen[tick] = timeline.rate
        self.assertEqual(seen, {2399: 0, 2400: 1, 4799: 1, 4800: 2})

    def test_overtime_start_does_not_move_the_rate(self):
        # The row, not the section type, sets the rate. Overtime at 180 s is
        # still the second rate; 3x arrives at 240 s.
        timeline = Timeline(DEFAULT_TIMELINE)
        timeline.advance(3600)
        self.assertTrue(timeline.overtime())
        self.assertEqual(timeline.rate, 1)
        timeline.advance(4799)
        self.assertEqual(timeline.rate, 1)
        timeline.advance(4800)
        self.assertEqual(timeline.rate, 2)


class BattleRateBoundaryTest(unittest.TestCase):
    """The match pays the boundary tick's rate, both sides alike."""

    def _gain(self, tick):
        battle = battle_at(tick)
        battle.sides[0].elixir = 10000
        battle.sides[1].elixir = 10000
        battle.step()
        return (battle,
                battle.sides[0].elixir - 10000,
                battle.sides[1].elixir - 10000)

    def test_per_tick_elixir_on_every_boundary(self):
        self.assertEqual(GAIN, (178, 357, 537))
        for tick, rate, gain, overtime in BOUNDARIES:
            battle, left, right = self._gain(tick)
            self.assertEqual(battle.timeline.rate, rate, "tick %d" % tick)
            self.assertEqual(left, gain, "tick %d" % tick)
            self.assertEqual(right, gain, "tick %d side 1" % tick)
            self.assertEqual(battle.timeline.overtime(), overtime, "tick %d" % tick)

    def test_a_cast_on_the_boundary_tick_keeps_that_ticks_rate(self):
        # (boundary tick, rate after the cast, the next tick's gain).
        for tick, rate, gain in ((0, 0, GAIN[0]), (2400, 1, GAIN[1]),
                                 (3600, 1, GAIN[1]), (4800, 2, GAIN[2]),
                                 (6000, 2, GAIN[2])):
            battle = battle_at(tick)
            side = battle.sides[0]
            side.elixir = 100000
            force_hand(side, [0, 1, 2, 3])
            name = side.deck[side.hand.slots[0]].name
            cost = battle._cost(name)
            self.assertTrue(battle.play_card(0, name, 3500, 10000),
                            "tick %d refused the cast" % tick)
            self.assertEqual(side.elixir, 100000 - cost * 10000, "tick %d" % tick)

            after_play = side.elixir
            battle.step()
            self.assertEqual(battle.timeline.rate, rate, "tick %d" % tick)
            self.assertEqual(side.elixir - after_play, gain, "tick %d" % tick)

    def test_a_cast_just_before_a_boundary_pays_the_new_rate_on_the_tick_after(self):
        # A step pays the rate of the tick it starts on. A cast on tick B-1 is
        # paid at the old rate on that step; the next step, tick B, pays the new
        # rate: 2x at 120 s and 3x at 240 s, while 180 s and 300 s change the
        # section, not the rate.
        for boundary, before_rate, before_gain, after_rate, after_gain in (
                (2400, 0, GAIN[0], 1, GAIN[1]),
                (3600, 1, GAIN[1], 1, GAIN[1]),
                (4800, 1, GAIN[1], 2, GAIN[2]),
                (6000, 2, GAIN[2], 2, GAIN[2])):
            battle = battle_at(boundary - 1)
            side = battle.sides[0]
            side.elixir = 100000
            force_hand(side, [0, 1, 2, 3])
            name = side.deck[side.hand.slots[0]].name
            cost = battle._cost(name)
            self.assertEqual(battle.timeline.rate, before_rate,
                             "tick %d" % (boundary - 1))
            self.assertTrue(battle.play_card(0, name, 3500, 10000),
                            "tick %d refused the cast" % (boundary - 1))
            self.assertEqual(side.elixir, 100000 - cost * 10000,
                             "tick %d" % (boundary - 1))

            after_play = side.elixir
            battle.step()  # pays tick B-1 at the old rate
            self.assertEqual(battle.tick, boundary, "tick %d" % boundary)
            self.assertEqual(side.elixir - after_play, before_gain,
                             "tick %d" % (boundary - 1))

            after_step = side.elixir
            battle.step()  # pays tick B at the new rate
            self.assertEqual(battle.tick, boundary + 1, "tick %d" % boundary)
            self.assertEqual(battle.timeline.rate, after_rate, "tick %d" % boundary)
            self.assertEqual(side.elixir - after_step, after_gain,
                             "tick %d" % boundary)

    def test_the_tiebreaker_pays_three_x(self):
        # Re-pinned (2026-12-01, battle-realmech 752f4b3): an
        # equal board now ends in a draw on the tiebreaker's first drain step
        # (crforge LadderMatch.tiebreakStep/lowestTied, LadderMatch.java:
        # 618-640, 745-747; real game: identical lowest towers draw), so the
        # symmetric fresh board was game_over at 300 s.  Side 1's left
        # princess 1 HP lower keeps the tiebreaker running, as in
        # test_economy_breadth's 300 s test; the rate under test is unchanged.
        battle = _unequal(battle_at(6000))  # 300 s
        battle.sides[0].elixir = 10000
        battle.sides[1].elixir = 10000
        battle.step()
        self.assertTrue(battle.tiebreaker)
        self.assertFalse(battle.game_over)
        self.assertEqual(battle.timeline.rate, 2)
        self.assertEqual(battle.sides[0].elixir - 10000, GAIN[2])
        self.assertEqual(battle.sides[1].elixir - 10000, GAIN[2])

        # 450 s, still the tiebreaker and still 3x.
        battle = _unequal(battle_at(9000))
        battle.sides[0].elixir = 10000
        battle.step()
        self.assertEqual(battle.timeline.rate, 2)
        self.assertEqual(battle.sides[0].elixir - 10000, GAIN[2])


class ClockGateTest(unittest.TestCase):
    """The crowns gate and the end gate still hold; only the rate is re-pinned."""

    def test_unequal_crowns_end_at_180_seconds_without_overtime(self):
        battle = Battle()
        princess = [unit for unit in battle.units
                    if unit.side == 1 and unit.kind == "princess"
                    and unit.slot == "left"][0]
        battle.on_death(princess)
        align(battle, 3599)  # 179.95 s
        battle.step()
        self.assertFalse(battle.timeline.overtime())
        self.assertFalse(battle.timeline.time_up())
        battle.step()  # 180.00 s
        self.assertTrue(battle.timeline.time_up())
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        # The rate did not move at the section end.
        self.assertEqual(battle.timeline.rate, 1)
        self.assertEqual(battle.timeline.section, 0)

    def test_equal_crowns_enter_overtime_at_180_seconds(self):
        battle = Battle()
        align(battle, 3600)
        battle.step()
        self.assertTrue(battle.timeline.overtime())
        self.assertEqual(battle.timeline.section, 1)
        self.assertFalse(battle.timeline.time_up())
        self.assertFalse(battle.game_over)
        self.assertEqual(battle.timeline.rate, 1)

    def test_continue_after_end_false_refuses_to_advance(self):
        battle = Battle()
        princess = [unit for unit in battle.units
                    if unit.side == 1 and unit.kind == "princess"
                    and unit.slot == "left"][0]
        battle.on_death(princess)
        align(battle, 3600)
        battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

        ended_tick = battle.tick
        ended_time = battle.time_ms
        ended_timeline_time = battle.timeline.time_ms
        battle.step()  # continue_after_end defaults to False
        self.assertEqual(battle.tick, ended_tick)
        self.assertEqual(battle.time_ms, ended_time)
        self.assertEqual(battle.timeline.time_ms, ended_timeline_time)
        self.assertEqual(battle.winner, 0)

        battle.step(continue_after_end=True)
        self.assertEqual(battle.tick, ended_tick + 1)
        self.assertEqual(battle.winner, 0)


if __name__ == "__main__":
    unittest.main()
