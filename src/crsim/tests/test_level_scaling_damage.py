# Card level -> damage, for troops and spells, measured on the engine.
#
# Every assertion below is the *measured current behaviour* of crsim in this
# working tree, matching the convention of test_card_mechanics.py and
# test_spell_troop_damage.py. `_rarity` follows each row's declared `rarity`
# column - the value crforge's own tables carry - and not the client card
# catalogue's rarity. The recorded replays are crforge's output and scale a
# LavaHound with the Common table (5721 HP at level 16; the client rarity gives
# 1692 and broke the replay at tick 289), so the declaration is authoritative:
# Common for most CHARACTER rows (Knight, Miner, Bowler, LavaHound, MegaKnight)
# and for the SPELLS rows. The projectile rows take the TOML battle table's
# Rarity column - Common for most of them, including BowlerProjectile and
# LavaHoundProjectile after the projectile authority moved to TOML, and
# Rare/Epic/Legendary/Champion where that row declares it. A regression shows
# up here as a measured curve that differs from the proper curve for the
# declared rarity.
#
# The rule (scaling.py, ported from crforge PackedLevel/RarityTable/
# LevelScaling):
#   * `Battle` levels are absolute levels on the shared 1..16 scale, not the
#     level printed on the card. A rarity's first level is relative_level + 1:
#     Common 1, Rare 3, Epic 6, Legendary 9, Champion 11, and every rarity's
#     last level is 16.
#   * `PackedLevel.from_level(level, rarity)` packs that absolute level as
#     (relative_level << 8) | steps, steps = level - 1 - relative_level floored
#     at 0.
#   * `scale(..., CARD_DAMAGE, rarity)` multiplies the base by
#     rarity.multiplier(steps - 1) / 100, with steps 0 returning the base.
#     Past the printed table the multiplier keeps compounding 10% per step.
#
# So the shipped `damage_per_level` arrays are indexed by steps, not by the
# absolute level: their length is the rarity's level count + 3 (Common 19,
# Rare 17, Epic 14, Legendary 11, Champion 9). That length is the reliable
# rarity fingerprint in the data, but `_rarity` deliberately follows the
# declared column instead: the CHARACTER table declares "Common" for 48 rows
# whose client curve implies a higher rarity (see
# test_the_declared_rarity_of_48_card_rows_is_wrong). The TOML projectile
# authority left two generated client curves stale as well: BowlerProjectile
# and LavaHoundProjectile still start at 180 and 45 while their rows carry 113
# and 28.
#
# Measured at 50 ms ticks. Troop damage is the first HP drop on a frozen,
# disarmed target one tile away; spell damage is the HP lost by a frozen target
# under the blast. The card level is passed through `Battle(levels=...)` and,
# where stated, `card_levels=`.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, HOG_CYCLE_2_8, Projectile, Unit, _rarity, _stat
from crsim.card_data import CARDS as CURATED
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS, resolve
from crsim.combat import crown_tower_damage
from crsim.scaling import (
    CARD_DAMAGE, CHAMPION, COMMON, EPIC, LEGENDARY, PUBLISHED, RARE,
    PackedLevel, STANDARD, scale,
)

# The measured checkpoints are 1/5/9/11/16; 14 is an extra late sample between
# the level 11 checkpoint and the level 16 maximum.
LEVELS = (1, 5, 9, 11, 14, 16)
# length(damage_per_level) -> the rarity the curve belongs to.
LENGTH_RARITY = {19: COMMON, 17: RARE, 14: EPIC, 11: LEGENDARY, 9: CHAMPION}
# The client card catalogue's rarity (src/crsim/data/legacy/gamedata.json,
# "items"."spells"), recorded here as the reference the recordings disagree
# with. `_rarity` deliberately does not use it; see the header.
CLIENT_RARITY = {"Knight": COMMON, "Musketeer": RARE, "Bowler": EPIC,
                 "LavaHound": LEGENDARY, "Miner": LEGENDARY,
                 "Zap": COMMON, "Arrows": COMMON, "Fireball": RARE,
                 "Lightning": EPIC, "Log": LEGENDARY}

FREEZE_MS = 200000
TICKS = 250


# -- probes ------------------------------------------------------------------

def _spawn(battle, side, card, x, y, level=None, wait_ms=0):
    battle._spawn(side, card, x, y, level=level, wait_ms=wait_ms)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _disarm(unit):
    """Stops a unit moving, attacking or targeting without removing it."""
    unit.entity.movement_active = False
    unit.entity.movement_component = False
    unit.attack_forbidden = True
    unit.target.targeting_component_active = False
    unit.target.movement_component_active = False
    unit.entity.state = S.STANDING


def _troop_damage(card, level, target_card="Cannon", offset=900, king_level=11):
    """The first HP a lone frozen target loses to one hit of ``card``."""
    battle = Battle(decks=((card,) * 8, (card,) * 8), levels=(level, level),
                    king_levels=(king_level, king_level))
    attacker = _spawn(battle, 0, card, 9000, 16000, level=level)
    target = _spawn(battle, 1, target_card, 9000, 16000 + offset, level=11)
    _disarm(target)
    target.life_time = 0
    target.decay_step = 0
    target.hp.decay_step = 0
    target.hp.hit_points = 2000000
    before = target.hp.hit_points
    for _ in range(TICKS):
        battle.step()
        _disarm(target)
        if target.hp.hit_points != before:
            return attacker, before - target.hp.hit_points
    raise AssertionError("%s never hit %s" % (card, target_card))


def _spell_damage(card, level, king_level=11):
    """The HP a frozen target loses to ``card`` cast on top of it."""
    battle = Battle(decks=((card,) * 8, (card,) * 8), levels=(level, level),
                    king_levels=(king_level, king_level))
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    target = _spawn(battle, 1, "Giant", 9000, 16000, level=11, wait_ms=FREEZE_MS)
    before = target.hp.hit_points
    if not battle.play_card(0, card, 9000, 16000):
        raise AssertionError("play_card refused %r" % (card,))
    for _ in range(TICKS):
        battle.step()
    return before - target.hp.hit_points


def _curve(probe, card, **kwargs):
    values = []
    for level in LEVELS:
        result = probe(card, level, **kwargs)
        values.append(result[1] if isinstance(result, tuple) else result)
    return values


def _proper(base, level, rarity):
    """The damage the reference rule gives at the absolute level."""
    return _stat(base, level, rarity, CARD_DAMAGE)


def _proper_curve(base, rarity):
    return [_proper(base, level, rarity) for level in LEVELS]


def _strictly_increasing(values):
    return all(a < b for a, b in zip(values, values[1:]))


# -- 1. the packed level and the real-game ranges ---------------------------

class RarityRangeTest(unittest.TestCase):
    """scaling.py's RarityTable: where each rarity's levels start and stop."""

    def test_the_real_game_ranges_per_rarity(self):
        # relative_level is the number of levels below the rarity's first level.
        # Printed levels are 1..level_count; on the shared 1..16 scale they are
        # first_level..16. Every rarity's last level is 16 (RarityTable.java).
        expected = {
            "Common": (0, 16, 1, 16),
            "Rare": (2, 14, 3, 16),
            "Epic": (5, 11, 6, 16),
            "Legendary": (8, 8, 9, 16),
            "Champion": (10, 6, 11, 16),
            "Experimental": (8, 8, 9, 16),
        }
        for table in PUBLISHED:
            relative, count, first, last = expected[table.name]
            self.assertEqual(table.relative_level, relative, table.name)
            self.assertEqual(table.level_count, count, table.name)
            self.assertEqual(table.first_level(), first, table.name)
            self.assertEqual(table.first_level() + table.level_count - 1, last)

    def test_an_absolute_level_packs_to_the_raritys_steps(self):
        # PackedLevel.java: pack(level - 1, rarity); the low byte is the steps
        # above the rarity's first level, the high byte the relative level.
        self.assertEqual(PackedLevel.from_level(11, COMMON), 10)     # 10 steps
        self.assertEqual(PackedLevel.from_level(11, RARE), 0x208)    # 8 steps
        self.assertEqual(PackedLevel.from_level(11, EPIC), 0x505)    # 5 steps
        self.assertEqual(PackedLevel.from_level(11, LEGENDARY), 0x802)
        self.assertEqual(PackedLevel.from_level(11, CHAMPION), 0xA00)
        for table in PUBLISHED:
            first = table.first_level()
            self.assertEqual(PackedLevel.steps(PackedLevel.from_level(first, table)), 0)
            self.assertEqual(PackedLevel.steps(PackedLevel.from_level(16, table)),
                             16 - first)
            self.assertEqual(PackedLevel.level(PackedLevel.from_level(11, table)), 11)

    def test_a_level_below_the_first_is_floored(self):
        # The docstring: "a card below its rarity's first level is scaled as if
        # it stood on it", so Rare 1 and 2 are the Rare base, Legendary 1..8 the
        # Legendary base.
        for level in (1, 2):
            self.assertEqual(PackedLevel.from_level(level, RARE),
                             PackedLevel.from_level(3, RARE))
        for level in range(1, 9):
            self.assertEqual(PackedLevel.steps(PackedLevel.from_level(level, LEGENDARY)), 0)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(1, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 1000)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(9, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 1000)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(10, LEGENDARY),
                               CARD_DAMAGE, LEGENDARY), 1100)

    def test_above_the_last_level_the_table_keeps_compounding(self):
        # RarityTable.multiplier: past the printed entries 100 is compounded by
        # a tenth per step. No error, no cap.
        self.assertEqual(COMMON.multiplier(15), 450)
        self.assertEqual(COMMON.multiplier(18), 600)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(17, COMMON),
                               CARD_DAMAGE, COMMON), 4500)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(20, COMMON),
                               CARD_DAMAGE, COMMON), 6000)
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(17, RARE),
                               CARD_DAMAGE, RARE), 3720)
        # 21 on a Rare is 18 steps: index 17 is already past the 17-entry table.
        self.assertEqual(scale(STANDARD, 1000, PackedLevel.from_level(21, RARE),
                               CARD_DAMAGE, RARE), 5420)

    def test_the_low_byte_wraps_above_256_steps(self):
        # steps are (high + signed low byte - relative) & 0xFF, so level 257
        # packs as level 2, 258 as level 3. Real levels stop at 16; this only
        # pins the representation's limit.
        self.assertEqual(PackedLevel.from_level(257, COMMON), 1)
        self.assertEqual(PackedLevel.level(PackedLevel.from_level(257, COMMON)), 2)
        self.assertEqual(PackedLevel.level(PackedLevel.from_level(258, COMMON)), 3)

    def test_a_level_below_one_is_refused(self):
        for table in PUBLISHED:
            with self.assertRaises(ValueError):
                PackedLevel.from_level(0, table)

    def test_the_printed_curve_length_names_the_rarity(self):
        # 19/17/14/11/9 = level_count + 3 for Common/Rare/Epic/Legendary/Champion.
        for table in PUBLISHED:
            self.assertEqual(table.level_count + 3,
                             {0: 19, 2: 17, 5: 14, 8: 11, 10: 9}[table.relative_level])
        self.assertEqual(len(CURATED["Knight"]["damage_per_level"]), 19)
        self.assertEqual(len(PROJECTILES["MusketeerProjectile"]["damage_per_level"]), 19)
        self.assertEqual(len(PROJECTILES["BowlerProjectile"]["damage_per_level"]), 14)
        self.assertEqual(len(PROJECTILES["LavaHoundProjectile"]["damage_per_level"]), 11)


# -- 2. the shipped damage curve reproduces the reference rule --------------

class ShippedCurveTest(unittest.TestCase):
    """scale() at the rarity's own levels reproduces the shipped curves, and the
    TOML projectile overrides move the two whose client curves are stale."""

    def test_the_scaling_rule_reproduces_the_published_curves(self):
        # These rows' base equals their damage_per_level[0], so entry j is the
        # value at steps j, i.e. absolute level j + relative + 1. Allowing the
        # one-unit integer-rounding differences the shipped game data carries.
        cases = [
            ("Knight", 79, COMMON, CARDS),
            ("HogRider", 124, COMMON, CARDS),
            ("MusketeerProjectile", 85, COMMON, PROJECTILES),
        ]
        for name, base, rarity, table in cases:
            row = table[name]
            self.assertEqual(row["damage"], base, name)
            self.assertEqual(LENGTH_RARITY[len(row["damage_per_level"])], rarity, name)
            for j, published in enumerate(row["damage_per_level"]):
                level = j + rarity.relative_level + 1
                self.assertLessEqual(
                    abs(_stat(base, level, rarity, CARD_DAMAGE) - published), 1,
                    "%s at steps %d: level %d" % (name, j, level))
        # BowlerProjectile and LavaHoundProjectile are excluded here: their
        # TOML bases (113/28) no longer equal their generated curves' first
        # entries (180/45). test_the_toml_projectile_authority_moves_two_curves
        # pins the new ones.

    def test_the_toml_projectile_authority_moves_two_curves(self):
        # The projectile authority is the TOML battle table, so these rows now
        # carry a Common Rarity and the table's base while the generated client
        # curves still start on the old Epic/Legendary numbers. The engine walks
        # the TOML base and Rarity, not the stale curve.
        expected = {
            "BowlerProjectile": (113, [113, 164, 239, 289, 383, 462]),
            "LavaHoundProjectile": (28, [28, 40, 59, 71, 94, 114]),
        }
        for name, (base, curve) in expected.items():
            row = PROJECTILES[name]
            self.assertEqual(row["damage"], base, name)
            self.assertEqual(row["rarity"], "Common", name)
            self.assertGreater(row["damage_per_level"][0], base, name)
            self.assertEqual([_stat(base, level, COMMON, CARD_DAMAGE)
                              for level in LEVELS], curve, name)

    def test_the_declared_rarity_of_48_card_rows_is_wrong(self):
        # BUG (data, tools/generate_card_data.py): the CHARACTER table's Rarity
        # column is "Common" for every row, so every non-curated row is declared
        # Common even when its own damage curve is Rare/Epic/Legendary/Champion.
        # `_rarity` follows that declaration on purpose (the recordings are
        # crforge's output and agree with it), so 48 rows disagree with their
        # curve while the client catalogue would call them higher rarities.
        wrong = []
        for name, row in CARDS.items():
            curve = row.get("damage_per_level")
            if not curve:
                continue
            implied = LENGTH_RARITY[len(curve)]
            if row.get("rarity") != implied.name:
                wrong.append((name, row.get("rarity"), implied.name))
        self.assertEqual(len(wrong), 48)
        self.assertIn(("Miner", "Common", "Legendary"), wrong)
        self.assertIn(("MegaKnight", "Common", "Legendary"), wrong)
        self.assertIn(("Valkyrie", "Common", "Rare"), wrong)
        self.assertIn(("Golem", "Common", "Epic"), wrong)
        self.assertIn(("GoldenKnight", "Common", "Champion"), wrong)
        # The projectile rows use the TOML table's Rarity column, and `_rarity`
        # follows it for every row - including the two whose stale client curves
        # still imply Epic/Legendary.
        for name, row in PROJECTILES.items():
            declared = row.get("rarity")
            if declared:
                self.assertEqual(_rarity(name).name, declared, name)
        self.assertEqual(PROJECTILES["MusketeerProjectile"]["rarity"], "Common")
        self.assertEqual(PROJECTILES["BowlerProjectile"]["rarity"], "Common")
        self.assertEqual(PROJECTILES["LavaHoundProjectile"]["rarity"], "Common")
        # Since 2026-12 the card spell rows declare the shipped tables' Common
        # (real game > crforge; they used to carry no rarity and fall back).
        self.assertEqual(SPELLS["Zap"]["rarity"], "Common")


# -- 3. troop damage -------------------------------------------------------

class TroopDamageCurveTest(unittest.TestCase):
    """A melee troop's hit is Unit.damage, scaled at its card level."""

    def test_the_knight_curve(self):
        curve = _curve(_troop_damage, "Knight")
        self.assertEqual(curve, [79, 115, 167, 202, 267, 323])
        self.assertTrue(_strictly_increasing(curve))
        # Knight is Common, so the measured curve is already the correct one.
        self.assertEqual(curve, _proper_curve(79, COMMON))

    def test_the_miner_curve_is_scaled_as_declared_common(self):
        curve = _curve(_troop_damage, "Miner")
        self.assertEqual(curve, [76, 110, 161, 194, 257, 310])
        self.assertTrue(_strictly_increasing(curve))
        # The Miner row declares Common (crforge's CHARACTER table is Common for
        # every row, even though the client catalogue calls the Miner Legendary).
        # The recordings agree with the declaration, so this is intentional.
        self.assertEqual(_rarity("Miner").name, "Common")
        self.assertEqual(curve, _proper_curve(76, COMMON))
        # The client-catalogue Legendary curve is flat through level 9.
        self.assertEqual(_proper_curve(76, LEGENDARY), [76, 76, 76, 91, 121, 146])
        self.assertNotEqual(curve, _proper_curve(76, LEGENDARY))

    def test_a_card_level_overrides_the_side_level(self):
        # battle.py:612-614: card_levels wins over the side's default level.
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(1, 1),
                        card_levels=({"Knight": 16}, {}))
        unit = _spawn(battle, 0, "Knight", 9000, 16000)
        self.assertEqual(battle._level(0, "Knight"), 16)
        self.assertEqual(unit.damage, 323)
        self.assertEqual(battle._level(1, "Knight"), 1)   # falls back to the side

    def test_the_side_level_is_the_fallback(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(16, 16))
        unit = _spawn(battle, 0, "Knight", 9000, 16000)
        self.assertEqual(unit.damage, 323)

    def test_a_champion_row_is_scaled_as_champion(self):
        # _rarity handles Champion, so a Champion row takes the Champion steps:
        # level 16 is 6 steps, 160% of the 3800 base.
        battle = Battle(decks=(("MegaMonk",) * 8, ("MegaMonk",) * 8), levels=(16, 16))
        unit = _spawn(battle, 0, "MegaMonk", 9000, 16000)
        self.assertEqual(_rarity("MegaMonk").name, "Champion")
        self.assertEqual(unit.hp.maximum, 6080)                  # 3800 * 160%
        self.assertEqual(_stat(3800, 16, CHAMPION, 2), 6080)     # 3800 * 160%
        # The pre-fix Common fallback gave 15 steps (409%) instead.
        self.assertEqual(_stat(3800, 16, COMMON, 2), 15542)


# -- 4. troop projectiles ---------------------------------------------------

class TroopProjectileCurveTest(unittest.TestCase):
    """A projectile troop's hit is the projectile row, scaled at the troop's level."""

    def test_the_musketeer_curve_is_scaled_as_shipped_common(self):
        curve = _curve(_troop_damage, "Musketeer")
        self.assertEqual(curve, [85, 124, 180, 217, 288, 347])
        self.assertTrue(_strictly_increasing(curve))
        # Recorded real games show 347 at level 16 (docs/AI.md).
        self.assertEqual(PROJECTILES["MusketeerProjectile"]["rarity"], "Common")
        self.assertEqual(curve, _proper_curve(85, COMMON))

    def test_the_bowler_curve_is_scaled_as_declared_common(self):
        curve = _curve(_troop_damage, "Bowler")
        self.assertEqual(curve, [113, 164, 239, 289, 383, 462])
        self.assertTrue(_strictly_increasing(curve))
        # The projectile authority is the TOML row: base 113, Rarity Common.
        # The generated client curve still starts at its old Epic 180.
        self.assertEqual(PROJECTILES["BowlerProjectile"]["damage"], 113)
        self.assertEqual(PROJECTILES["BowlerProjectile"]["rarity"], "Common")
        self.assertEqual(curve, _proper_curve(113, COMMON))

    def test_the_lava_hound_and_its_projectile_are_both_common(self):
        # The LavaHound CHARACTER row still declares Common in crforge's tables,
        # and the checked-in recordings agree: at level 16 its HP is 5721 (the
        # Common curve), not the 1692 the client catalogue's Legendary rarity
        # gives (that broke the replay from tick 289).
        self.assertEqual(_rarity("LavaHound").name, "Common")
        self.assertEqual(_stat(CARDS["LavaHound"]["hitpoints"], 16,
                               _rarity("LavaHound"), 2), 5721)
        # Its projectile authority is the TOML row too: base 28, Rarity Common.
        # The generated client curve still starts at its old Legendary 45, and
        # the engine ignores it. At level 16 the measured 114 is the recorded
        # tower loss, so it agrees with the replay.
        curve = _curve(_troop_damage, "LavaHound")
        self.assertEqual(curve, [28, 40, 59, 71, 94, 114])
        self.assertTrue(_strictly_increasing(curve))
        self.assertEqual(PROJECTILES["LavaHoundProjectile"]["damage"], 28)
        self.assertEqual(PROJECTILES["LavaHoundProjectile"]["rarity"], "Common")
        self.assertEqual(curve, _proper_curve(28, COMMON))

    def test_a_troop_projectile_uses_the_troops_level_not_the_kings(self):
        # Projectile.__init__ reads owner.level; for a troop the owner is the
        # troop, so this path is right. Level 11 gives 217.
        battle = Battle(decks=(("Musketeer",) * 8, ("Musketeer",) * 8),
                        levels=(11, 11), king_levels=(1, 1))
        unit = _spawn(battle, 0, "Musketeer", 9000, 16000, level=11)
        projectile = Projectile(battle._new_id(), unit, "MusketeerProjectile",
                                9000, 16000, 9000, 17000)
        self.assertEqual(projectile.damage, 217)   # level 11, the troop's


# -- 5. area damage on landing and on death ---------------------------------

class AreaDamageCurveTest(unittest.TestCase):
    """Landing and death area effects use the unit's already-scaled damage."""

    def test_the_mega_knights_landing_blast_scales_with_the_card_level(self):
        # battle.py:1098-1103 deals unit.damage (scaled at the card's level) as
        # the spawn-pushback/area damage when the deploy timer ends.
        curve = [_troop_damage("MegaKnight", level, target_card="Giant",
                               offset=400)[1] for level in LEVELS]
        self.assertEqual(curve, [105, 153, 222, 268, 355, 429])
        self.assertTrue(_strictly_increasing(curve))
        # The blast is exactly the unit's own scaled damage, at the rarity the
        # engine resolves for the row (Common, as crforge's tables declare).
        self.assertEqual(curve, [_stat(105, level, _rarity("MegaKnight"), CARD_DAMAGE)
                                 for level in LEVELS])

    def test_death_spawns_inherit_the_parents_level(self):
        # battle.py:855-864: _queue_children passes unit.level to the child.
        battle = Battle(decks=(("LavaHound",) * 8, ("LavaHound",) * 8), levels=(16, 16))
        hound = _spawn(battle, 0, "LavaHound", 9000, 16000, level=16)
        battle.on_death(hound)
        battle._tick_spawns()
        pups = [u for u in battle.units if u.card == "LavaPups"]
        self.assertEqual(len(pups), 6)
        self.assertTrue(all(u.level == 16 for u in pups))
        # The child's hit points are the child row scaled at the inherited
        # level (the row declares Common).
        expected = _stat(CARDS["LavaPups"]["hitpoints"], 16, COMMON, 2)
        self.assertTrue(all(u.hp.maximum == expected for u in pups))
        self.assertNotEqual(expected, CARDS["LavaPups"]["hitpoints"])

    def test_crown_tower_damage_is_taken_from_the_scaled_damage(self):
        # combat.py:341 holds no level of its own: it applies the percentage to
        # whatever damage it is given, and every caller passes the already
        # scaled number. A Zap takes its own level-scaled damage times 25% (the
        # shipped -75 share since 2026-12, Supercell June 2026: 48 at level
        # 11; was the 2023 -70).
        for level, spell_damage in zip(LEVELS, [75, 109, 159, 192, 254, 306]):
            battle = Battle(decks=(("Zap",) * 8, ("Zap",) * 8), levels=(level, level))
            tower = [u for u in battle.units if u.side == 1 and u.slot == "left"][0]
            battle.sides[0].elixir = 100000
            battle.sides[0].hand.slots[0] = battle._deck_index(0, "Zap")
            before = tower.hp.hit_points
            self.assertTrue(battle.play_card(0, "Zap", tower.entity.x, tower.entity.y))
            for _ in range(5):
                battle.step()
            self.assertEqual(before - tower.hp.hit_points,
                             crown_tower_damage(-75, spell_damage), level)
        # The Miner's crown-tower percentage is the shipped -80, as in recorded real
        # games (docs/AI.md): his 76 hit at level 1 deals 16.
        self.assertEqual(CARDS["Miner"]["crown_tower_damage_percent"], -80)
        battle = Battle(decks=(("Miner",) * 8, ("Miner",) * 8), levels=(1, 1))
        tower = [u for u in battle.units if u.side == 1 and u.slot == "left"][0]
        miner = _spawn(battle, 0, "Miner", tower.entity.x, tower.entity.y + 1200, level=1)
        before = tower.hp.hit_points
        for _ in range(TICKS):
            battle.step()
            if tower.hp.hit_points != before:
                break
        self.assertEqual(before - tower.hp.hit_points, 16)
        self.assertEqual(miner.damage, 76)
        self.assertEqual(crown_tower_damage(-80, 76), 16)


# -- 6. instant spells ------------------------------------------------------

class InstantSpellDamageCurveTest(unittest.TestCase):
    """_tick_spells (battle.py:1171-1211) scales the SPELLS row at the card level."""

    def test_the_zap_curve(self):
        curve = _curve(_spell_damage, "Zap")
        self.assertEqual(curve, [75, 109, 159, 192, 254, 306])
        self.assertTrue(_strictly_increasing(curve))
        self.assertEqual(curve, _proper_curve(75, COMMON))   # Zap is Common

    def test_the_lightning_curve_is_scaled_as_declared_common(self):
        # Re-pinned 2026-12 (real game > crforge): the shipped Common 413 row
        # (wiki 1057 at level 11); the 2023 row was 660 (1689).
        curve = _curve(_spell_damage, "Lightning")
        self.assertEqual(curve, [413, 602, 875, 1057, 1400, 1689])
        self.assertTrue(_strictly_increasing(curve))
        # crforge's tables declare the spell rows Common; the client catalogue
        # calls Lightning Epic. The declaration is authoritative because the
        # recordings are crforge's output, so no flat Epic start.
        self.assertEqual(_rarity("Lightning").name, "Common")
        self.assertEqual(curve, _proper_curve(413, COMMON))
        # The 2023 row's Epic reading would be flat through level 9.
        self.assertEqual(_proper_curve(660, EPIC), [660, 660, 877, 1056, 1399, 1689])
        self.assertNotEqual(curve, _proper_curve(413, EPIC))


# -- 7. projectile spells ---------------------------------------------------

class ProjectileSpellDamageCurveTest(unittest.TestCase):
    """_spawn (battle.py:1213-1246) scales the spell row at the card level."""

    def test_the_fireball_curve_is_scaled_as_declared_common(self):
        curve = _curve(_spell_damage, "Fireball")
        # Re-pinned 2026-12-01 (269 -> 325 at side level 1): a played card never
        # goes below its real rarity's first level (Fireball Rare: 3), so level 1
        # plays level 3 (scaling.card_level_floor); the Common curve is unchanged.
        self.assertEqual(curve, [325, 392, 570, 688, 911, 1100])
        self.assertTrue(_strictly_increasing(curve))
        # crforge declares the spell rows Common; the client catalogue says Rare.
        self.assertEqual(_rarity("Fireball").name, "Common")
        self.assertEqual(curve, [_proper(269, max(level, 3), COMMON) for level in LEVELS])
        # The client-catalogue Rare curve is flat through level 3.
        self.assertEqual(_proper_curve(269, RARE), [269, 325, 473, 570, 755, 911])
        self.assertNotEqual(curve, _proper_curve(269, RARE))

    def test_the_log_curve_is_scaled_as_declared_common(self):
        # Re-pinned 2026-12 (real game > crforge): the shipped Common 105 row
        # (Supercell 268 at level 11); the 2023 row was 240 (614).
        curve = _curve(_spell_damage, "Log")
        # The Log is Legendary, so it plays at level 9 at least
        # (card_level_floor, main 0fedb94): side levels 1 and 5 read 222.
        self.assertEqual(curve, [222, 222, 222, 268, 355, 429])
        self.assertTrue(_strictly_increasing(curve[2:]))
        # crforge declares the spell rows Common; the client catalogue says
        # Legendary.
        self.assertEqual(_rarity("Log").name, "Common")
        self.assertEqual(curve, [_proper(105, max(level, 9), COMMON) for level in LEVELS])
        self.assertEqual(_proper_curve(240, LEGENDARY), [240, 240, 240, 290, 384, 463])
        self.assertNotEqual(curve, _proper_curve(240, LEGENDARY))

    def test_the_arrows_curve_is_already_common(self):
        # Three waves of the ArrowsSpell row (SPELLS["Arrows"]["waves"] == 3).
        curve = _curve(_spell_damage, "Arrows")
        self.assertEqual(curve, [144, 210, 303, 366, 486, 588])
        self.assertTrue(_strictly_increasing(curve))
        self.assertEqual(curve, [3 * value for value in _proper_curve(48, COMMON)])


# -- 8. the deck's projectile-row spells use the card level ------------------

class CardLevelDrivenSpellTest(unittest.TestCase):
    """The deck's Fireball and Log are played through their projectile rows, and
    _spawn now passes the card's own level and rarity - not the king's."""

    def test_the_default_deck_plays_the_projectile_row_spells(self):
        self.assertIn("FireballSpell", HOG_CYCLE_2_8)
        self.assertIn("LogProjectileRolling", HOG_CYCLE_2_8)
        # Neither has a SPELLS row, so _spawn's damage override is the scaling
        # source; it passes the card level and rarity explicitly.
        self.assertNotIn("FireballSpell", SPELLS)
        self.assertNotIn("LogProjectileRolling", SPELLS)

    def test_the_fireball_spell_scales_with_the_card_level(self):
        # Re-pinned 2026-12 (real game > crforge): the curated row reads the
        # shipped Common 269 (was the 2023 Rare 325: 325/393/572/689/913/1101).
        # Side level 1 is floored at the Rare card's first level 3 (main 0fedb94).
        curve = _curve(_spell_damage, "FireballSpell")
        self.assertEqual(curve, [325, 392, 570, 688, 911, 1100])
        self.assertTrue(_strictly_increasing(curve))
        self.assertEqual(curve, [_proper(269, max(level, 3), COMMON) for level in LEVELS])
        # The king's level no longer moves it: every king level gives the card's
        # level-11 value.
        kings = [_spell_damage("FireballSpell", 11, king_level=level)
                 for level in (1, 5, 11, 16)]
        self.assertEqual(kings, [688, 688, 688, 688])

    def test_the_log_projectile_rolling_scales_with_the_card_level(self):
        # Re-pinned 2026-12 (real game > crforge): the curated row reads the
        # shipped Common 105 (was the 2023 Legendary 240: 240/240/240/290/384/463).
        # Side levels 1 and 5 are floored at the Legendary card's first level 9
        # (main 0fedb94).
        curve = _curve(_spell_damage, "LogProjectileRolling")
        self.assertEqual(curve, [222, 222, 222, 268, 355, 429])
        self.assertTrue(_strictly_increasing(curve[2:]))
        self.assertEqual(PROJECTILES["LogProjectileRolling"]["rarity"], "Common")
        self.assertEqual(curve, [_proper(105, max(level, 9), _rarity("LogProjectileRolling"))
                                 for level in LEVELS])
        kings = [_spell_damage("LogProjectileRolling", 11, king_level=level)
                 for level in (1, 5, 11, 16)]
        self.assertEqual(kings, [268, 268, 268, 268])


# -- 9. every damage row moves with the level ------------------------------

class EveryDamageRowTest(unittest.TestCase):
    """No damage row is constant in level, for all troops, projectiles and spells."""

    def test_every_troop_row_scales_with_the_level(self):
        battle = Battle()
        checked = 0
        for name, row in CARDS.items():
            if (row.get("damage") or 0) <= 0:
                continue
            unit = Unit(battle, 0, 0, "troop", 9000, 16000, name, level=1)
            low = unit.damage
            unit = Unit(battle, 0, 0, "troop", 9000, 16000, name, level=16)
            high = unit.damage
            self.assertGreater(high, low, name)
            checked += 1
        self.assertGreater(checked, 90)

    def test_every_projectile_row_scales_with_the_level(self):
        class _Owner:
            side = 0

        checked = 0
        for name, row in PROJECTILES.items():
            if (row.get("damage") or 0) < 2:
                continue
            low_owner, high_owner = _Owner(), _Owner()
            low_owner.level, high_owner.level = 1, 16
            low = Projectile(0, low_owner, name, 0, 0, 0, 0).damage
            high = Projectile(0, high_owner, name, 0, 0, 0, 0).damage
            self.assertGreater(high, low, name)
            checked += 1
        self.assertGreater(checked, 80)

    def test_every_spell_row_scales_with_the_level(self):
        checked = 0
        for name, row in SPELLS.items():
            base = row.get("damage") or 0
            if base <= 0:
                continue
            # The engine scales a spell row by its own declared rarity (Rage
            # resolves to the Epic RageBottle body, but its row is Common).
            rarity = _rarity(name) if row.get("rarity") else _rarity(resolve(name))
            values = [_stat(base, level, rarity, CARD_DAMAGE)
                      for level in range(1, 17)]
            self.assertTrue(all(a <= b for a, b in zip(values, values[1:])), name)
            # A row on a higher rarity sits on its floor below the rarity's first
            # level. Since 2026-12-01 (data-shipped) the internal area effects
            # carry their shipped AEO rarity (GoblinMorphAOEDamage and
            # SuperFreezeIceGolemite are Legendary).
            first = {"Rare": 3, "Epic": 6, "Legendary": 9, "Champion": 11}.get(
                row.get("rarity"), 1)
            values = values[first - 1:]
            if base >= 2:
                self.assertTrue(_strictly_increasing(values), name)
            checked += 1
        self.assertGreaterEqual(checked, 20)

    def test_no_damage_row_is_zero_at_its_max_level(self):
        # A row that scales to 0 would pass a monotonic check vacuously.
        for name, row in list(CARDS.items()) + list(PROJECTILES.items()):
            if (row.get("damage") or 0) <= 0:
                continue
            self.assertGreater(_stat(row["damage"], 16, _rarity(name), CARD_DAMAGE), 0, name)


# -- 10. the rarity lookup itself ------------------------------------------

class RarityLookupTest(unittest.TestCase):
    """`_rarity` follows each row's declared rarity column across all tables."""

    def test_projectile_rows_keep_their_declared_rarity(self):
        # The projectile rows carry the true rarity in crforge's own tables and
        # `_rarity` reads ALL_PROJECTILES, so Epic/Legendary/Champion survive.
        for name, row in PROJECTILES.items():
            if row.get("rarity") in ("Epic", "Legendary", "Champion"):
                self.assertEqual(_rarity(name).name, row["rarity"],
                                 "%s (%s)" % (name, row["rarity"]))
        # The SPELLS rows carry no rarity at all, so they fall back to Common.
        for card in ("Zap", "Arrows", "Fireball", "Lightning", "Log"):
            self.assertIs(_rarity(card), COMMON, card)
        self.assertEqual([_rarity(card).name for card in ("Zap", "Arrows", "Fireball",
                                                          "Lightning", "Log")],
                         ["Common"] * 5)

    def test_the_curated_rows_carry_the_shipped_common_rarity(self):
        self.assertIs(_rarity("Musketeer"), COMMON)
        self.assertIs(_rarity("HogRider"), COMMON)
        # Since 2026-12 the curated FireballSpell / LogProjectileRolling rows
        # read the shipped Common rows (were Rare / Legendary; real game >
        # crforge).
        self.assertIs(_rarity("FireballSpell"), COMMON)
        self.assertIs(_rarity("LogProjectileRolling"), COMMON)


if __name__ == "__main__":
    unittest.main()
