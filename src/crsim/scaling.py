# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/combat/
#   PackedLevel.java, RarityTable.java, ScalingGlobals.java, ScalingMode.java,
#   LevelScaling.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""A base stat at a level, under the game's two scaling rules.

Card stats are the base times the rarity's multiplier for the step, over 100, with step 0
returning the base itself. Crown tower stats are the base times a multiplier compounded
once per step by the percentage of that step, truncated at every step, over 100. Every
product is a 32-bit product and every division truncates, as the established rule has them;
the two are not the same as a floating-point calculation for every input.
"""

from .fixedmath import i32

# From this multiplier on, the compounding divides before it multiplies to stay in range.
LARGE_MULTIPLIER = 100000

# Which rule scales a stat by level.
NONE = 0
CARD_DAMAGE = 1
CARD_HITPOINTS = 2
KING_DAMAGE = 3
KING_HITPOINTS = 4
TOWER_DAMAGE = 5
TOWER_HITPOINTS = 6

_CARD_MODES = (CARD_DAMAGE, CARD_HITPOINTS)


def _div(a, b):
    """Java integer division truncating toward zero; both operands are positive here."""
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _low_byte_signed(value):
    """The sign-extended low byte, as Java's ``(byte) value``."""
    low = value & 0xFF
    return low - 0x100 if low >= 0x80 else low


class RarityTable:
    """The published scaling row of one rarity."""

    __slots__ = ("name", "relative_level", "level_count", "power_level_multiplier")

    def __init__(self, name, relative_level, level_count, power_level_multiplier):
        self.name = name
        self.relative_level = relative_level
        self.level_count = level_count
        self.power_level_multiplier = list(power_level_multiplier)

    def first_level(self):
        """The rarity's first level, counted from 1."""
        return self.relative_level + 1

    def multiplier(self, index):
        """The multiplier for one step index, in hundredths.

        Within the table it is the table's entry. Past it, 100 is compounded by a tenth
        ``index + 1`` times, truncated at every step, which continues the published tables'
        own rule.
        """
        if index < 0:
            raise ValueError("multiplier index must not be negative, got %d" % index)
        if index < len(self.power_level_multiplier):
            return self.power_level_multiplier[index]
        multiplier = 100
        for _ in range(index + 1):
            multiplier += multiplier // 10
        return multiplier

    def __repr__(self):
        return "RarityTable(%r)" % (self.name,)


COMMON = RarityTable(
    "Common", 0, 16,
    [110, 121, 133, 146, 160, 176, 193, 212, 233, 256, 281, 309, 339, 372, 409, 450, 495, 545, 600],
)
RARE = RarityTable(
    "Rare", 2, 14,
    [110, 121, 133, 146, 160, 176, 193, 212, 233, 256, 281, 309, 339, 372, 409, 450, 495],
)
EPIC = RarityTable(
    "Epic", 5, 11,
    [110, 121, 133, 146, 160, 176, 193, 212, 233, 256, 281, 309, 339, 372],
)
LEGENDARY = RarityTable(
    "Legendary", 8, 8,
    [110, 121, 133, 146, 160, 176, 193, 212, 233, 256, 281],
)
CHAMPION = RarityTable(
    "Champion", 10, 6,
    [110, 121, 133, 146, 160, 176, 193, 212, 233],
)
EXPERIMENTAL = RarityTable(
    "Experimental", 8, 8,
    [110, 121, 133, 146, 160, 176, 193, 212, 233],
)

PUBLISHED = (COMMON, RARE, EPIC, LEGENDARY, CHAMPION, EXPERIMENTAL)
BY_NAME = {table.name: table for table in PUBLISHED}


def card_level_floor(level, card_rarity):
    """The level a card is played at: never below its REAL rarity's first level.

    The shipped CHARACTER rows label every row Common and are re-based to the
    Common curve, so a row's stats at levels >= the card's first level are right
    (and the declared-Common scaling must stay: the recordings depend on it, see
    battle._rarity). Below that level the Common curve keeps scaling down, while in
    the real game a card does not exist below its rarity's first level (Rare 3,
    Epic 6, Legendary 9, Champion 11; wiki Cards / real_game_stats.json
    level_convention): an Archer Queen on a level-9 side plays at level 11.
    ``card_rarity`` is the card catalogue's rarity name (card_data_all.CARD_RARITY),
    or None for no card, which leaves the level alone.
    """
    table = BY_NAME.get(card_rarity)
    if table is None or level is None:
        return level
    return max(level, table.first_level())


class PackedLevel:
    """A level as an entity carries it: the rarity's relative level in the high bits and,
    in the low byte, the steps above the rarity's first level."""

    @staticmethod
    def pack(level, rarity):
        """Re-bases a packed level on a rarity."""
        high = level >> 8
        relative = rarity.relative_level
        if high == relative:
            return level
        steps = max(high + _low_byte_signed(level) - relative, 0)
        return i32((relative << 8) | (steps & 0xFF))

    @staticmethod
    def from_level(level, rarity):
        """Packs a level counted from 1, as the card library and the match count it."""
        if level < 1:
            raise ValueError("a level is counted from 1, got %d" % level)
        return PackedLevel.pack(level - 1, rarity)

    @staticmethod
    def king(level, rarity):
        """Packs a king tower's level, counted from 1, as the battle's setup packs it."""
        if level < 0:
            raise ValueError("a king's level is counted from 1 or is 0, got %d" % level)
        return PackedLevel.pack((rarity.relative_level << 8) | ((level - 1) & 0xFF), rarity)

    @staticmethod
    def steps(packed):
        """Steps above the rarity's first level: the packed level's low byte, sign extended."""
        return _low_byte_signed(packed)

    @staticmethod
    def relative_level(packed):
        """The rarity's relative level the packed level is based on."""
        return packed >> 8

    @staticmethod
    def level(packed):
        """The level counted from 1, as the card library and the match count it."""
        return PackedLevel.relative_level(packed) + PackedLevel.steps(packed) + 1


class Percentages:
    """The three percentages one tower mode compounds by."""

    __slots__ = ("per_level", "at_cap", "after_cap")

    def __init__(self, per_level, at_cap, after_cap):
        self.per_level = per_level
        self.at_cap = at_cap
        self.after_cap = after_cap


_UNSCALED = Percentages(0, 0, 0)


class ScalingGlobals:
    """The balance values that scale the crown towers by level."""

    __slots__ = (
        "tower_scaling_start_exp_level",
        "damage_increase_percent_per_king_level",
        "damage_increase_percent_per_king_level_at_tournament_cap",
        "damage_increase_percent_per_king_level_after_tournament_cap",
        "hitpoint_increase_percent_per_king_level",
        "hitpoint_increase_percent_per_king_level_at_tournament_cap",
        "hitpoint_increase_percent_per_king_level_after_tournament_cap",
        "damage_increase_percent_per_tower_level",
        "damage_increase_percent_per_tower_level_at_tournament_cap",
        "damage_increase_percent_per_tower_level_after_tournament_cap",
        "hitpoint_increase_percent_per_tower_level",
        "hitpoint_increase_percent_per_tower_level_at_tournament_cap",
        "hitpoint_increase_percent_per_tower_level_after_tournament_cap",
    )

    def __init__(self, **values):
        for name in self.__slots__:
            setattr(self, name, values[name])

    def percentages(self, mode):
        """The percentages a mode compounds by; the card modes compound by nothing."""
        if mode == KING_DAMAGE:
            return Percentages(
                self.damage_increase_percent_per_king_level,
                self.damage_increase_percent_per_king_level_at_tournament_cap,
                self.damage_increase_percent_per_king_level_after_tournament_cap)
        if mode == KING_HITPOINTS:
            return Percentages(
                self.hitpoint_increase_percent_per_king_level,
                self.hitpoint_increase_percent_per_king_level_at_tournament_cap,
                self.hitpoint_increase_percent_per_king_level_after_tournament_cap)
        if mode == TOWER_DAMAGE:
            return Percentages(
                self.damage_increase_percent_per_tower_level,
                self.damage_increase_percent_per_tower_level_at_tournament_cap,
                self.damage_increase_percent_per_tower_level_after_tournament_cap)
        if mode == TOWER_HITPOINTS:
            return Percentages(
                self.hitpoint_increase_percent_per_tower_level,
                self.hitpoint_increase_percent_per_tower_level_at_tournament_cap,
                self.hitpoint_increase_percent_per_tower_level_after_tournament_cap)
        return _UNSCALED


STANDARD = ScalingGlobals(
    tower_scaling_start_exp_level=9,
    damage_increase_percent_per_king_level=8,
    damage_increase_percent_per_king_level_at_tournament_cap=10,
    damage_increase_percent_per_king_level_after_tournament_cap=10,
    hitpoint_increase_percent_per_king_level=7,
    hitpoint_increase_percent_per_king_level_at_tournament_cap=10,
    hitpoint_increase_percent_per_king_level_after_tournament_cap=10,
    damage_increase_percent_per_tower_level=8,
    damage_increase_percent_per_tower_level_at_tournament_cap=10,
    damage_increase_percent_per_tower_level_after_tournament_cap=10,
    hitpoint_increase_percent_per_tower_level=8,
    hitpoint_increase_percent_per_tower_level_at_tournament_cap=10,
    hitpoint_increase_percent_per_tower_level_after_tournament_cap=10,
)


def is_card_mode(mode):
    """True for the two modes that read the rarity's multiplier table."""
    return mode in _CARD_MODES


def scale(globals_, base, packed_level, mode, rarity):
    """Scales a base stat.

    ``rarity`` may be ``None`` for an entity without one, whose card stats are left at the
    base and whose tower stats cap at the start level itself.
    """
    steps = PackedLevel.steps(packed_level)
    if rarity is not None and is_card_mode(mode):
        if steps == 0:
            return base
        if steps < 0:
            # Below the rarity's first level. The card rule indexes the rarity's multipliers
            # one below the steps, so here it reads ahead of the table: a base of 0 stays 0,
            # any other base is not modelled.
            if base == 0:
                return 0
            raise NotImplementedError(
                "a stat of %d scaled as a card's at %d steps, below its rarity's first "
                "level, which reads ahead of the rarity's multipliers, is not modelled"
                % (base, steps))
        return _div(i32(base * rarity.multiplier(steps - 1)), 100)
    # The tower rules compound one percentage per step, so below the first level they
    # compound nothing and give the base, as at the first.
    cap = globals_.tower_scaling_start_exp_level - (rarity.relative_level if rarity is not None else 0)
    percentages = globals_.percentages(mode)
    multiplier = 100
    for step in range(steps):
        percent = 100 + (
            percentages.at_cap
            if step == cap - 1
            else (percentages.per_level if step < cap else percentages.after_cap))
        if multiplier < LARGE_MULTIPLIER:
            multiplier = _div(i32(percent * multiplier), 100)
        else:
            multiplier = i32(percent * _div(multiplier, 100))
    return _div(i32(base * multiplier), 100)


def hitpoints(globals_, hitpoints_, packed_level, rarity, summoner, summoner_tower):
    """Hit points at a level: the king tower's mode for a summoner, a princess tower's for a
    summoner tower, else the card mode."""
    mode = KING_HITPOINTS if summoner else (TOWER_HITPOINTS if summoner_tower else CARD_HITPOINTS)
    return scale(globals_, hitpoints_, packed_level, mode, rarity)


def damage(globals_, damage_, packed_level, rarity, summoner, summoner_tower, projectile_damage):
    """Damage at a level, with the projectile fallback for a card whose own damage scales to 0.

    ``projectile_damage`` is a zero-argument callable, or ``None`` for a unit without a
    projectile.
    """
    if summoner:
        return scale(globals_, damage_, packed_level, KING_DAMAGE, rarity)
    if summoner_tower:
        return scale(globals_, damage_, packed_level, TOWER_DAMAGE, rarity)
    value = scale(globals_, damage_, packed_level, CARD_DAMAGE, rarity)
    if value > 0 or projectile_damage is None:
        return value
    projectile = projectile_damage()
    return value if projectile < 1 else projectile
