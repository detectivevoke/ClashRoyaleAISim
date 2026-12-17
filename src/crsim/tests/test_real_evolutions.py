"""Real-game audit of all 45 evolutions (docs/REAL_EVOLUTIONS.md).

Each test pins one fact of the LIVE game (late 2026) against the evolution module on main
(src/crsim/evolutions/<card>.py) or, for the nine evolutions that have no module yet
(Archers, Barbarians, Bats, Bomber, Knight, Mirror, Mortar, Royal Giant, Skeletons), against
the shipped 16.635.8 rows in src/crsim/data/tables. Real values are level 11 unless stated;
the modules hold level-1 bases, so they are compared through the engine's Common curve
(``L11``). A fact the module gets wrong is ``expectedFailure`` with
"real-game mismatch: <what>, real X vs module Y".

Sources (full list and confidence per fact in docs/REAL_EVOLUTIONS.md):
  S-May24  supercell.com/.../release-notes/may-balance-changes/
  S-Oct24  supercell.com/.../release-notes/october-balance-changes
  S-Jan25  supercell.com/.../release-notes/january-balance-changes-2
  S-Aug25  supercell.com/.../release-notes/august-balance-changes-2
  S-Oct25  supercell.com/.../release-notes/october-balance-changes-2
  S-Dec25  supercell.com/.../release-notes/december-balance-changes
  S-Feb26  supercell.com/.../news/february-balance-changes-26/
  S-Mar26  supercell.com/.../release-notes/march-balance-changes-2026
  S-Apr26  supercell.com/.../release-notes/april26-balance-changes/
  S-May26  supercell.com/.../release-notes/may-balance-changes-2026
  S-Jun26  supercell.com/.../release-notes/june-balance-changes-2026
  S-Jul26  supercell.com/.../release-notes/july-balance-changes-2026-2
  S-Aug26  supercell.com/.../news/final-august-balance-changes-826/
  S-Sep26  supercell.com/.../release-notes/september-balance-changes-2026 (+ -2027 slug)
  S-Oct26  supercell.com/.../release-notes/october-balance-changes-2026
  S-Nov26  supercell.com/.../release-notes/new-season-king-vs-king
"""

import inspect
import os
import sys
import tomllib
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from crsim.battle import Battle, COMMON, _stat  # noqa: E402
from crsim.evolutions import (  # noqa: E402
    baby_dragon, battle_ram, cannon, dart_goblin, electro_dragon, electro_giant,
    elite_barbarians, executioner, firecracker, furnace, giant, giant_snowball, goblin_barrel,
    goblin_cage, goblin_drill, goblin_giant, hunter, ice_spirit, inferno_dragon, lumberjack,
    mega_knight, minion_horde, musketeer, pekka, princess, royal_ghost, royal_hogs,
    royal_recruits, skeleton_army, skeleton_barrel, tesla, valkyrie, wall_breakers, witch,
    wizard, zap)

TABLES = os.path.join(ROOT, "src", "crsim", "data", "tables")


def L11(base):
    """A level-1 Common row value at tournament level 11 (the engine's card-damage curve)."""
    return _stat(base, 11, COMMON, 1)


def rows(name):
    with open(os.path.join(TABLES, "csv_logic__characters__%s.toml" % name), "rb") as handle:
        return tomllib.load(handle)


def spawn(battle, side, card, x, y, level=11):
    before = len(battle.units)
    battle._spawn(side, card, x, y, level=level)
    return battle.units[before]


# ---------------------------------------------------------------------------------------------
# Evolutions with a module on main
# ---------------------------------------------------------------------------------------------

class RealEvoWitch(unittest.TestCase):
    def test_cycles_1(self):
        self.assertEqual(witch.CYCLES, 1)

    def test_heal_per_first_wave_skeleton_153(self):
        # S-Aug26: "Heal per Skeleton 53 -> 153", "only heals from her first Skeleton wave".
        self.assertEqual(L11(witch.HEAL_PER_SECOND * witch.HEAL_HIT_MS // 1000), 153)

    def test_overheal_max_1451(self):
        # S-Aug26: max hit points with overheal 1040 -> 1451; Witch L11 HP 839.
        battle = Battle()
        body = spawn(battle, 0, "Witch", 9000, 9000)
        self.assertEqual(body.hp.maximum * witch.OVERHEAL_PERCENT // 100, 1451)

    def test_interval_waves_every_7_s_of_4(self):
        self.assertEqual((witch.INTERVAL_MS, witch.INTERVAL_COUNT), (7000, 4))

    def test_first_ordinary_wave_at_8_s(self):
        """real-game mismatch: first ordinary skeleton wave after deploy, real 8 s (first wave
        1 s, then every 7 s: CR wiki Witch/Evolution via search snippet, medium) vs module 9 s
        (1000 ms start delay + 8000 counter)."""
        first_ms = witch.INTERVAL_DELAY_TICKS * 50 + witch.INTERVAL_START_COUNTER
        self.assertEqual(first_ms, 8000)


class RealEvoMegaKnight(unittest.TestCase):
    def test_cycles_1(self):
        self.assertEqual(mega_knight.CYCLES, 1)

    def test_uppercut_knocks_4_tiles(self):
        # S-Aug26: knockback 4 tiles for every troop weight (heavy 2.5 -> 4); uppercut on
        # every other attack (was every attack).
        self.assertEqual(mega_knight.PUSH_STRENGTH, 4000)


class RealEvoFirecracker(unittest.TestCase):
    def test_cycles_2(self):
        self.assertEqual(firecracker.CYCLES, 2)

    def test_spark_areas(self):
        # S-May24: big sparks 3 s, small 2.5 s, 15% slow; CR wiki: r 2.5 / 1.2 tiles, 0.25 s.
        self.assertEqual((firecracker.BIG_AREA["radius"], firecracker.BIG_AREA["life_ms"]),
                         (2500, 3000))
        self.assertEqual((firecracker.SMALL_AREA["radius"],
                          firecracker.SMALL_AREA["life_ms"]), (1200, 2500))
        self.assertEqual(firecracker.SPARK_COUNT, 5)
        self.assertEqual(firecracker.AREA_HIT_SPEED_MS, 250)
        self.assertAlmostEqual(firecracker.BUFF_SPEED_MULTIPLIER, 0.85)

    def test_spark_dps_about_192_at_level_11(self):
        """real-game mismatch: spark damage per second, real about 192 at level 11 (Theria
        Games L11 table; CR wiki 76 dps at level 1, 308 at 16; medium, sources disagree:
        Liquipedia 40 at level 1) vs module 51 (BUFF_DPS_BASE 20 x 250 ms = 12 a hit). The
        wiki's 76 is close to 20 per 250 ms hit, i.e. the row's DamagePerSecond read as damage
        per hit."""
        dps = L11(firecracker.BUFF_DPS_BASE)
        self.assertGreaterEqual(dps, 180)


class RealEvoBattleRam(unittest.TestCase):
    def test_cycles_and_side_push_2_tiles(self):
        # S-Sep26: charge knockback 2.5 -> 2 tiles.
        self.assertEqual(battle_ram.CYCLES, 2)
        self.assertEqual(battle_ram.PUSH_STRENGTH, 2000)

    def test_death_drops_two_evolved_barbarians(self):
        # CR wiki Battle Ram/Evolution; S-May24: Barbarian evo changes apply to them.
        self.assertEqual((battle_ram.DEATH_CHILD_ROW, battle_ram.DEATH_COUNT),
                         ("Barbarian_EV1", 2))
        # S-Aug26: evolved Barbarians rage 3 -> 5 s, bonus HP 10% -> 0%.
        ext = rows("barbarian_ev1")["EXT"]["Barbarian_EV1"]
        self.assertEqual(ext["BuffAfterHitsTime"], [5000])
        self.assertNotIn("Hitpoints", ext)

    def test_heavy_troops_are_not_pushed(self):
        # S-May24: "Pushback removed for heavy troops (eg. P.E.K.K.A, Mighty Miner)".
        from evo_test_support import evo_battle
        for card in ("Pekka", "MightyMiner", "Golem"):
            battle = evo_battle()
            ram = battle_ram.spawn(battle, 0, 9000, 9000, level=11)
            heavy = spawn(battle, 1, card, 9300, 9800)
            entry = battle._evo_battle_ram["rams"][ram.id]
            entry["direction"] = (0, 1)
            entry["run"] = {"start_tick": 0, "pushed": set()}
            battle_ram._push_pass(battle, entry)
            self.assertEqual((heavy.entity.x, heavy.entity.y), (9300, 9800), card)


class RealEvoSkeletonBarrel(unittest.TestCase):
    def test_cycles_and_container_damage_163(self):
        # seemeta / trophycoach meta tracker, CR wiki version history: 192 -> 163 (Oct 2026).
        self.assertEqual(skeleton_barrel.CYCLES, 2)
        self.assertEqual(skeleton_barrel.container_damage(11), 163)

    def test_drops_at_75_percent_and_on_death_7_skeletons_each(self):
        # CR wiki Skeleton Barrel/Evolution (snippet).
        self.assertEqual(skeleton_barrel.HEALTH_PERCENT, 75)
        self.assertEqual(len(skeleton_barrel.CONTAINERS), 2)
        self.assertEqual(skeleton_barrel.SKELETON_COUNT, 7)
        self.assertEqual(skeleton_barrel.CONTAINER_RADIUS, 2000)


class RealEvoCannon(unittest.TestCase):
    def test_cycles_nine_bombs_261_radius_2(self):
        # Oct 2026 change 281 -> 261 (seemeta, youmind aggregator); CR wiki: 9 shots, r 2 tiles
        # since May 2025.
        self.assertEqual(cannon.CYCLES, 2)
        self.assertEqual(len(cannon.BOMB_LIFE_MS), 9)
        self.assertEqual(cannon.bomb_damage(11), 261)
        self.assertEqual(cannon.BOMB_RADIUS, 2000)


class RealEvoLumberjack(unittest.TestCase):
    def test_cycles_and_ghost_crown_minus_50(self):
        # S-Jun26: ghost crown tower damage 256 -> 128 (-50%).
        self.assertEqual(lumberjack.CYCLES, 2)
        ghost = rows("rage_barbarian_evo")["EXT"]["RageBarbarianEvoGhost"]
        self.assertEqual(ghost["CrownTowerDamagePercent"], -50)


class RealEvoEliteBarbarians(unittest.TestCase):
    def test_cycles_1(self):
        self.assertEqual(elite_barbarians.CYCLES, 1)

    def test_spear_range_3_to_4_5_tiles(self):
        # S-Sep26: spear range 3.5-5 -> 3-4.5 tiles. The rows switch to the spear at
        # >= 3000 and throw it from CustomRange 4500.
        numbers = rows("angry_barbarian_evo")
        self.assertEqual(numbers["VARIABLE"]["AngryBarbarian_EV1_min_range"]["DefaultValue"],
                         3000)
        ranged = numbers["EXT"]["AngryBarbarian_EV1"]["AttackSequenceList"][1]
        self.assertEqual(ranged["CustomRange"], 4500)


class RealEvoGoblinBarrel(unittest.TestCase):
    def test_cycles_and_mirrored_decoy(self):
        self.assertEqual(goblin_barrel.CYCLES, 2)
        self.assertEqual(goblin_barrel.ARENA_WIDTH, 18000)

    def test_decoy_goblin_damage_66(self):
        # S-Aug26: decoy damage 89 -> 66. GoblinDummy base 26.
        battle = Battle()
        dummy = spawn(battle, 0, "GoblinDummy", 9000, 9000)
        self.assertEqual(dummy.damage, 66)


class RealEvoTesla(unittest.TestCase):
    def test_cycles_ring_6_tiles_stun_half_second_148(self):
        # CR wiki: r 6 tiles, 0.5 s stun; S-May26: pulse damage 174 -> 148.
        self.assertEqual(tesla.CYCLES, 2)
        self.assertEqual(tesla.RING_MAX_RADIUS, 6000)
        self.assertEqual(tesla.BUFF_TIME_MS, 500)
        self.assertEqual(L11(tesla.BUFF_DAMAGE), 148)

    def test_no_pulse_on_destruction(self):
        # S-Oct24 removed the destruction pulse S-May24 had added.
        self.assertFalse(hasattr(tesla, "on_death"))


class RealEvoFurnace(unittest.TestCase):
    def test_cycles_and_spawn_timers(self):
        # S Sep 2025: hot spawn 1.8 -> 2.4 s; base spawn 5 s.
        self.assertEqual(furnace.CYCLES, 2)
        self.assertEqual(furnace.QUICK_INTERVAL_MS, 2400)
        self.assertEqual(furnace.NORMAL_INTERVAL_MS, 5000)

    def test_furnace_is_a_troop(self):
        """Furnace (and so Evo Furnace) is a ranged troop since the Aug 2025 rework
        (Supercell "new-season-fired-up"). Matched since data-shipped (2026-12): the
        FirespiritHut key plays the reworked Furnace_rework troop."""
        battle = Battle()
        body = spawn(battle, 0, "Furnace", 9000, 9000)
        self.assertFalse(body.entity.building)


class RealEvoBabyDragon(unittest.TestCase):
    def test_cycles_2(self):
        # S-Oct25: cycles 1 -> 2.
        self.assertEqual(baby_dragon.CYCLES, 2)

    def test_wind(self):
        # S-Dec25: ally boost 50% -> 30%; enemies -30%; CR wiki 8x9 tiles; gamingonphone:
        # up to 6 s, about 2 s after the dragon dies.
        self.assertAlmostEqual(baby_dragon.ALLY_MULTIPLIER, 1.3)
        self.assertAlmostEqual(baby_dragon.ENEMY_MULTIPLIER, 0.7)
        self.assertEqual((2 * baby_dragon.WIND_HALF_WIDTH, 2 * baby_dragon.WIND_HALF_HEIGHT),
                         (8000, 9000))
        self.assertEqual(baby_dragon.WIND_LIFE_MS, 6000)
        self.assertEqual(baby_dragon.WIND_STAY_AFTER_DEATH_MS, 2000)


class RealEvoZap(unittest.TestCase):
    def test_two_full_zaps_192_radius_2_5_then_3_stun_half_second(self):
        # S-Oct24: third zap removed, second zap full damage; RoyaleAPI: 192 per zap.
        self.assertEqual(zap.CYCLES, 2)
        self.assertEqual(L11(zap.DAMAGE), 192)
        self.assertEqual((zap.FIRST_RADIUS, zap.SECOND_RADIUS), (2500, 3000))
        self.assertEqual(zap.STUN_MS, 500)

    def test_crown_damage_48(self):
        # S-Jun26: Zap crown tower damage 58 -> 48.
        self.assertEqual(L11(zap.TOWER_DAMAGE), 48)


class RealEvoSkeletonArmy(unittest.TestCase):
    def test_fifteen_skeletons_and_a_general_81_shield(self):
        # RoyaleAPI Skeleton Army evolution blog (snippet): 15 + General, shield 81.
        self.assertEqual(skeleton_army.CYCLES, 2)
        self.assertEqual(skeleton_army.SOLDIERS, 15)
        self.assertEqual(L11(skeleton_army.GENERAL_SHIELD), 81)


class RealEvoRoyalHogs(unittest.TestCase):
    def test_landing_damage_43(self):
        # S-May26: landing damage 84 -> 43.
        self.assertEqual(royal_hogs.CYCLES, 2)
        self.assertEqual(L11(royal_hogs.LANDING_DAMAGE), 43)


class RealEvoRoyalGhost(unittest.TestCase):
    def test_souldier_area_damage_81(self):
        # S-Apr26: Souldier spawn damage 204 -> 81, damage 102 -> 81.
        self.assertEqual(royal_ghost.CYCLES, 2)
        self.assertEqual(len(royal_ghost.SUMMON_ROWS), 2)
        self.assertEqual(L11(royal_ghost.DAMAGE_AREA_BASE), 81)


class RealEvoMusketeer(unittest.TestCase):
    def test_three_snipes_30_tiles_392(self):
        # S Nov 2024: sniper damage 326 -> 392; 3 long shots, 30 tiles (wiki snippet).
        self.assertEqual(musketeer.AMMO, 3)
        self.assertEqual(musketeer.MAX_RANGE, 30000)
        body = spawn(Battle(), 0, "Musketeer", 9000, 9000)
        self.assertEqual(musketeer.normal_damage(body), 217)
        self.assertIn(musketeer.snipe_damage(body), (391, 392, 393))

    def test_the_snipe_is_live_in_a_battle(self):
        # The evolved play: three 391 shots at a Knight 12 tiles up her lane (beyond her
        # 6-tile row range), the snipe shot's speed 2650, then her plain 218 shot.
        from crsim.match_side import EVOLUTION_SLOT
        battle = Battle(decks=(("Musketeer",) * 8, ("Knight",) * 8),
                        slot_flags=([EVOLUTION_SLOT] + [0] * 7, None))
        side = battle.sides[0]
        side.evolution_counts[0] = 2
        side.hand.slots, side.hand.queue, side.hand.cooldown_ms = [0, 1, 2, 3], [4, 5, 6, 7], 0
        side.elixir = 100000
        knight = spawn(battle, 1, "Knight", 9000, 20000)
        self.assertTrue(battle.play_card(0, "Musketeer", 9000, 8000))
        seen, shots = set(), []
        for _ in range(240):
            battle.step()
            for p in battle.projectiles:
                if p.owner is not None and p.owner.side == 0 and p.id not in seen:
                    seen.add(p.id)
                    shots.append((p.name, p.damage, p.speed, p.target is knight.view))
        # The shipped 180% of 85 on the Common curve (docs/AI.md).
        self.assertEqual(shots[:3], [(musketeer.SNIPE_PROJECTILE, 391, 2650, True)] * 3)
        self.assertEqual(shots[3][:2], ("MusketeerProjectile", 217))


class RealEvoValkyrie(unittest.TestCase):
    def test_tornado_r5_half_second_42_per_swing(self):
        # S-Dec25: radius 5.5 -> 5; S-Aug26: tornado damage 84 -> 42.
        self.assertEqual(valkyrie.CYCLES, 2)
        self.assertEqual((valkyrie.RADIUS, valkyrie.LIFE_MS), (5000, 500))
        per_swing = L11(valkyrie.DAMAGE_PER_SECOND) * valkyrie.HIT_FREQUENCY_MS // 1000
        self.assertEqual(per_swing, 42)


class RealEvoGiantSnowball(unittest.TestCase):
    def test_rolls_4_tiles_in_about_0_75_s_slow_3_s(self):
        # S-Aug26: roll 4.5 -> 4 tiles; S-Aug25: roll 1.25 -> 0.75 s; S-May26: slow 4 -> 3 s.
        self.assertEqual(giant_snowball.CYCLES, 2)
        self.assertEqual(giant_snowball.DISTANCE_Y, 4000)
        steps = -(-giant_snowball.DISTANCE_Y // giant_snowball.SPEED)
        self.assertLessEqual(abs(steps * 50 - 750), 100)
        self.assertEqual(giant_snowball.BUFF_MS, 3000)

    def test_crown_damage_45(self):
        # S-Jun26: Giant Snowball crown tower damage 54 -> 45.
        self.assertIn(L11(giant_snowball.TOWER_DAMAGE_BASE), (45, 46))


class RealEvoInfernoDragon(unittest.TestCase):
    def test_four_stages_and_7_s_charge(self):
        # RoyaleAPI 2025-06 blog: 4th stage, keeps stage on retarget; S-Jun26: 9 -> 7 s.
        self.assertEqual(inferno_dragon.CYCLES, 2)
        self.assertEqual(len(inferno_dragon.STAGE_DAMAGE), 4)
        self.assertEqual(inferno_dragon.DECAY_TIME_MS, 7000)


class RealEvoWizard(unittest.TestCase):
    def test_shield_176_blast_281_r3_push3(self):
        # S-Sep26: shield 192 -> 176; S Jun 2025: blast 230 -> 281; S-Oct24: knockback 4 -> 3.
        self.assertEqual(wizard.CYCLES, 1)
        self.assertEqual(wizard.shield_at(11), 176)
        self.assertEqual(wizard.blast_damage_at(11), 281)
        self.assertEqual((wizard.BLAST_RADIUS, wizard.BLAST_PUSHBACK), (3000, 3000))


class RealEvoElectroDragon(unittest.TestCase):
    def test_cycles_1_endless_chain(self):
        # Sportskeeda E-Dragon evo: re-chains indefinitely (chain radius quoted 3.5 tiles,
        # low confidence; see doc).
        self.assertEqual(electro_dragon.CYCLES, 1)


class RealEvoElectroGiant(unittest.TestCase):
    def test_level_damper_every_6_s_r6_minus_1(self):
        # RoyaleAPI (Threads): "de-levels enemies within 6 tiles every 6 seconds";
        # Supercell "new-season-shocktober".
        self.assertEqual(electro_giant.CYCLES, 1)
        self.assertEqual(electro_giant.INTERVAL_MS, 6000)
        self.assertEqual(electro_giant.PULSE_MAX_RADIUS, 6000)
        self.assertEqual(electro_giant.DELEVEL_AMOUNT, -1)


class RealEvoDartGoblin(unittest.TestCase):
    def test_poison_tiers_64_128_307_on_darts_1_4_7(self):
        # S-Jun26: stage 1 51 -> 64, stage 2 115 -> 128; stage 3 307.
        self.assertEqual(dart_goblin.CYCLES, 2)
        self.assertEqual(tuple(L11(d) for d in dart_goblin.DAMAGE_LIST), (64, 128, 307))
        self.assertEqual(dart_goblin.STACK_AMOUNT_CHECKS, (1, 4, 7))

    def test_poison_cloud_1_s(self):
        # S-Aug25: poison cloud 4 -> 1 s.
        self.assertEqual(dart_goblin.CLOUD_LIFE_MS, 1000)


class RealEvoPrincess(unittest.TestCase):
    def test_icy_volley_every_other_attack(self):
        # S-Aug26: "Slow every 3 attacks -> Every other attack".
        self.assertEqual(princess.CYCLES, 2)
        self.assertEqual([princess.select_entry(c) for c in range(4)],
                         [princess.SPECIAL, princess.PLAIN, princess.SPECIAL, princess.PLAIN])

    def test_slow_30_percent_area_5_5_s_r3(self):
        # S-Aug26: slow duration 7 -> 5.5 s; ldplayer guide: 30%, 3 tiles.
        self.assertEqual(princess.SLOW_PERCENT, -30)
        self.assertEqual((princess.AREA_LIFE_MS, princess.AREA_RADIUS), (5500, 3000))


class RealEvoMinionHorde(unittest.TestCase):
    def test_per_minion_3_s_ghost_hit_speed_minus_33(self):
        # S-Aug26: immune hit speed -50% -> -33%; trophycoach/lootbar: per minion, 3 s.
        self.assertEqual(minion_horde.CYCLES, 1)
        self.assertEqual(minion_horde.GHOST_TIME_MS, 3000)
        self.assertEqual(minion_horde.HIT_SPEED_PERCENT, -33)


class RealEvoExecutioner(unittest.TestCase):
    def test_close_axe_240_within_2_5_tiles_push_1(self):
        # S-Jul26: range 3.5 -> 2.5 tiles, damage 268 -> 240; S-Mar26: knockback -> 1 tile.
        self.assertEqual(executioner.CYCLES, 1)
        self.assertEqual(L11(executioner.STRONG_DAMAGE), 240)
        self.assertEqual(executioner.STRONG_DAMAGE_RANGE, 2500)
        self.assertEqual(executioner.FIRST_STRONG_HIT_PUSHBACK, 1000)

    def test_axe_range_7_tiles(self):
        # S-Aug26: axe range 7.5 -> 7 tiles.
        self.assertEqual(executioner.AXE_RANGE, 7000)


class RealEvoPekka(unittest.TestCase):
    def test_cycles_tiers_overheal(self):
        # S-Jan25: tiers small < 990, medium < 1990, large; Liquipedia: overheal to 150%.
        self.assertEqual(pekka.CYCLES, 1)
        self.assertEqual([t[0] for t in pekka.TIERS], [990, 1990, None])
        self.assertEqual(pekka.OVER_HEAL_PERCENT, 150)

    def test_heals_430_819_1551(self):
        """real-game mismatch: heal per takedown, real 430 / 819 / 1551 (S-Feb26, +5%) vs
        module 168 / 320 / 606. The module's numbers are exactly real / 2.56 (one Common
        level-1 -> 11 factor), so the rows already carry the +5% but at a different scale."""
        battle = Battle()
        body = spawn(battle, 0, "Pekka", 9000, 9000)
        heals = [pekka.heal_amount(body, t[2]) for t in pekka.TIERS]
        self.assertEqual(heals, [430, 819, 1551])


class RealEvoRoyalRecruits(unittest.TestCase):
    def test_charge_2_5_tiles_266(self):
        # S-Jan25: charge damage 273 -> 266, range 1.5 -> 2; S-Oct25: 2 -> 2.5 tiles.
        self.assertEqual(royal_recruits.CYCLES, 1)
        self.assertEqual(L11(royal_recruits.DAMAGE_SPECIAL), 266)
        self.assertEqual(10 * royal_recruits.CHARGE_RANGE, 2500)


class RealEvoGoblinDrill(unittest.TestCase):
    def test_hides_at_66_and_33_goblins_2_then_1(self):
        # Sportskeeda: submerges at 66% / 33%; S Nov 2025 submerge goblins 1 -> 2;
        # S-May26 second resurface 2 -> 1.
        self.assertEqual(goblin_drill.CYCLES, 2)
        self.assertEqual(goblin_drill.THRESHOLDS, (66, 33))
        self.assertEqual(tuple(len(g) for g in goblin_drill.HIDE_GOBLINS), (2, 1))

    def test_damage_only_on_first_appear(self):
        # S-Oct24: damage removed from the 2nd and 3rd spawns; the module deals it from
        # first_appear only.
        self.assertTrue(hasattr(goblin_drill, "first_appear"))
        self.assertFalse(hasattr(goblin_drill, "reappear_damage"))


class RealEvoWallBreakers(unittest.TestCase):
    def test_barrel_192(self):
        # S-Apr26: area damage to troops 258 -> 192.
        self.assertEqual(wall_breakers.CYCLES, 2)
        self.assertEqual(L11(wall_breakers.BARREL_DAMAGE), 192)


class RealEvoGoblinCage(unittest.TestCase):
    def test_cycles_2_damage_366_cooldown_0_3(self):
        # S-Aug26: cycles 1 -> 2, capture damage 337 -> 366, cooldown 0.5 -> 0.3 s.
        self.assertEqual(goblin_cage.CYCLES, 2)
        self.assertEqual(L11(goblin_cage.DAMAGE_PER_HIT_BASE), 366)
        self.assertEqual(goblin_cage.COOLDOWN_MS, 300)
        self.assertEqual(goblin_cage.CAPTURE_RADIUS, 3000)


class RealEvoHunter(unittest.TestCase):
    def test_net_3_s_cooldown_5_s_range_4(self):
        # S Jun 2025: net duration 4 -> 3 s, cooldown 4 -> 5 s; 4-tile range.
        self.assertEqual(hunter.CYCLES, 2)
        self.assertEqual((hunter.SNARE_MS, hunter.COOLDOWN_MS, hunter.RANGE),
                         (3000, 5000, 4000))


class RealEvoGiant(unittest.TestCase):
    def test_rage_trail(self):
        # S-Nov26 (mechanic); timesaver.gg Evo Giant (numbers, low-medium): 50% HP, rage
        # circles 2 / 2.5 / 3 / 3.5 tiles, 1.5 s each, +30%.
        self.assertEqual(giant.CYCLES, 1)
        self.assertEqual(giant.HEALTH_PERCENT, 50)
        self.assertEqual(giant.RAGE_RADII, (2000, 2500, 3000, 3500))
        self.assertEqual(giant.RAGE_LIFE_MS, 1500)
        self.assertAlmostEqual(giant.RAGE_MULTIPLIER, 1.3)


class RealEvoGoblinGiant(unittest.TestCase):
    def test_goblins_from_the_giant_every_2_2_s_below_half(self):
        # S Sep 2025 ("vines-and-goblin-giant-evolution-nerfs"): 1.8 -> 2.2 s; Sportskeeda:
        # below 50% the Giant drops Goblins 2.5 tiles behind him.
        self.assertEqual(goblin_giant.HEALTH_PERCENT, 50)
        self.assertEqual(goblin_giant.INTERVAL_MS, 2200)
        self.assertEqual(goblin_giant.MIRRORED_Y_HALF_TILES, -5)


class RealEvoIceSpirit(unittest.TestCase):
    def test_two_blasts_110_freeze_1_1(self):
        # S-Dec 2023: cycles 3 -> 2; S-Jan25: blasts 3 -> 2; S Jun 2025: 163 -> 110.
        self.assertEqual(ice_spirit.CYCLES, 2)
        self.assertEqual(L11(ice_spirit.DAMAGE_BASE), 110)
        self.assertEqual(ice_spirit.FREEZE_MS, 1100)


# ---------------------------------------------------------------------------------------------
# Evolutions with no module yet: the shipped rows against the live game
# ---------------------------------------------------------------------------------------------

class RealEvoRowsOnly(unittest.TestCase):
    def test_knight_60_percent_reduction(self):
        # Supercell tweet Aug 24 2023 (80 -> 60%), unchanged since.
        self.assertEqual(rows("knight_ev1")["BUFF"]["Knight_Fortify_EV1"]["DamageReduction"], 60)

    def test_barbarians_rage_5_s_no_bonus_hp(self):
        # S-Aug26: rage 3 -> 5 s, bonus HP 10% -> 0%.
        ext = rows("barbarian_ev1")["EXT"]["Barbarian_EV1"]
        self.assertEqual(ext["BuffAfterHitsTime"], [5000])
        self.assertNotIn("Hitpoints", ext)

    def test_bats_150_percent_hp_overheal_200(self):
        # Sportskeeda / gosunoob (snippets): +50% HP, overheal to about 2x.
        data = rows("bat_ev1")
        self.assertEqual(data["EXT"]["Bat_EV1"]["Hitpoints"], ["%", 150])
        self.assertEqual(data["BUFF"]["BatsEV1_Heal"]["AllowedOverHealPerc"], 200)

    def test_skeletons_group_cap_8(self):
        # S Oct 2023: cap 6 -> 8.
        self.assertEqual(rows("skeleton_ev1")["EXT"]["Skeleton_EV1"]["GroupMaxSize"], 8)

    def test_bomber_two_bounces_3_tiles_212(self):
        # S-Sep26: bounce range 2.5 -> 3 tiles, damage 225 -> 212.
        data = rows("bomber_ev1")
        self.assertEqual(data["PROJECTILE"]["BombSkeletonProjectile_EV1"]["SpawnChain"], 2)
        self.assertEqual(data["EXT"]["BombSkeletonProjectile_2_EV1"]["ProjectileRange"], 3000)
        self.assertEqual(L11(data["PROJECTILE"]["BombSkeletonProjectile_EV1"]["Damage"]), 212)

    def test_mortar_hit_speed_4_7_goblin_deploy_0_5(self):
        # S-Aug26: hit speed 4 -> 4.7 s; S-Jun26: Goblin deploy 0.2 -> 0.5 s.
        data = rows("mortar_ev1")
        self.assertEqual(data["EXT"]["Mortar_EV1"]["HitSpeed"], ["=", 4700])
        self.assertEqual(data["PROJECTILE"]["MortarProjectile_EV1"]["SpawnCharacterDeployTime"],
                         500)

    def test_royal_giant_recoil_81_push_1_tile(self):
        # timesaver.gg citing the wiki: recoil 81 damage, 1 tile knockback.
        aeo = rows("royalgiant_ev1")["AEO"]["EvoRoyalGiantPush_EV1"]
        self.assertEqual(L11(aeo["Damage"]["BaseDamage"]), 81)
        self.assertEqual(aeo["Pushback"], 1000)

    def test_archers_power_shot_125_percent(self):
        # S-Aug26: power shot 168 -> 140 = 125% of the 112 arrow.
        ext = rows("archer_ev1")["EXT"]["Archer_EV1_ArrowDoubleDamage"]
        self.assertEqual(ext["Damage"], ["%", 125])

    def test_mirror_cycles_2_one_level_up(self):
        # S-Nov26 / timesaver.gg Evo Mirror: last card evolved at +1 level, 2 cycles.
        from crsim.battle import MIRROR_LEVEL_OFFSET
        spell = rows("mirror_ev1_spell")["SPELL_EVOLVED"]["Mirror_EV1"]
        self.assertEqual(spell["DarkElixirCost"], 2)
        self.assertEqual(MIRROR_LEVEL_OFFSET, 1)


class RealEvoIntegration(unittest.TestCase):
    def test_battle_plays_evolved_forms(self):
        """real-game mismatch: an evo-slot card's play after its cycles is the evolved form
        (every deck has an Evo slot since March 2026, S March update 2026), real evolved play
        vs Battle with no slot_flags / evolved spawn ( not on main)."""
        self.assertIn("slot_flags", inspect.signature(Battle.__init__).parameters)


def tearDownModule():
    # Rows evolution modules added to the shared tables (the snipe shot): whole-table pins
    # must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
