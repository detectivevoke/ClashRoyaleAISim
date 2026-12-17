"""End-to-end measurements of the 300 s tiebreaker drain and building lifetime decay.

Re-pinned 2026-11-30 against the deploy-gated decay (crsim commit ``e6c7650``):
the building removals below now include the deploy window.  Every number here is
measured against crsim's own battle engine, not against the reference document.
The crforge sources read for the comparison are in
``cr_reference/crforge`` at commit
``1f4243c4aec474199ba83edc329b651686c350c6``:

* ``core/src/main/java/org/crforge/core/battle/match/LadderMatch.java`` --
  ``drainStep`` (717-728), ``drain`` (702-714), ``lowestTower`` (730-747),
  ``tiebreakStep`` (618-639), ``CLEARING_UNTIL_MS = 1450`` and
  ``DRAIN_FROM_MS = 3250`` (227-231), and ``end`` (803-819);
* ``core/src/main/java/org/crforge/core/pathfinding/combat/HitPoints.java`` --
  ``decayStep`` (95-100) and ``decay`` (109-123);
* ``core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java`` --
  the hit-points component's ``visit`` (5885-5905), which returns at once for
  ``DEPLOYING``, ``WAITING_TO_DEPLOY`` and ``SPAWN_PATHFIND``;
* ``core/src/test/java/org/crforge/core/pathfinding/combat/HitPointsTest.java``
  -- the pinned decay visits (101-125), and
  ``core/src/test/java/org/crforge/core/battle/match/LadderMatchTest.java`` --
  the pinned ``drainStep`` table (447-465) and the tiebreaker step order
  (169-193).

Agreements pinned below
-----------------------

* ``Battle.drain_step`` is crforge's ``drainStep`` exactly: 1 under 21, 10
  under 200, 20 under 500, 40 under 1000, else 50.
* The drain is chosen from the lowest *absolute* hit points of any tower,
  kings included, and every princess tower of both sides and both kings lose
  the same step on every drain tick (side 0 first in crforge; crsim loops side
  0 first too).
* ``HitPoints.decay_step_of`` is crforge's ``decayStep`` and the carry/kill
  rule is crforge's ``decay``: Cannon level 11 dies on visit 602 and level 1 on
  visit 608, Tombstone level 11 on visit 602 and level 1 on visit 609, so the
  decay arithmetic agrees with ``HitPointsTest`` to the visit.
* The decay is gated on the entity state exactly as crforge's hit-points
  component is (``CharacterEntity.java:5895-5900``: no visit while the points
  are spent or the state is ``DEPLOYING``, ``WAITING_TO_DEPLOY`` or
  ``SPAWN_PATHFIND``).  The gate landed in crsim at commit ``e6c7650`` in
  ``Battle._tick_unit``.  A building therefore holds its maximum through its
  deploy countdown and starts the 602 visits only afterwards, so Cannon 11 is
  removed on tick 622 (20 deploy ticks later than the raw visit count), Xbow 11
  on 672 (70 later) and Tombstone 11 on 622.

Disagreements found (pinned as today's crsim behaviour)
-------------------------------------------------------

1. **Drain start.**  crsim drains on the first step that reaches the 300 s
   clock: with a battle aligned one tick before 300 s the first drain lands on
   tick 6001 (300.05 s, this file).  crforge's tiebreaker instead idles/clears
   until ``tiebreakMs`` passes 1450 and first drains on the step that *begins*
   at 3250 ms, i.e. 65 tiebreak steps (3.25 s) later; ``LadderMatchTest`` pins
   the 66th step as the first drain.  crsim also has no clearing pass.

2. **A tied lowest tower is a draw in crforge, a side-1 win in crsim.**  After
   a drain crforge sets ``tiebreakDone`` when ``lowestTower() < 1 ||
   lowestTied()``; the next step's ``end`` then picks ``winner = -1`` (no
   draws) for equal crowns.  crsim keeps draining: at level 11 all four
   princesses and then both kings fall on the same tick (6098, 6171), and the
   match ends at 6172.  Since ebc422f (engine-battle, merged at 21b9fd3)
   ``_check_win`` sees both kings fallen and calls it a draw (winner None),
   as crforge's 3-3 crowns do; it used to test side 0 first and pin winner 1.
   The keep-draining-past-a-tie part of this disagreement is fixed by
   battle-realmech 752f4b3 (lowestTied ends the match after the drain step),
   re-pinned below on 2026-12-01.

The decay-during-deploy divergence (formerly item 3) is fixed: the state gate at
``CharacterEntity.java:5895-5900`` (crsim commit ``e6c7650``) holds the HP
through ``DEPLOYING``/``WAITING_TO_DEPLOY``/``SPAWN_PATHFIND``, so the removal
tick is the visit count plus the deploy window rather than the raw visit count.

The drain's absolute-HP rule itself matches crforge (both compare absolutes);
the real game's fraction rule is the separate divergence already pinned in
``test_tower_physics.py``.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.tests.hand_support import force_card
from crsim.battle import Battle, TICK_MS
from crsim.hit_points import HitPoints

CRFORGE_COMMIT = "1f4243c4aec474199ba83edc329b651686c350c6"

STANDING = 0
MOVING = 1
DEPLOYING = 4


def align(battle, tick):
    """Moves a battle to an absolute tick, loading the timeline as a step does."""
    battle.tick = tick
    battle.time_ms = tick * TICK_MS
    battle.timeline.set_crowns_equal(battle.crowns_equal())
    battle.timeline.advance(tick)


def tower(battle, side, slot):
    """The live crown tower of one side in one slot."""
    for unit in battle.units:
        if unit.side == side and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def battle_at_drain_start(level, hp=None):
    """A battle one tick before 300 s, with tower references and optional HP set.

    ``last_hp_seen`` is set with the HP so a hand-set tower is not mistaken for
    damage taken during the first simulated tick (it is a measurement helper,
    not part of the drain).
    """
    battle = Battle(king_levels=(level, level))
    refs = {(unit.side, unit.slot): unit for unit in battle.units
            if unit.kind in ("king", "princess")}
    for (side, slot), value in (hp or {}).items():
        unit = refs[(side, slot)]
        unit.hp.hit_points = value
        unit.last_hp_seen = value
    return battle, refs


# battle-realmech 752f4b3 (crforge LadderMatch.tiebreakStep / lowestTied,
# LadderMatch.java:618-640, 745-747; real game: identical lowest towers draw):
# after each drain step a fallen tower or equal per-side lowest towers ends the
# match, a draw when crowns are equal.  A fresh symmetric board therefore draws
# on its first drain (tick 6001).  The drain tests below keep the drain running
# with side 1's left princess one hit point under its maximum (one_lower); it
# is then the unique lowest tower, falls first, and its fall ends the match.
def one_lower(level):
    """Side 1's left princess one hit point under the level's maximum."""
    _, refs = battle_at_drain_start(level)
    return {(1, "left"): refs[(1, "left")].hp.maximum - 1}


def compress_steps(steps):
    """The applied drain step as [first tick, step, last tick, count] bands."""
    bands = []
    for tick, step in steps:
        if not bands or bands[-1][1] != step:
            bands.append([tick, step, tick, 1])
        else:
            bands[-1][2] = tick
            bands[-1][3] += 1
    return bands


def simulate_drain(level, hp=None, limit=700):
    """Runs from 299.95 s to the match end and records the drain's effects.

    A drain tick is a step after which the battle is in the tiebreaker and the
    match is not yet over; the step recorded is the one ``_check_win`` reads
    from ``lowest_tower`` at that moment (there is no other tower damage in
    these tower-only battles).
    """
    battle, refs = battle_at_drain_start(level, hp)
    align(battle, 5999)
    result = {
        "falls": {},
        "wake": {},
        "crowns": [],
        "steps": [],
        "first_drain": None,
        "game_over": None,
        "winner": None,
        "battle": battle,
        "refs": refs,
    }
    previous_crowns = (0, 0)
    for _ in range(limit):
        # After the kings fall the cleanup empties the holder before the next
        # step's _check_win ends the match, so lowest_tower()'s 0 is the value
        # the engine itself reads (the final step is excluded below).
        step = battle.drain_step(battle.lowest_tower())
        old_dead = {key: unit.dead for key, unit in refs.items()}
        old_hold = {key: unit.hold_fire for key, unit in refs.items()}
        battle.step()
        if battle.tiebreaker:
            if result["first_drain"] is None:
                result["first_drain"] = battle.tick
            if not battle.game_over:
                result["steps"].append((battle.tick, step))
        for key, unit in refs.items():
            if not old_dead[key] and unit.dead:
                result["falls"][key] = battle.tick
            if old_hold[key] and not unit.hold_fire:
                result["wake"][key] = battle.tick
        crowns = tuple(battle.crowns_lost)
        if crowns != previous_crowns:
            result["crowns"].append((battle.tick, crowns))
            previous_crowns = crowns
        if battle.game_over:
            result["game_over"] = battle.tick
            result["winner"] = battle.winner
            break
    return result


def step_to(battle, tick):
    """Steps until the battle's tick counter reaches an absolute tick."""
    while battle.tick < tick:
        before = battle.tick
        battle.step()
        if battle.tick == before:
            # A finished match no longer advances (e.g. the tiebreaker's
            # lowestTied draw); fail instead of spinning forever.
            raise AssertionError("the match ended at tick %d before %d (winner %r)"
                                 % (before, tick, battle.winner))


def play_building(card, level):
    """Plays a building near its own king and returns it once it has spawned."""
    battle = Battle(levels=(level, level), king_levels=(level, level))
    force_card(battle, 0, card, 0)
    battle.sides[0].elixir = 100000
    if not battle.play_card(0, card, 3500, 2000):
        raise AssertionError("could not play %s" % card)
    unit = None
    while unit is None:
        battle.step()
        found = [candidate for candidate in battle.units if candidate.card == card]
        if found:
            unit = found[0]
    return battle, unit


class DrainStepTest(unittest.TestCase):
    """The step table, the 300 s start, and which towers the drain reaches."""

    def test_the_step_table_is_crforge_drain_step(self):
        # LadderMatch.java:717-728 @ CRFORGE_COMMIT and LadderMatchTest:447-465.
        cases = ((0, 1), (1, 1), (20, 1), (21, 10), (199, 10), (200, 20),
                 (499, 20), (500, 40), (999, 40), (1000, 50),
                 (3052, 50), (4824, 50))
        for lowest, expected in cases:
            self.assertEqual(Battle.drain_step(lowest), expected, "lowest %d" % lowest)

    def test_the_first_drain_is_the_step_that_reaches_the_300_second_clock(self):
        # An equal board: the 6001 drain lands (3052 -> 3002, 4824 -> 4774)
        # and lowestTied ends it in a draw on that step (752f4b3).
        battle, refs = battle_at_drain_start(11)
        align(battle, 5999)
        battle.step()
        battle.step()
        self.assertEqual(battle.tick, 6001)
        self.assertTrue(battle.tiebreaker)
        self.assertTrue(battle.game_over)
        self.assertIsNone(battle.winner)
        self.assertEqual(refs[(0, "left")].hp.hit_points, 3002)
        self.assertEqual(refs[(1, "king")].hp.hit_points, 4774)

        battle, _ = battle_at_drain_start(11, one_lower(11))
        align(battle, 5999)
        battle.step()  # tick 6000: _check_win still reads 299.95 s
        self.assertEqual(battle.tick, 6000)
        self.assertFalse(battle.tiebreaker)
        self.assertFalse(battle.damage_held)
        self.assertFalse(battle.attack_timers_held)
        self.assertIsNone(battle.winner)

        battle.step()  # tick 6001: _check_win reads 300.00 s and drains
        self.assertEqual(battle.tick, 6001)
        self.assertTrue(battle.tiebreaker)
        self.assertTrue(battle.damage_held)
        self.assertTrue(battle.attack_timers_held)
        self.assertFalse(battle.game_over)
        self.assertIsNone(battle.winner)

    def test_every_princess_and_both_kings_lose_the_same_step(self):
        # Level 11 maxima: princess 3052, king 4824.  Ten drains of 50 by tick
        # 6010 leave both sides' princesses at 2552 and both kings at 4324
        # (side 1's left, started one lower, at 2551).
        battle, _ = battle_at_drain_start(11, one_lower(11))
        align(battle, 5999)
        step_to(battle, 6010)
        for side in range(2):
            for slot in ("left", "right"):
                self.assertEqual(tower(battle, side, slot).hp.hit_points,
                                 2551 if (side, slot) == (1, "left") else 2552,
                                 "side %d %s princess" % (side, slot))
            self.assertEqual(tower(battle, side, "king").hp.hit_points, 4324,
                             "side %d king" % side)

    def test_the_step_changes_from_the_lowest_absolute_hit_points(self):
        # 3052 - 42*50 = 952; the next step is 40 once the lowest is under
        # 1000 (952 - 40 = 912), and the kings drop with it (side 1's left
        # one lower: 951 is the lowest, the step is the same).
        battle, _ = battle_at_drain_start(11, one_lower(11))
        align(battle, 5999)
        step_to(battle, 6042)
        self.assertEqual(tower(battle, 0, "left").hp.hit_points, 952)
        self.assertEqual(tower(battle, 0, "king").hp.hit_points, 2724)
        self.assertEqual(battle.drain_step(battle.lowest_tower()), 40)
        battle.step()
        self.assertEqual(battle.tick, 6043)
        self.assertEqual(tower(battle, 0, "left").hp.hit_points, 912)
        self.assertEqual(tower(battle, 0, "king").hp.hit_points, 2684)
        self.assertEqual(tower(battle, 1, "right").hp.hit_points, 912)

    def test_the_level_11_drain_runs_in_pinned_step_bands(self):
        # Was 171 drains (all four princesses at 6098, then both kings at
        # 6171).  Re-pinned (752f4b3): side 1's left princess, 3051, falls in
        # the 6097 step (3051 = 42*50 + 12*40 + 14*20 + 18*10 + 11*1) and that
        # fall ends the match, so the recorded drains stop at 6096 (96).
        result = simulate_drain(11, one_lower(11))
        self.assertEqual(result["first_drain"], 6001)
        self.assertEqual(compress_steps(result["steps"]), [
            [6001, 50, 6042, 42],
            [6043, 40, 6054, 12],
            [6055, 20, 6068, 14],
            [6069, 10, 6086, 18],
            [6087, 1, 6096, 10],
        ])
        self.assertEqual(sum(band[3] for band in compress_steps(result["steps"])), 96)
        self.assertEqual(result["game_over"], 6097)


class DrainFallTest(unittest.TestCase):
    """Fall ticks over the four requested tower levels, with crown credit."""

    # level: (princess maximum, king maximum, princess fall tick, king wake
    #         tick, game-over tick)
    # Re-pinned 2026-12-01 (battle-realmech 752f4b3 lowestTied):
    # was all four princesses then both kings falling (1: 6072/6136/6137,
    # 5: 6082/6147/6148, 11: 6098/6171/6172, 16: 6140/6242/6243) and a 3-3
    # draw.  An equal board now draws on the first drain; with side 1's left
    # princess one lower (one_lower) it falls alone, one 1-step drain before
    # its siblings would (level 5: 6082 -> 6081, 11: 6098 -> 6097, 16: 6140 ->
    # 6139; level 1's 1399 falls on 6072), and that fall ends the match on the
    # same step with side 0 one crown up.
    LEVELS = {
        1: (1400, 2400, 6072, 6067, 6072),
        5: (1890, 3096, 6081, 6067, 6081),
        11: (3052, 4824, 6097, 6067, 6097),
        16: (4858, 7728, 6139, 6067, 6139),
    }

    def test_levels_1_5_11_and_16_fall_on_pinned_ticks_and_end_by_the_crown(self):
        for level, (princess_hp, king_hp, princess_tick,
                    wake_tick, over_tick) in self.LEVELS.items():
            result = simulate_drain(level, one_lower(level))
            self.assertEqual(result["first_drain"], 6001, "level %d start" % level)
            self.assertEqual(result["falls"], {(1, "left"): princess_tick},
                             "level %d falls" % level)
            for side in range(2):
                self.assertEqual(result["wake"][(side, "king")], wake_tick,
                                 "level %d side %d wake" % (level, side))
            self.assertEqual(result["crowns"], [(princess_tick, (0, 1))],
                             "level %d crowns" % level)
            self.assertEqual(result["game_over"], over_tick, "level %d end" % level)
            self.assertEqual(result["winner"], 0, "level %d winner" % level)
            self.assertEqual(result["refs"][(0, "king")].hp.maximum, king_hp,
                             "level %d king maximum" % level)
            self.assertEqual(result["refs"][(0, "left")].hp.maximum, princess_hp,
                             "level %d princess maximum" % level)


class DrainActivationTest(unittest.TestCase):
    """Drain damage wakes both kings; a later princess fall re-arms but cannot sleep them."""

    def test_the_first_drain_step_wakes_each_king_66_ticks_later(self):
        battle, refs = battle_at_drain_start(11, one_lower(11))
        align(battle, 5999)
        king = refs[(0, "king")]
        step_to(battle, 6000)
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)
        self.assertFalse(king.target.targeting_component_active)

        step_to(battle, 6001)  # first drain: king 4824 -> 4774
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)
        self.assertEqual(king.hp.hit_points, 4774)

        step_to(battle, 6066)
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, 50)

        step_to(battle, 6067)
        self.assertFalse(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, 0)
        self.assertTrue(king.target.targeting_component_active)
        self.assertTrue(refs[(1, "king")].target.targeting_component_active)

    def test_a_princess_fall_rearms_the_timer_but_the_king_stays_awake(self):
        # Re-pinned 2026-12-01 (752f4b3 lowestTied): was the side-0 king after
        # all four princesses fell on 6098 (crowns 2-2); an equal board now
        # draws at 6001, so side 1's left princess (one lower) falls alone on
        # 6097 and its own king is the one re-armed, on the step that ends
        # the match.
        battle, refs = battle_at_drain_start(11, one_lower(11))
        align(battle, 5999)
        king = refs[(1, "king")]
        step_to(battle, 6096)
        self.assertFalse(king.hold_fire)
        self.assertEqual(tower(battle, 1, "left").hp.hit_points, 1)
        battle.step()  # tick 6097: side 1's left princess falls
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        self.assertFalse(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, 3300,
                         "on_death re-arms the 3300 ms timer")
        self.assertTrue(king.target.targeting_component_active)


class DrainStartingHpTest(unittest.TestCase):
    """Starting HP changes which tower falls first and what the crown credit is."""

    def test_a_low_left_princess_falls_first_and_credits_one_crown(self):
        # Only side 1's left princess starts at 2900; every other tower is
        # full, so side 1's 2900 is the global lowest and it falls first.
        result = simulate_drain(11, {(1, "left"): 2900})
        self.assertEqual(result["falls"], {(1, "left"): 6102})
        self.assertEqual(result["crowns"], [(6102, (0, 1))])
        # Was 6103: a fall now ends the match on its own step (752f4b3).
        self.assertEqual(result["game_over"], 6102)
        self.assertEqual(result["winner"], 0)
        refs = result["refs"]
        # All other towers drained in lockstep and survived at 152 / 1924.
        self.assertEqual(refs[(1, "left")].hp.hit_points, 0)
        for key in ((0, "left"), (0, "right"), (1, "right")):
            self.assertEqual(refs[key].hp.hit_points, 152, str(key))
        for key in ((0, "king"), (1, "king")):
            self.assertEqual(refs[key].hp.hit_points, 1924, str(key))

    def test_a_king_is_in_the_drain_set_and_can_fall_before_the_princesses(self):
        # King 0 starts at 2800, below every princess's 3052, so the drain
        # kills the king first and credits three crowns at once.
        result = simulate_drain(11, {(0, "king"): 2800})
        self.assertEqual(result["falls"], {(0, "king"): 6100})
        self.assertEqual(result["crowns"], [(6100, (3, 0))])
        # Was 6101: a fall now ends the match on its own step (752f4b3).
        self.assertEqual(result["game_over"], 6100)
        self.assertEqual(result["winner"], 1)
        self.assertFalse(result["refs"][(0, "left")].dead)
        self.assertEqual(result["refs"][(0, "left")].hp.hit_points, 252)

    def test_tied_lowest_towers_draw_on_the_first_drain(self):
        # Re-pinned 2026-12-01 (battle-realmech 752f4b3): was
        # test_tied_falls_keep_the_crowns_equal_and_the_drain_continues (both
        # lefts at 3000 fell together on 6104, then the rights on 6120 and the
        # kings on 6193, a 3-3 draw at 6194).  crforge lowestTied
        # (LadderMatch.java:745-747) and the real game end equal per-side
        # lowest towers in a draw: the 6001 drain lands (3000 -> 2950) and the
        # match ends there with no tower fallen.
        result = simulate_drain(11, {(0, "left"): 3000, (1, "left"): 3000})
        self.assertEqual(result["first_drain"], 6001)
        self.assertEqual(result["falls"], {})
        self.assertEqual(result["crowns"], [])
        self.assertEqual(result["game_over"], 6001)
        self.assertIsNone(result["winner"])
        self.assertEqual(result["refs"][(0, "left")].hp.hit_points, 2950)
        self.assertEqual(result["refs"][(1, "left")].hp.hit_points, 2950)


class TowerDecayStepTest(unittest.TestCase):
    """Building HP, decay step and the per-visit pattern against crforge."""

    # (card, level): (maximum hit points, decay step, death/removal tick).
    # The removal tick is the HitPointsTest visit count plus the deploy window:
    # Cannon/Tombstone deploy 20 ticks (Cannon 11: 602 + 20 = 622) and Xbow 70
    # (Xbow 11: 602 + 70 = 672).
    BUILDINGS = {
        ("Cannon", 1): (322, 53, 628),
        ("Cannon", 5): (470, 78, 623),
        ("Cannon", 11): (824, 137, 622),
        ("Cannon", 16): (1316, 219, 621),
        ("Xbow", 1): (1000, 166, 673),  # Re-pinned 2026-12-01: a level-1 side plays the card at its rarity's first level (Epic 6; was 625 / 104 / 671)
        ("Xbow", 11): (1600, 266, 672),
        ("Tombstone", 1): (250, 41, 630),  # Re-pinned 2026-12-01: a level-1 side plays the card at its rarity's first level (Rare 3; was 207 / 34 / 629)
        ("Tombstone", 11): (529, 88, 622),
        ("Tesla", 11): (1182, 236, 521),
    }

    def test_decay_step_is_maximum_over_lifetime_per_visit(self):
        # HitPoints.java:95-100 @ CRFORGE_COMMIT, ported at hit_points.py:50-56.
        for (card, level), (maximum, step, _) in self.BUILDINGS.items():
            battle, unit = play_building(card, level)
            self.assertEqual(unit.hp.maximum, maximum, "%s level %d" % (card, level))
            self.assertEqual(unit.decay_step, step, "%s level %d" % (card, level))
            self.assertEqual(HitPoints.decay_step_of(maximum, unit.life_time), step,
                             "%s level %d formula" % (card, level))

    def test_cannon_level_11_loses_one_or_two_hit_points_per_visit_with_carry(self):
        # 824 * 100000 / 30000 / 20 = 137 (truncated): visit 1 removes one and
        # carries 37; visit 2 one more; visit 3 two, carrying 11.  The 1000 ms
        # deploy is 20 visits that take no step (CharacterEntity.java:5895-5900,
        # crsim commit e6c7650), so visit 1 is tick 21.
        battle, cannon = play_building("Cannon", 11)
        self.assertEqual(cannon.entity.state, DEPLOYING)
        self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0))
        expected = {
            20: (824, 0),
            21: (823, 37),
            22: (822, 74),
            23: (820, 11),
            24: (819, 48),
            25: (818, 85),
            26: (816, 22),
        }
        for tick, (hit_points, carry) in expected.items():
            step_to(battle, tick)
            self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry),
                             (hit_points, carry), "tick %d" % tick)

    def test_decay_can_kill_and_the_building_is_removed_with_no_crown(self):
        # The removal tick is the visit count from HitPointsTest (Cannon level
        # 11: 602, level 1: 608; Tombstone level 11: 602, level 1: 609) plus
        # the deploy window, because the state gate holds the decay while
        # DEPLOYING (CharacterEntity.java:5895-5900, crsim commit e6c7650).
        for (card, level), (_, _, death_tick) in self.BUILDINGS.items():
            battle, unit = play_building(card, level)
            self.assertEqual(battle.tick, 1, "%s spawn tick" % card)
            while not unit.removed:
                battle.step()
                self.assertLess(battle.tick, 2000)
            self.assertEqual(battle.tick, death_tick, "%s level %d removal" % (card, level))
            self.assertTrue(unit.dead)
            self.assertEqual(unit.hp.hit_points, 0)
            self.assertFalse(unit.entity.alive)
            self.assertFalse(unit.view.hit_points_present)
            self.assertNotIn(unit, battle.units)
            self.assertEqual(battle.crowns_lost, [0, 0],
                             "%s death must not credit a crown" % card)

    def test_a_building_holds_its_hit_points_until_the_deploy_ends(self):
        # crforge's hit-points visit returns at once for DEPLOYING
        # (CharacterEntity.java:5895-5900); the gate landed at crsim commit
        # e6c7650, so no decay step is taken during the deploy countdown.
        battle, cannon = play_building("Cannon", 11)
        self.assertEqual(cannon.hp.maximum, 824)
        self.assertEqual(cannon.entity.state, DEPLOYING)
        self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0))
        step_to(battle, 20)
        self.assertEqual(cannon.entity.state, STANDING)
        # The deploy-ending step still visits the hit points as DEPLOYING.
        self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0))
        battle.step()
        # State was MOVING until 05ed723 (engine-battle, merged at 21b9fd3): a
        # speed-0 row resumes STANDING, as crforge ResumeHelper.java:70-83 does.
        self.assertEqual((battle.tick, cannon.entity.state,
                          cannon.hp.hit_points, cannon.hp.decay_carry),
                         (21, STANDING, 823, 37))
        self.assertFalse(cannon.removed)

        # The longer Xbow deploy holds the full 1000 (level-1 side floored at the
        # Epic first level 6 since 2026-12-01; was 625) and first decays on 71.
        battle, xbow = play_building("Xbow", 1)
        self.assertEqual(xbow.entity.state, DEPLOYING)
        step_to(battle, 70)
        self.assertEqual(xbow.entity.state, STANDING)
        self.assertEqual(xbow.hp.maximum, 1000)
        self.assertEqual((xbow.hp.hit_points, xbow.hp.decay_carry), (1000, 0))
        battle.step()
        # MOVING until 05ed723, as for the Cannon above.
        self.assertEqual((battle.tick, xbow.entity.state,
                          xbow.hp.hit_points, xbow.hp.decay_carry),
                         (71, STANDING, 999, 66))


if __name__ == "__main__":
    unittest.main()
