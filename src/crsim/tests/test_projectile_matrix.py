# Audit: every projectile row, the card that fires it, and one end-to-end flight
# per projectile class. Measurements only; every assertion is the current tree's
# behaviour (Battle default card level 11, 50 ms ticks, 1,000 arena units per
# tile, default seed).
#
# Re-pinned 2026-12 (real game > crforge): the generator now builds the EXT
# projectile rows (34 more, 167 in all) and the curated FireballSpell /
# LogProjectileRolling / SnowballSpell / IceSpiritsProjectile rows read the
# shipped tables (FireballSpell 688, LogProjectileRolling 268 / -87); the
# Musketeer's load is 300 ms, so its shot leaves at tick 34. The header table
# below is the 2026-11 measurement; the module constants are current.
#
# 1. DATA AUTHORITY. ALL_PROJECTILES held 133 rows (167 since 2026-12). The generator gives
#    crforge's battle tables (src/crsim/data/tables/*.toml) authority over the
#    client JSON for projectile rows. ROW_TABLE pins, for every row, the TOML
#    base damage, the client damage_per_level curve length and the rarity that
#    length implies, the declared TOML rarity, speed, radius,
#    crown_tower_damage_percent, buff_time, homing and the aoe_to_air /
#    aoe_to_ground mask. The declared TOML rarity wins over the client curve:
#    42 rows carry a Legendary/Rare/Epic/Champion curve but declare Common in
#    the TOML. LavaHoundProjectile is the reference case: the client curve is
#    Legendary, the battle row is Common / base 28. PROJECTILE_FIRERS pins the
#    card or spell whose `projectile` field names the row (an "alias:" entry is
#    a playable curated card -- FireballSpell / LogProjectileRolling -- that is
#    its own row). A row with no inbound reference cannot be fired.
#
# 2. End to end. A frozen dummy (wait_ms) is placed at a known distance; a real
#    troop attacks it or a spell is played at it, and the first tick a
#    projectile is visible and the tick it leaves the list are recorded.
#    `launch` is the tick after the spawning step; `impact` is the tick the
#    projectile is removed (for The Log, first-damage and disposal are both
#    recorded). Measured on this tree:
#
#      class       card           projectile              dist   speed  launch impact travel damage
#      ----------  -------------  ----------------------  -----  -----  ------ ------ ------ ------
#      single      Musketeer      MusketeerProjectile     4000   1000   36     39     3      218 Knight
#      area        Bomber         BombSkeletonProjectile  3000   400    24     30     6      212 Knight
#      homing      Archer         ArcherArrow             4000   600    30     36     6      112 Knight
#      splash-air  BabyDragon     BabyDragonProjectile    3000   500    26     31     5      168 Knight+air
#      rolling     LogProjectileRolling LogProjectileRolling 10100 200   1      1/51   -      290 ground only
#      spell       FireballSpell  FireballSpell           23162  600    1      39     38     159 = 23% of 689
#
#    (Troop projectiles leave the owner 300 units along the shot vector and the
#    spawn tick also runs one flight step, so the first visible gap is
#    `distance - 300 - speed`; travel is ceil((distance - 300)/speed)-1 ticks.
#    Spells start at the caster King and travel ceil(distance/speed)-1 ticks.)
#    A single-target row's aoe mask does not gate it: MusketeerProjectile has
#    aoe_to_air=False yet hits a frozen LavaHound for 218. The area rows do gate
#    by the mask: Bomber's bomb hits a ground Knight for 212 and misses a flying
#    LavaHound at the same spot; BabyDragon's splash hits both for 168; the Log
#    hits the Knight for 290 and misses the LavaHound; Fireball hits both for 689.
#
# 3. Damage scaling. A troop projectile takes the launcher's level index and the
#    projectile row's declared TOML rarity: LavaHoundProjectile (28, Common) is
#    71 at level 11 and 114 at level 16. A spell projectile takes the card's
#    level and rarity; a King-fired spell does not read the King's level.
#    Pinned at card level 11/16 x King level 11/16:
#
#      row                    card 11 k11  card 11 k16  card 16 k11  card 16 k16
#      ---------------------  -----------  -----------  -----------  -----------
#      FireballSpell          689          689          1101         1101
#      LogProjectileRolling   290          290          463          463
#
# 4. Lifetime. (a) A single-target shot whose target dies mid-flight expires on
#    its normal impact tick and damages nobody else. (b) A non-homing area shot
#    whose target is displaced 3,000 units explodes on the old aim point and
#    deals 0; the homing Archer arrow tracks the same displacement and still
#    deals 112. (c) The Log stops exactly at its 10,100-unit range and a victim
#    beyond that point takes 0.
#
# 5. Dead data (58 rows no card row references; the Chef pancake joined at 57 -> 58):
#      AirBowProjectile, ArrowsSpellDeco, AxeMan_EV1_Projectile_Normal,
#      BabyGoblin_Projectile, BalloonHero_Skeletrooper_Projectile,
#      BalloonProjectile, BarbLogHeroProjectile,
#      BarbLogHeroProjectileReRolling, BarbLogHeroProjectileRolling,
#      BarbLogProjectile, BatProjectile, BombSkeletonProjectile_EV1,
#      BowlerHeroProjectile, BowlerHero_SiegeProjectile,
#      BowlerHero_SiegeProjectile_CloseRange, CaptureTowerProjectile,
#      ClanWarsSpawnFlareProjectile, DarkPrinceHero_Mount_Spawn_Damage,
#      EliteArcherHero_Ability_Power_Shot_Projectile_Middle,
#      EliteArcherHero_Ability_Triple_Shot_Projectile,
#      FireWallMovingProjectile, FireWallProjectile, FireballSpellRocketMan,
#      FirecrackerExplosion, FirecrackerExplosion_EV1,
#      FirecrackerProjectile_EV1, FishermanProjectile, GiantBuffProjectile,
#      GoblinDemolisherDeathProjectile, GoblinMachineRocketProjectile,
#      GoblinProjectile, GunnerProjectile, Hunter_EV1_bear_trap_projectile,
#      IceSpiritsProjectile_EV1, LighningSpell, LogProjectile,
#      MegaCannonProjectile, MegaMinionSpit_DoubleDamage, MonkPushback,
#      MortarMultiProjectile, MortarProjectile_EV1,
#      MusketeerTurret_KnockBack, MysteryBuff_AxeManProjectile,
#      MysteryBuff_BombSkeletonProjectile, MysteryBuff_BombTowerProjectile,
#      MysteryBuff_SkeletonDragonProjectile, MysteryBuff_WitchProjectile,
#      PhoenixFireball, PrincessProjectile, RoyalGiantProjectile_EV1,
#      SneakyArcherArrow, SuperWitchProjectile, ThrowBombProjectile,
#      ThrowBombProjectile2, WallbreakerBarrelExplosion_EV1,
#      ZapSpiritProjectile, electro_dragon_ev1_lightning_1.
#    Cards whose named projectile row is absent from BOTH projectile tables (3;
#    Chef and ChefTower were here until the generator emitted their spatula row):
#      GoblinQueenSecondaryTower, MinionGiant,
#      ThreeMusketeer_Rework.
#    No SPELLS row names a missing projectile.
#
# FINDINGS (measured, not fixed)
#   1. CORRECTED: a live princess tower is Unit(card="PrincessTower"), and it
#      fires CARDS["PrincessTower"]["projectile"] = TowerPrincessProjectile
#      (109 at level 11). A frozen Knight at (3500, 22500), in range of the
#      enemy left princess, loses exactly 109 per hit. CARDS["Princess"] /
#      PrincessProjectileDeco is a tower-loadout/visual entry that no live
#      tower uses, so it is not an attack path. Both PrincessProjectile and
#      PrincessProjectileDeco are dead data.
#   2. RESOLVED row source: the port now reads projectile rows from crforge's
#      battle tables, which is what the recordings were made with.
#      LavaHoundProjectile is 28 / Common, so level 16 is 114, exactly the
#      recorded per-hit drop on the enemy left Princess Tower (real_ladder
#      ticks 943 and 973). The old client-catalogue row (Legendary / 45) gave
#      54 at level 11 and 86 at level 16; it is no longer pinned.
#   3. IceSpiritsProjectile: ALL_PROJECTILES declares buff_time 1200 but the
#      curated card_data.PROJECTILES row declares 1100 and wins at runtime, so
#      the live stun is 1100. LogProjectileRolling similarly takes its
#      radius/radius_y/range from the curated table.
#   4. Many hero/mystery rows are unreachable duplicates (e.g. the four
#      BarbLog* rows, the six MysteryBuff_* rows, the EliteArcherHero ability
#      rows) -- dead data.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, _rarity, _stat
from crsim.card_data import PROJECTILES as CURATED_PROJECTILES
from crsim.card_data_all import CARDS, PROJECTILES as ALL_PROJECTILES, SPELLS
from crsim.combat import crown_tower_damage
from crsim.scaling import CHAMPION, COMMON, EPIC, LEGENDARY, RARE
import crsim.card_data_all as _card_data_all
import runpy

# The catalogue tests read the generated tables as shipped. Evolution modules register
# extra rows into the live dicts while a battle runs (elite_barbarians' spear,
# goblin_barrel's decoy), so in a full-suite run the live ALL_PROJECTILES/CARDS can hold
# rows the generator never wrote. A fresh load of card_data_all.py is immune to that.
_GENERATED = runpy.run_path(_card_data_all.__file__)
GEN_PROJECTILES, GEN_CARDS, GEN_SPELLS = (_GENERATED['PROJECTILES'], _GENERATED['CARDS'],
                                          _GENERATED['SPELLS'])

LEVEL = 11
FREEZE_MS = 200000           # a dummy that neither walks nor attacks for 200 s
GROUND = (9000, 16000)       # a mid-arena point outside both Kings' range
PRINCESS = (3500, 25500)     # enemy side-1 left Princess Tower
SPAWN_OFFSET = 300           # launch_projectile starts this far along the shot

CURVE_RARITIES = {19: "Common", 17: "Rare", 14: "Epic", 11: "Legendary", 9: "Champion"}

# row: (damage, damage_per_level length, curve-implied rarity, declared rarity,
#       speed, radius, crown_tower_damage_percent, buff_time,
#       homing, aoe_to_air, aoe_to_ground)
ROW_TABLE = {
    'AirBowProjectile': (68, 11, 'Legendary', 'Legendary', 1400, 0, 0, 0, True, False, False),
    'ArcherArrow': (44, 19, 'Common', 'Common', 600, 0, 0, 0, True, False, False),
    'ArcherQueenArrow': (91, 9, 'Champion', 'Common', 800, 0, 0, 0, True, False, False),
    'ArcherQueenArrow_Chess': (88, 19, 'Common', 'Common', 800, 0, 0, 0, True, False, False),
    'ArrowsSpell': (48, 19, 'Common', 'Common', 1100, 1400, -80, 0, True, True, True),
    'ArrowsSpellDeco': (0, 0, None, 'Common', 1100, 0, 0, 0, True, True, True),
    'AxeManProjectile': (70, 14, 'Epic', 'Common', 550, 1000, 0, 0, False, True, True),
    'AxeMan_EV1_Projectile_Normal': (0, 0, None, 'Common', 550, 1000, 0, 0, False, True, True),
    'BabyDragonProjectile': (66, 14, 'Epic', 'Common', 500, 1500, 0, 0, True, True, True),
    'BabyGoblin_Projectile': (0, 0, None, 'Common', 400, 0, 0, 0, False, False, True),
    'BalloonHero_Skeletrooper_Projectile': (0, 0, None, 'Common', 1, 0, 0, 0, True, False, True),
    'BalloonProjectile': (0, 0, None, 'Epic', 1000, 0, 0, 0, False, False, False),
    'BarbLogHeroProjectile': (0, 0, None, 'Common', 360, 1300, 0, 0, False, False, True),
    'BarbLogHeroProjectileReRolling': (84, 14, 'Epic', 'Common', 200, 0, 0, 0, False, False, True),
    'BarbLogHeroProjectileRolling': (84, 14, 'Epic', 'Common', 200, 0, 0, 0, False, False, True),
    'BarbLogProjectile': (0, 0, None, 'Common', 360, 1300, 0, 0, False, False, True),
    'BarbLogProjectileRolling': (84, 14, 'Epic', 'Common', 200, 0, 0, 0, False, False, True),
    'BarbarianLauncherProjectile': (1, 19, 'Common', 'Common', 300, 2000, 0, 0, False, False, True),
    'BatProjectile': (32, 19, 'Common', 'Common', 2000, 0, 0, 0, True, False, False),
    'BlowdartGoblinProjectile': (56, 17, 'Rare', 'Common', 800, 0, 0, 0, True, False, False),
    'BlowdartGoblinProjectileParty': (59, 11, 'Legendary', 'Common', 800, 0, 0, 0, True, False, False),
    'BombSkeletonProjectile': (83, 19, 'Common', 'Common', 400, 1500, 0, 0, False, False, True),
    'BombSkeletonProjectile_EV1': (83, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'BombTowerProjectile': (87, 17, 'Rare', 'Common', 500, 1500, 0, 0, False, False, True),
    'BombTowerProjectile_Chess': (222, 9, 'Champion', 'Champion', 500, 1500, 0, 0, False, False, True),
    'BowlerHeroProjectile': (113, 14, 'Epic', 'Common', 170, 1800, 0, 0, False, False, True),
    'BowlerHero_SiegeProjectile': (150, 19, 'Common', 'Common', 400, 2000, 0, 0, False, False, True),
    'BowlerHero_SiegeProjectile_CloseRange': (150, 19, 'Common', 'Common', 400, 2000, 0, 0, False, False, True),
    'BowlerProjectile': (113, 14, 'Epic', 'Common', 170, 1800, 0, 0, False, False, True),
    'CWTXbowProjectile': (12, 19, 'Common', 'Common', 1400, 0, 0, 0, True, False, False),
    'CannoneerProjectile': (125, 0, None, 'Common', 1000, 0, 0, 0, True, False, True),
    'CaptureTowerProjectile': (50, 19, 'Common', 'Common', 600, 0, 0, 0, True, False, False),
    # chef_tower.toml EXT rows, generated since the tower-troop merge (2026-12-01).
    'ChefTower_pancake_projectile': (0, 0, None, 'Common', 600, 0, 0, 99999, True, False, False),
    'ChefTower_spatula_projectile': (50, 0, None, 'Common', 600, 0, 0, 0, True, False, False),
    'ClanWarsSpawnFlareProjectile': (0, 0, None, 'Epic', 400, 0, 0, 0, False, False, False),
    'DarkPrinceHero_Mount_Spawn_Damage': (120, 0, None, 'Common', 9999, 3000, -100, 0, False, False, True),
    'DartBarrellProjectile': (70, 17, 'Rare', 'Common', 800, 0, 0, 0, True, False, False),
    'ElectroDragonProjectile': (75, 14, 'Epic', 'Common', 2000, 0, 0, 500, True, False, False),
    'ElectroSpiritProjectile': (39, 19, 'Common', 'Common', 1000, 0, 0, 500, True, False, False),
    'EliteArcherArrow': (53, 11, 'Legendary', 'Common', 1000, 250, 0, 0, False, True, True),
    'EliteArcherArrow_Chess': (134, 9, 'Champion', 'Champion', 1000, 250, 0, 0, False, True, True),
    'EliteArcherHero_Ability_Power_Shot_Projectile_Middle': (18, 11, 'Legendary', 'Common', 1100, 1000, 0, 0, False, True, True),
    'EliteArcherHero_Ability_Triple_Shot_Projectile': (18, 11, 'Legendary', 'Common', 1000, 1000, 0, 0, False, True, True),
    'EliteArcherHero_arrow_projectile': (53, 11, 'Legendary', 'Common', 1000, 250, 0, 0, False, True, True),
    'FireSpiritsProjectile': (84, 19, 'Common', 'Common', 400, 2300, 0, 0, True, True, True),
    'FireWallMovingProjectile': (120, 17, 'Rare', 'Rare', 600, 2500, -70, 0, False, True, True),
    'FireWallProjectile': (120, 17, 'Rare', 'Common', 600, 2500, -70, 0, False, True, True),
    'FireballSpell': (269, 19, 'Common', 'Common', 600, 2500, -77, 0, False, True, True),
    'FireballSpellRocketMan': (325, 9, 'Champion', 'Champion', 600, 2500, -70, 0, False, True, True),
    'FirecrackerExplosion': (25, 19, 'Common', 'Common', 550, 400, 0, 0, False, True, True),
    'FirecrackerExplosion_EV1': (25, 0, None, 'Common', 550, 400, 0, 0, False, True, True),
    'FirecrackerProjectile': (0, 0, None, 'Common', 500, 0, 0, 0, False, True, True),
    'FirecrackerProjectile_EV1': (0, 0, None, 'Common', 500, 0, 0, 0, False, True, True),
    # buff_time 2500 -> 0: the 16.635.8 table carries no TargetBuff on the hook (the client
    # JSON's IceWizardSlowDown is an older revision); generate_card_data drops it.
    'FishermanProjectile': (0, 0, None, 'Common', 800, 0, 0, 0, True, False, False),
    'Furnace_Rework_Projectile': (70, 0, None, 'Common', 600, 0, 0, 0, False, False, True),
    'GiantBuffProjectile': (0, 0, None, 'Common', 600, 1, 0, 0, True, True, True),
    'GoblinBarrel': (0, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'GoblinBarrelSpell': (0, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'GoblinDemolisherDeathProjectile': (158, 0, None, 'Common', 400, 2500, 0, 0, False, True, True),
    'GoblinDemolisherProjectile': (73, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'GoblinMachineRocketProjectile': (119, 0, None, 'Common', 350, 1500, -50, 0, False, True, True),
    # aoe air/ground since 2026-12-01 (data-shipped): its chained area
    # (GoblinMorphAOE*, Filter aeo_all) reaches both layers.
    'GoblinMorphProjectile': (0, 0, None, 'Legendary', 350, 0, 0, 0, False, True, True),
    'GoblinProjectile': (0, 0, None, 'Common', 100, 0, 0, 0, False, False, False),
    'GunnerProjectile': (220, 11, 'Legendary', 'Legendary', 1000, 0, 0, 0, True, False, False),
    'HealSpiritProjectile': (43, 17, 'Rare', 'Common', 400, 1500, 0, 0, True, True, True),
    'HunterProjectile': (33, 14, 'Epic', 'Common', 550, 0, 0, 0, False, True, True),
    'Hunter_EV1_bear_trap_projectile': (0, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'IceSpiritsProjectile': (43, 19, 'Common', 'Common', 400, 1500, 0, 1100, True, True, True),
    'IceSpiritsProjectile_EV1': (43, 0, None, 'Common', 400, 2000, 0, 1100, True, True, True),
    'IceWizardHeroProjectile': (35, 11, 'Legendary', 'Common', 700, 1500, 0, 2500, True, True, True),
    'KingProjectile': (50, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'LavaHoundProjectile': (28, 11, 'Legendary', 'Common', 400, 0, 0, 0, True, True, True),
    'LavaPupProjectile': (32, 11, 'Legendary', 'Common', 500, 0, 0, 0, True, True, True),
    'LighningSpell': (413, 14, 'Epic', 'Common', 500, 0, -75, 500, False, False, False),
    'LittlePrinceProjectile': (41, 0, None, 'Common', 800, 0, 0, 0, True, False, True),
    'LogProjectile': (0, 0, None, 'Common', 360, 1950, 0, 0, False, False, True),
    'LogProjectileRolling': (105, 19, 'Common', 'Common', 200, 1950, -87, 0, False, False, True),
    'MegaCannonProjectile': (480, 19, 'Common', 'Common', 700, 1000, 0, 0, False, True, True),
    'MegaKnightAppear': (168, 11, 'Legendary', 'Common', 1000, 2200, 0, 0, False, False, True),
    # Crown share -75 since 5f58a9a (REAL_ABILITIES item 1: Hero Mega Minion deals 25% to
    # crown towers, Supercell 2026-08-04); generator REAL_PROJECTILE_CROWN_PERCENT.
    'MegaMinionHeroProjectile': (122, 17, 'Rare', 'Common', 1000, 0, 0, 0, True, False, False),
    'MegaMinionSpit': (122, 17, 'Rare', 'Common', 1000, 0, 0, 0, True, False, False),
    'MegaMinionSpit_DoubleDamage': (165, 17, 'Rare', 'Common', 1000, 0, 0, 0, True, False, False),
    'MergeMaidenProjectile_Mounted': (125, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'MinionSpit': (42, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'MonkPushback': (1, 19, 'Common', 'Common', 800, 1000, 0, 0, False, False, True),
    'MortarMultiProjectile': (104, 19, 'Common', 'Common', 300, 2000, 0, 0, False, False, True),
    'MortarProjectile': (104, 19, 'Common', 'Common', 300, 2000, 0, 0, False, False, True),
    'MortarProjectile_EV1': (104, 0, None, 'Common', 300, 2000, 0, 0, False, False, True),
    'MovingCannonProjectile': (79, 14, 'Epic', 'Common', 1000, 0, 0, 0, True, False, False),
    'MusketeerProjectile': (85, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'MusketeerTurret_KnockBack': (80, 0, None, 'Common', 1000, 2000, 0, 0, False, False, True),
    'MusketeerTurret_Projectile': (58, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'MysteryBuff_AxeManProjectile': (106, 14, 'Epic', 'Epic', 550, 1000, 0, 500, False, True, True),
    'MysteryBuff_BombSkeletonProjectile': (87, 19, 'Common', 'Common', 400, 1500, 0, 0, False, False, True),
    'MysteryBuff_BombTowerProjectile': (105, 17, 'Rare', 'Rare', 500, 1500, 0, 0, False, False, True),
    'MysteryBuff_SkeletonDragonProjectile': (63, 19, 'Common', 'Common', 500, 800, 0, 0, True, True, True),
    'MysteryBuff_WitchProjectile': (84, 14, 'Epic', 'Epic', 600, 1000, 0, 500, True, True, True),
    'PhoenixFireball': (64, 11, 'Legendary', 'Common', 600, 2500, -70, 0, False, True, True),
    'PrincessProjectile': (66, 11, 'Legendary', 'Common', 600, 2000, 0, 0, False, True, True),
    'PrincessProjectileDeco': (0, 0, None, 'Common', 600, 0, 0, 0, False, False, False),
    'RamRiderBola': (41, 11, 'Legendary', 'Common', 600, 0, 0, 2000, True, True, True),
    'RascalGirlProjectile': (49, 19, 'Common', 'Common', 800, 0, 0, 0, True, False, False),
    'RocketSpell': (580, 17, 'Rare', 'Common', 350, 2000, -77, 0, False, True, True),
    'RoyalDeliveryProjectile': (150, 19, 'Common', 'Common', 5000, 3000, 0, 0, False, True, True),
    'RoyalGiantProjectile': (120, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'RoyalGiantProjectile_EV1': (120, 0, None, 'Common', 1000, 250, 0, 0, True, False, True),
    'SkeletonDragonProjectile': (59, 19, 'Common', 'Common', 500, 1500, 0, 0, True, True, True),
    'SneakyArcherArrow': (65, 11, 'Legendary', 'Legendary', 900, 0, 0, 0, True, False, False),
    'SnowballSpell': (70, 19, 'Common', 'Common', 800, 2500, -75, 3000, False, True, True),
    'SpearGoblinGiantProjectile': (32, 0, None, 'Common', 500, 0, 0, 0, True, False, True),
    'SpearGoblinPartyProjectile': (67, 11, 'Legendary', 'Legendary', 500, 0, 0, 0, True, False, False),
    'SpearGoblinProjectile': (32, 19, 'Common', 'Common', 500, 0, 0, 0, True, False, False),
    'SuperArcherChargeArrow': (0, 0, None, 'Legendary', 400, 250, 0, 0, False, True, True),
    'SuperEliteArcherArrow': (1, 11, 'Legendary', 'Legendary', 1000, 250, 0, 4000, False, True, True),
    'SuperMiniPekkaHit': (99999, 11, 'Legendary', 'Legendary', 3000, 0, 0, 1000, True, False, False),
    'SuperWitchProjectile': (0, 0, None, 'Legendary', 600, 0, 0, 0, True, False, False),
    'ThrowBombProjectile': (0, 0, None, 'Common', 1000, 0, 0, 0, False, False, False),
    'ThrowBombProjectile2': (0, 0, None, 'Rare', 1000, 0, 0, 0, False, False, False),
    # The reworked Three Musketeers' shot (EXT of MusketeerProjectile, Damage
    # 80, Common: 204 at level 11), generated since the card plays the rework.
    'ThreeMusketeer_Rework_Projectile': (80, 0, None, 'Common', 1000, 0, 0, 0, True, False, False),
    'TowerCannonball': (83, 19, 'Common', 'Common', 1000, 0, 0, 0, True, False, False),
    'TowerKnifeThrowerProjectile': (42, 0, None, 'Common', 1000, 0, 0, 0, True, False, True),
    'TowerPrincessProjectile': (50, 19, 'Common', 'Common', 600, 0, 0, 0, True, False, False),
    'VoodooProjectile': (52, 11, 'Legendary', 'Common', 600, 0, 0, 5000, True, False, False),
    'WallbreakerBarrelExplosion_EV1': (75, 0, None, 'Common', 600, 2000, -50, 0, False, True, True),
    'WallbreakerMiniProjectile': (72, 0, None, 'Common', 1000, 1500, 0, 0, False, True, True),
    'WallbreakerProjectile': (118, 14, 'Epic', 'Common', 1000, 1500, 0, 0, False, True, True),
    'WitchProjectile': (53, 14, 'Epic', 'Common', 600, 1500, 0, 0, True, True, True),
    'WizardHeroAbilityProjectile': (102, 17, 'Rare', 'Common', 600, 1500, 0, 0, True, True, True),
    'Wizard_hero_ground_projectile': (119, 17, 'Rare', 'Common', 600, 1500, 0, 0, True, True, True),
    'ZapMachineProjectile': (520, 11, 'Legendary', 'Common', 1400, 1800, 0, 0, True, False, True),
    'ZapSpiritProjectile': (120, 19, 'Common', 'Common', 800, 0, 0, 500, True, True, True),
    'chr_wizardProjectile': (119, 17, 'Rare', 'Common', 600, 1500, 0, 0, True, True, True),
    'electro_dragon_ev1_lightning_1': (75, 0, None, 'Common', 2000, 0, 0, 500, True, False, True),
    'ice_wizardProjectile': (35, 11, 'Legendary', 'Common', 700, 1500, 0, 2500, True, True, True),
    'prj_goblinstein_doctor': (53, 0, None, 'Common', 500, 0, 0, 500, True, False, True),
    'xbow_projectile': (24, 14, 'Epic', 'Common', 1600, 0, 0, 0, True, False, False),
    'AngryBarbarian_EV1_RangedProjectile': (86, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'Archer_EV1_Arrow': (44, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'Archer_EV1_ArrowDoubleDamage': (55, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'AxeMan_EV1_Projectile_Strong1': (0, 0, None, 'Common', 550, 1000, 0, 0, False, True, True),
    'BabyDragon_evo_projectile': (66, 0, None, 'Common', 500, 1500, 0, 0, True, True, True),
    'BlowdartGoblinEvoProjectile': (56, 0, None, 'Common', 800, 0, 0, 0, True, False, True),
    'BombSkeletonProjectile_2_EV1': (83, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'Cannon_EV1_barrage_projectile': (0, 0, None, 'Common', 600, 2000, -77, 400, False, True, True),
    'EV1_Witch_Projectile': (53, 0, None, 'Common', 600, 1500, 0, 0, True, True, True),
    'Event_Global_Lightning_Projectile': (413, 0, None, 'Common', 500, 0, -75, 500, False, False, True),
    'Furnace_EV1_Spawn_Spirit_Projectile': (0, 0, None, 'Common', 200, 2300, 0, 0, True, True, True),
    'Furnace_Evolution_Projectile': (70, 0, None, 'Common', 600, 0, 0, 0, False, False, True),
    'GoblinBarrelSpell_EV1': (0, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'GoblinBarrelSpell_EV1_Decoy': (0, 0, None, 'Common', 400, 1500, 0, 0, False, False, True),
    'GoblinQueenProjectile': (50, 0, None, 'Common', 1000, 0, 0, 0, True, False, True),
    'GoblinQueenSecondaryTowerProjectile': (50, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'Hunter_EV1_shotgun_projectile': (33, 0, None, 'Common', 550, 0, 0, 0, False, True, True),
    'MegaKnight_EV1_appear': (168, 0, None, 'Common', 1000, 2200, 0, 0, False, False, True),
    'MinionGiant_Projectile': (60, 0, None, 'Common', 600, 0, 0, 0, True, False, True),
    'MinionHorde_EV1_spit': (42, 0, None, 'Common', 1000, 0, 0, 0, True, False, True),
    'Musketeer_EV1_normal_projectile': (85, 0, None, 'Common', 1000, 0, 0, 0, True, False, True),
    # 153 Common -> 185 Rare (2026-12): 180% of the played MusketeerProjectile row, so
    # level 11 is the real 392 (Supercell Nov 2024), not the floored 391.
    'Musketeer_EV1_snipe_projectile': (153, 0, None, 'Common', 2650, 0, 0, 0, True, False, True),
    'Princess_EV1_FreezeProjectile': (66, 0, None, 'Common', 600, 3000, 0, 1000, False, True, True),
    'Princess_EV1_FreezeProjectileDeco': (0, 0, None, 'Common', 600, 0, 0, 0, False, False, True),
    'Princess_EV1_Projectile': (66, 0, None, 'Common', 600, 2000, 0, 0, False, True, True),
    'Princess_EV1_ProjectileDeco': (0, 0, None, 'Common', 600, 0, 0, 0, False, False, True),
    'SnowballSpell_EV1': (0, 0, None, 'Common', 800, 2500, -75, 3000, False, True, True),
    'SnowballSpell_EV1_Rolling': (70, 0, None, 'Common', 800, 2500, -75, 3000, False, True, True),
    'WallbreakerProjectile_EV1': (118, 0, None, 'Common', 1000, 1500, 0, 0, False, True, True),
    'Wizard_EV1_Projectile': (119, 0, None, 'Common', 600, 1500, 0, 0, True, True, True),
    'electro_dragon_ev1_lightning_1_continued': (75, 0, None, 'Common', 2000, 0, 0, 500, True, False, True),
}

# The card/spell rows whose `projectile` field names each row. An empty tuple
# is dead data: no card can fire the row on this tree.
PROJECTILE_FIRERS = {
    'AirBowProjectile': (),
    'ArcherArrow': ('card:Archer',),
    'ArcherQueenArrow': ('card:ArcherQueen', 'card:ArcherQueen_Chess'),
    'ArcherQueenArrow_Chess': ('card:PrincessTower_chess',),
    'ArrowsSpell': ('spell:Arrows',),
    'ArrowsSpellDeco': (),
    'AxeManProjectile': ('card:AxeMan',),
    'AxeMan_EV1_Projectile_Normal': (),
    'BabyDragonProjectile': ('card:BabyDragon',),
    'BabyGoblin_Projectile': (),
    'BalloonHero_Skeletrooper_Projectile': (),
    'BalloonProjectile': (),
    'BarbLogHeroProjectile': (),
    'BarbLogHeroProjectileReRolling': (),
    'BarbLogHeroProjectileRolling': (),
    'BarbLogProjectile': (),
    'BarbLogProjectileRolling': ('spell:BarbLog',),
    'BarbarianLauncherProjectile': ('card:BarbarianLauncher',),
    'BatProjectile': (),
    'BlowdartGoblinProjectile': ('card:BlowdartGoblin',),
    'BlowdartGoblinProjectileParty': ('card:GoblinPartyHut',),
    'BombSkeletonProjectile': ('card:Bomber', 'card:Bomber_Chess'),
    'BombSkeletonProjectile_EV1': (),
    'BombTowerProjectile': ('card:BombTower',),
    'BombTowerProjectile_Chess': ('card:BombTower_chess',),
    'BowlerHeroProjectile': (),
    'BowlerHero_SiegeProjectile': (),
    'BowlerHero_SiegeProjectile_CloseRange': (),
    'BowlerProjectile': ('card:Bowler', 'card:BowlerHero'),
    'CWTXbowProjectile': ('card:ClanWarsTowerXbow',),
    'CannoneerProjectile': ('card:Cannoneer',),
    'CaptureTowerProjectile': (),
    # The pancake is thrown by tower_troops.ChefCooking, not by a card row.
    'ChefTower_pancake_projectile': (),
    'ChefTower_spatula_projectile': ('card:Chef', 'card:ChefTower'),
    'ClanWarsSpawnFlareProjectile': (),
    'DarkPrinceHero_Mount_Spawn_Damage': (),
    'DartBarrellProjectile': ('card:DartBarrell',),
    'ElectroDragonProjectile': ('card:ElectroDragon',),
    'ElectroSpiritProjectile': ('card:ElectroSpirit',),
    'EliteArcherArrow': ('card:EliteArcher', 'card:EliteArcher_Chess'),
    'EliteArcherArrow_Chess': ('card:EliteArcherTower_chess',),
    'EliteArcherHero_Ability_Power_Shot_Projectile_Middle': (),
    'EliteArcherHero_Ability_Triple_Shot_Projectile': (),
    'EliteArcherHero_arrow_projectile': ('card:EliteArcherHero',),
    'FireSpiritsProjectile': ('card:FireSpirits',),
    'FireWallMovingProjectile': (),
    'FireWallProjectile': (),
    'FireballSpell': ('alias:FireballSpell', 'spell:Fireball'),
    'FireballSpellRocketMan': (),
    'FirecrackerExplosion': (),
    'FirecrackerExplosion_EV1': (),
    'FirecrackerProjectile': ('card:Firecracker',),
    'FirecrackerProjectile_EV1': (),
    'FishermanProjectile': (),
    'Furnace_Rework_Projectile': ('card:Furnace_rework',),
    'GiantBuffProjectile': (),
    'GoblinBarrel': ('card:GoblinCannon',),
    'GoblinBarrelSpell': ('spell:GoblinBarrel',),
    'GoblinDemolisherDeathProjectile': (),
    'GoblinDemolisherProjectile': ('card:GoblinDemolisher',),
    'GoblinMachineRocketProjectile': (),
    'GoblinMorphProjectile': ('spell:GoblinPartyRocket',),
    'GoblinProjectile': (),
    'GunnerProjectile': (),
    'HealSpiritProjectile': ('card:HealSpirit',),
    'HunterProjectile': ('card:Hunter',),
    'Hunter_EV1_bear_trap_projectile': (),
    'IceSpiritsProjectile': ('card:IceSpirits',),
    'IceSpiritsProjectile_EV1': (),
    'IceWizardHeroProjectile': ('card:IceWizardHero',),
    'KingProjectile': ('card:DummyKingTower2', 'card:KingTower', 'card:KingTower3', 'card:KingTowerClanBoatAttacker', 'card:KingTower_Battleground', 'card:KingTower_LowHP', 'card:KingTower_chess'),
    'LavaHoundProjectile': ('card:LavaHound', 'card:SuperLavaHound', 'card:SuperLavaHound2'),
    'LavaPupProjectile': ('card:LavaPups',),
    'LighningSpell': (),
    'LittlePrinceProjectile': ('card:LittlePrince',),
    'LogProjectile': (),
    'LogProjectileRolling': ('alias:LogProjectileRolling', 'spell:Log'),
    'MegaCannonProjectile': (),
    'MegaKnightAppear': ('spell:MegaKnight',),
    'MegaMinionHeroProjectile': ('card:MegaMinionHero',),
    'MegaMinionSpit': ('card:MegaMinion',),
    'MegaMinionSpit_DoubleDamage': (),
    'MergeMaidenProjectile_Mounted': ('card:MergeMaiden_Mounted',),
    'MinionSpit': ('card:Minion',),
    'MonkPushback': (),
    'MortarMultiProjectile': (),
    'MortarProjectile': ('card:Mortar', 'card:Mortar_Owned'),
    'MortarProjectile_EV1': (),
    'MovingCannonProjectile': ('card:BrokenCannon', 'card:MovingCannon'),
    'MusketeerProjectile': ('card:Musketeer', 'card:MusketeerHero', 'card:ThreeMusketeer'),
    'MusketeerTurret_KnockBack': (),
    'MusketeerTurret_Projectile': ('card:MusketeerTurret',),
    'MysteryBuff_AxeManProjectile': (),
    'MysteryBuff_BombSkeletonProjectile': (),
    'MysteryBuff_BombTowerProjectile': (),
    'MysteryBuff_SkeletonDragonProjectile': (),
    'MysteryBuff_WitchProjectile': (),
    'PhoenixFireball': (),
    'PrincessProjectile': (),
    'PrincessProjectileDeco': ('card:Princess',),
    'RamRiderBola': ('card:RamRider',),
    'RascalGirlProjectile': ('card:RascalGirl',),
    'RocketSpell': ('spell:Rocket',),
    'RoyalDeliveryProjectile': ('spell:RoyalDelivery',),
    'RoyalGiantProjectile': ('card:RoyalGiant',),
    'RoyalGiantProjectile_EV1': (),
    'SkeletonDragonProjectile': ('card:SkeletonDragon',),
    'SneakyArcherArrow': (),
    'SnowballSpell': ('spell:Snowball',),
    'SpearGoblinGiantProjectile': ('card:SpearGoblinGiant',),
    'SpearGoblinPartyProjectile': ('card:SpearGoblinParty',),
    'SpearGoblinProjectile': ('card:SpearGoblin',),
    'SuperArcherChargeArrow': ('card:SuperArcher',),
    'SuperEliteArcherArrow': ('card:SuperEliteArcher',),
    'SuperMiniPekkaHit': ('card:SuperMiniPekka',),
    'SuperWitchProjectile': (),
    'ThrowBombProjectile': (),
    'ThrowBombProjectile2': (),
    'ThreeMusketeer_Rework_Projectile': ('card:ThreeMusketeer_Rework',),
    'TowerCannonball': ('card:Cannon',),
    'TowerKnifeThrowerProjectile': ('card:DaggerDuchess',),
    'TowerPrincessProjectile': ('card:PrincessTower', 'card:PrincessTowerClanBoatDefender', 'card:PrincessTowerSwapping', 'card:PrincessTower_Battleground', 'card:PrincessTower_LowHP', 'card:TowerCannoneer', 'card:TowerKnifeThrower', 'card:TowerPrincess'),
    'VoodooProjectile': ('card:SuperWitch', 'card:WitchMother'),
    'WallbreakerBarrelExplosion_EV1': (),
    'WallbreakerMiniProjectile': ('card:Wallbreaker_mini',),
    'WallbreakerProjectile': ('card:Wallbreaker',),
    'WitchProjectile': ('card:Witch',),
    'WizardHeroAbilityProjectile': ('card:WizardHero_air',),
    'Wizard_hero_ground_projectile': ('card:WizardHero',),
    'ZapMachineProjectile': ('card:ZapMachine', 'card:ZapMachine_Owned'),
    'ZapSpiritProjectile': (),
    'chr_wizardProjectile': ('card:TriWizard', 'card:Wizard'),
    'electro_dragon_ev1_lightning_1': (),
    'ice_wizardProjectile': ('card:IceWizard',),
    'prj_goblinstein_doctor': ('card:goblinstein_doctor',),
    'xbow_projectile': ('card:Xbow',),
    'AngryBarbarian_EV1_RangedProjectile': (),
    'Archer_EV1_Arrow': (),
    'Archer_EV1_ArrowDoubleDamage': (),
    'AxeMan_EV1_Projectile_Strong1': (),
    'BabyDragon_evo_projectile': (),
    'BlowdartGoblinEvoProjectile': (),
    'BombSkeletonProjectile_2_EV1': (),
    'Cannon_EV1_barrage_projectile': (),
    'EV1_Witch_Projectile': (),
    'Event_Global_Lightning_Projectile': (),
    'Furnace_EV1_Spawn_Spirit_Projectile': (),
    'Furnace_Evolution_Projectile': (),
    'GoblinBarrelSpell_EV1': (),
    'GoblinBarrelSpell_EV1_Decoy': (),
    'GoblinQueenProjectile': (),
    'GoblinQueenSecondaryTowerProjectile': ('card:GoblinQueenSecondaryTower',),
    'Hunter_EV1_shotgun_projectile': (),
    'MegaKnight_EV1_appear': (),
    'MinionGiant_Projectile': ('card:MinionGiant',),
    'MinionHorde_EV1_spit': (),
    'Musketeer_EV1_normal_projectile': (),
    'Musketeer_EV1_snipe_projectile': (),
    'Princess_EV1_FreezeProjectile': (),
    'Princess_EV1_FreezeProjectileDeco': (),
    'Princess_EV1_Projectile': (),
    'Princess_EV1_ProjectileDeco': (),
    'SnowballSpell_EV1': (),
    'SnowballSpell_EV1_Rolling': (),
    'WallbreakerProjectile_EV1': (),
    'Wizard_EV1_Projectile': (),
    'electro_dragon_ev1_lightning_1_continued': (),
}

DEAD_ROWS = tuple(name for name, sources in PROJECTILE_FIRERS.items() if not sources)

# Empty since 2026-12: the EXT projectile rows these five fire are generated.
MISSING_CARD_ROWS = ()
# The curated card_data.PROJECTILES rows shadow the ALL_PROJECTILES rows in
# Projectile.__init__ (PROJECTILES.get(name) or ALL_PROJECTILES.get(name)).
# Effective (speed, damage at level 11, radius, range, crown, stun) pinned here.
CURATED_EFFECTIVE = {
    'MusketeerProjectile': (1000, 217, 0, 0, 0, 0),
    'TowerCannonball': (1000, 212, 0, 0, 0, 0),
    'TowerPrincessProjectile': (600, 109, 0, 0, 0, 0),
    'KingProjectile': (1000, 109, 0, 0, 0, 0),
    'FireballSpell': (600, 688, 2500, 0, -77, 0),
    'IceSpiritsProjectile': (400, 110, 1500, 0, 0, 1100),
    'LogProjectileRolling': (200, 268, 1950, 10100, -87, 0),
}

# Measured launch/impact table for a real attack (see the header). damage is
# dealt to a level-11 frozen Knight; `travel` is impact - launch.
ATTACK_TIMING = (
    # card, target, distance, projectile, speed, launch, impact, damage
    ('Musketeer', 'Knight', 4000, 'MusketeerProjectile', 1000, 34, 37, 217),
    ('Bomber', 'Knight', 3000, 'BombSkeletonProjectile', 400, 24, 30, 212),
    ('Archer', 'Knight', 4000, 'ArcherArrow', 600, 30, 36, 112),
    ('BabyDragon', 'Knight', 3000, 'BabyDragonProjectile', 500, 26, 31, 168),
)

# King-fired spell: FireballSpell is played at the enemy left Princess. The
# projectile leaves the side-0 King (9000, 3000); distance to (3500, 25500).
SPELL_TIMING = {
    'aim': PRINCESS,
    'projectile': 'FireballSpell',
    'distance': math.isqrt((PRINCESS[0] - 9000) ** 2 + (PRINCESS[1] - 3000) ** 2),
    'speed': 600,
    'launch': 1,
    'impact': 39,
    'damage': 688,
    'tower_loss': 159,
}

# Card level 11/16 x King level 11/16: the King's level is never read.
KING_LEVEL_MATRIX = {
    ('FireballSpell', 11, 11): 688,
    ('FireballSpell', 11, 16): 688,
    ('FireballSpell', 16, 11): 1100,
    ('FireballSpell', 16, 16): 1100,
    ('LogProjectileRolling', 11, 11): 268,
    ('LogProjectileRolling', 11, 16): 268,
    ('LogProjectileRolling', 16, 11): 429,
    ('LogProjectileRolling', 16, 16): 429,
}


# ---------------------------------------------------------------------------
# Helpers: build a battle, arm a hand, freeze a dummy, step until a projectile
# spawns and leaves again.
# ---------------------------------------------------------------------------

def _new_battle(card, deck_card=None, king_level=LEVEL, card_level=LEVEL):
    deck_card = deck_card or card
    return Battle(decks=((card,) * 8, (deck_card,) * 8),
                  king_levels=(king_level, king_level),
                  card_levels=({card: card_level}, {deck_card: LEVEL}))


def _arm(battle, side, card):
    index = battle._deck_index(side, card)
    state = battle.sides[side]
    state.elixir = 100000
    state.hand.slots[0] = index
    state.deck[index].cost = battle._cost(card)


def _find(battle, card, side):
    matches = [u for u in battle.units if u.card == card and u.side == side]
    if not matches:
        raise AssertionError('no %r on side %d' % (card, side))
    return matches[-1]


def _frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return _find(battle, card, side)


def _tower(battle, side=1, slot="left"):
    return next(u for u in battle.units
                if u.side == side and u.kind == "princess" and u.slot == slot)


def _attack(card, target_card, distance, extra=(), card_level=LEVEL, king_level=LEVEL):
    """A real attack: spawn attacker and frozen dummy, wait for its shot."""
    battle = _new_battle(card, target_card, king_level=king_level,
                         card_level=card_level)
    battle._spawn(0, card, GROUND[0], GROUND[1])
    target = _frozen(battle, 1, target_card, GROUND[0], GROUND[1] + distance)
    extras = []
    for name, dx, dy in extra:
        extras.append(_frozen(battle, 1, name,
                              GROUND[0] + dx, GROUND[1] + distance + dy))
    attacker = _find(battle, card, 0)
    projectile_name = attacker.projectile
    target_hp = target.hp.hit_points
    extra_hp = [u.hp.hit_points for u in extras]

    launch = impact = None
    first = last = None
    attacker_at_launch = None
    for _ in range(400):
        battle.step()
        live = [p for p in battle.projectiles if p.name == projectile_name]
        if launch is None and live:
            launch = battle.tick
            p = live[0]
            attacker_at_launch = (attacker.entity.x, attacker.entity.y)
            first = (p.x, p.y, p.target_x, p.target_y)
        if launch is not None and live:
            p = live[0]
            last = (p.x, p.y)
        if launch is not None and not live:
            impact = battle.tick
            break
    if launch is None or impact is None:
        raise AssertionError('%s never launched or never landed' % (card,))
    return {
        'battle': battle,
        'attacker': attacker,
        'target': target,
        'extras': extras,
        'launch': launch,
        'impact': impact,
        'travel': impact - launch,
        'first': first,
        'last': last,
        'attacker_at_launch': attacker_at_launch,
        'damage': target_hp - target.hp.hit_points,
        'extra_damage': [before - u.hp.hit_points
                         for before, u in zip(extra_hp, extras)],
    }


def _spell(card, aim, targets=(), card_level=LEVEL, king_level=LEVEL):
    """Play a king-fired spell and time its projectile from spawn to impact."""
    battle = _new_battle(card, king_level=king_level, card_level=card_level)
    _arm(battle, 0, card)
    units = [_frozen(battle, 1, name, aim[0] + dx, aim[1] + dy)
             for name, dx, dy in targets]
    before = [u.hp.hit_points for u in units]
    projectile_name = CURATED_PROJECTILES.get(card, ALL_PROJECTILES.get(card, {})).get(
        'projectile') or card
    if not battle.play_card(0, card, aim[0], aim[1]):
        raise AssertionError('play_card refused %r' % (card,))

    launch = impact = None
    for _ in range(200):
        battle.step()
        live = [p for p in battle.projectiles if p.name == projectile_name]
        if launch is None and live:
            launch = battle.tick
        if launch is not None and not live:
            impact = battle.tick
            break
    if launch is None or impact is None:
        raise AssertionError('%r never launched or never landed' % (card,))
    return {
        'battle': battle,
        'units': units,
        'launch': launch,
        'impact': impact,
        'travel': impact - launch,
        'damage': [before[i] - u.hp.hit_points for i, u in enumerate(units)],
        'air': [bool(u.entity.air) for u in units],
    }


def _spell_projectile(card, card_level, king_level):
    """The king-fired spell's projectile one step after the cast."""
    battle = _new_battle(card, king_level=king_level, card_level=card_level)
    _arm(battle, 0, card)
    if not battle.play_card(0, card, GROUND[0], GROUND[1]):
        raise AssertionError('play_card refused %r' % (card,))
    battle.step()
    expected = CURATED_PROJECTILES.get(card, ALL_PROJECTILES.get(card, {})).get(
        'projectile') or card
    live = [p for p in battle.projectiles if p.name == expected]
    if not live:
        raise AssertionError('%r did not spawn a projectile' % (card,))
    return live[0]


def _firers_on_this_tree():
    """The same card/spell scan the module table was generated from."""
    found = {name: set() for name in GEN_PROJECTILES}
    for card, row in GEN_CARDS.items():
        projectile = row.get('projectile')
        if projectile in found:
            found[projectile].add('card:' + card)
    for spell, row in GEN_SPELLS.items():
        projectile = row.get('projectile')
        if projectile in found:
            found[projectile].add('spell:' + spell)
    for alias in ('FireballSpell', 'LogProjectileRolling'):
        found[alias].add('alias:' + alias)
    return {name: tuple(sorted(sources)) for name, sources in found.items()}


# ---------------------------------------------------------------------------
# 1. The catalogue: every row, its curve, and its firing card.
# ---------------------------------------------------------------------------

class ProjectileCatalogueTest(unittest.TestCase):
    """All 167 rows are pinned, and each one names its firing card or is dead."""

    def test_every_row_is_pinned(self):
        self.assertEqual(len(ALL_PROJECTILES), 167)   # 133 + 34 EXT rows (2026-12)
        self.assertEqual(len(ROW_TABLE), 167)
        self.assertEqual(set(ROW_TABLE), set(ALL_PROJECTILES))
        for name, expected in ROW_TABLE.items():
            row = GEN_PROJECTILES[name]
            actual = (
                row.get('damage', 0),
                len(row.get('damage_per_level', [])),
                CURVE_RARITIES.get(len(row.get('damage_per_level', []))),
                row.get('rarity'),
                row.get('speed'),
                row.get('radius', 0),
                row.get('crown_tower_damage_percent', 0),
                row.get('buff_time', 0),
                bool(row.get('homing', False)),
                bool(row.get('aoe_to_air', False)),
                bool(row.get('aoe_to_ground', True)),
            )
            self.assertEqual(actual, expected, name)

    def test_the_declared_toml_rarity_wins_over_the_client_curve(self):
        # The battle-table Rarity column is authoritative. The client's
        # damage_per_level curve keeps its client rarity's length, so 42 rows
        # carry a Legendary/Rare/Epic/Champion curve but declare Common in the
        # TOML; the declared Common is what _rarity() and the damage scale read.
        # 31 rows have a 19-entry curve, 17 a 17-entry, 16 a 14-entry, 22 an
        # 11-entry, 4 a 9-entry; 43 rows carry no curve.
        rarity_objects = {"Common": COMMON, "Rare": RARE, "Epic": EPIC,
                          "Legendary": LEGENDARY, "Champion": CHAMPION}
        counts = {19: 0, 17: 0, 14: 0, 11: 0, 9: 0}
        mismatches = {}
        for name, row in GEN_PROJECTILES.items():
            self.assertEqual(_rarity(name), rarity_objects[row['rarity']], name)
            curve = row.get('damage_per_level', [])
            if not curve:
                continue
            counts[len(curve)] += 1
            implied = CURVE_RARITIES[len(curve)]
            if implied != row['rarity']:
                mismatches[name] = (implied, row['rarity'])
        # 2026-12: FireballSpell (17 -> 19) and LogProjectileRolling (11 -> 19)
        # carry the shipped Common rows' curves.
        self.assertEqual(counts, {19: 35, 17: 14, 14: 16, 11: 21, 9: 4})
        self.assertEqual(len(mismatches), 42)
        self.assertEqual(mismatches['LavaHoundProjectile'], ('Legendary', 'Common'))
        self.assertEqual(mismatches['BabyDragonProjectile'], ('Epic', 'Common'))
        self.assertEqual(mismatches['ArcherQueenArrow'], ('Champion', 'Common'))
        # Declared wins on the damage: base 28 at Common, not the client's
        # Legendary 45 row.
        self.assertEqual(_stat(28, LEVEL, _rarity('LavaHoundProjectile'), 1), 71)
        self.assertEqual(_stat(28, 16, _rarity('LavaHoundProjectile'), 1), 114)

    def test_the_curated_rows_shadow_the_wide_rows(self):
        # The curated table is not merged: a key present there replaces the row.
        self.assertEqual(set(CURATED_PROJECTILES), set(CURATED_EFFECTIVE))
        for name, expected in CURATED_EFFECTIVE.items():
            projectile = _projectile_without_owner(name)
            actual = (projectile.speed, projectile.damage, projectile.radius,
                      projectile.range, projectile.crown_percent, projectile.stun_ms)
            self.assertEqual(actual, expected, name)

    def test_every_row_maps_to_its_firing_card_or_none(self):
        self.assertEqual(_firers_on_this_tree(), PROJECTILE_FIRERS)

    def test_the_dead_rows_are_exactly_the_unreferenced_ones(self):
        self.assertEqual(set(DEAD_ROWS), {n for n, s in PROJECTILE_FIRERS.items() if not s})
        self.assertEqual(len(DEAD_ROWS), 87)   # 57 + the 30 unfired EXT rows
        # Spot-check rows that look like they should be live.
        self.assertIn('PrincessProjectile', DEAD_ROWS)
        self.assertIn('LighningSpell', DEAD_ROWS)
        self.assertIn('GunnerProjectile', DEAD_ROWS)

    def test_the_princess_tower_row_is_the_live_attack(self):
        # CORRECTED BUG 1: the princess TOWER fires TowerPrincessProjectile.
        # CARDS["Princess"] / PrincessProjectileDeco is an unused loadout row.
        self.assertEqual(CARDS['PrincessTower']['projectile'], 'TowerPrincessProjectile')
        self.assertEqual(CARDS['Princess']['projectile'], 'PrincessProjectileDeco')
        self.assertEqual(CARDS['Princess']['area_damage_radius'], 2500)
        self.assertEqual(PROJECTILE_FIRERS['PrincessProjectile'], ())
        self.assertEqual(PROJECTILE_FIRERS['PrincessProjectileDeco'], ('card:Princess',))

        battle = Battle()
        live_cards = {u.card for u in battle.units}
        live_projectiles = {u.projectile for u in battle.units if u.projectile}
        self.assertEqual(live_cards & {'Princess', 'PrincessTower'}, {'PrincessTower'})
        self.assertIn('TowerPrincessProjectile', live_projectiles)
        self.assertNotIn('PrincessProjectileDeco', live_projectiles)
        self.assertNotIn('PrincessProjectile', live_projectiles)

    def test_a_knight_in_a_princesss_range_loses_109_per_hit(self):
        # Live measurement of the corrected BUG 1. A frozen Knight at
        # (3500, 22500) sits 3,000 units from the enemy left princess at
        # (3500, 25500); the tower's TowerPrincessProjectile takes 109 a hit.
        battle = Battle()
        knight = _frozen(battle, 0, 'Knight', 3500, 22500)
        tower = _tower(battle, side=1)
        self.assertEqual(tower.card, 'PrincessTower')
        self.assertEqual(tower.projectile, 'TowerPrincessProjectile')
        self.assertEqual(CARDS['PrincessTower']['projectile'], 'TowerPrincessProjectile')
        # The curated row is base 50, and princess-tower damage mode 5 scales it
        # to 109 at level 11 (the plain card mode would give 128).
        self.assertEqual(CURATED_PROJECTILES['TowerPrincessProjectile']['damage'], 50)
        self.assertEqual(_stat(50, LEVEL, _rarity('TowerPrincessProjectile'), 5), 109)

        losses = []
        seen = knight.hp.hit_points
        launch = None
        shot = None
        for _ in range(300):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == 'TowerPrincessProjectile']
            if launch is None and live:
                launch = battle.tick
                shot = live[0]
            if knight.hp.hit_points != seen:
                losses.append(seen - knight.hp.hit_points)
                seen = knight.hp.hit_points
                if len(losses) == 16:
                    break
        self.assertEqual(launch, 16)
        self.assertIsNotNone(shot)
        self.assertEqual(shot.owner.card, 'PrincessTower')
        self.assertEqual(shot.damage, 109)
        self.assertEqual(losses, [109] * 16)       # 16 hits x 109 = 1,744
        self.assertEqual(seen, 22)                 # 1,766 - 1,744

    def test_cards_with_a_missing_projectile_row(self):
        missing = sorted(
            name for name, row in GEN_CARDS.items()
            if row.get('projectile')
            and row['projectile'] not in GEN_PROJECTILES
            and row['projectile'] not in CURATED_PROJECTILES
        )
        self.assertEqual(missing, sorted(MISSING_CARD_ROWS))
        self.assertEqual(len(missing), 0)
        spell_missing = sorted(
            name for name, row in GEN_SPELLS.items()
            if row.get('projectile')
            and row['projectile'] not in GEN_PROJECTILES
            and row['projectile'] not in CURATED_PROJECTILES
        )
        self.assertEqual(spell_missing, [])


def _projectile_without_owner(name):
    from crsim.battle import Projectile
    return Projectile(1, None, name, 0, 0, 0, 0)


# ---------------------------------------------------------------------------
# 2. End to end: one projectile per class, timed and measured.
# ---------------------------------------------------------------------------

class EndToEndTest(unittest.TestCase):
    """A real attack or cast, from launch tick to impact tick and HP lost."""

    def test_the_measured_launch_impact_table(self):
        for card, target, distance, projectile, speed, launch, impact, damage in ATTACK_TIMING:
            measured = _attack(card, target, distance)
            self.assertEqual(measured['attacker'].projectile, projectile, card)
            self.assertEqual(measured['first'][2:], (GROUND[0], GROUND[1] + distance), card)
            self.assertEqual(measured['launch'], launch, card)
            self.assertEqual(measured['impact'], impact, card)
            self.assertEqual(measured['travel'], impact - launch, card)
            self.assertEqual(measured['damage'], damage, card)
            # launch_projectile starts 300 units along the vector, and the
            # spawn tick also runs one flight step (speed units) before the
            # projectile is first visible. So the first visible gap is
            # distance - 300 - speed and the remaining travel is
            # ceil((distance - 300) / speed) - 1 ticks.
            ax, ay = measured['attacker_at_launch']
            shot = math.isqrt((GROUND[0] - ax) ** 2
                              + (GROUND[1] + distance - ay) ** 2)
            self.assertEqual(math.isqrt(
                (measured['first'][2] - measured['first'][0]) ** 2
                + (measured['first'][3] - measured['first'][1]) ** 2),
                shot - SPAWN_OFFSET - speed, card)
            self.assertEqual(measured['travel'],
                             math.ceil((shot - SPAWN_OFFSET) / speed) - 1, card)

    def test_single_target_hits_ground_and_air(self):
        # MusketeerProjectile's aoe mask is False/False; the direct-hit branch
        # ignores it, so the same 217 lands on a flying LavaHound.
        ground = _attack('Musketeer', 'Knight', 4000)
        air = _attack('Musketeer', 'LavaHound', 4000)
        self.assertFalse(ground['target'].entity.air)
        self.assertTrue(air['target'].entity.air)
        self.assertEqual(ground['damage'], 217)
        self.assertEqual(air['damage'], 217)

    def test_area_bomb_hits_ground_and_misses_air(self):
        # Bomber's bomb (radius 1500, ground only) splashes two ground Knights
        # but not a flying LavaHound sitting inside the same blast circle.
        measured = _attack('Bomber', 'Knight', 3000,
                           extra=(('Knight', 1000, 0), ('LavaHound', 1000, 0)))
        self.assertEqual(measured['damage'], 212)
        self.assertEqual([d for d in measured['extra_damage']], [212, 0])
        self.assertFalse(measured['extras'][0].entity.air)
        self.assertTrue(measured['extras'][1].entity.air)

    def test_splash_air_hits_both_layers(self):
        measured = _attack('BabyDragon', 'Knight', 3000,
                           extra=(('LavaHound', 1000, 0),))
        self.assertEqual(measured['damage'], 168)
        self.assertEqual(measured['extra_damage'], [168])
        self.assertTrue(measured['extras'][0].entity.air)

    def test_the_spell_is_king_fired_and_takes_the_crown_share(self):
        battle = _new_battle('FireballSpell')
        _arm(battle, 0, 'FireballSpell')
        tower = _tower(battle)
        self.assertEqual(tower.kind, 'princess')
        before = tower.hp.hit_points
        self.assertTrue(battle.play_card(0, 'FireballSpell',
                                         SPELL_TIMING['aim'][0],
                                         SPELL_TIMING['aim'][1]))
        launch = impact = None
        for _ in range(200):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == SPELL_TIMING['projectile']]
            if launch is None and live:
                launch = battle.tick
            if launch is not None and not live:
                impact = battle.tick
                break
        self.assertEqual(launch, SPELL_TIMING['launch'])
        self.assertEqual(impact, SPELL_TIMING['impact'])
        self.assertEqual(impact - launch,
                         SPELL_TIMING['impact'] - SPELL_TIMING['launch'])
        # 689 * (100 - 77) / 100 rounded up = 159; the row's plain 689 is not
        # what a crown tower takes.
        self.assertEqual(before - tower.hp.hit_points, SPELL_TIMING['tower_loss'])
        self.assertEqual(crown_tower_damage(-77, SPELL_TIMING['damage']), 159)

    def test_the_spell_hits_ground_and_air(self):
        measured = _spell('FireballSpell', GROUND,
                          targets=(('Knight', 0, 0), ('LavaHound', 500, 0)))
        self.assertEqual(measured['damage'], [688, 688])
        self.assertEqual(measured['air'], [False, True])

    def test_the_rolling_log_reaches_its_range(self):
        battle = _new_battle('LogProjectileRolling', 'Knight')
        _arm(battle, 0, 'LogProjectileRolling')
        # Cast on side 0's river bank, the tile centre (3500, 14500): the Log
        # deploys on its caster's own half only (deploy_mask.SPELL_OWN_SIDE;
        # Clash Royale Wiki, The Log), so the old (3500, 16500) cast on the
        # river is moved here.  The Knight keeps its 1000 gap ahead of it, on
        # the left bridge.
        knight = _frozen(battle, 1, 'Knight', 3500, 15500)
        before = knight.hp.hit_points
        self.assertTrue(battle.play_card(0, 'LogProjectileRolling', 3500, 14500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (3500, 14500))
        launch = damage_tick = death = None
        projectile = None
        for _ in range(200):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == 'LogProjectileRolling']
            if launch is None and live:
                launch = battle.tick
                projectile = live[0]
                # The roll starts at the cast point and has already taken its
                # first 200-unit step when it is first visible.
                self.assertEqual((projectile.x, projectile.y), (3500, 14700))
                self.assertEqual((projectile.target_x, projectile.target_y),
                                 (3500, 14500 + 10100))
                self.assertEqual(projectile.range, 10100)
                self.assertEqual(projectile.radius, 1950)
            if damage_tick is None and knight.hp.hit_points < before:
                damage_tick = battle.tick
            if launch is not None and not live:
                death = battle.tick
                break
        self.assertEqual(launch, 1)
        self.assertEqual(damage_tick, 1)     # first 200-unit step is in the band
        self.assertEqual(death, 51)          # 10100 / 200, rounded up
        self.assertEqual(projectile.travelled, 10100)
        self.assertTrue(projectile.dead)
        self.assertEqual(before - knight.hp.hit_points, 268)  # shipped Common Log row (was 290)
        self.assertEqual(knight.entity.y - 15500, 700)   # row pushback


# ---------------------------------------------------------------------------
# 3. Damage scaling: troop level/row rarity, card level, King independence.
# ---------------------------------------------------------------------------

class DamageScalingTest(unittest.TestCase):
    """Which level and rarity a projectile reads."""

    def test_a_troop_projectile_uses_the_troops_level(self):
        measured = {level: _attack('Musketeer', 'Knight', 4000,
                                   card_level=level)['damage']
                    for level in (11, 16)}
        self.assertEqual(measured, {11: 217, 16: 347})
        # The King's level is irrelevant to a troop's shot.
        king16 = _attack('Musketeer', 'Knight', 4000,
                         card_level=11, king_level=16)['damage']
        self.assertEqual(king16, 217)

    def test_a_troop_projectile_takes_the_projectile_rows_rarity(self):
        # crforge scales on the projectile row's own rarity, and the port now
        # reads that row from crforge's battle table. LavaHoundProjectile is
        # base 28 / Common, so level 11 is 71 and level 16 is 114 -- the
        # recorded real_ladder hit at ticks 943/973. LavaHound targets only
        # buildings, so read the shot itself.
        battle = _new_battle('LavaHound', 'Knight')
        battle._spawn(0, 'LavaHound', GROUND[0], GROUND[1])
        _frozen(battle, 1, 'Knight', GROUND[0], GROUND[1] + 3000)
        shot = None
        for _ in range(400):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == 'LavaHoundProjectile']
            if live:
                shot = live[0]
                break
        self.assertIsNotNone(shot)
        row = ALL_PROJECTILES['LavaHoundProjectile']
        self.assertEqual((row['damage'], row['rarity']), (28, 'Common'))
        row_rarity = _rarity('LavaHoundProjectile')
        self.assertEqual(_stat(28, LEVEL, row_rarity, 1), 71)
        self.assertEqual(_stat(28, 16, row_rarity, 1), 114)
        self.assertEqual(shot.damage, 71)

    def test_the_wizard_projectile_uses_its_common_toml_row(self):
        # chr_wizardProjectile is base 119 / Common in the battle table, so
        # level 11 is 304 (the client's Rare/133 row gave 281 before).
        measured = _attack('Wizard', 'Knight', 3000)['damage']
        row = ALL_PROJECTILES['chr_wizardProjectile']
        self.assertEqual((row['damage'], row['rarity']), (119, 'Common'))
        self.assertEqual(_stat(119, LEVEL, _rarity('chr_wizardProjectile'), 1), 304)
        self.assertEqual(measured, 304)

    def test_a_spell_projectile_uses_the_cards_level(self):
        self.assertEqual(_spell_projectile('FireballSpell', 11, 11).damage, 688)
        self.assertEqual(_spell_projectile('FireballSpell', 16, 11).damage, 1100)
        self.assertEqual(_spell_projectile('LogProjectileRolling', 11, 11).damage, 268)
        self.assertEqual(_spell_projectile('LogProjectileRolling', 16, 11).damage, 429)

    def test_a_king_fired_spell_never_reads_the_kings_level(self):
        measured = {}
        for (card, card_level, king_level), expected in KING_LEVEL_MATRIX.items():
            actual = _spell_projectile(card, card_level, king_level).damage
            measured[(card, card_level, king_level)] = actual
            self.assertEqual(actual, expected, (card, card_level, king_level))
        # Explicitly: same card level, different King level -> same damage.
        for card in ('FireballSpell', 'LogProjectileRolling'):
            self.assertEqual(measured[(card, 11, 11)], measured[(card, 11, 16)])
            self.assertEqual(measured[(card, 16, 11)], measured[(card, 16, 16)])
            # ... and the card level does move it.
            self.assertNotEqual(measured[(card, 11, 11)], measured[(card, 16, 11)])

    def test_the_crown_share_is_applied_to_the_scaled_damage(self):
        # FireballSpell level 11: 688 -> 159 on a tower. Level 16: 1100 -> 253.
        for card_level, plain, tower in ((11, 688, 159), (16, 1100, 253)):
            battle = _new_battle('FireballSpell', king_level=11,
                                 card_level=card_level)
            _arm(battle, 0, 'FireballSpell')
            princess = _tower(battle)
            before = princess.hp.hit_points
            battle.play_card(0, 'FireballSpell', PRINCESS[0], PRINCESS[1])
            for _ in range(100):
                battle.step()
                if not battle.projectiles:
                    break
            self.assertEqual(before - princess.hp.hit_points, tower)
            self.assertEqual(crown_tower_damage(-77, plain), tower)


# ---------------------------------------------------------------------------
# 4. Lifetime: mid-flight death, a miss, and the end of a roll.
# ---------------------------------------------------------------------------

class ProjectileLifetimeTest(unittest.TestCase):
    """What a projectile does when its world changes under it."""

    def test_a_shot_at_a_target_that_dies_mid_flight_expires_cleanly(self):
        battle = _new_battle('Musketeer', 'Knight')
        battle._spawn(0, 'Musketeer', GROUND[0], GROUND[1])
        target = _frozen(battle, 1, 'Knight', GROUND[0], GROUND[1] + 4000)
        bystander = _frozen(battle, 1, 'Knight', GROUND[0] + 2000,
                            GROUND[1] + 4000)
        attacker = _find(battle, 'Musketeer', 0)
        bystander_hp = bystander.hp.hit_points

        launch = None
        for _ in range(100):
            battle.step()
            if any(p.name == 'MusketeerProjectile' for p in battle.projectiles):
                launch = battle.tick
                break
        self.assertEqual(launch, 34)   # Musketeer load 300 (was 36)

        # Kill the target mid-flight with a tiny area hit (radius 100 so the
        # bystander 2,000 units away is untouched).
        battle.deal_area_damage(attacker, target.entity.x, target.entity.y,
                                100, 100000, 0, battle._new_id())
        self.assertTrue(target.dead)
        self.assertEqual(target.hp.hit_points, 0)

        expired = None
        for _ in range(100):
            battle.step()
            if not any(p.name == 'MusketeerProjectile'
                       for p in battle.projectiles):
                expired = battle.tick
                break
        self.assertEqual(expired, 37)                # its normal impact tick (was 39)
        self.assertEqual(target.hp.hit_points, 0)    # no second damage
        self.assertEqual(bystander.hp.hit_points, bystander_hp)

    def test_a_non_homing_shot_misses_a_target_that_moves(self):
        # The bomb's impact point is fixed at launch. Displacing the target
        # 3,000 units on the next tick puts it outside radius 1500 + its own
        # 500 collision radius, so the explosion deals nothing.
        battle = _new_battle('Bomber', 'Knight')
        battle._spawn(0, 'Bomber', GROUND[0], GROUND[1])
        target = _frozen(battle, 1, 'Knight', GROUND[0], GROUND[1] + 3000)
        before = target.hp.hit_points
        launched = False
        impact = None
        for _ in range(100):
            battle.step()
            live = [p for p in battle.projectiles
                    if p.name == 'BombSkeletonProjectile']
            if live and not launched:
                launched = True
                target.entity.x += 3000
            if launched and not live:
                impact = battle.tick
                break
        self.assertEqual(impact, 30)                 # unchanged aim tick
        self.assertEqual(target.hp.hit_points, before)

    def test_the_homing_arrow_tracks_the_same_displacement(self):
        battle = _new_battle('Archer', 'Knight')
        battle._spawn(0, 'Archer', GROUND[0], GROUND[1])
        target = _frozen(battle, 1, 'Knight', GROUND[0], GROUND[1] + 4000)
        before = target.hp.hit_points
        launched = False
        impact = None
        tracked = None
        for _ in range(100):
            battle.step()
            live = [p for p in battle.projectiles if p.name == 'ArcherArrow']
            if live and not launched:
                launched = True
                target.entity.x += 3000
            if live:
                tracked = (live[0].target_x, live[0].target_y)
            if launched and not live:
                impact = battle.tick
                break
        self.assertEqual(impact, 38)                 # 3000 extra at 600/tick
        self.assertEqual(before - target.hp.hit_points, 112)
        self.assertEqual(tracked, (target.entity.x, target.entity.y))

    def test_a_rolling_projectile_stops_at_its_range_and_spares_a_victim_beyond(self):
        battle = _new_battle('LogProjectileRolling', 'Knight')
        _arm(battle, 0, 'LogProjectileRolling')
        victim = _frozen(battle, 1, 'Knight', 3500, 17000)
        beyond = _frozen(battle, 1, 'Knight', 3500, 16000 + 10100 + 2000)
        victim_hp = victim.hp.hit_points
        beyond_hp = beyond.hp.hit_points
        battle.play_card(0, 'LogProjectileRolling', 3500, 16000)
        death = None
        for _ in range(200):
            battle.step()
            if not battle.projectiles:
                death = battle.tick
                break
        self.assertEqual(death, 51)
        self.assertEqual(victim_hp - victim.hp.hit_points, 268)
        self.assertEqual(beyond.hp.hit_points, beyond_hp)


if __name__ == "__main__":
    unittest.main()
