# Cross-check of scaling.py and the generated client curves against crforge's
# battle tables.
#
# Reference (read at the pinned commit, see cr_reference/crforge):
#   core/src/main/java/org/crforge/core/pathfinding/combat/
#     LevelScaling.java, PackedLevel.java, RarityTable.java,
#     ScalingGlobals.java, ScalingMode.java
#   @ 1f4243c4aec474199ba83edc329b651686c350c6
#   (https://github.com/voonhous/crforge)
#
# The two data sources compared here are:
#   * the battle tables, src/crsim/data/tables/*.toml: one row per character,
#     building or projectile, carrying the printed base Damage/Hitpoints and a
#     Rarity column; and
#   * the client curves, damage_per_level/hitpoints_per_level in
#     src/crsim/card_data_all.py, generated from the shipped client JSON.
#
# A generated curve is indexed by *steps*, not by the absolute level.  For a
# rarity whose relative_level is r, curve[j] is the stat at absolute level
# r + 1 + j (RarityTable.firstLevel() + j).  The reference rule scales the
# battle table's printed base at that same first level.  A row disagrees when
# the table's base + Rarity, run through scaling.py, does not reproduce the
# client curve at some index (the shipped one-unit integer rounding is allowed).
#
# The disagreements are REPORTED, not repaired.  The engine deliberately walks
# the printed battle-table values for the checked-in recordings, so "fixing" a
# client curve to agree with a table row changes replayed battles.  The pinned
# dictionaries below are the complete current report; a regenerated table that
# changes any row fails this file until the report is updated on purpose.
#
# Measured against the working tree's card_data_all.py; the TOML tables are
# immutable inputs.

import glob
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.card_data_all import CARDS, PROJECTILES
from crsim.scaling import (
    CARD_DAMAGE, CARD_HITPOINTS, CHAMPION, COMMON, EPIC, KING_DAMAGE, KING_HITPOINTS,
    LARGE_MULTIPLIER, LEGENDARY, NONE, PUBLISHED, PackedLevel, RARE, STANDARD, TOWER_DAMAGE,
    TOWER_HITPOINTS, damage, hitpoints, is_card_mode, scale,
)

HERE = os.path.dirname(os.path.abspath(__file__))
TABLES = os.path.join(os.path.dirname(HERE), "data", "tables")

# length(damage_per_level / hitpoints_per_level) -> the rarity whose levels the
# curve covers.  Every shipped curve is one of these five lengths: level_count
# plus the three prestige entries (Common 19, Rare 17, Epic 14, Legendary 11,
# Champion 9).
IMPLIED_RARITY = {19: COMMON, 17: RARE, 14: EPIC, 11: LEGENDARY, 9: CHAMPION}
RARITY_BY_NAME = {table.name: table for table in PUBLISHED}


# -- the battle tables -------------------------------------------------------

def _toml_cards():
    """Every [CHARACTER.*] / [BUILDING.*] row that carries Hitpoints."""
    entries = {}
    for path in sorted(glob.glob(os.path.join(TABLES, "*.toml"))):
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        for kind in ("CHARACTER", "BUILDING"):
            for name, values in (document.get(kind) or {}).items():
                if isinstance(values, dict) and "Hitpoints" in values:
                    entries[name] = values
    return entries


def _toml_projectiles():
    """Every [PROJECTILE.*] row, merged across the per-card files."""
    entries = {}
    for path in sorted(glob.glob(os.path.join(TABLES, "*.toml"))):
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        for name, values in (document.get("PROJECTILE") or {}).items():
            if isinstance(values, dict):
                entries.setdefault(name, {}).update(values)
    return entries


TOML_CARDS = _toml_cards()
TOML_PROJECTILES = _toml_projectiles()


def _table_base(row, field):
    """A battle row's printed base: Damage can be {BaseDamage, TowerDamage}."""
    value = row.get(field)
    if isinstance(value, dict):
        value = value.get("BaseDamage")
    return value


def _reference_curve(base_value, rarity, length, mode):
    """The reference rule's curve, entry j at level first_level + j."""
    first = rarity.first_level()
    return [scale(STANDARD, base_value, PackedLevel.from_level(first + j, rarity),
                  mode, rarity)
            for j in range(length)]


def _comparison(source, table, stat, field, mode):
    """One record per generated row that a battle table row can check.

    Yields (name, table_base, client_curve[0], table_rarity, implied_rarity,
    mismatch_indices, reference_curve, client_curve).  A mismatch is any index
    whose values differ by more than the one-unit rounding the shipped data
    carries.
    """
    for name in sorted(source):
        row = source[name]
        battle = table.get(name)
        if battle is None:
            continue
        curve = row.get(stat + "_per_level")
        table_base = _table_base(battle, field)
        table_rarity = battle.get("Rarity")
        if not curve or table_base is None or table_rarity not in RARITY_BY_NAME:
            continue
        implied = IMPLIED_RARITY.get(len(curve))
        if implied is None:
            continue
        rarity = RARITY_BY_NAME[table_rarity]
        predicted = _reference_curve(table_base, rarity, len(curve), mode)
        bad = [i for i, (a, b) in enumerate(zip(predicted, curve))
               if abs(a - b) > 1]
        yield (name, table_base, curve[0], table_rarity, implied.name, bad,
               predicted, curve)


# -- the pinned report -------------------------------------------------------
#
# name -> (battle-table base, client curve[0], battle-table Rarity,
#          rarity the client curve's length implies)
#
# A row is listed when scaling the printed base by the printed Rarity does not
# reproduce the client curve.  Most are the generator's deliberate split: the
# base and Rarity come from the TOML battle table, while the curve still comes
# from the client JSON (which says Rare/Epic/Legendary/Champion).  Rows with the
# same Rarity but a different base are visible as the equal last two fields; the
# few shape-only rows are detailed in SHAPE_ONLY_DISAGREEMENTS below.
CARD_DAMAGE_DISAGREEMENTS = {
    'Assassin': (76, 160, 'Common', 'Legendary'),
    'Balloon': (250, 400, 'Common', 'Epic'),
    'BattleHealer': (105, 70, 'Common', 'Rare'),
    'BattleRam': (112, 135, 'Common', 'Rare'),
    'DarkPrince': (104, 155, 'Common', 'Epic'),
    'DarkWitch': (123, 260, 'Common', 'Legendary'),
    'ElectroGiant': (72, 102, 'Common', 'Epic'),
    'ElectroWizard': (46, 91, 'Common', 'Legendary'),
    'ElixirGolem1': (99, 120, 'Common', 'Rare'),
    'ElixirGolem2': (50, 60, 'Common', 'Rare'),
    'ElixirGolem4': (25, 30, 'Common', 'Rare'),
    'Fisherman': (76, 160, 'Common', 'Legendary'),
    'Ghost': (103, 216, 'Common', 'Legendary'),
    'GhostOverlay': (103, 216, 'Common', 'Legendary'),
    'Giant': (99, 120, 'Common', 'Rare'),
    'GiantSkeleton': (108, 167, 'Common', 'Epic'),
    'Goblin': (49, 47, 'Common', 'Common'),
    'GoblinBrawler': (132, 159, 'Common', 'Rare'),
    'GoblinGiant': (69, 110, 'Common', 'Epic'),
    'GoldenKnight': (66, 160, 'Common', 'Champion'),
    'Golem': (122, 195, 'Common', 'Epic'),
    'Golemite': (33, 31, 'Common', 'Epic'),
    'IceGolemite': (33, 40, 'Common', 'Rare'),
    'InfernoDragon': (14, 30, 'Common', 'Legendary'),
    'InfernoTower': (17, 20, 'Common', 'Rare'),
    'MegaKnight': (105, 222, 'Common', 'Legendary'),
    'MightyMiner': (17, 40, 'Common', 'Champion'),
    'Miner': (76, 160, 'Common', 'Legendary'),
    'MiniPekka': (295, 340, 'Common', 'Rare'),
    'MiniZapMachine': (46, 55, 'Common', 'Rare'),
    'Monk': (55, 140, 'Common', 'Champion'),
    'Pekka': (329, 510, 'Common', 'Epic'),
    'Phoenix': (85, 180, 'Common', 'Legendary'),
    'PhoenixNoRespawn': (85, 144, 'Common', 'Legendary'),
    'Prince': (153, 245, 'Common', 'Epic'),
    'RageBarbarian': (100, 200, 'Common', 'Legendary'),
    'Ram': (106, 220, 'Common', 'Legendary'),
    'RascalBoy': (85, 52, 'Common', 'Common'),
    'RoyalHog': (29, 35, 'Common', 'Rare'),
    'SkeletonKing': (80, 205, 'Common', 'Champion'),
    'SkeletonWarrior': (46, 76, 'Common', 'Epic'),
    'Tesla': (86, 90, 'Common', 'Common'),
    'Valkyrie': (104, 126, 'Common', 'Rare'),
    'VoodooHog': (21, 44, 'Common', 'Legendary'),
}

CARD_HITPOINTS_DISAGREEMENTS = {
    'ArcherQueen': (391, 1000, 'Common', 'Champion'),
    'Assassin': (354, 750, 'Common', 'Legendary'),
    'AxeMan': (500, 800, 'Common', 'Epic'),
    'BabyDragon': (450, 720, 'Common', 'Epic'),
    'Balloon': (655, 1050, 'Common', 'Epic'),
    'Barbarian': (280, 262, 'Common', 'Common'),
    'BarbarianHut': (455, 550, 'Common', 'Rare'),
    'BattleHealer': (750, 810, 'Common', 'Rare'),
    'BattleRam': (378, 456, 'Common', 'Rare'),
    'BlowdartGoblin': (102, 123, 'Common', 'Rare'),
    'BombTower': (530, 640, 'Common', 'Rare'),
    'Bomber': (119, 130, 'Common', 'Common'),
    'Bowler': (813, 1300, 'Common', 'Epic'),
    'BrokenCannon': (707, 513, 'Common', 'Epic'),
    'DarkPrince': (469, 750, 'Common', 'Epic'),
    'DarkWitch': (354, 750, 'Common', 'Legendary'),
    'DartBarrell': (240, 290, 'Common', 'Rare'),
    'DeliveryRecruit': (214, 208, 'Common', 'Common'),
    'ElectroDragon': (410, 594, 'Common', 'Epic'),
    'ElectroGiant': (1544, 2410, 'Common', 'Epic'),
    'ElectroSpirit': (84, 90, 'Common', 'Common'),
    'ElectroWizard': (279, 590, 'Common', 'Legendary'),
    'EliteArcher': (207, 440, 'Common', 'Legendary'),
    'ElixirCollector': (418, 505, 'Common', 'Rare'),
    'ElixirGolem1': (613, 740, 'Common', 'Rare'),
    'ElixirGolem2': (298, 360, 'Common', 'Rare'),
    'ElixirGolem4': (141, 170, 'Common', 'Rare'),
    'FireSpirits': (84, 90, 'Common', 'Common'),
    'Fisherman': (340, 720, 'Common', 'Legendary'),
    'Ghost': (450, 1000, 'Common', 'Legendary'),
    'GhostOverlay': (450, 1000, 'Common', 'Legendary'),
    'Giant': (1550, 1930, 'Common', 'Rare'),
    'GiantSkeleton': (1313, 2140, 'Common', 'Epic'),
    'GoblinBrawler': (438, 485, 'Common', 'Rare'),
    'GoblinCage': (305, 350, 'Common', 'Rare'),
    'GoblinDrill': (513, 900, 'Common', 'Epic'),
    'GoblinDummy': (32, 79, 'Common', 'Common'),
    'GoblinGiant': (1215, 2085, 'Common', 'Epic'),
    'GoblinPartyHut': (461, 704, 'Common', 'Legendary'),
    'GoldenKnight': (703, 1800, 'Common', 'Champion'),
    'Golem': (2000, 3200, 'Common', 'Epic'),
    'Golemite': (406, 650, 'Common', 'Epic'),
    'HealSpirit': (84, 109, 'Common', 'Rare'),
    'Hunter': (346, 524, 'Common', 'Epic'),
    'IceGolemite': (480, 565, 'Common', 'Rare'),
    'IceWizard': (269, 569, 'Common', 'Legendary'),
    'InfernoDragon': (506, 1070, 'Common', 'Legendary'),
    'InfernoTower': (683, 825, 'Common', 'Rare'),
    'KingTower': (2400, 2400, 'Common', 'Common'),
    'LavaHound': (1399, 3150, 'Common', 'Legendary'),
    'LavaPups': (84, 179, 'Common', 'Legendary'),
    'MegaKnight': (1560, 3300, 'Common', 'Legendary'),
    'MegaMinion': (327, 395, 'Common', 'Rare'),
    'MightyMiner': (879, 2250, 'Common', 'Champion'),
    'Miner': (473, 1000, 'Common', 'Legendary'),
    'MiniPekka': (543, 642, 'Common', 'Rare'),
    'MiniZapMachine': (207, 250, 'Common', 'Rare'),
    'Monk': (865, 2000, 'Common', 'Champion'),
    'MovingCannon': (707, 558, 'Common', 'Epic'),
    'Pekka': (1469, 2350, 'Common', 'Epic'),
    'Phoenix': (411, 870, 'Common', 'Legendary'),
    'PhoenixEgg': (124, 198, 'Common', 'Legendary'),
    'PhoenixNoRespawn': (411, 696, 'Common', 'Legendary'),
    'Prince': (750, 1200, 'Common', 'Epic'),
    'Princess': (102, 216, 'Common', 'Legendary'),
    'PrincessTower': (1400, 1400, 'Common', 'Common'),
    'RageBarbarian': (501, 1060, 'Common', 'Legendary'),
    'Ram': (690, 1461, 'Common', 'Legendary'),
    'RamRider': (232, 490, 'Common', 'Legendary'),
    'RascalBoy': (716, 758, 'Common', 'Common'),
    'Recruit': (214, 208, 'Common', 'Common'),
    'RoyalGiant': (1236, 1200, 'Common', 'Common'),
    'RoyalHog': (327, 395, 'Common', 'Rare'),
    'SkeletonDragon': (219, 220, 'Common', 'Common'),
    'SkeletonKing': (898, 2300, 'Common', 'Champion'),
    'SkeletonWarrior': (32, 51, 'Common', 'Epic'),
    'SuperWitch': (416, 880, 'Common', 'Legendary'),
    'Tesla': (462, 450, 'Common', 'Common'),
    'Tombstone': (207, 250, 'Common', 'Rare'),
    'Valkyrie': (745, 900, 'Common', 'Rare'),
    'VoodooHog': (246, 520, 'Common', 'Legendary'),
    'Wallbreaker': (129, 207, 'Common', 'Epic'),
    'Witch': (328, 524, 'Common', 'Epic'),
    'WitchMother': (207, 440, 'Common', 'Legendary'),
    'Wizard': (295, 340, 'Common', 'Rare'),
    'Xbow': (625, 1000, 'Common', 'Epic'),
    'ZapMachine': (567, 1200, 'Common', 'Legendary'),
}

PROJECTILE_DAMAGE_DISAGREEMENTS = {
    'ArcherArrow': (44, 42, 'Common', 'Common'),
    'ArcherQueenArrow': (91, 225, 'Common', 'Champion'),
    'AxeManProjectile': (70, 106, 'Common', 'Epic'),
    'BabyDragonProjectile': (66, 100, 'Common', 'Epic'),
    'BarbLogProjectileRolling': (84, 151, 'Common', 'Epic'),
    'BlowdartGoblinProjectile': (56, 62, 'Common', 'Rare'),
    'BlowdartGoblinProjectileParty': (59, 109, 'Common', 'Legendary'),
    'BombSkeletonProjectile': (83, 87, 'Common', 'Common'),
    'BombTowerProjectile': (87, 105, 'Common', 'Rare'),
    'BowlerProjectile': (113, 180, 'Common', 'Epic'),
    'DartBarrellProjectile': (70, 81, 'Common', 'Rare'),
    'ElectroDragonProjectile': (75, 120, 'Common', 'Epic'),
    'EliteArcherArrow': (53, 111, 'Common', 'Legendary'),
    'FireSpiritsProjectile': (84, 81, 'Common', 'Common'),
    'HealSpiritProjectile': (43, 52, 'Common', 'Rare'),
    'HunterProjectile': (33, 53, 'Common', 'Epic'),
    'KingProjectile': (50, 50, 'Common', 'Common'),
    'LavaHoundProjectile': (28, 45, 'Common', 'Legendary'),
    'LavaPupProjectile': (32, 75, 'Common', 'Legendary'),
    'LighningSpell': (413, 660, 'Common', 'Epic'),
    'MegaKnightAppear': (168, 355, 'Common', 'Legendary'),
    'MegaMinionSpit': (122, 147, 'Common', 'Rare'),
    'MinionSpit': (42, 46, 'Common', 'Common'),
    'MovingCannonProjectile': (79, 133, 'Common', 'Epic'),
    'PhoenixFireball': (64, 135, 'Common', 'Legendary'),
    'PrincessProjectile': (66, 140, 'Common', 'Legendary'),
    'RamRiderBola': (41, 86, 'Common', 'Legendary'),
    'RascalGirlProjectile': (49, 52, 'Common', 'Common'),
    'RocketSpell': (580, 700, 'Common', 'Rare'),
    'RoyalDeliveryProjectile': (150, 171, 'Common', 'Common'),
    'SkeletonDragonProjectile': (59, 63, 'Common', 'Common'),
    'SnowballSpell': (70, 75, 'Common', 'Common'),
    'TowerCannonball': (79, 83, 'Common', 'Common'),
    'TowerPrincessProjectile': (50, 50, 'Common', 'Common'),
    'VoodooProjectile': (52, 110, 'Common', 'Legendary'),
    'WallbreakerProjectile': (118, 245, 'Common', 'Epic'),
    'WitchProjectile': (53, 84, 'Common', 'Epic'),
    'ZapMachineProjectile': (520, 1100, 'Common', 'Legendary'),
    'chr_wizardProjectile': (119, 133, 'Common', 'Rare'),
    'ice_wizardProjectile': (35, 75, 'Common', 'Legendary'),
    'xbow_projectile': (24, 26, 'Common', 'Epic'),
}

# (name, stat) -> {curve index: (reference value, client value)} for rows whose
# printed base and Rarity do agree (within the one-unit rounding) but whose
# client curve still departs from the rule.  The two crown towers and their
# projectiles carry a single prestige-level dip at index 10; SkeletonDragon's
# hit points run a couple above the rule from index 1 onward.
SHAPE_ONLY_DISAGREEMENTS = {
    ('KingProjectile', 'projectile', 'damage'): {10: (128, 109)},
    ('KingTower', 'card', 'hitpoints'): {10: (6144, 4824)},
    ('PrincessTower', 'card', 'hitpoints'): {10: (3584, 3052)},
    ('SkeletonDragon', 'card', 'hitpoints'): {1: (240, 242), 2: (264, 266), 4: (319, 321), 5: (350, 352), 6: (385, 387), 7: (422, 424), 8: (464, 466), 9: (510, 512), 10: (560, 563), 11: (615, 618), 12: (676, 679), 13: (742, 745), 14: (814, 818), 15: (895, 899), 16: (985, 990), 17: (1084, 1089), 18: (1193, 1199)},
    ('TowerPrincessProjectile', 'projectile', 'damage'): {10: (128, 109)},
}


class MultiplierTableTest(unittest.TestCase):
    """scaling.py's six rows are exactly RarityTable.java's constants."""

    EXPECTED = {
        "Common": (0, 16, [110, 121, 133, 146, 160, 176, 193, 212, 233, 256,
                           281, 309, 339, 372, 409, 450, 495, 545, 600]),
        "Rare": (2, 14, [110, 121, 133, 146, 160, 176, 193, 212, 233, 256,
                         281, 309, 339, 372, 409, 450, 495]),
        "Epic": (5, 11, [110, 121, 133, 146, 160, 176, 193, 212, 233, 256,
                         281, 309, 339, 372]),
        "Legendary": (8, 8, [110, 121, 133, 146, 160, 176, 193, 212, 233,
                             256, 281]),
        "Champion": (10, 6, [110, 121, 133, 146, 160, 176, 193, 212, 233]),
        "Experimental": (8, 8, [110, 121, 133, 146, 160, 176, 193, 212, 233]),
    }
    # multiplier(len(table) + k), the compounded tenth past the printed rows.
    PAST_THE_TABLE = {
        "Common": [655, 720, 792],
        "Rare": [542, 596, 655],
        "Epic": [409, 449, 493],
        "Legendary": [309, 339, 372],
        "Champion": [256, 281, 309],
        "Experimental": [256, 281, 309],
    }

    def test_the_published_rows_are_the_reference_constants(self):
        by_name = {table.name: table for table in PUBLISHED}
        self.assertEqual(set(by_name), set(self.EXPECTED))
        for name, (relative, count, multipliers) in self.EXPECTED.items():
            table = by_name[name]
            self.assertEqual(table.relative_level, relative, name)
            self.assertEqual(table.level_count, count, name)
            self.assertEqual(list(table.power_level_multiplier), multipliers, name)

    def test_every_rarity_starts_and_ends_on_the_same_scale(self):
        # first_level = relative_level + 1; every rarity's last level is 16.
        for table in PUBLISHED:
            self.assertEqual(table.first_level(), table.relative_level + 1)
            self.assertEqual(table.first_level() + table.level_count - 1, 16,
                             table.name)

    def test_the_table_is_read_until_its_last_published_entry(self):
        # Common's 16th entry is 450 where a fresh tenth-iteration gives 449:
        # the table wins wherever it reaches.
        self.assertEqual(COMMON.multiplier(15), 450)
        self.assertEqual(COMMON.multiplier(16), 495)
        self.assertEqual(COMMON.multiplier(17), 545)
        self.assertEqual(COMMON.multiplier(18), 600)

    def test_past_the_table_the_tenth_compounds_from_one_hundred(self):
        for name, expected in self.PAST_THE_TABLE.items():
            table = RARITY_BY_NAME[name]
            length = len(table.power_level_multiplier)
            got = [table.multiplier(length + k) for k in range(len(expected))]
            self.assertEqual(got, expected, name)
        # A level 20 Common card is index 18 -> 600%; level 21 is past it.
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(20, COMMON),
                               CARD_DAMAGE, COMMON), 6000)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(21, COMMON),
                               CARD_DAMAGE, COMMON), 6550)
        # Rare index 17 is already past its 17-entry table: 542, not 545.
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(21, RARE),
                               CARD_DAMAGE, RARE), 5420)

    def test_a_negative_multiplier_index_is_refused(self):
        for table in PUBLISHED:
            with self.assertRaises(ValueError):
                table.multiplier(-1)


class LevelIndexTest(unittest.TestCase):
    """PackedLevel.java's packing and the curve's step index."""

    def test_an_absolute_level_packs_to_the_raritys_steps(self):
        self.assertEqual(PackedLevel.from_level(11, COMMON), 10)
        self.assertEqual(PackedLevel.from_level(11, RARE), 0x208)
        self.assertEqual(PackedLevel.from_level(11, EPIC), 0x505)
        self.assertEqual(PackedLevel.from_level(11, LEGENDARY), 0x802)
        self.assertEqual(PackedLevel.from_level(11, CHAMPION), 0xA00)
        for table in PUBLISHED:
            first = table.first_level()
            self.assertEqual(PackedLevel.steps(PackedLevel.from_level(first, table)), 0)
            self.assertEqual(PackedLevel.steps(PackedLevel.from_level(16, table)),
                             16 - first)
            self.assertEqual(PackedLevel.level(PackedLevel.from_level(11, table)), 11)

    def test_a_level_below_the_first_is_floored(self):
        for level in (1, 2):
            self.assertEqual(PackedLevel.from_level(level, RARE),
                             PackedLevel.from_level(3, RARE))
        for level in range(1, 9):
            self.assertEqual(
                PackedLevel.steps(PackedLevel.from_level(level, LEGENDARY)), 0)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(1, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 1000)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(10, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 1100)

    def test_a_king_packs_its_level_with_no_floor(self):
        for level in range(1, 17):
            self.assertEqual(PackedLevel.king(level, COMMON),
                             PackedLevel.from_level(level, COMMON))
        self.assertEqual(PackedLevel.king(0, COMMON), 0xFF)
        self.assertEqual(PackedLevel.steps(PackedLevel.king(0, COMMON)), -1)
        with self.assertRaises(ValueError):
            PackedLevel.king(-1, COMMON)
        with self.assertRaises(ValueError):
            PackedLevel.from_level(0, COMMON)

    def test_above_256_steps_the_low_byte_wraps(self):
        # The representation's limit, not a reachable card level.
        self.assertEqual(PackedLevel.from_level(257, COMMON), 1)
        self.assertEqual(PackedLevel.level(PackedLevel.from_level(257, COMMON)), 2)
        self.assertEqual(PackedLevel.level(PackedLevel.from_level(258, COMMON)), 3)

    def test_the_curve_index_is_a_step_index(self):
        # A Common curve's entry j is level 1 + j.
        hog = CARDS["HogRider"]["damage_per_level"]
        self.assertEqual(RARE.first_level(), 3)
        self.assertEqual(len(hog), COMMON.level_count + 3)
        predicted = [scale(STANDARD, hog[0], PackedLevel.from_level(1 + j, COMMON),
                           CARD_DAMAGE, COMMON) for j in range(len(hog))]
        self.assertEqual(predicted, hog)
        self.assertEqual(hog[10], 317)         # level 11
        self.assertEqual(hog[15], 507)         # level 16
        # A Legendary curve's entry 2 is level 11 (the Log's rolling row was
        # this 2023 Legendary 240 curve until 2026-12; it now carries the
        # shipped Common 105 curve, so the 2023 values are spelled out).
        self.assertEqual(LEGENDARY.first_level(), 9)
        self.assertEqual(scale(STANDARD, 240, PackedLevel.from_level(11, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 290)
        log = PROJECTILES["LogProjectileRolling"]["damage_per_level"]
        self.assertEqual(log[0], 105)
        self.assertEqual(scale(STANDARD, log[0], PackedLevel.from_level(11, COMMON),
                               CARD_DAMAGE, COMMON), log[10])
        self.assertEqual(log[10], 268)
        # A Champion's first level is 11, so its level-16 value is entry 5.
        monk = CARDS["MegaMonk"]["damage_per_level"]
        self.assertEqual(CHAMPION.first_level(), 11)
        self.assertEqual(scale(STANDARD, monk[0], PackedLevel.from_level(16, CHAMPION),
                               CARD_DAMAGE, CHAMPION), monk[5])
        self.assertEqual(monk[5], 224)


class DamageModeTest(unittest.TestCase):
    """ScalingMode.java's published numbering and both rules."""

    # Base 1000 at levels 1..16 on a Common entity.  Modes 1 and 2 read the
    # multiplier table; 3/5 share the 8% tower curve, 4 the king's 7% one, and
    # 6 the princess tower's 8% one.
    MODE_CURVES = {
        NONE: [1000] * 16,
        CARD_DAMAGE: [1000, 1100, 1210, 1330, 1460, 1600, 1760, 1930, 2120,
                      2330, 2560, 2810, 3090, 3390, 3720, 4090],
        CARD_HITPOINTS: [1000, 1100, 1210, 1330, 1460, 1600, 1760, 1930, 2120,
                         2330, 2560, 2810, 3090, 3390, 3720, 4090],
        KING_DAMAGE: [1000, 1080, 1160, 1250, 1350, 1450, 1560, 1680, 1810,
                      1990, 2180, 2390, 2620, 2880, 3160, 3470],
        KING_HITPOINTS: [1000, 1070, 1140, 1210, 1290, 1380, 1470, 1570, 1670,
                         1830, 2010, 2210, 2430, 2670, 2930, 3220],
        TOWER_DAMAGE: [1000, 1080, 1160, 1250, 1350, 1450, 1560, 1680, 1810,
                       1990, 2180, 2390, 2620, 2880, 3160, 3470],
        TOWER_HITPOINTS: [1000, 1080, 1160, 1250, 1350, 1450, 1560, 1680, 1810,
                          1990, 2180, 2390, 2620, 2880, 3160, 3470],
    }

    def test_the_published_numbering_is_zero_to_six(self):
        self.assertEqual((NONE, CARD_DAMAGE, CARD_HITPOINTS, KING_DAMAGE,
                          KING_HITPOINTS, TOWER_DAMAGE, TOWER_HITPOINTS),
                         (0, 1, 2, 3, 4, 5, 6))
        self.assertTrue(is_card_mode(CARD_DAMAGE))
        self.assertTrue(is_card_mode(CARD_HITPOINTS))
        for mode in (NONE, KING_DAMAGE, KING_HITPOINTS, TOWER_DAMAGE,
                     TOWER_HITPOINTS):
            self.assertFalse(is_card_mode(mode), mode)

    def test_each_mode_has_its_pinned_curve(self):
        for mode, expected in self.MODE_CURVES.items():
            got = [scale(STANDARD, 1000, PackedLevel.from_level(level, COMMON),
                         mode, COMMON) for level in range(1, 17)]
            self.assertEqual(got, expected, mode)

    def test_at_level_11_the_modes_give_their_reference_values(self):
        level = PackedLevel.from_level(11, COMMON)
        self.assertEqual(scale(STANDARD, 1000, level, NONE, COMMON), 1000)
        self.assertEqual(scale(STANDARD, 1000, level, CARD_DAMAGE, COMMON), 2560)
        self.assertEqual(scale(STANDARD, 1000, level, CARD_HITPOINTS, COMMON), 2560)
        self.assertEqual(scale(STANDARD, 1000, level, KING_DAMAGE, COMMON), 2180)
        self.assertEqual(scale(STANDARD, 1000, level, KING_HITPOINTS, COMMON), 2010)
        self.assertEqual(scale(STANDARD, 1000, level, TOWER_DAMAGE, COMMON), 2180)
        self.assertEqual(scale(STANDARD, 1000, level, TOWER_HITPOINTS, COMMON), 2180)

    def test_the_reference_level_11_values(self):
        # LevelScalingTest.java's four tower assertions and the Knight's.
        level = PackedLevel.from_level(11, COMMON)
        self.assertEqual(scale(STANDARD, 79, level, CARD_DAMAGE, COMMON), 202)
        self.assertEqual(scale(STANDARD, 690, level, CARD_HITPOINTS, COMMON), 1766)
        self.assertEqual(scale(STANDARD, 1400, level, TOWER_HITPOINTS, COMMON), 3052)
        self.assertEqual(scale(STANDARD, 2400, level, KING_HITPOINTS, COMMON), 4824)
        self.assertEqual(scale(STANDARD, 50, level, TOWER_DAMAGE, COMMON), 109)
        self.assertEqual(scale(STANDARD, 50, level, KING_DAMAGE, COMMON), 109)

    def test_the_getters_name_the_mode(self):
        level = PackedLevel.from_level(11, COMMON)
        self.assertEqual(damage(STANDARD, 50, level, COMMON, True, False, None), 109)
        self.assertEqual(damage(STANDARD, 50, level, COMMON, False, True, None), 109)
        self.assertEqual(damage(STANDARD, 79, level, COMMON, False, False, None), 202)
        self.assertEqual(hitpoints(STANDARD, 2400, level, COMMON, True, False), 4824)
        self.assertEqual(hitpoints(STANDARD, 1400, level, COMMON, False, True), 3052)
        self.assertEqual(hitpoints(STANDARD, 690, level, COMMON, False, False), 1766)

    def test_a_damageless_card_falls_back_to_its_projectile(self):
        level = PackedLevel.from_level(11, COMMON)
        # Its own damage is non-zero: the projectile is not consulted.
        self.assertEqual(damage(STANDARD, 79, level, COMMON, False, False,
                                lambda: 45), 202)
        self.assertEqual(damage(STANDARD, 0, level, COMMON, False, False,
                                lambda: 45), 45)
        self.assertEqual(damage(STANDARD, 0, level, COMMON, False, False,
                                lambda: 0), 0)
        self.assertEqual(damage(STANDARD, 0, level, COMMON, False, False, None), 0)

    def test_below_the_first_level(self):
        below = PackedLevel.king(0, COMMON)
        self.assertEqual(PackedLevel.steps(below), -1)
        for mode in (KING_DAMAGE, KING_HITPOINTS, TOWER_DAMAGE, TOWER_HITPOINTS):
            self.assertEqual(scale(STANDARD, 1234, below, mode, COMMON), 1234,
                             mode)
        self.assertEqual(scale(STANDARD, 0, below, CARD_DAMAGE, COMMON), 0)
        with self.assertRaises(NotImplementedError):
            scale(STANDARD, 1234, below, CARD_DAMAGE, COMMON)

    def test_a_card_mode_without_a_rarity_returns_the_base(self):
        level = PackedLevel.from_level(11, COMMON)
        self.assertEqual(scale(STANDARD, 123, level, NONE, COMMON), 123)
        self.assertEqual(scale(STANDARD, 123, 0x200, CARD_DAMAGE, RARE), 123)
        self.assertEqual(scale(STANDARD, 123, level, CARD_DAMAGE, None), 123)

    def test_the_large_multiplier_path_matches_the_java_edges(self):
        self.assertEqual(LARGE_MULTIPLIER, 100000)
        self.assertEqual(scale(STANDARD, 1, 100, TOWER_HITPOINTS, COMMON), 11247)
        self.assertEqual(scale(STANDARD, 7, 100, KING_HITPOINTS, COMMON), 72711)
        self.assertEqual(scale(STANDARD, 1, 127, TOWER_HITPOINTS, COMMON), 147394)
        self.assertEqual(scale(STANDARD, 7, 127, KING_HITPOINTS, COMMON), 952751)
        # A signed low byte below zero takes no step.
        self.assertEqual(scale(STANDARD, 1400, 0x80, TOWER_HITPOINTS, COMMON), 1400)


class TowerCompoundingCurveTest(unittest.TestCase):
    """ScalingGlobals.STANDARD's compounding, level by level."""

    def test_king_hit_points(self):
        got = [scale(STANDARD, 2400, PackedLevel.from_level(level, COMMON),
                     KING_HITPOINTS, COMMON) for level in range(1, 17)]
        self.assertEqual(got, [2400, 2568, 2736, 2904, 3096, 3312, 3528, 3768,
                               4008, 4392, 4824, 5304, 5832, 6408, 7032, 7728])

    def test_king_damage(self):
        got = [scale(STANDARD, 50, PackedLevel.from_level(level, COMMON),
                     KING_DAMAGE, COMMON) for level in range(1, 17)]
        self.assertEqual(got, [50, 54, 58, 62, 67, 72, 78, 84, 90, 99, 109,
                               119, 131, 144, 158, 173])

    def test_princess_hit_points(self):
        got = [scale(STANDARD, 1400, PackedLevel.from_level(level, COMMON),
                     TOWER_HITPOINTS, COMMON) for level in range(1, 17)]
        self.assertEqual(got, [1400, 1512, 1624, 1750, 1890, 2030, 2184, 2352,
                               2534, 2786, 3052, 3346, 3668, 4032, 4424, 4858])

    def test_princess_damage(self):
        got = [scale(STANDARD, 50, PackedLevel.from_level(level, COMMON),
                     TOWER_DAMAGE, COMMON) for level in range(1, 17)]
        self.assertEqual(got, [50, 54, 58, 62, 67, 72, 78, 84, 90, 99, 109,
                               119, 131, 144, 158, 173])

    def test_the_cap_is_the_start_level_less_the_rarity(self):
        # Without a rarity the cap sits at the start level itself (Common).
        level = PackedLevel.from_level(11, COMMON)
        self.assertEqual(scale(STANDARD, 2400, level, KING_HITPOINTS, None), 4824)
        # A Rare tower reaches the cap two steps sooner.
        self.assertEqual(scale(STANDARD, 1400, 0x20A, TOWER_HITPOINTS, RARE), 3164)
        self.assertEqual(scale(STANDARD, 1400, PackedLevel.from_level(11, RARE),
                               TOWER_HITPOINTS, RARE), 2632)

    def test_a_king_level_of_zero_is_the_tower_base(self):
        below = PackedLevel.king(0, COMMON)
        self.assertEqual(scale(STANDARD, 2400, below, KING_HITPOINTS, COMMON), 2400)
        self.assertEqual(scale(STANDARD, 2400, below, KING_DAMAGE, COMMON), 2400)

    def test_the_generated_tower_curves_are_card_shaped_not_tower_shaped(self):
        # REPORT: the client's tower curve compounds a tenth like a card curve
        # (with one prestige dip at index 10), while scaling.py compounds 7% or
        # 8% for a tower.  Only the level-11 dip coincides.
        for name, base_value, mode in (("KingTower", 2400, KING_HITPOINTS),
                                       ("PrincessTower", 1400, TOWER_HITPOINTS)):
            client = CARDS[name]["hitpoints_per_level"]
            card_shaped = _reference_curve(base_value, COMMON, len(client),
                                           CARD_HITPOINTS)
            differing = [j for j, (a, b) in enumerate(zip(card_shaped, client))
                         if a != b]
            self.assertEqual(differing, [10], name)
            engine = [scale(STANDARD, base_value,
                            PackedLevel.from_level(level, COMMON), mode, COMMON)
                      for level in range(1, 17)]
            self.assertEqual(engine[10], client[10], name)   # 4824 / 3052
            self.assertNotEqual(engine[1], client[1], name)  # 2568 vs 2640
            self.assertNotEqual(engine[11], client[11], name)  # 5304 vs 6744
        self.assertEqual(CARDS["KingTower"]["hitpoints_per_level"][10], 4824)
        self.assertEqual(CARDS["PrincessTower"]["hitpoints_per_level"][10], 3052)


class ClientCurveTableTest(unittest.TestCase):
    """Every generated curve against the TOML row it is supposed to describe."""

    def _assert_report(self, records, pinned):
        seen = set()
        for (name, table_base, curve0, table_rarity, implied, bad,
             predicted, curve) in records:
            if bad:
                self.assertIn(name, pinned,
                              "%s disagrees with its battle table but is not in "
                              "the pinned report" % name)
                self.assertEqual(pinned[name],
                                 (table_base, curve0, table_rarity, implied), name)
                seen.add(name)
            else:
                self.assertNotIn(name, pinned,
                                 "%s now agrees with its battle table; remove it "
                                 "from the report" % name)
        self.assertEqual(seen, set(pinned))

    def test_the_card_damage_report_is_complete(self):
        records = list(_comparison(CARDS, TOML_CARDS, "damage", "Damage",
                                   CARD_DAMAGE))
        self.assertEqual(len(records), 63)
        self._assert_report(records, CARD_DAMAGE_DISAGREEMENTS)
        self.assertEqual(len(CARD_DAMAGE_DISAGREEMENTS), 44)

    def test_the_card_hitpoints_report_is_complete(self):
        records = list(_comparison(CARDS, TOML_CARDS, "hitpoints", "Hitpoints",
                                   CARD_HITPOINTS))
        self.assertEqual(len(records), 123)
        self._assert_report(records, CARD_HITPOINTS_DISAGREEMENTS)
        # 89 since 2026-12: IceSpirits now reads its shipped 84 (real game >
        # crforge; the curated 2023 row had 90).
        self.assertEqual(len(CARD_HITPOINTS_DISAGREEMENTS), 87)

    def test_the_projectile_damage_report_is_complete(self):
        records = list(_comparison(PROJECTILES, TOML_PROJECTILES, "damage",
                                   "Damage", CARD_DAMAGE))
        self.assertEqual(len(records), 56)
        self._assert_report(records, PROJECTILE_DAMAGE_DISAGREEMENTS)
        # 42 since 2026-12: the curated FireballSpell / LogProjectileRolling
        # rows now read their shipped 269 / 105 (were 325 / 240).
        self.assertEqual(len(PROJECTILE_DAMAGE_DISAGREEMENTS), 41)

    def test_every_curve_length_names_a_rarity(self):
        lengths = set()
        for row in list(CARDS.values()) + list(PROJECTILES.values()):
            for field in ("damage_per_level", "hitpoints_per_level"):
                curve = row.get(field)
                if curve:
                    lengths.add(len(curve))
        self.assertEqual(lengths, set(IMPLIED_RARITY))

    def test_a_known_agreement_row_reproduces_the_rule(self):
        row = CARDS["Knight"]
        battle = TOML_CARDS["Knight"]
        self.assertEqual(row["rarity"], battle["Rarity"])
        self.assertEqual(_table_base(battle, "Damage"), 79)
        self.assertEqual(row["damage"], 79)
        predicted = _reference_curve(79, COMMON,
                                     len(row["damage_per_level"]), CARD_DAMAGE)
        self.assertEqual(predicted, row["damage_per_level"])
        self.assertEqual(_table_base(battle, "Hitpoints"), 690)
        self.assertEqual(row["hitpoints"], 690)
        self.assertEqual(_reference_curve(690, COMMON,
                                          len(row["hitpoints_per_level"]),
                                          CARD_HITPOINTS),
                         row["hitpoints_per_level"])

    def test_shape_only_departures_are_reported(self):
        records = {}
        for key, recs in (("card damage", _comparison(CARDS, TOML_CARDS,
                                                       "damage", "Damage",
                                                       CARD_DAMAGE)),
                          ("card hitpoints", _comparison(CARDS, TOML_CARDS,
                                                          "hitpoints", "Hitpoints",
                                                          CARD_HITPOINTS)),
                          ("projectile damage", _comparison(
                              PROJECTILES, TOML_PROJECTILES, "damage",
                              "Damage", CARD_DAMAGE))):
            for record in recs:
                records[(record[0], key.split()[0], "damage"
                         if key.endswith("damage") else "hitpoints")] = record
        found = {}
        for key, (name, table_base, curve0, table_rarity, implied, bad,
                  predicted, curve) in records.items():
            if bad and table_rarity == implied and abs(table_base - curve0) <= 1:
                found[key] = {i: (predicted[i], curve[i]) for i in bad}
        self.assertEqual(found, SHAPE_ONLY_DISAGREEMENTS)

    def test_the_battle_tables_carry_the_tower_projectile_modes(self):
        # PROJECTILE.*.DamageScalingMode: the king's and princess's shots use
        # modes 3 and 5, and the generated rows carry the mapped numbers.
        self.assertEqual(TOML_PROJECTILES["KingProjectile"]["DamageScalingMode"],
                         "KingTower")
        self.assertEqual(TOML_PROJECTILES["TowerPrincessProjectile"]
                         ["DamageScalingMode"], "PrincessTower")
        self.assertEqual(PROJECTILES["KingProjectile"].get("damage_mode"), KING_DAMAGE)
        self.assertEqual(PROJECTILES["TowerPrincessProjectile"].get("damage_mode"),
                         TOWER_DAMAGE)


class RarityLabelTest(unittest.TestCase):
    """The generated row's rarity is often the table's Common, not the curve's."""

    @staticmethod
    def _mislabelled(source, field):
        wrong = []
        for name, row in source.items():
            curve = row.get(field)
            if curve and len(curve) in IMPLIED_RARITY:
                implied = IMPLIED_RARITY[len(curve)].name
                if row.get("rarity") != implied:
                    wrong.append((name, row.get("rarity"), implied))
        return wrong

    def test_the_damage_curve_still_names_48_more_rarities(self):
        wrong = self._mislabelled(CARDS, "damage_per_level")
        self.assertEqual(len(wrong), 48)
        for name, declared, implied in (
                ("Miner", "Common", "Legendary"),
                ("MegaKnight", "Common", "Legendary"),
                ("Valkyrie", "Common", "Rare"),
                ("Golem", "Common", "Epic"),
                ("GoldenKnight", "Common", "Champion")):
            self.assertIn((name, declared, implied), wrong)

    def test_the_hit_point_curve_names_92_same_mislabels(self):
        # REPORT only: the hit-point curves name 92 rows whose generated rarity
        # is still the table's Common.  The projectile rows are not counted
        # here: their generated rarity is regenerated from the client
        # catalogue, while PROJECTILE_DAMAGE_DISAGREEMENTS covers the
        # table-vs-curve split.
        self.assertEqual(len(self._mislabelled(CARDS, "hitpoints_per_level")), 92)


if __name__ == "__main__":
    unittest.main()
