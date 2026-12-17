# Audit: the two area-hit defects measured in test_area_geometry.py, fixed.
#
# Reference read (crforge @ 1f4243c4aec474199ba83edc329b651686c350c6):
#   * ShapeTests.boxOverlap (core/src/main/java/org/crforge/core/pathfinding/
#     index/ShapeTests.java:117-135) tests the victim's square against the
#     travelling box. The near edges are inclusive (ex + r < x - radius refuses)
#     and the far edges are STRICT (ex - r >= x + radius refuses). The port's
#     old |delta| <= half + victim_radius was inclusive on both far edges.
#   * ProjectileFlight.java:665-677 answers AreaDamage.Queries.untouchable with
#     WorldEntity.passedByAreaCollection(), which passes a HIDDEN victim by
#     (WorldEntity.java:1399-1433). The port's BattleAreaQueries.untouchable
#     answered False, so Fireball and Zap damaged a hidden Knight although the
#     rolling Log already spared it.
#
# Measured on this tree, level 11, 50 ms ticks, 1000 units per tile. The Log
# rolls from (9500, 10500) to (9500, 20600); a Knight is collision radius 500
# and a Princess Tower 1000; the box is 1950 across and 600 along.
#
#   probe                         -value        -1        edge-1     edge      edge+1
#   ----------------------------  ------------  --------  ---------  --------  --------
#   Log across, Knight            -2450 hit     2450: 0   2449: hit  2450: 0   2451: 0
#   Log across, Princess Tower    -2950 hit     2950: 0   2949: hit  2950: 0   2951: 0
#   Log past the endpoint         -1100 hit     1100: 0   1099: hit  1100: 0   1101: 0
#
# The near edges still hit (-2450 / -2950 / -1100); only the far edges moved.
# A hidden Knight takes 0 from Fireball (688 when visible) and Zap (192 when
# visible). Untargetable, air/ground and 0-HP behaviour is unchanged.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TOWER_POSITIONS, box_overlap

FREEZE_MS = 200000
# Every cast point is a tile centre: Battle.play_card places through
# deploy_mask, which lands a spell on the tile centre of its point.  (Were
# KNIGHT (9000, 16000), LOG_START (9000, 10000), LOG_TOWER_START (3500, 15000),
# which the mask moves +500 to the tile centre; the victims are offset from
# these constants, so the measured relative geometry is unchanged.)
KNIGHT = (9500, 16500)
PRINCESS = TOWER_POSITIONS[1]["left"]      # (3500, 25500), collision radius 1000
LOG_START = (9500, 10500)                  # rolls up to (9500, 20600)
LOG_END_Y = LOG_START[1] + 10100
LOG_TOWER_START = (3500, 15500)            # ends at (3500, 25600)
LOG_CARD = "LogProjectileRolling"
LOG_ACROSS = 1950
LOG_ALONG = 600
PROJECTILE = {"Fireball": "FireballSpell", "Zap": None}


# ---------------------------------------------------------------------------
# The reference rule (ShapeTests.boxOverlap), independent of the port.
# ---------------------------------------------------------------------------

def reference_box_hit(dx, dy, half_across, half_along, victim_radius):
    """A victim centre at (dx, dy) from the box centre: near inclusive, far strict."""
    if dx + victim_radius < -half_across:
        return False
    if dx - victim_radius >= half_across:
        return False
    if dy + victim_radius < -half_along:
        return False
    if dy - victim_radius >= half_along:
        return False
    return True


class _Box:
    """The only fields box_overlap reads."""

    def __init__(self, x, y, collision_radius):
        self.x = x
        self.y = y
        self.collision_radius = collision_radius


# ---------------------------------------------------------------------------
# Measurement helpers (the freezing convention of test_area_geometry.py).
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


def _resolve(battle, projectile_name, limit=300):
    for _ in range(limit):
        battle.step()
        if projectile_name is None:
            if not battle.pending_spells:
                return
        elif not [p for p in battle.projectiles if p.name == projectile_name]:
            return
    raise AssertionError("the spell never resolved")


def _probe_area(card, dx, dy=0, hidden=False):
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, 0, card)
    unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + dx, KNIGHT[1] + dy)
    if hidden:
        unit.entity.flags |= unit.entity.flag_bits.hidden
    before = unit.hp.hit_points
    if not battle.play_card(0, card, *KNIGHT):
        raise AssertionError("play_card refused %r" % (card,))
    _resolve(battle, PROJECTILE[card])
    return before - unit.hp.hit_points


def _probe_log_across(offset, victim="Knight"):
    battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
    _arm(battle, 0, LOG_CARD)
    if victim == "Knight":
        unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + offset, KNIGHT[1])
    else:
        # The strict edge is the one where the victim is to the RIGHT of the
        # box (ex - r >= x + radius refuses), so the Princess moves and the Log
        # keeps rolling down her lane. Moving the cast instead would put her on
        # the near edge, which is inclusive.
        unit = _tower(battle, 1, "left")
        unit.entity.x = PRINCESS[0] + offset
    cast = LOG_START if victim == "Knight" else LOG_TOWER_START
    before = unit.hp.hit_points
    if not battle.play_card(0, LOG_CARD, *cast):
        raise AssertionError("play_card refused the Log")
    _resolve(battle, LOG_CARD)
    return before - unit.hp.hit_points


def _probe_log_beyond_end(offset):
    battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
    _arm(battle, 0, LOG_CARD)
    unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0], LOG_END_Y + offset)
    before = unit.hp.hit_points
    if not battle.play_card(0, LOG_CARD, *LOG_START):
        raise AssertionError("play_card refused the Log")
    _resolve(battle, LOG_CARD)
    return before - unit.hp.hit_points


# ---------------------------------------------------------------------------
# The helper itself: ShapeTests.boxOverlap with the strict far edge.
# ---------------------------------------------------------------------------

class BoxOverlapHelperTest(unittest.TestCase):
    def test_the_helper_matches_the_reference_at_every_edge(self):
        for reach in (500, 1000):
            for offset in (-2451, -2450, -2449, 2449, 2450, 2451,
                           2949, 2950, 2951):
                measured = box_overlap(_Box(offset, 0, reach), 0, 0,
                                       LOG_ACROSS, LOG_ALONG)
                expected = reference_box_hit(offset, 0, LOG_ACROSS, LOG_ALONG, reach)
                self.assertEqual(measured, expected, (reach, offset))

    def test_the_helper_is_strict_past_the_endpoint(self):
        for offset in (-1101, -1100, 1099, 1100, 1101):
            measured = box_overlap(_Box(0, offset, 500), 0, 0,
                                   LOG_ACROSS, LOG_ALONG)
            expected = reference_box_hit(0, offset, LOG_ACROSS, LOG_ALONG, 500)
            self.assertEqual(measured, expected, offset)


# ---------------------------------------------------------------------------
# Defect 1: the Log's far box edges.
# ---------------------------------------------------------------------------

class RollingLogFarEdgeTest(unittest.TestCase):
    def test_a_knight_across_the_roll_hits_at_2449_and_misses_at_2450(self):
        self.assertGreater(_probe_log_across(-2450), 0)     # near edge, inclusive
        self.assertGreater(_probe_log_across(2449), 0)
        self.assertEqual(_probe_log_across(2450), 0)        # far edge, strict
        self.assertEqual(_probe_log_across(2451), 0)

    def test_a_princess_across_the_roll_hits_at_2949_and_misses_at_2950(self):
        self.assertGreater(_probe_log_across(-2950, "Tower"), 0)
        self.assertGreater(_probe_log_across(2949, "Tower"), 0)
        self.assertEqual(_probe_log_across(2950, "Tower"), 0)
        self.assertEqual(_probe_log_across(2951, "Tower"), 0)

    def test_past_the_endpoint_hits_at_1099_and_misses_at_1100(self):
        self.assertGreater(_probe_log_beyond_end(-1100), 0)
        self.assertGreater(_probe_log_beyond_end(1099), 0)
        self.assertEqual(_probe_log_beyond_end(1100), 0)
        self.assertEqual(_probe_log_beyond_end(1101), 0)

    def test_the_whole_measured_table_agrees_with_the_reference(self):
        measured = {
            ("Knight", -2451): _probe_log_across(-2451),
            ("Knight", -2450): _probe_log_across(-2450),
            ("Knight", 2449): _probe_log_across(2449),
            ("Knight", 2450): _probe_log_across(2450),
            ("Knight", 2451): _probe_log_across(2451),
            ("Tower", 2949): _probe_log_across(2949, "Tower"),
            ("Tower", 2950): _probe_log_across(2950, "Tower"),
            ("Tower", 2951): _probe_log_across(2951, "Tower"),
        }
        # Damage re-pinned 2026-12 (real game > crforge): the Hog deck's
        # LogProjectileRolling row is the shipped Common 105 / -87 (268 / 35 at
        # level 11), not the 2023 Legendary 240 / -80 (290 / 58). The corridor
        # edges are unchanged.
        expected = {
            ("Knight", -2451): 0,
            ("Knight", -2450): 268,
            ("Knight", 2449): 268,
            ("Knight", 2450): 0,
            ("Knight", 2451): 0,
            ("Tower", 2949): 35,
            ("Tower", 2950): 0,
            ("Tower", 2951): 0,
        }
        self.assertEqual(measured, expected)


# ---------------------------------------------------------------------------
# Defect 2: a hidden victim is passed by the area collection.
# ---------------------------------------------------------------------------

class HiddenAreaVictimTest(unittest.TestCase):
    def test_fireball_spares_a_hidden_knight(self):
        self.assertEqual(_probe_area("Fireball", 0, hidden=True), 0)
        self.assertEqual(_probe_area("Fireball", 0), 688)

    def test_zap_spares_a_hidden_knight(self):
        self.assertEqual(_probe_area("Zap", 0, hidden=True), 0)
        self.assertEqual(_probe_area("Zap", 0), 192)

    def test_a_hidden_knight_inside_every_last_legal_offset_is_spared(self):
        self.assertEqual(_probe_area("Fireball", 2999, hidden=True), 0)
        self.assertEqual(_probe_area("Zap", 2999, hidden=True), 0)

    def test_the_rolling_log_still_spares_a_hidden_knight(self):
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        knight = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
        knight.entity.flags |= knight.entity.flag_bits.hidden
        before = knight.hp.hit_points
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_START))
        _resolve(battle, LOG_CARD)
        self.assertEqual(knight.hp.hit_points, before)

    def test_a_hidden_victim_takes_no_push_or_stun(self):
        # The Log and Zap already push/stun through outcome.victims; a hidden
        # victim is no longer collected, so it keeps its position and state.
        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        knight = _spawn_frozen(battle, 1, "Knight", *KNIGHT)
        knight.entity.flags |= knight.entity.flag_bits.hidden
        start = (knight.entity.x, knight.entity.y)
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_START))
        _resolve(battle, LOG_CARD)
        self.assertEqual((knight.entity.x, knight.entity.y), start)
        self.assertEqual(knight.hp.hit_points, knight.hp.maximum)


# ---------------------------------------------------------------------------
# Unchanged state and mask behaviour at the edge.
# ---------------------------------------------------------------------------

class UnchangedStateTest(unittest.TestCase):
    def _flagged(self, card, flag, dx):
        battle = Battle(decks=((card,) * 8, (card,) * 8))
        _arm(battle, 0, card)
        unit = _spawn_frozen(battle, 1, "Knight", KNIGHT[0] + dx, KNIGHT[1])
        if flag is not None:
            unit.entity.flags |= getattr(unit.entity.flag_bits, flag.lower())
        before = unit.hp.hit_points
        self.assertTrue(battle.play_card(0, card, *KNIGHT))
        _resolve(battle, PROJECTILE[card])
        return before - unit.hp.hit_points

    def test_untargetable_is_still_spared(self):
        self.assertGreater(self._flagged("Fireball", None, 2999), 0)
        self.assertEqual(self._flagged("Fireball", "UNTARGETABLE", 2999), 0)
        self.assertEqual(self._flagged("Zap", "UNTARGETABLE", 2999), 0)

    def test_air_and_ground_masks_at_the_edge(self):
        battle = Battle(decks=(("Fireball",) * 8, ("Fireball",) * 8))
        _arm(battle, 0, "Fireball")
        hound = _spawn_frozen(battle, 1, "LavaHound", KNIGHT[0] + 3249, KNIGHT[1])
        before = hound.hp.hit_points
        self.assertTrue(battle.play_card(0, "Fireball", *KNIGHT))
        _resolve(battle, "FireballSpell")
        self.assertGreater(before - hound.hp.hit_points, 0)
        self.assertEqual(_probe_area("Fireball", 3249, hidden=True), 0)

        battle = Battle(decks=((LOG_CARD,) * 8, (LOG_CARD,) * 8))
        _arm(battle, 0, LOG_CARD)
        minion = _spawn_frozen(battle, 1, "Minion", *KNIGHT)
        self.assertTrue(battle.play_card(0, LOG_CARD, *LOG_START))
        _resolve(battle, LOG_CARD)
        self.assertEqual(minion.hp.hit_points, minion.hp.maximum)

    def test_zero_hit_point_entities_do_not_shield_or_raise(self):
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


if __name__ == "__main__":
    unittest.main()
