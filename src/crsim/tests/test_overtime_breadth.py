"""Breadth audit of the two clock boundaries: 180 s and 300 s.

Every number here is a *measurement of the current crsim tree*, in 50 ms
ticks.  A step whose tick counter is T checks the win rules at battle time
T * 50 ms and leaves the counter at T + 1, so the table's "check tick" is the
tick that made the decision and its "post tick" is `battle.tick` afterwards.

Pinned timeline, equal crowns, both sides at one tower level
============================================================
An equal board draws on the first drain step (check tick 6000, post 6001,
winner None, crowns 0 - 0): both sides' lowest towers are equal after it.
The drain schedule is pinned on a board one hit point apart (side 1's left
Princess 1 HP lower), which drains until that Princess falls (winner 0):
Level  Princess HP  King HP  P falls  post tick  end time
1      1400         2400     6071     6072       303.60 s
5      1890         3096     6080     6081       304.05 s
9      2534         4008     6087     6088       304.40 s
11     3052         4824     6096     6097       304.85 s
13     3668         5832     6114     6115       305.75 s
16     4858         7728     6138     6139       306.95 s

The tiebreaker starts on the 300.00 s step itself (check tick 6000), so its
first drain lands on the same step as the boundary.  The drain is one step for
every tower of both sides, chosen from the lowest tower's HP before the drain:
1 below 21, 10 below 200, 20 below 500, 40 below 1000, else 50.  The exact
first check tick of each constant step per level is pinned in
`DRAIN_SCHEDULE`; for level 11 it is 50 from 6000 (42 ticks), 40 from 6042,
20 from 6054, 10 from 6068, 1 from 6086.

The two crown states at each boundary:

* 180 s, unequal crowns: ends on the 180.00 s step (check 3600, post 3601),
  winner is the side with the crown, crowns 1 - 0, `timeline.overtime()` is
  False because the section never moves into overtime with unequal crowns.
* 180 s, equal crowns: no end; overtime starts at 180.00 s (section 1,
  `section_left_ms() == 120000`, elixir rate index still 1, i.e. 2x).
* 300 s, equal crowns: the tiebreaker starts, damage and attack timers are
  held, and the drain runs on the boundary step.
* 300 s, unequal crowns (a Princess falls on the boundary tick): the match ends
  by crowns on that step and no drain runs (`tiebreaker` stays False).

A Princess that falls exactly on either boundary tick decides that boundary
for the other side (winner 0 when side 1's Princess falls), and the fallen
side's King records `activation_delay_ms == 3250` after the deciding step and
stays dormant (`hold_fire` True).  A fallen King is always three crowns,
including a King killed by the tiebreaker drain.

King wake and fire
==================
Measured with a King damaged at 170.05 s and an enemy Knight within range:
the King wakes after the step that leaves `hold_fire` False at tick 3467
(173.35 s) and its first projectile is launched on tick 3476 (173.80 s), i.e.
3,300 ms to wake and 500 ms more to the first shot.  The same holds when the
King is damaged on the 180.00 s boundary and the match has already ended:
with `continue_after_end=True` it wakes on tick 3666 (183.30 s), fires its
first shot on tick 3675 (183.75 s), and the clock end neither freezes the
king nor changes the winner.  During the tiebreaker both Kings wake from the
drain's HP loss on tick 6067 (303.35 s), but `attack_timers_held` keeps them
from ever firing: a Knight standing in range is still alive when the match
ends and no King projectile is launched.

`continue_after_end`
====================
Without the flag, `Battle.step` is a no-op after `game_over`.  With it, the
tick counter and battle time advance, the winner and crowns stay fixed, and
the tiebreaker drain never runs again (the King check returns before it), so
tower HP is frozen.  `end_delay_ms` stays 0: crsim never counts an end-screen
delay and never stops itself.

crforge comparison (read at 1f4243c4aec474199ba83edc329b651686c350c6)
=====================================================================
`LadderMatch.java` (core/src/main/java/org/crforge/core/battle/match/),
`Timeline.java` and `Battle.java` at that commit.

Agrees:

* The 180 s decision.  `Timeline.advanceSection` enters overtime only with
  equal crowns, and `LadderMatch.decided` (lines 964-975) asks
  `timeline.timeUp()` (Timeline.java 273-282), so unequal crowns end on the
  same 180.00 s step, equal crowns start overtime then.
* The 300 s equal-crown hand-off to the tiebreaker, and the 300 s unequal-crown
  win by crowns.
* `drainStep` (LadderMatch.java 717-724) is the same threshold table.
* `crowns` (LadderMatch.java 906-919): three once the enemy King is dead,
  however many Princesses stand.

Differs (all flagged as current crsim behaviour, not as reference parity):

1. First drain tick.  crforge's tiebreaker has a clearing window of 1,450 ms
   and then an idle window: `CLEARING_UNTIL_MS = 1450`,
   `DRAIN_FROM_MS = 3250` (LadderMatch.java 228-231), read in
   `tiebreakStep` (618-640).  Its first drained step is the step at battle
   tick 6066, i.e. 303.30 s.  crsim drains on check tick 6000 (300.00 s),
   66 ticks (3.30 s) earlier.
2. The clearing.  crforge's `clearField` (659-700) removes projectiles and
   area effects and kills every non-tower character during those 1,450 ms.
   crsim has no clearing at all: a Giant placed in its own half before the
   tiebreaker is still alive after 301.50 s.
3. The tiebreaker's end now agrees: crforge ends it when the lowest tower
   falls or the two sides' lowest towers are equal (`lowestTied`,
   LadderMatch.java 630-634 and 745-747), and so does crsim's drain; equal
   boards draw on the first drained step.  The decision still comes 66
   ticks earlier than crforge's (point 1).
4. Hits after the end.  crforge's `end()` freezes the timeline, holds every
   attack timer and refuses every ordinary hit, and `isOver()` stops every
   step once the 4,000 ms end-screen delay runs out (LadderMatch.java
   584-590, 766-784).  crsim holds damage and attack timers only when the
   300 s tiebreaker starts; after a 180 s clock end, `continue_after_end`
   lets a King wake and fire, and nothing ever stops the battle.
5. No end timer.  crsim's `end_delay_ms` is always 0 and `continue_after_end`
   is a caller flag; crforge has a real `endDelayMs` countdown and a stopped
   battle.  A crsim match therefore has no end-screen phase to compare.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS
from crsim.combat import DamageApplication, DamageQueries

LEVELS = (1, 5, 9, 11, 13, 16)
PRINCESS_HP = {1: 1400, 5: 1890, 9: 2534, 11: 3052, 13: 3668, 16: 4858}
KING_HP = {1: 2400, 5: 3096, 9: 4008, 11: 4824, 13: 5832, 16: 7728}

BOUNDARY_180_CHECK = 3600
BOUNDARY_300_CHECK = 6000

# (fall check tick of side 1's left Princess, post tick, end time in ms) for
# the board one hit point apart (side 1's left Princess 1 HP lower). Re-pinned
# when the tiebreaker began ending on the lowest tower's fall or on equal
# lowest towers (crforge lowestTied): the old table drained an equal board
# through all four Princesses and both Kings and is gone (an equal board now
# draws on its first drain step). The Princess phase is unchanged but for the
# one hit point, which brings the fall one tick earlier (11: 6097 -> 6096).
TIEBREAK_END = {
    1: (6071, 6072, 303600),
    5: (6080, 6081, 304050),
    9: (6087, 6088, 304400),
    11: (6096, 6097, 304850),
    13: (6114, 6115, 305750),
    16: (6138, 6139, 306950),
}

# One (drain step, first check tick, number of ticks) row per constant step on
# that board; the last row ends with the tick that fells the Princess.
DRAIN_SCHEDULE = {
    1: [(50, 6000, 8), (40, 6008, 13), (20, 6021, 14), (10, 6035, 18),
        (1, 6053, 19)],
    5: [(50, 6000, 18), (40, 6018, 13), (20, 6031, 14), (10, 6045, 17),
        (1, 6062, 19)],
    9: [(50, 6000, 31), (40, 6031, 13), (20, 6044, 14), (10, 6058, 17),
        (1, 6075, 13)],
    11: [(50, 6000, 42), (40, 6042, 12), (20, 6054, 14), (10, 6068, 18),
         (1, 6086, 11)],
    13: [(50, 6000, 54), (40, 6054, 12), (20, 6066, 15), (10, 6081, 17),
         (1, 6098, 17)],
    16: [(50, 6000, 78), (40, 6078, 12), (20, 6090, 14), (10, 6104, 18),
         (1, 6122, 17)],
}


class TrackingBattle(Battle):
    """A battle that records every projectile a King launches."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.king_shots = []

    def launch_projectile(self, unit, target):
        if getattr(unit, "kind", None) == "king":
            # The tick counter during the step that launched it.
            self.king_shots.append((self.tick, self.time_ms, unit.side))
        return super().launch_projectile(unit, target)


def align(battle, tick):
    """Moves a battle to an absolute tick, loading the timeline as a step would."""
    battle.tick = tick
    battle.time_ms = tick * TICK_MS
    battle.timeline.set_crowns_equal(battle.crowns_equal())
    battle.timeline.advance(tick)


def advance_to_check(battle, check_tick):
    """Runs the step immediately before `check_tick` and stops on it."""
    align(battle, check_tick - 1)
    battle.step()
    if battle.tick != check_tick or battle.time_ms != check_tick * TICK_MS:
        raise AssertionError("did not arrive on check tick %d: %d at %d ms"
                             % (check_tick, battle.tick, battle.time_ms))


def tower(battle, side, slot):
    for unit in battle.units:
        if unit.side == side and unit.kind in ("king", "princess") \
                and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def fall(battle, unit):
    """Takes the unit's last hit point through the engine's death path."""
    unit.hp.hit_points = 1
    result = DamageApplication.damage(unit.hp, 109, 0, 0, 0, DamageQueries())
    if not result.died:
        raise AssertionError("%s survived the killing hit" % unit.card)
    battle.on_death(unit)


def hp_map(battle):
    return {(unit.side, unit.slot): unit.hp.hit_points
            for unit in battle.units if unit.kind in ("king", "princess")}


def end_state(battle):
    return (battle.tick, battle.time_ms, battle.game_over, battle.winner,
            tuple(battle.crowns_lost), (battle.crowns(0), battle.crowns(1)))


class Boundary180Test(unittest.TestCase):
    """The 180.00 s step in both crown states, at every tower level."""

    def test_unequal_crowns_end_on_the_180_step_for_the_leading_side(self):
        for level in LEVELS:
            for leading in (0, 1):
                with self.subTest(level=level, leading=leading):
                    battle = Battle(king_levels=(level, level))
                    fall(battle, tower(battle, 1 - leading, "left"))
                    advance_to_check(battle, BOUNDARY_180_CHECK)
                    self.assertFalse(battle.game_over)
                    self.assertIsNone(battle.winner)
                    self.assertFalse(battle.timeline.overtime())

                    battle.step()

                    self.assertTrue(battle.game_over)
                    self.assertEqual(battle.tick, 3601)
                    self.assertEqual(battle.time_ms, 180050)
                    self.assertEqual(battle.winner, leading)
                    self.assertEqual(tuple(battle.crowns_lost),
                                     (0, 1) if leading == 0 else (1, 0))
                    self.assertEqual((battle.crowns(0), battle.crowns(1)),
                                     (1, 0) if leading == 0 else (0, 1))
                    self.assertFalse(battle.timeline.overtime())

    def test_equal_crowns_start_overtime_on_the_180_step(self):
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                advance_to_check(battle, BOUNDARY_180_CHECK)
                self.assertFalse(battle.game_over)
                self.assertFalse(battle.timeline.overtime())

                battle.step()

                self.assertFalse(battle.game_over)
                self.assertIsNone(battle.winner)
                self.assertEqual(battle.tick, 3601)
                self.assertEqual(battle.time_ms, 180050)
                self.assertEqual(battle.timeline.time_ms, 180000)
                self.assertTrue(battle.timeline.overtime())
                self.assertEqual(battle.timeline.section, 1)
                self.assertEqual(battle.timeline.section_left_ms(), 120000)
                # 180 s is still 2x: the rate row is 120/120/60.
                self.assertEqual(battle.timeline.rate, 1)
                self.assertFalse(battle.tiebreaker)
                self.assertEqual(tuple(battle.crowns_lost), (0, 0))

    def test_a_princess_falling_on_the_180_tick_decides_the_boundary(self):
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                advance_to_check(battle, BOUNDARY_180_CHECK)
                self.assertFalse(battle.game_over)

                fall(battle, tower(battle, 1, "left"))
                battle.step()

                self.assertTrue(battle.game_over)
                self.assertEqual(battle.tick, 3601)
                self.assertEqual(battle.time_ms, 180050)
                self.assertEqual(battle.winner, 0)
                self.assertEqual(tuple(battle.crowns_lost), (0, 1))
                self.assertEqual((battle.crowns(0), battle.crowns(1)), (1, 0))
                self.assertFalse(battle.timeline.overtime())
                king = tower(battle, 1, "king")
                self.assertTrue(king.hold_fire)
                self.assertEqual(king.activation_delay_ms, 3250)


class Boundary300Test(unittest.TestCase):
    """The 300.00 s step in both crown states, at every tower level."""

    def test_equal_crowns_start_the_drain_on_the_300_step_and_equal_boards_draw(self):
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                advance_to_check(battle, BOUNDARY_300_CHECK)
                self.assertFalse(battle.game_over)
                self.assertFalse(battle.tiebreaker)
                self.assertEqual(battle.lowest_tower(), PRINCESS_HP[level])

                battle.step()

                # Re-pinned (was game_over False): both sides' lowest towers
                # are equal after the first drain, which decides the
                # tiebreaker as a draw at once (crforge lowestTied,
                # LadderMatch.java:627-633 and 745-747; real game: identical
                # lowest towers draw). Before, the drain ran on until both
                # kings fell on the same tick.
                self.assertTrue(battle.game_over)
                self.assertIsNone(battle.winner)
                self.assertEqual(tuple(battle.crowns_lost), (0, 0))
                self.assertEqual(battle.tick, 6001)
                self.assertEqual(battle.time_ms, 300050)
                self.assertEqual(battle.timeline.time_ms, 300000)
                self.assertTrue(battle.timeline.overtime())
                self.assertEqual(battle.timeline.section_left_ms(), 0)
                self.assertTrue(battle.timeline.time_up())
                self.assertEqual(battle.timeline.rate, 2)
                self.assertTrue(battle.tiebreaker)
                self.assertTrue(battle.damage_held)
                self.assertTrue(battle.attack_timers_held)
                # The same 50-point step lands on every tower of both sides.
                self.assertEqual(battle.lowest_tower(), PRINCESS_HP[level] - 50)

    def test_the_drain_schedule_and_fall_ticks_are_pinned(self):
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                advance_to_check(battle, BOUNDARY_300_CHECK)
                self.assertEqual(tower(battle, 0, "left").hp.hit_points,
                                 PRINCESS_HP[level])
                self.assertEqual(tower(battle, 0, "king").hp.hit_points,
                                 KING_HP[level])
                # Re-pinned: an equal board now draws on the first drain step
                # (see the test above), so the schedule is measured on a board
                # one hit point apart: side 1's left Princess is 1 HP lower,
                # and the drain runs until it falls.
                tower(battle, 1, "left").hp.hit_points -= 1

                segments = []
                falls = []
                while not battle.game_over:
                    check_tick = battle.tick
                    before = hp_map(battle)
                    step = battle.drain_step(battle.lowest_tower())
                    battle.step()
                    after = hp_map(battle)

                    for key, value in before.items():
                        self.assertEqual(after.get(key, 0), max(0, value - step),
                                         "tower %r did not lose exactly %d" % (key, step))
                    for key, value in before.items():
                        if value > 0 and after.get(key, 0) == 0:
                            falls.append((check_tick, key[0], key[1]))

                    if segments and segments[-1][0] == step:
                        segments[-1][2] += 1
                    else:
                        segments.append([step, check_tick, 1])

                self.assertEqual([tuple(row) for row in segments],
                                 DRAIN_SCHEDULE[level])
                fall_tick, post_tick, end_time = TIEBREAK_END[level]
                # Only the lowest tower falls; the match ends on that step by
                # crowns, the other towers left at 1 HP.
                self.assertEqual(falls, [(fall_tick, 1, "left")])
                self.assertEqual(battle.tick, post_tick)
                self.assertEqual(battle.time_ms, end_time)
                self.assertEqual(battle.winner, 0)
                self.assertEqual(tuple(battle.crowns_lost), (0, 1))
                self.assertEqual(tower(battle, 0, "left").hp.hit_points, 1)

    def test_a_princess_falling_on_the_300_tick_ends_before_any_drain(self):
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                advance_to_check(battle, BOUNDARY_300_CHECK)
                self.assertFalse(battle.game_over)

                fall(battle, tower(battle, 1, "left"))
                battle.step()

                self.assertTrue(battle.game_over)
                self.assertEqual(battle.tick, 6001)
                self.assertEqual(battle.time_ms, 300050)
                self.assertEqual(battle.winner, 0)
                self.assertEqual(tuple(battle.crowns_lost), (0, 1))
                self.assertFalse(battle.tiebreaker)
                self.assertFalse(battle.damage_held)
                self.assertFalse(battle.attack_timers_held)
                # The crown ended the match before the drain touched a tower.
                self.assertEqual(tower(battle, 0, "left").hp.hit_points,
                                 PRINCESS_HP[level])
                self.assertEqual(tower(battle, 0, "king").hp.hit_points,
                                 KING_HP[level])

    def test_a_crown_in_overtime_ends_the_match_at_once(self):
        # An overtime crown is not held for 300 s: it ends on its own tick in
        # both engines (crforge LadderMatch.decided, overtime && crown).
        for level in LEVELS:
            with self.subTest(level=level):
                battle = Battle(king_levels=(level, level))
                align(battle, 4999)  # 249.95 s
                battle.step()
                self.assertTrue(battle.timeline.overtime())
                self.assertFalse(battle.game_over)

                fall(battle, tower(battle, 1, "right"))
                battle.step()

                self.assertTrue(battle.game_over)
                self.assertEqual(battle.tick, 5001)
                self.assertEqual(battle.time_ms, 250050)
                self.assertEqual(battle.winner, 0)
                self.assertEqual(tuple(battle.crowns_lost), (0, 1))
                self.assertFalse(battle.tiebreaker)


class DrainStepTest(unittest.TestCase):
    """The tiebreaker threshold table, identical to crforge drainStep."""

    def test_the_thresholds_are_exact(self):
        for lowest, step in ((0, 1), (20, 1), (21, 10), (199, 10),
                             (200, 20), (499, 20), (500, 40), (999, 40),
                             (1000, 50), (1400, 50), (3052, 50), (7728, 50)):
            with self.subTest(lowest=lowest):
                self.assertEqual(Battle.drain_step(lowest), step)

    def test_equal_lowest_towers_draw_whatever_the_other_towers(self):
        # Real game: the tiebreaker compares each side's weakest tower;
        # identical lowest towers are a draw (crforge lowestTied). Side 1 has
        # both Princesses at 1000 and side 0 only one: the old drain felled
        # three Princesses together and gave side 0 the match 2-1.
        battle = Battle(king_levels=(11, 11))
        advance_to_check(battle, BOUNDARY_300_CHECK)
        tower(battle, 0, "left").hp.hit_points = 1000
        tower(battle, 1, "left").hp.hit_points = 1000
        tower(battle, 1, "right").hp.hit_points = 1000
        for _ in range(200):
            if battle.game_over:
                break
            battle.step()
        self.assertTrue(battle.game_over)
        self.assertIsNone(battle.winner)
        self.assertEqual(tuple(battle.crowns_lost), (0, 0))

    def test_a_king_death_in_the_drain_is_three_crowns(self):
        battle = Battle(king_levels=(11, 11))
        advance_to_check(battle, BOUNDARY_300_CHECK)
        king = battle.find_king(0)
        king.hp.hit_points = 20

        battle.step()  # 20 HP -> 19, lowest is now the King: step 1
        self.assertTrue(battle.tiebreaker)
        self.assertEqual(battle.find_king(0).hp.hit_points, 19)

        while not battle.game_over:
            check_tick = battle.tick
            battle.step()

        # Re-pinned (was 6020 / 6021 / 301050): the drain now decides the
        # tiebreaker on the step a tower falls, one tick before the next
        # step's King check used to.
        self.assertEqual(check_tick, 6019)
        self.assertEqual(battle.tick, 6020)
        self.assertEqual(battle.time_ms, 301000)
        self.assertTrue(king.dead)
        self.assertIsNone(battle.find_king(0))
        self.assertEqual(battle.winner, 1)
        self.assertEqual(tuple(battle.crowns_lost), (3, 0))
        self.assertEqual(battle.crowns(1), 3)
        self.assertEqual(battle.crowns(0), 0)
        # The four Princesses are still standing: the King check ends it first.
        self.assertEqual(len([unit for unit in battle.units
                              if unit.kind == "princess"]), 4)


class KingActivationTest(unittest.TestCase):
    """Whether a King wakes and fires at the boundaries and in the drain."""

    def test_a_king_damaged_at_170_wakes_then_fires(self):
        battle = TrackingBattle(king_levels=(11, 11))
        align(battle, 3400)
        battle.step()  # tick 3401, 170.05 s
        king = battle.find_king(0)
        DamageApplication.damage(king.hp, 100, 0, 0, 0, DamageQueries())
        battle._spawn(1, "Knight", king.entity.x, king.entity.y + 1500,
                      deploy_ms=0)
        self.assertTrue(king.hold_fire)

        wake = None
        for _ in range(100):
            battle.step()
            if wake is None and not king.hold_fire:
                wake = (battle.tick, battle.time_ms)
        self.assertEqual(wake, (3467, 173350))
        self.assertEqual(battle.king_shots[0][:2], (3476, 173800))
        self.assertEqual(battle.king_shots[0][2], 0)

    def test_a_king_damaged_on_the_180_tick_wakes_and_fires_after_the_end(self):
        battle = TrackingBattle(king_levels=(11, 11))
        advance_to_check(battle, BOUNDARY_180_CHECK)
        fall(battle, tower(battle, 1, "left"))
        king = battle.find_king(0)
        DamageApplication.damage(king.hp, 100, 0, 0, 0, DamageQueries())
        battle._spawn(1, "Knight", king.entity.x, king.entity.y + 1500,
                      deploy_ms=0)

        battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))

        wake = None
        for _ in range(120):
            battle.step(continue_after_end=True)
            if wake is None and not king.hold_fire:
                wake = (battle.tick, battle.time_ms)
        self.assertEqual(wake, (3666, 183300))
        self.assertEqual(battle.king_shots[0][:2], (3675, 183750))
        self.assertEqual(battle.king_shots[0][2], 0)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))

    def test_tiebreaker_drain_wakes_both_kings_but_they_never_fire(self):
        battle = TrackingBattle(king_levels=(11, 11))
        align(battle, 5979)
        battle.step()
        battle.step()  # 299.05 s
        king = battle.find_king(0)
        battle._spawn(1, "Knight", king.entity.x, king.entity.y + 1500,
                      deploy_ms=0)
        knight = [unit for unit in battle.units if unit.card == "Knight"][-1]
        # Re-pinned: an equal board now draws on the first drain step, so side
        # 1's left Princess is set 1 HP lower to keep the drain running.
        tower(battle, 1, "left").hp.hit_points -= 1
        align(battle, 5999)
        battle.step()
        battle.step()  # tick 6001: the tiebreaker has drained once
        self.assertTrue(battle.tiebreaker)

        wake = {0: None, 1: None}
        while not battle.game_over:
            battle.step()
            for side in (0, 1):
                unit = battle.find_king(side)
                if unit is not None and wake[side] is None and not unit.hold_fire:
                    wake[side] = (battle.tick, battle.time_ms)

        self.assertEqual(wake, {0: (6067, 303350), 1: (6067, 303350)})
        self.assertEqual(battle.king_shots, [])
        # Was 6172 / 308600 / winner 1 / (3, 3), both Kings drained down; the
        # tiebreaker now ends on side 1's lower Princess falling.
        self.assertEqual(battle.tick, 6097)
        self.assertEqual(battle.time_ms, 304850)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))
        # There was a target in the King's range the whole time.
        self.assertFalse(knight.dead)
        self.assertGreater(knight.hp.hit_points, 0)


class ContinueAfterEndTest(unittest.TestCase):
    """`continue_after_end` advances the clock and leaves the result alone."""

    def test_a_180_end_is_frozen_without_the_flag_and_advances_with_it(self):
        battle = Battle()
        fall(battle, tower(battle, 1, "left"))
        advance_to_check(battle, BOUNDARY_180_CHECK)
        battle.step()
        self.assertTrue(battle.game_over)
        frozen = (battle.tick, battle.time_ms)
        self.assertEqual(frozen, (3601, 180050))
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))

        battle.step()
        self.assertEqual((battle.tick, battle.time_ms), frozen)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))

        for _ in range(10):
            battle.step(continue_after_end=True)
        self.assertEqual(battle.tick, 3611)
        self.assertEqual(battle.time_ms, 180550)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(tuple(battle.crowns_lost), (0, 1))
        self.assertEqual(battle.end_delay_ms, 0)

    def test_continue_after_the_tiebreaker_end_does_not_drain_again(self):
        battle = Battle(king_levels=(11, 11))
        advance_to_check(battle, BOUNDARY_300_CHECK)
        battle.find_king(0).hp.hit_points = 20
        while not battle.game_over:
            battle.step()
        # Re-pinned (was 6021 / 6026 / 301300): the drain ends the match on
        # the step the King falls.
        self.assertEqual(battle.tick, 6020)
        self.assertEqual(battle.winner, 1)
        princess_hp = [(unit.side, unit.slot, unit.hp.hit_points)
                       for unit in battle.units if unit.kind == "princess"]

        for _ in range(5):
            battle.step(continue_after_end=True)

        self.assertEqual(battle.tick, 6025)
        self.assertEqual(battle.time_ms, 301250)
        self.assertEqual(battle.winner, 1)
        self.assertEqual(tuple(battle.crowns_lost), (3, 0))
        self.assertEqual([(unit.side, unit.slot, unit.hp.hit_points)
                          for unit in battle.units if unit.kind == "princess"],
                         princess_hp)


class ClearingDifferenceTest(unittest.TestCase):
    """crforge clears the field; crsim keeps every non-tower body."""

    def test_the_tiebreaker_does_not_clear_a_giant(self):
        battle = Battle(king_levels=(11, 11))
        align(battle, 5900)
        battle._spawn(0, "Giant", 9000, 5000, deploy_ms=0)
        giant = [unit for unit in battle.units if unit.card == "Giant"][-1]
        # Re-pinned: an equal board draws on the first drain step, so side 1's
        # left Princess is 1 HP lower to keep the tiebreaker running.
        tower(battle, 1, "left").hp.hit_points -= 1

        align(battle, 5999)
        battle.step()
        battle.step()  # 300.05 s
        self.assertTrue(battle.tiebreaker)

        for _ in range(29):
            battle.step()
        self.assertEqual(battle.tick, 6030)
        self.assertEqual(battle.time_ms, 301500)
        self.assertFalse(giant.dead)
        self.assertGreater(giant.hp.hit_points, 0)
        self.assertIn(giant, battle.units)


if __name__ == "__main__":
    unittest.main()
