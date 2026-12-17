# Audit: how `speed_multiplier`, `hit_speed_multiplier` and
# `spawn_speed_multiplier` move a unit's clock, its attack timer and a
# spawner, for Poison (-15 -> 0.85), Earthquake (-50 -> 0.50) and
# Rage (135 -> 1.35).
#
# Method: one 50 ms tick at a time. A walking victim is spawned at
# (9000, 20000), side 1 for the enemy slows and side 0 for Rage (Rage
# only reaches its own side). An attacking unit stands at the neutral
# point (9000, 14500) with a stunned, 1e9-HP Knight target 700 units
# away, so only the attacker's own hits are counted. A spawner victim is
# a Witch whose HP is raised to 1e9 so tower fire cannot end the run; its
# firings are read from the `spawn_elapsed` reset, not from the children
# (Poison kills a freshly spawned Skeleton on the same tick).
#
# Measured on the current rows (16.635.8):
#
#   walk distance        budget  measured per tick     ratio
#   -------------------  ------  --------------------  ------
#   no buff                60    59.68 (2-axis round)  1.000
#   Poison  (-15)          51    50.25                 0.842
#   Earthquake (-50)       30    29.16                 0.489
#   Rage (130)             78    77.18                 1.293
#   Freeze (-100)           0     0.00                 0.000
#
#   (real game > crforge (2026-12): Rage is +30% for 4500 ms with a
#   1000 ms buff_time and Freeze stuns 3500 ms; the numbers below are the
#   re-pinned ones. Was Rage 135 / 6000 / 2000 and Freeze 4000.)
#
#   Knight (hit_speed 1200): normal hits 1500/2700/3900 ms (24 ticks);
#       Rage hits 1400/2350/3250 ms (18/19 ticks).
#   Musketeer (hit_speed 1000, load 300): normal 1700/2700/3700 (20 ticks);
#       Rage 1550/2350/3100 (15/16 ticks).
#   Witch (hit_speed 1100): normal 1700/2800/3900 (22 ticks);
#       Rage 1550/2400/3250 (17 ticks).
#   Poison and Earthquake carry hit_speed_multiplier 0 (neutral): their
#       hits stay on the normal ticks while the walk falls to 0.85 / 0.50.
#
#   Witch (4 Skeletons every 7000 ms): the timer starts at SpawnStartTime
#       (1000) on the visit that ends the 1000 ms deploy and loses
#       spawnRate()/2 a visit (crforge spawner(); test_spawner_cadence.py is
#       the authority), so normal fires at 1950/8950/15950;
#       Poison and Earthquake leave that alone (spawn multiplier 0);
#       Freeze holds the timer for its 3500 ms stun -> 4500/11500/18500;
#       Rage steps it 65 ms a visit while the Witch stands in it
#       -> 1750/7950/14950 (the walking Witch leaves the zone before 4500 ms).
#
#   buff window on a stationary victim (levels 11, rows 16.635.8):
#       Poison     first 0.85 at 0 ms, refresh every 1000, last until 9000
#       Earthquake first 0.50 at 0 ms, refresh every 1000, last until 4000
#       Rage       first 1.30 at 0 ms, refresh every  300, last until 5500
#       Freeze     stun (not a status entry) 0 -> 3500 ms
#
#   stacking on one unit:
#       Poison + Poison     two instances, 0.85 (max slow, not 0.7225),
#                           lasts until the later instance's 10000 (casts
#                           at 0 and 1000; the 0 cast ends at 9000)
#       Poison + Earthquake 0.50 until 4000, then 0.85 until 9000
#                           (strongest slow wins; not 0.50 * 0.85)
#       Rage + Poison       1.105 = 1.30 * 0.85 until 5500, then 0.85
#                           until 9000 (boost and slow multiply)
#
# Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
#   core/src/main/java/org/crforge/core/battle/unit/BuffComponent.java
#     :369-405   apply/refresh: enableStacking matches name + source,
#                everything else refreshes by name alone
#     :991-998   speed()/hitSpeed() scale a base time step
#     :1039-1048 spawnRate(): largest boost times the largest slow
#     :1051-1077 scale()/extremes(): integer truncation, 0 is neutral
#   core/src/main/java/org/crforge/core/pathfinding/target/AttackTimerAdvance.java
#     :66-104    attack timer advances by scaleTimeStep(base); a step below
#                1 under a stun returns without changing the timer
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java
#     :5777-5818 spawner(): spawnTimer -= getBuffs().spawnRate() / 2
#   core/src/main/java/org/crforge/core/battle/unit/WorldEntity.java
#     :1328-1361 combatGate(): a stun switches targeting off, it does not
#                reset the held attack timer
#
# A Freeze is a stun: it scales the attack time step to 0, so the held
# attack timer does not advance and is not cleared, and the strike resumes
# on the thaw tick. A Knight stunned at 1400 ms with a 1100/1200 timer
# keeps 1100 through the 4900 ms thaw and lands the held hit at 5000 (tick
# 100); the remaining subclasses pin a stun before the first wind-up, one
# at the load boundary and two back-to-back Freezes.
#
# The Rage spawner BUG this file used to pin (135 never reaching the
# spawner) was fixed by bbed548/0550411: the spawner now steps by the
# buffs' spawn rate, as crforge does.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, SPELLS

NEUTRAL = (9000, 14500)
WALK = (9000, 20000)
HIT_SPEED = {"Knight": 1200, "Musketeer": 1000, "Witch": 1100}
UNITS = ("Knight", "Musketeer", "Witch")


def _cast(battle, side, card, x, y, at_ms=None):
    battle.pending_spells.append((battle.time_ms if at_ms is None else at_ms,
                                  side, card, x, y))


def _spawn(battle, side, card, x, y, wait_ms=0):
    battle._spawn(side, card, x, y, wait_ms=wait_ms)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def _advance(battle, until_ms):
    while battle.time_ms < until_ms:
        battle.step()


def _walk_records(battle, unit, steps):
    """One record per 50 ms step: position delta, state and live multiplier."""
    previous = (unit.entity.x, unit.entity.y)
    records = {}
    for step in range(1, steps + 1):
        battle.step()
        current = (unit.entity.x, unit.entity.y)
        # Read the raw windows before status_multiplier()/_refresh_status()
        # can drop an entry whose until equals the current time.
        records[step] = {
            "time": battle.time_ms,
            "delta": math.dist(previous, current),
            "state": unit.entity.state,
            "slow_until": unit.slow_until_ms,
            "stun_until": unit.stun_until_ms,
            "budget": unit.movement_queries.speed_budget(),
            "multiplier": unit.status_multiplier(),
        }
        previous = current
    return records


def _attack_battle(card):
    """An attacker at the neutral point and an unkillable, held target."""
    battle = Battle()
    attacker = _spawn(battle, 0, card, *NEUTRAL)
    attacker.hp.hit_points = 10 ** 9
    if card == "Witch":
        # Keep her Skeletons out of the HP-drop list. The Witch's own
        # attack timer is still the one measured.
        attacker.spawn_count = 0
    victim = _spawn(battle, 1, "Knight", NEUTRAL[0], NEUTRAL[1] - 700,
                    wait_ms=200000)
    victim.stun_until_ms = 10 ** 9
    victim.hp.hit_points = 10 ** 9
    return battle, attacker, victim


def _attack_records(battle, attacker, victim, card, steps):
    hit_speed = HIT_SPEED[card]
    previous_timer = 0
    previous_hp = victim.hp.hit_points
    records = {}
    for step in range(1, steps + 1):
        battle.step()
        timer = attacker.target.attack_timer_ms
        records[step] = {
            "time": battle.time_ms,
            "timer": timer,
            "increment": timer - previous_timer,
            "hit": timer // hit_speed > previous_timer // hit_speed,
            "hp_drop": previous_hp - victim.hp.hit_points,
            "hit_multiplier": attacker.attack_multiplier(),
            "walk_multiplier": attacker.status_multiplier(),
            "stun_until": attacker.stun_until_ms,
        }
        previous_timer = timer
        previous_hp = victim.hp.hit_points
    return records


def _hit_steps(records):
    return [step for step, row in records.items() if row["hit"]]


class SpellPayloadTest(unittest.TestCase):
    def test_rows_publish_the_three_step_multipliers(self):
        rows = {
            # card: (speed, hit speed, spawn speed, stacking)
            "Poison": (-15, 0, 0, True),
            "Earthquake": (-50, 0, 0, True),
            # real game > crforge (2026-12): Rage buff is +30%; was 135/135/135
            "Rage": (130, 130, 130, False),
            "Freeze": (-100, -100, -100, False),
        }
        for card, (speed, hit, spawn, stacking) in rows.items():
            buff = SPELLS[card]["buff_data"]
            self.assertEqual(buff["speed_multiplier"], speed, card)
            self.assertEqual(buff["hit_speed_multiplier"], hit, card)
            self.assertEqual(buff["spawn_speed_multiplier"], spawn, card)
            self.assertEqual(buff["enable_stacking"], stacking, card)
        # Rage is the only positive one; its zone refreshes on the row's
        # own 300 ms hit_speed, so it re-applies every 300 ms.
        self.assertEqual(SPELLS["Rage"]["hit_speed"], 300)
        # real game > crforge (2026-12): Rage buff_time 1000 ms; was 2000
        self.assertEqual(SPELLS["Rage"]["buff_time"], 1000)
        self.assertEqual(SPELLS["Poison"]["buff_time"], 1000)
        self.assertEqual(SPELLS["Earthquake"]["buff_time"], 1000)
        # real game > crforge (2026-12): Freeze stun 3500 ms; was 4000
        self.assertEqual(SPELLS["Freeze"]["buff_time"], 3500)


class WalkTimingTest(unittest.TestCase):
    # Measured per-tick Euclidean displacement from (9000, 20000) on the
    # 2-axis rounded route. Budget is the exact walk budget.
    CASES = {
        None: (60, 59.68, 1.0),
        "Poison": (51, 50.25, 0.85),
        "Earthquake": (30, 29.16, 0.50),
        # real game > crforge (2026-12): Rage +30% -> budget 78, 77.18 a
        # tick, x1.30; was (81, 79.92, 1.35)
        "Rage": (78, 77.18, 1.30),
    }

    def test_all_three_units_walk_the_same_budget(self):
        for card in UNITS:
            for spell, (budget, distance, multiplier) in self.CASES.items():
                side = 0 if spell == "Rage" else 1
                battle = Battle()
                unit = _spawn(battle, side, card, *WALK)
                if spell:
                    _cast(battle, 0, spell, *WALK)
                records = _walk_records(battle, unit, 25)

                # Steps 22-24 are after deploy and on the stable part of
                # the route, away from a 1000 ms refresh boundary.
                for step in (22, 23, 24):
                    self.assertAlmostEqual(records[step]["delta"], distance,
                                           delta=0.02, msg=(card, spell, step))
                self.assertEqual(records[24]["budget"], budget, (card, spell))
                self.assertAlmostEqual(records[24]["multiplier"], multiplier,
                                       places=4, msg=(card, spell))
                self.assertEqual(records[24]["state"], 1, (card, spell))

    def test_speed_ratio_matches_the_multiplier(self):
        def distance(card, spell):
            side = 0 if spell == "Rage" else 1
            battle = Battle()
            unit = _spawn(battle, side, card, *WALK)
            if spell:
                _cast(battle, 0, spell, *WALK)
            return _walk_records(battle, unit, 24)[24]["delta"]

        for card in UNITS:
            normal = distance(card, None)
            self.assertAlmostEqual(distance(card, "Poison") / normal, 0.85, delta=0.02)
            self.assertAlmostEqual(distance(card, "Earthquake") / normal, 0.50, delta=0.02)
            # real game > crforge (2026-12): Rage +30%; was 1.35
            self.assertAlmostEqual(distance(card, "Rage") / normal, 1.30, delta=0.02)


class CastTickTest(unittest.TestCase):
    """The buff is applied before the unit pass of the cast's own tick."""

    def test_cast_at_2000_changes_the_very_next_tick(self):
        cases = {
            # spell: (side, step 40 distance, step 41 distance, budget, mult)
            # Poison's step-41 delta was 50.33 before 3abdf64 [reroute]: the
            # route the Knight walks now has 24 waypoints, not 33, so its
            # heading differs and the integer 51-unit step measures 49.68
            # (it alternates 49.68/50.33). Budget and multiplier, which are
            # what this test is about, are unchanged.
            "Poison": (1, 59.20, 49.68, 51, 0.85),
            "Earthquake": (1, 59.20, 29.07, 30, 0.50),
            # real game > crforge (2026-12): Rage +30%; was (0, 59.20, 80.16, 81, 1.35)
            "Rage": (0, 59.20, 77.34, 78, 1.30),
            "Freeze": (1, 59.20, 0.00, 0, 1.00),
        }
        for spell, (side, before, after, budget, multiplier) in cases.items():
            battle = Battle()
            unit = _spawn(battle, side, "Knight", *WALK)
            _cast(battle, 0, spell, *WALK, at_ms=2000)
            records = _walk_records(battle, unit, 43)

            # Step 40 ends at 2000 ms and is the last buff-free tick;
            # step 41 starts at 2000 and is the first buffed tick.
            self.assertEqual(records[40]["time"], 2000)
            self.assertEqual(records[41]["time"], 2050)
            self.assertEqual(round(records[40]["delta"], 2), before, spell)
            self.assertEqual(round(records[41]["delta"], 2), after, spell)
            self.assertEqual(records[41]["budget"], budget, spell)
            self.assertAlmostEqual(records[41]["multiplier"], multiplier,
                                   places=4, msg=spell)

    def test_freeze_is_a_stun_not_a_zero_multiplier(self):
        battle = Battle()
        unit = _spawn(battle, 1, "Knight", *WALK)
        _cast(battle, 0, "Freeze", *WALK, at_ms=2000)
        records = _walk_records(battle, unit, 43)
        # The -100 speed row takes the stun path: the status multiplier
        # stays 1.0, the speed budget is 0 and the stun window is 2000+3500.
        self.assertEqual(records[41]["multiplier"], 1.0)
        self.assertEqual(records[41]["budget"], 0)
        # real game > crforge (2026-12): Freeze stun 3500 ms; was 6000
        self.assertEqual(records[41]["stun_until"], 5500)
        self.assertEqual(records[41]["delta"], 0.0)


class BuffWindowTest(unittest.TestCase):
    def _stationary(self, side, card, spell, hp=10 ** 9):
        battle = Battle()
        unit = _spawn(battle, side, card, *NEUTRAL, wait_ms=200000)
        unit.hp.hit_points = hp
        _cast(battle, 0, spell, *NEUTRAL)
        return battle, unit

    def _after(self, battle, unit, steps):
        rows = {}
        for step in range(1, max(steps) + 1):
            battle.step()
            if step in steps:
                rows[step] = (battle.time_ms, unit.status_multiplier(),
                              unit.slow_until_ms)
        return rows

    def test_poison_starts_at_cast_and_ends_at_9000(self):
        battle, unit = self._stationary(1, "Knight", "Poison")
        rows = self._after(battle, unit, (1, 21, 41, 179, 180))
        self.assertEqual(rows[1][0], 50)
        self.assertAlmostEqual(rows[1][1], 0.85)
        self.assertEqual(rows[1][2], 1000)       # first 1000 ms instance
        self.assertEqual(rows[21][2], 2000)      # 1000 ms refresh
        self.assertEqual(rows[41][2], 3000)      # 2000 ms refresh
        self.assertAlmostEqual(rows[179][1], 0.85)
        self.assertEqual(rows[179][2], 9000)     # last 8000 ms application
        self.assertEqual(rows[180][0], 9000)
        self.assertEqual(rows[180][1], 1.0)      # expires on the 9000 tick
        self.assertEqual(rows[180][2], 0)

    def test_earthquake_starts_at_cast_and_ends_at_4000(self):
        battle, unit = self._stationary(1, "Knight", "Earthquake")
        rows = self._after(battle, unit, (1, 21, 79, 80))
        self.assertEqual(rows[1][2], 1000)
        self.assertAlmostEqual(rows[21][1], 0.50)
        self.assertEqual(rows[21][2], 2000)
        self.assertAlmostEqual(rows[79][1], 0.50)
        self.assertEqual(rows[79][2], 4000)      # last 3000 ms application
        self.assertEqual(rows[80][0], 4000)
        self.assertEqual(rows[80][1], 1.0)
        self.assertEqual(rows[80][2], 0)

    def test_rage_refreshes_every_300_and_ends_at_8000(self):
        battle, unit = self._stationary(0, "Knight", "Rage")
        # real game > crforge (2026-12): Rage +30%, buff_time 1000, life
        # 4500, so the last application (4500) runs to 5500; was 1.35,
        # 2000/2300/2600 windows and an 8000 end at steps 159/160
        rows = self._after(battle, unit, (1, 7, 13, 109, 110))
        self.assertAlmostEqual(rows[1][1], 1.30)
        self.assertEqual(rows[1][2], 1000)
        self.assertEqual(rows[7][0], 350)
        self.assertEqual(rows[7][2], 1300)       # 300 ms refresh
        self.assertEqual(rows[13][2], 1600)
        self.assertAlmostEqual(rows[109][1], 1.30)
        self.assertEqual(rows[109][2], 5500)     # last 4500 ms application
        self.assertEqual(rows[110][0], 5500)
        self.assertEqual(rows[110][1], 1.0)
        self.assertEqual(rows[110][2], 0)


class MovementResumeTest(unittest.TestCase):
    def test_poison_keeps_moving_then_resumes_at_6000(self):
        battle = Battle()
        unit = _spawn(battle, 1, "Knight", *WALK)
        _cast(battle, 0, "Poison", *WALK)
        records = _walk_records(battle, unit, 121)

        # Moving starts at step 21 (deploy ends at 1000 ms), already slowed.
        self.assertEqual(records[20]["state"], 1)
        self.assertEqual(records[20]["delta"], 0.0)
        self.assertEqual(records[21]["budget"], 51)
        self.assertAlmostEqual(records[21]["multiplier"], 0.85)
        self.assertGreater(records[21]["delta"], 45.0)
        self.assertLess(records[21]["delta"], 55.0)

        # The Knight leaves the 3500 radius; the last application is at
        # 5000 ms and the 1000 ms instance runs out at 6000. Step 120
        # (5950 -> 6000) is still slowed, step 121 (6000 -> 6050) is full.
        self.assertEqual(records[120]["time"], 6000)
        self.assertEqual(records[120]["slow_until"], 6000)
        self.assertGreater(records[120]["delta"], 45.0)
        self.assertLess(records[120]["delta"], 55.0)
        self.assertEqual(records[121]["time"], 6050)
        self.assertEqual(records[121]["slow_until"], 0)
        self.assertEqual(records[121]["budget"], 60)
        self.assertGreater(records[121]["delta"], 55.0)

    def test_earthquake_resumes_on_the_4000_tick(self):
        battle = Battle()
        unit = _spawn(battle, 1, "Knight", *WALK)
        _cast(battle, 0, "Earthquake", *WALK)
        records = _walk_records(battle, unit, 82)

        self.assertEqual(records[80]["time"], 4000)
        self.assertEqual(records[80]["slow_until"], 4000)
        self.assertGreater(records[80]["delta"], 25.0)
        self.assertLess(records[80]["delta"], 35.0)
        self.assertEqual(records[81]["time"], 4050)
        self.assertEqual(records[81]["slow_until"], 0)
        self.assertEqual(records[81]["budget"], 60)
        self.assertGreater(records[81]["delta"], 55.0)

    def test_freeze_moves_zero_then_resumes_on_the_4000_tick(self):
        battle = Battle()
        unit = _spawn(battle, 1, "Knight", *WALK)
        _cast(battle, 0, "Freeze", *WALK)
        records = _walk_records(battle, unit, 82)

        # The unit is already in MOVING at 21 and stays there, but the
        # stun holds the budget at 0 and every step is 0 units.
        # real game > crforge (2026-12): Freeze stun 3500 ms, so the thaw
        # is on the 3500 tick (step 70/71); was 4000 (steps 79/80/81)
        self.assertEqual(records[20]["state"], 1)
        for step in (21, 40, 69):
            self.assertEqual(records[step]["state"], 1)
            self.assertEqual(records[step]["budget"], 0)
            self.assertEqual(records[step]["delta"], 0.0)

        # Step 70 covers 3450 -> 3500 and is still frozen; after it the
        # stun window has just run out, so the post-step read is 60 even
        # though no ground was covered. Step 71 is the first moving one.
        self.assertEqual(records[70]["time"], 3500)
        self.assertEqual(records[70]["stun_until"], 3500)
        self.assertEqual(records[70]["delta"], 0.0)
        self.assertEqual(records[70]["budget"], 60)
        self.assertEqual(records[71]["time"], 3550)
        self.assertEqual(records[71]["budget"], 60)
        self.assertGreater(records[71]["delta"], 55.0)


class AttackCadenceTest(unittest.TestCase):
    def test_normal_and_rage_hit_ticks(self):
        expected = {
            # card: (normal ticks, rage ticks)
            # real game > crforge (2026-12): Rage +30% (65 ms steps) and
            # Musketeer load_time 300 (hits 2 ticks earlier); was Knight
            # rage [28, 46, 64], Musketeer ([36, 56, 76], [32, 47, 62]),
            # Witch rage [31, 47, 64]
            "Knight": ([30, 54, 78], [28, 47, 65]),
            "Musketeer": ([34, 54, 74], [31, 47, 62]),
            "Witch": ([34, 56, 78], [31, 48, 65]),
        }
        for card, (normal, raged) in expected.items():
            battle, attacker, victim = _attack_battle(card)
            records = _attack_records(battle, attacker, victim, card, 80)
            self.assertEqual(_hit_steps(records)[:3], normal, card)
            self.assertEqual(records[80]["hit_multiplier"], 1.0, card)

            battle, attacker, victim = _attack_battle(card)
            _cast(battle, 0, "Rage", *NEUTRAL)
            records = _attack_records(battle, attacker, victim, card, 80)
            self.assertEqual(_hit_steps(records)[:3], raged, card)
            # real game > crforge (2026-12): Rage +30%; was 1.35
            self.assertEqual(records[80]["hit_multiplier"], 1.30, card)

    def test_rage_step_rises_from_50_to_67_per_tick(self):
        # real game > crforge (2026-12): Rage +30% makes the raged step 65,
        # not 67 (method name kept); Musketeer load_time 300 moves its
        # window to (34, 54); was Musketeer (36, 56) and {67}
        windows = {
            # card: (first hit, second hit) normal window lies between them
            "Knight": (30, 54),
            "Musketeer": (34, 54),
            "Witch": (34, 56),
        }
        for card, (first, second) in windows.items():
            battle, attacker, victim = _attack_battle(card)
            normal = _attack_records(battle, attacker, victim, card, second)
            normal_steps = {normal[s]["increment"]
                            for s in range(first + 2, second)}
            self.assertEqual(normal_steps, {50}, card)

            battle, attacker, victim = _attack_battle(card)
            _cast(battle, 0, "Rage", *NEUTRAL)
            raged = _attack_records(battle, attacker, victim, card, 46)
            raged_steps = {raged[s]["increment"]
                           for s in range(first + 2, 46)}
            self.assertEqual(raged_steps, {65}, card)

    def test_measured_intervals_and_quantisation(self):
        # The row's hit_speed is a millisecond interval; Rage's 130 scales
        # the 50 ms step to 65, so the interval shrinks (it is not a
        # 1300 ms interval). Integer ticks quantise the ideal:
        #   1200 / 1.30 = 923.1 -> 18/19 ticks
        #   1000 / 1.30 = 769.2 -> 15/16 ticks
        #   1100 / 1.30 = 846.2 -> 17 ticks
        # real game > crforge (2026-12): Rage +30% and only 4500 ms long
        # (intervals after the 5500 expiry are left out); was Knight
        # [18, 18, 18], Musketeer [15, 15, 15], Witch [16, 17, 16, 17, 16, 16]
        expected = {
            "Knight": (1200, [19, 18, 19, 18]),
            "Musketeer": (1000, [16, 15, 15, 16, 15]),
            "Witch": (1100, [17, 17, 17, 17]),
        }
        for card, (row_interval, intervals) in expected.items():
            self.assertEqual(CARDS[card]["hit_speed"], row_interval, card)
            battle, attacker, victim = _attack_battle(card)
            _cast(battle, 0, "Rage", *NEUTRAL)
            records = _attack_records(battle, attacker, victim, card, 130)
            ticks = _hit_steps(records)
            diffs = [b - a for a, b in zip(ticks, ticks[1:])]
            self.assertEqual(diffs[:len(intervals)], intervals, card)

    def test_damage_arrival_matches_the_hit_tick_except_the_witch_projectile(self):
        expected = {
            # card: (hit ticks, hp-drop ticks)
            "Knight": ([30, 54, 78], [30, 54, 78]),
            # real game > crforge (2026-12): Musketeer load_time 300, its
            # shots land 2 ticks earlier; was ([36, 56, 76], [36, 56, 76])
            "Musketeer": ([34, 54, 74], [34, 54, 74]),
            "Witch": ([34, 56, 78], [35, 57, 79]),
        }
        for card, (hits, drops) in expected.items():
            battle, attacker, victim = _attack_battle(card)
            records = _attack_records(battle, attacker, victim, card, 80)
            self.assertEqual(_hit_steps(records)[:3], hits, card)
            self.assertEqual([s for s, row in records.items()
                              if row["hp_drop"]][:3], drops, card)

    def test_rage_ends_at_8000_and_the_normal_interval_returns(self):
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 0, "Rage", *NEUTRAL)
        records = _attack_records(battle, attacker, victim, "Knight", 176)
        ticks = _hit_steps(records)
        # real game > crforge (2026-12): Rage +30%, life 4500 and buff_time
        # 1000 end the buff at 5500, not 8000 (method name kept); was hits
        # 153 -> 175 around an 8000 expiry at steps 159/160 and 1.35
        self.assertIn(102, ticks)           # 5100 ms, still raged
        self.assertIn(123, ticks)           # 6150 ms, after the 5500 expiry
        self.assertEqual(records[109]["hit_multiplier"], 1.30)
        self.assertEqual(records[110]["time"], 5500)
        self.assertEqual(records[110]["hit_multiplier"], 1.0)
        # 5100 -> 6150 is 1050 ms: 65-steps until 5500 then 50s after it.
        self.assertEqual(ticks[ticks.index(102) + 1], 123)


class SlowAttackBoundaryTest(unittest.TestCase):
    def test_poison_slows_the_walk_but_not_the_attack(self):
        expected = {
            # card: normal next hit (2000 ms cast, first hit after it)
            "Knight": 54,
            # real game > crforge (2026-12): Musketeer load_time 300, hits 2
            # ticks earlier; was 56
            "Musketeer": 54,
            "Witch": 56,
        }
        for card, first_after in expected.items():
            battle, attacker, victim = _attack_battle(card)
            _cast(battle, 1, "Poison", *NEUTRAL, at_ms=2000)
            records = _attack_records(battle, attacker, victim, card, 80)
            self.assertEqual(records[41]["increment"], 50, card)
            self.assertAlmostEqual(records[41]["walk_multiplier"], 0.85,
                                   places=4, msg=card)
            self.assertEqual(records[41]["hit_multiplier"], 1.0, card)
            self.assertIn(first_after, _hit_steps(records), card)

    def test_rage_mid_attack_pulls_the_next_hit_forward(self):
        # Rage is cast on the attack's own side at 2000 ms. The first
        # attack tick after it is 41, whose step is 65 instead of 50.
        # real game > crforge (2026-12): Rage +30% (step 65, x1.30) and
        # Musketeer load_time 300; was step 67, x1.35, Musketeer (56, 52),
        # Witch (56, 52)
        expected = {
            # card: (normal next hit, raged next hit)
            "Knight": (54, 51),
            "Musketeer": (54, 51),
            "Witch": (56, 53),
        }
        for card, (normal_hit, raged_hit) in expected.items():
            battle, attacker, victim = _attack_battle(card)
            _cast(battle, 0, "Rage", *NEUTRAL, at_ms=2000)
            records = _attack_records(battle, attacker, victim, card, 75)
            self.assertEqual(records[41]["increment"], 65, card)
            self.assertEqual(records[41]["hit_multiplier"], 1.30, card)
            self.assertIn(raged_hit, _hit_steps(records), card)
            self.assertNotIn(normal_hit, _hit_steps(records), card)

    def test_freeze_holds_the_wind_up_and_hits_after_the_thaw(self):
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=1400)
        records = _attack_records(battle, attacker, victim, "Knight", 160)

        # At 1400 the strike is already in progress: timer 1100 of 1200.
        self.assertEqual(records[28]["time"], 1400)
        self.assertEqual(records[28]["timer"], 1100)
        self.assertEqual(records[28]["stun_until"], 0)
        # The freeze is processed first on the next tick: the step is 0, so
        # the timer is held at 1100, not cleared, and no hit lands while the
        # stun window (1400 -> 4900) runs.
        # real game > crforge (2026-12): Freeze stun 3500 ms, so every step
        # below is 10 ticks (500 ms) earlier; was stun 5400, held to step
        # 108, resume 109, hits [110, 134, 158] at [5500, 6700, 7900]
        self.assertEqual(records[29]["time"], 1450)
        self.assertEqual(records[29]["timer"], 1100)
        self.assertEqual(records[29]["increment"], 0)
        self.assertEqual(records[29]["stun_until"], 4900)
        for step in (30, 80, 98):
            self.assertEqual(records[step]["timer"], 1100, step)
            self.assertEqual(records[step]["increment"], 0, step)
        ticks = _hit_steps(records)
        self.assertNotIn(30, ticks)

        # The thaw is at 4900: step 99 (4950) is the first advancing tick and
        # the held 1100 crosses 1200 on step 100 (5000), 100 ms after the thaw.
        self.assertEqual(records[99]["timer"], 1150)
        self.assertEqual(records[99]["increment"], 50)
        self.assertEqual(ticks[:3], [100, 124, 148])
        self.assertEqual([records[s]["time"] for s in ticks[:3]], [5000, 6200, 7400])

    def test_freeze_landing_late_in_the_wind_up_also_holds_it(self):
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=1450)
        records = _attack_records(battle, attacker, victim, "Knight", 160)
        # Step 29 covers 1400 -> 1450 and still advances; the freeze lands at
        # its end, so the held timer is 1150 and the stun runs to 4950.
        self.assertEqual(records[29]["timer"], 1150)
        # real game > crforge (2026-12): Freeze stun 3500 ms; was 5450 and
        # hits [110, 134]
        self.assertEqual(attacker.stun_until_ms, 4950)
        self.assertEqual(records[30]["timer"], 1150)
        self.assertEqual(records[30]["increment"], 0)
        ticks = _hit_steps(records)
        self.assertNotIn(30, ticks)
        self.assertEqual(ticks[:2], [100, 124])

    def test_stun_before_any_wind_up_delays_the_first_hit(self):
        # Freeze on the still-deploying attacker at 0 ms: no wind-up exists
        # yet, so nothing is held, but the first hit cannot land before the
        # 3500 ms thaw. A fresh load is credited whole on the thaw tick, so
        # the strike is the usual 500 ms later, at 4000.
        # real game > crforge (2026-12): Freeze stun 3500 ms; was a 4000
        # thaw (step 80) and hits [90, 114] at [4500, 5700]
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=0)
        records = _attack_records(battle, attacker, victim, "Knight", 130)

        self.assertEqual(attacker.stun_until_ms, 3500)
        for step in (20, 40, 70):
            self.assertEqual(records[step]["timer"], 0, step)
            self.assertEqual(records[step]["stun_until"], 3500, step)
        ticks = _hit_steps(records)
        self.assertEqual(records[70]["time"], 3500)
        self.assertEqual(ticks[:2], [80, 104])
        self.assertEqual([records[s]["time"] for s in ticks[:2]], [4000, 5200])

    def test_stun_at_the_load_boundary_holds_a_zero_timer(self):
        # Freeze at 1000 ms: the deploy is over and the first attack visit
        # would credit the load, but the stun zeroes the step first. The
        # timer stays 0 through the 4500 thaw and the whole load is credited
        # on the first free tick, giving the first hit 500 ms later at 5000.
        # real game > crforge (2026-12): Freeze stun 3500 ms; was a 5000
        # thaw, held to step 100, 750 at step 101 (5050), first hit 110 (5500)
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=1000)
        records = _attack_records(battle, attacker, victim, "Knight", 130)

        self.assertEqual(records[20]["timer"], 0)
        self.assertEqual(records[21]["time"], 1050)
        self.assertEqual(records[21]["stun_until"], 4500)
        for step in (21, 60, 90):
            self.assertEqual(records[step]["timer"], 0, step)
            self.assertEqual(records[step]["increment"], 0, step)
        self.assertEqual(records[91]["time"], 4550)
        self.assertEqual(records[91]["timer"], 750)
        ticks = _hit_steps(records)
        self.assertEqual(ticks[:1], [100])
        self.assertEqual(records[100]["time"], 5000)

    def test_back_to_back_stuns_hold_the_same_timer(self):
        # A second Freeze at 4500 extends the stun to 8000 with no free tick
        # between them; the 1100 timer held at 1400 is still 1100 at 8000
        # and lands the held hit at 8100, 100 ms after the thaw.
        # real game > crforge (2026-12): Freeze stun 3500 ms. The first stun
        # now thaws at 4900, so the second cast moves from 5000 to 4500 to
        # keep the "no free tick between them" premise; was casts 1400/5000,
        # stun 5400 -> 9000, resume 181 (9050), hit 182 (9100)
        battle, attacker, victim = _attack_battle("Knight")
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=1400)
        _cast(battle, 1, "Freeze", *NEUTRAL, at_ms=4500)
        records = _attack_records(battle, attacker, victim, "Knight", 200)

        self.assertEqual(records[28]["timer"], 1100)
        self.assertEqual(records[29]["stun_until"], 4900)
        for step in (29, 108, 160):
            self.assertEqual(records[step]["timer"], 1100, step)
            self.assertEqual(records[step]["increment"], 0, step)
        self.assertEqual(records[108]["stun_until"], 8000)
        self.assertEqual(records[161]["time"], 8050)
        self.assertEqual(records[161]["timer"], 1150)
        ticks = _hit_steps(records)
        self.assertEqual(ticks[:1], [162])
        self.assertEqual(records[162]["time"], 8100)



class StackingTest(unittest.TestCase):
    def _victim(self, side=1, card="Knight"):
        battle = Battle()
        unit = _spawn(battle, side, card, *NEUTRAL, wait_ms=200000)
        unit.hp.hit_points = 10 ** 9
        return battle, unit

    def _status(self, battle, unit, steps):
        rows = {}
        for step in range(1, max(steps) + 1):
            battle.step()
            if step in steps:
                rows[step] = (battle.time_ms, unit.status_multiplier(),
                              unit.slow_until_ms, len(unit.status_buffs))
        return rows

    def test_two_poison_casts_keep_two_instances_not_a_product(self):
        battle, unit = self._victim()
        _cast(battle, 0, "Poison", *NEUTRAL, at_ms=0)
        _cast(battle, 0, "Poison", *NEUTRAL, at_ms=1000)
        rows = self._status(battle, unit, (21, 161, 179, 181, 199, 201))

        self.assertEqual(rows[21][3], 2)                 # two sources
        self.assertAlmostEqual(rows[21][1], 0.85, places=4)
        self.assertNotAlmostEqual(rows[21][1], 0.85 * 0.85, places=4)
        self.assertEqual(rows[161][2], 9000)             # both refreshed
        self.assertEqual(rows[179][3], 2)
        self.assertEqual(rows[179][2], 9000)
        # The 0 ms zone's instance ends at 9000; the 1000 ms zone's last
        # application at 9000 runs to 10000.
        self.assertEqual(rows[181][0], 9050)
        self.assertEqual(rows[181][3], 1)
        self.assertAlmostEqual(rows[181][1], 0.85, places=4)
        self.assertEqual(rows[181][2], 10000)
        self.assertEqual(rows[201][0], 10050)
        self.assertEqual(rows[201][1], 1.0)
        self.assertEqual(rows[201][2], 0)

    def test_poison_and_earthquake_take_the_stronger_slow_then_poison_tail(self):
        battle, unit = self._victim()
        _cast(battle, 0, "Poison", *NEUTRAL, at_ms=0)
        _cast(battle, 0, "Earthquake", *NEUTRAL, at_ms=0)
        rows = self._status(battle, unit, (21, 79, 81, 161, 181))

        self.assertEqual(rows[21][3], 2)
        self.assertAlmostEqual(rows[21][1], 0.50, places=4)
        self.assertNotAlmostEqual(rows[21][1], 0.50 * 0.85, places=4)
        self.assertEqual(rows[79][2], 4000)              # EQ's last window
        # 4000: Earthquake is gone, Poison re-applies on the same tick.
        self.assertEqual(rows[81][0], 4050)
        self.assertAlmostEqual(rows[81][1], 0.85, places=4)
        self.assertEqual(rows[81][2], 5000)
        self.assertEqual(rows[161][2], 9000)
        self.assertEqual(rows[181][0], 9050)
        self.assertEqual(rows[181][1], 1.0)
        self.assertEqual(rows[181][2], 0)

    def test_rage_and_poison_multiply_then_rage_expiry_leaves_slow(self):
        battle, unit = self._victim(side=0)
        _cast(battle, 0, "Rage", *NEUTRAL, at_ms=0)
        _cast(battle, 1, "Poison", *NEUTRAL, at_ms=0)
        # real game > crforge (2026-12): Rage +30%, buff_time 1000, life
        # 4500: Rage's last application is at 4500 and ends at 5500, so the
        # boost+slow window closes at step 110 instead of 160; was
        # 1.35 * 0.85, rows[21] until 2900 (Rage's 2000 ms buff), rows[159]
        # both until 8000 and the Rage-gone check at step 161 (8050)
        rows = self._status(battle, unit, (21, 109, 111, 179, 181))

        self.assertEqual(rows[21][3], 2)
        self.assertAlmostEqual(rows[21][1], 1.30 * 0.85, places=4)
        self.assertEqual(rows[21][2], 2000)              # Poison's 1000 ms window
        # Rage's last application at 4500 runs to 5500; Poison keeps
        # re-applying until its 8000 life, for a 9000 tail.
        self.assertEqual(rows[109][3], 2)
        self.assertEqual(rows[109][2], 6000)
        self.assertAlmostEqual(rows[109][1], 1.30 * 0.85, places=4)
        self.assertEqual(rows[111][0], 5550)
        self.assertEqual(rows[111][3], 1)
        self.assertAlmostEqual(rows[111][1], 0.85, places=4)
        self.assertEqual(rows[111][2], 6000)
        self.assertEqual(rows[179][2], 9000)
        self.assertEqual(rows[181][0], 9050)
        self.assertEqual(rows[181][1], 1.0)
        self.assertEqual(rows[181][2], 0)

    def test_multiplied_speed_budget_is_69(self):
        battle, unit = self._victim(side=0)
        _cast(battle, 0, "Rage", *NEUTRAL, at_ms=0)
        _cast(battle, 1, "Poison", *NEUTRAL, at_ms=0)
        _advance(battle, 1050)
        # 60 * int(round(1.105 * 100)) // 100 = 60 * 110 // 100 = 66.
        # real game > crforge (2026-12): Rage +30% (1.30 * 0.85 = 1.105,
        # budget 66, method name kept); was 1.1475, 69 and 1.35
        self.assertAlmostEqual(unit.status_multiplier(), 1.105, places=4)
        self.assertEqual(unit.movement_queries.speed_budget(), 66)
        self.assertEqual(unit.attack_multiplier(), 1.30)


class SpawnerCadenceTest(unittest.TestCase):
    def _witch(self, side, spell=None):
        battle = Battle()
        witch = _spawn(battle, side, "Witch", *NEUTRAL)
        witch.hp.hit_points = 10 ** 9
        if spell:
            _cast(battle, 0, spell, *NEUTRAL, at_ms=0)
        return battle, witch

    def _fires(self, battle, witch, steps):
        previous = witch.spawn_elapsed
        fires = []
        for step in range(1, steps + 1):
            battle.step()
            if witch.spawn_elapsed < previous:
                fires.append((step, battle.time_ms,
                              witch.spawn_next_wait, witch.stun_until_ms))
            previous = witch.spawn_elapsed
        return fires

    # Re-pinned 2026-11-30: the spawner timer was ported to crforge's rule in
    # bbed548/0550411 (start at SpawnStartTime 1000 on the deploy-ending
    # visit 20, lose spawnRate()/2 a visit, carry the overshoot), so the
    # first wave is at visit 39 (1950 ms), not 7000 ms. These are the same
    # numbers test_spawner_cadence.SpawnerBuffRateTest pins.

    def test_normal_witch_fires_at_1950_then_every_7000(self):
        battle, witch = self._witch(1)
        fires = self._fires(battle, witch, 420)
        self.assertEqual([f[1] for f in fires], [1950, 8950, 15950])
        self.assertEqual([f[2] for f in fires], [7000, 7000, 7000])
        # The row's whole wave of 4 is made inside the firing visit, so it is
        # seen on the firing tick itself.
        battle, witch = self._witch(1)
        skeletons = []
        seen = set()
        for step in range(1, 145):
            battle.step()
            for unit in battle.units:
                if unit.card == "Skeleton" and unit.id not in seen:
                    seen.add(unit.id)
                    skeletons.append((step, battle.time_ms))
        self.assertEqual(skeletons, [(39, 1950)] * 4)

    def test_poison_and_earthquake_do_not_touch_the_spawner(self):
        for spell in ("Poison", "Earthquake"):
            battle, witch = self._witch(1, spell)
            fires = self._fires(battle, witch, 420)
            self.assertEqual([f[1] for f in fires], [1950, 8950, 15950], spell)

    def test_freeze_holds_the_timer_for_the_stun(self):
        # Stunned 0..3500 ms: the timer is held (NO_SUMMON) and its 1000 ms
        # SpawnStartTime runs from the thaw, firing at 4500.
        # real game > crforge (2026-12): Freeze stun 3500 ms; was fires
        # [5000, 12000, 19000] with stun_until 4000
        battle, witch = self._witch(1, "Freeze")
        fires = self._fires(battle, witch, 420)
        self.assertEqual([f[1] for f in fires], [4500, 11500, 18500])
        self.assertEqual([f[3] for f in fires], [3500, 3500, 3500])

    def test_rage_speeds_the_spawner_while_it_lasts(self):
        # crforge's CharacterEntity.spawner does spawnTimer -= spawnRate()/2:
        # Rage's 130 is 65 ms a visit, so 1000 ms from visit 20 fires at
        # visit 35 (1750 ms). The Witch walks out of the Rage zone and the
        # multiplier is back to 1.0 by 5000 ms, so the following waits are
        # 6200 (partly raged) and 7000 ms.
        # real game > crforge (2026-12): Rage +30% (65 ms a visit); was 135,
        # 67 ms, fires [1700, 7600, 14600] and x1.35.
        # [1750, 7950, 14950] -> [1750, 8050, 15050] (2026-12-02, data-shipped
        # merged with main's replay-reds): the Witch's first wave now stands on
        # her 2000 SpawnRadius ring (liveSpawn), so she walks out of the Rage
        # zone sooner and the partly-raged second wait is 100 ms longer.
        self.assertEqual(SPELLS["Rage"]["buff_data"]["spawn_speed_multiplier"], 130)
        battle, witch = self._witch(0, "Rage")
        fires = self._fires(battle, witch, 420)
        self.assertEqual([f[1] for f in fires], [1750, 8050, 15050])
        battle, witch = self._witch(0, "Rage")
        _advance(battle, 1050)
        self.assertAlmostEqual(witch.status_multiplier(), 1.30, places=4)
        _advance(battle, 5000)
        self.assertAlmostEqual(witch.status_multiplier(), 1.0, places=4)


if __name__ == "__main__":
    unittest.main()
