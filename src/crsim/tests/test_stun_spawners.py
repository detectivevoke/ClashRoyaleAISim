# Audit: what a stun does to the clocks a unit is running. Three stun sources
# are exercised: Zap (buff_time 500 ms), Freeze (buff_time 4000 ms, speed -100)
# and the Ice Spirit's projectile. Every axis is measured, not assumed.
#
# real game > crforge (2026-12): the table below is the crforge-era measure.
# The live rows make Freeze 3500 ms / 148 damage, Musketeer load_time 300 and
# the Ice Spirit row 1100 ms; the pins below carry the re-measured values.
#
# Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
#   CharacterEntity.spawner()                 core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:5777-5818
#   AttackTimerAdvance.advance()              core/src/main/java/org/crforge/core/pathfinding/target/AttackTimerAdvance.java:66-152
#   CombatGate.targetingOn()                  core/src/main/java/org/crforge/core/battle/unit/CombatGate.java:75-120
#   CharacterEntity.HitPointsComponent.visit  core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:5884-5905
#   ProjectileFlight.fly()                    core/src/main/java/org/crforge/core/battle/projectile/ProjectileFlight.java:151-271
#
# Measured on the shipped 16.635.8 rows at level 11, one 50 ms tick per step.
# The cast tick is the step that processes 3000 ms (spawners) or 2250 ms
# (Musketeer), so a 500 ms Zap covers the ten ticks that follow.
#
#   axis                        Zap (500 ms)                    Freeze (4000 ms)             Ice Spirit (1050 ms seen)
#   --------------------------  ------------------------------  ---------------------------  ------------------------
#   (spawner rows re-measured 2026-11-30 on crforge's timer, from the deploy end)
#   Witch 2nd wave (7000 ms)    tick 179 -> 189 (+10)           179 -> 259 (+80)             39 -> 60, 179 -> 200 (+21)
#   Tombstone wave (500/3500)   20,29,99,109,179,189,259,269    20,29,179,189,259,269        20,50,120,130,200,210,
#                               -> 20,29,109,119,189,199,        (the first wave was made   280,290 (the Ice Spirit
#                                 269,279                        before the cast)            lands before tick 29)
#   Furnace wave (5000 ms)      20,119,219 -> 20,129,229        -> 20,199,299                -> 20,140,240
#   Musketeer attack timer      held at 1450 for the 10         held at 1450 for the 80      held at 450 until the
#                               stunned ticks; the shot at       stunned ticks; the shot at   stun ends; the shot at
#                               2750 moves to 3300               6750 stays at 6750 because   2750 moves to 2800
#                                                                the hold is the 500 ms gap
#   Tombstone lifetime          -                               decay untouched; death 622   -
#                                                               -> 413, the cast's 184
#                                                               damage's worth of decay
#   Furnace lifetime            -                               decay untouched; death 582   -
#                                                               -> 460, the same 184
#   Bowler ball in flight       owner zapped at 1750: launch    owner or target frozen at    -
#                               30, impact 45, 291 damage       1750: impact 45, 291
#   Musketeer reference         kept (A) for the whole stun; if A is killed at tick 50 the
#                               port takes B on tick 51, while the stun still runs
#
# Where the port agrees with crforge, and the row that says so:
#   A1 attack timer. The stun zeroes the attack step, not the timer: the timer
#      reads 1450 at the cast and still 1450 on the last stunned tick
#      (AttackTimerAdvance.java:88-93 returns without touching attackTimerMs;
#      battle.py:2082-2087 is the port's note for this).
#   A2 spawner timer. spawn_elapsed stops advancing and the wave lands exactly
#      one stun later (spawner() subtracts spawnRate()/2, 0 under a stun;
#      battle.py:2011-2023).
#   A3 lifetime decay. It keeps its cadence under a freeze: frozen hit points
#      are exactly the unfrozen curve less the cast's 184 damage at every tick
#      (HitPointsComponent.visit runs in its own component pass).
#   A4 projectile in flight. A ball already launched lands on its original tick
#      whether its owner or its target is stunned (no stun gate in
#      ProjectileFlight.fly).
#
# Where the port differs, pinned below:
#   D1 reference (fixed by real-mech's stun gate; re-pinned 2026-12-01 to the
#      crforge behaviour). The port used to keep the reference through the stun
#      and, when that target died, select a replacement on the death tick
#      although the stun was still running. crforge's combat gate
#      drops the reference at every gate under a stun and switches the targeting
#      component off, so it holds none while stunned and selects anew only on
#      the first visit after the stun (CombatGate.java:30-33,105-118).
#   D2 Ice Spirit's stun length. The shipped row this test imports
#      (card_data_all.PROJECTILES) says buff_time 1200; the curated table the
#      battle actually launches from (card_data.PROJECTILES, battle.py:18,848)
#      says 1100. The measured hold is 21 ticks (1050 ms), matching the curated
#      row. The two tables disagree by 100 ms.
#
# Every assertion is the current measured behaviour. No engine file was changed.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import card_data as curated
from crsim.battle import Battle
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS
from crsim.hit_points import HitPoints

SAFE = (9000, 20000)           # side-1 own half: no princess tower reaches it
MUSKETEER_AT = (9000, 14000)
KNIGHT_AT = (9000, 14500)
ICE_SPIRIT_AT = (9000, 19500)  # 500 units from a spawner at SAFE
BOWLER_AT = (9000, 12000)
CANNON_AT = (9000, 15000)

ZAP_STUN = 500
FREEZE_STUN = 3500             # real game > crforge (2026-12): shipped Freeze life/stun 3500; was 4000
# real game > crforge (2026-12): the shipped Ice Spirit freeze is 1100 ms; was 1200
ICE_SPIRIT_ALL_ROW_STUN = 1100   # card_data_all: the shipped projectile row
ICE_SPIRIT_CURATED_STUN = 1100   # card_data: the row the battle launches from
ICE_SPIRIT_HELD_TICKS = 21       # 1050 ms of a spawner's timer, measured
FREEZE_CAST_DAMAGE = 148         # real game > crforge (2026-12): Freeze damage row 58 at level 11; was 184
MUSKETEER_HIT = 217              # one level-11 Musketeer projectile


def _pin(unit):
    """Holds a unit still so only the spell moves its clocks."""
    unit.movement_config = None


def _cast(battle, side, card, x, y):
    battle.pending_spells.append((battle.time_ms, side, card, x, y))


def _spawner(card):
    battle = Battle()
    battle._spawn(1, card, *SAFE)
    parent = [u for u in battle.units if u.side == 1 and u.card == card][-1]
    _pin(parent)
    return battle, parent


def _first_seen(battle, card, seen):
    """Appends the ticks at which side-1 ``card`` children first appear."""
    arrivals = []
    for unit in battle.units:
        if unit.side != 1 or unit.kind in ("king", "princess"):
            continue
        if unit.card == card or unit.id in seen:
            continue
        seen.add(unit.id)
        arrivals.append(battle.tick)
    return arrivals


def _wave(card, spell=None, cast_tick=None, ticks=280):
    """The child arrival ticks, and the parent's (tick, time, stun, elapsed)."""
    battle, parent = _spawner(card)
    seen = set()
    arrivals = []
    elapsed = []
    for tick in range(ticks):
        if spell and tick == cast_tick:
            _cast(battle, 0, spell, *SAFE)
        battle.step()
        arrivals.extend(_first_seen(battle, card, seen))
        elapsed.append((tick + 1, battle.time_ms, parent.stun_until_ms,
                        parent.spawn_elapsed))
    return arrivals, elapsed, battle, parent


def _ice_spirit_wave(card, ticks=280):
    battle, parent = _spawner(card)
    battle._spawn(0, "IceSpirits", *ICE_SPIRIT_AT)
    seen = set()
    arrivals = []
    elapsed = []
    for _ in range(ticks):
        battle.step()
        arrivals.extend(_first_seen(battle, card, seen))
        elapsed.append(parent.spawn_elapsed)
    return arrivals, elapsed


def _musketeer(spell=None, cast_tick=None, ice=False, kill=None, ticks=200):
    """A pinned Musketeer shooting a pinned Knight that cannot hurt it.

    The Knight's damage is zeroed so the melee it tanks never interrupts it, and
    both hit-point pools are raised so nothing dies inside the window. With
    ``kill`` a second Knight stands 500 units further out and the first is killed
    on that tick. Returns the (tick, damage) of every hit, the timer reading on
    the cast tick, the (tick, time, stun, attack timer, reference) series, the
    Musketeer and the two Knights.
    """
    battle = Battle()
    battle._spawn(1, "Musketeer", *MUSKETEER_AT)
    musketeer = [u for u in battle.units
                 if u.side == 1 and u.card == "Musketeer"][-1]
    _pin(musketeer)
    musketeer.hp.hit_points = 100000
    musketeer.hp.maximum = 100000
    knights = []
    targets = (KNIGHT_AT, (9000, 15000)) if kill is not None else (KNIGHT_AT,)
    for x, y in targets:
        battle._spawn(0, "Knight", x, y)
        knight = [u for u in battle.units
                  if u.side == 0 and u.card == "Knight"][-1]
        _pin(knight)
        knight.damage = 0
        knight.hp.hit_points = 100000
        knight.hp.maximum = 100000
        knights.append(knight)
    if ice:
        battle._spawn(0, "IceSpirits", 9000, 13200)
    hits = []
    series = []
    timer_at_cast = None
    previous = knights[0].hp.hit_points
    for tick in range(ticks):
        if spell and tick == cast_tick:
            _cast(battle, 0, spell, *MUSKETEER_AT)
            timer_at_cast = musketeer.target.attack_timer_ms
        if kill is not None and tick == kill:
            knights[0].hp.hit_points = 0
            battle.on_death(knights[0])
        battle.step()
        if knights[0].hp.hit_points < previous:
            hits.append((tick + 1, previous - knights[0].hp.hit_points))
            previous = knights[0].hp.hit_points
        series.append((tick + 1, battle.time_ms, musketeer.stun_until_ms,
                       musketeer.target.attack_timer_ms,
                       musketeer.target.reference))
    return hits, timer_at_cast, series, musketeer, knights


def _projectile_in_flight(spell=None, cast_tick=None, target_spell=None,
                          ticks=80):
    """A pinned Bowler lobbing at a pinned Cannon that deals no damage.

    Returns the tick the ball first appears, the tick it lands, and the damage.
    """
    battle = Battle()
    battle._spawn(1, "Bowler", *BOWLER_AT)
    bowler = [u for u in battle.units if u.side == 1 and u.card == "Bowler"][-1]
    _pin(bowler)
    bowler.hp.hit_points = 100000
    bowler.hp.maximum = 100000
    battle._spawn(0, "Cannon", *CANNON_AT)
    cannon = [u for u in battle.units if u.side == 0 and u.card == "Cannon"][-1]
    _pin(cannon)
    cannon.damage = 0
    cannon.hp.hit_points = 100000
    cannon.hp.maximum = 100000
    launch = impact = damage = None
    previous = cannon.hp.hit_points
    in_flight = False
    for tick in range(ticks):
        if spell and tick == cast_tick:
            _cast(battle, 0, spell, *BOWLER_AT)
        if target_spell and tick == cast_tick:
            _cast(battle, 0, target_spell, *CANNON_AT)
        battle.step()
        balls = [p for p in battle.projectiles if p.name == "BowlerProjectile"]
        if balls and not in_flight:
            in_flight = True
            launch = tick + 1
        # The ball lands when it hits the Cannon. A Bowler boulder rolls on
        # past its target (to its 7000 range) and only then leaves the list,
        # so the hit, not the ball's disappearance, is the landing.
        if in_flight and balls and cannon.id in balls[0].hit_ids:
            impact = tick + 1
            damage = previous - cannon.hp.hit_points
            break
        if in_flight and not balls:
            impact = tick + 1
            damage = previous - cannon.hp.hit_points
            break
        previous = cannon.hp.hit_points
    return launch, impact, damage


class SpellRowsTest(unittest.TestCase):
    """The stun lengths these tests assume, and the two Ice Spirit tables."""

    def test_the_stun_sources_carry_their_time(self):
        self.assertEqual(SPELLS["Zap"]["buff_time"], ZAP_STUN)
        self.assertEqual(SPELLS["Zap"]["buff_data"]["speed_multiplier"], -100)
        self.assertEqual(SPELLS["Freeze"]["buff_time"], FREEZE_STUN)
        self.assertEqual(SPELLS["Freeze"]["buff_data"]["speed_multiplier"], -100)
        self.assertEqual(PROJECTILES["IceSpiritsProjectile"]["buff_time"],
                         ICE_SPIRIT_ALL_ROW_STUN)
        self.assertEqual(
            PROJECTILES["IceSpiritsProjectile"]["target_buff_data"]["speed_multiplier"],
            -100)

    def test_the_curated_projectile_table_agrees(self):
        # D2: the battle launches from card_data.PROJECTILES (battle.py:18,848)
        # and that row is 1100 ms.
        # real game > crforge (2026-12): card_data_all now carries the live
        # 1100 ms too, so the two tables agree; was assertNotEqual (1200 vs 1100)
        # under the name test_the_curated_projectile_table_disagrees_by_100_ms.
        self.assertEqual(
            curated.PROJECTILES["IceSpiritsProjectile"]["buff_time"],
            ICE_SPIRIT_CURATED_STUN)
        self.assertEqual(ICE_SPIRIT_ALL_ROW_STUN, ICE_SPIRIT_CURATED_STUN)

    def test_the_spawner_periods_and_lifetimes(self):
        self.assertEqual(CARDS["Witch"]["spawn_pause_time"], 7000)
        self.assertEqual(CARDS["Witch"]["spawn_interval"], 0)
        self.assertEqual(CARDS["Witch"]["life_time"], 0)
        self.assertEqual(CARDS["Tombstone"]["spawn_interval"], 500)
        self.assertEqual(CARDS["Tombstone"]["spawn_pause_time"], 3500)
        self.assertEqual(CARDS["Tombstone"]["life_time"], 30000)
        self.assertEqual(CARDS["FirespiritHut"]["spawn_pause_time"], 5000)
        self.assertEqual(CARDS["FirespiritHut"]["life_time"], 28000)


class SpawnerWaveHoldTest(unittest.TestCase):
    """A stun freezes the spawner's accumulated time; the wave is held.

    crforge CharacterEntity.spawner() (5777-5818) subtracts spawnRate()/2 from
    its countdown, and spawnRate is 0 under a stun; the port holds spawn_elapsed
    (battle.py:2011-2023). The wave is delayed by exactly the observed stun, and
    a wave already made before the cast is not undone.
    """

    # Re-pinned 2026-11-30 for crforge's spawner timer: it starts at the row's
    # SpawnStartTime on the deploy-ending visit 20 and carries the overshoot
    # (CharacterEntity.spawner: max(timer + next, 1)), so the unstunned waves
    # equal test_spawner_cadence.expected_arrivals (Witch 39, 179; Tombstone
    # 20, 29, 99, 109, ...; FirespiritHut 20, 119, 219). The old pins (141,
    # 11/21/91, 101/201) ran the timer from the play tick. Every stunned
    # arrival is still the unstunned one plus the ticks held: Zap 10, Freeze 80,
    # the Ice Spirit 21. spawn_elapsed counts from the deploy end, so the held
    # value at the 3000 ms cast is that count (Witch 1050, Tombstone 1550).

    def test_the_witch_wave_is_held_by_zap_and_freeze(self):
        base, _, _, _ = _wave("Witch")
        self.assertEqual(base, [39, 39, 39, 39, 179, 179, 179, 179])
        zap, elapsed, _, _ = _wave("Witch", "Zap", 60)
        # The first wave (39) was made before the 3000 ms cast.
        self.assertEqual(zap, [39, 39, 39, 39, 189, 189, 189, 189])
        # The timer sits at 1050 for the ten 50 ms ticks the 500 ms stun lasts,
        # then walks on.
        held = [(t, e) for (t, _, _, e) in elapsed if 61 <= t <= 70]
        self.assertEqual(held, [(t, 1050) for t in range(61, 71)])
        self.assertEqual(dict((t, e) for (t, _, _, e) in elapsed)[71], 1100)
        freeze, _, _, _ = _wave("Witch", "Freeze", 60)
        # real game > crforge (2026-12): Freeze holds 70 ticks (3500 ms), not 80; was 259
        self.assertEqual(freeze, [39, 39, 39, 39, 249, 249, 249, 249])

    def test_the_tombstone_holds_both_its_interval_and_its_pause(self):
        base, _, _, _ = _wave("Tombstone")
        self.assertEqual(base, [20, 29, 99, 109, 179, 189, 259, 269])
        zap, elapsed, _, _ = _wave("Tombstone", "Zap", 60)
        # The 500 ms interval wave (20, 29) was made before the 3000 ms cast;
        # every later arrival is ten ticks later.
        self.assertEqual(zap, [20, 29, 109, 119, 189, 199, 269, 279])
        held = [(t, e) for (t, _, _, e) in elapsed if 61 <= t <= 70]
        self.assertEqual(held, [(t, 1550) for t in range(61, 71)])
        freeze, _, _, _ = _wave("Tombstone", "Freeze", 60)
        # real game > crforge (2026-12): Freeze holds 70 ticks (3500 ms), not 80; was [20, 29, 179, 189, 259, 269]
        self.assertEqual(freeze, [20, 29, 169, 179, 249, 259])

    def test_the_furnace_wave_is_held(self):
        # Re-pinned 2026-12-01 (merge of the shipped-table data): the card plays
        # the reworked Furnace_rework troop (real game since the rework), whose
        # first Fire Spirits come at tick 58 (StartCounterAt 1950 after the
        # deploy) and then every 5 s; was the retired building's [20, 119, 219].
        base, _, _, _ = _wave("FirespiritHut", ticks=300)
        self.assertEqual(base, [58, 158, 258])
        zap, _, _, _ = _wave("FirespiritHut", "Zap", 60, ticks=300)
        self.assertEqual(zap, [58, 168, 268])
        freeze, _, _, _ = _wave("FirespiritHut", "Freeze", 60, ticks=300)
        # Freeze holds 70 ticks (3500 ms); the third wave falls past tick 300.
        self.assertEqual(freeze, [58, 228])

    def test_the_ice_spirit_holds_the_same_timers(self):
        # The measured hold is the curated row's 1100 ms seen as 21 whole
        # ticks: the projectile lands mid-tick, so the timer is held on 21 of
        # them (1050 ms). test_spawners.py pins the same 1050 for the stun.
        # The flat count starts at visit 20: before the deploy ends the timer
        # does not run at all (18 more flat pairs, not a hold).
        for card, base, held in (
                ("Witch", [39, 39, 39, 39, 179, 179, 179, 179],
                 [60, 60, 60, 60, 200, 200, 200, 200]),
                ("Tombstone", [20, 29, 99, 109, 179, 189, 259, 269],
                 [20, 50, 120, 130, 200, 210, 280, 290]),
                # Furnace_rework since 2026-12-01 (was [20, 119, 219] / [20, 140, 240]).
                ("FirespiritHut", [58, 158, 258], [79, 179, 279])):
            with self.subTest(card=card):
                self.assertEqual(_wave(card, ticks=300)[0], base)
                arrivals, elapsed = _ice_spirit_wave(card, ticks=300)
                self.assertEqual(arrivals, held)
                running = elapsed[19:]          # from visit 20, the deploy end
                flat = sum(1 for before, after in zip(running, running[1:])
                           if before == after)
                self.assertEqual(flat, ICE_SPIRIT_HELD_TICKS)


class MusketeerAttackTimerTest(unittest.TestCase):
    """What a stun does to an attack already under way.

    A1: the timer is held, not cleared. Zap at 2250 with the timer reading 1450
    therefore moves the 2750 shot to 3300, and Freeze moves nothing at 6750
    because the freeze ends exactly one held wind-up before it.
    """

    def test_the_unstunned_musketeer_fires_every_second(self):
        hits, _, series, _, _ = _musketeer()
        # real game > crforge (2026-12): Musketeer load_time 300 (was 200), shots
        # land 2 ticks earlier; was [36, 56, ..., 196]
        self.assertEqual([tick for tick, _ in hits],
                         [34, 54, 74, 94, 114, 134, 154, 174, 194])
        self.assertEqual({damage for _, damage in hits}, {MUSKETEER_HIT})
        # The first shot lands at hit_speed after the 200 ms load credit: the
        # timer reads 250 at 1050 and reaches 1000 at 1750.
        timers = {t: timer for (t, _, _, timer, _) in series}
        # real game > crforge (2026-12): 300 ms load credit; was timers[21] 250, 1000 at 36
        self.assertEqual(timers[21], 350)
        self.assertEqual(timers[34], 1000)

    def test_zap_holds_the_timer_and_delays_the_shot_by_the_wind_up(self):
        hits, timer_at_cast, series, _, _ = _musketeer("Zap", 45)
        # real game > crforge (2026-12): Musketeer load_time 300 puts the timer
        # 100 ms further on; was 1450 held, 1500 at 56, 2000 (the shot) at 66
        self.assertEqual(timer_at_cast, 1550)
        timers = {t: (stun, timer) for (t, _, stun, timer, _) in series}
        self.assertEqual(timers[46], (2750, 1550))
        self.assertEqual(timers[55], (2750, 1550))
        self.assertEqual(timers[56], (2750, 1600))
        self.assertEqual(timers[64], (2750, 2000))
        # 2750 would have been the next shot; with 550 ms of wind-up still to
        # run when the stun ends it lands at 3300, and every later shot keeps
        # the same one-second cadence.
        # real game > crforge (2026-12): 450 ms wind-up left, lands at 3200; was [36, 66, ..., 186]
        self.assertEqual([tick for tick, _ in hits],
                         [34, 64, 84, 104, 124, 144, 164, 184])

    def test_freeze_holds_the_timer_for_four_seconds(self):
        hits, timer_at_cast, series, _, _ = _musketeer("Freeze", 45)
        # real game > crforge (2026-12): Freeze 3500 ms ends at 5750 (was 6250)
        # and Musketeer load_time 300 holds the timer at 1550 (was 1450); the
        # shot lands 450 ms after the freeze, at 124 (was 136)
        self.assertEqual(timer_at_cast, 1550)
        timers = {t: (stun, timer) for (t, _, stun, timer, _) in series}
        self.assertEqual(timers[46], (5750, 1550))
        self.assertEqual(timers[90], (5750, 1550))
        self.assertEqual(timers[124], (5750, 2000))
        # The 500 ms of wind-up left when the freeze starts is exactly the gap
        # between the freeze's end (6250) and the base shot at 6750, so the
        # 6750 shot is not moved at all; 156, 176, 196 follow unchanged.
        # real game > crforge (2026-12): with the shorter freeze the shot no
        # longer coincides with the base 6750 shot: it lands at 6200 (tick 124)
        # off the base grid (134); was [36, 136, 156, 176, 196]
        self.assertEqual([tick for tick, _ in hits], [34, 124, 144, 164, 184])

    def test_the_ice_spirit_stun_holds_the_timer(self):
        hits, _, series, _, _ = _musketeer(ice=True)
        self.assertEqual({stun for (_, _, stun, _, _) in series if stun}, {2300})
        timers = {t: timer for (t, _, _, timer, _) in series}
        # real game > crforge (2026-12): Musketeer load_time 300 holds the timer
        # at 550 (was 450) and reaches 1000 at 55 (was 57)
        self.assertEqual(timers[45], 550)
        self.assertEqual(timers[46], 550)
        self.assertEqual(timers[55], 1000)
        # 2750 would have been the shot; the 50 ms the held timer still needed
        # after the stun lands it at 2800.
        # real game > crforge (2026-12): shots 2 ticks earlier; was [57, 77, ..., 197]
        self.assertEqual([tick for tick, _ in hits], [55, 75, 95, 115, 135,
                                                      155, 175, 195])

    def test_the_reference_is_dropped_through_the_stun(self):
        # D1, re-pinned 2026-12-01 (red on main since real-mech's
        # stun gate): was "the port keeps the reference while stunned".  The
        # stun gate (crforge CombatGate.targetingOn) now drops the reference
        # every tick under the stun and reselects once the component is back,
        # as crforge does.  Measured: None on 46-55 (the Zap's stun), a
        # reference again from 56.
        _, _, series, musketeer, _ = _musketeer("Zap", 45)
        references = {t: reference for (t, _, _, _, reference) in series}
        self.assertIsNotNone(references[45])
        self.assertEqual([references[t] for t in range(46, 56)], [None] * 10)
        self.assertIsNotNone(references[56])
        self.assertIsNotNone(musketeer.target.reference)

    def test_a_target_killed_in_the_stun_is_selected_after_the_stun(self):
        _, _, series, _, knights = _musketeer("Zap", 45, kill=50, ticks=80)
        first, second = knights
        taken = {}
        for (tick, _, _, _, reference) in series:
            if reference is None:
                taken[tick] = None
            elif reference.entity is first.entity:
                taken[tick] = "A"
            elif reference.entity is second.entity:
                taken[tick] = "B"
            else:
                taken[tick] = "?"
        # Re-pinned 2026-12-01 (red on main since real-mech's stun
        # gate): was "A held until it dies, B on 51 with the stun running".
        # The stun gate (crforge CombatGate.targetingOn) holds no reference
        # through the stun, so A's death at 50 changes nothing until the stun
        # ends; B is selected on 56.  Measured on the merged engine.
        self.assertEqual(taken[45], "A")
        self.assertEqual([taken[t] for t in range(46, 56)], [None] * 10)
        self.assertEqual({taken[t] for t in range(56, 76)}, {"B"})


class BuildingLifetimeDecayTest(unittest.TestCase):
    """Freeze leaves the lifetime drain alone; only its damage brings death on.

    crforge runs the decay in the hit points' own pass in every state but
    deploying, waiting and spawn-pathfinding (HitPointsComponent.visit,
    CharacterEntity.java:5884-5905), so a stun cannot pause it; the port's
    decay starts on the first tick after the deploy (battle.py:1970-1983).
    """

    def _curve(self, card, spell=None, cast_tick=None, ticks=720):
        battle, unit = _spawner(card)
        curve = {}
        death = None
        for tick in range(ticks):
            if spell and tick == cast_tick:
                _cast(battle, 0, spell, *SAFE)
            battle.step()
            if death is None and unit.removed:
                death = tick + 1
            elif death is None:
                curve[tick + 1] = unit.hp.hit_points
        return curve, death, unit

    def test_the_tombstone_drain_keeps_running_under_freeze(self):
        base, base_death, unit = self._curve("Tombstone")
        self.assertEqual(unit.hp.maximum, 529)
        self.assertEqual(unit.hp.decay_step, 88)
        self.assertEqual(unit.hp.decay_step,
                         HitPoints.decay_step_of(529, 30000))
        # The deploy countdown takes no decay step: 529 holds through tick 21.
        self.assertEqual([base[t] for t in (1, 20, 21, 50, 100, 200, 300, 400)],
                         [529, 529, 529, 503, 459, 371, 283, 195])
        self.assertEqual(base_death, 622)

        frozen, frozen_death, _ = self._curve("Tombstone", "Freeze", 100)
        # From the tick after the cast every point is exactly the cast damage
        # below the unfrozen curve: the drain itself never pauses.
        for tick in (101, 150, 200, 300, 390, 400):
            self.assertEqual(frozen[tick] + FREEZE_CAST_DAMAGE, base[tick], tick)
        # Death comes 209 ticks (10.45 s) earlier: the 184 damage's worth of a
        # 0.88 hit-point step, not the 4000 ms the freeze lasted.
        # real game > crforge (2026-12): Freeze damage 148 (was 184); was 413 / 209
        self.assertEqual(frozen_death, 453)
        self.assertEqual(base_death - frozen_death, 169)

    def test_the_reworked_furnace_does_not_drain(self):
        # Re-pinned 2026-12-01 (merge of the shipped-table data): the card plays
        # Furnace_rework, a troop (real game since the rework; wiki 727 HP at
        # level 11), so it has no life-time drain. The retired FirespiritHut
        # building drained 848 -> 0 over 28 s (death at tick 582); the drain
        # under Freeze stays covered by the Tombstone and Cannon tests above.
        base, base_death, unit = self._curve("FirespiritHut", ticks=400)
        self.assertEqual(unit.row, "Furnace_rework")
        self.assertEqual(unit.hp.maximum, 727)
        self.assertEqual(base[400], base[1])
        self.assertIsNone(base_death)


class ProjectileInFlightTest(unittest.TestCase):
    """A ball already in the air is not held by its owner's or its target's stun.

    A4: crforge has no stun gate in ProjectileFlight.fly; the port's
    _tick_projectiles runs every tick the same way.
    """

    def test_the_bowler_ball_lands_on_schedule(self):
        launch, impact, damage = _projectile_in_flight()
        # Re-pinned 2026-12-01 from (30, 45): the boulder now rolls as a line
        # body (real game: it rolls through its target) and hits the Cannon
        # when its 1000 ProjectileRadius touches the Cannon's square, ~1.6
        # tiles before the old impact at the Cannon's centre (crforge
        # ProjectileFlight cellPass per step).
        self.assertEqual((launch, impact), (30, 36))
        self.assertGreater(damage, 0)

    def test_zapping_or_freezing_the_owner_does_not_touch_the_ball(self):
        expected = _projectile_in_flight()
        for spell in ("Zap", "Freeze"):
            with self.subTest(spell=spell):
                # The cast is at 1600 ms, two ticks into the six-tick flight
                # to the Cannon; the stun covers the arrival.
                self.assertEqual(_projectile_in_flight(spell, 32), expected)

    def test_freezing_the_target_does_not_touch_the_ball(self):
        self.assertEqual(_projectile_in_flight(target_spell="Freeze",
                                               cast_tick=32),
                         _projectile_in_flight())


if __name__ == "__main__":
    unittest.main()
