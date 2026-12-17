# The curated Hog Cycle 2.8 deck rows (crforge's own selection).
# Base stats are level-1 entries; level N uses crsim.scaling on the base.
#
# Refreshed 2026-12 from the shipped tables (src/crsim/data/tables, live
# 16.635.8; real game > crforge): these rows were the 2023-10-18 dump and
# shadowed the live columns - Skeleton 1.0 s / 500 ms (live 1.1 s / 600 ms),
# Cannon 0.9 s / 0 (1.0 s / 100 ms), Musketeer load 200 (300), Ice Spirits 90 HP
# (84), FireballSpell 325 Rare (269 Common), LogProjectileRolling 240 Legendary
# -80% (105 Common -87%), and HogRider had no jump_enabled (live JumpEnabled =
# true), so a freshly placed Hog Rider could not jump the river. Every other
# column was already equal to the table.
# HogRider 663 / 124 and Musketeer 282 / MusketeerProjectile 85 are the table's Common
# rows. Recorded real games of this version, level 16 (docs/AI.md): the Hog
# takes 507 off a tower (587 times, 508 once), the Musketeer 347 (122 times, 349 once);
# the older 800 / 150 and 340 / 103 on the Rare curve gave 508 and 349.
# Kept on purpose, because the documented real number agrees with it and not with the
# table: TowerCannonball 83 (wiki Cannon 212 at level 11; the table's 79 gives 202). The *_per_level arrays are the Common
# curve of the row's base (scaling.scale), kept for the tests that read them.
CARDS = {
    'HogRider': {'rarity': 'Common', 'sight_range': 9500, 'deploy_time': 1000, 'speed': 120, 'jump_height': 4000, 'jump_speed': 160, 'hitpoints': 663, 'hit_speed': 1600, 'load_time': 1000, 'damage': 124, 'range': 800, 'attacks_ground': True, 'attacks_air': False, 'target_only_buildings': True, 'life_time': 0, 'area_damage_radius': 0, 'hitpoints_per_level': [663, 729, 802, 881, 967, 1060, 1166, 1279, 1405, 1544, 1697, 1863, 2048, 2247, 2466, 2711, 2983, 3281, 3613], 'damage_per_level': [124, 136, 150, 164, 181, 198, 218, 239, 262, 288, 317, 348, 383, 420, 461, 507, 558, 613, 675], 'collision_radius': 600, 'mass': 4, 'jump_enabled': True},
    'Knight': {'rarity': 'Common', 'sight_range': 5500, 'deploy_time': 1000, 'speed': 60, 'hitpoints': 690, 'hit_speed': 1200, 'load_time': 700, 'damage': 79, 'range': 1200, 'attacks_ground': True, 'attacks_air': False, 'target_only_buildings': False, 'life_time': 0, 'area_damage_radius': 0, 'hitpoints_per_level': [690, 759, 834, 917, 1007, 1104, 1214, 1331, 1462, 1607, 1766, 1938, 2132, 2339, 2566, 2822, 3105, 3415, 3760], 'damage_per_level': [79, 86, 95, 105, 115, 126, 139, 152, 167, 184, 202, 221, 244, 267, 293, 323, 355, 391, 430], 'collision_radius': 500, 'mass': 6},
    'Musketeer': {'rarity': 'Common', 'sight_range': 6000, 'deploy_time': 1000, 'speed': 60, 'hitpoints': 282, 'hit_speed': 1000, 'load_time': 300, 'damage': 0, 'range': 6000, 'attacks_ground': True, 'attacks_air': True, 'target_only_buildings': False, 'life_time': 0, 'projectile': 'MusketeerProjectile', 'area_damage_radius': 0, 'hitpoints_per_level': [282, 310, 341, 375, 411, 451, 496, 544, 597, 657, 721, 792, 871, 955, 1049, 1153, 1269, 1395, 1536], 'collision_radius': 500, 'mass': 5},
    'IceSpirits': {'rarity': 'Common', 'sight_range': 5500, 'deploy_time': 1000, 'speed': 120, 'kamikaze': True, 'hitpoints': 84, 'hit_speed': 300, 'load_time': 100, 'damage': 0, 'range': 2500, 'attacks_ground': True, 'attacks_air': True, 'target_only_buildings': False, 'life_time': 0, 'projectile': 'IceSpiritsProjectile', 'area_damage_radius': 0, 'hitpoints_per_level': [84, 92, 101, 111, 122, 134, 147, 162, 178, 195, 215, 236, 259, 284, 312, 343, 378, 415, 457], 'collision_radius': 400, 'mass': 1},
    'Skeleton': {'rarity': 'Common', 'sight_range': 5500, 'deploy_time': 1000, 'speed': 90, 'hitpoints': 32, 'hit_speed': 1100, 'load_time': 600, 'damage': 32, 'range': 500, 'attacks_ground': True, 'attacks_air': False, 'target_only_buildings': False, 'life_time': 0, 'area_damage_radius': 0, 'hitpoints_per_level': [32, 35, 38, 42, 46, 51, 56, 61, 67, 74, 81, 89, 98, 108, 119, 130, 144, 158, 174], 'damage_per_level': [32, 35, 38, 42, 46, 51, 56, 61, 67, 74, 81, 89, 98, 108, 119, 130, 144, 158, 174], 'collision_radius': 500, 'mass': 1},
    'Cannon': {'rarity': 'Common', 'sight_range': 5500, 'deploy_time': 1000, 'speed': 0, 'hitpoints': 322, 'hit_speed': 1000, 'load_time': 100, 'damage': 0, 'range': 5500, 'attacks_ground': True, 'attacks_air': False, 'target_only_buildings': False, 'life_time': 30000, 'projectile': 'TowerCannonball', 'area_damage_radius': 0, 'hitpoints_per_level': [322, 354, 389, 428, 470, 515, 566, 621, 682, 750, 824, 904, 994, 1091, 1197, 1316, 1449, 1593, 1754], 'collision_radius': 600, 'mass': 0},
    'FireballSpell': {'rarity': 'Common', 'speed': 600, 'damage': 269, 'damage_per_level': [269, 295, 325, 357, 392, 430, 473, 519, 570, 626, 688, 755, 831, 911, 1000, 1100, 1210, 1331, 1466]},
    'LogProjectileRolling': {'rarity': 'Common', 'speed': 200, 'damage': 105, 'damage_per_level': [105, 115, 127, 139, 153, 168, 184, 202, 222, 244, 268, 295, 324, 355, 390, 429, 472, 519, 572]},
    'PrincessTower': {'rarity': 'Common', 'sight_range': 7500, 'deploy_time': 0, 'speed': 0, 'hitpoints': 1400, 'hit_speed': 800, 'load_time': 0, 'damage': 0, 'range': 7500, 'attacks_ground': True, 'attacks_air': True, 'target_only_buildings': False, 'life_time': 0, 'projectile': 'TowerPrincessProjectile', 'area_damage_radius': 0, 'hitpoints_per_level': [1400, 1540, 1694, 1862, 2044, 2240, 2464, 2702, 2968, 3262, 3052, 3934, 4326, 4746, 5208, 5726, 6300, 6930, 7630], 'collision_radius': 1000, 'mass': 0},
    'KingTower': {'rarity': 'Common', 'sight_range': 7000, 'deploy_time': 0, 'speed': 0, 'hitpoints': 2400, 'hit_speed': 1000, 'load_time': 500, 'damage': 0, 'range': 7000, 'attacks_ground': True, 'attacks_air': True, 'target_only_buildings': False, 'life_time': 0, 'projectile': 'KingProjectile', 'area_damage_radius': 0, 'hitpoints_per_level': [2400, 2640, 2904, 3192, 3504, 3840, 4224, 4632, 5088, 5592, 4824, 6744, 7416, 8136, 8928, 9816, 10800, 11880, 13080], 'collision_radius': 1400, 'mass': 0},
}

PROJECTILES = {
    'MusketeerProjectile': {'rarity': 'Common', 'speed': 1000, 'damage': 85, 'damage_per_level': [85, 93, 102, 113, 124, 136, 149, 164, 180, 198, 217, 238, 262, 288, 316, 347, 382, 420, 463], 'aoe_to_air': False, 'aoe_to_ground': False, 'homing': True},
    'TowerCannonball': {'speed': 1000, 'damage': 83, 'damage_per_level': [83, 91, 100, 110, 121, 132, 146, 160, 175, 193, 212, 233, 256, 281, 308, 339, 373, 410, 452], 'aoe_to_air': False, 'aoe_to_ground': False, 'homing': True},
    'TowerPrincessProjectile': {'speed': 600, 'damage': 50, 'damage_per_level': [50, 55, 60, 66, 73, 80, 88, 96, 106, 116, 109, 140, 154, 169, 186, 204, 225, 247, 272], 'aoe_to_air': False, 'aoe_to_ground': False, 'homing': True, 'gravity': 60},
    'KingProjectile': {'speed': 1000, 'damage': 50, 'damage_per_level': [50, 55, 60, 66, 73, 80, 88, 96, 106, 116, 109, 140, 154, 169, 186, 204, 225, 247, 272], 'aoe_to_air': False, 'aoe_to_ground': False, 'homing': True, 'gravity': 50},
    'FireballSpell': {'speed': 600, 'damage': 269, 'radius': 2500, 'pushback': 1000, 'crown_tower_damage_percent': -77, 'damage_per_level': [269, 295, 325, 357, 392, 430, 473, 519, 570, 626, 688, 755, 831, 911, 1000, 1100, 1210, 1331, 1466], 'aoe_to_air': True, 'aoe_to_ground': True, 'homing': False, 'gravity': 50, 'rarity': 'Common'},
    'IceSpiritsProjectile': {'speed': 400, 'damage': 43, 'radius': 1500, 'buff_time': 1100, 'damage_per_level': [43, 47, 52, 57, 62, 68, 75, 82, 91, 100, 110, 120, 132, 145, 159, 175, 193, 212, 234], 'aoe_to_air': True, 'aoe_to_ground': True, 'homing': True, 'gravity': 400, 'rarity': 'Common'},
    'LogProjectileRolling': {'speed': 200, 'damage': 105, 'radius': 1950, 'radius_y': 600, 'range': 10100, 'pushback': 700, 'crown_tower_damage_percent': -87, 'damage_per_level': [105, 115, 127, 139, 153, 168, 184, 202, 222, 244, 268, 295, 324, 355, 390, 429, 472, 519, 572], 'aoe_to_air': False, 'aoe_to_ground': True, 'homing': False, 'rarity': 'Common'},
}

COST = {
    'HogRider': 4,
    'Knight': 3,
    'Musketeer': 4,
    'IceSpirits': 1,
    'Skeleton': 1,
    'Cannon': 3,
    'FireballSpell': 4,
    'LogProjectileRolling': 2,
}

SPAWN = {
    'HogRider': {'count': 1, 'radius': 0, 'delay': 0},
    'Knight': {'count': 1, 'radius': 0, 'delay': 0},
    'Musketeer': {'count': 1, 'radius': 0, 'delay': 0},
    'IceSpirits': {'count': 1, 'radius': 0, 'delay': 0},
    # 500, the same as SPAWN_ALL['Skeletons'] (16.635.8 and its recordings; the
    # wiki's 530 is superseded: docs/REAL_GAME_STATS.md "Skeletons summon radius").
    'Skeleton': {'count': 3, 'radius': 500, 'delay': 0},
    'Cannon': {'count': 1, 'radius': 0, 'delay': 0},
}
