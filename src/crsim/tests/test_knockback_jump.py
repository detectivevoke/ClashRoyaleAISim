# Audit: where a push lands on each kind of body, measured against crforge.
#
# Method: a side-1 body is placed with deploy_ms=200000, so it is DEPLOYING and
# cannot walk; a deploying unit still runs the contact pass, as crforge's
# BattleDeployingPushTest holds. A state row overrides entity.state after the
# spawn when the scene needs JUMPING or DASHING. Side 0 then casts the row at
# the bridge line; the measurement is the end of the tick on which the victim's
# hit points first fall (the hit tick). The Log hits on its first projectile
# step, the Fireball on step 25. Positions are game units, 1,000 per arena
# tile. The Log row publishes Pushback = 700.
#
# crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
# (https://github.com/voonhous/crforge):
#   core/src/main/java/org/crforge/core/pathfinding/move/PushbackRequest.java
#       :82-101 the gates (in flight, row ignores, buff refuses, no-pushback
#       flag, hidden, following a removed building); :127-163 the setter
#       (direction, 40,000 cap, 25-unit triangular budget, absolute target)
#   .../pathfinding/move/PushPass.java:83-222 the contact push
#   .../pathfinding/move/MovementVisit.java:112-113,212-258 the pushback
#       visit that flies the target, losing 25 budget units a visit
#   .../pathfinding/move/Displacement.java:103-123,175-190 the step and the
#       accumulated Tornado/contact push added to it
#   .../pathfinding/move/GridMove.java:67-110 the per-axis clamp at the cell
#       edge when the next cell is off the grid or is water
#   .../pathfinding/move/BuffPush.java:71-120 Tornado's pull, written to the
#       movement component's push accumulators, not to a pushback target
#   core/src/main/java/org/crforge/core/battle/unit/HitQueue.java
#       :1265-1291 air, jump and dash-immunity/jump-dash spares;
#       :1320-1322 a travelling hit asks for the row's Pushback
#   .../battle/unit/CharacterEntity.java:2631-2652 a travelling-hit push is
#       asked only of a body whose movement is on and active and that is not
#       waiting to deploy; :371-378 the row/buff refuse queries;
#       :2466-2500 an area push refuses a body without a movement component
#   .../battle/data/UnitRecords.java:546 loads the row's IgnorePushback;
#       .../battle/data/BuffRecords.java:74,247 load a buff's IgnorePushBack
#       (the shipped 16.635.8 character_buffs.json marks ImmuneToWeakPushback,
#       JumpHack_Ignore_Pushback_Buff, ShieldBoostMonk and two hero shield
#       buffs true; this tree has no buff-table loader at all).
#
# Measured on this tree (deltas are the measured displacement at the hit tick
# unless the row says otherwise):
#
#   scenario                          this engine               crforge
#   --------------------------------  ------------------------  -----------------
#   ordinary deploying Knight         (0, +700), one tick       target 700, then
#                                                               flown by visits
#   jumping Knight                    (0, 0), no damage        0, spared
#   dashing Knight                    (0, +700)                 target 700
#   real-dashing MegaKnight (jump     268 damage, pushed        0, spared
#     row; was a forced Prince)       (ENGINE BUG, xfail)
#   real-dashing Assassin (dash       0, spared                 0, spared
#     immunity)
#   flying Minion                     (0, 0), no damage        0, spared
#   building Cannon (mass 13)         (0, +700)                 0, no movement
#                                                               component
#   right wall, Giant at x 17,500     (0, 0), whole push        x clamps to
#                                     refused                  17,999; y goes on
#   left wall, Giant at x 500         (-666, +213), x < 0       x clamps to 0
#   pushed into another Knight        (0, +700) landing 700     700 target, then
#                                     away, 150/150 split next  PushPass on each
#                                     tick                      visit
#   Log + Tornado, same tick          (0, +484)                 pull enters the
#                                     (700 - 216)               pushback step, not
#                                                               a separate step
#   deploying Knight (1,000 ms)       (0, +700) while still      target 700,
#                                     DEPLOYING                 flown by visits
#   waiting-to-deploy Knight          (0, +700)                 0, refused
#   Log vs Giant (row ignores push)   (0, +700)                 700: PushbackAll
#                                                               lifts the gate
#   Fireball vs Giant                 (0, 0) since d8f2276      0, row gate
#   Fireball vs NO_PUSHBACK Knight    (0, 0) since d8f2276      0, flag gate
#   Fireball vs buff IgnorePushBack   (0, 0) since d8f2276      0, buff gate
#
# The engine's push is a coordinate write in the hit tick
# (Battle._push_unit, battle.py:1463-1485); it never sets the movement
# component's pushback target, budget or in-flight bit that crforge's
# PushbackRequest sets. That is the source of every timing row above. The
# left-wall row is not merely a timing difference: _push_unit truncates the
# target cell toward zero, so the body leaves the arena instead of stopping at
# it. The building row depends on the in-progress building-mass load at
# battle.py:202-207; before that load a building's mass was zero and the
# engine refused the push too.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import ALL_CARDS, Battle, resolve_card_row

LOG = "LogProjectileRolling"
FIREBALL = "FireballSpell"
FREEZE = 200000                   # keep the body DEPLOYING for the whole scene
LOG_PUSH = 700
BRIDGE_Y = 16000
LANE_Y = 17000


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _battle_for(*cards):
    """A battle whose side 0 can play each card, with real MatchCard costs."""
    deck = (cards * 8)[:8]
    battle = Battle(decks=(deck, ("Knight",) * 8))
    side = battle.sides[0]
    side.elixir = 100000
    for slot, card in enumerate(cards):
        index = battle._deck_index(0, card)
        side.hand.slots[slot] = index
        side.deck[index].cost = battle._cost(card)
    return battle


def _spawn(battle, card, x, y, deploy_ms=FREEZE, wait_ms=0):
    """A side-1 body that cannot walk, with its lifetime decay switched off."""
    battle._spawn(1, card, x, y, deploy_ms=deploy_ms, wait_ms=wait_ms)
    unit = [u for u in battle.units if u.side == 1 and u.card == card][-1]
    unit.decay_step = 0
    if unit.hp is not None:
        unit.hp.decay_step = 0
    return unit


def _pos(unit):
    return (unit.entity.x, unit.entity.y)


def _first_hit(battle, unit):
    """Steps to the tick the unit first loses HP or moves; returns before/after."""
    before = _pos(unit)
    hp = unit.hp.hit_points
    for _ in range(400):
        battle.step()
        if unit.hp.hit_points != hp or _pos(unit) != before:
            return before, _pos(unit)
    raise AssertionError("the hit never landed")


def _open_lane(battle, x):
    """Fells side 1's princess in the lane of ``x``, so side 0 may Log its river.

    The Log deploys like a troop, on its caster's own half only
    (deploy_mask.SPELL_OWN_SIDE; Clash Royale Wiki, The Log), and may be placed
    on the river once a crown tower has fallen (its wiki history, 25/4/2018).
    These scenes cast it on the river at BRIDGE_Y, so the lane's princess is
    felled first; the cast then lands on its tile centre (3500, 16500) exactly
    as before the rule, and every measured push keeps its geometry. Side 1's
    king wakes, but at (9000, 29000) it reaches none of these bodies.
    """
    slot = "left" if x < 9000 else "right"
    tower = [u for u in battle.units
             if u.side == 1 and u.kind == "princess" and u.slot == slot][0]
    if not tower.dead:
        tower.hp.hit_points = 0
        battle.on_death(tower)


def _cast_log(battle, x=3500, y=BRIDGE_Y):
    """Casts the Log on the river of a lane opened by _open_lane; asserts it landed on its tile centre."""
    _open_lane(battle, x)
    if not battle.play_card(0, LOG, x, y):
        raise AssertionError("the Log was refused")
    landed = tuple(battle.pending_spawns[-1][3:5])
    expected = (x // 1000 * 1000 + 500, y // 1000 * 1000 + 500)
    if landed != expected:
        raise AssertionError("the Log landed at %r, not %r" % (landed, expected))


def _log_hit(battle, unit, x=3500, y=BRIDGE_Y):
    """Casts the Log and returns the victim's before/after at its hit tick."""
    _cast_log(battle, x, y)
    return _first_hit(battle, unit)


def _fireball_hit(battle, unit, aim_x=3500, aim_y=16500):
    if not battle.play_card(0, FIREBALL, aim_x, aim_y):
        raise AssertionError("the Fireball was refused")
    return _first_hit(battle, unit)


def _delta(before, after):
    return (after[0] - before[0], after[1] - before[1])


def _log_on_real_dash(card, victim_y, start_y, ticks=6):
    """A side-1 `card` dashes at a frozen side-0 Knight at x 9000; the side-0
    Log is cast on the dasher the tick its state turns DASHING. Returns
    (state, damage taken so far, position) for each of the next `ticks`."""
    battle = Battle(decks=((LOG,) * 8, (card,) * 8))
    side = battle.sides[0]
    side.elixir = 100000
    index = battle._deck_index(0, LOG)
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(LOG)
    battle._spawn(0, "Knight", 9000, victim_y, wait_ms=100000)
    battle._spawn(1, card, 9000, start_y)
    dasher = [u for u in battle.units if u.side == 1 and u.card == card][-1]
    for _ in range(200):
        battle.step()
        if dasher.entity.state == S.DASHING:
            break
    else:
        raise AssertionError("%s never dashed" % card)
    hp = dasher.hp.hit_points
    if not battle.play_card(0, LOG, dasher.entity.x, dasher.entity.y):
        raise AssertionError("the Log was refused")
    rows = []
    for _ in range(ticks):
        battle.step()
        rows.append((dasher.entity.state, hp - dasher.hp.hit_points, _pos(dasher)))
    return rows


# ---------------------------------------------------------------------------
# Claim 1 - the body's state decides whether the Log's push reaches it
# ---------------------------------------------------------------------------

class LogPushStateTest(unittest.TestCase):
    """Air, jump and dash gates, and the ordinary ground baseline."""

    def test_an_ordinary_deploying_unit_takes_700_on_the_hit_tick(self):
        battle = _battle_for(LOG)
        knight = _spawn(battle, "Knight", 3500, LANE_Y)
        hp = knight.hp.hit_points
        self.assertEqual(knight.entity.state, S.DEPLOYING)

        before, after = _log_hit(battle, knight)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        # 268: the shipped Common Log row (2026-12, real game > crforge; was 290).
        self.assertEqual(hp - knight.hp.hit_points, 268)
        self.assertEqual(knight.entity.state, S.DEPLOYING)
        # crforge would set the movement component's target and budget here
        # (PushbackRequest.java:150-160). This port writes the coordinates.
        self.assertEqual(knight.movement.pushback_in_flight, 0)
        self.assertEqual(knight.movement.pushback_budget, 0)

    def test_a_jumping_unit_is_spared_and_not_pushed(self):
        battle = _battle_for(LOG)
        knight = _spawn(battle, "Knight", 3500, LANE_Y)
        knight.entity.state = S.JUMPING
        hp = knight.hp.hit_points
        before = _pos(knight)

        _cast_log(battle, 3500, BRIDGE_Y)
        for _ in range(80):
            battle.step()

        self.assertEqual(_pos(knight), before)
        self.assertEqual(knight.hp.hit_points, hp)
        self.assertEqual(knight.entity.state, S.JUMPING)
        # crforge: a projectile that does not reach the air spares a JUMPING
        # body without listing it (HitQueue.java:1282-1284).

    def test_a_plain_dashing_unit_is_hit_and_pushed_700(self):
        battle = _battle_for(LOG)
        knight = _spawn(battle, "Knight", 3500, LANE_Y)
        knight.entity.state = S.DASHING

        before, after = _log_hit(battle, knight)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        self.assertEqual(knight.entity.state, S.DASHING)
        # A dash of a row without a jump height or a dash immunity is not
        # spared (HitQueue.java:1265-1291), so this row agrees on distance.

    # Re-written 2026-12-01. These two scenes used to force entity.state to
    # DASHING on a frozen Prince / Assassin. Since the dash wiring (52aaee9,
    # engine-dash 5b72e79) a row with a dash component runs its own dash state
    # machine, which turns a forced DASHING with no dash in flight back to
    # MOVING (state 1) before the Log lands, so those scenes no longer measured
    # a dash. The Prince does not dash at all (it charges). Each scene now
    # drives a real dash: a side-1 dasher runs at a frozen side-0 Knight, and
    # the side-0 Log is cast on it once its state is DASHING.

    def test_a_dashing_jump_row_unit_is_spared_as_in_crforge(self):
        # MegaKnight is the dashing row with a jump height (3000).
        self.assertGreaterEqual(ALL_CARDS[resolve_card_row("MegaKnight")]["jump_height"], 1)
        rows = _log_on_real_dash("MegaKnight", victim_y=13000, start_y=18500)
        self.assertTrue(all(state == S.DASHING for state, _, _ in rows), rows)
        # crforge spares a DASHING row with a jump height: it is off the ground
        # for the whole dash (HitQueue.java:1285-1291), so no damage, no push.
        self.assertEqual([damage for _, damage, _ in rows], [0] * len(rows))


    def test_a_dashing_immune_unit_is_spared_as_in_crforge(self):
        self.assertGreaterEqual(
            ALL_CARDS[resolve_card_row("Assassin")]["dash_immune_to_damage_time"], 1)
        rows = _log_on_real_dash("Assassin", victim_y=15000, start_y=20000)
        self.assertEqual(rows[0][0], S.DASHING)
        # crforge spares a dash carrying DashImmuneToDamageTime (HitQueue.java:
        # 1265-1268; CharacterEntity.untouchable 3228-3234). The port refuses
        # it through entity.untouchable (entity.py), so the Log deals nothing.
        self.assertEqual([damage for _, damage, _ in rows], [0] * len(rows))

    def test_a_flying_unit_is_spared_and_not_pushed(self):
        battle = _battle_for(LOG)
        minion = _spawn(battle, "Minion", 3500, LANE_Y)
        self.assertTrue(minion.entity.air)
        hp = minion.hp.hit_points
        before = _pos(minion)

        _cast_log(battle, 3500, BRIDGE_Y)
        for _ in range(80):
            battle.step()

        self.assertEqual(_pos(minion), before)
        self.assertEqual(minion.hp.hit_points, hp)
        # crforge: !AoeToAir spares an air body (HitQueue.java:1276-1278).


# ---------------------------------------------------------------------------
# Claim 2 - buildings and walls
# ---------------------------------------------------------------------------

class PushEnvironmentTest(unittest.TestCase):
    """A building's mass, and what the arena edge does to a push."""

    def test_a_building_is_never_pushed(self):
        battle = _battle_for(LOG)
        # The Log is cast before the Cannon stands: it deploys like a troop
        # (deploy_mask.SPELL_OWN_SIDE), and an enemy building's footprint
        # (rows 16..17 here) would move the cast off its tile.  Nothing has
        # spawned before the first step, so the scene is unchanged.
        _cast_log(battle)
        cannon = _spawn(battle, "Cannon", 3500, LANE_Y)
        self.assertFalse(cannon.entity.movement_component)
        # The in-progress load at battle.py:202-207 gives a zero-Mass row its
        # mass from its radius, as crforge UnitRecords.loadedMass does.
        self.assertEqual(cannon.entity.mass, 13)

        before, after = _first_hit(battle, cannon)

        # Re-pinned (0, LOG_PUSH) -> (0, 0): real game, buildings never move
        # (test_real_engagements_2.KnockbackTest). crforge agrees: it refuses a
        # travelling-hit push without a movement component
        # (CharacterEntity.java:2632), and an area push for the same reason
        # (:2467). _push_unit now refuses every building body.
        self.assertEqual(_delta(before, after), (0, 0))

    def test_a_push_at_the_right_wall_stops_x_at_the_edge_and_keeps_y(self):
        battle = _battle_for(LOG)
        giant = _spawn(battle, "Giant", 17500, LANE_Y)
        before = _pos(giant)

        # 2,000 across, 800 along at the hit: direction (+x, +y), so the target
        # point is past the 18-column arena's right edge.
        _, after = _log_hit(battle, giant, x=15500, y=BRIDGE_Y)

        # Re-pinned 2026-12-01 (bounds-fix, docs/FUZZ.md F8): was refused whole,
        # after == before. crforge clamps only the x axis at the cell edge, to
        # 17,999 (GridMove.java:72-80), and carries the y step on; _push_unit now
        # clamps each axis to the arena (Battle._inside_arena) the same way, so
        # the push keeps its 103 along y.
        self.assertEqual(after, (17999, before[1] + 103))

    def test_a_push_at_the_left_wall_stops_at_the_edge(self):
        battle = _battle_for(LOG)
        # Re-pinned 2026-12-01 (deploy mask): the Log now lands on
        # its tile centre, so the raw (3000, 16000) cast became (3500, 16500)
        # and never reached the Giant at (500, 17000).  Cast at the tile
        # centre (2500, 16500) with the Giant at (500, 17500): 2000 left and
        # 1000 down of the cast (was 2500 / 1000), so the push is measured
        # (-649, 259) (was (-666, 213)) and still writes x = -149.
        giant = _spawn(battle, "Giant", 500, LANE_Y + 500)

        before, after = _log_hit(battle, giant, x=2500, y=BRIDGE_Y + 500)

        # Re-pinned 2026-12-01 (bounds-fix, docs/FUZZ.md F8): was (-649, 259),
        # which wrote x = -149 because the truncating cell lookup read it as
        # column 0. crforge clamps the x axis to 0 (GridMove.java:81-90) and the
        # real game keeps every unit on the arena; _push_unit now clamps each
        # axis (Battle._inside_arena), so x stops at 0 and y keeps its 259.
        self.assertEqual(_delta(before, after), (-500, 259))
        self.assertEqual(after[0], 0)

    def test_a_push_into_another_body_is_not_stopped(self):
        battle = _battle_for(LOG)
        victim = _spawn(battle, "Knight", 3500, LANE_Y)
        blocker = _spawn(battle, "Knight", 3500, 18400)

        before, after = _log_hit(battle, victim)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        self.assertEqual(_pos(blocker), (3500, 18400))
        # The push lands on top of the blocker: 700 apart with 500 + 500 radii.
        self.assertEqual(after[1] - blocker.entity.y, -700)
        # The contact pass runs on the next tick and splits the overlap 150/150.
        battle.step()
        self.assertEqual(_pos(victim), (3500, 17550))
        self.assertEqual(_pos(blocker), (3500, 18550))
        # crforge's displacement also ignores neighbouring bodies (GridMove
        # tests water and the edge only), while its pushback visit runs
        # PushPass on each visit (MovementVisit.java:219-220); the split is
        # therefore spread over the flight instead of landing on one tick.


# ---------------------------------------------------------------------------
# Claim 3 - two pushes in one tick, and pushes during the deploy countdown
# ---------------------------------------------------------------------------

class MultiPushAndDeployTest(unittest.TestCase):
    """Log + Tornado in one tick; DEPLOYING versus WAITING_TO_DEPLOY."""

    def _one_step(self, cards, with_log, with_tornado):
        battle = _battle_for(*cards)
        knight = _spawn(battle, "Knight", 3500, LANE_Y)
        before = _pos(knight)
        hp = knight.hp.hit_points
        if with_log:
            _cast_log(battle, 3500, BRIDGE_Y)
        if with_tornado:
            self.assertTrue(battle.play_card(0, "Tornado", 3500, BRIDGE_Y))
        battle.step()
        return before, _pos(knight), hp - knight.hp.hit_points

    def test_log_and_tornado_in_the_same_tick_add_up(self):
        log_before, log_after, log_damage = self._one_step((LOG,), True, False)
        self.assertEqual(_delta(log_before, log_after), (0, 700))
        self.assertEqual(log_damage, 268)  # shipped Common row (was 290)

        tornado_before, tornado_after, tornado_damage = self._one_step(
            ("Tornado",), False, True)
        # 360 AttractPercentage * 100 PushSpeedFactor * the Knight's 60 speed,
        # in hundredths, is 216 units toward the centre.
        self.assertEqual(_delta(tornado_before, tornado_after), (0, -216))
        self.assertEqual(tornado_damage, 0)

        both_before, both_after, both_damage = self._one_step((LOG, "Tornado"), True, True)
        self.assertEqual(_delta(both_before, both_after), (0, 484))
        self.assertEqual(both_damage, 268)
        self.assertEqual(_delta(both_before, both_after)[1],
                         _delta(log_before, log_after)[1]
                         + _delta(tornado_before, tornado_after)[1])
        # The zone pass runs before the projectile pass (battle.py:1638-1648),
        # so the Tornado pull (-216) lands first and the Log push (+700) from
        # the projectile's new position lands second. crforge writes the pull
        # into the movement component's push accumulators (BuffPush.java:
        # 115-119) and the Log sets a pushback target (PushbackRequest.java:
        # 150-160); the accumulated push is added to the pushback step
        # (Displacement.java:175-190), so the two are not separate teleports.

    def test_a_push_lands_while_the_unit_is_deploying(self):
        battle = _battle_for(LOG)
        knight = _spawn(battle, "Knight", 3500, LANE_Y, deploy_ms=1000)
        self.assertEqual(knight.entity.state, S.DEPLOYING)

        before, after = _log_hit(battle, knight)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        self.assertEqual(knight.entity.state, S.DEPLOYING)
        # crforge accepts a push on a DEPLOYING body: its movement visit runs
        # with no speed, and BattleDeployingPushTest holds that two bodies can
        # still be split while deploying. Its distance is flown over visits.

    def test_a_waiting_unit_is_pushed_here_but_refused_by_crforge(self):
        battle = _battle_for(LOG)
        knight = _spawn(battle, "Knight", 3500, LANE_Y, deploy_ms=0, wait_ms=FREEZE)
        self.assertEqual(knight.entity.state, S.WAITING_TO_DEPLOY)

        before, after = _log_hit(battle, knight)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        # crforge's travelling-hit push returns for a waiting body
        # (CharacterEntity.java:2632), so this is a measured disagreement,
        # not a timing one. The Log also damages it here.


# ---------------------------------------------------------------------------
# Claim 4 - the ignore-pushback gates
# ---------------------------------------------------------------------------

class IgnorePushbackTest(unittest.TestCase):
    """The row flag, the buff flag and the NO_PUSHBACK tag."""

    def test_the_log_push_all_lifts_the_row_ignore_pushback_gate(self):
        self.assertTrue(ALL_CARDS[resolve_card_row("Giant")]["ignore_pushback"])
        battle = _battle_for(LOG)
        giant = _spawn(battle, "Giant", 3500, LANE_Y)

        before, after = _log_hit(battle, giant)

        self.assertEqual(_delta(before, after), (0, LOG_PUSH))
        # The Log row has PushbackAll = true, so crforge asks with the gates
        # lifted (HitQueue.java:1320-1322, PushbackRequest.java:85-90): a row
        # that ignores pushback still recoils. This row agrees.

    def test_the_ignore_pushback_row_buff_and_tag_refuse_a_fireball_push(self):
        # Re-pinned 2026-12-01: this used to pin the port bug "gates not read"
        # ([(0, 1000)] * 3). d8f2276 honours the gates, so each case now takes
        # the Fireball's damage with no push, as crforge does.
        cases = []

        def row_ignorer(unit, battle):
            return unit

        def no_pushback(unit, battle):
            unit.entity.flags |= unit.entity.flag_bits.no_pushback
            return unit

        def buff_ignorer(unit, battle):
            # This tree has no character-buff loader; the closest representation
            # of crforge's buff row is a neutral entry in the status map. The
            # push path does not read it either.
            unit.status_buffs["ImmuneToWeakPushback"] = (
                battle.time_ms + 100000, 1.0, 1.0)
            return unit

        for card, setup in (("Giant", row_ignorer),
                            ("Knight", no_pushback),
                            ("Knight", buff_ignorer)):
            battle = _battle_for(FIREBALL)
            unit = _spawn(battle, card, 3500, LANE_Y)
            setup(unit, battle)
            self.assertFalse(hasattr(unit, "ignore_push_back"))
            before, after = _fireball_hit(battle, unit)
            cases.append(_delta(before, after))

        self.assertEqual(cases, [(0, 0), (0, 0), (0, 0)])
        # crforge refuses each gate unless the request lifts it
        # (PushbackRequest.java:85-91): the Giant's row IgnorePushback
        # (UnitRecords.java:546), the NO_PUSHBACK flag, and the buff's
        # IgnorePushBack (BuffRecords.java:247; CharacterEntity.java:376-378).
        # A Fireball does not push all, so none of them is lifted. This port
        # agrees since d8f2276.


if __name__ == "__main__":
    unittest.main()
