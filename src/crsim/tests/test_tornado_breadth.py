# Audit: Tornado's pull and damage across the breadth of the area-effect model:
# the per-tick displacement, the total a cast can drag, the air/ground and
# building masks, the AttractPercentage / PushSpeedFactor / LateralPushPercentage
# / PushMassFactor arithmetic, the buff_data damage and crown share, and the
# interaction with a walking, stunned, slowed and charging unit.
#
# Method: as test_status_breadth.py - inject the spell into Battle.pending_spells,
# spawn the victim with wait_ms=200000 so it cannot walk out of the zone, and step
# 50 ms ticks. A synthetic zone is appended directly when the row's buff numbers
# are varied; it is the same Zone the cast builds. Every number is the shipped
# 16.635.8 row read from card_data_all.SPELLS and the level-11 scaling battle.py
# applies to it.
#
# Reference read: crforge core/src/main/java/org/crforge/core/battle/unit/
# AreaEffectEntity.java and core/src/main/java/org/crforge/core/pathfinding/move/
# BuffPush.java @ 1f4243c4aec474199ba83edc329b651686c350c6
# (https://github.com/voonhous/crforge), with BuffPushTest.java in the same
# checkout as the arithmetic's own expected values:
#   * AreaEffectEntity.java:866-885 - a circle row pulls once per hit, i.e. on
#     the buff's HitFrequency (Tornado 500 ms), not every movement tick.
#   * AreaEffectEntity.java:1325-1358 - the pull's own filter: in the circle, not
#     a building, an enemy of the area, and the movement slot on.
#   * AreaEffectEntity.java:1375-1394 - BuffPush.push is given the row's Speed,
#     JumpHeight and Mass, the unit's side, and its live air/hovering layer.
#   * BuffPush.java:86-119 - the vector, the integer arithmetic (truncation
#     toward zero, docs line 32), the coincident-centre back-line step (lines
#     86-91), the JUMPING skip and the DASHING-with-jumpHeight skip (93-99), and
#     the accumulated-push output for the next movement visit (115-119).
#   * BuffPush.java:24-25 - "It is the configured speed, not the buffed speed or
#     the route step" and "the pull does not stop at the centre".
#
# Measured on the current tree: level 11, 50 ms ticks, cast centre (9000, 14500),
# victim 1000 units to the east unless stated. "steps" are the displacement the
# victim makes on each tick, in order; the zone exists for 1050 ms and is pulled
# on its 22 ticks from 0 to 1050 inclusive:
#
#   victim              speed  air   steps                         total  reaches C
#   ------------------  -----  ----  ----------------------------  -----  ---------
#   Knight                 60  no    216 216 216 216 136           1000   5 ticks
#   Giant                  45  no    162 x6, 28                    1000   7 ticks
#   HogRider              120  no    432 432 136                   1000   3 ticks
#   Minion                 90  yes   324 324 324 28                1000   4 ticks
#   LavaHound              45  yes   162 x6, 28                    1000   7 ticks
#   Knight 5000 east       60  no    216 x22                       4752   stops 248
#                                                                          short
#   Tesla/Cannon/BombTower  0  no    0                               0   immune
#   PrincessTower/KingTower 0  no    0                               0   immune
#
# Damage: 106 dps at level 11 is 271 dps, a 500 ms hit is 135. The zone's two
# hits land on the 500 and 1000 ms ticks (end times 550 and 1050): 270 a troop,
# 270 a building, 270 an air unit. The crown tower takes the buff_data share
# -83%, i.e. ceil(17 * 135 / 100) = 23 a hit and 46 a cast.
#
# real game > crforge (2026-12): the shipped row is 60 dps (153 at level 11),
# HitFrequency 550 and crown -70. A 550 ms hit is 84, the crown share
# ceil(30 * 84 / 100) = 26, and the 1050 ms zone lands only ONE hit (on the
# 550 ms tick, end time 600; the 1100 ms hit is past its life): 84 a troop,
# building or air unit, 26 a crown tower per cast. The pins below carry these.
# Re-pinned 2026-12-01 (data-shipped): crforge (BuffComponent.crownTowerDamage)
# and the wiki Cards table give 25: the share is taken of the 153 per second
# (ceil(30 * 153 / 100) = 46) and then cut to one 550 ms hit (46 * 550 // 1000
# = 25), not of the 84 hit. The tower pins below are 25.
#
# Synthetic buff table (Knight, 1000 east, one tick):
#
#   variant                                    port step     BuffPush.push
#   -----------------------------------------  ------------  --------------
#   attract 360, speed factor 100              (-216, 0)     (-216, 0)
#   attract 360, speed factor 0                (-3, 0)       (-3, 0)
#   attract 450, speed factor 120              (-324, 0)     (-324, 0)
#   attract 0, lateral 200, factor 100         (0, -120)     (0, -120)
#   attract 360, factor 100, mass factor 50    (-151, 0)     (-151, 0)
#   attract 360, factor 100, mass factor 500   (0, 0)        (0, 0)
#   attract 360, factor 0, victim (7, 3)       (-3, -2)      (-3, -1)   DIFF
#   attract 360, factor 100, victim (600,-800) (-130, 172)   (-129, 172) DIFF
#   attract 360, factor 100, victim 136 away   (-136, 0)     (-216, 0)  DIFF
#   attract 360, factor 100, victim on centre  (0, 0)        (0, 216)   DIFF
#
# Differences with the reference measured here (reported, not fixed):
#
#   1. CADENCE. The port pulls every 50 ms tick (Battle.Zone.tick calls
#      _zone_pull_tick unconditionally while the zone lives), 22 pulls a cast.
#      The reference pulls once per hit, on HitFrequency (500 ms), two pulls a
#      cast. A Knight 1000 away is dragged the whole 1000 by the port; the
#      reference asks BuffPush twice and moves it about 432. A Knight 5000 away
#      loses 4752 in one cast where the reference loses 432. This is the
#      headline difference.
#   2. STOPPING AT THE CENTRE. The port lands the last step exactly on the
#      centre and then skips distance == 0 forever. BuffPush says the pull does
#      not stop at the centre (docs line 25) and gives a coincident victim a
#      full 216 step toward its own back line (BuffPushTest.java:72-81). A
#      victim 136 away ends on the centre here; BuffPush's vector is -216.
#   3. INTEGER DIVISION. The port's // floors; BuffPush truncates toward zero
#      (docs line 32). Every negative axis can be one unit larger: (7, 3) at
#      speed factor 0 gives (-3, -2) here and (-3, -1) in BuffPush; (600, -800)
#      gives (-130, 172) here and (-129, 172) there.
#   4. MOVEMENT SLOT. The reference pulls only a unit whose movement slot is on
#      (AreaEffectEntity.java:754-767, 1351-1353). The port pulls a unit waiting
#      to deploy (state 11) and even one with entity.movement_active = False;
#      the frozen-victim convention every status test uses is therefore a
#      victim the reference would not pull.
#   5. DASHING. The reference refuses DASHING when the row's JumpHeight is above
#      0 (BuffPush.java:96-99; BuffPushTest.java:84-92). The port skips only
#      JUMPING, so a dashing MegaKnight (JumpHeight 3000), DarkPrince (4000) or
#      HogRider (4000) is still pulled, by its configured speed.
#   6. PUSH ACCUMULATORS. The reference adds the pull to pushX/pushY, counts it
#      as one more push, lifts the 150 cap and lets collision pushes share the
#      average (BuffPush.java:115-119). The port writes entity.x/entity.y
#      directly in _zone_pull_tick, so collision averaging, the push count and
#      the cap do not exist; it applies the vector even under a stun and before
#      the damage, while the reference queues it for the next movement visit.
#      It also refuses a water cell for an air unit, where BuffPush clears
#      pushStuck for air/hovering (line 117; not pinned below).
#   7. ANGLE WINDOW. The port reads attract_min_angle/attract_max_angle but never
#      applies them; the reference refuses to create a moving area effect with
#      an angle window (AreaEffectEntity.java:688-696). Tornado's window is 0/0,
#      so it is inert, but the port would not refuse a row that set one.
#
# Agreements pinned below: the 360 / 100 row, the shared speed-share arithmetic
# (360 * 100 * speed / 100 / 100), the lateral and mass shares, the JUMPING
# skip, air and ground both reached, buildings and both crown-tower kinds
# immune to the pull and not to the damage, the 135 per hit and the -83% crown
# share, and the pull's use of the configured speed rather than the slowed,
# stunned or charging walk budget.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, TOWER_POSITIONS, Zone, _rarity
from crsim.card_data_all import SPELLS
from crsim.fixedmath import isqrt

CENTRE = (9000, 14500)
FREEZE_MS = 200000


def _advance(battle, until_ms):
    while battle.time_ms < until_ms:
        battle.step()


def _cast(battle, side, card, x, y):
    battle.pending_spells.append((battle.time_ms, side, card, x, y))


def _spawn(battle, side, card, x, y, wait_ms=FREEZE_MS, deploy_ms=None):
    battle._spawn(side, card, x, y, wait_ms=wait_ms, deploy_ms=deploy_ms)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def _distance(a, b):
    return isqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2)


def _track(battle, unit, ticks):
    """The victim's per-tick displacement, as the integer Euclidean step."""
    steps = []
    for _ in range(ticks):
        before = (unit.entity.x, unit.entity.y)
        battle.step()
        steps.append(_distance(before, (unit.entity.x, unit.entity.y)))
    return steps


# ---------------------------------------------------------------------------
# The reference's BuffPush.push, implemented independently of the port
# (BuffPush.java @ 1f4243c4aec474199ba83edc329b651686c350c6, lines 86-119).
# ---------------------------------------------------------------------------

def _trunc_div(a, b):
    """Java int division: toward zero."""
    quotient = abs(a) // abs(b)
    return quotient if (a >= 0) == (b > 0) else -quotient


def buff_push(dx, dy, attract_percentage, lateral_percentage, mass_factor,
              speed_factor, state, speed, jump_height, side, mass):
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        # On the centre itself: straight toward the entity's own back line.
        dy = -1 if (side & 1) == 0 else 1
        length_squared = 1
    length = max(isqrt(length_squared), 1)
    if state == S.JUMPING:
        return (0, 0)
    if state == S.DASHING and jump_height > 0:
        return (0, 0)
    attract = attract_percentage
    lateral = lateral_percentage
    if speed_factor >= 1:
        attract = speed_factor * attract_percentage * speed // 100
        lateral = speed_factor * lateral_percentage * speed // 100
    if mass_factor >= 1:
        weight = min(mass * mass_factor, 1000)
        attract = attract + _trunc_div(weight * attract, -1000)
        lateral = lateral + _trunc_div(weight * lateral, -1000)
    radial = _trunc_div(attract, 100)
    sideways = _trunc_div(lateral, 100)
    push_x = radial * dx - sideways * dy
    push_y = radial * dy + sideways * dx
    return (_trunc_div(push_x, length), _trunc_div(push_y, length))


def _synthetic(card, dx, dy, attract=360, lateral=0, speed_factor=100,
               mass_factor=0, state=None):
    """Spawns a frozen victim at (dx, dy) from CENTRE, appends a tuned zone, ticks once."""
    battle = Battle()
    unit = _spawn(battle, 1, card, CENTRE[0] + dx, CENTRE[1] + dy)
    if state is not None:
        unit.entity.state = state
    spell = dict(SPELLS["Tornado"])
    spell["buff_data"] = dict(
        SPELLS["Tornado"]["buff_data"],
        attract_percentage=attract,
        lateral_push_percentage=lateral,
        push_speed_factor=speed_factor,
        push_mass_factor=mass_factor)
    battle.zones.append(Zone(
        0, "Tornado", CENTRE[0], CENTRE[1], spell, 11, _rarity("Tornado"),
        None, battle.time_ms))
    before = (unit.entity.x, unit.entity.y)
    battle.step()
    return (unit.entity.x - before[0], unit.entity.y - before[1]), unit, battle


class TornadoRowTest(unittest.TestCase):
    """The shipped row and the Zone the cast builds from it."""

    def test_row_and_buff_numbers(self):
        tornado = SPELLS["Tornado"]
        buff = tornado["buff_data"]
        self.assertEqual(tornado["damage"], 0)
        self.assertEqual(tornado["radius"], 5500)
        self.assertEqual(tornado["life_duration"], 1050)
        self.assertEqual(tornado["crown_tower_damage_percent"], 0)
        self.assertTrue(tornado["only_enemies"])
        self.assertTrue(tornado["hits_air"])
        self.assertTrue(tornado["hits_ground"])
        self.assertEqual(tornado["buff"], "Tornado")
        self.assertEqual(tornado["buff_time"], 500)
        # real game > crforge (2026-12): shipped Tornado buff; was 106 / 500 / -83
        self.assertEqual(buff["damage_per_second"], 60)
        self.assertEqual(buff["hit_frequency"], 550)
        self.assertEqual(buff["crown_tower_damage_percent"], -70)
        self.assertEqual(buff["building_damage_percent"], 0)
        self.assertEqual(buff["attract_percentage"], 360)
        self.assertEqual(buff["lateral_push_percentage"], 0)
        self.assertEqual(buff["push_mass_factor"], 0)
        self.assertEqual(buff["push_speed_factor"], 100)
        self.assertEqual(buff["attract_min_angle"], 0)
        self.assertEqual(buff["attract_max_angle"], 0)
        self.assertTrue(buff["controlled_by_parent"])
        self.assertTrue(buff["enable_stacking"])

    def test_zone_reads_the_buff_data_damage_and_crown_share(self):
        battle = Battle()
        _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        zone = battle.zones[0]
        self.assertEqual(zone.radius, 5500)
        self.assertEqual(zone.life_ms, 1050)
        # real game > crforge (2026-12): HitFrequency 550; was 500
        self.assertEqual(zone.hit_frequency, 550)
        # 60 dps at level 11 is 153; a 550 ms hit floors to 84. The crown
        # tower takes ceil(30 * 84 / 100) = 26. Both numbers live in buff_data:
        # the spell row's own crown column is 0, and reading it would make the
        # tower immune.
        # real game > crforge (2026-12): dps 60 / crown -70; was 135 / 23
        self.assertEqual(zone.damage, 84)
        self.assertEqual(zone.tower_damage, 25)   # 26 before data-shipped (header)
        self.assertEqual(zone.building_percent, 0)
        self.assertEqual(zone.attract_percentage, 360)
        self.assertEqual(zone.lateral_push_percentage, 0)
        self.assertEqual(zone.push_mass_factor, 0)
        self.assertEqual(zone.push_speed_factor, 100)
        self.assertTrue(zone.pulls)
        self.assertTrue(zone.hits_air)
        self.assertTrue(zone.hits_ground)
        self.assertFalse(zone.only_own)
        self.assertEqual(zone.buff_name, "Tornado")
        self.assertEqual(zone.buff_time, 500)
        # real game > crforge (2026-12): HitFrequency 550; was 500 / 500
        self.assertEqual(zone.buff_period, 550)
        self.assertEqual(zone.next_damage_ms, 550)


class PullCadenceTest(unittest.TestCase):
    """The measured per-tick table: 216 = 100 * 360 * 60 / 100 / 100 on the axis."""

    def test_knight_216_a_tick_to_the_centre(self):
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        _cast(battle, 0, "Tornado", *CENTRE)
        self.assertEqual(knight.speed_config.speed, 60)
        steps = _track(battle, knight, 26)
        self.assertEqual(steps, [216, 216, 216, 216, 136] + [0] * 21)
        self.assertEqual(sum(steps), 1000)
        self.assertEqual((knight.entity.x, knight.entity.y), CENTRE)
        self.assertEqual(len(battle.zones), 0)

    def test_giant_162_a_tick(self):
        battle = Battle()
        giant = _spawn(battle, 1, "Giant", 10000, CENTRE[1])
        _cast(battle, 0, "Tornado", *CENTRE)
        self.assertEqual(giant.speed_config.speed, 45)
        steps = _track(battle, giant, 10)
        self.assertEqual(steps, [162] * 6 + [28] + [0] * 3)
        self.assertEqual(sum(steps), 1000)

    def test_hogrider_432_a_tick(self):
        battle = Battle()
        rider = _spawn(battle, 1, "HogRider", 10000, CENTRE[1])
        _cast(battle, 0, "Tornado", *CENTRE)
        self.assertEqual(rider.speed_config.speed, 120)
        steps = _track(battle, rider, 5)
        self.assertEqual(steps, [432, 432, 136, 0, 0])
        self.assertEqual(sum(steps), 1000)

    def test_air_victims_are_pulled(self):
        for card, speed, steps in (
                ("Minion", 90, [324, 324, 324, 28]),
                ("LavaHound", 45, [162] * 6 + [28])):
            battle = Battle()
            unit = _spawn(battle, 1, card, 10000, CENTRE[1])
            self.assertTrue(unit.entity.air, card)
            self.assertEqual(unit.speed_config.speed, speed, card)
            _cast(battle, 0, "Tornado", *CENTRE)
            measured = _track(battle, unit, len(steps))
            self.assertEqual(measured, steps, card)
            self.assertEqual(sum(measured), 1000, card)

    def test_air_and_ground_are_reached_by_one_cast(self):
        battle = Battle()
        hound = _spawn(battle, 1, "LavaHound", 10000, CENTRE[1])
        knight = _spawn(battle, 1, "Knight", 8000, CENTRE[1])
        hound_hp, knight_hp = hound.hp.hit_points, knight.hp.hit_points
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        self.assertEqual(hound.entity.x, 9838)      # -162 toward the centre
        self.assertEqual(knight.entity.x, 8216)     # +216 toward the centre
        _advance(battle, 1200)
        # real game > crforge (2026-12): one 84 hit a cast (60 dps, 550 ms); was 270
        self.assertEqual(hound_hp - hound.hp.hit_points, 84)
        self.assertEqual(knight_hp - knight.hp.hit_points, 84)

    def test_the_life_caps_a_far_victims_total(self):
        # 5000 east is still inside radius + the Knight's 500 collision radius.
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 14000, CENTRE[1])
        _cast(battle, 0, "Tornado", *CENTRE)
        steps = _track(battle, knight, 26)
        self.assertEqual(steps, [216] * 22 + [0] * 4)
        self.assertEqual(sum(steps), 4752)
        # The zone's 1050 ms ends the pulls 248 short of the centre; this is the
        # 22-pull cadence difference from the reference's two hit pulls (about
        # 432) in one cast.
        self.assertEqual((knight.entity.x, knight.entity.y), (9248, CENTRE[1]))
        self.assertEqual(_distance((knight.entity.x, knight.entity.y), CENTRE), 248)
        self.assertEqual(len(battle.zones), 0)

    def test_a_waiting_or_movement_off_victim_is_still_pulled(self):
        # DIFFERENCE 4: AreaEffectEntity's pull needs the movement slot on.
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        self.assertEqual(knight.entity.state, S.WAITING_TO_DEPLOY)
        knight.entity.movement_active = False
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        self.assertEqual(knight.entity.x, 9784)
        self.assertEqual(knight.entity.state, S.WAITING_TO_DEPLOY)
        self.assertFalse(knight.entity.movement_active)

    def test_friendly_units_are_neither_pulled_nor_damaged(self):
        battle = Battle()
        knight = _spawn(battle, 0, "Knight", 10000, CENTRE[1])
        hp = knight.hp.hit_points
        _cast(battle, 0, "Tornado", *CENTRE)
        _advance(battle, 1200)
        self.assertEqual((knight.entity.x, knight.entity.y), (10000, CENTRE[1]))
        self.assertEqual(knight.hp.hit_points, hp)


class ImmuneTest(unittest.TestCase):
    """Buildings and both crown-tower kinds: no pull, full area damage or share."""

    def test_buildings_are_immune_to_the_pull_but_not_the_damage(self):
        for card in ("Tesla", "Cannon", "BombTower"):
            battle = Battle()
            building = _spawn(battle, 1, card, 10000, CENTRE[1])
            self.assertTrue(building.entity.building, card)
            self.assertGreater(building.entity.mass, 0, card)
            hp = building.hp.hit_points
            _cast(battle, 0, "Tornado", *CENTRE)
            _advance(battle, 1200)
            self.assertEqual((building.entity.x, building.entity.y),
                             (10000, CENTRE[1]), card)
            # real game > crforge (2026-12): one 84 hit a cast; was 270
            self.assertEqual(hp - building.hp.hit_points, 84, card)

    def test_crown_towers_are_immune_and_take_the_70_percent_share(self):
        for kind in ("princess", "king"):
            battle = Battle()
            tower = [u for u in battle.units
                     if u.side == 1 and u.kind == kind][0]
            hp = tower.hp.hit_points
            before = (tower.entity.x, tower.entity.y)
            _cast(battle, 0, "Tornado", *before)
            _advance(battle, 1200)
            self.assertEqual((tower.entity.x, tower.entity.y), before, kind)
            # real game > crforge (2026-12): one hit, crown -70 -> 25 (header); was 46
            self.assertEqual(hp - tower.hp.hit_points, 25, kind)
        # The princess row is the pinned one; a King is the same crown target.
        princess = TOWER_POSITIONS[1]["left"]
        self.assertEqual(princess, (3500, 25500))


class DamageTest(unittest.TestCase):
    """84 a 550 ms hit, one hit a cast; the tower's 26 a hit (was 135 x2 / 23)."""

    def test_a_troop_takes_one_hit_of_84(self):
        # real game > crforge (2026-12): HitFrequency 550 and 60 dps make the
        # cast ONE hit of 84 on the 550 ms tick (end time 600); the 1100 ms hit
        # is past the 1050 ms life. The premise "two hits of 135" no longer
        # holds; the checkpoints move from 500/550 to 550/600 and the pins were
        # 135 (hp 1631) after the first hit and 270 (hp 1496) after the second.
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        hp = knight.hp.hit_points
        _cast(battle, 0, "Tornado", *CENTRE)
        _advance(battle, 550)
        self.assertEqual(knight.hp.hit_points, hp)          # no hit yet
        _advance(battle, 600)
        self.assertEqual(hp - knight.hp.hit_points, 84)     # the only hit
        self.assertEqual(knight.hp.hit_points, 1682)
        _advance(battle, 1050)
        self.assertEqual(hp - knight.hp.hit_points, 84)     # no second hit
        self.assertEqual(knight.hp.hit_points, 1682)
        _advance(battle, 1200)
        self.assertEqual(hp - knight.hp.hit_points, 84)     # was 270
        self.assertEqual(len(battle.zones), 0)

    def test_the_tower_takes_25_a_cast(self):
        battle = Battle()
        tower = [u for u in battle.units
                 if u.side == 1 and u.kind == "princess" and u.slot == "left"][0]
        hp = tower.hp.hit_points
        _cast(battle, 0, "Tornado", tower.entity.x, tower.entity.y)
        # real game > crforge (2026-12): one hit at 550 ms (end 600) of
        # ceil(30 * 84 / 100) = 26; was 23 at 550 and 46 at 1050
        _advance(battle, 550)
        self.assertEqual(hp - tower.hp.hit_points, 0)
        _advance(battle, 600)
        self.assertEqual(hp - tower.hp.hit_points, 25)   # 26 before data-shipped
        _advance(battle, 1050)
        self.assertEqual(hp - tower.hp.hit_points, 25)

    def test_an_air_unit_takes_the_same_number(self):
        battle = Battle()
        hound = _spawn(battle, 1, "LavaHound", 10000, CENTRE[1])
        hp = hound.hp.hit_points
        _cast(battle, 0, "Tornado", *CENTRE)
        _advance(battle, 1200)
        # real game > crforge (2026-12): one 84 hit a cast; was 270
        self.assertEqual(hp - hound.hp.hit_points, 84)


class BuffPushComparisonTest(unittest.TestCase):
    """The port's one-tick step next to BuffPush.push's accumulator vector."""

    def _compare(self, dx, dy, **kwargs):
        delta, unit, battle = _synthetic("Knight", dx, dy, **kwargs)
        expected = buff_push(
            -dx, -dy, kwargs.get("attract", 360), kwargs.get("lateral", 0),
            kwargs.get("mass_factor", 0), kwargs.get("speed_factor", 100),
            unit.entity.state, unit.speed_config.speed,
            unit.movement_config.jump_height, 1, unit.entity.mass)
        return delta, expected, unit, battle

    def test_the_speed_share_agrees(self):
        # All positive and exact: the row, a speed factor of 0 (raw percentage),
        # and a SuperArcherTornado-like 450 at 120.
        for dx, kwargs, expected in (
                (1000, {}, (-216, 0)),
                (1000, {"speed_factor": 0}, (-3, 0)),
                (1000, {"attract": 450, "speed_factor": 120}, (-324, 0))):
            delta, reference, _, _ = self._compare(dx, 0, **kwargs)
            self.assertEqual(delta, expected)
            self.assertEqual(reference, expected)

    def test_lateral_and_mass_shares_agree(self):
        # BuffPushTest.java:105-129's own cases, with the victim 1000 east so
        # dx is -1000.
        for kwargs, expected in (
                ({"attract": 0, "lateral": 200}, (0, -120)),
                ({"mass_factor": 50}, (-151, 0)),
                ({"mass_factor": 500}, (0, 0))):
            delta, reference, _, _ = self._compare(1000, 0, **kwargs)
            self.assertEqual(delta, expected)
            self.assertEqual(reference, expected)

    def test_jumping_is_skipped_by_both(self):
        delta, unit, _ = _synthetic("Knight", 1000, 0, state=S.JUMPING)
        self.assertEqual(delta, (0, 0))
        self.assertEqual(
            buff_push(-1000, 0, 360, 0, 0, 100, S.JUMPING,
                      unit.speed_config.speed, 0, 1, unit.entity.mass),
            (0, 0))

    def test_dashing_with_a_jump_row_is_pulled_only_by_the_port(self):
        # DIFFERENCE 5: BuffPush.java:96-99 returns for DASHING + JumpHeight.
        # MegaKnight and DarkPrince are the shipped rows that combine them.
        for card, jump, expected_step in (
                ("MegaKnight", 3000, -216),
                ("DarkPrince", 4000, -216),
                ("HogRider", 4000, -432)):
            battle = Battle()
            unit = _spawn(battle, 1, card, 10000, CENTRE[1])
            self.assertEqual(unit.movement_config.jump_height, jump, card)
            unit.entity.state = S.DASHING
            _cast(battle, 0, "Tornado", *CENTRE)
            battle.step()
            self.assertEqual(unit.entity.x - 10000, expected_step, card)
            self.assertEqual(
                buff_push(-1000, 0, 360, 0, 0, 100, S.DASHING,
                          unit.speed_config.speed, jump, 1, unit.entity.mass),
                (0, 0), card)

    def test_the_engine_stops_on_the_centre(self):
        # DIFFERENCE 2: BuffPush.java's docs say the pull does not stop at the
        # centre, and 216 is a full step even 136 away.
        delta, reference, unit, _ = self._compare(136, 0)
        self.assertEqual(delta, (-136, 0))
        self.assertEqual(reference, (-216, 0))
        self.assertEqual((unit.entity.x, unit.entity.y), CENTRE)

    def test_a_coincident_victim_is_left_alone(self):
        # DIFFERENCE 2: BuffPush.java:86-91 pulls a centre-standing side-1 unit
        # one full step toward its own back line (+y); the port skips it.
        delta, reference, unit, _ = self._compare(0, 0)
        self.assertEqual(delta, (0, 0))
        self.assertEqual(reference, (0, 216))
        self.assertEqual((unit.entity.x, unit.entity.y), CENTRE)

    def test_negative_division_floors_instead_of_truncating(self):
        # DIFFERENCE 3: Python // floors, BuffPush truncates toward zero.
        delta, reference, _, _ = self._compare(7, 3, speed_factor=0)
        self.assertEqual(delta, (-3, -2))
        self.assertEqual(reference, (-3, -1))
        delta, reference, _, _ = self._compare(600, -800)
        self.assertEqual(delta, (-130, 172))
        self.assertEqual(reference, (-129, 172))

    def test_the_vector_is_the_configured_speed_not_the_walk_budget(self):
        # A slowed Knight walks at budget 51 but still has configured speed 60;
        # BuffPush.java:24-25 uses the configured speed, as the port does.
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        knight.apply_status("Poison", battle.time_ms + 5000, 0.85, 1.0,
                            stacking=True, source="test")
        self.assertAlmostEqual(knight.slow_multiplier, 0.85)
        self.assertEqual(knight.movement_queries.speed_budget(), 51)
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        self.assertEqual(knight.entity.x, 9784)
        self.assertEqual(
            buff_push(-1000, 0, 360, 0, 0, 100, S.WAITING_TO_DEPLOY, 60, 0, 1, 6),
            (-216, 0))


class StateInteractionTest(unittest.TestCase):
    """A walking, stunned and charging victim."""

    def test_a_walking_unit_walks_and_is_pulled_in_the_same_tick(self):
        # Two identical battles; only one casts. The pull is direct displacement
        # (step 1: 12500 -> 12716) and the walk is re-read from that point: the
        # pulled unit then walks -52 where the control walks -42, so the net
        # difference from the control is 206, not the full 216 pull.
        control_battle = Battle(seed=1234)
        control = _spawn(control_battle, 1, "Knight", 9000, 12500,
                         wait_ms=0, deploy_ms=0)
        pulled_battle = Battle(seed=1234)
        pulled = _spawn(pulled_battle, 1, "Knight", 9000, 12500,
                        wait_ms=0, deploy_ms=0)
        _cast(pulled_battle, 0, "Tornado", 9000, 14000)

        control_battle.step()
        pulled_battle.step()
        self.assertEqual(control.entity.state, S.MOVING)
        self.assertEqual(pulled.entity.state, S.MOVING)
        self.assertEqual((control.entity.x, control.entity.y), (9042, 12458))
        self.assertEqual((pulled.entity.x, pulled.entity.y), (9028, 12664))
        self.assertEqual(pulled.entity.y - control.entity.y, 206)
        self.assertGreater(pulled.entity.y, 12500)      # the pull's direction

    def test_a_stunned_unit_is_pulled_although_it_cannot_walk(self):
        # DIFFERENCE 6: the reference queues the pull in the push accumulators;
        # the port writes the position immediately, so a stun does not stop it.
        battle = Battle()
        knight = _spawn(battle, 1, "Knight", 10000, CENTRE[1])
        knight.stun_until_ms = 10 ** 9
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        self.assertEqual(knight.entity.x, 9784)
        self.assertEqual(knight.movement_queries.speed_budget(), 0)

    def test_a_charging_unit_is_pulled_by_its_base_speed(self):
        # Prince's row has JumpHeight 4000 and ChargeRange 300. The pull uses
        # the configured speed 60 (216), not the charge speed, and the port
        # would still pull it in DASHING where BuffPush refuses.
        battle = Battle()
        prince = _spawn(battle, 1, "Prince", 10000, CENTRE[1])
        prince.movement.charge_progress = 10000       # CHARGE_COMPLETE
        self.assertEqual(prince.speed_config.speed, 60)
        self.assertEqual(prince.movement_config.jump_height, 4000)
        _cast(battle, 0, "Tornado", *CENTRE)
        battle.step()
        self.assertEqual(prince.entity.x, 9784)
        self.assertEqual(prince.movement_queries.speed_budget(), 60)


if __name__ == "__main__":
    unittest.main()
