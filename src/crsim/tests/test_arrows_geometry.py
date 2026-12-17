# Audit: Arrows' impact circles and where its thirty arrows land.
#
# Reference read at crforge 1f4243c4aec474199ba83edc329b651686c350c6:
#
#   * The ArrowsSpell projectile row publishes Radius = 1400
#     (src/crsim/data/tables/csv_logic__characters__arrows.toml:5-28; the same
#     Radius is its DeflectRadius).  That is the circle one arrow lands.
#   * The Arrows spell row's Radius = 3500
#     (src/crsim/data/tables/csv_logic__characters__arrows.toml:1-3) is the
#     chain's circle, not an arrow's impact.  It is the circle a wave shares:
#     core/src/main/java/org/crforge/core/battle/unit/BattleWorld.java:
#     1985-2094 @ 1f4243c4aec474199ba83edc329b651686c350c6 (castProjectiles)
#     casts MultipleProjectiles = ten arrows a wave: the first lands on the
#     placed point, the other nine on a ring of the spell radius less six
#     tenths of the projectile's radius (3500 - 840 = 2660), 360 / 9 = 40
#     degrees apart.  Each lands on its RING point (ProjectileFlight.java:
#     501-506); its 840 jitter, turned by a battle random below 359 degrees and
#     clamped to nine tenths of 3500 (3150), only bends its flight.
#   * A wave's arrows share the chain (placed point, 3500) and its hit ids: a
#     victim must be inside the chain circle and is hit at most once a wave.
#   * The card publishes three waves (SPELL_OTHER.Arrows.ProjectileWaves; the
#     port carries it as SPELLS["Arrows"]["waves"] = 3): thirty arrows.
#   * An arrow's impact (and the chain circle) uses ShapeTests.withinCircleShape
#     (core/src/main/java/org/crforge/core/pathfinding/index/ShapeTests.java @
#     1f4243c4aec474199ba83edc329b651686c350c6): surface-to-surface and strict
#     for a troop, `d < radius + victim_radius`, and the building square clamp
#     for a tower.
#
# History: the port first copied the SPELLS row's 3500 over ArrowsSpell's own
# 1400 and put all three waves on the aim point; then (52aaee9) cast one
# jittered 1400 arrow a wave, landing on the jitter, so a Knight 2400 from the
# aim took nothing.  f18f81c (engine-battle, merged at 21b9fd3) ports
# castProjectiles' ten ring arrows a wave, so the whole 3500 chain circle is
# covered: a Knight takes 366 anywhere up to 3999 from the aim, and a tower 93
# up to a 3499 clamp distance.  That matches the real game's 4-tile Arrows
# (test_real_engagements' "Arrows hit only ~1.4 tiles" mismatch now passes).
# Every pin below was re-measured on a8c0077.
#
# Measured at level 11, 50 ms ticks, 1000 units per tile.  The aim is (9500,
# 16500), open ground away from the towers.  Landing and flight-aim points are
# offsets from the aim; the two seeds pin the battle random draws.
#
# Re-aimed 2026-12-01 (deploy mask): Battle.play_card places through
# deploy_mask, which lands a spell on the tile centre of its point, so the aim
# moved from (9000, 16000) to the tile centre (9500, 16500), and the tower
# probes cast at the fixed tile centre TOWER_AIM and move the PrincessTower to
# TOWER_AIM + (dx, dy) instead of casting at PRINCESS - (dx, dy).  Every pinned
# offset, landing, flight aim and damage is unchanged.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TOWER_POSITIONS, ALL_SPELLS, ALL_PROJECTILES

FREEZE_MS = 200000
AIM = (9500, 16500)
TOWER_AIM = (3500, 20500)                   # a tile centre; the tower is moved
KNIGHT = AIM
PRINCESS = TOWER_POSITIONS[1]["left"]       # (3500, 25500), collision_radius 1000
ARROW_RADIUS = 1400
CHAIN_RADIUS = 3500
RING_RADIUS = CHAIN_RADIUS - ARROW_RADIUS * 60 // 100   # 2660
FLIGHT_BOUND = CHAIN_RADIUS * 90 // 100                 # 3150
KNIGHT_RADIUS = 500
TOWER_RADIUS = 1000
ARROW_DAMAGE = 122                          # level 11 Common
# 25 = 20 % of 122: the shipped ArrowsSpell crown share is -80 since 2026-12
# (real game > crforge; Supercell June 2026: 75 at level 11). Was 31 (-75).
TOWER_ARROW_DAMAGE = 25
WAVES = 3
PER_WAVE = 10
ARROWS = WAVES * PER_WAVE
SEEDS = (0x12345678, 0xA5A5A5A5)
# One wave's ring landings as offsets from the aim (seed-independent: no random
# draw places them).  Every wave repeats them.
RING = ((0, 0), (2660, 0), (2036, 1709), (462, 2618), (-1330, 2304),
        (-2498, 909), (-2498, -909), (-1330, -2304), (462, -2618), (2036, -1709))
# The thirty flight aims (ring point + jitter, clamped), in cast order.
FLIGHT_AIMS = {
    0x12345678: (
        (-634, 551), (1912, -381), (2430, 968), (1106, 2950), (-1517, 2760),
        (-1894, 1492), (-1786, -1354), (-2161, -2187), (624, -3087), (1934, -876),
        (661, -516), (2947, 789), (1616, 2436), (161, 3146), (-1898, 2514),
        (-2310, 91), (-2821, -1399), (-898, -1584), (-322, -2919), (2138, -876),
        (838, -58), (2144, -661), (2108, 2340), (1198, 2913), (-954, 3002),
        (-2484, 69), (-2498, -69), (-873, -1600), (967, -1947), (1432, -2292)),
    0xA5A5A5A5: (
        (420, 727), (1933, 420), (2108, 2340), (919, 1914), (-1159, 2928),
        (-2861, 1319), (-2381, -1740), (-1388, -1466), (-234, -3088), (1848, -891),
        (-794, -273), (3126, -387), (1258, 1394), (212, 3143), (-1956, 2469),
        (-2339, 85), (-2850, -1342), (-1136, -2938), (1123, -2102), (1890, -883),
        (287, -789), (2863, -815), (2664, 1681), (287, 3137), (-669, 1788),
        (-1771, 1329), (-1660, -967), (-945, -3005), (-286, -2237), (1681, -948)),
}
KIND = "ArrowsSpell"


# ---------------------------------------------------------------------------
# Measurement helpers (the freezing convention of test_area_geometry).
# ---------------------------------------------------------------------------

def _arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def _spawn_frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _tower(battle, side, slot):
    return [u for u in battle.units
            if u.kind in ("king", "princess") and u.side == side and u.slot == slot][0]


def _arrows(battle):
    return [p for p in battle.projectiles if p.name == KIND]


def _landings(battle, aim):
    """The arrows' ring (landing) points, as offsets from ``aim``."""
    return tuple((p.ring_point[0] - aim[0], p.ring_point[1] - aim[1])
                 for p in _arrows(battle))


def _flight_aims(battle, aim):
    """The arrows' jitter-bent flight aims, as offsets from ``aim``."""
    return tuple((p.target_x - aim[0], p.target_y - aim[1]) for p in _arrows(battle))


def _resolve(battle, limit=300):
    for _ in range(limit):
        battle.step()
        if not _arrows(battle):
            return
    raise AssertionError("the arrows never resolved")


def _within(lx, ly, radius, victim_radius, building):
    """ShapeTests.withinCircleShape for a circle about ``lx, ly``.

    ``lx, ly`` are the circle's centre relative to the victim's centre.
    """
    if not building:
        return lx * lx + ly * ly < (radius + victim_radius) ** 2
    # The tower clamps the query point into its own square; the distance it
    # moved from the circle centre then has to be strictly inside the radius.
    ox = min(max(lx, -victim_radius), victim_radius) - lx
    oy = min(max(ly, -victim_radius), victim_radius) - ly
    if ox > radius or ox < -radius:
        return False
    if oy > radius or oy < -radius:
        return False
    return ox * ox + oy * oy < radius * radius


def _waves_hit(landings, vx, vy, victim_radius, building):
    """Waves that hit a victim at ``vx, vy`` (offset from the aim).

    A wave hits once if the victim is inside the chain circle and any of its
    arrows' 1400 circles about the ring landing reaches it.
    """
    if not _within(-vx, -vy, CHAIN_RADIUS, victim_radius, building):
        return 0
    hits = 0
    for wave in range(WAVES):
        wave_landings = landings[wave * PER_WAVE:(wave + 1) * PER_WAVE]
        hits += any(_within(lx - vx, ly - vy, ARROW_RADIUS, victim_radius, building)
                    for lx, ly in wave_landings)
    return hits


def _probe_knight(seed, offset):
    """Plays Arrows at the aim against a frozen Knight ``offset`` to its right.

    Returns (HP lost, the landings as offsets from the aim, the flight aims).
    """
    battle = Battle(decks=(("Arrows",) * 8, ("Arrows",) * 8), seed=seed)
    _arm(battle, 0, "Arrows")
    knight = _spawn_frozen(battle, 1, "Knight", AIM[0] + offset, AIM[1])
    before = knight.hp.hit_points
    if not battle.play_card(0, "Arrows", *AIM):
        raise AssertionError("play_card refused Arrows")
    battle.step()
    landings = _landings(battle, AIM)
    flights = _flight_aims(battle, AIM)
    _resolve(battle)
    return before - knight.hp.hit_points, landings, flights


def _probe_tower(seed, dx, dy):
    """Plays Arrows at a point ``dx, dy`` from the PrincessTower's centre.

    The cast is at the tile centre TOWER_AIM (where the deploy mask keeps it)
    and the tower is moved to TOWER_AIM + (dx, dy) after the cast.
    """
    battle = Battle(decks=(("Arrows",) * 8, ("Arrows",) * 8), seed=seed)
    _arm(battle, 0, "Arrows")
    tower = _tower(battle, 1, "left")
    aim = TOWER_AIM
    before = tower.hp.hit_points
    if not battle.play_card(0, "Arrows", *aim):
        raise AssertionError("play_card refused Arrows")
    if tuple(battle.plays[-1][3:5]) != aim:
        raise AssertionError("Arrows landed at %r" % (battle.plays[-1][3:5],))
    tower.entity.x = aim[0] + dx
    tower.entity.y = aim[1] + dy
    battle.step()
    landings = _landings(battle, aim)
    _resolve(battle)
    return before - tower.hp.hit_points, landings


class ArrowsRowTest(unittest.TestCase):
    """The row numbers the port must read: 1400 per arrow, 3500 chain, 3 waves."""

    def test_the_projectile_radius_is_the_arrows_not_the_spell_rows(self):
        spell = ALL_SPELLS["Arrows"]
        row = ALL_PROJECTILES["ArrowsSpell"]
        self.assertEqual(spell["projectile"], "ArrowsSpell")
        self.assertEqual(spell["radius"], CHAIN_RADIUS)   # the chain circle
        self.assertEqual(spell["waves"], WAVES)
        self.assertEqual(row["radius"], ARROW_RADIUS)     # one arrow's impact

    def test_the_battle_makes_thirty_arrows_of_1400_ten_a_wave(self):
        # Was three arrows (one a wave) until f18f81c ported castProjectiles'
        # MultipleProjectiles = ten a wave.
        battle = Battle(decks=(("Arrows",) * 8, ("Arrows",) * 8))
        _arm(battle, 0, "Arrows")
        self.assertTrue(battle.play_card(0, "Arrows", *AIM))
        battle.step()
        arrows = _arrows(battle)
        self.assertEqual(len(arrows), ARROWS)
        self.assertEqual([p.radius for p in arrows], [ARROW_RADIUS] * ARROWS)
        self.assertEqual([p.damage for p in arrows], [ARROW_DAMAGE] * ARROWS)
        # One chain (placed point, 3500, shared hit ids) per wave.
        chains = []
        for p in arrows:
            if not any(p.arrow_chain is c for c in chains):
                chains.append(p.arrow_chain)
        self.assertEqual(len(chains), WAVES)
        for chain in chains:
            self.assertEqual(chain[:3], (AIM[0], AIM[1], CHAIN_RADIUS))


class ArrowsLandingTest(unittest.TestCase):
    """Ring landings (fixed) and jitter-bent flight aims (battle RNG)."""

    def test_every_wave_lands_on_the_placed_point_and_the_2660_ring(self):
        for seed in SEEDS:
            _, landings, _ = _probe_knight(seed, 0)
            self.assertEqual(landings, RING * WAVES, "seed %#x landings" % seed)
        # The fixed-point rotation rounds each component: measured 2658.2 to
        # 2660.3 long, so 2658..2661.
        for lx, ly in RING[1:]:
            self.assertGreaterEqual(lx * lx + ly * ly, 2658 * 2658)
            self.assertLessEqual(lx * lx + ly * ly, (RING_RADIUS + 1) ** 2)

    def test_the_flight_aims_are_pinned_for_two_seeds(self):
        for seed in SEEDS:
            _, _, flights = _probe_knight(seed, 0)
            self.assertEqual(flights, FLIGHT_AIMS[seed], "seed %#x flight aims" % seed)

    def test_every_flight_aim_is_the_840_jitter_or_clamped_to_nine_tenths(self):
        # 0.6 * 1400 = 840 turned about the ring point; the fixed-point rotation
        # rounds each component, so 838..841 (measured 838.x..840.1).  An aim
        # past 3150 from the placed point is normalised back to it; the integer
        # normalise rounds, measured 3148.8..3150.5, so 3148..3151.
        for seed in SEEDS:
            _, landings, flights = _probe_knight(seed, 0)
            clamped = 0
            for (lx, ly), (fx, fy) in zip(landings, flights):
                jitter = (fx - lx) ** 2 + (fy - ly) ** 2
                self.assertLessEqual(fx * fx + fy * fy, (FLIGHT_BOUND + 1) ** 2)
                if 838 * 838 <= jitter <= 841 * 841:
                    continue
                clamped += 1
                self.assertLess(jitter, 838 * 838)
                self.assertGreaterEqual(fx * fx + fy * fy, (FLIGHT_BOUND - 2) ** 2)
            self.assertGreater(clamped, 0, seed)

    def test_the_flight_aims_are_not_the_landings(self):
        # The jitter bends every flight; the landing stays on the ring point.
        for seed in SEEDS:
            _, landings, flights = _probe_knight(seed, 0)
            for landing, flight in zip(landings, flights):
                self.assertNotEqual(landing, flight)


class ArrowsImpactTest(unittest.TestCase):
    """Each wave hits a victim once anywhere its 3500 chain circle reaches."""

    def test_a_knight_at_the_aim_takes_one_arrow_a_wave(self):
        for seed in SEEDS:
            lost, landings, _ = _probe_knight(seed, 0)
            self.assertEqual(_waves_hit(landings, 0, 0, KNIGHT_RADIUS, False), WAVES)
            self.assertEqual(lost, WAVES * ARROW_DAMAGE, seed)   # 366
            self.assertEqual(lost, 366, seed)

    def test_four_arrows_reaching_a_knight_still_hit_it_once_a_wave(self):
        # At 1500 the centre arrow (1500 < 1900), the (2660, 0) ring arrow
        # (1160) and the (2036, +-1709) ring arrows (1791) all reach the
        # Knight; the wave's chain ids hit it once.
        for seed in SEEDS:
            lost, landings, _ = _probe_knight(seed, 1500)
            wave = landings[:PER_WAVE]
            reaching = sum(_within(lx - 1500, ly, ARROW_RADIUS, KNIGHT_RADIUS, False)
                           for lx, ly in wave)
            self.assertEqual(reaching, 4, seed)
            self.assertEqual(lost, 366, seed)

    def test_knight_offsets_follow_the_chain_circle(self):
        # The ring covers the whole chain circle, so the Knight's edge is the
        # chain's surface: 3500 + 500, strict.  Was 122 / 244 at 1500 and 1900
        # and 0 at 2400 under the one-arrow-a-wave port (before f18f81c).
        measured = {1500: 366, 2400: 366, 3000: 366, 3999: 366, 4000: 0, 4600: 0}
        for seed in SEEDS:
            for offset, pinned in measured.items():
                lost, landings, _ = _probe_knight(seed, offset)
                expected = _waves_hit(landings, offset, 0, KNIGHT_RADIUS, False) * ARROW_DAMAGE
                self.assertEqual(expected, lost, "seed %#x offset %d" % (seed, offset))
                self.assertEqual(lost, pinned, "seed %#x offset %d" % (seed, offset))

    def test_a_tower_2000_away_takes_every_wave(self):
        # 25 per wave (20 % of 122; 31 under the 2023 -75 share).  Was 31 / 62
        # under the one-arrow port.
        for seed in SEEDS:
            lost, landings = _probe_tower(seed, 2000, 0)
            expected = _waves_hit(landings, 2000, 0, TOWER_RADIUS, True) * TOWER_ARROW_DAMAGE
            self.assertEqual(expected, lost, "seed %#x +x tower" % seed)
            self.assertEqual(lost, WAVES * TOWER_ARROW_DAMAGE, "seed %#x +x tower" % seed)

    def test_a_towers_chain_edge_is_strict(self):
        # The tower clamps the placed point into its square: at 4499 along an
        # axis the moved distance is 3499 (inside the chain), at 4500 it is
        # 3500 (strict miss), and the ring arrow on that side reaches the
        # square in both cases, so the chain circle decides.
        for seed in SEEDS:
            for dx, dy in ((1, 0), (0, 1)):
                for distance, pinned in ((4499, 75), (4500, 0)):  # 75 (was 93, -75 share)
                    lost, landings = _probe_tower(seed, dx * distance, dy * distance)
                    expected = _waves_hit(landings, dx * distance, dy * distance,
                                          TOWER_RADIUS, True) * TOWER_ARROW_DAMAGE
                    self.assertEqual(expected, pinned, (seed, dx, dy, distance))
                    self.assertEqual(lost, pinned, (seed, dx, dy, distance))


if __name__ == "__main__":
    unittest.main()
