# Pins the crforge formation rules that play_card now implements, measured by
# playing each card at tile (9500, 10500) (side 0, level 11) and by the edge
# tiles below.  Every play point is a tile centre: play_card places through
# deploy_mask, which snaps a troop to its tile centre (re-aimed 2026-12-01 from
# (9000, 10000) and the edge points (1000, 10000), (17000, 10000), (9000, 500),
# (6000, 31500); the pinned bodies moved +500 with the point, and the right edge
# now clamps two Bats to the 17750 inset instead of one). Reference: crforge core/src/main/java/org/crforge/core/battle/
# deploy/Formation.java and CardPlacement.java @ 1f4243c4aec474199ba83edc329b651686c350c6.
#
# Formation.java:90-94 widens a ring by 577 / (sine1024(90/primaryCount) *
# 1000 / 1024); :71-77 centres the first of seven and rings the other six;
# :81-88 adds the first row's spawn_angle_shift; :95-98 spirals eight or more.
# CardPlacement.java:213-214 holds every child 250 units inside the arena.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, HEIGHT, WIDTH
from crsim.card_data_all import CARDS as ALL_CARDS
from crsim.card_data_all import SPAWN_ALL
from crsim.fixedmath import div, isqrt, sine1024

TILE_X, TILE_Y = 9500, 10500
ARENA_WIDTH = WIDTH * 500
ARENA_HEIGHT = HEIGHT * 500
CREATION_INSET = 250


def play(card, x=TILE_X, y=TILE_Y, side=0):
    """Play a card and return its pending (body, x, y) before the play tick."""
    decks = ((card,) * 8, ("Knight",) * 8) if side == 0 else (("Knight",) * 8, (card,) * 8)
    battle = Battle(decks=decks, levels=(11, 11))
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    if not battle.play_card(side, card, x, y):
        return None
    return [(p[2], p[3], p[4]) for p in battle.pending_spawns]


def ring_radius(base, slots):
    """Formation.java:90-94, with Java's truncating divisions in order."""
    if slots < 3:
        return base
    denominator = div(sine1024(div(90, slots)) * 1000, 1024)
    return div(base * 577, denominator)


def radial(body, x=TILE_X, y=TILE_Y):
    return isqrt((body[1] - x) ** 2 + (body[2] - y) ** 2)


class WideningTest(unittest.TestCase):
    def test_the_ring_radius_follows_the_primary_count_sine_for_two_to_eight(self):
        # N is a single group's count, so primaryCount is N.
        cases = {
            "Archer": (2, 500),
            "Skeletons": (3, 500),
            "Goblins": (4, 700),
            "Barbarians": (5, 700),
            "MinionHorde": (6, 600),
            "RoyalRecruits_Chess": (8, 100),
        }
        for card, (count, base) in cases.items():
            with self.subTest(card=card):
                self.assertEqual(SPAWN_ALL[card]["count"], count)
                want = ring_radius(base, count)
                # RoyalRecruits_Chess ships SummonWidth 17000 and is laid on a
                # line (Formation.java:144-151); the eight-slot spiral is checked
                # on its row without the width.
                original = SPAWN_ALL[card]
                SPAWN_ALL[card] = {k: v for k, v in original.items() if k != "width"}
                try:
                    spawns = play(card)
                finally:
                    SPAWN_ALL[card] = original
                self.assertIsNotNone(spawns)
                reached = max(radial(body) for body in spawns)
                # Components truncate toward zero, losing at most a unit; a
                # spiral's step 6 still reaches the full widened radius.
                self.assertLessEqual(reached, want)
                self.assertGreaterEqual(reached, want - 2)

    def test_seven_slots_centre_the_first_and_ring_the_other_six(self):
        # No shipped card has seven bodies, so borrow Goblins for one play.
        original = SPAWN_ALL["Goblins"]
        SPAWN_ALL["Goblins"] = {"count": 7, "radius": 700, "delay": 0,
                                "children": [("Goblin", 7, 0)]}
        try:
            spawns = play("Goblins")
        finally:
            SPAWN_ALL["Goblins"] = original
        self.assertEqual(spawns, [
            ("Goblin", 9500, 10500),
            ("Goblin", 9500, 8559),
            ("Goblin", 7819, 9530),
            ("Goblin", 7819, 11470),
            ("Goblin", 9500, 12441),
            ("Goblin", 11181, 11470),
            ("Goblin", 11181, 9530),
        ])
        want = ring_radius(700, 7)
        self.assertEqual(want, 1941)
        # Index 0 is the point; the six after it sit on the ring, starting on
        # the +length axis because the seven-slot branch adds no turn.
        self.assertEqual(spawns[0][1:], (TILE_X, TILE_Y))
        self.assertEqual(spawns[1], ("Goblin", TILE_X, TILE_Y - want))
        for body in spawns[1:]:
            self.assertGreaterEqual(radial(body), want - 2)
            self.assertLessEqual(radial(body), want)


class AngleShiftTest(unittest.TestCase):
    def test_bats_first_body_is_turned_by_the_published_45_degrees(self):
        self.assertEqual(ALL_CARDS["Bat"]["spawn_angle_shift"], 45)
        ring = ring_radius(750, 5)
        self.assertEqual(ring, 1405)
        spawns = play("Bats")
        # Count-five turn 180 + row shift 45 = 225 degrees; the lane-2 mirror
        # flips the width, so the first body is (-993, +993) from the tile.
        turn = div(sine1024(45) * ring, 1024)
        self.assertEqual(turn, 993)
        self.assertEqual(spawns[0],
                         ("Bat", TILE_X - turn, TILE_Y + turn))
        # Without the published shift the same body would lie on the length
        # axis at +ring.
        self.assertNotEqual(spawns[0][2], TILE_Y + ring)


class CreationInsetTest(unittest.TestCase):
    def check(self, x, y, side, expected):
        spawns = play("Bats", x, y, side=side)
        self.assertIsNotNone(spawns)
        self.assertEqual(spawns, expected)
        for _, px, py in spawns:
            self.assertGreaterEqual(px, CREATION_INSET)
            self.assertLessEqual(px, ARENA_WIDTH - CREATION_INSET)
            self.assertGreaterEqual(py, CREATION_INSET)
            self.assertLessEqual(py, ARENA_HEIGHT - CREATION_INSET)
        return spawns

    def test_every_child_is_held_250_units_inside_all_four_arena_edges(self):
        # Bats fly, so the deploy-column clamp does not hide the creation inset.
        ring = ring_radius(750, 5)
        left = self.check(1500, 10500, 0, [
            ("Bat", 2493, 11493), ("Bat", 2751, 9862), ("Bat", 1281, 9113),
            ("Bat", 250, 10281), ("Bat", 862, 11751)])
        self.assertLess(1500 - ring, CREATION_INSET)
        self.assertEqual(min(body[1] for body in left), CREATION_INSET)

        right = self.check(17500, 10500, 0, [
            ("Bat", 16507, 11493), ("Bat", 16249, 9862), ("Bat", 17719, 9113),
            ("Bat", 17750, 10281), ("Bat", 17750, 11751)])
        self.assertGreater(17500 + ring, ARENA_WIDTH - CREATION_INSET)
        self.assertEqual(max(body[1] for body in right), ARENA_WIDTH - CREATION_INSET)

        top = self.check(9500, 500, 0, [
            ("Bat", 8507, 1493), ("Bat", 8249, 250), ("Bat", 9719, 250),
            ("Bat", 10887, 281), ("Bat", 10138, 1751)])
        self.assertLess(500 - ring, CREATION_INSET)
        self.assertEqual(min(body[2] for body in top), CREATION_INSET)

        bottom = self.check(6500, 31500, 1, [
            ("Bat", 7493, 30507), ("Bat", 7751, 31750), ("Bat", 6281, 31750),
            ("Bat", 5113, 31719), ("Bat", 5862, 30249)])
        self.assertGreater(31500 + ring, ARENA_HEIGHT - CREATION_INSET)
        self.assertEqual(max(body[2] for body in bottom), ARENA_HEIGHT - CREATION_INSET)


class TwoGroupTest(unittest.TestCase):
    def test_rascals_uses_its_one_boy_as_the_primary_ring(self):
        self.assertEqual(SPAWN_ALL["Rascals"]["children"],
                         [("RascalBoy", 1, 0), ("RascalGirl", 2, 0)])
        # primaryCount is 1: sine1024(90) is 1024, so the denominator is
        # 1024*1000//1024 = 1000 and the radius is 3000 * 577 // 1000 = 1731.
        self.assertEqual(div(sine1024(90) * 1000, 1024), 1000)
        self.assertEqual(div(3000 * 577, 1000), 1731)
        spawns = play("Rascals")
        self.assertEqual(spawns, [
            ("RascalBoy", 9500, 12231),
            ("RascalGirl", 10723, 9277),
            ("RascalGirl", 8277, 9277),
        ])
        # slots = 2 * max(1, 2) = 4; the lone primary stands on the length axis.
        self.assertEqual(spawns[0][2] - TILE_Y, 1731)


if __name__ == "__main__":
    unittest.main()
