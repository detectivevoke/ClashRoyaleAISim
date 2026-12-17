# Real-game facts for the 8 champion and 18 hero abilities (docs/REAL_ABILITIES.md).
#
# The benchmark is the real game: Supercell balance notes
# and the Clash Royale wiki first, then the shipped 16.635.8 tables (live data since
# 2026-11-03, docs/REAL_GAME_VERSION.md), crforge never. Every assertion names its
# source. A test the ability modules fail today is expectedFailure with the real
# value and the module's value, so the suite stays green and the gap is visible.
#
# Sources (read 2026-12-01):
#   [AUG]  supercell.com/en/games/clashroyale/blog/news/final-august-balance-changes-826/
#          (2026-08-04, updated 2026-08-26)
#   [OCT]  supercell.com/en/games/clashroyale/blog/release-notes/october-balance-changes-2026/
#          (2026-10-06 and 2026-10-19)
#   [WIKI] clashroyale.fandom.com, through its MediaWiki API: the champion pages, the
#          */Hero pages and Heroes (ability tables, level-11 variables, History)
#   [ROW]  src/crsim/data/tables/*.toml, the live 16.635.8 rows
#
# Runs through tests/ability_harness.AbilityBattle (champions) and plain Battle with
# the hero effect functions called directly (heroes), as the two ability branches do.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ability_harness import (AbilityBattle, install_damage_hook,  # noqa: E402
                             remove_damage_hook, run, set_elixir, spawned)

from crsim import abilities  # noqa: E402
from crsim import champion_abilities as C  # noqa: E402
from crsim import hero_abilities as H  # noqa: E402
from crsim import hero_abilities_more  # noqa: E402,F401  (registers the other 12)
from crsim import state as S  # noqa: E402
from crsim.battle import ALL_CARDS, Battle  # noqa: E402

E = abilities.SCALE
FOREVER = 10 ** 6

CHAMPION_ROWS = {
    "ArcherQueen": "ArcherQueenRapid",
    "GoldenKnight": "GoldenKnightChain",
    "SkeletonKing": "SkeletonKing",
    "MightyMiner": "MightyMinerLaneSwitch",
    "Monk": "Deflect",
    "LittlePrince": "ChampGuardianAbility",
    "BossBandit": "BossBandit_ability",
    "goblinstein_doctor": "goblinstein_ability",
}

# The 18 heroes, wiki "Heroes" list and each */Hero page (ability cost column).
HERO_ROWS = {
    "Knight": "Knight_hero_Ability",
    "Giant": "GiantHero_Ability",
    "Mini P.E.K.K.A": "MiniPekkHeroAbility",
    "Musketeer": "Musketeer_hero_Ability",
    "Ice Golem": "IceGolemiteHero_Ability",
    "Wizard": "WizardHeroAbility",
    "Goblins": "GoblinHero_Ability",
    "Mega Minion": "MegaMinion_Teleport_Ability",
    "Barbarian Barrel": "BarbLogHeroAbility",
    "Magic Archer": "EliteArcherHero_Ability",
    "Balloon": "BalloonHero_Ability",
    "Bowler": "BowlerHeroAbility",
    "Dark Prince": "DarkPrinceHero_Ability",
    "Tombstone": "Tombstone_hero_Ability",
    "Berserker": "BerserkerHeroAbility",
    "Valkyrie": "ValkyrieHero_Ability",
    "Electro Wizard": "ElectroWizardHero_Ability",
    "Ice Wizard": "IceWizardHero_ability",
}


def setUpModule():
    install_damage_hook()


def tearDownModule():
    remove_damage_hook()


def champion(card, x, y, foe=("Knight",) * 8, settle=1):
    battle = AbilityBattle(decks=((card,) * 8, foe))
    unit = spawned(battle, 0, card, x, y)
    run(battle, settle)
    set_elixir(battle, 0, 10)
    return battle, unit


def hero(card, x, y):
    """A level-11 hero body on a plain Battle, settled (hero effects run directly)."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8), heroes={card})
    before = {u.id for u in battle.units}
    battle._spawn(0, card, x, y)
    unit = [u for u in battle.units if u.id not in before][0]
    unit.deploy_countdown = 0
    unit.entity.state = S.STANDING
    return battle, unit


def foe(battle, card, x, y):
    before = {u.id for u in battle.units}
    battle._spawn(1, card, x, y)
    unit = [u for u in battle.units if u.id not in before][0]
    unit.deploy_countdown = 0
    unit.entity.state = S.STANDING
    return unit


def tower(battle, side, kind, x):
    return next(u for u in battle.units
                if u.side == side and u.kind == kind and u.entity.x == x)


# ---------------------------------------------------------------------------
# Shared rules
# ---------------------------------------------------------------------------

class CostAndUseRulesTest(unittest.TestCase):
    def test_champion_ability_costs(self):
        # [WIKI] Card Infobox AbilityCost on each champion page.
        real = {"ArcherQueen": 1, "GoldenKnight": 1, "SkeletonKing": 2, "MightyMiner": 1,
                "Monk": 1, "LittlePrince": 3, "BossBandit": 1, "goblinstein_doctor": 2}
        for unit_row, cost in real.items():
            self.assertEqual(abilities.ability_row(CHAMPION_ROWS[unit_row]).mana_cost,
                             cost, unit_row)

    def test_hero_ability_costs(self):
        # [WIKI] Heroes list "Ability Cost" (Tombstone 6 -> 5 on 2026-07-06; Hero Electro
        # Wizard and Hero Ice Wizard infoboxes AbilityCost=2).
        real = {"Knight": 2, "Giant": 2, "Mini P.E.K.K.A": 1, "Musketeer": 3,
                "Ice Golem": 2, "Wizard": 1, "Goblins": 1, "Mega Minion": 2,
                "Barbarian Barrel": 1, "Magic Archer": 2, "Balloon": 2, "Bowler": 2,
                "Dark Prince": 3, "Tombstone": 5, "Berserker": 3, "Valkyrie": 3,
                "Electro Wizard": 2, "Ice Wizard": 2}
        for name, cost in real.items():
            self.assertEqual(abilities.ability_row(HERO_ROWS[name]).mana_cost, cost, name)

    def test_every_ability_is_single_use_except_boss_bandit(self):
        # [AUG] "all abilities, except for Boss Bandit ... will now be single-use";
        # [WIKI] Boss Bandit: "it can only be activated twice", "3 second cooldown".
        for row in list(CHAMPION_ROWS.values()) + list(HERO_ROWS.values()):
            ability = abilities.ability_row(row)
            if row == "BossBandit_ability":
                self.assertEqual((ability.max_charges, ability.cooldown_ms), (2, 3000))
            else:
                self.assertEqual(ability.max_charges, 1, row)

    def test_a_used_champion_is_refused_a_second_use_with_elixir_left(self):
        battle, queen = champion("ArcherQueen", 9000, 10000)
        self.assertTrue(battle.activate_ability(queen.id))
        run(battle, 100)
        set_elixir(battle, 0, 10)
        self.assertFalse(battle.activate_ability(queen.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.NO_CHARGES)

    def test_boss_bandit_uses_twice_three_seconds_apart_then_never(self):
        battle, bandit = champion("BossBandit", 9000, 12000)
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 59)  # 2950 ms
        self.assertFalse(battle.activate_ability(bandit.id))
        run(battle, 1)
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 80)
        self.assertFalse(battle.activate_ability(bandit.id))
        self.assertEqual(battle.sides[0].spent, 2 * E)

    def test_champion_cast_times(self):
        # [WIKI] ability tables: 0.933 s (AQ, SK, MM, BB, Goblinstein), 0.944 s (LP);
        # [OCT] Monk "Ability Cast Time 0.93s -> 0.7s"; Golden Knight has no cast
        # (his speed boost starts at once; [WIKI] 2025-11-03 "Dash Delay 0.05 s").
        real = {"ArcherQueen": 933, "SkeletonKing": 933, "MightyMiner": 933,
                "BossBandit": 933, "goblinstein_doctor": 933, "LittlePrince": 944,
                "Monk": 700, "GoldenKnight": 0}
        for unit_row, cast in real.items():
            self.assertEqual(abilities.ability_row(CHAMPION_ROWS[unit_row]).cast_ms,
                             cast, unit_row)

    def test_the_monk_is_casting_for_fourteen_steps(self):
        battle, monk = champion("Monk", 9000, 12000)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(monk.id))
        self.assertEqual(monk.cast_until_ms - used, 700)


# ---------------------------------------------------------------------------
# Champions
# ---------------------------------------------------------------------------

class GoldenKnightRealTest(unittest.TestCase):
    def test_ten_dashes(self):
        # [WIKI] "He will stop dashing after dashing 10 times"; ability table 10.
        self.assertEqual(ALL_CARDS["GoldenKnight"]["dash_count"], 10)

    def test_the_speed_boost_is_double(self):
        # [WIKI] Dashing Dash table: speed "Very Fast (120)" from Medium (60).
        self.assertEqual(C._buff(C.GK_CHARGE_SPEED), 2.0)

    def test_the_search_radius_is_five_tiles(self):
        # [OCT] "Dash Range 5.5 -> 5 tiles (-9%)"; [ROW] GoldenKnight_Charge_Shape 5000.
        self.assertEqual(C.GK_SHAPE_RADIUS, 5000)

    def test_the_dash_chain_range_is_five_tiles(self):
        # [OCT] 2026-10-06 Dash Range 5.5 -> 5 tiles; [ROW] DashSecondaryRange 5000.
        self.assertEqual(ALL_CARDS["GoldenKnight"]["dash_secondary_range"], 5000)

    def test_a_dash_deals_335_at_level_eleven(self):
        # [WIKI] dash_11 = 335; [ROW] DashDamage 131 (x 2.56 = 335).
        battle, knight = champion("GoldenKnight", 9000, 10000)
        victim = spawned(battle, 1, "Golem", 9000, 13500, wait_ms=FOREVER)
        hp = victim.hp.hit_points
        self.assertTrue(battle.activate_ability(knight.id))
        for _ in range(40):
            battle.step()
            if victim.hp.hit_points != hp:
                break
        self.assertEqual(hp - victim.hp.hit_points, 335)


class ArcherQueenRealTest(unittest.TestCase):
    def test_cloak_numbers(self):
        # [WIKI] Cloaking Cape table: 3.5 sec, "+180%" hit speed, "Slow (45)".
        row = abilities.ability_row("ArcherQueenRapid")
        self.assertEqual(row.buff_time_ms, 3500)
        self.assertEqual(C._buff(280), 2.8)    # +180% attack speed = 2.8x as fast
        self.assertEqual(C._buff(-25), 0.75)   # 60 -> 45

    def test_shot_interval_is_about_430_ms_not_315(self):
        # +180% attack speed: 1200 / 2.8 = 428.6 ms between bolts, on 50 ms steps.
        # (The content plan's 315 ms read 280 as +280%; the wiki says +180%.)
        battle, queen = champion("ArcherQueen", 9000, 10000)
        spawned(battle, 1, "Golem", 9000, 14000, wait_ms=FOREVER)
        run(battle, 60)
        self.assertTrue(battle.activate_ability(queen.id))
        seen, times = set(), []
        for _ in range(80):
            battle.step()
            for projectile in battle.projectiles:
                if projectile.owner is queen and projectile.id not in seen:
                    seen.add(projectile.id)
                    times.append(battle.time_ms)
        gaps = [b - a for a, b in zip(times, times[1:])][:5]
        self.assertTrue(gaps and all(400 <= gap <= 450 for gap in gaps), gaps)

    def test_she_walks_at_45(self):
        battle, queen = champion("ArcherQueen", 3500, 10000)
        self.assertTrue(battle.activate_ability(queen.id))
        run(battle, 23)
        self.assertEqual(queen.status_multiplier(), 0.75)


class SkeletonKingRealTest(unittest.TestCase):
    def summon(self):
        battle, king = champion("SkeletonKing", 9000, 8000)
        self.assertTrue(battle.activate_ability(king.id))
        run(battle, 60)
        return battle, king

    def test_six_skeletons_without_souls_each_a_one_hit_point_clone(self):
        # [WIKI] "With no souls, the Skeleton King will spawn 6 Skeletons"; they
        # "behave identically to cloned Skeletons ... only have 1 hitpoint";
        # skel_dmg_11 = 81.
        battle, king = self.summon()
        self.assertEqual(len(king.sk_summoned), 6)
        for skeleton in king.sk_summoned:
            self.assertTrue(skeleton.is_clone)
            self.assertEqual(skeleton.hp.hit_points, 1)
            self.assertEqual(skeleton.damage, 81)

    def test_count_is_capped_at_sixteen(self):
        # [WIKI] "with a maximum of 10 souls, he can summon 16 Skeletons".
        class King:
            sk_souls = 25
        self.assertEqual(C.skeleton_count(King()), 16)

    def test_a_clone_death_is_no_soul(self):
        # [WIKI] "Cloned troops do not count as souls to him when they are defeated".
        battle, king = champion("SkeletonKing", 9000, 8000)
        victim = spawned(battle, 1, "Knight", 3000, 20000, wait_ms=FOREVER)
        battle._mark_clone(victim)
        battle.step()
        battle.on_death(victim)
        run(battle, 40)
        self.assertEqual(getattr(king, "sk_souls", 0), 0)


class MightyMinerRealTest(unittest.TestCase):
    def test_the_bomb_deals_332_full_damage_to_a_crown_tower(self):
        # [WIKI] escape_11 = 332, no crown-tower column (pages with reduced tower
        # damage list one, e.g. Goblinstein crown_11); [ROW] MightyMinerExplosion has
        # no CrownTowerDamagePercent. Knockback 1.8 tiles is [WIKI] prose.
        battle, miner = champion("MightyMiner", 3500, 23000, settle=0)
        princess = tower(battle, 1, "princess", 3500)
        hp = princess.hp.hit_points
        miner.entity.state = S.STANDING
        miner.deploy_countdown = 0
        self.assertTrue(battle.activate_ability(miner.id))
        x = miner.entity.x
        run(battle, 31)  # trigger 500 + bomb 1000
        self.assertEqual(miner.entity.x, 18000 - x)  # mirrored lane
        self.assertEqual(hp - princess.hp.hit_points, 332)


class MonkRealTest(unittest.TestCase):
    def test_reduction_65_percent_for_four_seconds(self):
        # [WIKI] "reducing all incoming damage he takes by 65%" (2025-07-08, from 80%),
        # table 4 sec.
        self.assertEqual(C.MONK_REDUCTION, 65)
        self.assertEqual(C.MONK_DURATION_MS, 4000)
        battle, monk = champion("Monk", 9000, 12000)
        self.assertTrue(battle.activate_ability(monk.id))
        run(battle, 15)
        hp = monk.hp.hit_points
        C._hit(battle, battle.find_king(1), monk, 1000)
        self.assertEqual(hp - monk.hp.hit_points, 350)


class LittlePrinceRealTest(unittest.TestCase):
    def test_guardienne_and_charge_numbers(self):
        # [AUG] Guardienne damage 217 -> 232, charge damage 256 -> 320 (08-26);
        # [WIKI] guard_hp_11 = 1600, dash range 4 tiles, pushback 2.5 tiles (2025-09-01).
        self.assertEqual(C._stat(C.LP_CLEAVE_DAMAGE, 11), 320)
        self.assertEqual((C.LP_AHEAD, C.LP_PUSH), (4000, 2500))
        battle = AbilityBattle(decks=(("Knight",) * 8, ("Knight",) * 8))
        guard = spawned(battle, 0, C.LP_GUARD, 9000, 10000)
        self.assertEqual((guard.hp.maximum, guard.damage), (1600, 232))


class BossBanditRealTest(unittest.TestCase):
    def test_invisible_one_second_then_six_tiles_back(self):
        # [WIKI] "becomes invisible for 1 second, then teleports 6 tiles behind".
        self.assertEqual((C.BB_INVISIBLE_MS, C.BB_WARP_Y), (1000, -6000))
        battle, bandit = champion("BossBandit", 9000, 12000)
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 4)
        y = bandit.entity.y
        run(battle, 20)
        self.assertEqual(bandit.bb_warp, (y, y - 6000))


class GoblinsteinRealTest(unittest.TestCase):
    def test_link_numbers(self):
        # [AUG] ability DPS 214 -> 188 (94 a pass, 2 a second); [WIKI] crown_11 = 23,
        # hit every 0.5 sec, radius 2 tiles; 2026-09-16 duration 4 s -> 3.5 s.
        self.assertEqual(C._stat(C.GS_DAMAGE, 11) * 1000 // C.GS_INTERVAL_MS, 188)
        self.assertEqual(C._stat(C.GS_CROWN_DAMAGE, 11), 23)
        self.assertEqual((C.GS_DURATION_MS, C.GS_WIDTH), (3500, 2000))


# ---------------------------------------------------------------------------
# Heroes
# ---------------------------------------------------------------------------

class HeroMegaMinionRealTest(unittest.TestCase):
    def test_warp_damage_is_399(self):
        # [AUG] "Warp damage 373 -> 399 (+7%)"; [WIKI] warpdmg_11 = 399.
        # The module reads [ROW] EXT.MegaMinionSpit_DoubleDamage 165 (x 2.56 = 422).
        battle, unit = hero("MegaMinion", 9000, 10000)
        self.assertEqual(H.level_stat(unit, H.DOUBLE_SPIT_DAMAGE), 399)

    def test_his_spit_does_full_damage_to_a_crown_tower(self):
        # Recorded real games (docs/AI.md): 498 a hit at level 16, before
        # and after the ability, never a quarter of it. [AUG]'s "Tower damage reduction
        # 50% -> 75%" had been read as covering every hit. [WIKI] dmg_11 = 312.
        battle, unit = hero("MegaMinion", 3500, 23700)
        princess = tower(battle, 1, "princess", 3500)
        hp = princess.hp.hit_points
        for _ in range(120):
            battle.step()
            if princess.hp.hit_points != hp:
                break
        self.assertEqual(hp - princess.hp.hit_points, 312)


class HeroValkyrieRealTest(unittest.TestCase):
    def test_whirlwind_numbers(self):
        # [WIKI] abdmg_11 = 97 every 0.25 sec, radius 2.5, 15% reduction, 3.5 sec,
        # search 5.5 tiles, crown tower -50% (48).
        battle, valk = hero("Valkyrie", 9000, 10000)
        self.assertEqual(H.level_stat(valk, H.VALK_DAMAGE), 97)
        self.assertEqual(H.level_stat(valk, H.VALK_TOWER_DAMAGE), 48)
        self.assertEqual((H.VALK_INTERVAL_MS, H.VALK_RADIUS, H.VALK_DAMAGE_REDUCTION,
                          H.VALK_MAX_SPIN_MS, H.VALK_SEARCH_RADIUS),
                         (250, 2500, 15, 3500, 5500))

    def test_speed_multiplier_reads_as_the_golden_knight_s(self):
        # The same row column, SpeedMultiplier 200, is the Golden Knight's charge, which
        # [WIKI] shows as Very Fast (120) from Medium (60): 2.0x. ValkyrieHero_Charge
        # (200) and ValkyrieHero_AttackChain (250) are then 2.0x and 2.5x.
        self.assertEqual((H.VALK_CHARGE_SPEED, H.VALK_CHAIN_SPEED), (2.0, 2.5))


class HeroKnightRealTest(unittest.TestCase):
    def test_shield_and_taunt_radius(self):
        # [WIKI] Shild_11 = 512; taunt radius 7.5 -> 6.5 tiles (2026-03-02).
        battle, knight = hero("Knight", 9000, 10000)
        H.triumphant_taunt(battle, knight, 0)
        self.assertEqual(knight.hp.shield, 512)
        self.assertEqual(H.KNIGHT_TAUNT_RADIUS, 6500)


class HeroGiantRealTest(unittest.TestCase):
    def test_landing_damage_and_stun(self):
        # [WIKI] imp_dmg_11 = 135, stun "2 secs".
        battle, giant = hero("Giant", 9000, 10000)
        self.assertEqual(H.level_stat(giant, H.GIANT_LANDING_DAMAGE), 135)
        self.assertEqual(H.GIANT_STUN_MS, 2000)


class HeroMusketeerRealTest(unittest.TestCase):
    def test_turret_numbers(self):
        # [WIKI] tur_hp_11 = 1536, lifetime 10 s, tur_spawn_11 = 204.
        battle, musketeer = hero("Musketeer", 9000, 10000)
        H.trusty_turret(battle, musketeer, 0)
        turret = musketeer.hero_turret
        self.assertEqual(turret.hp.maximum, 1536)
        self.assertEqual(H.level_stat(musketeer, H.KNOCKBACK_DAMAGE), 204)

    def test_the_turret_stands_tiles_in_front_of_her(self):
        # [WIKI] "placing a turret 3 tiles forward of the Musketeer". [ROW]
        # Musketeer_hero_SpawnDummyBuilding RelativeY = 5 is in tiles like every
        # RelativeX/Y (Goblin Drill evo spawns at RelativeX +-1), not game units.
        battle, musketeer = hero("Musketeer", 9000, 10000)
        H.trusty_turret(battle, musketeer, 0)
        self.assertGreaterEqual(musketeer.hero_turret.entity.y - 10000, 1500)


class HeroMiniPekkaRealTest(unittest.TestCase):
    def test_cook_time_and_heal(self):
        # [WIKI] cook time 20 -> 22 s (2026-02-02); heal 30% (2026-01-12, from 40%);
        # "0 bars filled = +1 level".
        self.assertEqual(H.PANCAKE_INTERVAL_MS, 22000)
        self.assertEqual(H.HEAL_PERCENT, 30)
        self.assertEqual(H.LEVEL_UP_BY_STACKS[0], 1)


class HeroCoverageTest(unittest.TestCase):
    def test_every_hero_ability_has_an_effect(self):
        # [WIKI] Heroes lists 18 heroes; hero_abilities.ABILITIES wires 6
        # (Mega Minion, Valkyrie, Knight, Musketeer, Giant, Mini P.E.K.K.A) and
        # hero_abilities_more registers the other 12 with the ability system.
        missing = sorted(name for name, row in HERO_ROWS.items()
                         if row not in H.ABILITIES and not abilities.registered(row))
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
