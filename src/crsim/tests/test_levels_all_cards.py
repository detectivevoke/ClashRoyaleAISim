
# [levels-all] Every playable card at levels 1, 5, 9, 11 and 16.
#
# The card level is varied; the King is fixed at level 11, so every crown tower
# is the level-11 tower (Princess 3,052 HP, King 4,824 HP).  A body's HP is
# Unit.hp.maximum and its damage is Unit.damage (or, for a projectile body, the
# damage of the projectile row it fires), each read from the engine at the
# card's own level.  A spell's troop damage is the HP a frozen level-11 Giant
# loses to one cast; its tower damage is the HP the enemy level-11 left Princess
# loses to the same cast.  Frozen targets use wait_ms=200000, the convention of
# test_level_scaling_damage.py and test_spell_troop_damage.py.
#
# The rarity source is settled: each row's declared `rarity` column is
# authoritative, and `_rarity` reads it rather than the client card catalogue.
# The convention (and the 48 CHARACTER rows whose curve implies a higher
# rarity) is pinned by
#   test_level_scaling_damage.py::ShippedCurveTest::test_the_declared_rarity_of_48_card_rows_is_wrong
# and
#   test_level_scaling_damage.py::TroopProjectileCurveTest::test_the_lava_hound_is_common_and_its_projectile_is_legendary
# (see also that module's header, lines 5-13, and test_the_scaling_rule_reproduces_the_published_curves).
# Every "engine value vs its own curve" mismatch below is therefore expected
# where the declared rarity differs from the rarity the curve's length implies.
#
# A curve is indexed by the steps of the rarity its length implies
# (19/17/14/11/9 = Common/Rare/Epic/Legendary/Champion), the fingerprint
# recorded by test_level_scaling_damage.py.  Comparing at the same absolute
# level therefore means curve[steps(level, curve_rarity)].  A row whose curve
# is missing is measured but cannot be compared; those rows are pinned in the
# NO_*_CURVE sets.
#
# Multi-body cards are measured through card_data_all.resolve(card), i.e. the
# primary body the deploy path creates (Rascals -> RascalBoy, GoblinGang ->
# Goblin, ThreeMusketeers -> ThreeMusketeer).  Special hits (charge, dash,
# multiple projectiles, death damage) are not part of "body damage"; the pinned
# value is the row's ordinary hit.
#
# Measured on the current tree, 2026-11-30. Re-measured 2026-12-01 after the
# real-data fixes (real game > crforge): spell rows from the shipped AEO/BUFF/
# PROJECTILE tables, the curated Hog-deck rows refreshed, and the reworked or
# new cards (ThreeMusketeers -> ThreeMusketeer_Rework, Heal -> HealSpirit troop,
# MergeMaiden and TriWizards now troops). Every moved number is that change.  Every assertion is a measurement
# of the current engine, matching the convention of the neighbouring audits.

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Projectile, Unit, _rarity
from crsim.card_aliases import shipped_card
from crsim.card_data_all import CARDS, CARD_RARITY, PROJECTILES, SPELLS, SPELL_CARDS, resolve
from crsim.card_effects import CardEffects
from crsim.combat import crown_tower_damage
from crsim.deploy_mask import SPELL_OWN_SIDE
from crsim.scaling import (
    CARD_DAMAGE, CHAMPION, COMMON, EPIC, LEGENDARY, RARE, STANDARD,
    PackedLevel, card_level_floor, scale,
)

LEVELS = (1, 5, 9, 11, 16)
KING_LEVEL = 11
FREEZE_MS = 200000
TICKS = 250
PRINCESS = (3500, 25500)
# The troop probe's cast point and dummy, a tile centre: play_card places
# through deploy_mask, which lands a spell on its tile centre (was (9000, 16000),
# which the mask moved to (9500, 16500)).  An own-side spell (RoyalDelivery) is
# kept on its own half by the mask, so it is probed at OWN_SIDE_AIM instead, an
# own-half tile centre out of every side-0 crown tower's reach.
TROOP_AIM = (9500, 16500)
OWN_SIDE_AIM = (9500, 14500)
DUMMY = "Giant"
DECK_SPELL_ALIASES = ("FireballSpell", "LogProjectileRolling")
LENGTH_RARITY = {19: COMMON, 17: RARE, 14: EPIC, 11: LEGENDARY, 9: CHAMPION}

_SHARED_BATTLE = None


def _battle():
    global _SHARED_BATTLE
    if _SHARED_BATTLE is None:
        _SHARED_BATTLE = Battle()
    return _SHARED_BATTLE


class _Owner:
    side = 0

    def __init__(self, level):
        self.level = level


def shipped_names():
    """Every playable catalogue entry: gamedata's items.spells with an id."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    with open(os.path.join(root, "crsim", "data", "legacy", "gamedata.json"), encoding="utf-8") as stream:
        gamedata = json.load(stream)
    return [card["name"] for card in gamedata["items"]["spells"] if card.get("id") is not None]


def is_spell(card):
    return card in SPELL_CARDS or card in DECK_SPELL_ALIASES


def body_row(card):
    row = resolve(card)
    return row if row in CARDS else None


def measure_body(card):
    """(hp per LEVELS, damage per LEVELS) for the body the card resolves to."""
    row = body_row(card)
    data = CARDS[row]
    hp_values = []
    damage_values = []
    for level in LEVELS:
        unit = Unit(_battle(), 1, 0, "troop", 9000, 16000, card, level=level)
        hp_values.append(unit.hp.maximum if unit.hp is not None else 0)
        damage = unit.damage
        if damage == 0 and unit.projectile:
            damage = Projectile(0, _Owner(level), unit.projectile, 0, 0, 0, 0).damage
        damage_values.append(damage)
    return tuple(hp_values), tuple(damage_values)


def _spell_row(card):
    return SPELLS.get(card, {})


def _spell_projectile(card):
    row = _spell_row(card)
    projectile = row.get("projectile")
    if projectile is None and card in PROJECTILES:
        projectile = card
    return projectile


def spell_has_damage(card):
    row = _spell_row(card)
    if (row.get("damage") or 0) > 0:
        return True
    projectile = _spell_projectile(card)
    if projectile and (PROJECTILES.get(projectile, {}).get("damage") or 0) > 0:
        return True
    buff = row.get("buff_data") or {}
    if (buff.get("damage_per_second") or 0) > 0:
        return True
    # A spawned one-shot damage area (Rage -> RageDamage) is the cast's damage
    # since battle.py's _area_object_damage (real game: Rage deals damage).
    spawned = SPELLS.get(row.get("spawn_area_effect_object") or "", {})
    return (spawned.get("damage") or 0) > 0 and not spawned.get("buff")


def _settle(battle):
    """Steps until no projectile, pending cast or zone is left (or TICKS).

    Void, Vines and Goblin Curse run as card_effects jobs (2026-12), so their
    pending strikes, snares and curses count as work left too.
    """
    effects = battle.card_effects
    for _ in range(TICKS):
        battle.step()
        # Lightning's bolt area (Battle.bolt_areas) drops its bolts over 1.5 s.
        if (not battle.projectiles and not battle.pending_spawns
                and not battle.pending_spells and not battle.zones
                and not battle.bolt_areas
                and not effects.jobs and not effects.goblin_curse_zones
                and not effects.curses):
            return


def _spell_loss(card, level, tower=False):
    # An event battle: the table measures every row's level scaling, and the
    # NotVisible event cards (Party Rocket, Warmth) are refused on the ladder.
    battle = Battle(decks=((card,) * 8, (card,) * 8), levels=(level, level),
                    king_levels=(KING_LEVEL, KING_LEVEL), event_cards=True)
    side = battle.sides[0]
    side.elixir = 100000
    index = battle._deck_index(0, card)
    side.hand.slots[0] = index
    side.deck[index].cost = battle._cost(card)
    if tower:
        target = next(unit for unit in battle.units
                      if unit.side == 1 and unit.kind == "princess" and unit.slot == "left")
        aim = PRINCESS
    else:
        aim = OWN_SIDE_AIM if card in SPELL_OWN_SIDE else TROOP_AIM
        battle._spawn(1, DUMMY, *aim, level=KING_LEVEL, wait_ms=FREEZE_MS)
        target = [unit for unit in battle.units
                  if unit.side == 1 and unit.card == DUMMY][-1]
    before = target.hp.hit_points
    own_side_tower = tower and card in SPELL_OWN_SIDE
    if own_side_tower:
        aim = OWN_SIDE_AIM
    if not battle.play_card(0, card, *aim):
        raise AssertionError("play_card refused %r at level %d" % (card, level))
    if card in SPELL_OWN_SIDE:
        # RoyalDelivery is an own-side spell (deploy_mask.SPELL_OWN_SIDE; the
        # real game keeps it on your half too): play_card would move a drop on
        # the enemy tower back over the river.  It is cast on the own-half
        # OWN_SIDE_AIM and the tower stood there after the cast; the caster's
        # crown towers are silenced and untargetable so only the card hits it.
        for unit in battle.units:
            if unit.side == 0 and unit.kind in ("king", "princess"):
                unit.hold_fire = True
                unit.activation_delay_ms = 10 ** 9
                unit.target.targeting_component_active = False
                unit.entity.flags |= unit.entity.flag_bits.untargetable
        if own_side_tower:
            target.entity.x, target.entity.y = aim
    _settle(battle)
    return before - (target.hp.hit_points if target.hp is not None else 0)


def measure_spell(card):
    """(troop damage per LEVELS, tower damage per LEVELS), or (None, None).

    Graveyard is the one playable spell whose bodies, not its spell row, carry
    the damage, so an exact spell-damage number would be a body-attack total.
    """
    if card == "Graveyard":
        return None, None
    # Void, Vines and Goblin Curse deal their damage through card_effects jobs,
    # not a row damage column, so they are measured like any damaging spell.
    if not spell_has_damage(card) and card not in CardEffects.CAST_ROWS:
        return (0,) * len(LEVELS), (0,) * len(LEVELS)
    troop = tuple(_spell_loss(card, level) for level in LEVELS)
    tower = tuple(_spell_loss(card, level, tower=True) for level in LEVELS)
    return troop, tower


def curve_value(curve, level):
    """The published curve entry at an absolute level, or None."""
    rarity = LENGTH_RARITY.get(len(curve))
    if rarity is None:
        return None
    steps = max(level - 1 - rarity.relative_level, 0)
    if steps >= len(curve):
        return None
    return curve[steps]


def curve_rarity_name(curve):
    rarity = LENGTH_RARITY.get(len(curve))
    return rarity.name if rarity is not None else None


def body_curves(card):
    """(hp base, hp curve, damage base, damage curve, damage source)."""
    row = body_row(card)
    data = CARDS[row]
    hp_base = data.get("hitpoints", 0)
    hp_curve = data.get("hitpoints_per_level") or []
    damage_base = 0
    damage_curve = []
    source = None
    if data.get("damage", 0) and data.get("damage_per_level"):
        damage_base = data["damage"]
        damage_curve = data["damage_per_level"]
        source = row
    elif data.get("projectile"):
        projectile = PROJECTILES.get(data["projectile"])
        if projectile:
            damage_base = projectile.get("damage", 0) or 0
            damage_curve = projectile.get("damage_per_level") or []
            source = data["projectile"]
    return hp_base, hp_curve, damage_base, damage_curve, source


def spell_curve(card):
    """(curve base, curve, waves) for the row the spell's damage model names."""
    row = _spell_row(card)
    projectile = _spell_projectile(card)
    if projectile:
        prow = PROJECTILES.get(projectile, {})
        curve = prow.get("damage_per_level") or []
        if curve:
            return prow.get("damage", 0) or 0, curve, row.get("waves", 1) or 1
    curve = row.get("damage_per_level") or []
    if curve:
        return row.get("damage", 0) or 0, curve, row.get("waves", 1) or 1
    return None




# ---------------------------------------------------------------------------
# The pinned tables
# ---------------------------------------------------------------------------

# card -> (HP at LEVELS, damage at LEVELS).  The damage is the body's ordinary
# hit: Unit.damage, or the projectile row's damage for a projectile body.
BODY_TABLE = {'AngryBarbarians': ((524, 765, 1110, 1341, 2143), (150, 219, 318, 384, 613)),
 'Archer': ((119, 173, 252, 304, 486), (44, 64, 93, 112, 179)),
 'ArcherQueen': ((391, 570, 828, 1000, 1599), (91, 132, 192, 232, 372)),
 'Assassin': ((354, 516, 750, 906, 1447), (76, 110, 161, 194, 310)),
 'AxeMan': ((500, 730, 1060, 1280, 2045), (70, 102, 148, 179, 286)),
 'BabyDragon': ((450, 657, 954, 1152, 1840), (66, 96, 139, 168, 269)),
 'Balloon': ((655, 956, 1388, 1676, 2678), (250, 365, 530, 640, 1022)),
 'BarbarianHut': ((455, 664, 964, 1164, 1860), (0, 0, 0, 0, 0)),
 'BarbarianLauncher': ((575, 839, 1219, 1472, 2351), (1, 1, 2, 2, 4)),
 'Barbarians': ((280, 408, 593, 716, 1145), (75, 109, 159, 192, 306)),
 'Bats': ((32, 46, 67, 81, 130), (32, 46, 67, 81, 130)),
 'BattleHealer': ((750, 1095, 1590, 1920, 3067), (105, 153, 222, 268, 429)),
 'BattleRam': ((378, 551, 801, 967, 1546), (112, 163, 237, 286, 458)),
 # Re-pinned 2026-12-01: the generator now takes the row's Damage from its
 # AttackSequenceList (Berserker [40, 40, 40]); 0 was the dropped column
 # (real: 102 at level 11, clashroyale.fandom.com/wiki/Berserker).
 'Berserker': ((350, 511, 742, 896, 1431), (40, 58, 84, 102, 163)),
 'BlowdartGoblin': ((102, 148, 216, 261, 417), (56, 81, 118, 143, 229)),
 'BombTower': ((530, 773, 1123, 1356, 2167), (87, 127, 184, 222, 355)),
 'Bomber': ((119, 173, 252, 304, 486), (83, 121, 175, 212, 339)),
 'BossBandit': ((1025, 1496, 2173, 2624, 4192), (96, 140, 203, 245, 392)),
 'Bowler': ((813, 1186, 1723, 2081, 3325), (113, 164, 239, 289, 462)),
 'Cannon': ((322, 470, 682, 824, 1316), (83, 121, 175, 212, 339)),
 'DarkPrince': ((469, 684, 994, 1200, 1918), (104, 151, 220, 266, 425)),
 'DarkWitch': ((354, 516, 750, 906, 1447), (123, 179, 260, 314, 503)),
 'DartBarrell': ((240, 350, 508, 614, 981), (70, 102, 148, 179, 286)),
 'ElectroDragon': ((410, 598, 869, 1049, 1676), (75, 109, 159, 192, 306)),
 'ElectroGiant': ((1544, 2254, 3273, 3952, 6314), (72, 105, 152, 184, 294)),
 'ElectroSpirit': ((84, 122, 178, 215, 343), (39, 56, 82, 99, 159)),
 'ElectroWizard': ((279, 407, 591, 714, 1141), (46, 67, 97, 117, 188)),
 'EliteArcher': ((207, 302, 438, 529, 846), (53, 77, 112, 135, 216)),
 'Elixir Collector': ((418, 610, 886, 1070, 1709), (0, 0, 0, 0, 0)),
 'ElixirGolem': ((613, 894, 1299, 1569, 2507), (99, 144, 209, 253, 404)),
 'FireSpirits': ((84, 122, 178, 215, 343), (84, 122, 178, 215, 343)),
 'Firecracker': ((119, 173, 252, 304, 486), (0, 0, 0, 0, 0)),
 # FirespiritHut now plays the reworked Furnace troop (Furnace_rework, 727 HP
 # and 179 damage at 11 on the wiki); was the 2023 building (400 HP base).
 'FirespiritHut': ((284, 414, 602, 727, 1161), (70, 102, 148, 179, 286)),
 'Fisherman': ((340, 496, 720, 870, 1390), (76, 110, 161, 194, 310)),
 'Ghost': ((450, 657, 954, 1152, 1840), (103, 150, 218, 263, 421)),
 'Giant': ((1550, 2263, 3286, 3968, 6339), (99, 144, 209, 253, 404)),
 'GiantBuffer': ((1100, 1606, 2332, 2816, 4499), (60, 87, 127, 153, 245)),
 'GiantSkeleton': ((1313, 1916, 2783, 3361, 5370), (108, 157, 228, 276, 441)),
 'GoblinCage': ((305, 445, 646, 780, 1247), (0, 0, 0, 0, 0)),
 'GoblinDemolisher': ((508, 741, 1076, 1300, 2077), (73, 106, 154, 186, 298)),
 'GoblinDrill': ((1000, 1460, 2120, 2560, 4090), (0, 0, 0, 0, 0)),
 'GoblinGang': ((79, 115, 167, 202, 323), (49, 71, 103, 125, 200)),
 'GoblinGiant': ((1215, 1773, 2575, 3110, 4969), (69, 100, 146, 176, 282)),
 'GoblinHut': ((461, 673, 977, 1180, 1885), (0, 0, 0, 0, 0)),
 'GoblinMachine': ((885, 1292, 1876, 2265, 3619), (91, 132, 192, 232, 372)),
 'GoblinPartyHut': ((461, 673, 977, 1180, 1885), (59, 86, 125, 151, 241)),
 'Goblins': ((79, 115, 167, 202, 323), (49, 71, 103, 125, 200)),
 'Goblinstein': ((875, 1277, 1855, 2240, 3578), (50, 73, 106, 128, 204)),
 'GoldenKnight': ((703, 1026, 1490, 1799, 2875), (66, 96, 139, 168, 269)),
 'Golem': ((2000, 2920, 4240, 5120, 8180), (122, 178, 258, 312, 498)),
 # 'Heal' (card 28000016) moved from SPELL_TABLE 2026-12-01 (heal-spirit): it plays
 # the Heal Spirit troop (real 215 HP / 110 damage at 11), not the retired spell.
 'Heal': ((84, 122, 178, 215, 343), (43, 62, 91, 110, 175)),
 'HogRider': ((663, 967, 1405, 1697, 2711), (124, 181, 262, 317, 507)),
 'Hunter': ((346, 505, 733, 885, 1415), (33, 48, 69, 84, 134)),
 'IceGolemite': ((480, 700, 1017, 1228, 1963), (33, 48, 69, 84, 134)),
 'IceSpirits': ((84, 122, 178, 215, 343), (43, 62, 91, 110, 175)),
 'IceWizard': ((269, 392, 570, 688, 1100), (35, 51, 74, 89, 143)),
 'InfernoDragon': ((506, 738, 1072, 1295, 2069), (14, 20, 29, 35, 57)),
 'InfernoTower': ((683, 997, 1447, 1748, 2793), (17, 24, 36, 43, 69)),
 'Knight': ((690, 1007, 1462, 1766, 2822), (79, 115, 167, 202, 323)),
 'LavaHound': ((1399, 2042, 2965, 3581, 5721), (28, 40, 59, 71, 114)),
 'LittlePrince': ((273, 398, 578, 698, 1116), (41, 59, 86, 104, 167)),
 'MegaKnight': ((1560, 2277, 3307, 3993, 6380), (105, 153, 222, 268, 429)),
 'MegaMinion': ((327, 477, 693, 837, 1337), (122, 178, 258, 312, 498)),
 'MergeMaiden': ((438, 639, 928, 1121, 1791), (125, 182, 265, 320, 511)),
 'MergeMaiden_Mounted': ((438, 639, 928, 1121, 1791), (125, 182, 265, 320, 511)),
 'MergeMaiden_Normal': ((438, 639, 928, 1121, 1791), (125, 182, 265, 320, 511)),
 'MightyMiner': ((879, 1283, 1863, 2250, 3595), (17, 24, 36, 43, 69)),
 'Miner': ((473, 690, 1002, 1210, 1934), (76, 110, 161, 194, 310)),
 'MiniPekka': ((543, 792, 1151, 1390, 2220), (295, 430, 625, 755, 1206)),
 'MiniSparkys': ((207, 302, 438, 529, 846), (46, 67, 97, 117, 188)),
 'MinionHorde': ((90, 131, 190, 230, 368), (42, 61, 89, 107, 171)),
 'Minions': ((90, 131, 190, 230, 368), (42, 61, 89, 107, 171)),
 'Monk': ((865, 1262, 1833, 2214, 3537), (55, 80, 116, 140, 224)),
 'Mortar': ((535, 781, 1134, 1369, 2188), (104, 151, 220, 266, 425)),
 'MovingCannon': ((707, 1032, 1498, 1809, 2891), (79, 115, 167, 202, 323)),
 'Musketeer': ((282, 411, 597, 721, 1153), (85, 124, 180, 217, 347)),
 'Pekka': ((1469, 2144, 3114, 3760, 6008), (329, 480, 697, 842, 1345)),
 'Phoenix': ((411, 600, 871, 1052, 1680), (85, 124, 180, 217, 347)),
 'Prince': ((750, 1095, 1590, 1920, 3067), (153, 223, 324, 391, 625)),
 'PrinceBuff': ((1440, 1440, 1915, 2304, 3686), (245, 245, 325, 392, 627)),
 # Re-pinned 2026-12-01 (projectile-mech): the Princess fires her
 # CustomFirstProjectile PrincessProjectile (66 base), not the damage-less deco
 # arrow. Real game: 168 at level 11 (CR wiki).
 'Princess': ((102, 148, 216, 261, 417), (66, 96, 139, 168, 269)),
 'RageBarbarian': ((501, 731, 1062, 1282, 2049), (100, 146, 212, 256, 409)),
 'RamRider': ((690, 1007, 1462, 1766, 2822), (106, 154, 224, 271, 433)),
 'Rascals': ((716, 1045, 1517, 1832, 2928), (85, 124, 180, 217, 347)),
 'RoyalGiant': ((1236, 1804, 2620, 3164, 5055), (120, 175, 254, 307, 490)),
 'RoyalHogs': ((327, 477, 693, 837, 1337), (29, 42, 61, 74, 118)),
 'RoyalRecruits': ((214, 312, 453, 547, 875), (52, 75, 110, 133, 212)),
 'RoyalRecruits_Chess': ((208, 303, 440, 532, 850), (52, 75, 110, 133, 212)),
 'SkeletonArmy': ((32, 46, 67, 81, 130), (32, 46, 67, 81, 130)),
 'SkeletonBalloon': ((208, 303, 440, 532, 850), (0, 0, 0, 0, 0)),
 'SkeletonDragons': ((219, 319, 464, 560, 895), (59, 86, 125, 151, 241)),
 'SkeletonKing': ((898, 1311, 1903, 2298, 3672), (80, 116, 169, 204, 327)),
 'SkeletonWarriors': ((32, 46, 67, 81, 130), (46, 67, 97, 117, 188)),
 'Skeletons': ((32, 46, 67, 81, 130), (32, 46, 67, 81, 130)),
 'SpearGoblins': ((52, 75, 110, 133, 212), (32, 46, 67, 81, 130)),
 'SuperArcher': ((580, 580, 580, 701, 1119), (0, 0, 0, 0, 0)),
 'SuperEliteArcher': ((580, 580, 580, 701, 1119), (1, 1, 1, 1, 1)),
 'SuperHogRider': ((1400, 1400, 1400, 1694, 2702), (265, 265, 265, 320, 511)),
 'SuperHogRiderTerry': ((2300, 2300, 2300, 2300, 3680), (350, 350, 350, 350, 560)),
 'SuperIceGolemite': ((3000, 3000, 3000, 3630, 5790), (100, 100, 100, 121, 193)),
 'SuperLavaHound': ((2800, 4088, 5936, 7168, 11452), (28, 40, 59, 71, 114)),
 'SuperMiniPekka': ((1300, 1300, 1300, 1573, 2509), (99999, 99999, 99999, 120998, 192998)),
 'SuperWitch': ((416, 607, 881, 1064, 1701), (52, 75, 110, 133, 212)),
 'SuspiciousBush': ((32, 46, 67, 81, 130), (0, 0, 0, 0, 0)),
 'Tesla': ((462, 674, 979, 1182, 1889), (86, 125, 182, 220, 351)),
 'ThreeMusketeers': ((354, 516, 750, 906, 1447), (80, 116, 169, 204, 327)),
 'Tombstone': ((207, 302, 438, 529, 846), (0, 0, 0, 0, 0)),
 'TriWizards': ((295, 430, 625, 755, 1206), (119, 173, 252, 304, 486)),
 'Valkyrie': ((745, 1087, 1579, 1907, 3047), (104, 151, 220, 266, 425)),
 'Wallbreakers': ((129, 188, 273, 330, 527), (118, 172, 250, 302, 482)),
 'Witch': ((328, 478, 695, 839, 1341), (53, 77, 112, 135, 216)),
 'WitchMother': ((207, 302, 438, 529, 846), (52, 75, 110, 133, 212)),
 'Wizard': ((295, 430, 625, 755, 1206), (119, 173, 252, 304, 486)),
 'Xbow': ((625, 912, 1325, 1600, 2556), (24, 35, 50, 61, 98)),
 'ZapMachine': ((567, 827, 1202, 1451, 2319), (520, 759, 1102, 1331, 2126))}

# card -> (troop damage at LEVELS, tower damage at LEVELS).  (None, None) marks
# Graveyard, whose six Skeletons rather than its spell row carry the damage.
SPELL_TABLE = {'Arrows': ((144, 210, 303, 366, 588), (30, 42, 63, 75, 120)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((84, 122, 178, 215, 343), (84, 122, 178, 215, 343)))
 'BarbLog': ((134, 134, 178, 215, 343), (134, 134, 178, 215, 343)),
 'Clone': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 # 2026-12 (new-cards hooks): Void strikes through card_effects, 3 strikes of
 # 696/97 at level 11 = 2088/291 (wiki); was 0.
 'DarkMagic': ((816, 1191, 1728, 2088, 3336), (114, 165, 240, 291, 465)),
 'Earthquake': ((96, 138, 201, 243, 390), (60, 84, 123, 147, 234)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((269, 392, 570, 688, 1100), (62, 91, 132, 159, 253)))
 'Fireball': ((325, 392, 570, 688, 1100), (75, 91, 132, 159, 253)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((269, 392, 570, 688, 1100), (62, 91, 132, 159, 253)))
 'FireballSpell': ((325, 392, 570, 688, 1100), (75, 91, 132, 159, 253)),
 'Freeze': ((58, 84, 122, 148, 237), (15, 21, 31, 37, 60)),
 'GlobalClone': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 'GlobalLightning': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 'GoblinBarrel': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 # 2026-12 (new-cards hooks): the curse's damage through card_effects, 210/60
 # at level 11 (wiki); was 0.
 'GoblinCurse': ((84, 120, 174, 210, 342), (24, 30, 48, 60, 96)),
 # Since 2026-12-01 (data-shipped) the rocket lands its chained 9999 morph
 # blast (0 to towers); the Golem victim's whole 3968 is the measured loss.
 'GoblinPartyRocket': ((3968, 3968, 3968, 3968, 3968), (0, 0, 0, 0, 0)),
 'Graveyard': (None, None),
 'Lightning': ((413, 602, 875, 1057, 1689), (104, 151, 219, 265, 423)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((105, 153, 222, 268, 429), (14, 20, 29, 35, 56)))
 'Log': ((222, 222, 222, 268, 429), (29, 29, 29, 35, 56)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((105, 153, 222, 268, 429), (14, 20, 29, 35, 56)))
 'LogProjectileRolling': ((222, 222, 222, 268, 429), (29, 29, 29, 35, 56)),
 'Mirror': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 'Poison': ((288, 416, 608, 736, 1176), (64, 96, 136, 168, 264)),
 'Rage': ((70, 102, 148, 179, 286), (18, 26, 37, 45, 72)),
 # Re-pinned: levels below the card's rarity first level are floored (main 0fedb94; was ((580, 846, 1229, 1484, 2372), (134, 195, 283, 342, 546)))
 'Rocket': ((701, 846, 1229, 1484, 2372), (162, 195, 283, 342, 546)),
 'RoyalDelivery': ((150, 219, 318, 384, 613), (150, 219, 318, 384, 613)),
 'Snowball': ((70, 102, 148, 179, 286), (18, 26, 37, 45, 72)),
 # Crown share per second, then one hit (crforge BuffComponent; data-shipped
 # 2026-12-01): 25 at level 11 (wiki), was (10, 15, 21, 26, 41).
 'Tornado': ((33, 47, 69, 84, 134), (9, 14, 21, 25, 40)),
 'WarmSpell': ((0, 0, 0, 0, 0), (0, 0, 0, 0, 0)),
 'Zap': ((75, 109, 159, 192, 306), (19, 28, 40, 48, 77))}

# Playable catalogue rows with no generated character row, so no body stat
# exists to measure.  The eight are the same rows test_smoke_all_cards.py pins
# as UNINJECTABLE_ROWS.
UNMEASURABLE = {'GoblinRocketSilo': 'no generated character row in any shipped table',
 'King_CannonTowers': 'tower-loadout sentinel row (cost 99, not deployable)',
 'King_ChefTowers': 'tower-loadout sentinel row (cost 99, not deployable)',
 'King_KnifeTowers': 'tower-loadout sentinel row (cost 99, not deployable)',
 'King_PrincessTowers': 'tower-loadout sentinel row (cost 99, not deployable)',
 'SkeletonWarriors_SpookyChess': 'no generated character row in any shipped table',
 'SuperKnight': 'no generated character row in any shipped table'}

# Engine value != the row's own curve.  The value is the classification of the
# disagreement: "rarity" (declared rarity differs from the curve's implied
# rarity, the settled source), "base" (same rarity, but the row's base differs
# from curve[0]), or "rounding" (same rarity and base, at most the one-unit
# integer-rounding noise the shipped arrays carry).
HP_CURVE_MISMATCH = {'ArcherQueen': 'rarity',
 'Assassin': 'rarity',
 'AxeMan': 'rarity',
 'BabyDragon': 'rarity',
 'Balloon': 'rarity',
 'BarbarianHut': 'rarity',
 'Barbarians': 'base',
 'BattleHealer': 'rarity',
 'BattleRam': 'rarity',
 'BlowdartGoblin': 'rarity',
 'BombTower': 'rarity',
 'Bomber': 'base',
 'Bowler': 'rarity',
 'DarkPrince': 'rarity',
 'DarkWitch': 'rarity',
 'DartBarrell': 'rarity',
 'ElectroDragon': 'rarity',
 'ElectroGiant': 'rarity',
 'ElectroSpirit': 'base',
 'ElectroWizard': 'rarity',
 'EliteArcher': 'rarity',
 'Elixir Collector': 'rarity',
 'ElixirGolem': 'rarity',
 'FireSpirits': 'base',
 'Fisherman': 'rarity',
 'Ghost': 'rarity',
 'Giant': 'rarity',
 'GiantSkeleton': 'rarity',
 'GoblinCage': 'rarity',
 'GoblinDrill': 'rarity',
 'GoblinGiant': 'rarity',
 'GoblinPartyHut': 'rarity',
 'GoldenKnight': 'rarity',
 'Golem': 'rarity',
 'Heal': 'rarity',  # Heal Spirit: Common row (84/43), the client's per-level
           # array is the Rare card's (109/52); since 2026-12-01 (heal-spirit)
 'Hunter': 'rarity',
 'IceGolemite': 'rarity',
 'IceWizard': 'rarity',
 'InfernoDragon': 'rarity',
 'InfernoTower': 'rarity',
 'LavaHound': 'rarity',
 'MegaKnight': 'rarity',
 'MegaMinion': 'rarity',
 'MightyMiner': 'rarity',
 'Miner': 'rarity',
 'MiniPekka': 'rarity',
 'MiniSparkys': 'rarity',
 'Monk': 'rarity',
 'MovingCannon': 'rarity',
 'Pekka': 'rarity',
 'Phoenix': 'rarity',
 'Prince': 'rarity',
 'Princess': 'rarity',
 'RageBarbarian': 'rarity',
 'RamRider': 'rarity',
 'Rascals': 'base',
 'RoyalGiant': 'base',
 'RoyalHogs': 'rarity',
 'RoyalRecruits': 'base',
 'SkeletonDragons': 'base',
 'SkeletonKing': 'rarity',
 'SkeletonWarriors': 'rarity',
 'SuperLavaHound': 'rarity',
 'SuperWitch': 'rarity',
 'Tesla': 'base',
 'Tombstone': 'rarity',
 'Valkyrie': 'rarity',
 'Wallbreakers': 'rarity',
 'Witch': 'rarity',
 'WitchMother': 'rarity',
 'Wizard': 'rarity',
 'Xbow': 'rarity',
 'ZapMachine': 'rarity'}
DAMAGE_CURVE_MISMATCH = {'Archer': 'base',
 'ArcherQueen': 'rarity',
 'Assassin': 'rarity',
 'AxeMan': 'rarity',
 'BabyDragon': 'rarity',
 'Balloon': 'rarity',
 'BattleHealer': 'rarity',
 'BattleRam': 'rarity',
 'BlowdartGoblin': 'rarity',
 'BombTower': 'rarity',
 'Bomber': 'base',
 'Bowler': 'rarity',
 'DarkPrince': 'rarity',
 'DarkWitch': 'rarity',
 'DartBarrell': 'rarity',
 'ElectroDragon': 'rarity',
 'ElectroGiant': 'rarity',
 'ElectroWizard': 'rarity',
 'EliteArcher': 'rarity',
 'ElixirGolem': 'rarity',
 'FireSpirits': 'base',
 'Fisherman': 'rarity',
 'Ghost': 'rarity',
 'Giant': 'rarity',
 'GiantSkeleton': 'rarity',
 'GoblinGang': 'base',
 'GoblinGiant': 'rarity',
 'GoblinPartyHut': 'rarity',
 'Goblins': 'base',
 'GoldenKnight': 'rarity',
 'Golem': 'rarity',
 'Heal': 'rarity',  # Heal Spirit: Common row (84/43), the client's per-level
           # array is the Rare card's (109/52); since 2026-12-01 (heal-spirit)
 'Hunter': 'rarity',
 'IceGolemite': 'rarity',
 'IceWizard': 'rarity',
 'InfernoDragon': 'rarity',
 'InfernoTower': 'rarity',
 'LavaHound': 'rarity',
 'MegaKnight': 'rarity',
 'MegaMinion': 'rarity',
 'MightyMiner': 'rarity',
 'Miner': 'rarity',
 'MiniPekka': 'rarity',
 'MiniSparkys': 'rarity',
 'MinionHorde': 'base',
 'Minions': 'base',
 'Monk': 'rarity',
 'MovingCannon': 'rarity',
 'Pekka': 'rarity',
 'Phoenix': 'rarity',
 'Prince': 'rarity',
 'RageBarbarian': 'rarity',
 'RamRider': 'rarity',
 'Rascals': 'base',
 'RoyalHogs': 'rarity',
 'SkeletonDragons': 'base',
 'SkeletonKing': 'rarity',
 'SkeletonWarriors': 'rarity',
 'SuperLavaHound': 'rarity',
 'SuperWitch': 'rarity',
 'Tesla': 'base',
 'TriWizards': 'rarity',
 'Valkyrie': 'rarity',
 'Wallbreakers': 'rarity',
 'Witch': 'rarity',
 'WitchMother': 'rarity',
 'Wizard': 'rarity',
 'Xbow': 'rarity',
 'ZapMachine': 'rarity'}
SPELL_CURVE_MISMATCH = {'BarbLog': 'rarity', 'Rocket': 'rarity', 'RoyalDelivery': 'base', 'Snowball': 'base'}

# Measured rows with no published curve to compare against.
NO_HP_CURVE = frozenset(('Berserker',
 'BossBandit',
 'GiantBuffer',
 'GoblinDemolisher',
 'GoblinHut',
 'GoblinMachine',
 'Goblinstein',
 'LittlePrince',
 'MergeMaiden',
 'MergeMaiden_Mounted',
 'MergeMaiden_Normal',
 'FirespiritHut',
 'SuspiciousBush',
 'ThreeMusketeers',
 'TriWizards'))
NO_DAMAGE_CURVE = frozenset(('BarbarianHut',
 'Berserker',
 'BossBandit',
 'Elixir Collector',
 'Firecracker',
 'FirespiritHut',
 'GiantBuffer',
 'GoblinCage',
 'GoblinDemolisher',
 'GoblinDrill',
 'GoblinHut',
 'GoblinMachine',
 'Goblinstein',
 'LittlePrince',
 'MergeMaiden',
 'MergeMaiden_Mounted',
 'MergeMaiden_Normal',
 'Princess',
 'SkeletonBalloon',
 'SuperArcher',
 'SuspiciousBush',
 'ThreeMusketeers',
 'Tombstone'))
NO_SPELL_CURVE = frozenset(('Clone',
 'DarkMagic',
 'Earthquake',
 'Freeze',
 'GlobalClone',
 'GlobalLightning',
 'GoblinBarrel',
 'GoblinCurse',
 'GoblinPartyRocket',
 'Graveyard',
 'Lightning',
 'Mirror',
 'Poison',
 'Rage',
 'Tornado',
 'WarmSpell',
 'Zap'))


class CatalogueTest(unittest.TestCase):
    """Every playable card is in exactly one table, or is pinned unmeasurable."""

    def test_every_playable_card_is_measured_once(self):
        universe = set(shipped_names()) | set(DECK_SPELL_ALIASES)
        measured = set(BODY_TABLE) | set(SPELL_TABLE) | set(UNMEASURABLE)
        self.assertEqual(measured, universe)
        self.assertFalse(set(BODY_TABLE) & set(SPELL_TABLE))
        self.assertFalse(set(BODY_TABLE) & set(UNMEASURABLE))
        self.assertFalse(set(SPELL_TABLE) & set(UNMEASURABLE))

    def test_the_unmeasurable_rows_are_pinned_with_their_reason(self):
        # TriWizards left this set in 2026-12: the card now deploys the shipped
        # CHARACTER.TriWizard (generate_card_data.py NEW_TROOP_CARDS).
        self.assertEqual(set(UNMEASURABLE), {
            "SuperKnight", "SkeletonWarriors_SpookyChess",
            "GoblinRocketSilo", "King_PrincessTowers", "King_CannonTowers",
            "King_KnifeTowers", "King_ChefTowers",
        })
        for name, reason in UNMEASURABLE.items():
            self.assertTrue(reason, name)

    def test_graveyard_is_the_one_spell_measured_by_bodies(self):
        self.assertIn("Graveyard", SPELL_TABLE)
        self.assertEqual(SPELL_TABLE["Graveyard"], (None, None))
        self.assertEqual(SPELLS["Graveyard"]["damage"], 0)


class BodyTableTest(unittest.TestCase):
    """The body HP/damage table is the measurement, not a formula."""

    def test_the_body_table_is_pinned(self):
        for name in sorted(BODY_TABLE):
            with self.subTest(card=name):
                self.assertEqual(measure_body(name), BODY_TABLE[name])

    def test_no_body_row_is_constant_in_level(self):
        # A row that never moves would make the table vacuous.  Every measured
        # body grows from level 1 to 16 and never falls in between; damage rows
        # with a nonzero hit grow too.
        for name, (hp_values, damage_values) in BODY_TABLE.items():
            self.assertLess(hp_values[0], hp_values[-1], name)
            self.assertTrue(all(a <= b for a, b in zip(hp_values, hp_values[1:])), name)
            if any(damage_values):
                self.assertTrue(all(a <= b for a, b in zip(damage_values, damage_values[1:])),
                                name)


class SpellTableTest(unittest.TestCase):
    """The spell troop/tower table is measured against frozen level-11 targets."""

    def test_the_spell_table_is_pinned(self):
        for name in sorted(SPELL_TABLE):
            with self.subTest(card=name):
                self.assertEqual(measure_spell(name), SPELL_TABLE[name])

    def test_every_damaging_spell_reaches_a_troop_and_a_tower(self):
        for name, (troop, tower) in SPELL_TABLE.items():
            if troop is None or not any(troop):
                continue
            self.assertTrue(all(value > 0 for value in troop), name)
            if name == "GoblinPartyRocket":
                # Its blast publishes TowerDamage 0 (GoblinMorphAOEDamage).
                self.assertEqual(tower, (0, 0, 0, 0, 0))
                continue
            self.assertTrue(all(value > 0 for value in tower), name)

    def test_the_zero_spells_deal_zero_at_level_eleven(self):
        # A row with no damage column, no damaging projectile and no buff_data
        # damage is pinned at zero; one level-11 cast confirms the engine agrees.
        for name, (troop, tower) in SPELL_TABLE.items():
            if name in ("Graveyard", "Mirror") or any(troop):
                continue
            self.assertFalse(spell_has_damage(name), name)
            self.assertEqual(_spell_loss(name, 11), 0, name)
            self.assertEqual(_spell_loss(name, 11, tower=True), 0, name)
        # Mirror repeats the previous card, and refuses with nothing to repeat
        # (battle.py's Mirror branch), so it has no zero cast of its own.
        self.assertEqual(SPELL_TABLE["Mirror"], ((0,) * 5, (0,) * 5))
        self.assertFalse(spell_has_damage("Mirror"))

    def test_arrows_is_three_waves(self):
        # The pinned 3x shape: SPELLS["Arrows"]["waves"] is read by _spawn.
        self.assertEqual(SPELLS["Arrows"]["waves"], 3)
        for total, level in zip(SPELL_TABLE["Arrows"][0], LEVELS):
            per_wave = scale(STANDARD, SPELLS["Arrows"]["damage"],
                             PackedLevel.from_level(level, _rarity("Arrows")),
                             CARD_DAMAGE, _rarity("Arrows"))
            self.assertEqual(total, 3 * per_wave)


class BodyCurveTest(unittest.TestCase):
    """Engine body values against the row's own published curves."""

    def _hp_kind(self, name):
        row = body_row(name)
        data = CARDS[row]
        curve = data["hitpoints_per_level"]
        declared = _rarity(row)
        native = curve_rarity_name(curve)
        if declared.name != native:
            return "rarity"
        if data.get("hitpoints", 0) != curve[0]:
            return "base"
        return "rounding"

    def _damage_kind(self, name):
        _, _, base, curve, source = body_curves(name)
        declared = _rarity(source)
        native = curve_rarity_name(curve)
        if declared.name != native:
            return "rarity"
        if base != curve[0]:
            return "base"
        return "rounding"

    def test_every_hp_row_matches_its_curve_or_the_pinned_mismatch(self):
        found = {}
        no_curve = set()
        for name, (hp_values, _) in BODY_TABLE.items():
            _, curve, _, _, _ = body_curves(name)
            if not curve:
                no_curve.add(name)
                continue
            if any(value != curve_value(curve, level)
                   for value, level in zip(hp_values, LEVELS)):
                found[name] = self._hp_kind(name)
        self.assertEqual(found, HP_CURVE_MISMATCH)
        self.assertEqual(no_curve, set(NO_HP_CURVE))

    def test_every_damage_row_matches_its_curve_or_the_pinned_mismatch(self):
        found = {}
        no_curve = set()
        for name, (_, damage_values) in BODY_TABLE.items():
            _, _, _, curve, _ = body_curves(name)
            if not curve:
                no_curve.add(name)
                continue
            if any(value != curve_value(curve, level)
                   for value, level in zip(damage_values, LEVELS)):
                found[name] = self._damage_kind(name)
        self.assertEqual(found, DAMAGE_CURVE_MISMATCH)
        self.assertEqual(no_curve, set(NO_DAMAGE_CURVE))

    def test_the_engine_uses_the_declared_rarity(self):
        # The settled convention, cited in the header: LavaHound declares Common
        # and the engine gives the Common 16 (5,721), not the client-catalogue
        # Legendary value (1,692); Miner declares Common and gives 1,934 at 16.
        self.assertEqual(_rarity("LavaHound").name, "Common")
        self.assertEqual(BODY_TABLE["LavaHound"][0][-1], 5721)
        self.assertEqual(_rarity("Miner").name, "Common")
        self.assertEqual(BODY_TABLE["Miner"][0][-1], 1934)
        self.assertEqual(BODY_TABLE["Miner"][1][-1], 310)
        # A row that really declares Champion keeps the Champion steps.
        self.assertEqual(_rarity("SuperHogRiderTerry").name, "Champion")
        self.assertEqual(BODY_TABLE["SuperHogRiderTerry"][0], (2300, 2300, 2300, 2300, 3680))


class SpellCurveTest(unittest.TestCase):
    """Engine spell damage against the damage row's own curve."""

    def _kind(self, name):
        base, curve, _ = spell_curve(name)
        declared = _rarity(name)
        native = curve_rarity_name(curve)
        row = _spell_row(name)
        projectile = _spell_projectile(name)
        engine_base = row.get("damage")
        if engine_base is None and projectile:
            engine_base = PROJECTILES.get(projectile, {}).get("damage", 0)
        if declared.name != native:
            return "rarity"
        if (engine_base or 0) != curve[0]:
            return "base"
        return "rounding"

    def test_every_spell_matches_its_curve_or_the_pinned_mismatch(self):
        found = {}
        no_curve = set()
        for name, (troop, tower) in SPELL_TABLE.items():
            source = spell_curve(name)
            if source is None:
                no_curve.add(name)
                continue
            _, curve, waves = source
            # A card plays at its real rarity's first level at least (main
            # 0fedb94, Battle.play_card), so the curve is read at that level.
            rarity = CARD_RARITY.get(shipped_card(name) or "")
            if any(value != waves * curve_value(curve, card_level_floor(level, rarity))
                   for value, level in zip(troop, LEVELS)):
                found[name] = self._kind(name)
        self.assertEqual(found, SPELL_CURVE_MISMATCH)
        self.assertEqual(no_curve, set(NO_SPELL_CURVE))

    def test_the_spell_disagreements_are_the_2023_curves(self):
        # Since 2026-12 the spell rows are the shipped tables' (Common-rebased,
        # real game > crforge), so the only disagreements left are with the
        # 2023 *_per_level curves the projectile rows still carry: Rocket and
        # BarbLog (Rare / Epic 2023 curves), Snowball (2023 base 75 vs the live
        # 70) and RoyalDelivery (2023 base 171 vs the live 150). Fireball, Log
        # and FireballSpell now match their curves.
        self.assertEqual(SPELL_CURVE_MISMATCH, {
            "Rocket": "rarity", "BarbLog": "rarity", "Snowball": "base",
            "RoyalDelivery": "base",
        })


class TowerShareTest(unittest.TestCase):
    """A direct damaging spell's tower loss is its troop hit times the share."""

    def test_the_published_crown_share_reaches_the_tower(self):
        # Single-hit spells take the share once, rounded once.
        # The shipped shares (2026-12; the 2023 rows had Zap/Freeze/Lightning/
        # Snowball -70, Log -80, Rocket -75).
        cases = {
            "Fireball": -77, "Zap": -75, "Log": -87,
            "Freeze": -75, "Lightning": -75, "Snowball": -75, "Rocket": -77,
            "FireballSpell": -77, "LogProjectileRolling": -87, "Rage": -75,
        }
        for name, percent in cases.items():
            troop, tower = SPELL_TABLE[name]
            for hit, taken in zip(troop, tower):
                self.assertEqual(taken, crown_tower_damage(percent, hit),
                                 "%s: %d of %d" % (name, taken, hit))

    def test_arrows_rounds_each_of_its_three_waves(self):
        # Arrows creates three projectiles; the tower takes the crown share of
        # each wave separately, so 3 x round(share) differs from round(3 x hit)
        # with the 2023 -75 share (54/78/93 vs the naive 53/76/92). The live
        # share is -80 (shipped ArrowsSpell; 75 at level 11, Supercell June 2026).
        troop, tower = SPELL_TABLE["Arrows"]
        self.assertEqual(SPELLS["Arrows"]["waves"], 3)
        for total, taken in zip(troop, tower):
            self.assertEqual(taken, 3 * crown_tower_damage(-80, total // 3))

    def test_the_full_damage_spells_take_full_tower_damage(self):
        for name in ("BarbLog", "RoyalDelivery"):
            troop, tower = SPELL_TABLE[name]
            self.assertEqual(tower, troop, name)


if __name__ == "__main__":
    unittest.main()
