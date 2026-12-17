# Audit: the area hit rule at its boundary - which victims a spell reaches, and
# whether the port measures centre-to-centre or surface-to-surface.
#
# Reference read (crforge core/src/main/java/org/crforge/core/pathfinding/index/
# ShapeTests.java @ 1f4243c4aec474199ba83edc329b651686c350c6, reached from
# combat/AreaDamage.java's collection and projectile/ProjectileFlight.java's
# impact):
#
#   * anything that is not a building is hit when
#         (x - ex)^2 + (y - ey)^2 < (radius + victim_collision_radius)^2
#     i.e. surface-to-surface, with a STRICT comparison.  The centre-only rule
#     (distance < radius) is not what the reference does: a victim whose surface
#     just overlaps the circle is hit.
#   * a building has its query point clamped into its own square
#     (centre +/- collision_radius) and the clamped offset must then lie
#     strictly inside the spell radius, on each axis and in the squares.
#   * a rolling body uses ShapeTests.boxOverlap on the victim's square: the near
#     edges are inclusive (ex + r >= x - radius) and the far edges are strict
#     (ex - r < x + radius), and the same along the other axis.
#
# The port (crsim.combat.AreaDamage.damage / within_circle_shape and
# Battle._tick_rolling's box_overlap) implements all three line for line.
#
# Measured on the current tree, level 11, 50 ms ticks, 1000 units per tile.
# Axis-aligned offsets from the spell centre; "hit <=" is the last offset that
# still takes damage (the next unit is a miss):
#
#   card             radius   Knight (r=500)   PrincessTower (r=1000)   reference
#   ---------------  ------   --------------   ----------------------   ---------
#   Fireball         2500     hit <= 2999      hit <= 3499              surface, strict
#   Zap              2500     hit <= 2999      hit <= 3499              surface, strict
#   Rocket           2000     hit <= 2499      hit <= 2999              surface, strict
#   RoyalDelivery    3000     hit <= 3499      hit <= 3999              surface, strict
#   The Log (box)    1950x600 across -2450..2449, beyond end <= 1099    near inclusive,
#                             Princess: Log 2950 to her side hits,      far strict
#                             2951 misses (her near edge)
#   Arrows           see ArrowsChainTest: not one circle
#
# The requested offsets (0, 2000, 2500, 2999, 3000, 3001, 3500) therefore read:
#
#   card             victim  0    2000  2500  2999  3000  3001  3500
#   Fireball         Knight  688  688   688   688   0     0     0
#   Fireball         Tower   159  159   159   159   159   159   0
#   Zap              Knight  192  192   192   192   0     0     0
#   Zap              Tower   58   58    58    58    58    58    0
#   Rocket           Knight  1484 1484  0     0     0     0     0
#   Rocket           Tower   371  371   371   371   0     0     0
#   RoyalDelivery    Knight  437  437   437   437   437   437   0
#   RoyalDelivery    Tower   437  437   437   437   437   437   437
#
# One damage number per cell - Fireball 688 / 159 (tower share), Zap 192 / 58,
# Rocket 1484 / 371, RoyalDelivery 437 / 437.  The boundary is a hit/miss
# question, so the tests assert > 0 rather than the row damage, which
# test_spell_troop_damage.py and test_spell_tower_damage.py own.
#
# History of the disagreements this file first reported (52aaee9 fixed two):
#
#   1. The rolling Log's far edges were inclusive (|delta| <= half + r on both
#      sides).  Battle._tick_rolling now calls box_overlap, strict on the far
#      side: a Knight at +2450 across and 1100 beyond the endpoint is spared,
#      as ShapeTests.boxOverlap spares it.  (The Princess "2950" case was a
#      sign slip in this file: _probe_log_across(offset, "Tower") casts the Log
#      at +offset from her, so she stands at -offset from the Log, on the
#      box's NEAR side, where the reference is inclusive and hits.  Both the
#      port and the reference hit at 2950 and miss at 2951.)
#   2. A HIDDEN victim was hit by every spell's area.  BattleAreaQueries now
#      refuses it, as reference/AreaDamage.java's collection does for a
#      projectile's area; a HIDDEN Knight just inside a Fireball or a Zap takes
#      0, like the rolling Log.
#   3. Arrows - still open, see ArrowsChainTest and engine patch proposal
#      "arrows-ring" in the red-damage report.  crforge castProjectiles
#      (BattleWorld.java:1985-2094 @ 1f4243c4) casts MultipleProjectiles arrows
#      per wave: the first on the placed point, the rest on a ring of
#      3500 - 840 = 2660 at even angles, each landing on its RING point
#      (ProjectileFlight.java:501-506: the jitter only bends the flight), with
#      the ArrowsSpell radius 1400, inside the 3500 chain circle, at most once
#      per wave per victim.  The port now casts ONE 1400 arrow per wave and
#      lands it on the placed point plus the 840 jitter, so a Knight is sure of
#      all three waves only under 1060 and is never hit from 2740 out, where the
#      reference's ring hits it on every wave out to the chain circle (4000).
#
# Two observations outside the spell rule, both owned by other work in flight:
#   * entity.set_flag() writes entity.pending_flags, but nothing in the tree ever
#     merges pending_flags into entity.flags, so set_flag() never changes what
#     has_flag()/the engine reads.  This file sets entity.flags directly, as
#     test_king_wake_log.py does.
#   * A Cannon is spawned as kind "troop" with entity.building False because its
#     shipped row has no is_building column (Tesla/Xbow/InfernoTower do).  The
#     area rule then uses the circle (radius + 600) instead of the building
#     square clamp: a Fireball aimed at a Cannon's diagonal (2300, 2300) deals
#     688 at (2000, 2000) and 0 at (2300, 2300), where the reference's square
#     clamp would still hit.  Not pinned here because the data row is being
#     corrected elsewhere.
#
# Every assertion below is the measured current behaviour.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TOWER_POSITIONS

FREEZE_MS = 200000                      # a target that neither walks nor attacks
# Battle.play_card places every play through deploy_mask (crforge
# CardPlacement.place): a spell lands on the tile centre of its point, and an
# own-side spell (RoyalDelivery) aimed at the enemy half is moved back to the
# own half.  So every probe casts at a tile centre on side 0's half, where all
# these cards land unmoved, and offsets the VICTIM instead of the cast: the
# victim stands at cast - (dx, dy), the same relative geometry the old probes
# measured by casting at victim + (dx, dy).  (Was KNIGHT (9000, 16000), casts at
# PRINCESS + offset, LOG_START (9000, 10000), LOG_TOWER_START (3500 + offset,
# 15000): off-tile points the mask now snaps.)
KNIGHT = (9500, 14500)                  # the cast point; a Knight probe's centre
PRINCESS = TOWER_POSITIONS[1]["left"]   # (3500, 25500), collision_radius 1000
LOG_START = (9500, 10500)               # side 0's Log rolls up to (9500, 20600)
LOG_TRAVEL = 10100                      # the roll's length from its cast point
LOG_END_Y = LOG_START[1] + LOG_TRAVEL
LOG_TOWER_START = (3500, 14500)         # ends at (3500, 24600); she is moved to
LOG_TOWER_Y = LOG_TOWER_START[1] + LOG_TRAVEL + 400     # 400 beyond, as before

# The radius each single-circle card's impact is built with on the current tree.
# A projectile spell's impact takes the SPELL row's radius (Battle._spawn copies
# it over the projectile row's own).  Arrows is not here: its arrows keep
# ArrowsSpell's own 1400 and land on scattered points (ArrowsChainTest).
RADIUS = {
    "Fireball": 2500,
    "Zap": 2500,
    "Rocket": 2000,
    "RoyalDelivery": 3000,
}
# The projectile a card puts in the air, or None for an instant area spell.
PROJECTILE = {
    "Fireball": "FireballSpell",
    "Arrows": "ArrowsSpell",
    "Zap": None,
    "Rocket": "RocketSpell",
    "RoyalDelivery": "RoyalDeliveryProjectile",
}
VICTIM = {
    "Knight": (500, False),             # collision radius, is a building
    "Tower": (1000, True),
}
LOG_CARD = "LogProjectileRolling"
# Every card's flight/impact row, the Log included.
ROW = dict(PROJECTILE)
ROW[LOG_CARD] = LOG_CARD
LOG_ACROSS = 1950                       # ProjectileRadius: half-width across
LOG_ALONG = 600                         # ProjectileRadiusY: half-height along
OFFSETS = (0, 2000, 2500, 2999, 3000, 3001, 3500)


# ---------------------------------------------------------------------------
# The reference rule, implemented independently of the port (ShapeTests.java).
# ---------------------------------------------------------------------------

def reference_circle_hit(dx, dy, radius, victim_radius, building):
    """ShapeTests.withinCircleShape for a query point at (dx, dy) from the victim."""
    if not building:
        return dx * dx + dy * dy < (radius + victim_radius) ** 2
    def clamped(value):
        # clampedOffset: clamp into [-r, +r] and answer the distance moved.
        v = min(value, victim_radius)
        v = v if v > -victim_radius else -victim_radius
        return v - value
    ox = clamped(dx)
    oy = clamped(dy)
    if ox > radius or ox < -radius:
        return False
    if oy > radius or oy < -radius:
        return False
    return ox * ox + oy * oy < radius * radius


def reference_box_hit(dx, dy, half_across, half_along, victim_radius):
    """ShapeTests.boxOverlap: near edges inclusive, far edges strict."""
    if dx + victim_radius < -half_across:
        return False
    if dx - victim_radius >= half_across:
        return False
    if dy + victim_radius < -half_along:
        return False
    if dy - victim_radius >= half_along:
        return False
    return True


# ---------------------------------------------------------------------------
# Measurement helpers (the same freezing convention as test_spell_troop_damage).
# ---------------------------------------------------------------------------

def _arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    # The cast point is now on the caster's own half (see KNIGHT), inside its
    # crown towers' reach: they are silenced (test_clone_breadth's convention;
    # targeting_component_active alone does not stop a princess tower) so only
    # the spell deals damage.
    for unit in battle.units:
        if unit.side == side and unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = 10 ** 9
            unit.target.targeting_component_active = False


def _spawn_frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _move(unit, x, y):
    """Stands a (crown tower) victim at (x, y); the area query reads entity.x/y."""
    unit.entity.x = x
    unit.entity.y = y


def _cast(test_battle, card, x, y):
    """play_card at a tile centre; asserts the deploy mask did not move it."""
    if not test_battle.play_card(0, card, x, y):
        raise AssertionError("play_card refused %r" % (card,))
    landed = tuple(test_battle.plays[-1][3:5])
    if landed != (x, y):
        raise AssertionError("%r landed at %r, not %r" % (card, landed, (x, y)))


def _tower(battle, side, slot):
    return [u for u in battle.units
            if u.kind in ("king", "princess") and u.side == side and u.slot == slot][0]


def _resolve(battle, projectile_name, limit=300):
    """Steps until the card's one-shot (or its projectile) has landed."""
    for _ in range(limit):
        battle.step()
        if projectile_name is None:
            if not battle.pending_spells:
                return
        elif not [p for p in battle.projectiles if p.name == projectile_name]:
            return
    raise AssertionError("the spell never resolved")


def _probe_area(card, victim, dx, dy=0):
    """Plays ``card`` at a point (dx, dy) from a lone frozen victim; returns HP lost."""
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, 0, card)
    if victim == "Knight":
        unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] - dx, KNIGHT[1] - dy)
        _cast(battle, card, *KNIGHT)
    else:
        unit = _tower(battle, 1, "left")
        # Moved after the cast: her footprint would otherwise hold an own-side
        # card (RoyalDelivery) off its tile.
        _cast(battle, card, *KNIGHT)
        _move(unit, KNIGHT[0] - dx, KNIGHT[1] - dy)
    before = unit.hp.hit_points
    _resolve(battle, PROJECTILE[card])
    return before - unit.hp.hit_points


def _probe_log_across(offset, victim="Knight"):
    """The Log's box half-width: offset across the roll, level with the victim."""
    battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
    _arm(battle, 0, LOG_CARD)
    if victim == "Knight":
        unit = _spawn_frozen(battle, 1, "Knight", LOG_START[0] + offset, KNIGHT[1])
        _cast(battle, LOG_CARD, *LOG_START)
    else:
        unit = _tower(battle, 1, "left")
        # The Log deploys on its caster's own half only (deploy_mask.SPELL_OWN_SIDE),
        # held back by the enemy princesses' no-deploy boxes; she is moved after
        # the cast, as in _probe_area, since her box moved to y = 25000 reaches
        # row 14 and would push the cast off its tile.  Nothing has spawned yet,
        # so the roll meets her at the measured point either way.
        _cast(battle, LOG_CARD, *LOG_TOWER_START)
        _move(unit, LOG_TOWER_START[0] - offset, LOG_TOWER_Y)
    before = unit.hp.hit_points
    _resolve(battle, LOG_CARD)
    return before - unit.hp.hit_points


def _probe_log_beyond_end(offset):
    """The box half-height past the endpoint, where the roll stops at LOG_END_Y."""
    battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
    _arm(battle, 0, LOG_CARD)
    unit = _spawn_frozen(battle, 1, "Knight", LOG_START[0], LOG_END_Y + offset)
    before = unit.hp.hit_points
    _cast(battle, LOG_CARD, *LOG_START)
    _resolve(battle, LOG_CARD)
    return before - unit.hp.hit_points


class ReferenceRuleTest(unittest.TestCase):
    """The oracle itself: surface-to-surface, strict, with buildings clamped."""

    def test_a_circle_is_surface_to_surface_and_strict(self):
        # Centre-only would miss at 2500 (radius 2500); surface-to-surface hits.
        self.assertTrue(reference_circle_hit(2500, 0, 2500, 500, False))
        self.assertTrue(reference_circle_hit(2999, 0, 2500, 500, False))
        self.assertFalse(reference_circle_hit(3000, 0, 2500, 500, False))
        self.assertFalse(reference_circle_hit(2500, 0, 2500, 0, False))
        # The diagonal reaches radius + victim radius, on the circle's surface.
        self.assertTrue(reference_circle_hit(2121, 2121, 2500, 500, False))
        self.assertFalse(reference_circle_hit(2122, 2122, 2500, 500, False))

    def test_a_building_clamps_the_point_into_its_square(self):
        self.assertTrue(reference_circle_hit(2500, 0, 2500, 1000, True))
        self.assertFalse(reference_circle_hit(3500, 0, 2500, 1000, True))
        # (2500, 2500) is 3535 from her centre: outside radius+radius, so the
        # plain circle would miss, but the square clamp puts it inside.
        self.assertFalse(reference_circle_hit(2500, 2500, 2500, 1000, False))
        self.assertTrue(reference_circle_hit(2500, 2500, 2500, 1000, True))
        self.assertTrue(reference_circle_hit(2760, 2760, 2500, 1000, True))
        self.assertFalse(reference_circle_hit(2770, 2770, 2500, 1000, True))

    def test_a_rolling_box_is_asymmetric_at_the_edges(self):
        self.assertTrue(reference_box_hit(-2450, 0, LOG_ACROSS, LOG_ALONG, 500))
        self.assertFalse(reference_box_hit(2450, 0, LOG_ACROSS, LOG_ALONG, 500))
        self.assertTrue(reference_box_hit(0, -1100, LOG_ACROSS, LOG_ALONG, 500))
        self.assertFalse(reference_box_hit(0, 1100, LOG_ACROSS, LOG_ALONG, 500))


class SpellBoundaryTest(unittest.TestCase):
    """Every area spell's measured edge against the reference rule."""

    def test_the_requested_offset_table(self):
        # The task's offsets, each compared with the reference's own answer.
        for card in RADIUS:
            for victim in VICTIM:
                victim_radius, building = VICTIM[victim]
                for offset in OFFSETS:
                    measured = _probe_area(card, victim, offset) > 0
                    expected = reference_circle_hit(
                        offset, 0, RADIUS[card], victim_radius, building)
                    self.assertEqual(
                        measured, expected,
                        "%s vs %s at offset %d: measured %r, reference %r"
                        % (card, victim, offset, measured, expected))

    def test_the_axis_edge_is_radius_plus_victim_radius(self):
        # The last hit and first miss on the axis.  A centre-only rule would put
        # a Knight's edge at 2500 (Fireball) or 2000 (Rocket), not at 3000/2500.
        for card in RADIUS:
            for victim in VICTIM:
                victim_radius, _ = VICTIM[victim]
                edge = RADIUS[card] + victim_radius
                sign = -1 if victim == "Tower" else 1
                axis = "dy" if victim == "Tower" else "dx"
                def probe(offset):
                    if axis == "dy":
                        return _probe_area(card, victim, 0, sign * offset)
                    return _probe_area(card, victim, sign * offset, 0)
                self.assertGreater(probe(edge - 1), 0,
                                   "%s/%s just inside %d" % (card, victim, edge))
                self.assertEqual(probe(edge), 0,
                                 "%s/%s at the edge %d (== must miss)"
                                 % (card, victim, edge))
                self.assertEqual(probe(edge + 1), 0,
                                 "%s/%s just outside %d" % (card, victim, edge + 1))

    def test_damage_is_uniform_inside_the_circle(self):
        # The hit rule is about reach, not a falloff: a victim on the last inside
        # unit takes exactly what the victim at the centre takes.  (The row's own
        # damage is pinned in test_spell_troop_damage / test_spell_tower_damage.)
        for card in RADIUS:
            for victim in VICTIM:
                victim_radius, _ = VICTIM[victim]
                edge = RADIUS[card] + victim_radius
                if victim == "Knight":
                    centre, inside = _probe_area(card, victim, 0), _probe_area(
                        card, victim, edge - 1)
                else:
                    centre, inside = _probe_area(card, victim, 0, 0), _probe_area(
                        card, victim, 0, -(edge - 1))
                self.assertGreater(centre, 0, card)
                self.assertEqual(inside, centre, "%s/%s" % (card, victim))

    def test_a_knight_diagonal_uses_the_circle(self):
        # 2121 * sqrt(2) = 2999.6 from the centre, inside the 3000 surface.
        self.assertGreater(_probe_area("Fireball", "Knight", 2121, 2121), 0)
        self.assertEqual(_probe_area("Fireball", "Knight", 2122, 2122), 0)

    def test_a_princess_diagonal_uses_the_square_clamp(self):
        # Her square's corner is 1414 from the centre, so the clamped reach is
        # only 2500/sqrt(2) + 1000 = 2767: 2760 hits, 2770 does not.  The plain
        # circle would also have hit (2500, 2500) at 3535, which the square rule
        # does, while 2760 at 3535+ is where the two rules part.
        self.assertGreater(_probe_area("Fireball", "Tower", 2500, 2500), 0)
        self.assertGreater(_probe_area("Fireball", "Tower", 2760, 2760), 0)
        self.assertEqual(_probe_area("Fireball", "Tower", 2770, 2770), 0)


class RollingLogBoxTest(unittest.TestCase):
    """The Log's travelling box: 1950 across, 600 along, surface-to-surface."""

    def test_the_across_edges(self):
        self.assertEqual(_probe_log_across(-2451), 0)
        self.assertGreater(_probe_log_across(-2450), 0)     # near edge inclusive
        self.assertGreater(_probe_log_across(2449), 0)
        # The far edge is strict (box_overlap since 52aaee9; this file pinned
        # the old inclusive 2450 hit as a reported disagreement).
        self.assertEqual(_probe_log_across(2450), 0)
        self.assertEqual(_probe_log_across(2451), 0)
        # The Princess probe casts the Log at +offset from her, so she is on
        # the box's near side: 2950 is the inclusive edge, 2951 misses.
        self.assertGreater(_probe_log_across(2949, "Tower"), 0)
        self.assertGreater(_probe_log_across(2950, "Tower"), 0)
        self.assertEqual(_probe_log_across(2951, "Tower"), 0)

    def test_the_beyond_end_edge(self):
        # The roll stops at LOG_END_Y; the along half-height is 600 + 500, and
        # the far side (beyond the endpoint) is strict.
        self.assertGreater(_probe_log_beyond_end(-1100), 0)
        self.assertGreater(_probe_log_beyond_end(1099), 0)
        self.assertEqual(_probe_log_beyond_end(1100), 0)
        self.assertEqual(_probe_log_beyond_end(1101), 0)

    def test_the_far_edges_agree_with_the_reference(self):
        # boxOverlap is inclusive on the near side and strict on the far side;
        # the port now answers the same at every edge.  The offsets are the
        # victim's position from the Log (the Princess stands at -offset).
        self.assertTrue(reference_box_hit(-2450, 0, LOG_ACROSS, LOG_ALONG, 500))
        self.assertGreater(_probe_log_across(-2450), 0)
        self.assertFalse(reference_box_hit(2450, 0, LOG_ACROSS, LOG_ALONG, 500))
        self.assertEqual(_probe_log_across(2450), 0)
        self.assertTrue(reference_box_hit(-2950, 0, LOG_ACROSS, LOG_ALONG, 1000))
        self.assertGreater(_probe_log_across(2950, "Tower"), 0)
        self.assertFalse(reference_box_hit(-2951, 0, LOG_ACROSS, LOG_ALONG, 1000))
        self.assertEqual(_probe_log_across(2951, "Tower"), 0)
        self.assertFalse(reference_box_hit(0, 1100, LOG_ACROSS, LOG_ALONG, 500))
        self.assertEqual(_probe_log_beyond_end(1100), 0)


ARROW_ROW_RADIUS = 1400                 # ArrowsSpell's own Radius
ARROW_JITTER = ARROW_ROW_RADIUS * 60 // 100     # 840
ARROW_CHAIN_RADIUS = 3500               # the spell row's Radius: the chain circle
ARROW_RING = ARROW_CHAIN_RADIUS - ARROW_JITTER  # 2660


class ArrowsChainTest(unittest.TestCase):
    """Arrows: three waves of ten ring arrows, as the reference casts them."""

    def test_the_port_lands_ten_ring_arrows_per_wave(self):
        # Re-pinned with "arrows-ring": the port cast one jittered arrow per
        # wave, so a Knight at 1900 + 840 or 2999 took 0. It now casts ten a
        # wave on the reference ring and each wave hits a victim once, so
        # every point up to the ring takes all three waves (3 x 122); the
        # tower's 93 is unchanged (one hit a wave).
        knight_reach = ARROW_ROW_RADIUS + 500
        self.assertEqual(_probe_area("Arrows", "Knight", 0), 366)
        self.assertEqual(
            _probe_area("Arrows", "Knight", knight_reach - ARROW_JITTER - 1), 366)
        self.assertEqual(_probe_area("Arrows", "Knight", knight_reach + ARROW_JITTER), 366)
        self.assertEqual(_probe_area("Arrows", "Knight", 2999), 366)
        # 75 since 2026-12 (real game > crforge): the shipped ArrowsSpell
        # crown share is -80 (was the 2023 -75 -> 93); Supercell June 2026
        # gives 75 at level 11.
        self.assertEqual(_probe_area("Arrows", "Tower", 0, 0), 75)

    # Engine patch proposal "arrows-ring" (red-damage report, battle.py
    # _spawn's arrow_chain branch).  In crforge every wave puts an arrow on the
    # ring point (2660, 0) (castProjectiles: i == 1 turns (2660, 0) by 0) and
    # lands it there, so a Knight at +2800 is 140 from it, well inside
    # 1400 + 500, and inside the 3500 + 500 chain circle; the chain's hit ids
    # let each wave hit it once: 3 x 122 = 366.  At +3999 the same arrow is
    # 1339 away and the chain circle still holds it.  At +4000 the chain
    # circle refuses it (strict).  The port dealt 0 at both before the
    # proposal landed.
    def test_the_reference_ring_reaches_the_chain_circle(self):
        self.assertEqual(_probe_area("Arrows", "Knight", 2800), 366)
        self.assertEqual(_probe_area("Arrows", "Knight", 3999), 366)
        self.assertEqual(_probe_area("Arrows", "Knight", 4000), 0)


class FriendlyFireTest(unittest.TestCase):
    """A damaging spell only ever hits the other side."""

    def test_damaging_spells_spare_the_casters_units_and_buildings(self):
        # area.ownSide is hard-coded False in Battle.deal_area_damage, so the
        # caster's Knight, Tesla and towers are outside every spell's area even
        # when the aim point is on top of them.
        for card in list(PROJECTILE) + [LOG_CARD]:
            battle = Battle(decks=((card,) * 8, (card,) * 8))
            _arm(battle, 0, card)
            enemy = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
            own = _spawn_frozen(battle, 0, "Knight", *KNIGHT)
            own_building = _spawn_frozen(battle, 0, "Tesla", *KNIGHT)
            self.assertTrue(own_building.entity.building)
            before = (enemy.hp.hit_points, own.hp.hit_points, own_building.hp.hit_points)
            self.assertTrue(battle.play_card(0, card, *KNIGHT), card)
            _resolve(battle, ROW[card])
            self.assertGreater(before[0] - enemy.hp.hit_points, 0, card)
            self.assertEqual(own.hp.hit_points, before[1], card)
            self.assertEqual(own_building.hp.hit_points, before[2], card)

    def test_a_spell_never_hits_the_casters_own_crown_tower(self):
        for card in PROJECTILE:
            battle = Battle(decks=((card,) * 8, (card,) * 8))
            _arm(battle, 0, card)
            own_tower = _tower(battle, 0, "left")       # (3500, 6500)
            enemy = _spawn_frozen(battle, 1, "Knight", PRINCESS[0], 6500)
            before = own_tower.hp.hit_points
            self.assertTrue(battle.play_card(0, card, PRINCESS[0], 6500), card)
            _resolve(battle, PROJECTILE[card])
            # The tower does not take her own side's spell, while the enemy
            # standing in the same blast does (its loss may include her arrows).
            self.assertEqual(own_tower.hp.hit_points, before, card)
            self.assertGreater(enemy.hp.maximum - enemy.hp.hit_points, 0, card)

    def test_rage_buffs_only_the_casters_own_troops(self):
        battle = Battle(decks=(("Rage",) * 8, ("Knight",) * 8))
        _arm(battle, 0, "Rage")
        own = _spawn_frozen(battle, 0, "Knight", 9000, 14500)
        own_building = _spawn_frozen(battle, 0, "Tesla", 9000, 14500)
        self.assertTrue(own_building.entity.building)
        enemy = _spawn_frozen(battle, 1, "Knight", 9000, 14500)
        own_tower = _tower(battle, 0, "left")
        self.assertEqual(own.status_multiplier(), 1.0)
        self.assertTrue(battle.play_card(0, "Rage", 9000, 14500))
        for _ in range(20):
            battle.step()
        # Rage is only_own_troops: 1.30 for the caster's troop (shipped
        # BUFF.Rage +30% since 2026-12, was the 2023 +35%), nothing for a
        # building (the Tesla), an enemy troop, or the caster's own tower.
        self.assertAlmostEqual(own.status_multiplier(), 1.3)
        self.assertIn("Rage", own.status_buffs)
        self.assertEqual(own_building.status_multiplier(), 1.0)
        self.assertEqual(enemy.status_multiplier(), 1.0)
        self.assertEqual(own_tower.status_multiplier(), 1.0)
        self.assertEqual(own_building.status_buffs, {})
        self.assertEqual(enemy.status_buffs, {})


class StateAndMaskTest(unittest.TestCase):
    """0 HP, untargetable and hidden victims; the air and ground masks, at the edge."""

    def _flagged(self, card, flag, dx):
        battle = Battle(decks=((card,) * 8, (card,) * 8))
        _arm(battle, 0, card)
        unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + dx, KNIGHT[1])
        if flag is not None:
            unit.entity.flags |= getattr(unit.entity.flag_bits, flag.lower())
        before = unit.hp.hit_points
        self.assertTrue(battle.play_card(0, card, *KNIGHT))
        _resolve(battle, PROJECTILE[card])
        return before - unit.hp.hit_points, unit

    def test_untargetable_is_spared_at_the_edge(self):
        self.assertGreater(self._flagged("Fireball", None, 2999)[0], 0)
        self.assertEqual(self._flagged("Fireball", "UNTARGETABLE", 2999)[0], 0)
        self.assertEqual(self._flagged("Zap", "UNTARGETABLE", 2999)[0], 0)

    def test_hidden_is_spared_by_the_area_path(self):
        # The reference passes a hidden victim by in a projectile's area
        # (AreaDamage.java).  This file first pinned the port's full hit as a
        # reported bug; 52aaee9 ("hidden area refusal") made the area refuse
        # it, so a HIDDEN Knight just inside the edge takes 0 while the same
        # Knight unflagged takes the hit (test_untargetable_is_spared_at_the_edge).
        self.assertEqual(self._flagged("Fireball", "HIDDEN", 2999)[0], 0)
        self.assertEqual(self._flagged("Zap", "HIDDEN", 2999)[0], 0)
        # The rolling Log spares it too, because _tick_rolling tests the flag.
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        knight = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
        knight.entity.flags |= knight.entity.flag_bits.hidden
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_START))
        _resolve(battle, LOG_CARD)
        self.assertEqual(knight.hp.hit_points, knight.hp.maximum)

    def test_zero_hit_point_entities_do_not_shield_or_raise(self):
        # A 0-HP body already in the area must neither absorb the hit nor
        # interrupt it.  It stays at 0 while its neighbour takes the Zap.
        battle = Battle(decks=(("Zap",) * 8, ("Zap",) * 8))
        _arm(battle, 0, "Zap")
        zero = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
        zero.hp.hit_points = 0
        live = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + 99, KNIGHT[1])
        before = live.hp.hit_points
        self.assertTrue(battle.play_card(0, "Zap", *KNIGHT))
        battle.step()
        self.assertEqual(zero.hp.hit_points, 0)
        self.assertGreater(before - live.hp.hit_points, 0)

        # A row with no hit-points column at all (a 0-HP token) is refused by
        # the validator rather than counted as a victim; the blast still lands.
        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        _arm(battle, 0, "Fireball")
        knight = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
        bomb = _spawn_frozen(battle, 1, "BalloonBomb", *KNIGHT)
        self.assertIsNone(bomb.hp)
        before = knight.hp.hit_points
        self.assertTrue(battle.play_card(0, "Fireball", *KNIGHT))
        _resolve(battle, "FireballSpell")
        self.assertGreater(before - knight.hp.hit_points, 0)

    def test_air_and_ground_masks_at_the_edge(self):
        # Fireball reaches air and ground.  A LavaHound (r=750, air) is hit at
        # 3249 and missed at 3250 - radius plus its own radius - and a Knight
        # at its own edge (2999) is hit by the same spell.
        def fireball_against(card, x):
            battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
            _arm(battle, 0, "Fireball")
            unit = _spawn_frozen(battle, 1, card, x, KNIGHT[1])
            before = unit.hp.hit_points
            self.assertTrue(battle.play_card(0, "Fireball", *KNIGHT))
            _resolve(battle, "FireballSpell")
            return before - unit.hp.hit_points

        self.assertGreater(fireball_against("LavaHound", KNIGHT[0] + 3249), 0)
        self.assertEqual(fireball_against("LavaHound", KNIGHT[0] + 3250), 0)
        self.assertGreater(_probe_area("Fireball", "Knight", 2999, 0), 0)

        # Ground mask only: Earthquake spares the air unit and hits the ground
        # one at the same distance.  A zone pays its damage on its own cadence,
        # so the measurement runs past its life (3 s) rather than one tick.
        battle = Battle(decks=(("Earthquake",) * 8, ("Earthquake",) * 8))
        _arm(battle, 0, "Earthquake")
        hound = _spawn_frozen(battle, 1, "LavaHound", KNIGHT[0] + 2999, KNIGHT[1])
        knight = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + 2999, KNIGHT[1] - 2000)
        hound_before, knight_before = hound.hp.hit_points, knight.hp.hit_points
        self.assertTrue(battle.play_card(0, "Earthquake", *KNIGHT))
        for _ in range(100):
            battle.step()
        self.assertEqual(hound.hp.hit_points, hound_before)     # hits_air False
        self.assertGreater(knight_before - knight.hp.hit_points, 0)
        # The rolling Log is ground-only too: a Minion in the band takes nothing.
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        minion = _spawn_frozen(battle, 1, "Minion", *KNIGHT)
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_START))
        _resolve(battle, LOG_CARD)
        self.assertEqual(minion.hp.hit_points, minion.hp.maximum)


class BoundaryDisagreementTest(unittest.TestCase):
    """The complete list of measured/reference boundary disagreements."""

    # Empty since 52aaee9 made the Log's far edges strict.  (Arrows is not a
    # single circle and is compared in ArrowsChainTest.)
    KNOWN = frozenset()

    def test_the_area_spells_and_the_log_agree_with_the_reference(self):
        found = set()
        for card in RADIUS:
            for victim in VICTIM:
                victim_radius, building = VICTIM[victim]
                edge = RADIUS[card] + victim_radius
                for offset in (edge - 1, edge, edge + 1):
                    dy = -offset if victim == "Tower" else 0
                    dx = offset if victim != "Tower" else 0
                    measured = _probe_area(card, victim, dx, dy) > 0
                    expected = reference_circle_hit(
                        dx, dy, RADIUS[card], victim_radius, building)
                    if measured != expected:
                        found.add((card, victim, "axis", offset))
        for offset in (-2451, -2450, -2449, 2449, 2450, 2451):
            if ((_probe_log_across(offset) > 0)
                    != reference_box_hit(offset, 0, LOG_ACROSS, LOG_ALONG, 500)):
                found.add((LOG_CARD, "Knight", "across", offset))
        for offset in (-1, 2949, 2950, 2951):
            # The Log is cast at +offset from her: she is at -offset from it.
            if ((_probe_log_across(offset, "Tower") > 0)
                    != reference_box_hit(-offset, 0, LOG_ACROSS, LOG_ALONG, 1000)):
                found.add((LOG_CARD, "Tower", "across", offset))
        for offset in (-1100, 1099, 1100, 1101):
            if ((_probe_log_beyond_end(offset) > 0)
                    != reference_box_hit(0, offset, LOG_ACROSS, LOG_ALONG, 500)):
                found.add((LOG_CARD, "Knight", "beyond-end", offset))
        self.assertEqual(found, set(self.KNOWN))


if __name__ == "__main__":
    unittest.main()
