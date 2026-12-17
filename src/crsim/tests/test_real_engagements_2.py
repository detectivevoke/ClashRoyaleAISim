"""Real-game engagement matrix, part 2: a wider benchmark against the live game.

Same contract as test_real_engagements.py: one test per engagement whose outcome
in the REAL game is documented, run through the Battle API.  A test the engine
fails is an ``@unittest.expectedFailure`` whose docstring starts with
``real-game mismatch: <summary>``.  Sources, confidence and likely causes are in
docs/REAL_GAME_ENGAGEMENTS.md, section "Part 2".

All numbers are tournament standard, level 11 for every card and tower, unless a
test says otherwise.  The primary source is the Fandom "Cards" comparison table
(revision 2026-11-29, level 11), checked in as
src/crsim/data/real_game/real_game_stats.json (``wiki_cards_table`` and
``wiki_vars_11``), with the Fandom Version History entries after that revision
and Supercell's June 2026 balance notes for spell crown-tower damage.

Level-11 values used below (real game):
  Spells to troops: Zap 192, The Log 268, Giant Snowball 179, Arrows 366 (3 x 122),
  Barbarian Barrel 215, Rage 179, Tornado 84, Fireball 688, Poison 736 (8 x 92),
  Lightning 1057 per target (3 targets), Rocket 1484, Earthquake 243 to troops and
  849 to buildings, Royal Delivery 384.
  Spells to crown towers (June 2026 notes): Zap 48, Log 35, Snowball 45, Rage 45,
  Arrows 75, Freeze 37, Poison 168, Earthquake 147, Fireball 159, Lightning 265,
  Rocket 342; Tornado 25 (wiki table).
  HP: spirits 215, Princess / Dart Goblin / Rascal Girl 261, Archer / Bomber /
  Firecracker 304, Wall Breaker 330, Zappy / Magic Archer 529, Ice Wizard 688,
  Electro Wizard 714, Musketeer 721, Wizard 755, Mega Minion 837, Fisherman 870,
  Hunter 885, Three Musketeer 906, Bandit 906, Electro Dragon 1049, Baby Dragon 1152,
  Executioner 1280, Inferno Dragon 1295, Mortar 1369, Sparky 1451, X-Bow 1600,
  Inferno Tower 1748, Tesla 1182, Cannon 824.
  Shields: Guards 81 + 256, Dark Prince 1200 + 256, Royal Recruit 547 + 240.  A
  shield absorbs the whole hit that breaks it; the excess does not carry over.
  Death damage: Golem 225, Golemite 99, Ice Golem 84, Balloon 240, Giant Skeleton
  688, Bomb Tower 222, Phoenix 163, Skeleton Barrel 145.
"""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS
from crsim.state import ATTACKING
from crsim.tests.test_real_engagements import (
    _battle, _crown_damage, _drops, _duel, _first, _frozen, _group_spell, _hp, _play,
    _spells_on, _step, _swarm_duel, _tower, _units,
)

BIG = 10 ** 6
ROLLING = ("LogProjectileRolling", "BarbarianBarrel")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _dies(spells, target, ticks=200):
    return _spells_on(list(spells), target, ticks=ticks) == 0


def _first_drop(spell, target="Knight", ticks=120):
    """The first HP drop a frozen side-1 ``target`` takes from ``spell``."""
    battle = _battle([spell], [target])
    unit = _frozen(battle, 1, target, 9000, 22000)
    aim_y = 20000 if spell in ROLLING else 22000
    assert _play(battle, 0, spell, 9000, aim_y), spell
    drops = _drops(battle, unit, ticks)
    return drops[0] if drops else 0


def _total_drop(spell, target="Knight", ticks=240):
    battle = _battle([spell], [target])
    unit = _frozen(battle, 1, target, 9000, 22000)
    unit.hp.hit_points = BIG
    assert _play(battle, 0, spell, 9000, 22000), spell
    _step(battle, ticks)
    return BIG - _hp(unit)


def _group_spell_rolling(spell, group, ticks):
    """``_group_spell`` for any spell, rolling spells cast two tiles short."""
    battle = _battle([spell], [group])
    assert _play(battle, 1, group, 9000, 24000)
    _first(battle, 1, None, limit=120)
    battle.step()
    bodies = _units(battle, 1)
    cx = sum(u.entity.x for u in bodies) // len(bodies)
    cy = sum(u.entity.y for u in bodies) // len(bodies)
    aim_y = cy - 2000 if spell in ROLLING else cy
    assert _play(battle, 0, spell, cx, aim_y)
    _step(battle, ticks)
    return len(bodies), len(_units(battle, 1))


def _pull(attacker, row, building, ticks=900):
    """Side 1 sends ``attacker`` down the right lane; side 0 answers with a
    centre ``building`` as it crosses.  Returns which side-0 structure took
    damage first: 'building', 'tower' or None."""
    battle = _battle([building], [attacker])
    assert _play(battle, 1, attacker, 14500, 17500)
    unit = _first(battle, 1, row, limit=120)
    towers = [_tower(battle, 0, slot) for slot in ("left", "right", "king")]
    placed, last = None, None
    for _ in range(ticks):
        battle.step()
        if placed is None and unit.entity.y < 16500:
            assert _play(battle, 0, building, 9000, 11500), building
            placed = _first(battle, 0, None, limit=40)
            last = _hp(placed)
            continue
        if placed is not None:
            # A building's lifetime decay is a point or two a tick; a hit is not.
            now = _hp(placed)
            if placed.dead or last - now >= 100:
                return "building"
            last = now
        if any(t.hp.hit_points < t.hp.maximum for t in towers):
            return "tower"
    return None


def _max_hp(unit):
    return unit.hp.maximum


def _first_hit_ms(card, distance=1500):
    """ms from a zero-deploy spawn next to a frozen Golem to its first damage."""
    battle = _battle([card], ["Golem"])
    golem = _frozen(battle, 1, "Golem", 9000, 14000)
    golem.hp.hit_points = BIG
    battle._spawn(0, card, 9000, 14000 - distance, deploy_ms=0)
    for tick in range(1, 200):
        battle.step()
        if _hp(golem) < BIG:
            return tick * TICK_MS
    return None


def _first_move_ms(card, row=None):
    battle = _battle([card])
    assert _play(battle, 0, card, 9000, 8000)
    unit = _first(battle, 0, row or card)
    start = (unit.entity.x, unit.entity.y)
    for tick in range(1, 200):
        battle.step()
        if (unit.entity.x, unit.entity.y) != start:
            return battle.time_ms
    return None


def _first_shot_ms(card):
    battle = _battle([card], ["Golem"])
    golem = _frozen(battle, 1, "Golem", 9000, 15000)
    golem.hp.hit_points = BIG
    assert _play(battle, 0, card, 9000, 11000)
    start = battle.time_ms
    for _ in range(300):
        battle.step()
        if _hp(golem) < BIG:
            return battle.time_ms - start
    return None


def _river_xs(card, row, ticks=300):
    battle = _battle([card])
    _play(battle, 1, card, 9000, 18500)
    unit = _first(battle, 1, row)
    xs = []
    for _ in range(ticks):
        battle.step()
        if 15000 <= unit.entity.y <= 17000:
            xs.append(unit.entity.x)
    return xs


def _off_bridge(xs):
    return any(5000 < x < 13000 for x in xs)


def _death_drop(card, ticks=140):
    """The first hit a frozen enemy Golem 1.5 tiles away takes when ``card`` dies."""
    battle = _battle([card], ["Zap"])
    # Both bodies sit out of every crown tower's reach.
    unit = _frozen(battle, 0, card, 9000, 14500)
    victim = _frozen(battle, 1, "Golem", 9000, 16000)
    victim.hp.hit_points = BIG
    unit.hp.hit_points = 1
    _play(battle, 1, "Zap", 9000, 14500)
    drops = _drops(battle, victim, ticks)
    assert unit.dead, card
    return drops[0] if drops else 0


def _ramp_hits(attacker, reset=None, ticks=240):
    """Every hit a side-0 inferno lands on a frozen Golem, with an optional reset
    callback run two ticks after the top stage is first reached."""
    air = attacker == "InfernoDragon"
    battle = _battle([attacker], ["Zap", "Freeze", "Lightning"])
    battle._spawn(0, attacker, 9000, 12000 if air else 11000, deploy_ms=0)
    inferno = _units(battle, 0, attacker)[0]
    inferno.hp.hit_points = BIG  # a reset spell must not kill it
    golem = _frozen(battle, 1, "Golem", 9000, 14500 if air else 14000)
    golem.hp.hit_points = BIG
    hits, last, fired = [], BIG, None
    for _ in range(ticks):
        if reset is not None and fired is None and hits and len(set(d for _, d in hits)) == 3:
            reset(battle, inferno)
            fired = battle.tick
        battle.step()
        now = _hp(golem)
        if now != last:
            hits.append((battle.tick, last - now))
        last = now
    return hits, fired


def _stage1_after_reset(test, attacker, reset):
    base, _ = _ramp_hits(attacker)
    stage1 = min(d for _, d in base)
    hits, fired = _ramp_hits(attacker, reset)
    test.assertIsNotNone(fired)
    after = [d for t, d in hits if t > fired + 14]
    test.assertTrue(after)
    return after[0], stage1


# ---------------------------------------------------------------------------
# 1. Spell damage to crown towers (Supercell June 2026 notes)
# ---------------------------------------------------------------------------

class CrownTowerDamage2Test(unittest.TestCase):
    def test_zap_crown_damage_48(self):
        """real-game mismatch: Zap deals 58 to a crown tower; 48 since June 2026."""
        self.assertEqual(_crown_damage("Zap"), 48)

    def test_log_crown_damage_35(self):
        """real-game mismatch: The Log deals 58 to a crown tower; 35 since June 2026."""
        self.assertEqual(_crown_damage("LogProjectileRolling"), 35)

    def test_snowball_crown_damage_45(self):
        """real-game mismatch: Giant Snowball deals 54 to a crown tower; 45 since June 2026."""
        self.assertEqual(_crown_damage("Snowball"), 45)

    def test_arrows_crown_damage_75(self):
        """real-game mismatch: Arrows deal 93 to a crown tower; 75 since June 2026."""
        self.assertEqual(_crown_damage("Arrows"), 75)

    def test_rocket_crown_damage_342(self):
        """real-game mismatch: Rocket deals 371 to a crown tower; 342 since June 2026."""
        self.assertEqual(_crown_damage("Rocket"), 342)

    def test_poison_crown_damage_168(self):
        """real-game mismatch: Poison deals 352 to a crown tower; 168 since June 2026."""
        self.assertEqual(_crown_damage("Poison"), 168)

    def test_earthquake_crown_damage_147(self):
        """real-game mismatch: Earthquake deals 195 to a crown tower; 147 since June 2026."""
        self.assertEqual(_crown_damage("Earthquake"), 147)

    def test_lightning_crown_damage_265(self):
        """real-game mismatch: Lightning deals 507 to a crown tower; 265 since June 2026."""
        self.assertEqual(_crown_damage("Lightning"), 265)

    def test_freeze_crown_damage_37(self):
        """real-game mismatch: Freeze deals 56 to a crown tower; 37 (wiki 38) since June 2026."""
        self.assertIn(_crown_damage("Freeze"), (37, 38))

    def test_tornado_crown_damage_25(self):
        """real-game mismatch: Tornado deals 46 to a crown tower; the wiki table gives 25."""
        self.assertEqual(_crown_damage("Tornado"), 25)

    def test_rage_crown_damage_45(self):
        """Rage deals 45 (wiki 46) to a crown tower: RageDamage at -75 (REAL_GAME_MECHANICS S5)."""
        self.assertIn(_crown_damage("Rage"), (45, 46))


# ---------------------------------------------------------------------------
# 2. Spell damage and kill thresholds against single troops
# ---------------------------------------------------------------------------

class ZapThresholdTest(unittest.TestCase):
    def test_ice_spirit_survives_zap(self):
        self.assertGreater(_spells_on(["Zap"], "IceSpirits"), 0)

    def test_fire_spirit_survives_zap(self):
        self.assertGreater(_spells_on(["Zap"], "FireSpirits"), 0)

    def test_electro_spirit_survives_zap(self):
        self.assertGreater(_spells_on(["Zap"], "ElectroSpirit"), 0)

    def test_heal_spirit_survives_zap(self):
        self.assertGreater(_spells_on(["Zap"], "HealSpirit"), 0)

    def test_princess_survives_zap(self):
        self.assertEqual(_spells_on(["Zap"], "Princess"), 261 - 192)

    def test_dart_goblin_survives_zap(self):
        self.assertEqual(_spells_on(["Zap"], "DartGoblin"), 261 - 192)

    def test_wall_breaker_survives_zap(self):
        self.assertEqual(_spells_on(["Zap"], "Wallbreaker"), 330 - 192)

    def test_bomber_survives_zap(self):
        self.assertEqual(_spells_on(["Zap"], "Bomber"), 304 - 192)

    def test_rascal_girl_survives_zap(self):
        self.assertEqual(_spells_on(["Zap"], "RascalGirl"), 261 - 192)


class SnowballLogThresholdTest(unittest.TestCase):
    def test_snowball_kills_spear_goblin(self):
        self.assertTrue(_dies(["Snowball"], "SpearGoblin"))

    def test_snowball_kills_skeleton(self):
        self.assertTrue(_dies(["Snowball"], "Skeleton"))

    def test_fire_spirit_survives_snowball(self):
        self.assertEqual(_spells_on(["Snowball"], "FireSpirits"), 215 - 179)

    def test_minion_survives_snowball(self):
        self.assertEqual(_spells_on(["Snowball"], "Minion"), 230 - 179)

    def test_princess_survives_snowball(self):
        self.assertEqual(_spells_on(["Snowball"], "Princess"), 261 - 179)

    def test_log_damage_is_268(self):
        """real-game mismatch: The Log deals 290 to a troop; 268 since the 2025 nerf."""
        self.assertEqual(_first_drop("LogProjectileRolling"), 268)

    def test_archer_survives_log_on_36(self):
        """real-game mismatch: an Archer survives The Log on 14 HP; 36 at 268 damage."""
        self.assertEqual(_spells_on(["LogProjectileRolling"], "Archer"), 304 - 268)

    def test_bomber_survives_log(self):
        self.assertGreater(_spells_on(["LogProjectileRolling"], "Bomber"), 0)

    def test_firecracker_survives_log(self):
        self.assertGreater(_spells_on(["LogProjectileRolling"], "Firecracker"), 0)

    def test_log_kills_spear_goblin(self):
        self.assertTrue(_dies(["LogProjectileRolling"], "SpearGoblin"))

    def test_barbarian_barrel_roll_is_215(self):
        """real-game mismatch: the Barbarian Barrel roll deals 386 instead of 215 (2026-10-05: 232 -> 215)."""
        self.assertEqual(_first_drop("BarbarianBarrel"), 215)

    def test_barbarian_barrel_kills_goblin(self):
        self.assertTrue(_dies(["BarbarianBarrel"], "Goblin", ticks=40))


class ArrowsThresholdTest(unittest.TestCase):
    def test_arrows_kill_princess(self):
        self.assertTrue(_dies(["Arrows"], "Princess"))

    def test_arrows_kill_dart_goblin(self):
        self.assertTrue(_dies(["Arrows"], "DartGoblin"))

    def test_arrows_kill_bomber(self):
        self.assertTrue(_dies(["Arrows"], "Bomber"))

    def test_arrows_kill_wall_breaker(self):
        self.assertTrue(_dies(["Arrows"], "Wallbreaker"))

    def test_arrows_kill_ice_spirit(self):
        self.assertTrue(_dies(["Arrows"], "IceSpirits"))

    def test_musketeer_survives_arrows(self):
        self.assertGreater(_spells_on(["Arrows"], "Musketeer"), 0)

    def test_mega_minion_survives_arrows(self):
        self.assertGreater(_spells_on(["Arrows"], "MegaMinion"), 0)


class FireballThresholdTest(unittest.TestCase):
    def test_fireball_kills_ice_wizard(self):
        self.assertTrue(_dies(["FireballSpell"], "IceWizard"))

    def test_fireball_kills_firecracker(self):
        self.assertTrue(_dies(["FireballSpell"], "Firecracker"))

    def test_fireball_kills_princess(self):
        self.assertTrue(_dies(["FireballSpell"], "Princess"))

    def test_fireball_kills_archer(self):
        self.assertTrue(_dies(["FireballSpell"], "Archer"))

    def test_fireball_kills_bomber(self):
        self.assertTrue(_dies(["FireballSpell"], "Bomber"))

    def test_fireball_kills_a_zappy(self):
        self.assertTrue(_dies(["FireballSpell"], "MiniZapMachine"))

    def test_mega_minion_survives_fireball(self):
        self.assertGreater(_spells_on(["FireballSpell"], "MegaMinion"), 0)

    def test_bandit_survives_fireball(self):
        self.assertGreater(_spells_on(["FireballSpell"], "Bandit"), 0)

    def test_fisherman_survives_fireball(self):
        self.assertGreater(_spells_on(["FireballSpell"], "Fisherman"), 0)

    def test_hunter_survives_fireball(self):
        self.assertGreater(_spells_on(["FireballSpell"], "Hunter"), 0)

    def test_electro_dragon_survives_fireball(self):
        self.assertGreater(_spells_on(["FireballSpell"], "ElectroDragon"), 0)


class HeavySpellThresholdTest(unittest.TestCase):
    def test_wizard_survives_poison(self):
        """real-game mismatch: Poison (736 total) kills a Wizard (755 HP); the engine deals 1160."""
        self.assertGreater(_spells_on(["Poison"], "Wizard", ticks=240), 0)

    def test_poison_kills_electro_wizard(self):
        self.assertTrue(_dies(["Poison"], "ElectroWizard", ticks=240))

    def test_poison_kills_ice_wizard(self):
        self.assertTrue(_dies(["Poison"], "IceWizard", ticks=240))

    def test_lightning_hit_is_1057(self):
        """real-game mismatch: Lightning deals 1689 to one troop instead of 1057."""
        self.assertEqual(1766 - _spells_on(["Lightning"], "Knight"), 1057)

    def test_lightning_kills_wizard(self):
        self.assertTrue(_dies(["Lightning"], "Wizard"))

    def test_lightning_kills_witch(self):
        self.assertTrue(_dies(["Lightning"], "Witch"))

    def test_lightning_kills_mega_minion(self):
        self.assertTrue(_dies(["Lightning"], "MegaMinion"))

    def test_baby_dragon_survives_lightning(self):
        """real-game mismatch: Lightning kills a Baby Dragon (1152 HP); 1057 leaves it on 95."""
        self.assertGreater(_spells_on(["Lightning"], "BabyDragon"), 0)

    def test_executioner_survives_lightning(self):
        """real-game mismatch: Lightning kills an Executioner (1280 HP); 1057 leaves 223."""
        self.assertGreater(_spells_on(["Lightning"], "Executioner"), 0)

    def test_inferno_dragon_survives_lightning(self):
        """real-game mismatch: Lightning kills an Inferno Dragon (1295 HP); 1057 leaves 238."""
        self.assertGreater(_spells_on(["Lightning"], "InfernoDragon"), 0)

    def test_sparky_survives_lightning(self):
        """real-game mismatch: Lightning (engine 1689) kills a Sparky; 1057 leaves it on 394."""
        self.assertGreater(_spells_on(["Lightning"], "Sparky"), 0)

    def test_lightning_hits_the_three_highest_hp_targets(self):
        """real-game mismatch: Lightning also strikes a Skeleton beside three bigger targets; it hits only the 3 highest-HP."""
        battle = _battle(["Lightning"], ["Knight"])
        golem = _frozen(battle, 1, "Golem", 9000, 23000)
        giant = _frozen(battle, 1, "Giant", 8000, 21500)
        knight = _frozen(battle, 1, "Knight", 10000, 21500)
        skeleton = _frozen(battle, 1, "Skeleton", 9000, 21000)
        full = [_hp(u) for u in (golem, giant, knight)]
        _play(battle, 0, "Lightning", 9000, 22000)
        _step(battle, 100)
        self.assertEqual(_hp(skeleton), 81)
        self.assertTrue(all(_hp(u) < f for u, f in zip((golem, giant, knight), full)))

    def test_rocket_kills_sparky(self):
        self.assertTrue(_dies(["Rocket"], "Sparky"))

    def test_rocket_kills_inferno_dragon(self):
        self.assertTrue(_dies(["Rocket"], "InfernoDragon"))

    def test_rocket_kills_mortar(self):
        self.assertTrue(_dies(["Rocket"], "Mortar"))

    def test_rocket_kills_tesla(self):
        self.assertTrue(_dies(["Rocket"], "Tesla"))

    def test_inferno_tower_survives_rocket(self):
        self.assertGreater(_spells_on(["Rocket"], "InfernoTower"), 0)

    def test_x_bow_survives_rocket(self):
        self.assertGreater(_spells_on(["Rocket"], "XBow"), 0)

    def test_earthquake_destroys_a_cannon(self):
        """Earthquake's 849 building damage destroys an 824-HP Cannon (wiki table)."""
        self.assertTrue(_dies(["Earthquake"], "Cannon", ticks=120))

    def test_tornado_total_damage_is_84(self):
        """real-game mismatch: Tornado deals 270 to a troop; the wiki table gives 84 at level 11."""
        self.assertEqual(_total_drop("Tornado", ticks=100), 84)

    def test_rage_deals_179(self):
        """Rage's cast damage (RageDamage, base 112) lands 179 (REAL_GAME_MECHANICS S5)."""
        self.assertEqual(_total_drop("Rage", ticks=60), 179)

    @unittest.expectedFailure
    def test_royal_delivery_box_deals_384(self):
        """real-game mismatch: the Royal Delivery box deals 437 (an older value) instead of 384."""
        self.assertEqual(_first_drop("RoyalDelivery", ticks=120), 384)


class ShieldTest(unittest.TestCase):
    """A shield takes the whole hit that breaks it; nothing carries over (S12)."""

    def test_fireball_only_pops_a_dark_prince_shield(self):
        self.assertEqual(_spells_on(["FireballSpell"], "DarkPrince"), 1200)

    def test_lightning_only_pops_a_dark_prince_shield(self):
        self.assertEqual(_spells_on(["Lightning"], "DarkPrince"), 1200)

    def test_fireball_only_pops_a_royal_recruit_shield(self):
        self.assertEqual(_spells_on(["FireballSpell"], "Recruit"), 547)

    def test_zap_leaves_a_guard_whole(self):
        self.assertEqual(_spells_on(["Zap"], "SkeletonWarrior"), 81)

    def test_log_does_not_kill_a_guard(self):
        self.assertEqual(_spells_on(["LogProjectileRolling"], "SkeletonWarrior"), 81)

    def test_arrows_do_not_kill_a_guard(self):
        self.assertEqual(_spells_on(["Arrows"], "SkeletonWarrior"), 81)


# ---------------------------------------------------------------------------
# 3. Elixir trades against swarms and spawners
# ---------------------------------------------------------------------------

class ElixirTradeTest(unittest.TestCase):
    def test_log_clears_a_goblin_barrel(self):
        self.assertEqual(_group_spell_rolling("LogProjectileRolling", "GoblinBarrel", 50), (3, 0))

    def test_zap_does_not_clear_a_goblin_barrel(self):
        self.assertEqual(_group_spell_rolling("Zap", "GoblinBarrel", 10), (3, 3))

    def test_arrows_clear_a_goblin_barrel(self):
        self.assertEqual(_group_spell_rolling("Arrows", "GoblinBarrel", 60)[1], 0)

    def test_snowball_does_not_clear_a_goblin_barrel(self):
        self.assertEqual(_group_spell_rolling("Snowball", "GoblinBarrel", 20), (3, 3))

    def test_barbarian_barrel_clears_a_goblin_barrel(self):
        self.assertEqual(_group_spell_rolling("BarbarianBarrel", "GoblinBarrel", 40), (3, 0))

    def test_fireball_does_not_kill_barbarians(self):
        deployed, alive = _group_spell("FireballSpell", "Barbarians", 30)
        self.assertEqual((deployed, alive), (5, 5))

    def test_arrows_clear_minions(self):
        self.assertEqual(_group_spell("Arrows", "Minions", 60), (3, 0))

    def test_arrows_clear_spear_goblins(self):
        self.assertEqual(_group_spell("Arrows", "SpearGoblins", 60), (3, 0))

    def test_zap_clears_skeletons(self):
        self.assertEqual(_group_spell("Zap", "Skeletons", 10), (3, 0))

    def test_lightning_kills_three_musketeers(self):
        battle = _battle(["Lightning"], ["ThreeMusketeers"])
        for dx in (-1000, 0, 1000):
            _frozen(battle, 1, "ThreeMusketeer", 9000 + dx, 22000)
        _play(battle, 0, "Lightning", 9000, 22000)
        _step(battle, 100)
        self.assertEqual(_units(battle, 1), [])

    def test_fireball_does_not_kill_a_three_musketeer(self):
        self.assertGreater(_spells_on(["FireballSpell"], "ThreeMusketeer"), 0)


# ---------------------------------------------------------------------------
# 4. Splash against swarms, and duels between common troops
# ---------------------------------------------------------------------------

class SplashVsSwarmTest(unittest.TestCase):
    def _single_wins(self, single, swarm):
        mine, theirs = _swarm_duel(single, swarm)
        self.assertEqual(theirs, [])
        self.assertEqual(len(mine), 1)

    def _swarm_wins(self, single, swarm):
        mine, theirs = _swarm_duel(single, swarm)
        self.assertEqual(mine, [])
        self.assertGreater(len(theirs), 0)

    def test_wizard_beats_minion_horde(self):
        self._single_wins("Wizard", "MinionHorde")

    def test_wizard_beats_bats(self):
        self._single_wins("Wizard", "Bats")

    def test_wizard_beats_goblin_gang(self):
        self._single_wins("Wizard", "GoblinGang")

    def test_baby_dragon_beats_skeleton_army(self):
        self._single_wins("BabyDragon", "SkeletonArmy")

    def test_baby_dragon_beats_bats(self):
        self._single_wins("BabyDragon", "Bats")

    def test_executioner_beats_minion_horde(self):
        # Passes since the axe is a boomerang hitting out and back
        # (test_troop_mechanics_a.ExecutionerAxeTest).
        self._single_wins("Executioner", "MinionHorde")

    def test_executioner_beats_skeleton_army(self):
        self._single_wins("Executioner", "SkeletonArmy")

    def test_executioner_beats_bats(self):
        self._single_wins("Executioner", "Bats")

    def test_bowler_beats_skeleton_army(self):
        self._single_wins("Bowler", "SkeletonArmy")

    def test_mega_knight_beats_skeleton_army(self):
        self._single_wins("MegaKnight", "SkeletonArmy")

    def test_dark_prince_beats_skeleton_army(self):
        self._single_wins("DarkPrince", "SkeletonArmy")

    def test_valkyrie_loses_to_minion_horde(self):
        self._swarm_wins("Valkyrie", "MinionHorde")

    def test_valkyrie_loses_to_bats(self):
        self._swarm_wins("Valkyrie", "Bats")

    def test_bowler_loses_to_minion_horde(self):
        self._swarm_wins("Bowler", "MinionHorde")

    def test_bowler_loses_to_bats(self):
        self._swarm_wins("Bowler", "Bats")

    def test_musketeer_loses_to_skeleton_army(self):
        self._swarm_wins("Musketeer", "SkeletonArmy")

    def test_mini_pekka_loses_to_bats(self):
        self._swarm_wins("MiniPekka", "Bats")

    def test_barbarians_beat_mini_pekka(self):
        """Barbarians beat a Mini P.E.K.K.A comfortably (S12, H). The engine let the
        Mini P.E.K.K.A win on 46 HP because an ATTACKING unit skipped the movement
        visit, so attacking Barbarians never took a push and the rest jammed behind
        them; crforge runs the push pass in every state. Two Barbarians now survive,
        on the snapped (9500, 20500) drop and head-on alike."""
        mini, barbs = _swarm_duel("MiniPekka", "Barbarians")
        self.assertEqual(mini, [])
        self.assertGreaterEqual(len(barbs), 2)

    def test_barbarians_beat_knight(self):
        knights, barbs = _swarm_duel("Knight", "Barbarians")
        self.assertEqual(knights, [])
        self.assertGreater(len(barbs), 0)


def _peak_surround(single, swarm, x):
    """The most swarm bodies attacking at once while the lone side-0 troop lives.

    The single troop is the swarm's only enemy, so every ATTACKING swarm body is
    hitting it. The swarm is dropped at (x, 20500), 2500 from the single troop.
    """
    battle = _battle([single], [swarm])
    battle._spawn(0, single, 9000, 18000)
    assert _play(battle, 1, swarm, x, 20500)
    target = _units(battle, 0)[0]
    peak = 0
    for _ in range(600):
        battle.step()
        if target.dead or not _units(battle, 1):
            break
        peak = max(peak, sum(1 for u in _units(battle, 1)
                             if u.entity.state == ATTACKING))
    return peak


class SwarmSurroundTest(unittest.TestCase):
    """A melee swarm surrounds a single melee target (engagement #16).

    In the real game the bodies behind the first attackers slide around them and
    attack from the sides, so a Knight takes all five Barbarians at once. The
    engine skipped the movement visit for ATTACKING units, so those were walls
    and the rest queued behind them. crforge runs the push pass in every state.
    Measured with the attacker push removed, at drops 9000 / 9500 / 10500:
    Barbarians on Knight 3/3/3 (now 5/5/4), Barbarians on Mini P.E.K.K.A
    2/2/2 (now 3/3/3), Skeleton Army on P.E.K.K.A 8/8/7 (now 10/10/11),
    Goblins on Knight 2/2/2 (now 3/3/2). The off-axis drops are the case that
    used to jam (the deploy mask snaps a 9000 drop to the 9500 tile centre).
    """

    def _at_least(self, single, swarm, peak, drops=(9000, 9500, 10500)):
        for x in drops:
            with self.subTest(drop_x=x):
                self.assertGreaterEqual(_peak_surround(single, swarm, x), peak)

    def test_five_barbarians_surround_a_knight(self):
        self._at_least("Knight", "Barbarians", 5, drops=(9000, 9500))

    def test_barbarians_surround_a_mini_pekka(self):
        self._at_least("MiniPekka", "Barbarians", 3)

    def test_skeleton_army_surrounds_a_pekka(self):
        # 10 -> 9 with the shipped Skeleton row (2026-12 new-cards landing): hit
        # speed 1100 / load 600 (wiki Skeletons and Skeleton Army: 1.1 sec; the
        # 2023 row had 1000 / 500) measures 9/9/11 (was 10/10/11); still above
        # the 8/8/7 the engine gave without the attacker push.
        self._at_least("Pekka", "SkeletonArmy", 9)

    def test_goblins_surround_a_knight(self):
        self._at_least("Knight", "Goblins", 3, drops=(9000, 9500))


class Duel2Test(unittest.TestCase):
    def _wins(self, winner, loser):
        a, b = _duel(winner, loser, ticks=900)
        self.assertEqual(b, [], "%s should die" % loser)
        self.assertEqual(len(a), 1)

    def test_pekka_beats_mini_pekka(self):
        self._wins("Pekka", "MiniPekka")

    def test_pekka_beats_prince(self):
        self._wins("Pekka", "Prince")

    def test_pekka_beats_knight(self):
        self._wins("Pekka", "Knight")

    def test_mega_knight_beats_valkyrie(self):
        self._wins("MegaKnight", "Valkyrie")

    def test_mega_knight_beats_knight(self):
        self._wins("MegaKnight", "Knight")

    def test_lumberjack_beats_knight(self):
        self._wins("Lumberjack", "Knight")

    def test_mega_minion_beats_knight(self):
        self._wins("MegaMinion", "Knight")

    def test_inferno_dragon_melts_a_giant(self):
        battle = _battle(["InfernoDragon"], ["Giant"])
        battle._spawn(0, "InfernoDragon", 9000, 12000)
        battle._spawn(1, "Giant", 9000, 15500)
        giant = _units(battle, 1, "Giant")[0]
        _step(battle, 300)
        self.assertTrue(giant.dead)


# ---------------------------------------------------------------------------
# 5. Building pulls and building-only targeting
# ---------------------------------------------------------------------------

class BuildingPullTest(unittest.TestCase):
    """A centre building placed as a building-targeter crosses the river takes
    its aggro before any crown tower is hit (S12, community pull guides)."""

    def _pulled(self, attacker, row, building):
        self.assertEqual(_pull(attacker, row, building), "building")

    def test_cannon_pulls_hog(self):
        self._pulled("HogRider", "HogRider", "Cannon")

    def test_tesla_pulls_hog(self):
        self._pulled("HogRider", "HogRider", "Tesla")

    def test_bomb_tower_pulls_hog(self):
        self._pulled("HogRider", "HogRider", "BombTower")

    def test_tombstone_pulls_hog(self):
        self._pulled("HogRider", "HogRider", "Tombstone")

    def test_inferno_tower_pulls_hog(self):
        self._pulled("HogRider", "HogRider", "InfernoTower")

    def test_cannon_pulls_giant(self):
        self._pulled("Giant", "Giant", "Cannon")

    def test_tesla_pulls_giant(self):
        self._pulled("Giant", "Giant", "Tesla")

    def test_bomb_tower_pulls_giant(self):
        self._pulled("Giant", "Giant", "BombTower")

    def test_tombstone_pulls_giant(self):
        self._pulled("Giant", "Giant", "Tombstone")

    def test_cannon_pulls_golem(self):
        self._pulled("Golem", "Golem", "Cannon")

    def test_tombstone_pulls_golem(self):
        self._pulled("Golem", "Golem", "Tombstone")

    def test_cannon_pulls_royal_giant(self):
        self._pulled("RoyalGiant", "RoyalGiant", "Cannon")

    def test_tesla_pulls_royal_giant(self):
        self._pulled("RoyalGiant", "RoyalGiant", "Tesla")

    def test_cannon_pulls_ram_rider(self):
        self._pulled("RamRider", "Ram", "Cannon")

    def test_tesla_pulls_balloon(self):
        self._pulled("Balloon", "Balloon", "Tesla")

    def test_cannon_pulls_balloon(self):
        # The Cannon cannot shoot the Balloon, but the Balloon still targets it.
        self._pulled("Balloon", "Balloon", "Cannon")


class TargetingRulesTest(unittest.TestCase):
    def _shot(self, building, air_target):
        battle = _battle([building], [air_target])
        battle._spawn(0, building, 9000, 11000, deploy_ms=0)
        target = _frozen(battle, 1, air_target, 9000, 14000)
        full = _hp(target)
        _step(battle, 120)
        return _hp(target) < full

    def test_cannon_cannot_hit_a_balloon(self):
        self.assertFalse(self._shot("Cannon", "Balloon"))

    def test_bomb_tower_cannot_hit_a_balloon(self):
        self.assertFalse(self._shot("BombTower", "Balloon"))

    def test_tesla_hits_a_balloon(self):
        self.assertTrue(self._shot("Tesla", "Balloon"))

    def test_inferno_tower_hits_a_balloon(self):
        self.assertTrue(self._shot("InfernoTower", "Balloon"))

    def test_mega_knight_cannot_hit_a_minion(self):
        battle = _battle(["MegaKnight"], ["Minion"])
        battle._spawn(0, "MegaKnight", 9000, 12500, deploy_ms=0)
        minion = _frozen(battle, 1, "Minion", 9000, 13500)
        _step(battle, 120)
        self.assertEqual(_hp(minion), 230)

    def _ignores_knight(self, attacker, row):
        battle = _battle(["Knight"], [attacker])
        _play(battle, 1, attacker, 14500, 18500)
        _first(battle, 1, row, limit=120)
        battle._spawn(0, "Knight", 14500, 13000)
        knight = _units(battle, 0, "Knight")[0]
        _step(battle, 260)
        self.assertEqual(knight.hp.hit_points, 1766)

    def test_hog_rider_ignores_a_knight(self):
        self._ignores_knight("HogRider", "HogRider")

    def test_golem_ignores_a_knight(self):
        self._ignores_knight("Golem", "Golem")

    def test_royal_giant_ignores_a_knight(self):
        self._ignores_knight("RoyalGiant", "RoyalGiant")

    def test_balloon_ignores_a_musketeer(self):
        battle = _battle(["Knight"], ["Balloon"])
        battle._spawn(1, "Balloon", 9000, 17000)
        musketeer = _frozen(battle, 0, "Musketeer", 9000, 14000)
        _step(battle, 200)
        self.assertEqual(_hp(musketeer), _max_hp(musketeer))


# ---------------------------------------------------------------------------
# 6. King activation and crown towers
# ---------------------------------------------------------------------------

class KingTowerTest(unittest.TestCase):
    def test_fireball_on_a_princess_does_not_wake_the_king(self):
        battle = _battle(["FireballSpell"])
        king = _tower(battle, 1, "king")
        _play(battle, 0, "FireballSpell", 14500, 25500)
        _step(battle, 120)
        self.assertTrue(king.hold_fire)

    def test_a_log_reaching_the_king_wakes_it(self):
        # The Log deploys on its caster's own half only (Clash Royale Wiki, The
        # Log; deploy_mask.SPELL_OWN_SIDE), so it reaches the King only from a
        # pocket: from the own river bank it stops at y 24600, short of him
        # (29000, radius 1400).  The old (9000, 20500) cast in the enemy half
        # is no longer legal; the wake by the Log's damage alone is pinned by
        # test_match_rules.KingActivationRuleTest.
        battle = _battle(["LogProjectileRolling"])
        king = _tower(battle, 1, "king")
        _play(battle, 0, "LogProjectileRolling", 9000, 14500)
        _step(battle, 200)
        self.assertEqual(king.hp.hit_points, king.hp.maximum)
        self.assertTrue(king.hold_fire)

        # With side 1's left princess down her pocket (rows 15..20, columns up
        # to 8) opens to the Log; from its last row the roll ends at 30600 and
        # passes 500 beside the King's centre.
        battle = _battle(["LogProjectileRolling"])
        king = _tower(battle, 1, "king")
        princess = _tower(battle, 1, "left")
        princess.hp.hit_points = 0
        battle.on_death(princess)
        self.assertTrue(_play(battle, 0, "LogProjectileRolling", 8500, 20500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (8500, 20500))
        _step(battle, 200)
        self.assertLess(king.hp.hit_points, king.hp.maximum)
        self.assertFalse(king.hold_fire)

    def test_arrows_on_the_king_wake_it(self):
        battle = _battle(["Arrows"])
        king = _tower(battle, 1, "king")
        _play(battle, 0, "Arrows", 9000, 28500)
        _step(battle, 160)
        self.assertFalse(king.hold_fire)

    def _shot_at(self, y):
        battle = _battle(["Knight"])
        target = _frozen(battle, 1, "Knight", 14500, y)
        _step(battle, 60)
        return _hp(target) < 1766

    def test_princess_tower_reaches_7_tiles(self):
        self.assertTrue(self._shot_at(6500 + 7000))

    def test_princess_tower_does_not_reach_10_5_tiles(self):
        self.assertFalse(self._shot_at(6500 + 10500))

    def _tower_stats(self, level):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), king_levels=(level, level))
        princess = _tower(battle, 1, "left")
        king = _tower(battle, 1, "king")
        golem_battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), king_levels=(level, level))
        golem = _frozen(golem_battle, 1, "Golem", 3500, 12500)
        golem.hp.hit_points = BIG
        shot = next(d for d in _drops(golem_battle, golem, 60))
        return princess.hp.hit_points, king.hp.hit_points, shot

    def test_level_14_towers(self):
        """RoyaleAPI King Level 14 table: Princess 4032 HP / 144, King 6408 HP."""
        self.assertEqual(self._tower_stats(14), (4032, 6408, 144))

    def test_level_9_towers(self):
        """Level 9 towers: Princess 2534 HP / 90, King 4008 HP."""
        self.assertEqual(self._tower_stats(9), (2534, 4008, 90))


# ---------------------------------------------------------------------------
# 7. Retarget and reset interactions
# ---------------------------------------------------------------------------

class ResetTest(unittest.TestCase):
    def test_zap_resets_the_inferno_dragon(self):
        def zap(battle, inferno):
            _play(battle, 1, "Zap", inferno.entity.x, inferno.entity.y)
        first, stage1 = _stage1_after_reset(self, "InfernoDragon", zap)
        self.assertEqual(first, stage1)

    def test_lightning_resets_the_inferno_tower(self):
        """real-game mismatch: Lightning neither stuns nor resets; the Inferno Tower keeps hitting 1024."""
        def bolt(battle, inferno):
            _play(battle, 1, "Lightning", inferno.entity.x, inferno.entity.y)
        first, stage1 = _stage1_after_reset(self, "InfernoTower", bolt)
        self.assertEqual(first, stage1)

    def test_freeze_resets_the_inferno_tower(self):
        def freeze(battle, inferno):
            _play(battle, 1, "Freeze", inferno.entity.x, inferno.entity.y)
        base, _ = _ramp_hits("InfernoTower")
        stage1 = min(d for _, d in base)
        hits, fired = _ramp_hits("InfernoTower", freeze, ticks=300)
        after = [d for t, d in hits if t > fired + 75]
        self.assertTrue(after)
        self.assertEqual(after[0], stage1)

    def test_ice_spirit_resets_the_inferno_tower(self):
        def spirit(battle, inferno):
            battle._spawn(1, "IceSpirits", inferno.entity.x + 1500, inferno.entity.y + 1500,
                          deploy_ms=0)
        first, stage1 = _stage1_after_reset(self, "InfernoTower", spirit)
        self.assertEqual(first, stage1)

    def test_electro_spirit_resets_the_inferno_tower(self):
        def spirit(battle, inferno):
            battle._spawn(1, "ElectroSpirit", inferno.entity.x + 1500, inferno.entity.y + 1500,
                          deploy_ms=0)
        first, stage1 = _stage1_after_reset(self, "InfernoTower", spirit)
        self.assertEqual(first, stage1)

    def test_electro_wizard_keeps_the_inferno_dragon_off_its_top_stage(self):
        """E-Wiz stuns every 1.8 s, so the Inferno Dragon never ramps to stage 3 (S12)."""
        base, _ = _ramp_hits("InfernoDragon")
        top = max(d for _, d in base)
        battle = _battle(["InfernoDragon"], ["ElectroWizard"])
        battle._spawn(0, "InfernoDragon", 9000, 12000, deploy_ms=0)
        golem = _frozen(battle, 1, "Golem", 9000, 14500)
        golem.hp.hit_points = BIG
        battle._spawn(1, "ElectroWizard", 12000, 15500, deploy_ms=0)
        drops = _drops(battle, golem, 140)
        self.assertTrue(drops)
        self.assertLess(max(drops), top)

    def test_freeze_resets_sparky(self):
        def shots(freeze_at=None):
            battle = _battle(["Knight"], ["Freeze"])
            battle._spawn(0, "Sparky", 9000, 12000)
            sparky = _units(battle, 0)[0]
            golem = _frozen(battle, 1, "Golem", 9000, 16500)
            out, last = [], _hp(golem)
            for tick in range(320):
                if freeze_at is not None and tick == freeze_at:
                    _play(battle, 1, "Freeze", sparky.entity.x, sparky.entity.y)
                battle.step()
                if _hp(golem) < last - 300:
                    out.append(tick)
                last = _hp(golem)
            return out
        base = shots()
        frozen = shots(freeze_at=base[1] - 10)
        self.assertGreaterEqual(frozen[1], base[1] - 10 + (3500 + 3000) // TICK_MS)

    def test_electro_wizard_spawn_zap_is_192(self):
        """real-game mismatch: the Electro Wizard's deploy zap (192, 0.5 s stun) is not dealt."""
        battle = _battle(["ElectroWizard"], ["Golem"])
        golem = _frozen(battle, 1, "Golem", 9000, 15800)  # out of the towers' reach
        golem.hp.hit_points = BIG
        _play(battle, 0, "ElectroWizard", 9000, 14000)
        self.assertEqual(_drops(battle, golem, 40)[:1], [192])

    def test_ice_wizard_spawn_damage_is_84(self):
        """The Ice Wizard's deploy blast (84, -30% slow): matched since data-shipped
        (2026-12-02), the shipped AEO.IceWizardCold at the body's level."""
        battle = _battle(["IceWizard"], ["Golem"])
        golem = _frozen(battle, 1, "Golem", 9000, 15800)  # out of the towers' reach
        golem.hp.hit_points = BIG
        _play(battle, 0, "IceWizard", 9000, 14000)
        self.assertEqual(_drops(battle, golem, 30)[:1], [84])


# ---------------------------------------------------------------------------
# 8. Knockback
# ---------------------------------------------------------------------------

class KnockbackTest(unittest.TestCase):
    def _moved(self, spell, target, aim_dy=-500):
        battle = _battle([spell], [target])
        unit = _frozen(battle, 1, target, 9000, 22000)
        x0, y0 = unit.entity.x, unit.entity.y
        _play(battle, 0, spell, 9000, 22000 + aim_dy)
        _step(battle, 60)
        return math.hypot(unit.entity.x - x0, unit.entity.y - y0)

    def test_fireball_knocks_back_a_musketeer(self):
        self.assertGreater(self._moved("FireballSpell", "Musketeer"), 200)

    def test_snowball_knocks_back_a_knight(self):
        self.assertGreater(self._moved("Snowball", "Knight"), 200)

    def test_log_does_not_move_a_cannon(self):
        """Buildings never move: The Log (a PushbackAll roll) leaves a Cannon in place."""
        self.assertEqual(self._moved("LogProjectileRolling", "Cannon", aim_dy=-2000), 0)

    def test_fireball_does_not_move_a_cannon(self):
        """Buildings never move: Fireball leaves a Cannon in place."""
        self.assertEqual(self._moved("FireballSpell", "Cannon"), 0)

    def test_bowler_pushes_along_its_roll(self):
        """A troop the boulder catches short of its impact point is pushed on,
        away from the Bowler, not pulled back toward it (radial push)."""
        battle = _battle(["Bowler"], ["Knight", "Knight"])
        _frozen(battle, 1, "Knight", 9000, 13500)
        near = _frozen(battle, 1, "Knight", 9800, 13000)
        y0 = near.entity.y
        battle._spawn(0, "Bowler", 9000, 10500, deploy_ms=0)
        _step(battle, 40)
        self.assertLess(_hp(near), 1766)
        self.assertGreater(near.entity.y - y0, 500)

    def test_bowler_boulder_rolls_through_a_line(self):
        """Real game (CR wiki / Sportskeeda "Bowler"): the boulder rolls
        through its target and on for ~7 tiles, damaging and knocking back
        every ground troop in its path.  The engine used to deal one 1.8-tile
        circle at the target, so a Knight 3 tiles behind it was untouched.
        Here the boulder runs from the Bowler (pushed from y 4000 to 4901) to
        its 7000 range (y 11901): the three Knights on the line are hit once each and pushed
        on along the roll; one 2.5 tiles off the line and one past the range
        are not hit."""
        battle = _battle(["Bowler"], ["Knight"] * 4)
        line = [_frozen(battle, 1, "Knight", 9000, y) for y in (7000, 8500, 10000)]
        off = _frozen(battle, 1, "Knight", 11500, 8500)
        # 1500 past the roll's end (11901: the Bowler is pushed out of the King
        # Tower to y 4901 before it throws, see below); was 12500 for an end
        # at 11000.
        far = _frozen(battle, 1, "Knight", 9000, 13401)
        y0 = [k.entity.y for k in line]
        battle._spawn(0, "Bowler", 9000, 4000, deploy_ms=0)
        boulder = None
        for _ in range(200):
            battle.step()
            rolling = [p for p in battle.projectiles if p.name == "BowlerProjectile"]
            if rolling:
                boulder = rolling[0]
            elif boulder is not None:
                break
        self.assertIsNotNone(boulder)
        # The Bowler is placed 1000 from the King Tower's centre, inside its
        # 1400 + 500 contact; the push pass (it runs for an attacking unit too,
        # as crforge) moves it out to y 4901 before it throws, so the roll ends
        # 7000 on, at 11901.
        bowler = [u for u in battle.units if u.card == "Bowler"][0]
        self.assertEqual((bowler.entity.x, bowler.entity.y), (9000, 4901))
        self.assertEqual((boulder.target_x, boulder.target_y), (9000, 11901))
        self.assertEqual(boulder.hit_ids, {k.id for k in line})
        self.assertNotIn(off.id, boulder.hit_ids)
        self.assertNotIn(far.id, boulder.hit_ids)
        for knight, y in zip(line, y0):
            self.assertEqual(knight.entity.y - y, 1000)

    def test_log_does_not_move_a_princess_tower(self):
        """Crown towers never move, not even for The Log's PushbackAll roll."""
        battle = _battle(["LogProjectileRolling"])
        tower = _tower(battle, 1, "left")
        x0, y0 = tower.entity.x, tower.entity.y
        _play(battle, 0, "LogProjectileRolling", tower.entity.x, tower.entity.y - 4000)
        _step(battle, 80)
        self.assertEqual((tower.entity.x, tower.entity.y), (x0, y0))

    def test_bowler_knocks_back_a_knight(self):
        """A Bowler boulder knocks its target back along its roll.  The boulder
        lands on the Knight's own point, so the push follows the shot's heading.
        (The Knight sits on dry ground: y 15000 is the river's first water row,
        where no push can land.)"""
        battle = _battle(["Bowler"], ["Knight"])
        knight = _frozen(battle, 1, "Knight", 9000, 13500)
        battle._spawn(0, "Bowler", 9000, 10500, deploy_ms=0)
        y0 = knight.entity.y
        for _ in range(120):
            battle.step()
            if _hp(knight) < 1766:
                break
        _step(battle, 10)
        self.assertGreater(knight.entity.y - y0, 200)


# ---------------------------------------------------------------------------
# 9. Death damage
# ---------------------------------------------------------------------------

class DeathDamageTest(unittest.TestCase):
    """Level-11 death damage from the wiki's level-11 card variables."""

    def test_golem_death_damage_225(self):
        """real-game mismatch: Golem's death blast is 140 (the unscaled row value) instead of 225."""
        self.assertEqual(_death_drop("Golem"), 225)

    def test_golemite_death_damage_99(self):
        """real-game mismatch: a Golemite's death blast is 62 instead of 99."""
        self.assertEqual(_death_drop("Golemite"), 99)

    def test_ice_golem_death_damage_84(self):
        """real-game mismatch: the Ice Golem's death nova is 40 instead of 84."""
        self.assertEqual(_death_drop("IceGolemite"), 84)

    def test_balloon_death_damage_240(self):
        """real-game mismatch: the Balloon's death bomb is 150 instead of 240."""
        self.assertEqual(_death_drop("Balloon"), 240)

    def test_giant_skeleton_death_damage_688(self):
        """real-game mismatch: the Giant Skeleton's bomb is 334 instead of 688."""
        self.assertEqual(_death_drop("GiantSkeleton"), 688)

    def test_bomb_tower_death_damage_222(self):
        """real-game mismatch: the Bomb Tower's death bomb is 105 instead of 222."""
        self.assertEqual(_death_drop("BombTower"), 222)

    def test_phoenix_death_damage_163(self):
        """The Phoenix's death fireball deals 163 (wiki; special_attacks.py)."""
        self.assertEqual(_death_drop("Phoenix"), 163)

    def test_ice_golem_death_kills_a_skeleton(self):
        battle = _battle(["IceGolem"], ["Zap"])
        golem = _frozen(battle, 0, "IceGolemite", 9000, 12000)
        skeleton = _frozen(battle, 1, "Skeleton", 9000, 13200)
        golem.hp.hit_points = 1
        _play(battle, 1, "Zap", 9000, 11000)
        _step(battle, 40)
        self.assertTrue(golem.dead)
        self.assertTrue(skeleton.dead)

    def test_ice_golem_death_slows(self):
        """The Ice Golem's death nova (DeathAreaEffect FreezeIceGolemite) slows
        nearby enemies (real: -30% for 2.5 s; the shipped percent and time are
        the data owner's)."""
        battle = _battle(["IceGolem"], ["Zap"])
        golem = _frozen(battle, 0, "IceGolemite", 9000, 12000)
        knight = _frozen(battle, 1, "Knight", 9000, 13200)
        golem.hp.hit_points = 1
        _play(battle, 1, "Zap", 9000, 11000)
        slowed = False
        for _ in range(40):
            battle.step()
            slowed = slowed or knight.status_multiplier() < 1.0
        self.assertTrue(golem.dead)
        self.assertTrue(slowed)


# ---------------------------------------------------------------------------
# 10. Charges, ramps and status values
# ---------------------------------------------------------------------------

class SpecialValuesTest(unittest.TestCase):
    def _charge(self, attacker, victim="Knight", attacker_y=8000, victim_y=14500):
        battle = _battle([attacker], [victim])
        target = _frozen(battle, 1, victim, 9000, victim_y)
        target.hp.hit_points = BIG
        _play(battle, 0, attacker, 9000, attacker_y)
        drops = _drops(battle, target, 300)
        return drops[0] if drops else 0

    def test_dark_prince_charge_is_532(self):
        """real-game mismatch: the Dark Prince's charged hit is 793 instead of 532 (2 x 266)."""
        self.assertEqual(self._charge("DarkPrince"), 532)

    def test_battle_ram_charge_is_573(self):
        """real-game mismatch: the Battle Ram's charged hit on a building is 691 instead of 573."""
        self.assertEqual(self._charge("BattleRam", victim="Cannon"), 573)

    def test_ram_rider_charge_is_542(self):
        """real-game mismatch: the Ram Rider's charge does not double its hit (271 instead of 542)."""
        self.assertEqual(self._charge("RamRider", victim="Cannon"), 542)

    def _stages(self, attacker):
        hits, _ = _ramp_hits(attacker)
        return sorted(set(d for _, d in hits))

    def test_inferno_tower_stages_43_158_847(self):
        """real-game mismatch: Inferno Tower stages are 43/192/1024 instead of 43/158/847."""
        self.assertEqual(self._stages("InfernoTower"), [43, 158, 847])

    def test_inferno_dragon_stages_35_120_422(self):
        """real-game mismatch: Inferno Dragon stages are 35/256/896 instead of 35/120/422."""
        self.assertEqual(self._stages("InfernoDragon"), [35, 120, 422])

    def test_freeze_lasts_3_5_seconds(self):
        """real-game mismatch: Freeze holds a troop for 4 s; 3.5 s since 2026-09-08."""
        battle = _battle(["Freeze"], ["Knight"])
        knight = _frozen(battle, 1, "Knight", 9000, 22000)
        _play(battle, 0, "Freeze", 9000, 22000)
        start = None
        for _ in range(40):
            battle.step()
            if knight.stun_until_ms > battle.time_ms:
                start = battle.time_ms
                break
        self.assertIsNotNone(start)
        self.assertAlmostEqual(knight.stun_until_ms - start, 3500, delta=TICK_MS)

    def test_rage_boost_is_30_percent(self):
        """real-game mismatch: Rage boosts by 35%; the live Rage (and Lumberjack's) is +30%."""
        battle = _battle(["Rage", "Knight"])
        knight = _frozen(battle, 0, "Knight", 9000, 10000)
        _play(battle, 0, "Rage", 9000, 10000)
        best = 1.0
        for _ in range(40):
            battle.step()
            best = max(best, knight.status_multiplier())
        self.assertAlmostEqual(best, 1.30, places=2)


# ---------------------------------------------------------------------------
# 11. Deploy and first-hit timings
# ---------------------------------------------------------------------------

class TimingTest(unittest.TestCase):
    """First hit after a zero-deploy spawn in range (wiki 'First Hit Speed')."""

    def _first(self, card, real_ms):
        self.assertAlmostEqual(_first_hit_ms(card), real_ms, delta=2 * TICK_MS)

    def test_knight_first_hit_0_5_s(self):
        self._first("Knight", 500)

    def test_valkyrie_first_hit_0_1_s(self):
        self._first("Valkyrie", 100)

    def test_mini_pekka_first_hit_0_5_s(self):
        self._first("MiniPekka", 500)

    def test_pekka_first_hit_0_5_s(self):
        self._first("Pekka", 500)

    def test_barbarian_first_hit_0_4_s(self):
        self._first("Barbarian", 400)

    def test_lumberjack_first_hit_0_4_s(self):
        self._first("Lumberjack", 400)

    def test_skeleton_first_hit_0_5_s(self):
        self._first("Skeleton", 500)

    def test_mega_knight_first_hit_0_5_s(self):
        self._first("MegaKnight", 500)

    def test_golem_deploys_two_seconds_longer_than_a_knight(self):
        """Golem deploy 3 s, Knight 1 s (wiki)."""
        self.assertAlmostEqual(_first_move_ms("Golem") - _first_move_ms("Knight"), 2000,
                               delta=3 * TICK_MS)

    def test_x_bow_first_shot_after_its_3_5_s_deploy(self):
        """X-Bow: 3.5 s deploy + 0.4 s first hit; Cannon: 1 s + 1 s (wiki)."""
        self.assertAlmostEqual(_first_shot_ms("XBow") - _first_shot_ms("Cannon"), 1900,
                               delta=300)


# ---------------------------------------------------------------------------
# 12. River crossing
# ---------------------------------------------------------------------------

class RiverTest(unittest.TestCase):
    def test_a_royal_hog_jumps_the_river(self):
        """Royal Hogs jump the river (T6).  Each hog routes on its own: a hog that
        starts far up-field and in line with the bridge may still take it, so
        the check is that the hogs whose route crosses water jump it."""
        battle = _battle(["RoyalHogs"])
        _play(battle, 1, "RoyalHogs", 9000, 18500)
        _first(battle, 1, "RoyalHog")
        hogs = _units(battle, 1, "RoyalHog")
        xs = []
        for _ in range(300):
            battle.step()
            xs.extend(h.entity.x for h in hogs if 15000 <= h.entity.y <= 17000)
        self.assertTrue(_off_bridge(xs))

    def test_ram_rider_jumps_the_river(self):
        """The Ram Rider's Ram jumps the river (T6); its JumpEnabled lives on the
        Ram row, not on the RamRider card row."""
        self.assertTrue(_off_bridge(_river_xs("RamRider", "Ram")))

    def test_prince_jumps_the_river(self):
        """The Prince (and Dark Prince) jump the river since Supercell's February
        2022 balance changes (Prince: river jump, -4% HP); the shipped Prince row
        carries JumpEnabled.  The audit's 'Prince uses the bridge' row was stale."""
        self.assertTrue(_off_bridge(_river_xs("Prince", "Prince")))

    def test_bandit_dashes_across_the_river(self):
        """Real game: the Bandit's dash crosses the river (Sportskeeda "How to
        use Bandit"; Liquipedia patch history, 13 Nov 2023: fixed the dash not
        hitting targets across the river).  A Bandit 6.5 tiles short of a
        Musketeer on the far bank, away from the bridges (x 6500), dashes over
        the water, lands on the far bank and kills it.  Pinned invariant: the
        engine already did this.  (A target within ~1.3 tiles of the far bank
        makes the landing cell water, and crforge's Relocation tie rule puts
        the Bandit back on the near bank; not verifiable against the real game.)"""
        battle = _battle(["Bandit"], ["Musketeer"])
        musketeer = _frozen(battle, 1, "Musketeer", 6500, 19000)
        _play(battle, 0, "Bandit", 6500, 12500)
        _step(battle, 30)
        bandit = _units(battle, 0, "Assassin")[0]
        ys = []
        for _ in range(20):
            battle.step()
            ys.append(bandit.entity.y)
        self.assertTrue(any(15000 <= y < 17000 for y in ys))
        self.assertGreaterEqual(bandit.entity.y, 17000)
        # Re-pinned 0 -> 331 (troop-mech-b): the dash deals the real 389 at
        # level 11 (shipped DashDamage 152; wiki Bandit "389 (Dash)"), not the
        # stale 819 that one-shot the 720-HP Musketeer. The landing hit is
        # what this test pins: 721 - 389 = 332.
        self.assertEqual(_hp(musketeer), 332)

    def test_battle_ram_uses_the_bridge(self):
        """Battle Ram is not a river jumper (its row has no JumpEnabled)."""
        xs = _river_xs("BattleRam", "BattleRam")
        self.assertTrue(xs)
        self.assertFalse(_off_bridge(xs))

    def test_giant_uses_the_bridge(self):
        xs = _river_xs("Giant", "Giant")
        self.assertTrue(xs)
        self.assertFalse(_off_bridge(xs))

    def test_valkyrie_uses_the_bridge(self):
        xs = _river_xs("Valkyrie", "Valkyrie")
        self.assertTrue(xs)
        self.assertFalse(_off_bridge(xs))


# ---------------------------------------------------------------------------
# 13. Hidden and tunnelling bodies
# ---------------------------------------------------------------------------

class HiddenTest(unittest.TestCase):
    """Real game: a hidden body (HIDDEN tag) and a tunnelling one take no spell
    damage.  Every spell, death and zone hit goes through deal_area_damage,
    whose BattleAreaQueries.untouchable reads HIDDEN and untouchable(); the
    rolling Log reads both in _tick_rolling.  Pinned so a new path cannot skip it."""

    # Earthquake left this list (2026-12-01, building-mech): its area row sets
    # AffectsHidden, so it reaches a hidden body (crforge
    # WorldEntity.passedBy(reachesHidden)); real game: Earthquake damages a
    # Tesla hidden underground. Pinned below.
    SPELLS = ("FireballSpell", "Poison", "Arrows", "Zap", "Lightning",
              "Rocket", "LogProjectileRolling", "Snowball", "Tornado", "Rage")

    def test_no_spell_damages_a_hidden_troop(self):
        from crsim.movement import set_flag_now
        for spell in self.SPELLS:
            with self.subTest(spell=spell):
                battle = _battle([spell], ["Knight"])
                knight = _frozen(battle, 1, "Knight", 9000, 22000)
                hp = _hp(knight)
                _play(battle, 0, spell, 9000, 20000 if spell in ROLLING else 22000)
                for _ in range(100):
                    set_flag_now(knight.entity, "HIDDEN")
                    battle.step()
                self.assertEqual(_hp(knight), hp)

    def test_earthquake_reaches_a_hidden_troop(self):
        from crsim.movement import set_flag_now
        battle = _battle(["Earthquake"], ["Knight"])
        knight = _frozen(battle, 1, "Knight", 9000, 22000)
        hp = _hp(knight)
        _play(battle, 0, "Earthquake", 9000, 22000)
        for _ in range(100):
            set_flag_now(knight.entity, "HIDDEN")
            battle.step()
        self.assertLess(_hp(knight), hp)

    def test_zap_spares_a_tunnelling_miner(self):
        """Zap lands within 6 ticks (192 on a Knight); the tunnel lasts 28."""
        from crsim.entity import untouchable
        battle = _battle(["Zap"], ["Miner"])
        assert _play(battle, 1, "Miner", 9000, 12000)
        miner = _first(battle, 1, "Miner")
        self.assertTrue(untouchable(miner.entity, True))
        hp = _hp(miner)
        _play(battle, 0, "Zap", miner.entity.x, miner.entity.y)
        _step(battle, 6)
        self.assertTrue(untouchable(miner.entity, True))
        self.assertEqual(_hp(miner), hp)


if __name__ == "__main__":
    unittest.main()
