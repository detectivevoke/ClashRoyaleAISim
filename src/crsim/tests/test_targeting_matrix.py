# Audit: what each shipped card row declares it can target, and what the
# targeting engine and a live battle actually do with each victim class.
#
# Method
# ------
# 1. The declared matrix is read straight from `crsim.card_data_all.CARDS`:
#    attacks_ground / attacks_air / target_only_buildings / target_only_troops,
#    one column per victim class (ground troop, air troop, building, princess
#    tower, king tower). 277 rows x 5 classes = 1,385 declarations.
# 2. The engine matrix asks `reference_validator_validate` the same question for
#    the `TargetingState` of a unit spawned from each row, against frozen dummy
#    victims (Knight / LavaHound / Tesla / the side-1 left PrincessTower / the
#    side-1 KingTower).
# 3. A representative attacker of each class is driven through a real battle
#    with `wait_ms=200000` victims: acquisition (the reference names the
#    victim), attack (the victim's HP falls) and damage per hit are recorded.
# 4. All 29 `target_only_buildings` rows are measured against a ground troop, a
#    building and a princess tower.
# 5. The Log/Fireball/Arrows masks and the instant-spell `hits_air`/`hits_ground`
#    columns are followed from the row to the damage that lands.
# 6. Rows whose declaration and behaviour disagree are measured and pinned.
#
# Measured 2026-11-30 at Battle level 11 (50 ms ticks, 1000 arena units/tile).
# Every assertion is the measured current behaviour, not an ideal.
#
# Representative attacker matrix (acquired, damage on the first hit):
#
#   attacker          ground   air      building  princess  king
#   ---------------   ------   -----    --------  --------  ----
#   Knight (melee)    yes 202  no  0    yes  202  yes  202  yes 202
#   Musketeer (ranged) yes 217 yes 217  yes  217  yes  217  yes 217
#   Minion (air)      yes 107  yes 107  yes  107  yes  107  yes 107
#   Cannon (building) yes 212  no  0    yes  212  yes  212  yes 212
#   Fireball (spell)  yes 688  yes 688  yes  688  yes  159  yes 159
#
# The two crown-tower columns take the row's crown-tower share (Fireball's -77%
# gives 159), while troops and buildings take the plain row damage.
#
# Re-pin causes (2026-11-30, after the crforge data authority and 6833d05):
#   * Minion 117 -> 107: MinionSpit's level-11 curve is the crforge projectile
#     row's 107.
#   * LavaHound/SuperLavaHound/SuperLavaHound2 54 -> 71 and Wallbreaker
#     392 -> 302: the merged crforge projectile rows (LavaHoundProjectile 28
#     Common, WallbreakerProjectile 118 Common).
#   * GoblinGiant 176 -> 162: its two SpearGoblinGiant children now carry the
#     new SpearGoblinGiantProjectile damage and hit first; the giant still skips
#     troops.
#   * SuperHogRider_Terry 350 -> 500: the generated row now carries
#     DashDamage=500, and the dash lands the first hit.
#   * Ram 271 -> 542: the generated row now carries its SpawnCharacter
#     RamRider/SpawnNumber 1, so the Ram body and its rider both land 271.
#   * minimum_range is enforced for the four 3500 rows (6833d05 copied it into
#     TargetingConfig), so 1000 is refused.
#   * Fisherbarrel now keeps target_only_troops; GoblinHut's air column is a
#     correct body column; RamRider still resolves to the Ram body.
#
# Known disagreements (all pinned below, see the report for the bug list):
#
#   * minimum_range is now read: BarbarianLauncher, GoblinCannon, Mortar and
#     Mortar_Owned publish 3500 and the targeting config carries 3500, so a
#     measured Mortar no longer attacks a Knight 1000 units away; it attacks at
#     5000, outside the minimum. (battle.Unit has passed the column since
#     6833d05; the earlier "never read" measurement is stale.)
#   * target_only_troops is now read for the row itself: Fisherbarrel's config
#     carries True, matching its row. RamRider publishes it too, but still
#     resolves to the `Ram` body, which is target_only_buildings. Ram's own
#     row now spawns a RamRider rider (also resolved to Ram), so both bodies
#     ignore the troop classes and hit buildings/towers. That body-resolution
#     inconsistency is still open.
#   * GoblinHut resolves to `GoblinHut_Rework`, the body the card catalogue
#     names; crforge now supplies that body's AttacksAir/AttackRange columns
#     (True/6000), so the measured hut acquires a flying LavaHound (it deals no
#     damage, being a spawner). The legacy GoblinHut card row still says
#     attacks_air=False/range=0: a correct new body column, not a targeting bug.
#   * Rows that publish attacks_ground=False / attacks_air=False are still
#     accepted by the validator as ground/building candidates, because the only
#     ground gate needs attacks_air=True. They have range 0 and damage 0, so the
#     behaviour is still "attacks nothing" (40 inert rows, pinned as a set).

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim import globals as G  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS  # noqa: E402
from crsim.targeting import (  # noqa: E402
    MODE_TAKE, AttackRange, SightRange, reference_validator_validate,
)

FREEZE_MS = 200000
VICTIM_CLASSES = ("ground", "air", "building", "princess", "king")

# The 4 rows that cannot be constructed from their own data at all. RoyalDelivery
# is a spell-delivery row with no body; the other three resolve to a `King_*`
# tower row that has no shipped stats.
UNSPAWNABLE_ROWS = {
    "Cannoneer": "King_CannonTowers has no shipped stats",
    "DaggerDuchess": "King_KnifeTowers has no shipped stats",
    "RoyalDelivery": "no body to spawn (spell delivery row)",
    "TowerPrincess": "King_PrincessTowers has no shipped stats",
}

# Declared flags the spawned unit does not apply. Values are
# (row value, value the targeting config carries).
KNOWN_FLAG_MISMATCHES = {
    # Correct new body column: GoblinHut resolves to GoblinHut_Rework, whose
    # crforge AttacksAir is True. The legacy GoblinHut card row says False
    # (test_data_conformance.PINNED_BODY_INCONSISTENCIES).
    "GoblinHut": {"attacks_air": (False, True)},
    # Same for the Furnace (2026-12-01 merge of the shipped-table data): the
    # FirespiritHut card plays the reworked Furnace_rework troop, which
    # attacks air (wiki: "Targets Air & Ground"); the retired building row
    # says False.
    "FirespiritHut": {"attacks_air": (False, True)},
    # Still-open body resolution: RamRider aliases to Ram, so Ram's
    # target_only_buildings/attacks_air replace the card row's flags and the
    # row's target_only_troops is dropped. Evidence: card_data_all.ALIASES
    # maps RamRider -> Ram; Ram publishes target_only_buildings=True.
    "RamRider": {
        "attacks_air": (True, False),
        "target_only_buildings": (False, True),
        "target_only_troops": (True, False),
    },
}

# minimum_range rows: empty because battle.Unit now copies the published column
# into TargetingConfig (battle.py:287, since 6833d05). Measured enforcement is
# pinned by MEASURED_MIN_RANGE, not by a mismatch set.
KNOWN_MIN_RANGE_MISMATCHES = {}

# Declared-vs-engine targeting disagreements for the rows whose body is not the
# row it is named after. Fisherbarrel no longer appears: 6833d05 copies its
# target_only_troops into the config, so declared and engine agree. Values are
# (declared, engine) per victim class.
KNOWN_MATRIX_MISMATCHES = {
    "GoblinHut": {"air": (False, True)},
    "FirespiritHut": {"air": (False, True)},   # plays Furnace_rework (see above)
    "RamRider": {
        "ground": (True, False), "air": (True, False),
        "building": (False, True), "princess": (False, True), "king": (False, True),
    },
}

# Measured attacker matrix: acquired on the victim (the reference names it, or
# the spell's damage lands) and damage on the first hit.
MEASURED_ATTACKER_MATRIX = {
    "Knight": {
        "ground": (True, 202), "air": (False, 0), "building": (True, 202),
        "princess": (True, 202), "king": (True, 202),
    },
    "Musketeer": {
        "ground": (True, 217), "air": (True, 217), "building": (True, 217),
        "princess": (True, 217), "king": (True, 217),
    },
    # MinionSpit's level-11 damage_per_level is 107 in the crforge table the
    # generator now merges; 117 was the stale pin.
    "Minion": {
        "ground": (True, 107), "air": (True, 107), "building": (True, 107),
        "princess": (True, 107), "king": (True, 107),
    },
    "Cannon": {
        "ground": (True, 212), "air": (False, 0), "building": (True, 212),
        "princess": (True, 212), "king": (True, 212),
    },
    "Fireball": {
        "ground": (True, 688), "air": (True, 688), "building": (True, 688),
        "princess": (True, 159), "king": (True, 159),
    },
}

# Victim placement and attacker spawn per victim class. Crown towers are the
# real side-1 towers; the engine has no way to freeze a tower, and both the
# princess and the king here are far enough from the other towers to be the
# closest candidate.
VICTIM_SPECS = {
    "ground": ("Knight", (9000, 17500), (9000, 16000)),
    "air": ("LavaHound", (9000, 17500), (9000, 16000)),
    "building": ("Tesla", (9000, 17500), (9000, 16000)),
    "princess": (None, (3500, 25500), (3500, 23500)),
    "king": (None, (9000, 29000), (9000, 27000)),
}

TARGET_ONLY_BUILDINGS_ROWS = frozenset({
    "Balloon", "BalloonHero", "BattleRam", "ElectroGiant", "ElixirGolem1",
    "ElixirGolem2", "ElixirGolem4", "Event_VoodooHog", "Giant", "GiantHero",
    "GoblinGiant", "Goblinstein", "Golem", "Golemite", "HogRider", "IceGolemite",
    "IceGolemiteHero", "LavaHound", "MegaMonk", "Ram", "RoyalGiant", "RoyalHog",
    "SkeletonBalloon", "SuperHogRider", "SuperHogRider_Terry", "SuperIceGolemite",
    "SuperLavaHound", "SuperLavaHound2", "VoodooHog", "Wallbreaker",
    # real game > crforge (2026-12): the shipped 16.635.8 rows set
    # TargetOnlyBuildings on these eight; they were not in the set before.
    "DarkPrinceHero_Mount", "GiantBuffer", "GoblinDemolisher_kamikaze_form",
    "Goblinstein", "MinionGiant", "SuspiciousBush",
    "TombstoneHero_Monster_Active", "Wallbreaker_mini",
})

# Rows that would land no hit of their own on the frozen Tesla or the tower in
# the measuring window, pinned to exactly (0, 0) instead of "> 0". Empty since
# 2026-12: the Goblin Demolisher's kamikaze form reads the shipped Kamikaze =
# true and breaks on the building with its 404 blast (it was (0, 0)), and the
# Suspicious Bush's first hit is its Bush Goblin's 256 (main's bush).
TARGET_ONLY_BUILDINGS_NO_FIRST_HIT = frozenset()

# Damage the first hit of every target_only_buildings row deals to a frozen
# Tesla (building column) and the side-1 left PrincessTower (tower column).
TARGET_ONLY_BUILDINGS_DAMAGE = {
    "Balloon": (640, 640),
    "BalloonHero": (640, 640),
    "BattleRam": (286, 286),
    # Re-pinned (was (184, 184)): the princess tower's first loss is now the
    # Zap Pack's 97 struck back at its own shot as the Giant walks in (real
    # game: Reflection 97 to towers, Electro Giant page), before the 184 hit.
    "ElectroGiant": (184, 97),
    "ElixirGolem1": (253, 253),
    "ElixirGolem2": (128, 128),
    "ElixirGolem4": (64, 64),
    "Event_VoodooHog": (44, 44),
    "Giant": (253, 253),
    "GiantHero": (253, 253),
    # Re-pinned 2026-12-01 (real-mech) from (162, 162): since 70c0402 the two
    # SpearGoblinGiant riders are not free children (crforge attaches them), so
    # the giant's own 176 is again the first hit the victim takes.
    # Re-pinned 2026-12-01 (riders) from (176, 176): the two Spear Goblins now
    # ride as attached riders (riders.py) and throw at buildings too; both
    # spears (81 each, level 11) land on the same tick before the Giant's punch.
    # Real game: the Goblin Giant's Spear Goblins attack independently of it,
    # air and ground (Fandom wiki Goblin_Giant).
    "GoblinGiant": (162, 162),
    "Goblinstein": (128, 128),  # the Monster (TABLE_FLAG_ROWS); 50 Common at level 11
    "Golem": (312, 312),
    "Golemite": (84, 84),
    "HogRider": (317, 317),
    "IceGolemite": (84, 84),
    "IceGolemiteHero": (84, 84),
    # LavaHoundProjectile is now crforge's Common Damage=28 row (was the client
    # Legendary 45), so level 11 lands 71 instead of 54.
    "LavaHound": (71, 71),
    "MegaMonk": (140, 140),
    # Re-pinned 2026-12-01 (real-mech) from (542, 542): since 70c0402 the rider
    # is not spawned as a free child (crforge attaches it); only the Ram's 271.
    "Ram": (271, 271),
    "RoyalGiant": (307, 307),
    "RoyalHog": (74, 74),
    # Added 2026-12-01 (building-mech-2): the bush has no hit (Damage 0); it
    # breaks on reaching the building and a Bush Goblin lands the first 256
    # (level 11, CT Bush Goblins damage 256).
    "SuspiciousBush": (256, 256),
    # real game > crforge (2026-12): SkeletonContainer death damage 64; was (52, 52).
    # Level-scaled since 2026-12-01 (data-shipped): 163 at level 11 (wiki).
    "SkeletonBalloon": (163, 163),
    "SuperHogRider": (320, 320),
    # The generated row carries crforge's DashDamage=500, but the row has no
    # DashCooldown, so it has no dasher (crforge CharacterEntity.java:790-791)
    # and its attack is the plain 350 hit. Re-pinned 2026-12-01 (real-mech) from
    # (500, 500): real game > crforge-port gap, the dash was an every-attack
    # side effect of the port.
    "SuperHogRider_Terry": (350, 350),
    "SuperIceGolemite": (121, 121),
    "SuperLavaHound": (71, 71),
    "SuperLavaHound2": (71, 71),
    "VoodooHog": (53, 53),
    # WallbreakerProjectile is now crforge's Common Damage=118 row (was the
    # client Epic 245), so level 11 lands 302 instead of 392.
    "Wallbreaker": (302, 302),
    # real game > crforge (2026-12): rows newly flagged TargetOnlyBuildings in
    # the shipped tables; first hits measured on the live rows.
    "DarkPrinceHero_Mount": (179, 179),
    "GiantBuffer": (153, 153),
    # (0, 0) -> 404: the shipped Kamikaze = true (data-shipped 2026-12).
    "GoblinDemolisher_kamikaze_form": (404, 404),
    "Goblinstein": (128, 128),
    "MinionGiant": (153, 153),
    "TombstoneHero_Monster_Active": (422, 422),
    "Wallbreaker_mini": (184, 184),
}

# The only target_only_buildings row that lets a spawned child damage the frozen
# Knight. GoblinGiant's row carries spawn_character=SpearGoblinGiant and
# spawn_number=2 (crforge character columns); the two children now carry
# SpearGoblinGiantProjectile's crforge damage and each lands 81, while the
# GoblinGiant itself never takes a Knight reference. Measured twice, tick 12.
# Re-pinned 2026-12-01 (real-mech) from {"GoblinGiant": 162}: since 70c0402 (the
# spawner due gate) the GoblinGiant's SpearGoblinGiant riders and the Ram's
# RamRider are no longer spawned as free children, matching crforge, where they
# are attached riders. Attached riders are not modelled, so nothing reaches the
# Knight now. Real-game gap still open: the Goblin Giant's Spear Goblins do shoot
# troops in the real game.
# Re-pinned 2026-12-01 (riders) from {}: attached riders are now modelled
# (src/crsim/riders.py, the development notes). Real game: the Goblin Giant's two
# Spear Goblins throw at troops (81 each at level 11; the first spear lands
# first), and the Ram Rider's rider throws her 104-damage bola at troops (Fandom
# wiki Goblin_Giant / Ram_Rider). The parent rows still never reference the Knight.
TARGET_ONLY_BUILDINGS_TROOP_DAMAGE = {"GoblinGiant": 81, "Ram": 104}

# minimum_range rows measured at 1000 (inside the published 3500) and at 5000
# (outside it): (acquired, damage). With the column now copied into the config
# the unit does not acquire at 1000 and does attack at 5000. GoblinCannon's
# 0 at 5000 is acquisition without damage inside the 200-tick window.
MEASURED_MIN_RANGE = {
    "BarbarianLauncher": {1000: (False, 0), 5000: (True, 2)},
    "GoblinCannon": {1000: (False, 0), 5000: (True, 0)},
    "Mortar": {1000: (False, 0), 5000: (True, 266)},
    "Mortar_Owned": {1000: (False, 0), 5000: (True, 266)},
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _new_unit(battle, side, card, x, y, wait_ms=0):
    """Spawns one card and returns its Unit (the first body carrying that card).

    An attached rider is skipped: the Ram's rider row is named RamRider, the same
    as the playable card alias, and riders are made before their parent (lower
    ids), so without the skip the helper would return the rider, not the Ram.
    """
    before = len(battle.units)
    battle._spawn(side, card, x, y, wait_ms=wait_ms)
    for unit in battle.units[before:]:
        if unit.card == card and not unit.entity.attached:
            return unit
    raise AssertionError("_spawn(%r) created no unit" % (card,))


def _declared(row):
    """The victim classes a data row says it may attack."""
    ground = bool(row.get("attacks_ground", False))
    air = bool(row.get("attacks_air", False))
    only_buildings = bool(row.get("target_only_buildings", False))
    only_troops = bool(row.get("target_only_troops", False))
    return {
        "ground": ground and not only_buildings,
        "air": air and not only_buildings,
        "building": ground and not only_troops,
        "princess": ground and not only_troops,
        "king": ground and not only_troops,
    }


def _declared_matrix():
    return {name: _declared(row) for name, row in CARDS.items()}


def _spawned_rows():
    """One Battle holding a unit for every constructible CARDS row."""
    battle = Battle()
    units = {}
    unspawnable = {}
    for name in CARDS:
        try:
            units[name] = _new_unit(battle, 0, name, 9000, 16000)
        except Exception as exc:  # pinned in UNSPAWNABLE_ROWS
            unspawnable[name] = "%s: %s" % (type(exc).__name__, exc)
    return battle, units, unspawnable


def _victim_views(battle):
    ground = _new_unit(battle, 1, "Knight", 20000, 40000, wait_ms=FREEZE_MS)
    air = _new_unit(battle, 1, "LavaHound", 20000, 42000, wait_ms=FREEZE_MS)
    building = _new_unit(battle, 1, "Tesla", 20000, 44000, wait_ms=FREEZE_MS)
    princess = next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == "left")
    king = next(u for u in battle.units if u.side == 1 and u.kind == "king")
    return {
        "ground": ground.view, "air": air.view, "building": building.view,
        "princess": princess.view, "king": king.view,
    }


def _validator_matrix(units, victims):
    return {
        name: {victim: bool(reference_validator_validate(u.target, victims[victim], MODE_TAKE))
               for victim in VICTIM_CLASSES}
        for name, u in units.items()
    }


def _effective_ranges(unit):
    """The attack and sight reach the targeting code compares (test_harness §6.6)."""
    attack = AttackRange.attack_range(unit.target)
    sight = SightRange.sight_range(unit.target)
    if G.ADD_CHARACTER_RANGE_TO_RADIUS:
        sight += unit.config.collision_radius
    return attack, sight


def _victim_unit(battle, victim_class):
    card, (x, y), _ = VICTIM_SPECS[victim_class]
    if card is not None:
        return _new_unit(battle, 1, card, x, y, wait_ms=FREEZE_MS)
    if victim_class == "princess":
        return next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == "left")
    return next(u for u in battle.units if u.side == 1 and u.kind == "king")


def _arm(battle, card):
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)


def _measure_attacker(card, victim_class, limit=200):
    """(acquired, damage, first_reference) for one attacker against one victim."""
    if card == "Fireball":
        battle = Battle(decks=((card,) * 8, (card,) * 8))
    else:
        battle = Battle()
    victim = _victim_unit(battle, victim_class)
    before = victim.hp.hit_points
    x, y = victim.entity.x, victim.entity.y

    if card == "Fireball":
        _arm(battle, card)
        if not battle.play_card(0, card, x, y):
            raise AssertionError("play_card refused %r" % (card,))
        for _ in range(limit):
            battle.step()
            after = victim.hp.hit_points if victim.hp is not None else 0
            if after < before:
                return True, before - after, "spell"
        return False, 0, "spell"

    _, _, (ax, ay) = VICTIM_SPECS[victim_class]
    unit = _new_unit(battle, 0, card, ax, ay)
    first_reference = None
    for _ in range(limit):
        battle.step()
        if first_reference is None and unit.target.reference is not None:
            first_reference = unit.target.reference.entity.name
        after = victim.hp.hit_points if victim.hp is not None else 0
        if after < before:
            return True, before - after, first_reference
    acquired = first_reference == victim.entity.name
    return acquired, 0, first_reference


def _measure_target_only_buildings(card, victim_class):
    """Measured HP loss (and references seen) of one target_only_buildings row."""
    battle = Battle()
    if victim_class == "troop":
        battle._spawn(1, "Knight", 9000, 17500, wait_ms=FREEZE_MS)
        victim = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        ax, ay, limit = 9000, 16000, 80
    elif victim_class == "building":
        battle._spawn(1, "Tesla", 9000, 17500, wait_ms=FREEZE_MS)
        victim = [u for u in battle.units if u.side == 1 and u.card == "Tesla"][-1]
        ax, ay, limit = 9000, 16000, 200
    else:
        victim = next(u for u in battle.units
                      if u.side == 1 and u.kind == "princess" and u.slot == "left")
        ax, ay, limit = 3500, 23500, 200
    before = victim.hp.hit_points
    unit = _new_unit(battle, 0, card, ax, ay)
    references = set()
    for _ in range(limit):
        battle.step()
        if unit.target.reference is not None:
            references.add(unit.target.reference.entity.name)
        after = victim.hp.hit_points if victim.hp is not None else 0
        if after < before:
            return before - after, references
    return 0, references


def _measure_min_range(card, distance, limit=200):
    """(acquired, damage) against a frozen Knight `distance` units up the lane."""
    battle = Battle()
    victim = _new_unit(battle, 1, "Knight", 9000, 16000 + distance, wait_ms=FREEZE_MS)
    before = victim.hp.hit_points
    unit = _new_unit(battle, 0, card, 9000, 16000)
    first_reference = None
    for _ in range(limit):
        battle.step()
        if first_reference is None and unit.target.reference is not None:
            first_reference = unit.target.reference.entity.name
        after = victim.hp.hit_points if victim.hp is not None else 0
        if after < before:
            return True, before - after
    return first_reference == victim.entity.name, 0


def _cast_at(card, victims, x, y, ticks=120):
    """Plays a spell once and returns (damage per victim, the first projectile)."""
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    _arm(battle, card)
    units = {name: _new_unit(battle, 1, name, vx, vy, wait_ms=FREEZE_MS)
             for name, (vx, vy) in victims.items()}
    before = {name: unit.hp.hit_points for name, unit in units.items()}
    if not battle.play_card(0, card, x, y):
        raise AssertionError("play_card refused %r" % (card,))
    projectile = None
    for _ in range(ticks):
        battle.step()
        if projectile is None and battle.projectiles:
            projectile = battle.projectiles[-1]
    damage = {name: before[name] - (unit.hp.hit_points if unit.hp is not None else 0)
              for name, unit in units.items()}
    return damage, projectile


# ---------------------------------------------------------------------------
# 1. The published matrix
# ---------------------------------------------------------------------------

class DeclaredMatrixTest(unittest.TestCase):
    def test_every_card_row_publishes_a_targeting_matrix(self):
        matrix = _declared_matrix()
        self.assertEqual(len(CARDS), 277)
        self.assertEqual(len(matrix) * len(VICTIM_CLASSES), 1385)
        counts = {victim: sum(1 for row in matrix.values() if row[victim])
                  for victim in VICTIM_CLASSES}
        # real game > crforge (2026-12): eight rows newly TargetOnlyBuildings in
        # the shipped tables drop their ground column; was ground 208
        self.assertEqual(counts, {"ground": 200, "air": 98, "building": 235,
                                  "princess": 235, "king": 235})
        attackers = sum(1 for row in CARDS.values()
                        if row.get("attacks_ground") or row.get("attacks_air"))
        self.assertEqual(attackers, 237)

        self.assertEqual(matrix["Knight"], {
            "ground": True, "air": False, "building": True,
            "princess": True, "king": True})
        self.assertEqual(matrix["Musketeer"], {
            "ground": True, "air": True, "building": True,
            "princess": True, "king": True})
        # target_only_buildings: no troop column, all three building columns.
        for name in ("HogRider", "LavaHound", "Giant", "Balloon"):
            self.assertEqual(matrix[name], {
                "ground": False, "air": False, "building": True,
                "princess": True, "king": True}, name)
        # target_only_troops: the only column it leaves is the ground troop.
        self.assertEqual(matrix["Fisherbarrel"], {
            "ground": True, "air": False, "building": False,
            "princess": False, "king": False})

        print("\nMATRIX: 277 rows x 5 victim classes = 1385 declarations; "
              "attacking rows=%d; per class=%s" % (attackers, counts))


# ---------------------------------------------------------------------------
# 2. The engine's answer for every row
# ---------------------------------------------------------------------------

class EngineMatrixTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.battle, cls.units, cls.unspawnable = _spawned_rows()
        cls.victims = _victim_views(cls.battle)
        cls.engine = _validator_matrix(cls.units, cls.victims)
        cls.declared = _declared_matrix()

    def test_the_four_unspawnable_rows_are_pinned(self):
        self.assertEqual(set(self.unspawnable), set(UNSPAWNABLE_ROWS))
        print("\nUNSPAWNABLE: %s" % sorted(self.unspawnable))

    def test_engine_config_reproduces_every_published_flag(self):
        flag_mismatches = {}
        min_range_mismatches = {}
        for name, unit in self.units.items():
            row = CARDS[name]
            cfg = unit.config
            bad = {}
            for flag in ("attacks_ground", "attacks_air",
                         "target_only_buildings", "target_only_troops"):
                if flag in row and bool(row[flag]) != bool(getattr(cfg, flag)):
                    bad[flag] = (bool(row[flag]), bool(getattr(cfg, flag)))
            if bad:
                flag_mismatches[name] = bad
            declared_min = row.get("minimum_range", 0) or 0
            if declared_min != (cfg.minimum_range or 0):
                min_range_mismatches[name] = (row.get("range", 0), declared_min,
                                              cfg.minimum_range or 0)

        self.assertEqual(flag_mismatches, KNOWN_FLAG_MISMATCHES)
        self.assertEqual(min_range_mismatches, KNOWN_MIN_RANGE_MISMATCHES)
        print("\nFLAG MISMATCHES: %s" % flag_mismatches)
        print("MIN RANGE MISMATCHES: %s" % min_range_mismatches)

    def test_effective_sight_covers_effective_attack(self):
        raw_violations = {}
        effective_violations = {}
        crown_violations = {}
        for name, unit in self.units.items():
            cfg = unit.config
            if cfg.sight_range < cfg.range:
                raw_violations[name] = (cfg.sight_range, cfg.range)
            attack, sight = _effective_ranges(unit)
            if sight < attack:
                effective_violations[name] = (sight, attack)
            if sight + G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS < attack:
                crown_violations[name] = (
                    sight + G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS, attack)

        self.assertEqual(raw_violations, {})
        self.assertEqual(effective_violations, {})
        self.assertEqual(crown_violations, {})
        crown = G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS
        print("\nSIGHT: %d rows -> raw violations=%d, effective violations=%d, "
              "with crown bonus (+%d) violations=%d"
              % (len(self.units), len(raw_violations),
                 len(effective_violations), crown, len(crown_violations)))

    def test_engine_accepts_the_matrix_each_row_declares(self):
        differences = {}
        for name, engine_row in self.engine.items():
            declared = self.declared[name]
            bad = {victim: (declared[victim], engine_row[victim])
                   for victim in VICTIM_CLASSES
                   if declared[victim] != engine_row[victim]}
            if bad:
                differences[name] = bad

        # Rows that publish no attack at all are inert: the validator's only
        # ground gate needs attacks_air, so it still accepts ground/building
        # candidates for them. They have range 0 and damage 0, so the behaviour
        # is still "attacks nothing". No other row may diverge.
        inert = {name for name, row in CARDS.items()
                 if not (row.get("attacks_ground") or row.get("attacks_air"))}
        self.assertEqual(len(inert), 40)
        expected_inert = {"ground": (False, True), "building": (False, True),
                          "princess": (False, True), "king": (False, True)}
        for name in inert:
            self.assertEqual(differences[name], expected_inert, name)
        for name, expected in KNOWN_MATRIX_MISMATCHES.items():
            self.assertEqual(differences[name], expected, name)
        self.assertEqual(set(differences), inert | set(KNOWN_MATRIX_MISMATCHES))

        meaningful = {name: differences[name] for name in KNOWN_MATRIX_MISMATCHES}
        print("\nENGINE MATRIX: %d rows checked; %d inert no-attack rows; "
              "meaningful disagreements=%s" % (len(self.engine), len(inert), meaningful))


# ---------------------------------------------------------------------------
# 3. The measured attacker x victim matrix
# ---------------------------------------------------------------------------

class AttackerMatrixTest(unittest.TestCase):
    def test_representative_attackers_against_every_victim_class(self):
        measured = {}
        references = {}
        for card in MEASURED_ATTACKER_MATRIX:
            measured[card] = {}
            references[card] = {}
            for victim_class in VICTIM_CLASSES:
                acquired, damage, reference = _measure_attacker(card, victim_class)
                measured[card][victim_class] = (acquired, damage)
                references[card][victim_class] = reference

        self.assertEqual(measured, MEASURED_ATTACKER_MATRIX)

        # The four troop/building attackers are described by their row flags, and
        # every measured acquisition agrees with the declared matrix.
        for card in ("Knight", "Musketeer", "Minion", "Cannon"):
            declared = _declared(CARDS[card])
            for victim_class in VICTIM_CLASSES:
                self.assertEqual(measured[card][victim_class][0],
                                 declared[victim_class],
                                 "%s vs %s" % (card, victim_class))

        print("\nATTACKER MATRIX (measured / declared):")
        for card in MEASURED_ATTACKER_MATRIX:
            print("  %-10s %s" % (card, measured[card]))
        print("  first references: %s" % references)


# ---------------------------------------------------------------------------
# 4. target_only_buildings rows
# ---------------------------------------------------------------------------

class TargetOnlyBuildingsTest(unittest.TestCase):
    def test_all_target_only_buildings_rows_skip_troops_and_hit_buildings(self):
        present = {name for name, row in CARDS.items()
                   if row.get("target_only_buildings")}
        self.assertEqual(present, TARGET_ONLY_BUILDINGS_ROWS)
        # real game > crforge (2026-12): eight rows newly building-only; was 29
        self.assertEqual(len(present), 37)

        measured = {}
        failures = {}
        for name in sorted(TARGET_ONLY_BUILDINGS_ROWS):
            troop_damage, troop_refs = _measure_target_only_buildings(name, "troop")
            building_damage, _ = _measure_target_only_buildings(name, "building")
            tower_damage, _ = _measure_target_only_buildings(name, "princess")
            measured[name] = (building_damage, tower_damage)
            expected_troop = TARGET_ONLY_BUILDINGS_TROOP_DAMAGE.get(name, 0)
            # The row itself must never reference the Knight. A spawned child may
            # land its own damage (GoblinGiant's two SpearGoblinGiant); that is
            # pinned by TARGET_ONLY_BUILDINGS_TROOP_DAMAGE, not hidden here.
            if troop_damage != expected_troop or "Knight" in troop_refs:
                failures[name] = ("troop", troop_damage, sorted(troop_refs))
            if name in TARGET_ONLY_BUILDINGS_NO_FIRST_HIT:
                if building_damage != 0:
                    failures[name + "/no-hit"] = (building_damage, tower_damage)
            else:
                if building_damage <= 0:
                    failures[name + "/building"] = building_damage
                if tower_damage <= 0:
                    failures[name + "/tower"] = tower_damage

        self.assertEqual(failures, {})
        self.assertEqual(measured, TARGET_ONLY_BUILDINGS_DAMAGE)
        self.assertEqual(measured["HogRider"], (317, 317))
        self.assertEqual(measured["LavaHound"], (71, 71))
        self.assertEqual(measured["Giant"], (253, 253))
        print("\nTARGET_ONLY_BUILDINGS: %d rows; the rows themselves ignore the "
              "frozen Knight (no reference) and hit the Tesla and PrincessTower; "
              "spawned children add %d Knight damage; damage=%s"
              % (len(measured), sum(TARGET_ONLY_BUILDINGS_TROOP_DAMAGE.values()),
                 measured))


# ---------------------------------------------------------------------------
# 5. Spell air/ground masks end to end
# ---------------------------------------------------------------------------

class SpellMaskTest(unittest.TestCase):
    def test_arrows_and_fireball_hit_air_and_ground(self):
        for card, projectile, expected in (
                ("Arrows", "ArrowsSpell", 366),
                ("Fireball", "FireballSpell", 688)):
            self.assertEqual(SPELLS[card]["projectile"], projectile)
            self.assertIs(PROJECTILES[projectile]["aoe_to_air"], True)
            self.assertIs(PROJECTILES[projectile]["aoe_to_ground"], True)
            damage, projectile_object = _cast_at(
                card, {"Knight": (9000, 17000), "LavaHound": (9300, 17000)},
                9150, 17000)
            self.assertTrue(projectile_object.hits_air)
            self.assertTrue(projectile_object.hits_ground)
            self.assertEqual(damage, {"Knight": expected, "LavaHound": expected})
            print("\n%s: air/ground mask %s/%s -> %s"
                  % (card, projectile_object.hits_air,
                     projectile_object.hits_ground, damage))

    def test_the_logs_rolling_corridor_filters_air(self):
        self.assertEqual(SPELLS["Log"]["projectile"], "LogProjectileRolling")
        self.assertIs(PROJECTILES["LogProjectileRolling"]["aoe_to_air"], False)
        self.assertIs(PROJECTILES["LogProjectileRolling"]["aoe_to_ground"], True)

        damage, projectile = _cast_at(
            "Log", {"Knight": (9000, 14000), "LavaHound": (9000, 14500)},
            9000, 10000, ticks=200)
        self.assertTrue(projectile.rolling)
        self.assertFalse(projectile.hits_air)
        self.assertTrue(projectile.hits_ground)
        # real game > crforge (2026-12): shipped Log row 268 at level 11; was 614
        self.assertEqual(damage, {"Knight": 268, "LavaHound": 0})

        # The rolling pass reads its own hits_air column: flipping it on the live
        # roll makes the same flyer take the row's 268 (was 614). This proves the air unit
        # was spared by the rolling filter, not by the impact area helper.
        battle = Battle(decks=(("Log",) * 8, ("Log",) * 8))
        _arm(battle, "Log")
        knight = _new_unit(battle, 1, "Knight", 9000, 14000, wait_ms=FREEZE_MS)
        hound = _new_unit(battle, 1, "LavaHound", 9000, 14500, wait_ms=FREEZE_MS)
        knight_before, hound_before = knight.hp.hit_points, hound.hp.hit_points
        self.assertTrue(battle.play_card(0, "Log", 9000, 10000))
        battle.step()
        flipping = battle.projectiles[-1]
        flipping.hits_air = True
        for _ in range(200):
            battle.step()
            if not battle.projectiles:
                break
        # real game > crforge (2026-12): Log 268 at level 11; was 614
        self.assertEqual(knight_before - knight.hp.hit_points, 268)
        self.assertEqual(hound_before - hound.hp.hit_points, 268)
        print("Log: rolling hits_air=False -> air spared (0); flipped True -> 268")

    def test_instant_spell_row_flags_reach_area_damage(self):
        self.assertIs(SPELLS["Zap"]["hits_air"], True)
        self.assertIs(SPELLS["Zap"]["hits_ground"], True)
        self.assertIs(SPELLS["Earthquake"]["hits_air"], False)
        self.assertIs(SPELLS["Earthquake"]["hits_ground"], True)

        zap, _ = _cast_at("Zap", {"Knight": (9000, 17000), "LavaHound": (9000, 19000)},
                          9000, 17500, ticks=40)
        earthquake, _ = _cast_at(
            "Earthquake", {"Knight": (9000, 17000), "LavaHound": (9000, 19000)},
            9000, 17500, ticks=120)
        self.assertEqual(zap, {"Knight": 192, "LavaHound": 192})
        # real game > crforge (2026-12): Earthquake dps 32 -> 243 troop total; was 297
        self.assertEqual(earthquake, {"Knight": 243, "LavaHound": 0})
        print("\nZap hits_air=True -> %s; Earthquake hits_air=False -> %s"
              % (zap, earthquake))


# ---------------------------------------------------------------------------
# 6. minimum_range and the rows whose body/declaration disagree
# ---------------------------------------------------------------------------

class MinimumRangeTest(unittest.TestCase):
    def test_published_minimum_range_is_enforced(self):
        for name, measurements in MEASURED_MIN_RANGE.items():
            row = CARDS[name]
            declared_min = row.get("minimum_range", 0) or 0
            self.assertGreater(declared_min, 1000, name)
            self.assertGreater(row.get("range", 0), declared_min, name)
            battle = Battle()
            unit = _new_unit(battle, 0, name, 9000, 16000)
            self.assertEqual(unit.config.minimum_range, declared_min, name)
            self.assertEqual(_measure_min_range(name, 1000),
                             measurements[1000], name)
            self.assertEqual(_measure_min_range(name, 5000),
                             measurements[5000], name)

        print("\nMINIMUM RANGE: published and applied 3500; measured at 1000 "
              "(inside, refused) / 5000 (outside, attacks): %s"
              % MEASURED_MIN_RANGE)


class FlagVersusBehaviourTest(unittest.TestCase):
    def test_ram_rider_behaves_as_its_resolved_ram_body(self):
        row = CARDS["RamRider"]
        self.assertIs(row["attacks_ground"], True)
        self.assertIs(row["attacks_air"], True)
        self.assertIs(row["target_only_buildings"], False)
        self.assertIs(row["target_only_troops"], True)

        battle = Battle()
        unit = _new_unit(battle, 0, "RamRider", 9000, 16000)
        self.assertIs(unit.config.attacks_ground, True)
        self.assertIs(unit.config.attacks_air, False)
        self.assertIs(unit.config.target_only_buildings, True)
        self.assertIs(unit.config.target_only_troops, False)

        ground = _measure_target_only_buildings("RamRider", "troop")[0]
        air_refs = set()
        battle = Battle()
        victim = _new_unit(battle, 1, "LavaHound", 9000, 17500, wait_ms=FREEZE_MS)
        before = victim.hp.hit_points
        ram = _new_unit(battle, 0, "RamRider", 9000, 16000)
        for _ in range(80):
            battle.step()
            if ram.target.reference is not None:
                air_refs.add(ram.target.reference.entity.name)
        air_damage = before - victim.hp.hit_points
        building = _measure_target_only_buildings("RamRider", "building")[0]
        tower = _measure_target_only_buildings("RamRider", "princess")[0]

        # Re-pinned 2026-12-01 (riders) from 0: the Ram's attached rider throws
        # her bola at troops (104 at level 11; real game, Fandom wiki Ram_Rider).
        # The Ram body itself still only takes buildings.
        self.assertEqual(ground, 104)
        # Re-pinned 2026-12-01 (riders) from 0: the rider's row is
        # TargetOnlyTroops with AttacksAir, so her bola hits the air troop
        # (3 x 104 in 80 ticks). Real game: the Ram Rider's bola snares air and
        # ground troops. The Ram body never references the LavaHound.
        self.assertEqual(air_damage, 312)
        self.assertNotIn("LavaHound", air_refs)
        # Re-pinned 2026-12-01 (real-mech) from (542, 542): since 70c0402 the
        # rider is not spawned as a free child (crforge attaches it), so only the
        # Ram body lands its 271. Real game: one Ram Rider body.
        self.assertEqual((building, tower), (271, 271))
        print("\nRamRider: declared ground/air=True, buildings=False; measured "
              "ground=104 air=312 (rider bola; Ram refs=%s) building=271 tower=271"
              % sorted(air_refs))

    def test_goblin_hut_acquires_air_although_its_row_forbids_it(self):
        row = CARDS["GoblinHut"]
        self.assertIs(row["attacks_air"], False)
        self.assertEqual(row["range"], 0)

        battle = Battle()
        unit = _new_unit(battle, 0, "GoblinHut", 9000, 16000)
        self.assertIs(unit.config.attacks_air, True)
        self.assertEqual(unit.config.range, 6000)

        battle = Battle()
        hound = _new_unit(battle, 1, "LavaHound", 9000, 17500, wait_ms=FREEZE_MS)
        before = hound.hp.hit_points
        hut = _new_unit(battle, 0, "GoblinHut", 9000, 16000)
        references = set()
        for _ in range(80):
            battle.step()
            if hut.target.reference is not None:
                references.add(hut.target.reference.entity.name)
        self.assertIn("LavaHound", references)
        self.assertEqual(hound.hp.hit_points, before)  # spawner: acquires, deals no damage
        print("\nGoblinHut: row attacks_air=False/range=0, body attacks_air=True/"
              "range=6000; measured references=%s, air damage=0"
              % sorted(references))

    def test_fisherbarrel_keeps_target_only_troops(self):
        row = CARDS["Fisherbarrel"]
        self.assertIs(row["target_only_troops"], True)
        self.assertEqual(row["hitpoints"], 0)

        battle = Battle()
        unit = _new_unit(battle, 0, "Fisherbarrel", 9000, 16000)
        # 6833d05 copies target_only_troops from the row into the config, so the
        # old "flag dropped" pin is stale. With 0 hit points there is still no
        # body that could demonstrate the flag in a battle.
        self.assertIs(unit.config.target_only_troops, True)
        self.assertIsNone(unit.hp)
        print("\nFisherbarrel: target_only_troops declared True, config=True; "
              "0 hitpoints, so no behaviour can be measured")


if __name__ == "__main__":
    unittest.main()
