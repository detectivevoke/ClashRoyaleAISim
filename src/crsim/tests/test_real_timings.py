"""Real-game TIMINGS measured against the engine (docs/REAL_TIMINGS.md).

The real game is the benchmark. Each test pins one timing
fact: a spell's flight from the King Tower, a pulse cadence, a deploy or first-hit
delay, a charge or dash wind-up, a tunnel. Engine values are measured by running a
Battle (play_card / _spawn / step) and reading hit points, positions and statuses,
never by reading rows.

Facts already pinned elsewhere are not repeated here: tower hit speeds, King
activation, elixir rates, Elixir Collector, Freeze duration, Zap stun, Sparky's 4 s
hit speed and Zap reset, the Inferno Tower's stage counts, Graveyard's first Skeleton
and count (test_real_game_mechanics.py, test_real_engagements.py); per-card
hit_speed - load_time row checks (docs/REAL_GAME_STATS.md).

A real-game mismatch is an expectedFailure whose docstring reads
"real-game mismatch: <what>, real X vs engine Y". Facts whose real value is disputed
between sources are skipped with the reason.

Speed convention: projectile, dash and tunnel speeds are published by the wiki as
the bare game-data number (Fireball 600, Miner burrow 650, ...). The engine spends
that number in game units per 50 ms tick, the same convention as walking speeds; the
tiles/s conversion is open (docs/REAL_GAME_STATS.md "Speed units"). The flight tests
therefore check that the engine flies at the published number from the right origin,
not an absolute number of seconds.

Levels: 11 for every card and tower (the Battle default). 1000 game units per tile.
"""

import os
import sys
import unittest
from math import hypot

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import ALL_CARDS, TICK_MS
from crsim.special_attacks import live_projectiles
from crsim.card_data import CARDS as CURATED
from crsim.tests.test_real_engagements import _battle, _frozen, _hp, _play, _step, _units

KING0 = (9000, 3000)  # side 0's King Tower centre


def _ms(ticks):
    return ticks * TICK_MS


def _dummy(battle, side, card, x, y):
    """A frozen, practically unkillable target."""
    unit = _frozen(battle, side, card, x, y)
    unit.hp.hit_points = 10 ** 6
    return unit


def _drops_after_play(spell, x, y, ticks=260, dummy="Golem"):
    """(ms after the play, hp lost) for every drop of a frozen side-1 dummy at (x, y)."""
    battle = _battle([spell], [dummy])
    target = _dummy(battle, 1, dummy, x, y)
    _step(battle, 100)  # past the start cooldown
    start = battle.tick
    assert _play(battle, 0, spell, x, y), spell
    out = []
    last = _hp(target)
    for _ in range(ticks):
        battle.step()
        now = _hp(target)
        if now != last:
            out.append((_ms(battle.tick - start), last - now))
        last = now
    return out


def _row(unit):
    return CURATED.get(unit.card) or ALL_CARDS.get(unit.row) or {}


# ---------------------------------------------------------------------------------------
# 1. Spell flight from the King Tower
# ---------------------------------------------------------------------------------------

class SpellFlightTest(unittest.TestCase):
    """Fireball, Rocket, Arrows, Giant Snowball and Goblin Barrel are thrown from the
    caster's King Tower (wiki Fireball/Miner pages: "the Miner travels from the
    player's King Tower, much like spells"; aim at the corner nearest the King to cut
    the travel time). Published projectile speeds: Fireball 600, Rocket 350, Arrows
    1100 (since 3 Jun 2019), Goblin Barrel 400, Giant Snowball 800 (wiki card pages)."""

    POINTS = ((14500, 22000), (3500, 26000))

    def _first_hit_ms(self, spell, x, y):
        drops = _drops_after_play(spell, x, y, ticks=120)
        self.assertTrue(drops, spell)
        return drops[0][0]

    def _assert_flies_at(self, spell, speed):
        for x, y in self.POINTS:
            distance = hypot(x - KING0[0], y - KING0[1])
            expected = _ms(distance / speed + 1)  # +1: the play is queued for one tick
            self.assertAlmostEqual(self._first_hit_ms(spell, x, y), expected,
                                   delta=2 * TICK_MS, msg=(spell, x, y))

    def test_fireball_flies_from_the_king_at_600(self):
        self._assert_flies_at("Fireball", 600)

    def test_rocket_flies_from_the_king_at_350(self):
        self._assert_flies_at("Rocket", 350)

    def test_arrows_first_volley_flies_from_the_king_at_1100(self):
        self._assert_flies_at("Arrows", 1100)

    def test_giant_snowball_flies_from_the_king_at_800(self):
        self._assert_flies_at("Snowball", 800)

    def test_goblin_barrel_flies_from_the_king_at_400(self):
        for x, y in ((9000, 8000), (3500, 28000)):
            battle = _battle(["GoblinBarrel"], ["Golem"])
            _step(battle, 100)
            start = battle.tick
            assert _play(battle, 0, "GoblinBarrel", x, y)
            for _ in range(120):
                battle.step()
                if _units(battle, 0):
                    break
            distance = hypot(x - KING0[0], y - KING0[1])
            # +2: the play is queued one tick and the Goblins appear the tick after impact.
            self.assertAlmostEqual(_ms(battle.tick - start), _ms(distance / 400 + 2),
                                   delta=2 * TICK_MS, msg=(x, y))

    def test_flight_time_grows_with_distance_from_the_king(self):
        near = self._first_hit_ms("Fireball", 9000, 16000)
        far = self._first_hit_ms("Fireball", 3500, 26000)
        self.assertGreater(far, near + 500)

    def test_zap_and_freeze_land_instantly(self):
        """Zap and Freeze have no flight: the effect lands on the play's own step."""
        for spell in ("Zap", "Freeze"):
            drops = _drops_after_play(spell, 14500, 22000, ticks=10)
            self.assertEqual(drops[0][0], TICK_MS, spell)

    def test_the_log_rolls_200_per_tick_from_the_cast_point(self):
        """The Log does not fly from the King; it rolls from where it is placed at
        projectile speed 200 (wiki, 20 Oct 2016). Hits on a target 5 and 9.5 tiles
        ahead are (9500 - 5000) / 200 = 22.5 ticks apart."""
        times = []
        for ahead in (5000, 9500):
            battle = _battle(["LogProjectileRolling"], ["Golem"])
            target = _dummy(battle, 1, "Golem", 9000, 12000 + ahead)
            start = battle.tick
            assert _play(battle, 0, "LogProjectileRolling", 9000, 12000)
            last = _hp(target)
            for _ in range(120):
                battle.step()
                if _hp(target) != last:
                    break
            times.append(_ms(battle.tick - start))
        self.assertAlmostEqual(times[1] - times[0], _ms(4500 / 200), delta=2 * TICK_MS)


# ---------------------------------------------------------------------------------------
# 2. Area-spell pulse cadence and effect delays
# ---------------------------------------------------------------------------------------

class SpellPulseTest(unittest.TestCase):
    def test_poison_pulses_every_second_for_8_seconds_first_after_1_second(self):
        """Wiki Poison: damage "every second for 8 seconds"; wiki Graveyard: Poison
        needs 1 second to take effect."""
        drops = _drops_after_play("Poison", 9000, 24000)
        times = [t for t, _ in drops]
        self.assertEqual(len(times), 8, drops)
        self.assertAlmostEqual(times[0], 1000, delta=TICK_MS)
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {1000})

    def test_earthquake_pulses_every_second_for_3_seconds(self):
        """Wiki Earthquake: damage "every second for 3 seconds"."""
        drops = _drops_after_play("Earthquake", 9000, 24000)
        times = [t for t, _ in drops]
        self.assertEqual(len(times), 3, drops)
        self.assertAlmostEqual(times[0], 1000, delta=TICK_MS)
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {1000})

    @unittest.expectedFailure
    def test_tornado_pulses_every_0_55_seconds_for_1_05_seconds(self):
        """Wiki Tornado: damage "every 0.55 seconds for 1.05 seconds".

        real-game mismatch (2026-12-01, data-shipped): the shipped BUFF.Tornado
        HitFrequency 550 in the AEO's 1050 ms life gives the engine one 84 hit
        at 550 ms (the next falls at 1100); the 2023 row's 500 ms frequency
        gave the two this test reads. Which of the wiki's two pulses the live
        game lands at 1050 ms is open (zone end inclusive or not).
        """
        drops = _drops_after_play("Tornado", 9000, 24000)
        times = [t for t, _ in drops]
        self.assertEqual(len(times), 2, drops)
        self.assertAlmostEqual(times[0], 550, delta=TICK_MS)
        self.assertAlmostEqual(times[1], 1050, delta=TICK_MS)


class RageTimingTest(unittest.TestCase):
    """Rage (wiki Version History, Supercell notes): 0.5 s deploy time; duration 4.5 s
    since 4 Aug 2025 (was 5.5 s); a troop that leaves the radius keeps the boost 1 s
    since 4 Mar 2025 (was 2 s); boost +30% since 6 Oct 2025 (was +35%)."""

    def _raged_knight(self, cast_at=(9000, 8000)):
        battle = _battle(["Rage"], ["Golem"])
        knight = _frozen(battle, 0, "Knight", *cast_at)
        _step(battle, 100)
        start = battle.tick
        assert _play(battle, 0, "Rage", *cast_at)
        return battle, knight, start

    def test_rage_takes_effect_after_its_0_5_second_deploy(self):
        """Rage acts once its RageBottle's 0.5 s deploy is over (was 0.05 s)."""
        battle, knight, start = self._raged_knight()
        first = None
        for _ in range(40):
            battle.step()
            if knight.attack_multiplier() > 1.0:
                first = _ms(battle.tick - start)
                break
        self.assertIsNotNone(first)
        self.assertGreaterEqual(first, 500 - TICK_MS, "real-game mismatch: Rage deploy time")

    def test_rage_zone_is_gone_5_seconds_after_the_cast(self):
        """real-game mismatch: Rage zone lifetime, real 4.5 s (+0.5 s deploy) vs engine 6 s."""
        battle, _, start = self._raged_knight()
        _step(battle, 5300 // TICK_MS)  # 5.3 s: past 0.5 s deploy + 4.5 s duration
        late = _frozen(battle, 0, "Knight", 9000, 8000)
        _step(battle, 8)
        self.assertEqual(late.attack_multiplier(), 1.0, "real-game mismatch: Rage duration")

    def test_rage_lingers_1_second_after_leaving_the_radius(self):
        """real-game mismatch: Rage after leaving the radius, real 1 s vs engine 1.8 s (2 s buff, refreshed every 0.3 s)."""
        battle, knight, start = self._raged_knight()
        _step(battle, 2000 // TICK_MS)
        self.assertGreater(knight.attack_multiplier(), 1.0)
        knight.entity.x, knight.entity.y = 3500, 12000  # well outside the 3-tile radius
        left = battle.tick
        while knight.attack_multiplier() > 1.0 and battle.tick < left + 80:
            battle.step()
        self.assertLessEqual(_ms(battle.tick - left), 1000 + TICK_MS,
                             "real-game mismatch: Rage linger")

    def test_rage_boost_is_30_percent(self):
        """real-game mismatch: Rage boost, real +30% (6 Oct 2025) vs engine +35%."""
        battle, knight, _ = self._raged_knight()
        _step(battle, 20)
        self.assertAlmostEqual(knight.attack_multiplier(), 1.30, places=2)


class DelayedSpellTest(unittest.TestCase):
    def test_royal_delivery_lands_3_seconds_after_the_cast(self):
        """Royal Delivery lands 3 s after the cast (wiki Deploy Time 3 sec)."""
        battle = _battle(["RoyalDelivery"], ["Golem"])
        for tower in battle.units:
            if tower.side == 0 and tower.kind in ("king", "princess"):
                # attack_forbidden alone leaves the towers shooting the dummy
                # (it took a 218 tower hit at 300 ms); silence them fully.
                tower.attack_forbidden = True
                tower.hold_fire = True
                tower.activation_delay_ms = 10 ** 9
                tower.target.targeting_component_active = False
        target = _dummy(battle, 1, "Golem", 9000, 10000)
        _step(battle, 100)
        start = battle.tick
        assert _play(battle, 0, "RoyalDelivery", 9000, 10000)
        last = _hp(target)
        landed = None
        for _ in range(100):
            battle.step()
            if _hp(target) != last:
                landed = _ms(battle.tick - start)
                break
        self.assertIsNotNone(landed)
        self.assertGreaterEqual(landed, 3000 - TICK_MS, "real-game mismatch: Royal Delivery delay")

    @unittest.expectedFailure
    def test_graveyard_spawns_a_skeleton_every_half_second(self):
        """Wiki Graveyard: after 2.2 s, a Skeleton every 0.5 s (Spawn Speed 0.5 sec).

        real-game mismatch (2026-12-01): the card plays the shipped
        AEO.Graveyard_rework, whose 12 SubActions fall at 2200, 2700, 3300,
        3800, ... ms (500/600 ms apart, 12 over 9 s; wiki Cards "12 Skeletons");
        the wiki card page's flat 0.5 s is the pre-rework cadence.
        """
        battle = _battle(["Graveyard"], ["Golem"])
        _step(battle, 100)
        start = battle.tick
        assert _play(battle, 0, "Graveyard", 9000, 24000)
        seen, times = set(), []
        for _ in range(220):
            battle.step()
            for unit in _units(battle, 0):
                if unit.id not in seen:
                    seen.add(unit.id)
                    times.append(_ms(battle.tick - start))
        self.assertGreaterEqual(len(times), 12)
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {500})


# ---------------------------------------------------------------------------------------
# 3. Tunnels and barrels
# ---------------------------------------------------------------------------------------

class TunnelTest(unittest.TestCase):
    def _surfaces_ms(self, card, x, y):
        battle = _battle([card], ["Golem"])
        _step(battle, 100)
        start = battle.tick
        assert _play(battle, 0, card, x, y)
        body = None
        for _ in range(200):
            battle.step()
            bodies = _units(battle, 0)
            if body is None and bodies:
                body = bodies[0]
            if body is not None and not getattr(body, "underground", False):
                return _ms(battle.tick - start), body
        return None, body

    def test_miner_burrows_from_the_king_at_650(self):
        """Wiki Miner: travels from the player's King Tower; burrowing speed 650; then
        the 1 s deploy."""
        for x, y in ((9000, 14000), (3500, 28000)):
            surfaced, _ = self._surfaces_ms("Miner", x, y)
            distance = hypot(x - KING0[0], y - KING0[1])
            self.assertAlmostEqual(surfaced, _ms(distance / 650), delta=3 * TICK_MS,
                                   msg=(x, y))

    def test_goblin_drill_burrows_from_the_king_at_300(self):
        """real-game mismatch: Goblin Drill tunnel, real from the King at burrow speed 300
        (11 tiles = ~1.8 s) vs engine surfaces at the target on the play's step."""
        surfaced, body = self._surfaces_ms("GoblinDrill", 9000, 14000)
        self.assertGreaterEqual(surfaced, _ms(11000 / 300) - 3 * TICK_MS,
                                "real-game mismatch: Goblin Drill tunnel")

    def test_goblin_drill_spawns_a_goblin_every_3_seconds(self):
        """real-game mismatch: Goblin Drill spawns, real first Goblin 1 s after deploy then
        every 3 s (wiki: Spawn Speed 3 s, first spawn 1 s since 6 Oct 2025) vs engine none."""
        battle = _battle(["GoblinDrill"], ["Golem"])
        _step(battle, 100)
        assert _play(battle, 0, "GoblinDrill", 9000, 8000)
        _step(battle, 7000 // TICK_MS)
        goblins = [u for u in _units(battle, 0) if u.row == "Goblin"]
        self.assertGreaterEqual(len(goblins), 2, "real-game mismatch: Goblin Drill spawns")

    def test_goblin_barrel_goblins_move_1_1_seconds_after_landing(self):
        """Wiki Goblin Barrel: the Goblins' deploy time is 1.1 s."""
        battle = _battle(["GoblinBarrel"], ["Golem"])
        _step(battle, 100)
        assert _play(battle, 0, "GoblinBarrel", 9000, 8000)
        for _ in range(80):
            battle.step()
            if _units(battle, 0):
                break
        landed = battle.tick
        goblin = _units(battle, 0)[0]
        start = (goblin.entity.x, goblin.entity.y)
        while (goblin.entity.x, goblin.entity.y) == start and battle.tick < landed + 60:
            battle.step()
        self.assertAlmostEqual(_ms(battle.tick - landed), 1100, delta=TICK_MS)

    def test_barbarian_barrel_releases_a_barbarian(self):
        """real-game mismatch: Barbarian Barrel, real a Barbarian pops 0.5 s after the roll
        vs engine no Barbarian at all."""
        battle = _battle(["BarbLog"], ["Golem"])
        _step(battle, 100)
        assert _play(battle, 0, "BarbLog", 9000, 10000)
        _step(battle, 80)
        self.assertTrue(_units(battle, 0), "real-game mismatch: Barbarian Barrel spawn")


# ---------------------------------------------------------------------------------------
# 4. Charges, dashes, jumps, ramps
# ---------------------------------------------------------------------------------------

def _walk_trace(card, dummy, distance, play=False, ticks=140, y0=6000):
    """Per-tick displacement of a side-0 ``card`` walking at a frozen dummy, with the
    damage the dummy takes on each tick."""
    battle = _battle([card], [dummy])
    target = _dummy(battle, 1, dummy, 9000, y0 + distance)
    if play:
        _play(battle, 0, card, 9000, y0)
        battle.step()
    else:
        battle._spawn(0, card, 9000, y0, deploy_ms=0)
    unit = _units(battle, 0)[0]
    px, py = unit.entity.x, unit.entity.y
    trace = []
    last = _hp(target)
    for _ in range(ticks):
        battle.step()
        step = hypot(unit.entity.x - px, unit.entity.y - py)
        px, py = unit.entity.x, unit.entity.y
        trace.append((round(step), last - _hp(target)))
        last = _hp(target)
    return trace


class ChargeTest(unittest.TestCase):
    def _charge_speed(self, card, dummy):
        trace = _walk_trace(card, dummy, 9000)
        return max(step for step, _ in trace)

    def test_prince_dark_prince_battle_ram_charge_at_120(self):
        """Charge speed Very Fast (120) (wiki; Prince and Dark Prince since 23 Mar 2016)."""
        for card, dummy in (("Prince", "Golem"), ("DarkPrince", "Golem"),
                            ("BattleRam", "Cannon")):
            self.assertAlmostEqual(self._charge_speed(card, dummy), 120, delta=2, msg=card)

    @unittest.skip("disputed: the wiki infobox gives Charge Range Prince 2.5 / Dark Prince 3 / "
                   "Battle Ram 3.5 tiles (Battle Ram history: 4 tiles since Aug 2017); the engine "
                   "charges after 3.0 / 3.5 / 3.0 tiles, the shipped rows' charge_range 300 / 350 "
                   "/ 300. Whether the infobox measures the run-up is unknown.")
    def test_charge_run_up_distance(self):
        pass

    def test_bandit_dash_winds_up_0_8_seconds_then_dashes_at_500(self):
        """Wiki Bandit: dash charge time 0.8 s (since 12 Jun 2017), dash speed 500."""
        trace = _walk_trace("Bandit", "Knight", 9000, play=True, y0=8000)
        moving = [i for i, (step, _) in enumerate(trace) if step > 0]
        dash = [i for i, (step, _) in enumerate(trace) if step > 300]
        self.assertTrue(dash, trace)
        stop = max(i for i in moving if i < dash[0])
        self.assertAlmostEqual(_ms(dash[0] - stop - 1), 800, delta=TICK_MS)
        self.assertAlmostEqual(trace[dash[0]][0], 500, delta=10)

    def test_mega_knight_jump_winds_up_0_9_seconds(self):
        """Wiki Mega Knight: jump charge time 0.9 s (since 2 Aug 2022), jump speed 250."""
        trace = _walk_trace("MegaKnight", "Golem", 6000)
        jump = [i for i, (step, _) in enumerate(trace) if step > 150]
        self.assertTrue(jump, trace)
        stop = max(i for i, (step, _) in enumerate(trace) if 0 < step < 100 and i < jump[0])
        self.assertAlmostEqual(_ms(jump[0] - stop - 1), 900, delta=TICK_MS)
        self.assertAlmostEqual(trace[jump[0]][0], 250, delta=5)

    def test_sparky_first_shot_1_second_after_reaching_range(self):
        """Wiki Sparky: first attack 1 s (since 3 Nov 2020)."""
        self.assertEqual(_first_attack_ms("Sparky"), 1000)

    def test_inferno_dragon_ramp_stages_change_at_2_and_4_seconds(self):
        """Wiki Inferno: 2 s at stage 1, 2 s at stage 2, then full damage."""
        battle = _battle(["InfernoDragon"], ["Golem"])
        battle._spawn(0, "InfernoDragon", 9000, 12000, deploy_ms=0)
        target = _dummy(battle, 1, "Golem", 9000, 14500)
        hits = []
        last = _hp(target)
        for _ in range(120):
            battle.step()
            if _hp(target) != last:
                hits.append((_ms(battle.tick), last - _hp(target)))
            last = _hp(target)
        first_time, first_damage = hits[0]
        stage2 = next(t for t, d in hits if d > first_damage)
        stage3 = next(t for t, d in hits if d > max(d2 for t2, d2 in hits if t2 <= stage2))
        self.assertAlmostEqual(stage2 - first_time, 1600, delta=TICK_MS)  # hits 400 ms apart
        self.assertAlmostEqual(stage3 - stage2, 2000, delta=TICK_MS)


# ---------------------------------------------------------------------------------------
# 5. First hit and deploy, measured in a running battle
# ---------------------------------------------------------------------------------------

def _attack_setup(card, play):
    battle = _battle([card], ["Golem"])
    if play:
        _play(battle, 0, card, 9000, 12000)
        battle.step()
    else:
        battle._spawn(0, card, 9000, 12000, deploy_ms=0)
    # The card's own body, not an attached rider (riders.py makes the Goblin
    # Giant's Spear Goblins and the Ram's rider first, with lower ids). The
    # riders are held (stunned) so only the body's first hit is measured; their
    # own first throws are pinned in test_attached_riders.
    bodies = _units(battle, 0)
    unit = next(u for u in bodies if not u.entity.attached)
    for rider in bodies:
        if rider.entity.attached:
            rider.stun_until_ms = 10 ** 9
    row = _row(unit)
    building_only = row.get("target_only_buildings")
    reach = min(max(row.get("range", 0) or 0, 0), 6000)
    dummy = _frozen(battle, 1, "Cannon" if building_only else "Golem", 9000, 12000)
    dummy.hp.hit_points = 10 ** 6
    # Just inside reach, edge to edge, so the attacker never has to move.
    dummy.entity.y = 12000 + unit.entity.collision_radius + dummy.entity.collision_radius + reach - 150
    return battle, unit, dummy


def _first_attack_ms(card, play=False):
    """ms from the body's appearance (or the play) to its first hit or projectile launch."""
    battle, unit, dummy = _attack_setup(card, play)
    start = battle.tick - (2 if play else 0)
    last = _hp(dummy)
    for _ in range(200):
        battle.step()
        # A launch counts whether the engine or special_attacks (the Hunter's volley,
        # the Fisherman's hook) made the projectile.
        if _hp(dummy) != last or any(p.owner is unit for p in battle.projectiles)                 or any(p.owner is unit for p in live_projectiles(battle)):
            return _ms(battle.tick - start)
    return None


# Real first hit (wiki card page "First Hit Speed", retrieved 2026-11-30, unless noted).
REAL_FIRST_HIT = {
    "Knight": 500, "Hog Rider": 600, "Valkyrie": 100, "Giant": 500, "Royal Giant": 900,
    "Golem": 1000, "Mega Knight": 500, "Electro Wizard": 600,
    "Wizard": 500,  # 0.4 -> 0.5 s, Supercell 8 Sep 2026 (official; wiki page lags)
    "Baby Dragon": 300, "Witch": 700, "Executioner": 500, "Bowler": 500, "Princess": 300,
    "Dart Goblin": 350, "Archers": 500, "Firecracker": 650, "Bats": 600, "Minions": 500,
    "Minion Horde": 500, "Skeleton Army": 500, "Spear Goblins": 500, "Barbarians": 400,
    "Elite Barbarians": 500, "Royal Hogs": 400, "Lumberjack": 400, "Bandit": 400,
    "Prince": 500,
    "Dark Prince": 400,  # wiki Version History 12 Feb 2018 (infobox 0.6 s disagrees)
    "Balloon": 200, "Lava Hound": 1000, "Electro Giant": 1000, "Magic Archer": 700,
    "Hunter": 700, "Ram Rider": 600, "Ice Wizard": 500, "Bomb Tower": 500, "X-Bow": 400,
    "Mortar": 1000, "Skeletons": 500, "Goblin Giant": 800, "Mega Minion": 400,
    "Fisherman": 100, "Bomber": 200, "Royal Ghost": 600, "Night Witch": 750, "Guards": 500,
    "Cannon Cart": 500, "Archer Queen": 300, "Golden Knight": 200, "Skeleton King": 300,
    "Monk": 200, "Little Prince": 400, "Zappies": 800, "Rascals": 400,
    "Sparky": 1000,  # 0.5 -> 1 s, wiki Version History 3 Nov 2020
    "Musketeer": 700, "Three Musketeers": 700,
}
# Engine measured value for each known mismatch (also in docs/REAL_GAME_STATS.md, row level).
# Musketeer left 2026-12-01: the shipped LoadTime 300 gives the real 700 ms.
FIRST_HIT_MISMATCH = {"Three Musketeers": 800}
# Real deploy time (wiki card pages): heavier exceptions to the 1 s standard.
REAL_DEPLOY = {"Knight": 1000, "Golem": 3000, "X-Bow": 3500, "Mortar": 3500,
               "Princess": 1200, "Sparky": 1000, "Lava Hound": 1000, "Royal Giant": 1000}


class FirstHitTest(unittest.TestCase):
    """First hit after the target is in range (RoyaleAPI "Secret Stats": first hit =
    hit speed - load time), measured on a body that appears already in range."""


class DeployThenFirstHitTest(unittest.TestCase):
    """A card played with its target already in range attacks after its deploy time
    plus its first hit (Golem 3 s, X-Bow/Mortar 3.5 s, Princess 1.2 s, others 1 s).
    The engine's play is queued one tick, so it lands up to 50 ms early."""


def _first_hit_test(card, real):
    engine = FIRST_HIT_MISMATCH.get(card)

    def test(self):
        self.assertEqual(_first_attack_ms(card), real)
    if engine is not None:
        test.__doc__ = ("real-game mismatch: %s first hit, real %d ms vs engine %d ms"
                        % (card, real, engine))
        test = unittest.expectedFailure(test)
    return test


def _deploy_test(card, deploy):
    def test(self):
        expected = deploy + REAL_FIRST_HIT[card]
        self.assertAlmostEqual(_first_attack_ms(card, play=True), expected, delta=TICK_MS)
    return test


for _card, _real in REAL_FIRST_HIT.items():
    _name = "test_" + "".join(c if c.isalnum() else "_" for c in _card.lower())
    setattr(FirstHitTest, _name, _first_hit_test(_card, _real))
for _card, _deploy in REAL_DEPLOY.items():
    _name = "test_" + "".join(c if c.isalnum() else "_" for c in _card.lower())
    setattr(DeployThenFirstHitTest, _name, _deploy_test(_card, _deploy))


if __name__ == "__main__":
    unittest.main()
