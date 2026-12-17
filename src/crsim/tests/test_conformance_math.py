"""Conformance: crforge pathfinding/math tests (FixedMathTest, TrigTablesTest) ported 1:1.

Every test cites the Java test it mirrors under
crforge core/src/test/java/org/crforge/core/pathfinding/math/ @ 1f4243c4.
Integer helpers are engine internals with no public real-game source, so each is
"real-game: unverified" unless stated otherwise.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import fixedmath as FM

INT_MAX = 2**31 - 1
INT_MIN = -(2**31)


class FixedMathDivisionTest(unittest.TestCase):
    # FixedMathTest.java:27 truncatesTowardZero
    # real-game: unverified (engine-internal integer arithmetic)
    def test_truncates_toward_zero(self):
        for a, b, e in [(7, 2, 3), (-7, 2, -3), (7, -2, -3), (-7, -2, 3), (0, 5, 0), (1, 2, 0), (-1, 2, 0)]:
            self.assertEqual(FM.div(a, b), e)
            self.assertEqual(FM.div_or_zero(a, b), e)

    # FixedMathTest.java:33 divThrowsOnAZeroDivisor
    # real-game: unverified (engine-internal)
    def test_div_throws_on_a_zero_divisor(self):
        with self.assertRaises(ZeroDivisionError):
            FM.div(5, 0)

    # FixedMathTest.java:38 divOrZeroAnswersZeroOnAZeroDivisor
    # real-game: unverified (engine-internal)
    def test_div_or_zero_answers_zero_on_a_zero_divisor(self):
        self.assertEqual(FM.div_or_zero(5, 0), 0)
        self.assertEqual(FM.div_or_zero(-5, 0), 0)
        self.assertEqual(FM.div_or_zero(0, 0), 0)

    # FixedMathTest.java:46 remainderTakesTheSignOfTheDividend
    # real-game: unverified (engine-internal)
    def test_remainder_takes_the_sign_of_the_dividend(self):
        for a, b, e in [(7, 2, 1), (-7, 2, -1), (7, -2, 1), (-7, -2, -1)]:
            self.assertEqual(FM.mod(a, b), e)

    # FixedMathTest.java:51 shiftingIsNotDividing
    # real-game: unverified (engine-internal)
    def test_shifting_is_not_dividing(self):
        self.assertEqual(-7 >> 1, -4)
        self.assertEqual(FM.div(-7, 2), -3)


class FixedMathWrapTest(unittest.TestCase):
    # FixedMathTest.java:63 keepsValuesThatAlreadyFit
    # real-game: unverified (engine-internal)
    def test_keeps_values_that_already_fit(self):
        for v in (0, 123456, -123456, INT_MAX, INT_MIN):
            self.assertEqual(FM.i32(v), v)

    # FixedMathTest.java:72 discardsTheBitsAboveBit31
    # real-game: unverified (engine-internal)
    def test_discards_the_bits_above_bit31(self):
        self.assertEqual(FM.i32((1 << 32) - 1), -1)
        self.assertEqual(FM.i32(1 << 31), INT_MIN)
        self.assertEqual(FM.i32(1 << 32), 0)
        self.assertEqual(FM.i32(INT_MAX + 1), INT_MIN)


class FixedMathIsqrtTest(unittest.TestCase):
    # FixedMathTest.java:97 isTheFloorOfTheExactRoot
    # real-game: unverified (engine-internal)
    def test_is_the_floor_of_the_exact_root(self):
        for n, e in [(0, 0), (1, 1), (2, 1), (3, 1), (4, 2), (999999, 999), (1000000, 1000),
                     (2147395599, 46339), (2147395600, 46340), (2147483647, 46340)]:
            self.assertEqual(FM.isqrt(n), e, n)

    # FixedMathTest.java:102 isExactAcrossEveryPerfectSquareAndItsNeighbours
    # real-game: unverified (engine-internal)
    def test_is_exact_across_every_perfect_square_and_its_neighbours(self):
        for root in range(1, 46341):
            sq = root * root
            self.assertEqual(FM.isqrt(sq), root)
            self.assertEqual(FM.isqrt(sq - 1), root - 1)
            if root < 46340:
                self.assertEqual(FM.isqrt(sq + 1), root)

    # FixedMathTest.java:114 rejectsNegativeInput
    # real-game: unverified (engine-internal)
    def test_rejects_negative_input(self):
        with self.assertRaises(ValueError):
            FM.isqrt(-1)

    # FixedMathTest.java:134 isTheFloorOfTheExactRootOverSixtyFourBits
    # real-game: unverified (engine-internal)
    def test_is_the_floor_of_the_exact_root_over_sixty_four_bits(self):
        for n, e in [(0, 0), (1, 1), (2, 1), (3, 1), (4, 2), (2147483647, 46340), (2147483648, 46340),
                     (4294967295, 65535), (4294967296, 65536),
                     (9223372030926249000, 3037000498), (9223372030926249001, 3037000499),
                     (9223372036854775807, 3037000499)]:
            self.assertEqual(FM.isqrt(n), e, n)

    # FixedMathTest.java:139 isExactAroundSixtyFourBitPerfectSquares
    # real-game: unverified (engine-internal)
    def test_is_exact_around_sixty_four_bit_perfect_squares(self):
        for root in range(46341, 3037000500, 9973):
            sq = root * root
            self.assertEqual(FM.isqrt(sq), root)
            self.assertEqual(FM.isqrt(sq - 1), root - 1)
            self.assertEqual(FM.isqrt(sq + 1), root)


class FixedMathGuardedTest(unittest.TestCase):
    # FixedMathTest.java:165 saturatesInsteadOfOverflowing
    # real-game: unverified (engine-internal)
    def test_saturates_instead_of_overflowing(self):
        for dx, dy, e in [(0, 0, 0), (3, 4, 25), (-3, -4, 25), (46340, 0, 2147395600), (46341, 0, INT_MAX),
                          (0, -46341, INT_MAX), (46340, 46340, INT_MAX), (30000, 40000, INT_MAX)]:
            self.assertEqual(FM.guarded_sum_of_squares(dx, dy), e, (dx, dy))

    # FixedMathTest.java:186 squaredDistanceSaturatesAtTheSameBoundary
    # real-game: unverified (engine-internal)
    def test_squared_distance_saturates_at_the_same_boundary(self):
        self.assertEqual(FM.squared_distance(0, 0, 46341, 0), INT_MAX)
        self.assertEqual(FM.squared_distance(0, 0, 3, 4), 25)
        self.assertEqual(FM.squared_distance(3500, 10000, 3731, 22854), 165278677)

    # FixedMathTest.java:201 distanceIsTheRootOfTheGuardedSum
    # real-game: unverified (engine-internal)
    def test_distance_is_the_root_of_the_guarded_sum(self):
        for dx, dy, e in [(0, 0, 0), (3, 4, 5), (300, 400, 500), (-300, -400, 500),
                          (46341, 0, 65535), (46340, 46340, 65535)]:
            self.assertEqual(FM.guarded_distance(dx, dy), e)


class FixedMathNormalizeTest(unittest.TestCase):
    # FixedMathTest.java:211 scalesTheVectorAndReturnsItsOriginalLength
    # real-game: unverified (engine-internal)
    def test_scales_the_vector_and_returns_its_original_length(self):
        v = [300, 400]
        self.assertEqual(FM.normalize(v, 256), 500)
        self.assertEqual(v, [153, 204])

    # FixedMathTest.java:218 keepsTheSignOfEachComponent
    # real-game: unverified (engine-internal)
    def test_keeps_the_sign_of_each_component(self):
        v = [-300, 400]
        self.assertEqual(FM.normalize(v, 256), 500)
        self.assertEqual(v, [-153, 204])

    # FixedMathTest.java:225 leavesAZeroVectorUntouched
    # real-game: unverified (engine-internal)
    def test_leaves_a_zero_vector_untouched(self):
        v = [0, 0]
        self.assertEqual(FM.normalize(v, 256), 0)
        self.assertEqual(v, [0, 0])

    # FixedMathTest.java:232 scalesUpAsWellAsDown
    # real-game: unverified (engine-internal)
    def test_scales_up_as_well_as_down(self):
        v = [1, 0]
        self.assertEqual(FM.normalize(v, 256), 1)
        self.assertEqual(v, [256, 0])
        v = [300, 400]
        self.assertEqual(FM.normalize(v, 1000), 500)
        self.assertEqual(v, [600, 800])

    # FixedMathTest.java:243 rejectsAVectorThatIsNotTwoElements
    # real-game: unverified (engine-internal)
    def test_rejects_a_vector_that_is_not_two_elements(self):
        with self.assertRaises(ValueError):
            FM.normalize([1, 2, 3], 256)


class FixedMathApproxDistanceTest(unittest.TestCase):
    # FixedMathTest.java:263 overestimatesDiagonalsSlightly
    # real-game: unverified (engine-internal)
    def test_overestimates_diagonals_slightly(self):
        for dx, dy, e in [(0, 0, 0), (3, 4, 5), (1000, 0, 1000), (0, 1000, 1000), (600, 800, 1048),
                          (-600, -800, 1048), (7, 7, 9)]:
            self.assertEqual(FM.approx_distance(dx, dy), e)


def _expected_heading(x, y):
    """FixedMathTest.java:335 expectedHeading, restated independently."""
    def atan(n, d):
        return FM._ATAN[FM.div(n << 7, d)]
    if (x | y) == 0:
        return 0
    ax, ay = abs(x), abs(y)
    if x >= 1 and y >= 0:
        return atan(y, x) if y < x else 90 - atan(x, y)
    if x <= 0 and y >= 1:
        return atan(ax, y) + 90 if ax < y else 180 - atan(y, ax)
    if x < 0 and y <= 0:
        if ay < ax:
            return atan(ay, ax) + 180
        return 0 if y == 0 else 270 - atan(ax, ay)
    if ax < ay:
        return atan(ax, ay) + 270
    if x == 0:
        return 0
    return (360 - atan(ay, ax)) % 360


class FixedMathTrigonometryTest(unittest.TestCase):
    # FixedMathTest.java:285 sineIsScaledToAQuarterTurnOf1024
    # real-game: unverified (engine-internal)
    def test_sine_is_scaled_to_a_quarter_turn_of_1024(self):
        for d, e in [(0, 0), (30, 512), (45, 724), (90, 1024), (135, 724), (180, 0), (225, -724),
                     (270, -1024), (360, 0), (450, 1024)]:
            self.assertEqual(FM.sine1024(d), e, d)

    # FixedMathTest.java:290 sineReducesNegativeAnglesIntoAFullTurn
    # real-game: unverified (engine-internal)
    def test_sine_reduces_negative_angles_into_a_full_turn(self):
        self.assertEqual(FM.sine1024(-90), -1024)
        self.assertEqual(FM.sine1024(-30), FM.sine1024(330))

    # FixedMathTest.java:312 headingIsMeasuredCounterClockwiseFromTheXAxis
    # real-game: unverified (engine-internal)
    def test_heading_is_measured_counter_clockwise_from_the_x_axis(self):
        for x, y, e in [(0, 0, 0), (100, 0, 0), (0, 100, 90), (-100, 0, 180), (0, -100, 270),
                        (100, 100, 45), (-100, 100, 135), (-100, -100, 225), (100, -100, 315),
                        (81, 243, 72), (243, 81, 18), (-181, 181, 135), (65, -1, 0)]:
            self.assertEqual(FM.angle_of_vector(x, y), e, (x, y))

    # FixedMathTest.java:318 everyHeadingStaysWithinOneTurn
    # real-game: unverified (engine-internal)
    def test_every_heading_stays_within_one_turn(self):
        for x in range(-300, 301):
            for y in range(-300, 301):
                h = FM.angle_of_vector(x, y)
                self.assertEqual(h, _expected_heading(x, y), (x, y))
                self.assertTrue(0 <= h <= 359)


def _java_round(v):
    return math.floor(v + 0.5)


class TrigTablesTest(unittest.TestCase):
    # TrigTablesTest.java:23 sineTableMatchesItsDefinition
    # real-game: unverified (engine-internal lookup table)
    def test_sine_table_matches_its_definition(self):
        expected = tuple(_java_round(1024 * math.sin(math.radians(d))) for d in range(91))
        self.assertEqual(FM._SINE, expected)

    # TrigTablesTest.java:36 atanTableMatchesItsDefinition
    # real-game: unverified (engine-internal lookup table)
    def test_atan_table_matches_its_definition(self):
        expected = tuple(_java_round(math.degrees(math.atan(k / 128.0))) for k in range(129))
        self.assertEqual(FM._ATAN, expected)

    # TrigTablesTest.java:50 noEntryIsARoundingTie
    # real-game: unverified (engine-internal)
    def test_no_entry_is_a_rounding_tie(self):
        for d in range(91):
            v = 1024 * math.sin(math.radians(d))
            self.assertGreater(abs(v - math.floor(v) - 0.5), 1e-6, d)
        for k in range(129):
            v = math.degrees(math.atan(k / 128.0))
            self.assertGreater(abs(v - math.floor(v) - 0.5), 1e-6, k)

    # TrigTablesTest.java:67 tablesAreCopiesSoCallersCannotCorruptThem
    # (Python form: the tables are immutable tuples, so callers cannot corrupt them.)
    # real-game: unverified (engine-internal)
    def test_tables_cannot_be_corrupted_by_callers(self):
        self.assertIsInstance(FM._SINE, tuple)
        self.assertIsInstance(FM._ATAN, tuple)
        self.assertEqual(FM._sine(0), 0)

    # TrigTablesTest.java:74 quarterTurnEndpointsAreTheExpectedScale
    # real-game: unverified (engine-internal)
    def test_quarter_turn_endpoints_are_the_expected_scale(self):
        self.assertEqual(FM._sine(0), 0)
        self.assertEqual(FM._sine(90), 1024)
        self.assertEqual(FM._atan(0), 0)
        self.assertEqual(FM._atan(128), 45)


if __name__ == "__main__":
    unittest.main()
