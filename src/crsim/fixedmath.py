# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/math/FixedMath.java
# and TrigTables.java @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Integer arithmetic helpers shared by the grid routing, movement and targeting code.

Every routine here is pure integer arithmetic on 32-bit values. The standard game
performs no floating-point work on these paths, so the helpers must not either.

Rules:
- Division truncates toward zero (Java semantics); see :func:`div` / :func:`div_or_zero`.
- Shifts are not divisions: a floor shift rounds away from zero for negatives and is
  written ``>>`` directly at the call site; a division by a power of two uses :func:`div`.
"""

INT_MAX = 0x7FFFFFFF

# 46340 * 46340 is the largest whole square that fits in a signed 32-bit value.
GUARD_LIMIT = 46340

# Distance reported by guarded_distance when the squared sum saturates.
SATURATED_DISTANCE = 65535


def i32(value):
    """Wraps a wider value into a signed 32-bit result (Java ``int`` arithmetic)."""
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value >= 0x80000000 else value


def div(a, b):
    """Signed division truncating toward zero; raises on a zero divisor."""
    if b == 0:
        raise ZeroDivisionError("fixed-math division by zero")
    # abs(a) // abs(b), negated when the signs differ, one branch per sign pair.
    if a >= 0:
        return a // b if b > 0 else -(a // -b)
    return -(-a // b) if b > 0 else -a // -b


def div_or_zero(a, b):
    """Signed division truncating toward zero that answers zero for a zero divisor."""
    if b == 0:
        return 0
    if a >= 0:
        return a // b if b > 0 else -(a // -b)
    return -(-a // b) if b > 0 else -a // -b


def mod(a, b):
    """Signed remainder matching :func:`div`, so the result takes the sign of ``a``."""
    if b == 0:
        raise ZeroDivisionError("fixed-math modulo by zero")
    return i32(a - div(a, b) * b)


def isqrt(n):
    """Floor of the exact square root of a non-negative value, integer arithmetic only."""
    if n < 0:
        raise ValueError("isqrt of a negative value: %d" % n)
    if n < 2:
        return n
    # 2**shift is at least the root: half the bit length of n - 1, rounded up.
    shift = ((n - 1).bit_length() + 1) // 2
    root = 1 << shift
    while True:
        nxt = (root + n // root) >> 1
        if nxt >= root:
            return root
        root = nxt


def guarded_sum_of_squares(dx, dy):
    """Sum of the squares of a two-axis separation, saturating at INT_MAX; never negative."""
    if dx < -GUARD_LIMIT or dx > GUARD_LIMIT or dy < -GUARD_LIMIT or dy > GUARD_LIMIT:
        return INT_MAX
    # Both axes are within GUARD_LIMIT, so each square is below 2**31 and its i32
    # wrap is the identity.
    a = dx * dx
    b = dy * dy
    return a + b if b < INT_MAX - a else INT_MAX


def squared_distance(px, py, x, y):
    """Squared distance between two points, saturating at INT_MAX.

    The separation itself is a wrapping 32-bit subtraction.
    """
    return guarded_sum_of_squares(i32(x - px), i32(y - py))


def guarded_distance(dx, dy):
    """Length of a two-axis separation: floor root of the guarded sum, or the saturated value."""
    s = guarded_sum_of_squares(dx, dy)
    return SATURATED_DISTANCE if s == INT_MAX else isqrt(s)


def normalize(vector, scale):
    """Rescales a two-element list in place to length ``scale``; returns its original length.

    Each component is scaled as ``component * scale / length`` with truncating division,
    so the rescaled vector's own length is only approximately ``scale``.
    """
    if len(vector) != 2:
        raise ValueError("normalize expects a two-element vector")
    length = guarded_distance(vector[0], vector[1])
    if length != 0:
        vector[0] = div(i32(i32(vector[0] * scale)), length)
        vector[1] = div(i32(i32(vector[1] * scale)), length)
    return length


def approx_distance(dx, dy):
    """Cheap approximate length: the larger absolute component plus 53/128 of the smaller."""
    a = abs(dx)
    b = abs(dy)
    low = min(a, b)
    high = max(a, b)
    return high + ((low * 53) >> 7)


# round(1024 * sin(d degrees)) for d in 0..90, half-up rounding, entry for entry.
_SINE = (
    0, 18, 36, 54, 71, 89, 107, 125, 143, 160, 178, 195, 213, 230, 248, 265, 282, 299, 316, 333,
    350, 367, 384, 400, 416, 433, 449, 465, 481, 496, 512, 527, 543, 558, 573, 587, 602, 616, 630,
    644, 658, 672, 685, 698, 711, 724, 737, 749, 761, 773, 784, 796, 807, 818, 828, 839, 849, 859,
    868, 878, 887, 896, 904, 912, 920, 928, 935, 943, 949, 956, 962, 968, 974, 979, 984, 989, 994,
    998, 1002, 1005, 1008, 1011, 1014, 1016, 1018, 1020, 1022, 1023, 1023, 1024, 1024,
)

# round(atan(k / 128) in degrees) for k in 0..128.
_ATAN = (
    0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 8, 9, 9, 10, 10, 11, 11, 11, 12, 12,
    13, 13, 14, 14, 14, 15, 15, 16, 16, 17, 17, 17, 18, 18, 19, 19, 19, 20, 20, 21, 21, 21, 22, 22,
    22, 23, 23, 24, 24, 24, 25, 25, 25, 26, 26, 27, 27, 27, 28, 28, 28, 29, 29, 29, 30, 30, 30, 31,
    31, 31, 32, 32, 32, 33, 33, 33, 34, 34, 34, 35, 35, 35, 35, 36, 36, 36, 37, 37, 37, 37, 38, 38,
    38, 39, 39, 39, 39, 40, 40, 40, 40, 41, 41, 41, 41, 42, 42, 42, 42, 43, 43, 43, 43, 44, 44, 44,
    44, 45, 45, 45,
)


def _sine(degrees):
    """``round(1024 * sin(degrees))`` for a whole degree between 0 and 90 inclusive."""
    return _SINE[degrees]


def _atan(ratio):
    """Whole degrees whose tangent is ``ratio / 128``, for a ratio index 0..128."""
    return _ATAN[ratio]


def sine1024(degrees):
    """Sine of a whole number of degrees scaled by 1024, for any angle (0..359 reduction)."""
    angle = degrees % 360
    half_turn = angle - 180 if angle >= 180 else angle
    lookup = min(half_turn, 180 - half_turn)
    value = _sine(lookup)
    return -value if angle >= 180 else value


def rotate1024(vec, degrees):
    """Rotates a two-element list in place by whole degrees, counter-clockwise.

    Each component is truncated toward zero, matching the reference's shift.
    """
    c = sine1024(degrees + 90)
    s = sine1024(degrees)
    nx = i32(i32(c * vec[0]) - i32(s * vec[1]))
    ny = i32(i32(s * vec[0]) + i32(c * vec[1]))
    vec[0] = (nx + (1023 if nx < 0 else 0)) >> 10
    vec[1] = (ny + (1023 if ny < 0 else 0)) >> 10


def _atan_ratio(numerator, denominator):
    """Arc-tangent lookup for a minor/major pair, a whole degree between 0 and 45."""
    return _atan(div(numerator << 7, denominator))


def angle_of_vector(x, y):
    """Heading of a vector as whole degrees in 0..359, counter-clockwise from +x.

    The zero vector has heading 0. The octant is decided first, then the minor axis is
    divided by the major to index the arc-tangent table.
    """
    if (x | y) == 0:
        return 0
    if x >= 1 and y >= 0:
        return _atan_ratio(y, x) if y < x else 90 - _atan_ratio(x, y)
    ax = abs(x)
    if x <= 0 and y >= 1:
        return _atan_ratio(ax, y) + 90 if ax < y else 180 - _atan_ratio(y, ax)
    ay = abs(y)
    if x < 0 and y <= 0:
        if ay < ax:
            return _atan_ratio(ay, ax) + 180
        # Not reachable while ay >= ax > 0, but kept so the octant chain stays complete.
        return 0 if y == 0 else 270 - _atan_ratio(ax, ay)
    # x > 0 with y < 0, or x == 0 with y < 0.
    if ax < ay:
        return _atan_ratio(ax, ay) + 270
    if x == 0:
        return 0
    degrees = _atan_ratio(ay, ax)
    wrapped = 360 - degrees
    # A full turn is the same heading as none.
    if wrapped == 360:
        return 0
    return wrapped + 360 if wrapped < 0 else wrapped
