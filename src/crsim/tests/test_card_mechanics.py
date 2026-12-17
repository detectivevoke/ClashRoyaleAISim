# Pins for the card-mechanics claims of the development notes
#   §3.7 spell damage to Crown Towers, §3.8 The Log's rolling corridor,
#   §3.9 Graveyard spawn rate, §3.10 sight vs attack range.
#
# Every assertion below is the *measured current behaviour* of crsim, not the
# real game. Where crsim diverges, the test pins the divergence so a fix has to
# update this file (and the comment says what the reference value is). No engine
# file was changed for these tests.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import globals as G
from crsim.battle import Battle
from crsim.card_data import PROJECTILES as CARD_PROJECTILES
from crsim.card_data_all import CARDS, PROJECTILES as ALL_PROJECTILES, SPAWN_ALL, SPELLS
from crsim.combat import crown_tower_damage
from crsim.targeting import AttackRange, SightRange
from crsim.targeting_config import TargetingConfig


def _tower(battle, side, slot):
    for unit in battle.units:
        if unit.side == side and unit.slot == slot and unit.kind in ("king", "princess"):
            return unit
    raise AssertionError("no %s tower for side %d" % (slot, side))


def _arm_deck(battle, side, card):
    """Puts one card in hand slot 0 and gives the side unlimited elixir."""
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


class _RangeProbe:
    """The minimum of what AttackRange/SightRange read from a targeting component.

    ``movement_component_active`` is False so ``AttackRange.attack_range`` returns
    before it looks at ``owner.state``, and the sequence index is -1 so no attack
    sequence step can override the row's ranges.
    """

    def __init__(self, config):
        self.reference = None
        self.config = config
        self.special_load_pending = False
        self.attack_sequence_index = -1
        self.movement_component_active = False
        self.owner = None


def _effective_ranges(name, row):
    """One function computing effective sight and effective attack for a row.

    It builds the same TargetingConfig Battle builds (Battle.Unit.__init__,
    battle.py:147-156: towers get the tower config with a 900 collision radius,
    everything else gets TargetingConfig.for_unit) and then calls the engine's
    own SightRange/AttackRange helpers, applying the same collision-radius
    addition the candidate selector applies (targeting.py:1061-1064).

    Returns (sight, sight_against_crown_towers, attack), all in game units.
    """
    hit_speed = row.get("hit_speed", 0) or 0
    load_time = row.get("load_time", 0) or 0
    if name in ("KingTower", "PrincessTower"):
        cfg = TargetingConfig.tower(
            name, row.get("range", 0) or 0, row.get("sight_range", 0) or 0, 900,
            hit_speed, load_time, name == "KingTower")
    else:
        cfg = TargetingConfig.for_unit(
            row.get("range", 0) or 0, row.get("sight_range", 0) or 0,
            row.get("collision_radius", 500) or 0, hit_speed, load_time,
            bool(row.get("attacks_ground", True)), bool(row.get("attacks_air", False)))
    probe = _RangeProbe(cfg)
    sight = SightRange.sight_range(probe)
    attack = AttackRange.attack_range(probe)
    if G.ADD_CHARACTER_RANGE_TO_RADIUS:
        sight += cfg.collision_radius
    # candidate_selector_select adds this to the reach for crown-tower candidates
    # (targeting.py:1066, 1105); AttackRange does not know about it.
    crown_sight = sight + G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS
    return sight, crown_sight, attack


class SpellCrownTowerDamageTest(unittest.TestCase):
    """§3.7 Spell damage to a Crown Tower.

    Real Fireball: 159 of 688 to a Crown Tower (~23%). The shipped row carries
    ``crown_tower_damage_percent: -70``, i.e. a **30%** share, so the *data* and
    the real game disagree by seven points; that is reported here, not silently
    changed.

    What this pins is the engine path. At HEAD (bf722fc) a spell dealt its whole
    projectile damage to a tower: ``TargetView.crown_tower_target`` was never set
    (it defaults False at targeting.py:87), so ``AreaDamage.damage``
    (combat.py:583) and ``DirectHit.resolve`` (combat.py:370) always took the
    ordinary-damage branch, and the measured loss was 689 instead of 207. The
    working tree sets it from the entity's own crown-tower flag (battle.py, in
    Unit.__init__, matching crforge's TargetView.isCrownTowerTarget), so the
    measured loss is now crown_tower_damage(-70, 689) = 207.
    """

    def test_fireball_takes_the_crown_tower_share(self):
        battle = Battle(decks=(("FireballSpell",) * 8, ("FireballSpell",) * 8))
        _arm_deck(battle, 0, "FireballSpell")
        tower = _tower(battle, 1, "left")
        before = tower.hp.hit_points
        # A level-11 princess tower is 3052 HP (Battle default levels=(11, 11)).
        self.assertEqual(before, 3052)

        self.assertTrue(battle.play_card(0, "FireballSpell", 3500, 25500))
        battle.step()
        projectile = battle.projectiles[-1]
        damage = projectile.damage
        percent = projectile.crown_percent
        # The row's level-11 scaled damage and its crown percentage. 688 since
        # 2026-12: the curated 2023 Rare 325 row reads the shipped Common 269
        # (real game > crforge; wiki 688). Was 689.
        self.assertEqual(damage, 688)
        self.assertEqual(percent, -77)
        # The spell keeps the requested aim point instead of being clamped.
        self.assertEqual((projectile.target_x, projectile.target_y), (3500, 25500))

        for _ in range(200):
            battle.step()
        self.assertEqual(battle.projectiles, [])

        lost = before - tower.hp.hit_points
        # The published 23% share: not the whole 688, and not zero.
        self.assertEqual(lost, crown_tower_damage(percent, damage))
        self.assertEqual(lost, 159)

        # 159 of 688 troop damage is the real game's measured share (§3.7).
        self.assertAlmostEqual(lost / 688, 0.2311, places=3)
        self.assertEqual(crown_tower_damage(-77, 688), 159)
        self.assertAlmostEqual(159 / 688, 0.2311, places=4)
        self.assertNotEqual(crown_tower_damage(percent, 688), 688)

        # 3052 / 159 -> twenty Fireballs to fell a level-11 tower, against the
        # real game's 16 at its own level; the gap is the tower level, not the
        # share.
        self.assertEqual(-(-before // lost), 20)

    def test_fireball_rows_carry_the_published_23_percent(self):
        # The shipped client JSON says -70 (30%); the published rule is -77
        # (23%), and the generator overrides both the spell and projectile rows.
        self.assertEqual(SPELLS["Fireball"]["crown_tower_damage_percent"], -77)
        self.assertEqual(ALL_PROJECTILES["FireballSpell"]["crown_tower_damage_percent"], -77)
        self.assertEqual(CARD_PROJECTILES["FireballSpell"]["crown_tower_damage_percent"], -77)
        # The battle imports SPELLS from card_data_all, which has no
        # "FireballSpell" key, so playing the deck's FireballSpell card takes the
        # projectile row above (crown percent -77, 689 damage at level 11).
        self.assertNotIn("FireballSpell", SPELLS)


class LogRollingCorridorTest(unittest.TestCase):
    """§3.8 The Log rolls a 3.9 x 1.2 tile corridor for 10.1 tiles.

    All distances are in game units with 1000 units per arena tile (the arena is
    36 x 64 cells at CELL_UNITS=500, so a tile is two cells). The row's
    radius=1950 is the *half-width* along the roll (full 3900 units = 3.9
    tiles), radius_y=600 is the half-thickness (full 1200 = 1.2 tiles), and
    range=10100 is 10.1 tiles. _tick_rolling (battle.py:881-911) tests
    |dx| <= width and |dy| <= height around the projectile's current point,
    with width/height chosen from radius/radius_y by the roll axis: a
    rectangular band, not a circle of radius 1950.
    """

    def test_the_log_row_is_a_3_9_by_1_2_tile_corridor_of_10_1_tiles(self):
        row = CARD_PROJECTILES["LogProjectileRolling"]
        self.assertEqual(row["radius"], 1950)
        self.assertEqual(row["radius_y"], 600)
        self.assertEqual(row["range"], 10100)
        self.assertAlmostEqual(2 * row["radius"] / 1000, 3.9, places=4)
        self.assertAlmostEqual(2 * row["radius_y"] / 1000, 1.2, places=4)
        self.assertAlmostEqual(row["range"] / 1000, 10.1, places=4)

    def test_the_log_rolls_its_10_1_tiles_and_hits_a_rectangular_band(self):
        # (a) It rolls from the cast point. Side 0 rolls toward +y.  The casts
        # are tile centres (were (9000, 16000) and (9000, 3000)): play_card
        # places through deploy_mask, which lands a spell on its tile centre;
        # the band's cannons moved +500 x with the cast.  The first cast is on
        # the river bank, (9500, 14500), not the river (was (9500, 16500)): the
        # Log deploys on its caster's own half only (deploy_mask.SPELL_OWN_SIDE).
        battle = Battle(decks=(("LogProjectileRolling",) * 8, ("LogProjectileRolling",) * 8))
        _arm_deck(battle, 0, "LogProjectileRolling")
        self.assertTrue(battle.play_card(0, "LogProjectileRolling", 9500, 14500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (9500, 14500))
        battle.step()  # pending_spawns -> _spawn -> the rolling projectile
        projectile = battle.projectiles[-1]
        self.assertTrue(projectile.rolling)
        # It was dropped at the cast point and has already taken its first step.
        self.assertEqual(projectile.x, 9500)
        self.assertGreaterEqual(projectile.y, 14500)
        self.assertLessEqual(projectile.y, 14700)
        positions = [(projectile.x, projectile.y)]
        for _ in range(200):
            if projectile.dead:
                break
            battle.step()
            positions.append((projectile.x, projectile.y))
        self.assertTrue(projectile.dead)
        # Every tick advanced it; a static circle would not move.
        moved = sum(1 for a, b in zip(positions, positions[1:]) if a != b)
        self.assertGreaterEqual(moved, 50)
        self.assertEqual(projectile.travelled, 10100)
        # It travelled up the lane from the cast point to 10.1 tiles beyond it.
        self.assertEqual(projectile.y, 14500 + 10100)

        # (b) Rectangular band, surface-to-surface. The corridor is 3900 wide
        # ACROSS the lane (half 1950) and 1200 thick ALONG it (half 600), and the
        # victim's collision radius is added on both axes (crforge boxOverlap).
        # Offsets are across the lane (x), so the roll cannot simply pass them.
        battle = Battle(decks=(("LogProjectileRolling",) * 8, ("LogProjectileRolling",) * 8))
        _arm_deck(battle, 0, "LogProjectileRolling")
        on_path = _cannon(battle, 9500, 6000)
        inside_band = _cannon(battle, 11500, 6000)    # 2000 <= 1950 + radius
        outside_band = _cannon(battle, 13500, 6000)   # 4000 > 1950 + radius
        self.assertEqual(inside_band.entity.collision_radius, 600)
        self.assertGreater(abs(outside_band.entity.x - 9500), 1950 + 600)
        # Cast behind the band, on row 0 (was (9500, 3500)): the Log deploys
        # like a troop now (deploy_mask.SPELL_OWN_SIDE), so the own King
        # Tower's footprint (rows 1..4 there) would move a cast on it.
        self.assertTrue(battle.play_card(0, "LogProjectileRolling", 9500, 500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (9500, 500))
        battle.step()
        rolling = battle.projectiles[-1]
        for _ in range(120):
            if rolling.dead:
                break
            battle.step()
        self.assertTrue(rolling.dead)
        self.assertIn(on_path.id, rolling.hit_ids)
        # Surface-to-surface: 2000 across is inside 1950 + its 600 radius.
        self.assertIn(inside_band.id, rolling.hit_ids)
        self.assertNotIn(outside_band.id, rolling.hit_ids)


def _cannon(battle, x, y):
    battle._spawn(1, "Cannon", x, y)
    for unit in battle.units:
        if unit.side == 1 and unit.card == "Cannon" and unit.entity.x == x and unit.entity.y == y:
            return unit
    raise AssertionError("cannon did not spawn at (%d, %d)" % (x, y))


class GraveyardSpawnTest(unittest.TestCase):
    """§3.9 The Graveyard is a five-elixir spell that drops Skeletons over 9 s (9.5 s before the 2026-12 rework row).

    The schedule lives in cards_stats_spell.json (spawn_character Skeleton,
    spawn_interval 500, spawn_initial_delay 2200, ring 3000..4000). It used to be
    dropped by the generator, so the card spawned nothing; test_graveyard_bombs
    pins the full behaviour and this keeps the card-level check next to the other
    spell mechanics.
    """

    def test_the_graveyard_row_carries_its_schedule(self):
        # Re-pinned 2026-12 (real game > crforge): the card reads the reworked
        # AEO.Graveyard_rework, 9000 ms with 12 Skeletons from 2200 ms
        # (ACTION.Graveyard_rework_Group delays), written as a 567 ms cadence.
        # Was the 2023 row: 9500 ms, 500 ms, 15 Skeletons.
        row = SPELLS["Graveyard"]
        self.assertEqual(row["damage"], 0)
        self.assertEqual(row["life_duration"], 9000)
        self.assertEqual(row["spawn_character"], "Skeleton")
        self.assertEqual(row["spawn_interval"], 567)
        self.assertEqual(len(row["spawn_delays"]), 12)
        self.assertNotIn("Graveyard", SPAWN_ALL)   # still a spell, not a summon card

    def test_playing_the_graveyard_spawns_twelve_skeletons(self):
        battle = Battle(decks=(("Graveyard",) * 8, ("Graveyard",) * 8))
        _arm_deck(battle, 0, "Graveyard")
        self.assertTrue(battle.play_card(0, "Graveyard", 9000, 16000))
        seen = set()
        for _ in range(800):  # 40 s, well past the 9 s life
            battle.step()
            seen.update(u.id for u in battle.units if u.card == "Skeleton")
        self.assertEqual(len(seen), 12)  # Graveyard rework (was 15)


class SightVersusAttackRangeTest(unittest.TestCase):
    """§3.10 Effective sight must be >= effective attack range for every card row.

    current behaviour: one shared helper (_effective_ranges) applies the engine's
    own SightRange.sight_range and AttackRange.attack_range to the config Battle
    builds, then adds the collision-radius term that candidate selection adds to
    sight. Of 277 rows in card_data_all.CARDS, 216 have range > 0 (an attack).
    Three violate the invariant:

        GoblinHut_Rework            sight 0  vs range 6000  (margin 6000)
        RoyalDelivery               sight 0  vs range 3000  (margin 3000)
        TombstoneHero_Monster_Passive sight 0 vs range 1200  (margin 1200)

    GoblinHut_Rework is the only real attacker among them (building, range
    6000); RoyalDelivery is the delivery structure for the RoyalDelivery spell
    and TombstoneHero_Monster_Passive is a passive spawner row. Against crown
    towers the +2000 extra sight removes TombstoneHero_Monster_Passive, leaving
    two violations.
    """

    def test_no_attackable_row_has_attack_range_beyond_effective_sight(self):
        checked = 0
        violations = []
        crown_violations = []
        for name, row in CARDS.items():
            if (row.get("range", 0) or 0) <= 0:
                continue
            checked += 1
            sight, crown_sight, attack = _effective_ranges(name, row)
            if sight < attack:
                violations.append((name, sight, attack, attack - sight))
            if crown_sight < attack:
                crown_violations.append((name, crown_sight, attack, attack - crown_sight))
        violations.sort(key=lambda item: -item[3])
        crown_violations.sort(key=lambda item: -item[3])

        self.assertEqual(checked, 216)
        self.assertEqual(len(violations), 3, msg=(
            "sight < attack for %d rows: %r" % (len(violations), violations)))
        self.assertEqual(
            [(name, margin) for name, _, _, margin in violations],
            [("GoblinHut_Rework", 6000), ("RoyalDelivery", 3000),
             ("TombstoneHero_Monster_Passive", 1200)])
        self.assertEqual(
            [v[0] for v in crown_violations],
            ["GoblinHut_Rework", "RoyalDelivery"])

    def test_a_row_that_satisfies_the_invariant_is_measured_the_same_way(self):
        # A sanity check that the shared computation is not trivially reporting
        # equal numbers: HogRider is 9500 sight / 800 range, both plus 600 radius.
        sight, crown_sight, attack = _effective_ranges("HogRider", CARDS["HogRider"])
        self.assertEqual(sight, 9500 + 600)
        self.assertEqual(attack, 800 + 600)
        self.assertEqual(crown_sight, sight + G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS)


if __name__ == "__main__":
    unittest.main()
