"""Real-game multi-unit formations and level scaling vs the engine.

Two areas the card audits (test_card_audit_s1..s6) and the real-game suites
(test_real_content / _engagements / _game_mechanics) did not cover:

1. Formations of every multi-body card: shape, spacing, lane split, the 1 s deploy
   and the per-body deploy stagger, the side / lane mirroring, and the card's
   display spelling. Body COUNTS are already pinned (test_real_engagements
   CardMechanicsTest, the s1..s6 audits) and are not repeated here.
2. Level scaling at levels 9, 10, 12, 13, 14 (and 15/16 where not yet pinned):
   crown towers by king level, and the bodies of ~25 cards of every rarity.

The REAL GAME is the benchmark. Sources, with confidence:

  WP   the card's Fandom wiki page, fetched through the MediaWiki API on
       2026-12-01 (formation sentence, History section balance entries)
  CA   RoyaleAPI cr-api-data d5461b0a (2023-10-18), the game's own summon
       columns (summon_number / summon_radius / summon_deploy_delay) and its
       per-level hit point / damage arrays, as kept in
       src/crsim/data/real_game/real_game_stats.json (crapi_rows)
  KT   wiki "King's Tower" and "Tower Princess" level tables (hand-written
       tables, levels 1-16)

Everything is measured in a running Battle: the card is played with play_card,
the battle is stepped, and the bodies' first positions, the tick each body
finishes deploying (wait + deploy countdown both spent), hit points, damage and
the crown towers' shots are read off the live units. Where the engine disagrees
the test is an expected failure whose docstring starts with
``real-game mismatch: <what>, real X vs engine Y``.

Coordinates: 1000 units per tile, arena x 0-18000, lanes split at x = 9000.
Side 0 plays from the bottom and its "forward" is +y. play_card snaps a troop to
its tile centre, so (9500, 8500) is the tile right of the centre line.

No engine or data file is changed by this file. Full table:
docs/REAL_FORMATIONS_LEVELS.md.
"""

import math
import os
import sys
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle

LANE_X = 9000          # x < 9000 is the left lane
CENTRE = (9500, 8500)  # the tile right of the centre line, side 0's half
ONE_OFF = (10500, 8500)  # one tile further from the centre
TOWERS = ("king", "princess")


# --------------------------------------------------------------------------- harness

def _battle(card, levels=(11, 11), king_levels=(11, 11)):
    deck = (card,) + ("Knight",) * 7 if card != "Knight" else ("Knight",) * 8
    return Battle(decks=(deck, deck), levels=levels, king_levels=king_levels)


class Body:
    __slots__ = ("row", "x", "y", "dx", "dy", "ready_ms", "unit")


def deploy(card, x=CENTRE[0], y=CENTRE[1], side=0, ticks=50, levels=(11, 11)):
    """Plays ``card`` in a running battle; returns (bodies, battle).

    Each body carries its first position, its offset from the placed point and
    the time (ms after the play) at which it has finished deploying.
    """
    battle = _battle(card, levels)
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    t0 = battle.time_ms
    if not battle.play_card(side, card, x, y):
        return [], battle
    px, py = battle.plays[-1][3], battle.plays[-1][4]
    bodies = {}
    for _ in range(ticks):
        battle.step()
        for unit in battle.units:
            if unit.side != side or unit.kind in TOWERS:
                continue
            body = bodies.get(unit.id)
            if body is None:
                body = Body()
                body.row, body.unit = unit.row, unit
                body.x, body.y = unit.entity.x, unit.entity.y
                body.dx, body.dy = body.x - px, body.y - py
                body.ready_ms = None
                bodies[unit.id] = body
            if (body.ready_ms is None and getattr(unit, "wait_countdown", 0) <= 0
                    and unit.deploy_countdown <= 0):
                body.ready_ms = battle.time_ms - t0
    return [bodies[k] for k in sorted(bodies)], battle


def lanes(bodies):
    """(left, right) body counts by the side of the centre line they appear on."""
    left = sum(1 for b in bodies if b.x < LANE_X)
    return left, len(bodies) - left


def radii(bodies):
    cx = sum(b.dx for b in bodies) / len(bodies)
    cy = sum(b.dy for b in bodies) / len(bodies)
    return [math.hypot(b.dx - cx, b.dy - cy) for b in bodies]


def readiness(bodies):
    return sorted(b.ready_ms for b in bodies)


# The cards' spawn keys (the engine's own spelling of each card).
TRIANGLES = ("ThreeMusketeers", "SkeletonWarriors", "SpearGoblins", "Skeletons",
             "Minions", "MiniSparkys")
PAIRS = ("Archers", "AngryBarbarians", "Wallbreakers", "SkeletonDragons")
STARS = ("Barbarians", "Bats")
HEXAGONS = ("MinionHorde", "GoblinGang")
FORMATIONS = TRIANGLES + PAIRS + STARS + HEXAGONS + ("Goblins", "Rascals", "RoyalRecruits",
                                                    "RoyalHogs")


# =========================================================================== formations

class FormationShapeTest(unittest.TestCase):
    """WP: each card page's "Their deployment is in a ... formation" sentence."""

    def test_triangle_cards_deploy_a_triangle(self):
        # WP: Three Musketeers, Guards, Spear Goblins, Skeletons, Zappies "triangle
        # formation"; Minions "deployed in a triangular formation".
        for card in TRIANGLES:
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(len(bodies), 3)
                r = radii(bodies)
                self.assertLess(max(r) - min(r), 5, r)           # equilateral
                self.assertGreaterEqual(min(r), 400)             # not stacked
                ys = sorted(b.dy for b in bodies)
                self.assertEqual(ys[0], ys[1])                   # two side by side

    def test_goblins_deploy_a_square(self):
        # WP Goblins: "Their deployment is in a square formation."
        bodies, _ = deploy("Goblins")
        self.assertEqual(len(bodies), 4)
        self.assertEqual(len({b.dx for b in bodies}), 2)
        self.assertEqual(len({b.dy for b in bodies}), 2)
        self.assertEqual(sorted({abs(b.dx) for b in bodies}), sorted({abs(b.dy) for b in bodies}))

    def test_barbarians_and_bats_deploy_a_five_point_star(self):
        # WP Barbarians / Bats: "Their deployment is in a star formation."
        for card in STARS:
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(len(bodies), 5)
                r = radii(bodies)
                self.assertLess(max(r) - min(r), 5, r)

    def test_minion_horde_and_goblin_gang_deploy_a_hexagon(self):
        # WP Minion Horde / Goblin Gang: "in a hexagon formation".
        for card in HEXAGONS:
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(len(bodies), 6)
                r = radii(bodies)
                self.assertLess(max(r) - min(r), 5, r)
                self.assertGreaterEqual(min(r), 1000)

    def test_pair_cards_deploy_side_by_side(self):
        # WP Archers "deployed in a horizontal line"; Elite Barbarians, Wall
        # Breakers, Skeleton Dragons "in a horizontal formation".
        for card in PAIRS:
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(len(bodies), 2)
                self.assertEqual(bodies[0].dy, bodies[1].dy)
                self.assertNotEqual(bodies[0].dx, bodies[1].dx)

    def test_skeleton_dragons_stand_three_tiles_apart(self):
        # WP: 6/6/2023 "increased the distance between the Skeleton Dragons upon
        # deployment"; CA (2023-10, after that change) summon_radius 1500 each side.
        bodies, _ = deploy("SkeletonDragons")
        self.assertEqual(abs(bodies[0].dx - bodies[1].dx), 3000)

    def test_rascal_boy_leads_the_two_girls(self):
        # WP Rascals quote: "The boy takes the lead, while the girls pelt enemies
        # from behind." Checked for both sides (each side's forward).
        for side, (x, y), sign in ((0, CENTRE, 1), (1, (9500, 23500), -1)):
            with self.subTest(side=side):
                bodies, _ = deploy("Rascals", x, y, side=side)
                boy = [b for b in bodies if b.row == "RascalBoy"]
                girls = [b for b in bodies if b.row == "RascalGirl"]
                self.assertEqual((len(boy), len(girls)), (1, 2))
                self.assertTrue(all(sign * boy[0].dy > sign * g.dy for g in girls))

    def test_skeleton_army_scatters_around_the_point(self):
        # WP: "It spawns 15 Skeletons in a scatter formation."
        bodies, _ = deploy("SkeletonArmy")
        self.assertEqual(len(bodies), 15)
        r = [math.hypot(b.dx, b.dy) for b in bodies]
        self.assertLess(max(r), 3500)                 # a compact swarm
        self.assertGreater(max(r) - min(r), 1000)     # not a single ring

    def test_both_skeletons_spellings_place_one_ring(self):
        # The curated deck's "Skeleton" (card_data.SPAWN, was 700) and the shipped
        # "Skeletons" card place the same triangle (unified 2026-12-01 on 500).
        a, _ = deploy("Skeleton")
        b, _ = deploy("Skeletons")
        self.assertEqual(sorted((x.dx, x.dy) for x in a), sorted((x.dx, x.dy) for x in b))

    @unittest.expectedFailure
    def test_skeletons_spawn_radius_is_530(self):
        """real-game mismatch: Skeletons summon radius, real 530 (Version History
        2026-10-05, the newest dated source; CA's 700 is the 2023 value) vs engine 500,
        the 16.635.8 table the recordings were made with (moving it to 530 broke 29
        tick-exact recording tests, real_ladder tick 367 is bit-identical at 500).
        Stays until the recordings are re-made at 530. Circumradius real 612 vs 577."""
        bodies, _ = deploy("Skeletons")
        self.assertGreaterEqual(min(radii(bodies)), 610)


class FormationMirrorTest(unittest.TestCase):
    """WP (every formation card's History): the 2025 Quarter 1 Update (31/3/2025)
    "made it so that [the card]'s spawn formation would be correctly mirrored
    depending on which side of the Arena they were placed"."""

    def test_left_and_right_lane_formations_are_mirror_images(self):
        for card in FORMATIONS:
            with self.subTest(card=card):
                # The Royal Recruits' 14-tile line placed at x 4500 / 13500 has
                # an end body held in by the arena's 250 creation inset, where the
                # left play's snapped point (4499) shows as a 1-unit offset that is
                # not the formation's. Mirrored one tile either side of the centre
                # line instead, the whole line stays inside the arena.
                lx = 7500 if card == "RoyalRecruits" else 4500
                left, _ = deploy(card, lx, 8500)
                right, _ = deploy(card, 18000 - lx, 8500)
                self.assertEqual(sorted((b.row, b.dx, b.dy) for b in left),
                                 sorted((b.row, -b.dx, b.dy) for b in right))

    def test_the_top_side_formation_is_the_bottom_one_flipped(self):
        for card in FORMATIONS:
            with self.subTest(card=card):
                bottom, _ = deploy(card, 4500, 8500, side=0)
                top, _ = deploy(card, 4500, 23500, side=1)
                self.assertEqual(sorted((b.row, b.dx, b.dy) for b in bottom),
                                 sorted((b.row, b.dx, -b.dy) for b in top))


class LaneSplitTest(unittest.TestCase):
    """Cards whose formation is wide enough to put bodies in both lanes."""

    def test_three_musketeers_placed_in_the_middle_split_two_and_one(self):
        # WP Three Musketeers: "The player should almost always deploy the Three
        # Musketeers in the middle of the Arena, making them split up".
        bodies, battle = deploy("ThreeMusketeers", ticks=100)   # 5 s: walking
        self.assertEqual(sorted(lanes(bodies)), [1, 2])
        walked = sorted(1 if b.unit.entity.x < LANE_X else 0 for b in bodies)
        self.assertEqual(walked, [0, 0, 1])

    def test_royal_recruits_are_a_horizontal_line(self):
        """real-game mismatch: Royal Recruits formation, real a horizontal line "spanning
        the Arena" (WP: "Their deployment is in a horizontal formation spanning the
        Arena"; card text "Deploys a line of recruits") vs engine a hexagon of radius
        1.1 tiles (dy spread 2236, x extent 1936). Cause: the port drops the card's
        SummonWidth (crforge Formation.java:144-145 lays a width card on a line)."""
        bodies, _ = deploy("RoyalRecruits")
        self.assertEqual(len(bodies), 6)
        self.assertLessEqual(max(b.dy for b in bodies) - min(b.dy for b in bodies), 1000)
        self.assertGreaterEqual(max(b.dx for b in bodies) - min(b.dx for b in bodies), 5000)

    def test_royal_recruits_placed_in_the_middle_split_three_and_three(self):
        """real-game mismatch: Royal Recruits centred split, real 3 + 3 (WP: "the usual
        even formation", good "against troops coming from both lanes") vs engine 2 left
        + 4 right (a hexagon on the tile right of the centre line)."""
        bodies, _ = deploy("RoyalRecruits", *CENTRE)
        self.assertEqual(lanes(bodies), (3, 3))

    def test_royal_recruits_one_tile_off_centre_split_four_and_two(self):
        """real-game mismatch: Royal Recruits off-centre split, real 2 + 4 (WP: "shifting
        the central tile of their deployment pattern ... can cause 4 Royal Recruits to
        go in one lane and 2 in the other"; 3/9/2018 "allowing ... 2-4 or 4-2") vs engine
        0 + 6 one tile right of the centre tile."""
        bodies, _ = deploy("RoyalRecruits", *ONE_OFF)
        self.assertEqual(lanes(bodies), (2, 4))

    def test_royal_hogs_are_a_horizontal_line(self):
        """real-game mismatch: Royal Hogs formation, real four hogs side by side on a
        straight horizontal line (WP: "Their deployment is in a horizontal formation";
        "their spawn formation was changed to be on a straight horizontal line") vs
        engine all four stacked on one x (summon radius 1, no SummonWidth line)."""
        bodies, _ = deploy("RoyalHogs")
        self.assertEqual(len(bodies), 4)
        self.assertEqual(len({b.dx for b in bodies}), 4)
        self.assertLessEqual(max(b.dy for b in bodies) - min(b.dy for b in bodies), 1000)

    def test_royal_hogs_placed_in_the_middle_split_two_and_two(self):
        """real-game mismatch: Royal Hogs centred split, real 2 + 2 (WP: the hogs can be
        split, "rather than placing them all in one lane") vs engine 0 + 4."""
        bodies, _ = deploy("RoyalHogs", *CENTRE)
        self.assertEqual(lanes(bodies), (2, 2))

    def test_royal_hogs_one_tile_off_centre_split_three_and_one(self):
        """real-game mismatch: Royal Hogs off-centre split, real 1 + 3 (WP: "Placing the
        Royal Hogs one tile off the center, allows them to split with 3 Royal Hogs in
        one lane and 1 in the other lane") vs engine 0 + 4."""
        bodies, _ = deploy("RoyalHogs", *ONE_OFF)
        self.assertEqual(lanes(bodies), (1, 3))


class DeployTimingTest(unittest.TestCase):
    """WP: every card's attribute table "Deploy Time 1 sec"; History entries for the
    per-body stagger (most: 2/6/2020 "decreased the deploy stagger ... to 0.1
    seconds"). CA summon_deploy_delay agrees (100, Goblins 200)."""

    STAGGER_100 = ("Archers", "Minions", "Bats", "Barbarians", "GoblinGang", "MinionHorde",
                   "SpearGoblins", "SkeletonWarriors", "AngryBarbarians", "Wallbreakers",
                   "RoyalRecruits", "ThreeMusketeers", "MiniSparkys", "SkeletonDragons",
                   "RoyalHogs")

    def test_the_first_body_is_ready_after_1_s(self):
        for card in FORMATIONS + ("SkeletonArmy",):
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(readiness(bodies)[0], 1000)

    def test_each_further_body_lands_0_1_s_after_the_previous(self):
        # WP: Archers/Elite Barbarians/Guards/Spear Goblins/Wall Breakers/Royal
        # Recruits 2/6/2020 new 0.1 s; Minions, Minion Horde, Bats, Barbarians,
        # Goblin Gang, Zappies 0.15 -> 0.1 s (2/6/2020); Three Musketeers 0.1 s
        # (1/12/2025); Skeleton Dragons "staggered deploy time"; Royal Hogs CA 100.
        for card in self.STAGGER_100:
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(readiness(bodies),
                                 [1000 + 100 * i for i in range(len(bodies))])

    def test_goblins_land_0_2_s_apart(self):
        # WP Goblins: 6/6/2023 "increased the deploy stagger for each Goblin to 0.2
        # seconds (from 0.1 seconds)".
        bodies, _ = deploy("Goblins")
        self.assertEqual(readiness(bodies), [1000, 1200, 1400, 1600])

    def test_skeletons_and_skeleton_army_land_together(self):
        # CA summon_deploy_delay null for both; no stagger in either History.
        for card in ("Skeletons", "SkeletonArmy"):
            with self.subTest(card=card):
                bodies, _ = deploy(card)
                self.assertEqual(set(readiness(bodies)), {1000})

    def test_rascals_land_0_1_s_apart(self):
        """real-game mismatch: Rascals deploy stagger, real 0.1 s per body (WP: 4/3/2019
        new 0.15 s stagger, 2/6/2020 "decreased the deploy stagger for each Rascal to
        0.1 seconds") vs engine 0 (SPAWN_ALL['Rascals'] delay 0: all three at 1.0 s)."""
        bodies, _ = deploy("Rascals")
        self.assertEqual(readiness(bodies), [1000, 1100, 1200])


def _display_count_test(display, expected):
    def test(self):
        bodies, _ = deploy(display)
        self.assertEqual(Counter(b.row for b in bodies), expected)
    return test


# display spelling -> (bodies the real card deploys, what the engine deploys today)
DISPLAY_NAMES = {
    # The other ten display spellings deploy the formation since 2026-12-01 (the
    # generator's display-spelling index on SPAWN_ALL): pinned in
    # test_display_names_that_already_deploy_the_formation below.
    "Royal Recruits": (Counter({"Recruit": 6}),
                       "nothing (alias -> SkeletonWarriors_SpookyChess, play refused)"),
}


class DisplayNameTest(unittest.TestCase):
    """A card played by its display spelling (the wiki / in-game name, which the
    engine's ALIASES accept) must deploy the whole formation. The engine resolves the
    alias to the BODY row and then reads the body row's spawn entry (count 1, or the
    Skeletons card's 3). Known no-space aliases (Guards, WallBreakers, EliteBarbarians)
    are pinned in test_real_engagements; these display spellings are new."""

    def test_display_names_that_already_deploy_the_formation(self):
        for display, expected in (("Bats", {"Bat": 5}), ("Minions", {"Minion": 3}),
                                  ("Archers", {"Archer": 2}), ("Barbarians", {"Barbarian": 5}),
                                  ("Goblins", {"Goblin": 4}), ("Skeletons", {"Skeleton": 3}),
                                  ("Rascals", {"RascalBoy": 1, "RascalGirl": 2}),
                                  # Since 2026-12-01 (display-spelling formation index):
                                  ("Goblin Gang", {"Goblin": 3, "SpearGoblin": 3}),
                                  ("Minion Horde", {"Minion": 6}),
                                  ("Skeleton Army", {"Skeleton": 15}),
                                  ("Spear Goblins", {"SpearGoblin": 3}),
                                  ("Royal Hogs", {"RoyalHog": 4}),
                                  ("Skeleton Dragons", {"SkeletonDragon": 2}),
                                  ("Zappies", {"MiniZapMachine": 3}),
                                  ("Elite Barbarians", {"AngryBarbarian": 2}),
                                  ("Wall Breakers", {"Wallbreaker": 2}),
                                  ("Three Musketeers", {"ThreeMusketeer_Rework": 3})):
            with self.subTest(card=display):
                bodies, _ = deploy(display)
                self.assertEqual(Counter(b.row for b in bodies), Counter(expected))


    def test_every_spelling_of_a_multi_body_card_plays_the_whole_card(self):
        # Every shipped multi-body card, by its client key (gamedata name), its
        # English display name and its vision card key (card_aliases.card_key),
        # deploys the same bodies. Fixed 2026-12-01: play_card read the BODY row's
        # spawn entry for an alias, and "Royal Recruits" was refused.
        import json
        from crsim.card_aliases import card_key
        from crsim.card_data_all import SPAWN_ALL
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), "crsim", "data", "legacy", "gamedata.json")
        with open(path, encoding="utf-8") as fh:
            english = {c["name"]: c.get("englishName") for c in
                       json.load(fh)["items"]["spells"] if c.get("name")}
        for name, spawn in SPAWN_ALL.items():
            if spawn["count"] < 2 or not english.get(name) or "_" in name:
                continue
            whole, _ = deploy(name)
            if not whole:
                continue
            want = Counter(b.row for b in whole)
            for spelling in (english[name], card_key(english[name])):
                with self.subTest(card=name, spelling=spelling):
                    bodies, _ = deploy(spelling)
                    self.assertEqual(Counter(b.row for b in bodies), want)


for _display, (_expected, _engine) in DISPLAY_NAMES.items():
    _test = _display_count_test(_display, _expected)
    _test.__doc__ = ("'%s' (display spelling) body count, real %s; engine was %s "
                     "before 2026-12-01" % (_display, dict(_expected), _engine))
    setattr(DisplayNameTest, "test_display_%s" % _display.lower().replace(" ", "_"), _test)


# =========================================================================== levels

def _tower_shot(battle, slot):
    """The first shot side 0's ``slot`` tower lands on a frozen enemy Golem."""
    if slot == "king":
        for unit in battle.units:
            if unit.side == 0 and unit.kind == "princess":
                unit.hp.hit_points = 0          # a lost princess wakes the king
        at = (9000, 8000)
    else:
        at = (3500, 12500)
    battle._spawn(1, "Golem", at[0], at[1], wait_ms=200000)
    golem = [u for u in battle.units if u.side == 1 and u.kind not in TOWERS][-1]
    last = golem.hp.hit_points
    for _ in range(200):
        battle.step()
        if golem.hp.hit_points < last:
            return last - golem.hp.hit_points
    return None


def _tower(battle, kind):
    return [u for u in battle.units if u.side == 0 and u.kind == kind][0]


# KT: hand-written wiki tables (levels 11, 15 and 16 are already pinned elsewhere).
PRINCESS_TOWER = {9: (2534, 90), 10: (2786, 99), 12: (3346, 119), 13: (3668, 131),
                  14: (4032, 144)}
KING_TOWER = {9: (4008, 90), 10: (4392, 99), 12: (5304, 119), 13: (5832, 131),
              14: (6408, 144), 16: (7704, 173)}


class CrownTowerLevelTest(unittest.TestCase):

    def test_princess_tower_hit_points_and_shot_by_king_level(self):
        for level, (hp, damage) in PRINCESS_TOWER.items():
            with self.subTest(level=level):
                battle = _battle("Knight", (level, level), (level, level))
                self.assertEqual(_tower(battle, "princess").hp.maximum, hp)
                self.assertEqual(_tower_shot(battle, "left"), damage)

    def test_king_tower_hit_points_by_king_level(self):
        for level, (hp, _) in KING_TOWER.items():
            if level == 16:
                continue
            with self.subTest(level=level):
                battle = _battle("Knight", (level, level), (level, level))
                self.assertEqual(_tower(battle, "king").hp.maximum, hp)

    def test_king_tower_shot_by_king_level(self):
        for level, (_, damage) in KING_TOWER.items():
            with self.subTest(level=level):
                battle = _battle("Knight", (level, level), (level, level))
                self.assertEqual(_tower_shot(battle, "king"), damage)

    def test_king_tower_level_16_hit_points(self):
        """7728 in every recorded game with an untouched level-16 King's Tower
        (docs/AI.md); the wiki's hand-written 7704 is wrong."""
        battle = _battle("Knight", (16, 16), (16, 16))
        self.assertEqual(_tower(battle, "king").hp.maximum, 7728)


FIRST_LEVEL = {"Common": 1, "Rare": 3, "Epic": 6, "Legendary": 9, "Champion": 11}


def _crapi(row):
    import json
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "data", "real_game", "real_game_stats.json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data["crapi_rows"]["cards_stats_characters"][row]


def _real(row, field, level):
    c = _crapi(row)
    values = c.get(field + "_per_level") or []
    index = level - FIRST_LEVEL[c["rarity"]]
    return values[index] if 0 <= index < len(values) else None


def _body(card, row, level):
    bodies, _ = deploy(card, levels=(level, level), ticks=2)
    return [b.unit for b in bodies if b.row == row][0]


# (card, body row, fields): cards whose CA level-11 value equals the 2026 wiki
# level-11 value (no balance change since 2023), so CA's per-level arrays are a
# real-game reference for the other levels.
EXACT = (("Knight", "Knight", ("hitpoints", "damage")),
         ("Skeletons", "Skeleton", ("hitpoints", "damage")),
         ("Archers", "Archer", ("hitpoints",)),
         ("Minions", "Minion", ("hitpoints",)),
         ("Goblins", "Goblin", ("hitpoints",)))
REBASED = (("Prince", "Prince", ("hitpoints",)),
           ("Pekka", "Pekka", ("hitpoints",)),
           ("BabyDragon", "BabyDragon", ("hitpoints",)),
           ("MegaKnight", "MegaKnight", ("hitpoints", "damage")),
           ("Miner", "Miner", ("hitpoints",)),
           ("Princess", "Princess", ("hitpoints",)),
           ("IceWizard", "IceWizard", ("hitpoints",)),
           ("ArcherQueen", "ArcherQueen", ("hitpoints",)),
           ("MightyMiner", "MightyMiner", ("hitpoints",)))
LEVELS = (9, 13, 14, 15, 16)


def _engine_value(unit, field):
    return unit.hp.maximum if field == "hitpoints" else unit.damage


class CardLevelTest(unittest.TestCase):
    """Body hit points / damage at levels 9 and 13-16 measured on the deployed body."""

    def test_common_and_rare_bodies_match_the_game_tables_exactly(self):
        for card, row, fields in EXACT:
            for level in LEVELS:
                unit = _body(card, row, level)
                for field in fields:
                    with self.subTest(card=card, level=level, field=field):
                        self.assertEqual(_engine_value(unit, field), _real(row, field, level))

    def test_epic_legendary_and_champion_bodies_within_one_percent(self):
        # Source disagreement, not counted as a mismatch: CA's arrays scale each row
        # from its rarity's first level (Prince L16 1200 x 256% = 3072), the shipped
        # 16.635 client rows are re-based to Level 1 Common (Prince 750, L16 750 x
        # 409% = 3067). Level 11 is identical; the other levels differ by rounding
        # only (<= 0.7 %). The engine follows the client rows. Pinned within 1 %.
        for card, row, fields in REBASED:
            for level in LEVELS:
                if level < FIRST_LEVEL[_crapi(row)["rarity"]]:
                    continue
                unit = _body(card, row, level)
                for field in fields:
                    real = _real(row, field, level)
                    with self.subTest(card=card, level=level, field=field):
                        self.assertLessEqual(abs(_engine_value(unit, field) - real),
                                             max(1, real // 100))

    def test_a_measured_knight_hit_follows_the_level(self):
        # The stored damage is the damage dealt: a Knight's first hit on a frozen
        # Golem at levels 9, 14 and 16 (CA 167 / 267 / 323). The fight is on the
        # river centre, out of every crown tower's range.
        for level, damage in ((9, 167), (14, 267), (16, 323)):
            with self.subTest(level=level):
                battle = _battle("Knight", (level, level))
                battle._spawn(1, "Golem", 9000, 16000, wait_ms=200000)
                golem = [u for u in battle.units if u.side == 1 and u.kind not in TOWERS][-1]
                battle._spawn(0, "Knight", 9000, 14500)
                last, hit = golem.hp.hit_points, None
                for _ in range(120):
                    battle.step()
                    if golem.hp.hit_points < last:
                        hit = last - golem.hp.hit_points
                        break
                self.assertEqual(hit, damage)

    def test_hog_and_musketeer_follow_the_shipped_common_rows(self):
        # Recorded real games, level 16: 507 a Hog hit on a tower (docs/AI.md).
        for level, hog, musketeer in ((11, (1697, 317), 721), (16, (2711, 507), 1153)):
            unit = _body("HogRider", "HogRider", level)
            self.assertEqual((unit.hp.maximum, unit.damage), hog)
            self.assertEqual(_body("Musketeer", "Musketeer", level).hp.maximum, musketeer)

    def test_a_rare_card_never_plays_below_level_3(self):
        # Real game: Rare cards exist at levels 3-16; a level-1 side fields a level-3
        # Musketeer (341).
        self.assertEqual(_body("Musketeer", "Musketeer", 1).hp.maximum, 341)

    # Fixed 2026-12-01: play_card floors the level (scaling.card_level_floor).
    def test_a_card_never_plays_below_its_raritys_first_level(self):
        """A side level below the rarity's first level: the
        card stands on its first level (Epic 6, Legendary 9, Champion 11; wiki Cards,
        docs/REAL_GAME_STATS.md). Was: the engine kept scaling down along the Common curve
        because these rows are labelled Common in the shipped tables: Archer Queen at
        side level 9 real 1000 vs engine 828 HP; Princess at 5 real 216 vs engine 148;
        P.E.K.K.A at 3 real 2350 vs engine 1777; Mega Knight at 8 real 3300 vs engine
        3010. Contradicts REAL_GAME_STATS.md's "no stat effect" for the rarity labels
        (true only at levels >= the rarity's first level)."""
        for card, level, hp in (("ArcherQueen", 9, 1000), ("Princess", 5, 216),
                                ("Pekka", 3, 2350), ("MegaKnight", 8, 3300)):
            with self.subTest(card=card, level=level):
                # The floor: exactly the body at the rarity's first level...
                first = FIRST_LEVEL[_crapi(card)["rarity"]]
                engine = _body(card, card, level).hp.maximum
                self.assertEqual(engine, _body(card, card, first).hp.maximum)
                # ...which is the real value within the CA-vs-client re-basing
                # rounding pinned in test_epic_legendary_and_champion_bodies_within_
                # one_percent (Mega Knight L9: client rows 3307, CA 3300).
                self.assertLessEqual(abs(engine - hp), max(1, hp // 100))


if __name__ == "__main__":
    unittest.main()
