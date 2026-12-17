# What the engine does with an air body: its height, the path it takes, the
# bodies it does and does not meet, and how air is filtered by attacks and areas.
#
# Every number below is measured from the shipped card rows at Battle level 11
# (50 ms ticks, 1000 arena units/tile, 500-unit routing cells) on 2026-11-30.
# The flight rules are compared with crforge at
#   1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
# in:
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:998,
#     2101  createView sets the target view's z from the row's FlyingHeight.
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:672
#     the movement config is built withFlight(flyingHeight, flyDirectPaths).
#   core/src/main/java/org/crforge/core/pathfinding/move/RoutePreparation.java:121-124
#     a unit not on the ground (queries.ground() == 0) gets a one-node route
#     to the destination cell and never searches: it crosses water and ignores
#     building footprints.
#   core/src/main/java/org/crforge/core/pathfinding/move/WaypointSelector.java:68-75
#     only FlyingHeight > 0 AND FlyDirectPaths aims at the reference's point.
#   core/src/main/java/org/crforge/core/pathfinding/move/AvoidanceHandler.java:121
#     and PushPass.java:106-123  the contact passes skip a pair when one live
#     height is above 0 and the other is at 0.
#   core/src/main/java/org/crforge/core/pathfinding/GridMovementQueries.java:357-365
#     the direct-path waypoint is attackRange() from the reference, on the
#     line from the reference to the owner.
#   core/src/main/java/org/crforge/core/pathfinding/target/ReferenceValidator.java
#     the air gate: a target that is air needs attacksAir, and a ground target
#     needs attacksGround when the attacker is air-only.
#   core/src/main/java/org/crforge/core/pathfinding/combat/AreaDamage.java:250-255
#     an area filters air/ground with its own hitsAir/hitsGround, after the
#     owner's validator has already refused the other layer.
#   core/src/main/java/org/crforge/core/pathfinding/move/BuffPush.java:117
#     a flying or hovering pull victim is not clamped off water.
#
# Measured flight table (row height, movement height, layer, live z, view z,
# FlyDirectPaths):
#
#   card          row    cfg    air   z      view   direct
#   -----------   ----   ----   ----  ----   ----   ------
#   LavaHound     4000   4000   yes   4000   4000   no
#   Minion        1500   1500   yes   1500   1500   no
#   Balloon       3000   3000   yes   3000   3000   no
#   BabyDragon    3500   3500   yes   3500   3500   no
#   Phoenix       3000   3000   yes   3000   3000   no
#   Knight           0      0   no       0      0   no
#   SkeletonBalloon 3100  3100   yes   3100   3100   yes  (the only direct row)
#
# So height and the direct-path column now agree with crforge.  The two former
# disagreements (direct-path waypoint, Tornado water clamp for flyers) were
# moved to crforge at 6ef2af5 and are pinned as agreements here and in
# test_air_fixes:
#   * the only direct-path flyer (SkeletonBalloon) heads attackRange() short of
#     the reference (GridMovementQueries.java:357-365);
#   * a Tornado pull lets a flying/hovering victim cross water
#     (BuffPush.java:117, BuffPushTest.java:62-69).
#
# Water and buildings: a flyer's route is one node (RoutePreparation.java:121),
# so it crosses the river directly; a Knight routes around to a bridge.  With
# live z set, a flyer also skips a ground building in the avoidance pass, while
# a Knight detours around it.

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS  # noqa: E402
from crsim.targeting import AttackRange  # noqa: E402

FREEZE_MS = 200000
TICKS = 220

# card: (row height, movement height, air, live z, view z, direct paths)
FLIGHT_TABLE = {
    "LavaHound": (4000, 4000, True, 4000, 4000, False),
    "Minion": (1500, 1500, True, 1500, 1500, False),
    "Balloon": (3000, 3000, True, 3000, 3000, False),
    "BabyDragon": (3500, 3500, True, 3500, 3500, False),
    "Phoenix": (3000, 3000, True, 3000, 3000, False),
    "Knight": (0, 0, False, 0, 0, False),
}

# First hit against a frozen LavaHound: (tick, damage), total damage over TICKS,
# and the references the attacker ever named.
# Re-pinned 2026-12-01: since 3abdf64 the King seeds the selection but is no
# candidate (crforge WorldEntity.registerCandidates, WorldEntity.java:642-660),
# so "KingTower" no longer appears among the named references.  Was
# Knight ("KingTower", "PrincessTower") and Cannon ("KingTower",).
ATTACK_TABLE = {
    "Knight": (None, 0, ("PrincessTower",)),
    "Cannon": (None, 0, ("PrincessTower",)),
    # Musketeer load 300 ms (shipped table; the curated 2023 row had 200).
    "Musketeer": ((34, 217), 2170, ("LavaHound",)),
    "Minion": ((30, 107), 856, ("LavaHound",)),
    "BabyDragon": ((27, 168), 1176, ("LavaHound",)),
    "Phoenix": ((31, 217), 2170, ("LavaHound",)),
}

# target_only_buildings flyers against a frozen troop and a static building
# (BombTower_chess has 0 lifetime, so its HP moves only on a hit).
TARGET_ONLY_BUILDINGS = {
    "LavaHound": {
        # Was ("KingTower", "PrincessTower"): King no candidate since 3abdf64.
        "troop": (None, 0, ("PrincessTower",)),
        "building": ((41, 71), 426, ("BombTower_chess",)),
    },
    "Balloon": {
        "troop": (None, 0, ("PrincessTower",)),
        "building": ((29, 640), 1200, ("BombTower_chess", "PrincessTower")),
    },
}

# spell: (hits_air, hits_ground, Knight damage, LavaHound damage, Balloon damage)
# Poison/Tornado tick; the rest land once.  Damage is capped by a victim's HP.
# Re-pinned 2026-12 (real game > crforge): Poison, Tornado, Earthquake and Log
# read the shipped AEO/BUFF/PROJECTILE rows (were 1160 / 270 / 297 / 614).
SPELL_MASK_TABLE = {
    "Fireball": (True, True, 688, 688, 688),
    "Arrows": (True, True, 366, 366, 366),
    "Zap": (True, True, 192, 192, 192),
    "Poison": (True, True, 736, 736, 736),
    "Tornado": (True, True, 84, 84, 84),
    "Earthquake": (False, True, 243, 0, 0),
    "Log": (False, True, 268, 0, 0),
}

# A princess tower's acquisition boundary, in game units below its centre.  The
# princess row range is 7500, the tower config radius 900, and the range test
# adds the victim's radius: 9150 for a 750-radius LavaHound, 8900 for a
# 500-radius unit.  The tower's first shot on the 8800 case is at tick 29 for
# 109 damage.
TOWER_BOUNDARY = {
    "LavaHound": (9150, 9151),
    "Knight": (8900, 8901),
    "Balloon": (8900, 8901),
    "Minion": (8900, 8901),
    "BabyDragon": (8900, 8901),
    "Phoenix": (8900, 8901),
}

# Walk across the river to the default target: (first non-empty route, water
# ticks in 200, maximum |x - 1750|).  A flyer's route is one node and it crosses
# the river; the Knight's 19-node route never enters water.
WATER_TABLE = {
    "Minion": (1, 22, 850),
    "LavaHound": (1, 44, 0),
    "Balloon": (1, 34, 1306),
    "BabyDragon": (1, 22, 422),
    "Phoenix": (1, 34, 870),
    "Knight": (19, 0, 1481),
}

# A Tesla at (9000, 7500) in the way of a run from (9000, 6000) to a frozen
# Knight at (9000, 11000): (route size, maximum |x - 9000|) without and with
# the building.  A flyer's one-node route and height layer ignore it; the Knight
# detours.  Minion re-pinned 164 -> 389 (2026-12-01): the flyer's free-flight
# deviation moved with the flight/direct-path wave at 52aaee9; the invariant
# (identical with and without the building) still holds.
# Minion re-pinned 389 -> 164 (2026-12-01): main at 6ac82fc
# already measured 164 (this test was red there) and the merged engine
# measures 164 with and without the Tesla; the invariant still holds.
BUILDING_TABLE = {
    "Minion": ((1, 164), (1, 164)),
    "Knight": ((6, 219), (6, 1141)),
}

# Tornado from (1500, 8500) on a frozen victim at (1500, 13500) after 21 ticks:
# (final x, final y, damage, victim speed).  Pull distance is speed * 3.6 per
# tick, so Balloon/Knight/Phoenix at speed 60 land identically; the layer does
# not matter.
# Damage re-pinned 2026-12 (real game > crforge): the shipped Tornado buff
# replaced the 2023 row, so the 21-tick loss (Tornado plus the princess
# tower's shots) is 193 (was 379; the 230-HP Minion now survives).
# Re-aimed 2026-12-01 from cast (1750, 8000) / victim (1750, 13000): play_card
# places through deploy_mask, which lands a spell on its tile centre
# ((1500, 8500)), so the victim keeps the same 5000 pull distance and every
# final y is the old one + 500. From 13500 the princess tower's shot no longer
# reaches the slow LavaHound in the 21 ticks, so it loses the Tornado alone.
TORNADO_TABLE = {
    "LavaHound": (1500, 10098, 84, 45),
    "Balloon": (1500, 8964, 193, 60),
    "Knight": (1500, 8964, 193, 60),
    "BabyDragon": (1500, 8500, 193, 90),
    "Phoenix": (1500, 8964, 193, 60),
    "Minion": (1500, 8500, 193, 90),
}

# Tornado from (1500, 12500) on a frozen victim at (1500, 17500), with the
# river (rows 30-33, y 15000-17000) in the way (re-aimed 2026-12-01 from
# (1750, 12000) / (1750, 17500), deploy mask: the spell lands on its tile
# centre; the Minion now reaches that centre, 12500).  Re-pinned 2026-12-01 to the
# crforge behaviour (BuffPush.java:117, BuffPushTest.java:62-69), which the
# engine adopted at 6ef2af5 (also pinned in test_air_fixes): an air victim is
# not water-clamped and crosses; only the ground Knight stops short of the
# water.  Was Minion 17176 / LavaHound 17014 (every victim clamped).
TORNADO_WATER_STOP = {
    "Minion": 12500,
    "LavaHound": 14098,
    "Knight": 17068,
}


def _spawn(battle, side, card, x, y, wait_ms=0):
    before = len(battle.units)
    battle._spawn(side, card, x, y, wait_ms=wait_ms)
    for unit in battle.units[before:]:
        if unit.card == card:
            return unit
    raise AssertionError("_spawn(%r) created no unit" % (card,))


def _arm(battle, card):
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)


def _duel(attacker, victim, ax, ay, vx, vy, ticks=TICKS):
    battle = Battle()
    victim_unit = _spawn(battle, 1, victim, vx, vy, wait_ms=FREEZE_MS)
    before = victim_unit.hp.hit_points
    attacker_unit = _spawn(battle, 0, attacker, ax, ay)
    references = set()
    hits = []
    last = before
    for tick in range(ticks):
        battle.step()
        if attacker_unit.target.reference is not None:
            references.add(attacker_unit.target.reference.entity.name)
        now = victim_unit.hp.hit_points if victim_unit.hp is not None else 0
        if now < last:
            hits.append((tick, last - now))
            last = now
    final = victim_unit.hp.hit_points if victim_unit.hp is not None else 0
    return (hits[0] if hits else None), before - final, tuple(sorted(references))


def _first_route(unit, ticks=200):
    """(first non-empty route, water ticks, max |x - 1750|, final position)."""
    from crsim.tilemap import standard_1v1
    tile_map = standard_1v1()
    route = None
    water_ticks = 0
    max_deviation = 0
    for _ in range(ticks):
        battle = unit.battle
        battle.step()
        max_deviation = max(max_deviation, abs(unit.entity.x - 1750))
        col = unit.entity.x // 500
        row = unit.entity.y // 500
        if 0 <= col < tile_map.width and 0 <= row < tile_map.height:
            if tile_map.is_water(col, row):
                water_ticks += 1
        if route is None:
            nodes = unit.movement.route.to_array()
            if nodes:
                route = nodes
    return route, water_ticks, max_deviation, (unit.entity.x, unit.entity.y)


def _cast(card, victims, x, y, ticks=200):
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, card)
    units = {name: _spawn(battle, 1, name, vx, vy, wait_ms=FREEZE_MS)
             for name, (vx, vy) in victims.items()}
    before = {name: unit.hp.hit_points for name, unit in units.items()}
    battle.play_card(0, card, x, y)
    projectile = None
    for _ in range(ticks):
        battle.step()
        if projectile is None and battle.projectiles:
            projectile = battle.projectiles[-1]
    damage = {name: before[name] - (unit.hp.hit_points if unit.hp is not None else 0)
              for name, unit in units.items()}
    mask = (projectile.name, projectile.hits_air, projectile.hits_ground) \
        if projectile is not None else None
    return damage, mask


def _princess_left(battle):
    return next(unit for unit in battle.units
                if unit.side == 1 and unit.kind == "princess" and unit.slot == "left")


def _tower_acquires(card, distance):
    battle = Battle()
    tower = _princess_left(battle)
    _spawn(battle, 0, card, tower.entity.x, tower.entity.y - distance, wait_ms=FREEZE_MS)
    battle.step()
    reference = tower.target.reference
    return reference is not None and reference.entity.name == card


def _building_run(card, with_building):
    battle = Battle()
    _spawn(battle, 1, "Knight", 9000, 11000, wait_ms=FREEZE_MS)
    if with_building:
        _spawn(battle, 0, "Tesla", 9000, 7500, wait_ms=FREEZE_MS)
    unit = _spawn(battle, 0, card, 9000, 6000)
    route = None
    max_deviation = 0
    for _ in range(120):
        battle.step()
        max_deviation = max(max_deviation, abs(unit.entity.x - 9000))
        if route is None:
            nodes = unit.movement.route.to_array()
            if nodes:
                route = nodes
    return len(route or []), max_deviation


def _tornado(card, sx, sy, cx, cy, ticks=21):
    battle = Battle(decks=(("Tornado",) * 8, ("Tornado",) * 8))
    _arm(battle, "Tornado")
    victim = _spawn(battle, 1, card, sx, sy, wait_ms=FREEZE_MS)
    before = victim.hp.hit_points if victim.hp is not None else 0
    battle.play_card(0, "Tornado", cx, cy)
    for _ in range(ticks):
        battle.step()
    after = victim.hp.hit_points if victim.hp is not None else 0
    return (victim.entity.x, victim.entity.y, before - after, victim.speed_config.speed)


class FlightHeightTest(unittest.TestCase):
    def test_each_air_row_carries_its_height_on_every_layer_field(self):
        battle = Battle()
        for card, expected in FLIGHT_TABLE.items():
            unit = _spawn(battle, 0, card, 9000, 16000)
            row = CARDS[card]
            measured = (row["flying_height"], unit.movement_config.flying_height,
                        unit.entity.air, unit.entity.z, unit.entity.z_total, unit.view.z())
            self.assertEqual(measured[:5] + (unit.movement_config.fly_direct_paths,),
                             (expected[0], expected[1], expected[2], expected[3],
                              expected[4], expected[5]), card)
            self.assertEqual(unit.entity.z_total, expected[3], card)
            self.assertEqual(unit.view.z(), expected[4], card)
        print("\nFLIGHT: %s" % FLIGHT_TABLE)

    def test_only_the_skeleton_balloon_is_a_direct_path_row(self):
        self.assertTrue(CARDS["SkeletonBalloon"].get("fly_direct_paths"))
        direct_rows = [name for name, row in CARDS.items() if row.get("fly_direct_paths")]
        self.assertEqual(direct_rows, ["SkeletonBalloon"])
        battle = Battle()
        balloon = _spawn(battle, 0, "SkeletonBalloon", 9000, 16000)
        self.assertEqual(balloon.movement_config.flying_height, 3100)
        self.assertTrue(balloon.movement_config.fly_direct_paths)
        for card in FLIGHT_TABLE:
            unit = _spawn(battle, 0, card, 9000, 16000 + len(battle.units))
            self.assertFalse(unit.movement_config.fly_direct_paths, card)


class MovementLayerTest(unittest.TestCase):
    def test_flyers_cross_the_river_while_the_ground_routes_to_a_bridge(self):
        measured = {}
        for card in WATER_TABLE:
            battle = Battle()
            unit = _spawn(battle, 0, card, 1750, 14000)
            battle_route, water_ticks, deviation, end = _first_route(unit)
            self.assertEqual((len(battle_route), water_ticks, deviation),
                             WATER_TABLE[card], card)
            measured[card] = (len(battle_route), water_ticks, deviation, end)
        self.assertGreater(WATER_TABLE["Minion"][1], 0)
        self.assertEqual(WATER_TABLE["Knight"][1], 0)
        self.assertEqual(WATER_TABLE["Knight"][0], 19)
        for card in ("Minion", "LavaHound", "Balloon", "BabyDragon", "Phoenix"):
            self.assertEqual(measured[card][0], 1, card)
            self.assertGreater(measured[card][1], 0, card)
        print("\nWATER (route size, water ticks, max deviation, end): %s" % measured)

    def test_a_ground_building_blocks_the_knight_but_not_a_flyer(self):
        measured = {}
        for card, (no_building, building) in BUILDING_TABLE.items():
            measured[card] = (_building_run(card, False), _building_run(card, True))
        self.assertEqual(measured, BUILDING_TABLE)
        self.assertEqual(measured["Minion"][0], measured["Minion"][1])
        self.assertGreater(measured["Knight"][1][1] - measured["Knight"][0][1], 500)
        print("\nBUILDING (route size, max deviation) without/with: %s" % measured)


class AttackLayerTest(unittest.TestCase):
    def test_a_ground_melee_cannot_acquire_or_damage_a_flyer(self):
        measured = {card: _duel(card, "LavaHound", 9000, 16000, 9000, 17500)
                    for card in ("Knight", "Cannon")}
        self.assertEqual(measured["Knight"], ATTACK_TABLE["Knight"])
        self.assertEqual(measured["Cannon"], ATTACK_TABLE["Cannon"])
        print("\nGROUND VS AIR: %s" % measured)

    def test_attacks_air_rows_reach_the_flyer(self):
        measured = {}
        for card in ("Musketeer", "Minion", "BabyDragon", "Phoenix"):
            measured[card] = _duel(card, "LavaHound", 9000, 16000, 9000, 17500)
        expected = {card: ATTACK_TABLE[card]
                    for card in ("Musketeer", "Minion", "BabyDragon", "Phoenix")}
        self.assertEqual(measured, expected)
        print("\nAIR ATTACKERS: %s" % measured)

    def test_target_only_buildings_flyers_ignore_troops(self):
        measured = {}
        for card, columns in TARGET_ONLY_BUILDINGS.items():
            measured[card] = {
                "troop": _duel(card, "Knight", 9000, 16000, 9000, 17500),
                "building": _duel(card, "BombTower_chess", 9000, 16000, 9000, 17500),
            }
        self.assertEqual(measured, TARGET_ONLY_BUILDINGS)
        self.assertEqual(measured["LavaHound"]["troop"][1], 0)
        self.assertEqual(measured["Balloon"]["troop"][1], 0)
        self.assertGreater(measured["LavaHound"]["building"][1], 0)
        self.assertEqual(measured["Balloon"]["building"][1], 1200)
        print("\nTARGET ONLY BUILDINGS: %s" % measured)


class SplashMaskTest(unittest.TestCase):
    def test_spell_rows_filter_air_and_ground(self):
        measured = {}
        for card, expected in SPELL_MASK_TABLE.items():
            damage, mask = _cast(card, {"Knight": (9000, 17000),
                                        "LavaHound": (9000, 18000),
                                        "Balloon": (9000, 18500)}, 9000, 17500)
            hits_air, hits_ground, knight, hound, balloon = expected
            self.assertEqual((damage["Knight"], damage["LavaHound"], damage["Balloon"]),
                             (knight, hound, balloon), card)
            if card in ("Fireball", "Arrows", "Log"):
                row = PROJECTILES[SPELLS[card]["projectile"]]
                actual = (row["aoe_to_air"], row["aoe_to_ground"])
            else:
                row = SPELLS[card]
                actual = (bool(row.get("hits_air", True)),
                          bool(row.get("hits_ground", True)))
            self.assertEqual(actual, (hits_air, hits_ground), card)
            if mask is not None:
                self.assertEqual((mask[1], mask[2]), (hits_air, hits_ground), card)
            measured[card] = (hits_air, hits_ground,
                              damage["Knight"], damage["LavaHound"], damage["Balloon"])
        self.assertEqual(measured, SPELL_MASK_TABLE)
        print("\nSPELL MASKS: %s" % measured)

    def test_a_ground_only_units_splash_spares_air_and_an_air_splash_does_not(self):
        measured = {}
        for attacker in ("Valkyrie", "Wizard"):
            battle = Battle()
            knight = _spawn(battle, 1, "Knight", 9000, 18000, wait_ms=FREEZE_MS)
            hound = _spawn(battle, 1, "LavaHound", 9000, 18800, wait_ms=FREEZE_MS)
            knight_before, hound_before = knight.hp.hit_points, hound.hp.hit_points
            unit = _spawn(battle, 0, attacker, 9000, 16000)
            references = set()
            for _ in range(160):
                battle.step()
                if unit.target.reference is not None:
                    references.add(unit.target.reference.entity.name)
            measured[attacker] = (
                knight_before - knight.hp.hit_points,
                hound_before - hound.hp.hit_points,
                tuple(sorted(references)),
                unit.config.area_damage_radius,
                unit.config.attacks_air,
            )
        self.assertEqual(measured["Valkyrie"], (1330, 0, ("Knight",), 2000, False))
        self.assertEqual(measured["Wizard"], (1520, 1520, ("Knight",), 0, True))
        print("\nUNIT SPLASH: %s" % measured)


class TowerRangeTest(unittest.TestCase):
    def test_the_tower_range_test_is_two_dimensional_and_adds_the_victim_radius(self):
        row = CARDS["PrincessTower"]
        self.assertEqual(row["range"], 7500)
        battle = Battle()
        tower = _princess_left(battle)
        self.assertEqual(tower.config.range, 7500)
        self.assertEqual(tower.config.collision_radius, 900)
        self.assertTrue(tower.config.attacks_air)

        measured = {card: (_tower_acquires(card, inside), _tower_acquires(card, outside))
                    for card, (inside, outside) in TOWER_BOUNDARY.items()}
        self.assertEqual(measured, {card: (True, False) for card in TOWER_BOUNDARY})

        battle = Battle()
        tower = _princess_left(battle)
        hound = _spawn(battle, 0, "LavaHound", tower.entity.x,
                       tower.entity.y - 8800, wait_ms=FREEZE_MS)
        before = hound.hp.hit_points
        first = None
        for tick in range(80):
            battle.step()
            if first is None and hound.hp.hit_points < before:
                first = (tick, before - hound.hp.hit_points)
        self.assertEqual(first, (29, 109))
        print("\nTOWER: boundary=%s, first shot=%s" % (TOWER_BOUNDARY, first))


class LogCorridorTest(unittest.TestCase):
    def test_the_logs_rolling_corridor_spares_a_flyer_and_a_flipped_mask_hits_it(self):
        battle = Battle(decks=(("Log",) * 8, ("Log",) * 8))
        _arm(battle, "Log")
        knight = _spawn(battle, 1, "Knight", 9000, 14000, wait_ms=FREEZE_MS)
        hound = _spawn(battle, 1, "LavaHound", 9000, 14500, wait_ms=FREEZE_MS)
        knight_before, hound_before = knight.hp.hit_points, hound.hp.hit_points
        self.assertTrue(battle.play_card(0, "Log", 9000, 10000))
        battle.step()
        projectile = battle.projectiles[-1]
        self.assertEqual((projectile.name, projectile.hits_air, projectile.hits_ground),
                         ("LogProjectileRolling", False, True))
        for _ in range(250):
            battle.step()
            if not battle.projectiles:
                break
        # 268: the shipped Common Log row (was the 2023 614; real game > crforge).
        self.assertEqual(knight_before - knight.hp.hit_points, 268)
        self.assertEqual(hound_before - hound.hp.hit_points, 0)

        battle = Battle(decks=(("Log",) * 8, ("Log",) * 8))
        _arm(battle, "Log")
        knight = _spawn(battle, 1, "Knight", 9000, 14000, wait_ms=FREEZE_MS)
        hound = _spawn(battle, 1, "LavaHound", 9000, 14500, wait_ms=FREEZE_MS)
        knight_before, hound_before = knight.hp.hit_points, hound.hp.hit_points
        self.assertTrue(battle.play_card(0, "Log", 9000, 10000))
        battle.step()
        battle.projectiles[-1].hits_air = True
        for _ in range(250):
            battle.step()
            if not battle.projectiles:
                break
        self.assertEqual(knight_before - knight.hp.hit_points, 268)
        self.assertEqual(hound_before - hound.hp.hit_points, 268)
        print("\nLOG: air spared (0) until hits_air flips -> 268")


class TornadoPullTest(unittest.TestCase):
    def test_the_pull_is_the_victims_speed_not_its_layer(self):
        measured = {card: _tornado(card, 1500, 13500, 1500, 8500)
                    for card in TORNADO_TABLE}
        self.assertEqual(measured, TORNADO_TABLE)
        self.assertEqual(measured["Balloon"], measured["Knight"])
        self.assertEqual(measured["Phoenix"], measured["Knight"])
        # The slow LavaHound (speed 45) is pulled less far than the speed-60
        # Knight, so it ends with the larger y.
        self.assertGreater(measured["LavaHound"][1], measured["Knight"][1])
        print("\nTORNADO PULL: %s" % measured)

    def test_the_pull_refuses_a_water_step_only_for_ground_victims(self):
        measured = {card: _tornado(card, 1500, 17500, 1500, 12500)[1]
                    for card in TORNADO_WATER_STOP}
        self.assertEqual(measured, TORNADO_WATER_STOP)
        # The ground Knight stops on the first land cell short of the river.
        self.assertLess(measured["Knight"], 17500)
        self.assertGreaterEqual(measured["Knight"], 17000)
        # Flyers cross the river (y 15000-17000).
        for card in ("Minion", "LavaHound"):
            self.assertLess(measured[card], 15000, card)
        print("\nTORNADO WATER STOP (air crosses, ground stops): %s" % measured)


class DirectPathWaypointTest(unittest.TestCase):
    # Was a pinned port-vs-crforge disagreement (port aimed at (9000, 18000)).
    # Since 6ef2af5 the engine matches crforge's specialWaypoint (also pinned
    # in test_air_fixes), so this now asserts the agreement.
    def test_the_only_direct_path_flyer_aims_attack_range_short_of_the_reference(self):
        battle = Battle()
        target = _spawn(battle, 1, "Tesla", 9000, 18000, wait_ms=FREEZE_MS)
        balloon = _spawn(battle, 0, "SkeletonBalloon", 9000, 16000)
        for _ in range(25):
            battle.step()
        self.assertIsNotNone(balloon.target.reference)
        self.assertEqual(balloon.target.reference.entity.name, "Tesla")
        attack_range = AttackRange.attack_range(balloon.target)
        self.assertEqual(attack_range, 850)
        # crforge GridMovementQueries.specialWaypoint: reference + normalize(
        # owner - reference) * attackRange.  Owner (9000, 16450) and reference
        # (9000, 18000) give (9000, 18000 - 850) = (9000, 17150).
        expected = [9000, int(18000 - attack_range)]
        self.assertEqual(expected, [9000, 17150])
        self.assertEqual(balloon.movement_queries.special_waypoint(), expected)
        self.assertEqual(target.entity.x, 9000)
        print("\nDIRECT WAYPOINT: port=%s crforge=%s"
              % (balloon.movement_queries.special_waypoint(), expected))

if __name__ == "__main__":
    unittest.main()
