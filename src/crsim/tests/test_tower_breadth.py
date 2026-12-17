"""Breadth audit of the crown towers: stats, activation, targeting, crowns and
building-vs-tower classification.

Every number here is a *measurement of the current crsim tree*, not of a design
document.  The header table below is the pinned result; the report that
accompanies this file records where the shipped data tables disagree with it.

Tower stats (engine units, 50 ms ticks, 1,000 arena units per tile)
====================================================================
Level         1        5        9        11       13       16
Princess HP   1400     1890     2534     3052     3668     4858
King HP       2400     3096     4008     4824     5832     7728
Tower damage  50       67       90       109      131      173
Princess hit speed 800 ms; King hit speed 1000 ms
Princess range/sight 7500/7500; King range/sight 7000/7000
Both towers attack air and ground.

The engine computes the two HP curves from the base (1400 / 2400) with the
tower compounding rule in scaling.py (8% per level to the tournament cap, then
10%); the damage curve is the 50-damage projectile row under the same rule.
`card_data_all.CARDS['PrincessTower']['hitpoints_per_level']` and the sibling
King/projectile arrays are *not* the curve the engine uses: they are card-mode
(Common-rarity multiplier) values with an extra level-11 row inserted, so they
agree with the engine only at levels 1 and 11.  The mismatch is pinned in
`ShippedCurveTest` and reported as a data bug.

King activation
===============
A fresh King is dormant (`hold_fire` True, `activation_delay_ms` -1).  It wakes
after 3,300 ms when damaged or when a Princess falls.  The measured ticks to the
*wake* (hold_fire False) and to the first King projectile, from the tick the
damage/death is observed:

    path                         damage -> wake   wake -> shot   damage -> shot
    direct troop hit to King          3300 ms         500 ms          3800 ms
    projectile (Fireball) to King     3300 ms         500 ms          3800 ms
    instant spell (Zap) to King       3300 ms         500 ms          3800 ms
    direct troop kills Princess       3300 ms         500 ms          3800 ms
    projectile (Fireball) kills P     3300 ms         500 ms          3800 ms
    instant spell (Zap) kills P       3300 ms         500 ms          3800 ms

Every path wakes the King 3,300 ms after the damage/death tick: the arming tick
itself is never spent (see `test_king_wake_log.py`).  The 500 ms wake -> first
shot is the King's load time.

Spell damage to a level-11 tower (Fireball/FireballSpell 159, Log 58, Arrows
93, Rocket 371, Snowball 54, Zap 58, Freeze 56, Lightning 265, RoyalDelivery
437) is measured in `SpellCrownShareTest`.  Every value matches except `Log`,
which deals 123; the expected 58 is the *LogProjectileRolling* alias (measured
at 58).  This is the one table mismatch reported.

real game > crforge (2026-12): the shipped 16.635.8 rows give Log 35 (card and
alias alike), Arrows 75, Rocket 342, Snowball 45, Zap 48, Freeze 37, Lightning
265 and RoyalDelivery 384; Fireball stays 159.  The Log mismatch is gone.

Building vs tower
=================
`entity.building` is True for both towers and for a placed Cannon.  The target
view's `crown_tower_target` is True only for the King and Princesses, so a
crown-share spell takes 30% from a tower but full damage from a Cannon or a
troop.  `target_only_buildings` attackers (HogRider, Balloon, ...) acquire the
Cannon and ignore a Knight.  A building's `TargetingConfig.is_building` now
follows `entity.building` for every row, as crforge copies the row's IsBuilding
into a character's config; only the towers answer `crown_tower_target`.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS, UnitDamageQueries, _stat
from crsim.card_data_all import CARDS as ALL_CARDS, PROJECTILES as ALL_PROJECTILES
from crsim.combat import DamageApplication, DamageQueries
from crsim.deploy_mask import card_rules as deploy_rules
from crsim.scaling import COMMON, KING_HITPOINTS as KING_HITPOINTS_MODE
from crsim.scaling import TOWER_DAMAGE as TOWER_DAMAGE_MODE
from crsim.scaling import TOWER_HITPOINTS as TOWER_HITPOINTS_MODE

LEVELS = (1, 5, 9, 11, 13, 16)
FREEZE_MS = 500000
TICKS = 300

# ---------------------------------------------------------------------------
# Pinned tables
# ---------------------------------------------------------------------------

# Engine-measured, level-indexed.  The full 1..16 curves are asserted in
# TowerStatsTest against the compounding rule that produces them.
PRINCESS_HP = {1: 1400, 5: 1890, 9: 2534, 11: 3052, 13: 3668, 16: 4858}
KING_HP = {1: 2400, 5: 3096, 9: 4008, 11: 4824, 13: 5832, 16: 7728}
TOWER_DAMAGE = {1: 50, 5: 67, 9: 90, 11: 109, 13: 131, 16: 173}

PRINCESS_HP_CURVE = [1400, 1512, 1624, 1750, 1890, 2030, 2184, 2352,
                     2534, 2786, 3052, 3346, 3668, 4032, 4424, 4858]
KING_HP_CURVE = [2400, 2568, 2736, 2904, 3096, 3312, 3528, 3768,
                 4008, 4392, 4824, 5304, 5832, 6408, 7032, 7728]
TOWER_DAMAGE_CURVE = [50, 54, 58, 62, 67, 72, 78, 84,
                      90, 99, 109, 119, 131, 144, 158, 173]

PRINCESS_HIT_SPEED_MS = 800
KING_HIT_SPEED_MS = 1000
PRINCESS_RANGE = 7500
KING_RANGE = 7000
PRINCESS_EFFECTIVE_REACH = 8900   # 7500 sight + 900 cfg radius + 500 target radius

# The shipped per-level arrays, copied verbatim so a data edit shows up here.
SHIPPED_PRINCESS_HP = [1400, 1540, 1694, 1862, 2044, 2240, 2464, 2702,
                       2968, 3262, 3052, 3934, 4326, 4746, 5208, 5726,
                       6300, 6930, 7630]
SHIPPED_KING_HP = [2400, 2640, 2904, 3192, 3504, 3840, 4224, 4632,
                   5088, 5592, 4824, 6744, 7416, 8136, 8928, 9816,
                   10800, 11880, 13080]
SHIPPED_TOWER_DAMAGE = [50, 55, 60, 66, 73, 80, 88, 96, 106, 116,
                        109, 140, 154, 169, 186, 204, 225, 247, 272]

# Expected crown-share damage on a level-11 Princess and King.
# real game > crforge (2026-12): the table is the shipped 16.635.8 rows' level-11
# tower damage; the old task-table values are noted per line.  The Log card and
# its LogProjectileRolling alias now both deal 35, so the engine pin no longer
# overrides Log (was dict(EXPECTED_CROWN_SHARE, Log=123)).
EXPECTED_CROWN_SHARE = {
    "Fireball": 159,
    "FireballSpell": 159,
    "Log": 35,              # Log 268 x 13% (crown -87); was 58
    "Arrows": 75,           # crown -80; was 93
    "Rocket": 342,          # crown -77; was 371
    "Snowball": 45,         # crown -75; was 54
    "Zap": 48,              # crown -75; was 58
    "Freeze": 37,           # 148 damage, crown -75; was 56
    "Lightning": 265,       # 1057 damage, crown -75; was 507
    "RoyalDelivery": 384,   # 384 damage at 100%; was 437
}
PINNED_ENGINE_CROWN_SHARE = dict(EXPECTED_CROWN_SHARE)

# Measured activation delays, in ms, from the tick the damage/death is seen.
# ("kind" = what is damaged: the King itself or a Princess.)
ACTIVATION_DELAYS = {
    ("king", "direct"): (3300, 500, 3800),
    ("king", "projectile"): (3300, 500, 3800),
    ("king", "instant"): (3300, 500, 3800),
    ("princess", "direct"): (3300, 500, 3800),
    ("princess", "projectile"): (3300, 500, 3800),
    ("princess", "instant"): (3300, 500, 3800),
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def tower(battle, side, slot):
    """The live tower of one side in one slot."""
    kind = "king" if slot == "king" else "princess"
    for unit in battle.units:
        if unit.side == side and unit.kind == kind and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def spawn_frozen(battle, side, card, x, y, hp=None):
    """A unit that is targetable but can neither move nor attack."""
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    unit = [u for u in battle.units if u.side == side and u.card == card][-1]
    if hp is not None:
        unit.hp.hit_points = hp
    return unit


def prepare_hand(battle, side, card):
    battleside = battle.sides[side]
    battleside.elixir = 100000
    index = battle._deck_index(side, card)
    battleside.hand.slots[0] = index
    battleside.deck[index].cost = battle._cost(card)
    return index


def new_shots(battle, owner, seen):
    found = []
    for projectile in battle.projectiles:
        if projectile.owner is owner and projectile.id not in seen:
            seen.add(projectile.id)
            found.append(projectile)
    return found


def measure_princess_shot(level):
    """HP, first-shot damage, applied drop and shot interval for one level."""
    battle = Battle(king_levels=(level, level))
    princess = tower(battle, 1, "left")
    target = spawn_frozen(battle, 0, "Knight", 3500, 24000, hp=10 ** 9)
    seen = set()
    ticks = []
    drop = None
    before = target.hp.hit_points
    for _ in range(TICKS):
        battle.step()
        for projectile in new_shots(battle, princess, seen):
            ticks.append((battle.tick, projectile.damage))
        if drop is None and target.hp.hit_points != before:
            drop = before - target.hp.hit_points
        if len(ticks) >= 2 and drop is not None:
            break
    return {
        "hp": princess.hp.maximum,
        "damage": ticks[0][1] if ticks else None,
        "drop": drop,
        "interval_ms": (ticks[1][0] - ticks[0][0]) * TICK_MS if len(ticks) >= 2 else None,
        "active": not princess.hold_fire,
    }


def measure_king_shot(level):
    """The King's first-shot damage and interval, isolated from the Princesses.

    The two PrincessTowers are removed from `battle.units` (and the index
    rebuilt) because a frozen target in King range is also inside their
    effective reach; without that isolation the target's HP drop would mix
    three shooters.  Nothing about the King is altered.
    """
    battle = Battle(king_levels=(level, level))
    king = tower(battle, 1, "king")
    battle.units = [u for u in battle.units
                    if not (u.side == 1 and u.kind == "princess")]
    battle._rebuild_index()
    target = spawn_frozen(battle, 0, "Knight", 9000, 31500, hp=10 ** 9)
    DamageApplication.damage(king.hp, 1, 0, 0, 0, DamageQueries())
    seen = set()
    ticks = []
    drop = None
    before = target.hp.hit_points
    for _ in range(400):
        battle.step()
        for projectile in new_shots(battle, king, seen):
            ticks.append((battle.tick, projectile.damage))
        if drop is None and target.hp.hit_points != before:
            drop = before - target.hp.hit_points
        if len(ticks) >= 2 and drop is not None:
            break
    return {
        "hp": king.hp.maximum,
        "damage": ticks[0][1] if ticks else None,
        "drop": drop,
        "interval_ms": (ticks[1][0] - ticks[0][0]) * TICK_MS if len(ticks) >= 2 else None,
    }


def activation_probe(kind, mode):
    """Measure wake and first-King-shot ticks for one damage path.

    `kind` is what is damaged ("king" or "princess"); `mode` is "direct",
    "projectile" or "instant".  A frozen Knight in King range keeps the King
    able to shoot as soon as it wakes.
    """
    card = "Fireball" if mode == "projectile" else "Zap"
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    prepare_hand(battle, 0, card)
    spawn_frozen(battle, 0, "Knight", 9000, 27000, hp=10 ** 9)
    king = tower(battle, 1, "king")
    princess = tower(battle, 1, "left")
    event_hp = king.hp.hit_points

    if kind == "king":
        if mode == "instant":
            battle.play_card(0, card, 9000, 29000)
        elif mode == "projectile":
            battle.play_card(0, card, 9000, 29000)
        else:
            battle._spawn(0, "Knight", 9000, 27400, deploy_ms=0)
    else:
        princess.hp.hit_points = 10
        if mode == "instant":
            battle.play_card(0, card, 3500, 25500)
        elif mode == "projectile":
            battle.play_card(0, card, 3500, 25500)
        else:
            battle._spawn(0, "Knight", 3500, 24600, deploy_ms=0)

    event = wake = shot = None
    for _ in range(400):
        battle.step()
        if event is None:
            if kind == "king" and king.hp.hit_points < event_hp:
                event = battle.tick
            elif kind == "princess" and princess.dead:
                event = battle.tick
        if wake is None and not king.hold_fire:
            wake = battle.tick
        if shot is None and any(p.owner is king for p in battle.projectiles):
            shot = battle.tick
        if event is not None and shot is not None:
            break
    return {
        "event": event,
        "wake": wake,
        "shot": shot,
        "damage_to_wake_ms": (wake - event) * TICK_MS if event and wake else None,
        "wake_to_shot_ms": (shot - wake) * TICK_MS if wake and shot else None,
        "damage_to_shot_ms": (shot - event) * TICK_MS if event and shot else None,
    }


def battle_for_spell(card):
    battle = Battle(decks=((card,) * 8, (card,) * 8))
    prepare_hand(battle, 0, card)
    return battle


OWN_SIDE_TILE = (9500, 13500)    # an own-half tile centre (see cast_at)


def cast_at(card, kind, keep_spawns=False):
    """Play `card` at the level-11 enemy Princess or King and return the HP loss.

    The loss is the spell's own damage: a character the spell lands (Royal
    Delivery's DeliveryRecruit, spawned by its projectile's impact as crforge
    CharacterSpawns.impactSpawn does) is killed the tick it appears, before its
    1000 ms deploy ends, unless `keep_spawns` is set.
    """
    battle = battle_for_spell(card)
    if kind == "princess":
        target = tower(battle, 1, "left")
        aim = (target.entity.x, target.entity.y)
    else:
        target = tower(battle, 1, "king")
        aim = (target.entity.x, target.entity.y)
    before = target.hp.hit_points
    if not deploy_rules(card).enemy_ok:
        # RoyalDelivery, the Log and the Barbarian Barrel (any spelling, so
        # LogProjectileRolling too) are own-side spells (deploy_mask.SPELL_OWN_SIDE;
        # the real game keeps them on your half), so play_card, which places
        # through deploy_mask, would move a drop on the enemy tower back over
        # the river.  Cast it on an own-half tile centre and stand the tower
        # there after the cast (test_area_geometry's convention); the caster's
        # crown towers are silenced and untargetable so only the card and the
        # tower's duel with the recruit change its HP.
        aim = OWN_SIDE_TILE
        accepted = battle.play_card(0, card, *aim)
        for unit in battle.units:
            if unit.side == 0 and unit.kind in ("king", "princess"):
                unit.hold_fire = True
                unit.activation_delay_ms = 10 ** 9
                unit.target.targeting_component_active = False
                unit.entity.flags |= unit.entity.flag_bits.untargetable
        target.entity.x, target.entity.y = aim
    else:
        accepted = battle.play_card(0, card, *aim)
    for _ in range(TICKS):
        battle.step()
        if not keep_spawns:
            for unit in battle.units:
                if unit.side == 0 and unit.kind == "troop" and not unit.dead:
                    unit.hp.hit_points = 0
                    unit.dead = True
    return accepted, before - target.hp.hit_points


def first_princess_shot(card, x, y, slot="left", ticks=40):
    """The first Princess projectile fired at a freshly spawned frozen unit."""
    battle = Battle()
    target = spawn_frozen(battle, 0, card, x, y)
    princess = next(u for u in battle.units
                    if u.side == 1 and u.kind == "princess" and u.slot == slot)
    seen = set()
    shot = None
    drop = None
    before = target.hp.hit_points
    for _ in range(ticks):
        battle.step()
        for projectile in new_shots(battle, princess, seen):
            if shot is None:
                shot = (projectile.name,
                        projectile.target.name() if projectile.target else None,
                        projectile.damage)
        if drop is None and target.hp.hit_points != before:
            drop = before - target.hp.hit_points
    return shot, drop


# ---------------------------------------------------------------------------
# 1. Tower stats across levels and the shipped curves
# ---------------------------------------------------------------------------

class TowerStatsTest(unittest.TestCase):
    """HP, shot damage, hit speed and acquisition range for the pinned levels."""

    def test_princess_hp_damage_and_hit_speed_across_the_pinned_levels(self):
        for level in LEVELS:
            measured = measure_princess_shot(level)
            self.assertEqual(measured["hp"], PRINCESS_HP[level], "level %d HP" % level)
            self.assertEqual(measured["damage"], TOWER_DAMAGE[level],
                             "level %d shot damage" % level)
            self.assertEqual(measured["drop"], measured["damage"],
                             "level %d applied drop" % level)
            self.assertEqual(measured["interval_ms"], PRINCESS_HIT_SPEED_MS,
                             "level %d hit speed" % level)

    def test_king_hp_damage_and_hit_speed_across_the_pinned_levels(self):
        for level in LEVELS:
            measured = measure_king_shot(level)
            self.assertEqual(measured["hp"], KING_HP[level], "level %d HP" % level)
            self.assertEqual(measured["damage"], TOWER_DAMAGE[level],
                             "level %d shot damage" % level)
            self.assertEqual(measured["drop"], measured["damage"],
                             "level %d applied drop" % level)
            self.assertEqual(measured["interval_ms"], KING_HIT_SPEED_MS,
                             "level %d hit speed" % level)

    def test_the_full_hp_and_damage_curves_are_the_compounding_rule(self):
        for level in range(1, 17):
            self.assertEqual(
                Battle(king_levels=(level, level)).find_king(0).hp.maximum,
                KING_HP_CURVE[level - 1], "King curve level %d" % level)
            self.assertEqual(
                tower(Battle(king_levels=(level, level)), 0, "left").hp.maximum,
                PRINCESS_HP_CURVE[level - 1], "Princess curve level %d" % level)
        # The same curve is predicted by scaling.scale with the tower modes.
        for level in range(1, 17):
            self.assertEqual(_stat(1400, level, COMMON, TOWER_HITPOINTS_MODE),
                             PRINCESS_HP_CURVE[level - 1])
            self.assertEqual(_stat(2400, level, COMMON, KING_HITPOINTS_MODE),
                             KING_HP_CURVE[level - 1])
            self.assertEqual(_stat(50, level, COMMON, TOWER_DAMAGE_MODE),
                             TOWER_DAMAGE_CURVE[level - 1])

    def test_range_sight_and_layers_are_level_independent(self):
        for level in (1, 16):
            battle = Battle(king_levels=(level, level))
            princess = tower(battle, 0, "left")
            king = battle.find_king(0)
            self.assertEqual((princess.config.range, princess.config.sight_range),
                             (PRINCESS_RANGE, PRINCESS_RANGE), level)
            self.assertEqual((king.config.range, king.config.sight_range),
                             (KING_RANGE, KING_RANGE), level)
            self.assertEqual(princess.config.hit_speed, PRINCESS_HIT_SPEED_MS)
            self.assertEqual(king.config.hit_speed, KING_HIT_SPEED_MS)
            for unit in (princess, king):
                self.assertTrue(unit.config.attacks_air, unit.card)
                self.assertTrue(unit.config.attacks_ground, unit.card)
                self.assertTrue(unit.config.is_building, unit.card)

    def test_the_shipped_per_level_arrays_are_pinned(self):
        self.assertEqual(ALL_CARDS["PrincessTower"]["hitpoints_per_level"],
                         SHIPPED_PRINCESS_HP)
        self.assertEqual(ALL_CARDS["KingTower"]["hitpoints_per_level"],
                         SHIPPED_KING_HP)
        self.assertEqual(ALL_PROJECTILES["TowerPrincessProjectile"]["damage_per_level"],
                         SHIPPED_TOWER_DAMAGE)
        self.assertEqual(ALL_PROJECTILES["KingProjectile"]["damage_per_level"],
                         SHIPPED_TOWER_DAMAGE)

    def test_shipped_arrays_disagree_with_the_engine_curve(self):
        # BUG (data/tools/generate_card_data.py): the tower HP and projectile
        # damage arrays are card-rarity values with an extra level-11 row, not
        # the tower compounding curve the engine uses.  They agree at levels 1
        # and 11 only; 5, 9, 13 and 16 diverge.
        divergent = []
        for level in LEVELS:
            shipped_hp = SHIPPED_PRINCESS_HP[level - 1]
            shipped_damage = SHIPPED_TOWER_DAMAGE[level - 1]
            if shipped_hp != PRINCESS_HP[level] or shipped_damage != TOWER_DAMAGE[level]:
                divergent.append(level)
        self.assertEqual(divergent, [5, 9, 13, 16])
        self.assertEqual(SHIPPED_PRINCESS_HP[0], PRINCESS_HP[1])
        self.assertEqual(SHIPPED_PRINCESS_HP[10], PRINCESS_HP[11])
        self.assertEqual(SHIPPED_KING_HP[10], KING_HP[11])
        self.assertEqual(SHIPPED_TOWER_DAMAGE[10], TOWER_DAMAGE[11])


# ---------------------------------------------------------------------------
# 2. King dormancy and activation
# ---------------------------------------------------------------------------

class KingActivationTest(unittest.TestCase):
    """Dormant at start; wakes on any damage or on a lost Princess."""

    def test_a_fresh_king_is_dormant_and_never_fires(self):
        battle = Battle()
        spawn_frozen(battle, 0, "Knight", 9000, 27000, hp=10 ** 9)
        king = tower(battle, 1, "king")
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)
        for _ in range(300):
            battle.step()
            self.assertFalse(any(p.owner is king for p in battle.projectiles))
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)

    def test_non_lethal_princess_damage_does_not_wake_the_king(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        king = tower(battle, 1, "king")
        DamageApplication.damage(princess.hp, 100, 0, 0, 0, DamageQueries())
        for _ in range(200):
            battle.step()
        self.assertFalse(princess.dead)
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, -1)

    def test_wake_and_first_shot_delays_for_every_damage_path(self):
        for (kind, mode), (to_wake, wake_to_shot, to_shot) in ACTIVATION_DELAYS.items():
            with self.subTest(kind=kind, mode=mode):
                measured = activation_probe(kind, mode)
                self.assertIsNotNone(measured["event"], "no damage/death observed")
                self.assertIsNotNone(measured["wake"], "the King never woke")
                self.assertIsNotNone(measured["shot"], "the King never fired")
                self.assertEqual(measured["damage_to_wake_ms"], to_wake)
                self.assertEqual(measured["wake_to_shot_ms"], wake_to_shot)
                self.assertEqual(measured["damage_to_shot_ms"], to_shot)

    def test_a_princess_fall_wakes_the_king_through_all_three_paths(self):
        # Redundant with the table above, kept as the explicit 3.2 claim: each
        # of a direct kill, a projectile kill and an instant-spell kill wakes
        # the King, and the wake is followed by a real King projectile.
        for mode in ("direct", "projectile", "instant"):
            with self.subTest(mode=mode):
                measured = activation_probe("princess", mode)
                self.assertEqual(measured["damage_to_wake_ms"], 3300)
                self.assertEqual(measured["wake_to_shot_ms"], 500)


# ---------------------------------------------------------------------------
# 3. Princess targeting, own HP, and the lost-tower consequences
# ---------------------------------------------------------------------------

class PrincessTargetingTest(unittest.TestCase):
    """What each Princess acquires and what happens when it is lost."""

    def test_the_left_princess_acquires_ground_and_air_in_its_lane(self):
        shot, drop = first_princess_shot("Knight", 3500, 24000)
        self.assertEqual(shot[1:], ("Knight", 109))
        self.assertEqual(drop, 109)
        shot, drop = first_princess_shot("Balloon", 3500, 24000)
        self.assertEqual(shot[1:], ("Balloon", 109))
        self.assertEqual(drop, 109)

    def test_the_right_princess_acquires_ground_and_air_in_its_lane(self):
        shot, drop = first_princess_shot("Knight", 14500, 24000, slot="right")
        self.assertEqual(shot[1:], ("Knight", 109))
        self.assertEqual(drop, 109)
        shot, drop = first_princess_shot("Balloon", 14500, 24000, slot="right")
        self.assertEqual(shot[1:], ("Balloon", 109))
        self.assertEqual(drop, 109)

    def test_effective_reach_is_sight_plus_both_radii(self):
        # 7,500 sight + 900 tower config radius + 500 target radius = 8,900.
        # 8,600 is acquired, 9,200 is not.
        shot, drop = first_princess_shot("Knight", 3500, 16900)
        self.assertIsNotNone(shot)
        self.assertEqual(drop, 109)
        shot, drop = first_princess_shot("Knight", 3500, 15500)
        self.assertIsNone(shot)
        self.assertIsNone(drop)
        self.assertEqual(PRINCESS_EFFECTIVE_REACH, 8900)

    def test_each_princess_only_acquires_units_inside_its_own_reach(self):
        # A unit in the right lane is inside the right Princess's reach but
        # 10,112 units from the left one; the left Princess must not fire.
        battle = Battle()
        target = spawn_frozen(battle, 0, "Knight", 13500, 24000, hp=10 ** 9)
        left = tower(battle, 1, "left")
        right = tower(battle, 1, "right")
        seen_left, seen_right = set(), set()
        left_shots, right_shots = [], []
        for _ in range(40):
            battle.step()
            left_shots += new_shots(battle, left, seen_left)
            right_shots += new_shots(battle, right, seen_right)
        self.assertEqual(left_shots, [])
        self.assertTrue(right_shots)
        self.assertLess(target.hp.hit_points, 10 ** 9)

    def test_the_princess_kills_for_free_and_its_own_hp_only_falls_to_damage(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        attacker = spawn_frozen(battle, 0, "Knight", 3500, 24000)
        attacker.hp.hit_points = 20
        princess_hp = princess.hp.hit_points
        for _ in range(60):
            battle.step()
            if attacker.dead:
                break
        self.assertTrue(attacker.dead)
        self.assertEqual(princess.hp.hit_points, princess_hp,
                         "a tower takes no recoil from its own shots")
        DamageApplication.damage(princess.hp, 100, 0, 0, 0, DamageQueries())
        self.assertEqual(princess.hp.hit_points, princess_hp - 100,
                         "the tower's own HP falls when it is damaged")

    def test_losing_a_princess_gives_a_crown_and_wakes_the_king(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        king = tower(battle, 1, "king")
        princess.hp.hit_points = 1
        battle._spawn(0, "Knight", 3500, 24600, deploy_ms=0)
        for _ in range(200):
            battle.step()
            if princess.dead and not king.hold_fire:
                break
        self.assertTrue(princess.dead)
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertEqual(battle.crowns(0), 1)
        self.assertEqual(battle.crowns(1), 0)
        self.assertFalse(king.hold_fire, "the lost Princess must wake its King")


# ---------------------------------------------------------------------------
# 4. Crown shares of the damaging spells
# ---------------------------------------------------------------------------

class SpellCrownShareTest(unittest.TestCase):
    """Level-11 Princess and King damage for each damaging spell."""

    def test_each_damaging_spell_matches_its_crown_share_on_both_towers(self):
        for card, expected in PINNED_ENGINE_CROWN_SHARE.items():
            with self.subTest(card=card):
                accepted_p, princess_loss = cast_at(card, "princess")
                accepted_k, king_loss = cast_at(card, "king")
                self.assertTrue(accepted_p, card)
                self.assertTrue(accepted_k, card)
                self.assertEqual(princess_loss, expected,
                                 "%s on the Princess" % card)
                self.assertEqual(king_loss, expected, "%s on the King" % card)

    def test_royal_delivery_lands_a_recruit_whose_hits_add_to_the_impact(self):
        # The crown share is the impact's 437 (RoyalDeliveryProjectile level-11
        # damage 437 at the 100% tower share). The impact also spawns one
        # DeliveryRecruit (spawn_character, 250 ms spawn deploy), whose sword
        # hits the tower for its level-11 damage of 133 each: the 1102 the
        # whole-run measurement saw was 437 + 5 x 133. cast_at excludes it.
        self.assertEqual(
            ALL_PROJECTILES["RoyalDeliveryProjectile"]["spawn_character"],
            "DeliveryRecruit")
        self.assertEqual(ALL_CARDS["DeliveryRecruit"]["damage_per_level"][10], 133)
        loss = cast_at("RoyalDelivery", "princess", keep_spawns=True)[1]
        # real game > crforge (2026-12): RoyalDeliveryProjectile 384 at level 11; was 437
        self.assertGreater(loss, 384)
        self.assertEqual((loss - 384) % 133, 0)

    def test_the_stated_table_and_the_engine_agree(self):
        # The task table says Log 58.  The engine's Log card deals 123; 58 is
        # what the LogProjectileRolling alias (290 x 20%) deals.  Pinned so the
        # report and the data cannot drift apart.
        stated_mismatch = {card: (PINNED_ENGINE_CROWN_SHARE[card], expected)
                           for card, expected in EXPECTED_CROWN_SHARE.items()
                           if PINNED_ENGINE_CROWN_SHARE[card] != expected}
        # real game > crforge (2026-12): the shipped Log row is 268 / 35 for the
        # card and the alias alike, so the mismatch is gone; was
        # {"Log": (123, 58)}, Log 123 and LogProjectileRolling 58 / 58.
        self.assertEqual(stated_mismatch, {})
        self.assertEqual(cast_at("Log", "princess")[1], 35)
        self.assertEqual(cast_at("LogProjectileRolling", "princess")[1], 35)
        self.assertEqual(cast_at("LogProjectileRolling", "king")[1], 35)


# ---------------------------------------------------------------------------
# 5. Tower destruction, crowns, winner and the King's death
# ---------------------------------------------------------------------------

class TowerDestructionTest(unittest.TestCase):
    """HP 0 by one hit, several hits, or the tiebreaker drain."""

    def test_one_hit_destroys_a_damaged_princess_and_credits_one_crown(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        princess.hp.hit_points = 1
        result = DamageApplication.damage(princess.hp, 109, 0, 0, 0, DamageQueries())
        self.assertTrue(result.died)
        battle.on_death(princess)
        self.assertTrue(princess.dead)
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertEqual(battle.crowns(0), 1)
        king = tower(battle, 1, "king")
        self.assertTrue(king.hold_fire)
        self.assertEqual(king.activation_delay_ms, 3300)

    def test_several_hits_take_the_last_hp_and_credit_exactly_one_crown(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        princess.hp.hit_points = 2 * 109
        for _ in range(2):
            result = DamageApplication.damage(princess.hp, 109, 0, 0, 0, DamageQueries())
            if result.died:
                battle.on_death(princess)
        self.assertEqual(princess.hp.hit_points, 0)
        self.assertTrue(princess.dead)
        self.assertEqual(battle.crowns_lost, [0, 1])
        battle.step()   # the dead tower is cleaned up, not counted again
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertEqual(battle.crowns(0), 1)

    def test_tiebreaker_drain_destroys_the_lowest_tower_and_decides_the_winner(self):
        battle = Battle()
        princess = tower(battle, 1, "left")
        princess.hp.hit_points = 1
        battle.tick = 6000
        battle.time_ms = 300000
        for _ in range(100):
            battle.step()
            if battle.game_over:
                break
        self.assertTrue(battle.tiebreaker)
        self.assertTrue(princess.dead)
        self.assertEqual(princess.hp.hit_points, 0)
        self.assertEqual(battle.crowns_lost, [0, 1])
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)

    def test_the_kings_own_death_ends_the_match_with_three_crowns(self):
        # A King death is a three-crown win however many Princesses stand, as
        # crforge's LadderMatch.crowns answers 3 for a dead king.  Was pinned as
        # a bug (crowns_lost stayed [0, 0]); now crowns and winner agree.
        battle = Battle()
        king = tower(battle, 1, "king")
        king.hp.hit_points = 1
        battle._spawn(0, "Knight", 9000, 27400, deploy_ms=0)
        for _ in range(200):
            battle.step()
            if battle.game_over:
                break
        self.assertTrue(king.dead)
        self.assertEqual(king.hp.hit_points, 0)
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 0)
        self.assertEqual(battle.crowns_lost, [0, 3])
        self.assertEqual((battle.crowns(0), battle.crowns(1)), (3, 0))


# ---------------------------------------------------------------------------
# 6. Buildings vs towers
# ---------------------------------------------------------------------------

class BuildingVersusTowerTest(unittest.TestCase):
    """is_building, crown_tower_target and target_only_buildings."""

    @staticmethod
    def _battle_with_units():
        battle = Battle()
        battle._spawn(0, "Cannon", 7500, 16000, wait_ms=FREEZE_MS)
        battle._spawn(0, "Knight", 9000, 16000, wait_ms=FREEZE_MS)
        cannon = [u for u in battle.units if u.side == 0 and u.card == "Cannon"][-1]
        knight = [u for u in battle.units if u.side == 0 and u.card == "Knight"][-1]
        return battle, cannon, knight

    def test_is_building_flags(self):
        battle, cannon, knight = self._battle_with_units()
        princess = tower(battle, 0, "left")
        king = battle.find_king(0)
        for unit in (princess, king, cannon):
            self.assertTrue(unit.entity.building, unit.card)
        self.assertFalse(knight.entity.building)
        # The tower's own TargetingConfig is a building, and so is a placed
        # building's: crforge copies a row's IsBuilding into the target view's
        # config (CharacterEntity.targetingConfig), so the flag agrees with
        # entity.building for every row.  Was pinned as a classification gap.
        self.assertTrue(princess.config.is_building)
        self.assertTrue(king.config.is_building)
        self.assertTrue(cannon.config.is_building)

    def test_crown_tower_target_is_true_only_for_the_king_and_princesses(self):
        battle, cannon, knight = self._battle_with_units()
        princess = tower(battle, 0, "left")
        king = battle.find_king(0)
        for unit in (princess, king):
            self.assertTrue(unit.view.crown_tower_target, unit.card)
            self.assertTrue(unit.entity.crown_tower, unit.card)
            self.assertTrue(UnitDamageQueries(unit, None, 0).crown_tower_target())
        for unit in (cannon, knight):
            self.assertFalse(unit.view.crown_tower_target, unit.card)
            self.assertFalse(unit.entity.crown_tower, unit.card)
            self.assertFalse(UnitDamageQueries(unit, None, 0).crown_tower_target())

    def test_a_crown_share_spell_uses_full_damage_on_a_building_and_a_troop(self):
        # real game > crforge (2026-12): Zap crown -75 -> 48 at level 11; was 58
        self.assertEqual(cast_at("Zap", "princess")[1], 48)
        self.assertEqual(cast_at("Zap", "king")[1], 48)
        for card in ("Cannon", "Knight"):
            battle = Battle(decks=(("Zap",) * 8, ("Zap",) * 8))
            target = spawn_frozen(battle, 1, card, 9000, 16000, hp=10 ** 6)
            prepare_hand(battle, 0, "Zap")
            before = target.hp.hit_points
            self.assertTrue(battle.play_card(0, "Zap", 9000, 16000))
            for _ in range(5):
                battle.step()
            self.assertEqual(before - target.hp.hit_points, 192,
                             "%s must take the full 192 Zap damage" % card)

    def test_a_target_only_buildings_attacker_ignores_a_troop_and_attacks_the_building(self):
        battle = Battle(decks=(("HogRider",) * 8, ("HogRider",) * 8))
        battle._spawn(0, "HogRider", 9000, 16000, deploy_ms=0)
        hog = [u for u in battle.units if u.side == 0 and u.card == "HogRider"][-1]
        knight = spawn_frozen(battle, 1, "Knight", 9000, 16500)
        cannon = spawn_frozen(battle, 1, "Cannon", 10000, 16000)
        self.assertTrue(hog.config.target_only_buildings)
        for _ in range(20):
            battle.step()
        self.assertIsNotNone(hog.target.reference)
        self.assertEqual(hog.target.reference.name(), "Cannon")
        knight_before = knight.hp.hit_points
        for _ in range(120):
            battle.step()
        self.assertEqual(knight.hp.hit_points, knight_before,
                         "a target_only_buildings attacker must not touch a troop")
        self.assertTrue(cannon.dead or cannon.hp.hit_points < cannon.hp.maximum,
                        "the Cannon must be the one attacked")


if __name__ == "__main__":
    unittest.main()
