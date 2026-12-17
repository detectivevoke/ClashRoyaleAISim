# Ported from crforge core/src/main/java/org/crforge/core/battle/BattleRandom.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The battle's random source: a 32-bit xorshift with the shifts 13, 17 and 5, the middle
one arithmetic, and one shared state from which every draw of the battle is taken in turn.

A draw for a range below one returns 0 and leaves the state alone. Otherwise a state of 0
is treated as -1, the state is stepped, and the draw is the step's magnitude modulo the
range, both taken as unsigned: the magnitude of the lowest integer is itself, read as
2147483648.
"""

from .fixedmath import i32


class BattleRandom:
    """A battle's random source."""

    __slots__ = ("state",)

    def __init__(self, state):
        self.state = i32(state)

    def next(self, range_):
        """Draws a value in ``[0, range_)``; below one the draw returns 0 without stepping."""
        if range_ < 1:
            return 0
        s = -1 if self.state == 0 else self.state
        s = i32(s ^ i32(s << 13))
        s = i32(s ^ (s >> 17))
        s = i32(s ^ i32(s << 5))
        self.state = s
        # Java: magnitude = s < 0 ? -s : s, then Integer.remainderUnsigned(magnitude, range).
        # -Integer.MIN_VALUE wraps back to itself, read unsigned as 2147483648.
        magnitude = (-s) & 0xFFFFFFFF if s < 0 else s
        return magnitude % range_
