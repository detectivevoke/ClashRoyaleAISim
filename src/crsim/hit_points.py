# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/combat/HitPoints.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The hit points of one entity: what every damage source lowers and what the alive and
removal tests read.

An entity carries one of these only when its hit points at its level are positive. It is
created at the maximum, with both team pools at the maximum too and no shield. Each damage
source may carry a dedupe id; the ids that have already landed on this object are listed
here with the tick they landed on, so that one projectile or one area hit lands on an entity
once.

An entity is alive while its hit points are above zero; an entity without this object is
alive. It is removable when it has asked to be removed or is no longer alive.
"""

from .fixedmath import div, i32


class HitPoints:
    """The hit points of one entity."""

    __slots__ = (
        "hit_points",
        "maximum",
        "last_hit_heading",
        "team_pools",
        "shield",
        "shield_maximum",
        "decay_step",
        "decay_carry",
        "dedupe_ids",
        "dedupe_ticks",
    )

    def __init__(self, maximum):
        if maximum < 1:
            raise ValueError("hit points are created only when positive, got %d" % maximum)
        self.hit_points = maximum
        self.maximum = maximum
        self.last_hit_heading = 0
        self.team_pools = [maximum, maximum]
        self.shield = 0
        self.shield_maximum = 0
        self.decay_step = 0
        self.decay_carry = 0
        self.dedupe_ids = []
        self.dedupe_ticks = []

    @staticmethod
    def decay_step_of(maximum, life_time_ms):
        """The decay's step for a maximum and a lifetime: the maximum times 100,000 over the
        lifetime, then over 20, both divisions truncating toward zero; the product is 32-bit
        and wraps as the game's does. A lifetime below 1 ms gives 0."""
        if life_time_ms < 1:
            return 0
        return div(div(i32(maximum * 100000), life_time_ms), 20)

    def decay(self):
        """One step of the lifetime decay.

        The step joins the carried hundredths, and once they reach 100 the whole hundreds
        leave the hit points. The step that takes the last one leaves the hit points and the
        carry at 0. Returns true when this step took the last hit point.
        """
        self.decay_carry += self.decay_step
        if self.decay_carry < 100:
            return False
        hundreds = self.decay_carry // 100
        self.decay_carry -= hundreds * 100
        self.hit_points -= hundreds
        if self.hit_points > 0:
            return False
        self.hit_points = 0
        self.decay_carry = 0
        return True

    def alive(self):
        """True while the hit points are above zero."""
        return self.hit_points > 0

    @staticmethod
    def alive_or_none(hit_points):
        """The alive answer of an entity: true without a hit-points object."""
        return hit_points is None or hit_points.alive()

    @staticmethod
    def removable(removal_requested, hit_points):
        """Whether the holder's cleanup should drop the entity."""
        return removal_requested or not HitPoints.alive_or_none(hit_points)

    def team_pool(self, team):
        """The hit points of one team's pool."""
        return self.team_pools[team]

    def set_team_pool(self, team, value):
        self.team_pools[team] = value

    def is_dedupe_listed(self, dedupe_id):
        """True when a damage source with this dedupe id has already landed."""
        return dedupe_id in self.dedupe_ids

    def dedupe_tick(self, dedupe_id):
        """The tick a listed dedupe id last landed on."""
        try:
            index = self.dedupe_ids.index(dedupe_id)
        except ValueError:
            raise ValueError("dedupe id %d is not listed" % dedupe_id)
        return self.dedupe_ticks[index]

    def list_dedupe(self, dedupe_id, tick):
        """Lists a dedupe id that has just landed, with the tick it landed on."""
        self.dedupe_ids.append(dedupe_id)
        self.dedupe_ticks.append(tick)

    def refresh_dedupe(self, dedupe_id, tick):
        """Refreshes the tick of a dedupe id that has landed again."""
        try:
            index = self.dedupe_ids.index(dedupe_id)
        except ValueError:
            raise ValueError("dedupe id %d is not listed" % dedupe_id)
        self.dedupe_ticks[index] = tick
