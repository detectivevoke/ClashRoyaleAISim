# Data conformance: the generated card_data_all.py must not silently drop a
# column the engine reads (or a column a faithful port needs), and the generator
# must not create rows whose cost is the 99 sentinel.
#
# The engine-read key lists below are pinned from a grep of
# `.get("<key>"` / `["<key>"]` in the engine modules (battle.py, battle_state.py,
# bridge.py). They are deliberately literal: adding an engine read without
# teaching the generator about it makes the capability test fail.
#
# Before the generator carried these columns the conformance test failed on:
#   cards:       crown_tower_damage_percent, spawn_radius
#   projectiles: radius_y, range (from projectile_range)
# plus the alias-cost assertions (FireballSpell / LogProjectileRolling == 99).

import glob
import json
import os
import sys
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.card_data_all import (
    CARDS, COST_NAME_COLLISIONS, PROJECTILES, SPAWN_ALL, SPELLS, cost, resolve,
)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SHIPPED = os.path.join(REPO, "src", "crsim", "data", "legacy")
TABLES = os.path.join(os.path.dirname(HERE), "data", "tables")

# --- engine read keys, pinned -------------------------------------------------
# Card rows. `is_building` is published only by crforge's own TOML tables, not by
# the client JSON, so the conformance comparison skips it (there is no JSON
# source) but the capability test still requires a generated row to carry it.
ENGINE_CARD_KEYS = (
    "area_damage_radius", "attacks_air", "attacks_ground", "collision_radius",
    "crown_tower_damage_percent", "damage", "death_damage",
    "death_damage_radius", "death_push_back", "death_spawn_character",
    "death_spawn_count", "death_spawn_deploy_time", "death_spawn_pushback",
    "death_spawn_radius", "deploy_time", "flying_height", "hit_speed",
    "hitpoints", "jump_height", "jump_speed", "kamikaze", "life_time",
    "load_time", "mass", "projectile", "range", "rarity", "sight_range",
    "spawn_angle_shift", "spawn_character", "spawn_interval", "spawn_number",
    "spawn_pathfind_speed", "spawn_pause_time", "spawn_pushback",
    "spawn_pushback_radius", "spawn_radius", "speed", "target_only_buildings",
)
# Projectile rows.
ENGINE_PROJECTILE_KEYS = (
    "aoe_to_air", "aoe_to_ground", "buff_time", "crown_tower_damage_percent",
    "damage", "damage_mode", "homing", "pushback", "radius", "radius_y",
    "range", "speed",
)
# Spell rows. `projectile` is rewritten by the generator for the castable card
# rows (Arrows, Log, RoyalDelivery) and deliberately withheld from the two raw
# rows listed in SPELL_DIVERGENCES.
ENGINE_SPELL_KEYS = (
    "buff", "buff_data", "buff_time", "crown_tower_damage_percent", "damage",
    "hit_speed", "hits_air", "hits_ground", "life_duration", "only_own_troops",
    "projectile", "radius", "rolling", "spawn_character", "spawn_initial_delay",
    "spawn_interval", "spawn_min_radius", "spawn_number", "speed", "waves",
)
# Keys the engine reads from a nested buff_data dict rather than the row top
# level. The generator carries buff_data whole, so these must be reachable.
ENGINE_BUFF_KEYS = (
    "building_damage_percent", "crown_tower_damage_percent",
    "damage_per_second", "hit_frequency", "hit_speed_multiplier",
    "push_speed_factor", "speed_multiplier",
)
# Keys read from the derived SPAWN_ALL formation dict, not from a stats row.
ENGINE_SPAWN_DICT_KEYS = ("children", "count", "delay")

# --- generator precedence -----------------------------------------------------
# The TOML tables are authoritative for these columns when they carry the row;
# the client JSON is the value crforge's older export carried. This mirrors the
# generator's FIELD_MAP, which overrides those keys after the JSON extraction.
FIELD_MAP = {
    "Hitpoints": "hitpoints", "Damage": "damage", "HitSpeed": "hit_speed",
    "LoadTime": "load_time", "Range": "range", "SightRange": "sight_range",
    "CollisionRadius": "collision_radius", "Speed": "speed",
    "DeployTime": "deploy_time", "LifeTime": "life_time", "Rarity": "rarity",
    "AttacksAir": "attacks_air", "AttacksGround": "attacks_ground",
    "FlyingHeight": "flying_height", "FlyDirectPaths": "fly_direct_paths",
    "SpawnPathfindSpeed": "spawn_pathfind_speed", "Projectile": "projectile",
    "DeathSpawnCount": "death_spawn_count",
    "DeathSpawnCharacter": "death_spawn_character",
    "SpawnInterval": "spawn_interval", "SpawnNumber": "spawn_number",
    "SpawnPauseTime": "spawn_pause_time", "SpawnCharacter": "spawn_character",
    "DeathSpawnRadius": "death_spawn_radius", "JumpHeight": "jump_height",
    "JumpSpeed": "jump_speed", "Mass": "mass", "IsBuilding": "is_building",
}
ROW_TO_TOML = {target: source for source, target in FIELD_MAP.items()}

# crforge's battle tables are authoritative for projectile columns; the client
# JSON is the fallback. Mirrors the generator's PROJECTILE_FIELD_MAP.
PROJECTILE_FIELD_MAP = {
    "Damage": "damage", "Rarity": "rarity", "Speed": "speed",
    "Radius": "radius", "RadiusY": "radius_y", "BuffTime": "buff_time",
    "Homing": "homing", "AoeToAir": "aoe_to_air",
    "AoeToGround": "aoe_to_ground",
    "CrownTowerDamagePercent": "crown_tower_damage_percent",
    "Pushback": "pushback", "PushbackAll": "pushback_all",
    "ProjectileRange": "projectile_range", "Gravity": "gravity",
    "OnlyEnemies": "only_enemies", "OnlyOwnTroops": "only_own_troops",
    "TargetBuff": "target_buff", "SpawnCharacter": "spawn_character",
    "SpawnCharacterCount": "spawn_character_count",
    "SpawnCharacterDeployTime": "spawn_character_deploy_time",
    "SpawnConstPriority": "spawn_const_priority",
    "SpawnProjectile": "spawn_projectile", "SpawnChain": "spawn_chain",
    "SpawnCount": "spawn_count", "SpawnRadius": "spawn_radius",
    "SpawnAxisX": "spawn_axis_x", "SpawnAxisY": "spawn_axis_y",
    "DeflectBehaviour": "deflect_behaviour", "DeflectRadius": "deflect_radius",
    "HideWhenDelayed": "hide_when_delayed",
    "ConstantHeight": "constant_height", "MinDistance": "min_distance",
    "ProjectileRadius": "projectile_radius",
    "ProjectileRadiusY": "projectile_radius_y",
    "ProjectileStartExtraRadius": "projectile_start_extra_radius",
    "ShakesTargets": "shakes_targets", "ShakesShooter": "shakes_shooter",
    "Scale": "scale", "ChainedHitCount": "chained_hit_count",
    "ChainedHitRadius": "chained_hit_radius",
    "HomingMinDistance": "homing_min_distance", "HomingTime": "homing_time",
    "Scatter": "scatter", "DragBackAsAttractor": "drag_back_as_attractor",
    "DragBackSpeed": "drag_back_speed", "DragMargin": "drag_margin",
    "DragSelfSpeed": "drag_self_speed", "CheckCollisions": "check_collisions",
    "RandomDelay": "random_delay",
    "ApplyBuffBeforeDamage": "apply_buff_before_damage",
    "use360Frames": "use360_frames",
}

# --- documented, asserted divergences ----------------------------------------
# The generator rewrites these on purpose; the tuple is
# (shipped JSON value, generated value).
PROJECTILE_DIVERGENCES = {
    ("FireballSpell", "crown_tower_damage_percent"): (-70, -77),
    # The 16.635.8 table carries no TargetBuff on the Fisherman's hook; the client
    # JSON's IceWizardSlowDown 2500 ms is an older revision (generate_card_data
    # TABLE_NO_BUFF_PROJECTILES).
    ("FishermanProjectile", "buff_time"): (2500, None),
}
# Rows whose generated values are curated: the TOML merge is skipped for them.
PROTECTED_PROJECTILES = {
    "FireballSpell", "IceSpiritsProjectile", "KingProjectile",
    "LogProjectileRolling", "SnowballSpell",
    "TowerCannonball", "TowerPrincessProjectile",
}
# Battle Healer's two heal areas take the 16.635.8 table's reach and heal (the
# real game's 25 / 50 per pulse at level 11, Battle Healer card page) over the
# older client JSON (generate_card_data.py, the Battle Healer block).
BUFF_DATA_DIVERGENCES = {
    ("BattleHealerHeal", "heal_per_second"): (48, 40),
    ("BattleHealerSpawnHeal", "heal_per_second"): (95, 79),
    # The Heal Spirit's impact area takes the 16.635.8 table's HealSpiritBuff
    # (157; 400 at level 11 in 4 pulses, the wiki's "400 (Healing)") over the
    # client JSON's 189 (generate_card_data.py, the Heal Spirit block; 2026-12-01).
    ("HealSpirit", "heal_per_second"): (189, 157),
}
SPELL_DIVERGENCES = {
    ("BattleHealerHeal", "radius"): (4000, 3000),
    ("BattleHealerSpawnHeal", "radius"): (2500, 3000),
    # Lightning must stay an instant area spell: its JSON points at the
    # LighningSpell projectile, but the engine's spell path would then fire a
    # projectile and lose the instant tower share.
    ("Lightning", "projectile"): ("LighningSpell", None),
    # RoyalDeliveryArea is the raw area row; the castable RoyalDelivery card row
    # carries the RoyalDeliveryProjectile instead.
    ("RoyalDeliveryArea", "projectile"): ("RoyalDeliveryProjectile", None),
    # Rage's cast hit (RageDamage) is pinned in REAL_GAME_SPELL_DIVERGENCES
    # below: the shipped AEO row (70 Common, -75) is the current real 179 / 45
    # at level 11, so main's 112 override is gone (data-shipped 2026-12-02).
}

# Real game > the 2023 client JSON (2026-12): the playable spell cards re-read
# their numbers from the shipped 16.635.8 AEO / BUFF / PROJECTILE tables
# (generate_card_data.py "Spell rows from the shipped tables", Common-rebased),
# and the Graveyard card plays AEO.Graveyard_rework. Each moved column is
# pinned (2023 JSON value, generated value).
REAL_GAME_SPELL_DIVERGENCES = {
    ("Rage", "buff_time"): (2000, 1000),
    ("Rage", "life_duration"): (6000, 4500),
    ("Freeze", "buff_time"): (4000, 3500),
    ("Freeze", "crown_tower_damage_percent"): (-70, -75),
    ("Freeze", "damage"): (72, 58),
    ("Freeze", "life_duration"): (4000, 3500),
    ("Lightning", "hit_speed"): (460, 500),
    ("Zap", "crown_tower_damage_percent"): (-70, -75),
    ("Graveyard", "life_duration"): (9500, 9000),
    ("Graveyard", "spawn_interval"): (500, 567),
    # 2026-12-01 (data-shipped): the internal area effects troops make read
    # their shipped AEO rows too (generate_card_data, internal AEO refresh).
    ('BarbarianRage', 'buff_time'): (2000, 1000),
    ('BarbarianRage', 'life_duration'): (6000, 5500),
    ('FreezeIceGolemite', 'buff_time'): (1500, 2500),
    ('IceWizardCold', 'buff_time'): (1000, 2500),
    ('IceWizardCold', 'damage'): (69, 33),
    ('SkeletonKingGraveyard', 'radius'): (4000, 3500),
    ('SkeletonKingGraveyard', 'spawn_min_radius'): (3000, 2500),
    ('ElectroWizardZap', 'damage'): (159, 75),
    ('ElectroWizardZap', 'radius'): (2500, 3000),
    ('BattleHealerHeal', 'radius'): (4000, 3000),
    ('RageDamage', 'crown_tower_damage_percent'): (-70, -75),
    ('RageDamage', 'damage'): (120, 70),
    ('BarbarianRageDamage', 'crown_tower_damage_percent'): (-70, -75),
    ('BarbarianRageDamage', 'damage'): (160, 70),
}
# The same for the buff_data sub-keys (shipped BUFF rows; rarity Common because
# the tables are Common-rebased).
REAL_GAME_BUFF_DIVERGENCES = {
    "Rage": {"rarity": ("Epic", "Common"), "speed_multiplier": (135, 130),
             "hit_speed_multiplier": (135, 130), "spawn_speed_multiplier": (135, 130)},
    "Freeze": {"rarity": ("Epic", "Common")},
    "Poison": {"rarity": ("Epic", "Common"), "damage_per_second": (57, 36),
               "crown_tower_damage_percent": (-70, -78)},
    "Tornado": {"rarity": ("Epic", "Common"), "damage_per_second": (106, 60),
                "hit_frequency": (500, 550), "crown_tower_damage_percent": (-83, -70)},
    "Earthquake": {"rarity": ("Rare", "Common"), "damage_per_second": (39, 32),
                   "crown_tower_damage_percent": (-35, -40)},
    "GlobalClone": {"rarity": ("Epic", "Common")},
    # 2026-12-01 (data-shipped): internal area effects' shipped BUFF rows.
    'BarbarianRage': {'hit_speed_multiplier': (135, 130), 'rarity': ('Epic', 'Common'), 'spawn_speed_multiplier': (135, 130), 'speed_multiplier': (135, 130)},
    'FreezeIceGolemite': {'hit_speed_multiplier': (-35, -30), 'rarity': ('Legendary', 'Common'), 'spawn_speed_multiplier': (-35, -30), 'speed_multiplier': (-35, -30)},
    'IceWizardCold': {'hit_speed_multiplier': (-35, -30), 'spawn_speed_multiplier': (-35, -30), 'speed_multiplier': (-35, -30)},
    'HealSpirit': {'heal_per_second': (189, 157), 'rarity': ('Rare', 'Common')},
    'BattleHealerHeal': {'heal_per_second': (48, 40), 'rarity': ('Rare', 'Common')},
    'SuperFreezeIceGolemite': {'rarity': ('Epic', 'Common')},
    'MegaDeflectBuff': {'rarity': ('Champion', 'Common')},
}
# Card columns the generator now reads from a shipped table the conformance
# TOML scan does not cover: SkeletonContainer's death damage is
# AEO.SkeletonBalloonExplosion (generate_card_data.py DEATH_DAMAGE_FROM_AEO).
REAL_GAME_CARD_DIVERGENCES = {
    ("SkeletonContainer", "death_damage"): (52, 64),
    # 2026-12-01: every death blast from its shipped AEO row (the 2023 JSON
    # value first); docs in generate_card_data DEATH_DAMAGE_FROM_AEO.
    ("Golem", "death_damage"): (140, 88),
    ("Golemite", "death_damage"): (62, 39),
    ("IceGolemite", "death_damage"): (40, 33),
    ("GiantSkeletonBomb", "death_damage"): (334, 269),
    ("BalloonBomb", "death_damage"): (150, 94),
    ("MightyMinerBomb", "death_damage"): (334, 130),
    ("BombTowerBomb", "death_damage"): (105, 87),
    # The recorded real games (docs/AI.md) and the shipped tables.
    ("GiantSkeletonBomb", "crown_tower_damage_percent"): (100, 0),
    ("Miner", "crown_tower_damage_percent"): (-75, -80),
    # The live cart breaks at half its hit points, with no death spawn (cannon_cart.toml).
    ("MovingCannon", "death_spawn_character"): ("BrokenCannon", None),
    ("MovingCannon", "death_spawn_count"): (1, 0),
}
# Projectile columns of the curated Hog-deck rows that card_data.py now lays
# over the shipped table values instead of the 2023 dump (9d8728b).
REAL_GAME_PROJECTILE_DIVERGENCES = {
    ("FireballSpell", "damage"): (325, 269),
    ("LogProjectileRolling", "damage"): (240, 105),
    ("LogProjectileRolling", "crown_tower_damage_percent"): (-80, -87),
    ("SnowballSpell", "damage"): (75, 70),
    ("SnowballSpell", "crown_tower_damage_percent"): (-70, -75),
    ("SnowballSpell", "buff_time"): (2500, 3000),
    ("IceSpiritsProjectile", "buff_time"): (1200, 1100),
}

# --- pinned body-resolution inconsistencies ----------------------------------
# These two cards resolve through ALIASES to a shipped body row whose targeting
# differs from the card's own JSON row. Both aliases come straight from the
# card catalogue's summonCharacterData:
#   RamRider   card JSON: attacks_air=True, target_only_troops=True;
#              summon body Ram: target_only_buildings=True and spawn_attach=True
#              with RamRider as its attached child. The engine has no attach
#              path yet, so playing the card deploys the Ram body alone.
#   GoblinHut  card JSON is the legacy row (range=0, attacks_air=False);
#              summon body GoblinHut_Rework (from the rework TOML table) is the
#              ranged air-capable building that actually deploys.
# The data is internally inconsistent (card row vs summon body); the correct
# body row is the one the catalogue names, so the mapping is not changed.
PINNED_BODY_INCONSISTENCIES = {
    "RamRider": {
        "body": "Ram",
        "row": {"attacks_air": True, "target_only_troops": True,
                "target_only_buildings": False},
        "body_values": {"attacks_air": False, "target_only_troops": False,
                        "target_only_buildings": True, "spawn_attach": True},
    },
    "GoblinHut": {
        "body": "GoblinHut_Rework",
        "row": {"attacks_air": False, "range": 0},
        "body_values": {"attacks_air": True, "range": 6000},
    },
}


def _load(name):
    with open(os.path.join(SHIPPED, name), encoding="utf-8") as stream:
        return json.load(stream)


def _card_rows():
    return _load("cards_stats_characters.json") + _load("cards_stats_building.json")


def _toml_cards():
    entries = {}
    for path in sorted(glob.glob(os.path.join(TABLES, "*.toml"))):
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        for kind, rows in document.items():
            if kind not in ("CHARACTER", "BUILDING") or not isinstance(rows, dict):
                continue
            for name, values in rows.items():
                if isinstance(values, dict) and "Hitpoints" in values:
                    entries[name] = values
    return entries


TOML_CARDS = _toml_cards()


def _toml_projectiles():
    entries = {}
    for path in sorted(glob.glob(os.path.join(TABLES, "*.toml"))):
        with open(path, "rb") as stream:
            rows = tomllib.load(stream).get("PROJECTILE", {})
        if not isinstance(rows, dict):
            continue
        for name, values in rows.items():
            if isinstance(values, dict):
                entries.setdefault(name, {}).update(values)
    return entries


TOML_PROJECTILES = _toml_projectiles()


def _nonblank(value):
    return value not in (None, 0, False, "")


class CardColumnConformanceTest(unittest.TestCase):
    def test_every_engine_column_survives_from_json_or_toml(self):
        failures = []
        for row in _card_rows():
            name = row.get("name")
            if not name:
                continue
            generated = CARDS.get(name)
            if generated is None:
                failures.append("%s: no generated row" % name)
                continue
            toml_row = TOML_CARDS.get(name, {})
            for key in ENGINE_CARD_KEYS:
                value = row.get(key)
                if not _nonblank(value):
                    continue
                divergence = REAL_GAME_CARD_DIVERGENCES.get((name, key))
                if divergence is not None:
                    self.assertEqual((value, generated.get(key)), divergence, (name, key))
                    continue
                if generated.get(key) == value:
                    continue
                # The TOML table wins for its mapped columns; accept the
                # generated row when it carries that authoritative value.
                source = ROW_TO_TOML.get(key)
                if source in toml_row and generated.get(key) == toml_row[source]:
                    continue
                failures.append("%s.%s: json=%r generated=%r" % (name, key, value,
                                                                 generated.get(key)))
        self.assertEqual(failures, [], "\n".join(failures[:40]))

    def test_building_table_rows_carry_is_building(self):
        building_names = {row["name"] for row in _load("cards_stats_building.json")
                          if row.get("name")}
        for name in building_names:
            self.assertIs(CARDS[name].get("is_building"), True, name)
        for name in ("Cannon", "Tesla", "Xbow", "GoblinHut_Rework"):
            self.assertIs(CARDS[name].get("is_building"), True, name)
        for name in ("Knight", "Musketeer", "HogRider"):
            self.assertIsNot(CARDS[name].get("is_building"), True, name)

    def test_target_only_troops_survives_for_every_row_that_publishes_it(self):
        seen = 0
        for row in _card_rows():
            name = row.get("name")
            if not name or row.get("target_only_troops") is not True:
                continue
            seen += 1
            self.assertIs(CARDS[name].get("target_only_troops"), True, name)
        self.assertGreater(seen, 0)

    def test_pinned_body_resolution_inconsistencies(self):
        for card, expectation in PINNED_BODY_INCONSISTENCIES.items():
            self.assertEqual(resolve(card), expectation["body"], card)
            row = CARDS[card]
            body = CARDS[expectation["body"]]
            for key, value in expectation["row"].items():
                self.assertEqual(row.get(key), value, (card, key))
            for key, value in expectation["body_values"].items():
                self.assertEqual(body.get(key), value, (expectation["body"], key))


class ProjectileColumnConformanceTest(unittest.TestCase):
    def test_every_engine_column_survives_from_json_or_toml(self):
        failures = []
        for row in _load("cards_stats_projectile.json"):
            name = row.get("name")
            if not name:
                continue
            if name not in PROJECTILES:
                failures.append("%s: no generated projectile" % name)
                continue
            generated = PROJECTILES[name]
            toml_row = TOML_PROJECTILES.get(name, {})
            for key in ENGINE_PROJECTILE_KEYS:
                if key == "range":
                    continue  # no JSON/Toml row-level `range`; checked below
                value = row.get(key)
                if not _nonblank(value):
                    continue
                divergence = (PROJECTILE_DIVERGENCES.get((name, key))
                              or REAL_GAME_PROJECTILE_DIVERGENCES.get((name, key)))
                if divergence is not None:
                    self.assertEqual(value, divergence[0], (name, key, "json"))
                    self.assertEqual(generated.get(key), divergence[1], (name, key))
                    continue
                # crforge's battle table wins over the client value, except for
                # the curated rows the engine/tests pin.
                source = next((src for src, dst in PROJECTILE_FIELD_MAP.items()
                               if dst == key), None)
                if name in PROTECTED_PROJECTILES:
                    expected = value
                else:
                    expected = toml_row[source] if source in toml_row else value
                if generated.get(key) != expected:
                    failures.append("%s.%s: expected=%r generated=%r"
                                    % (name, key, expected, generated.get(key)))
        self.assertEqual(failures, [], "\n".join(failures[:40]))

    def test_every_toml_projectile_column_is_authoritative(self):
        failures = []
        for name in sorted(TOML_PROJECTILES):
            if name in PROTECTED_PROJECTILES:
                continue
            generated = PROJECTILES.get(name)
            if generated is None:
                failures.append("%s: no generated projectile row" % name)
                continue
            for source, target in PROJECTILE_FIELD_MAP.items():
                toml_row = TOML_PROJECTILES[name]
                if source not in toml_row:
                    continue
                if (name, target) in PROJECTILE_DIVERGENCES:
                    continue
                if generated.get(target) != toml_row[source]:
                    failures.append("%s.%s: toml=%r generated=%r"
                                    % (name, target, toml_row[source],
                                       generated.get(target)))
            # ProjectileRange is published under a different client column.
            if "ProjectileRange" in TOML_PROJECTILES[name]:
                self.assertEqual(generated.get("range"),
                                 TOML_PROJECTILES[name]["ProjectileRange"], name)
        self.assertEqual(failures, [], "\n".join(failures[:40]))

    def test_lava_hound_projectile_uses_the_battle_table(self):
        row = PROJECTILES["LavaHoundProjectile"]
        self.assertEqual(row["damage"], 28)
        self.assertEqual(row["rarity"], "Common")
        self.assertEqual(row["speed"], 400)
        self.assertIs(row["homing"], True)

    def test_projectile_range_is_aliased_to_range(self):
        for row in _load("cards_stats_projectile.json"):
            if not _nonblank(row.get("projectile_range")):
                continue
            generated = PROJECTILES[row["name"]]
            expected = TOML_PROJECTILES.get(row["name"], {}).get(
                "ProjectileRange", row["projectile_range"])
            self.assertEqual(generated.get("range"), expected, row["name"])


class SpellColumnConformanceTest(unittest.TestCase):
    def test_every_engine_column_survives_from_json(self):
        failures = []
        for row in _load("cards_stats_spell.json"):
            name = row.get("name")
            if not name:
                continue
            if name not in SPELLS:
                failures.append("%s: no generated spell" % name)
                continue
            generated = SPELLS[name]
            for key in ENGINE_SPELL_KEYS:
                value = row.get(key)
                if not _nonblank(value):
                    continue
                divergence = (SPELL_DIVERGENCES.get((name, key))
                              or REAL_GAME_SPELL_DIVERGENCES.get((name, key)))
                if divergence is not None:
                    self.assertEqual(value, divergence[0], (name, key, "json"))
                    self.assertEqual(generated.get(key), divergence[1], (name, key))
                    continue
                if key == "buff_data" and name in REAL_GAME_BUFF_DIVERGENCES:
                    moved = {sub: (value.get(sub), generated[key].get(sub))
                             for sub in set(value) | set(generated[key])
                             if value.get(sub) != generated[key].get(sub)}
                    self.assertEqual(moved, REAL_GAME_BUFF_DIVERGENCES[name], name)
                    continue
                if key == "buff_data" and isinstance(value, dict):
                    value = dict(value)
                    for (row_name, buff_key), (json_value, table_value) in (
                            BUFF_DATA_DIVERGENCES.items()):
                        if row_name == name:
                            self.assertEqual(value.get(buff_key), json_value,
                                             (name, buff_key, "json"))
                            value[buff_key] = table_value
                if generated.get(key) != value:
                    failures.append("%s.%s: json=%r generated=%r"
                                    % (name, key, value, generated.get(key)))
        self.assertEqual(failures, [], "\n".join(failures[:40]))


class EngineKeyCapabilityTest(unittest.TestCase):
    def _assert_reachable(self, label, keys, rows):
        missing = [key for key in keys if not any(key in row for row in rows.values())]
        self.assertEqual(missing, [], "%s: no generated row carries %s"
                         % (label, missing))

    def test_every_engine_read_key_is_generated(self):
        self._assert_reachable("cards", ENGINE_CARD_KEYS, CARDS)
        self._assert_reachable("projectiles", ENGINE_PROJECTILE_KEYS, PROJECTILES)
        self._assert_reachable("spells", ENGINE_SPELL_KEYS, SPELLS)
        # is_building has no client JSON column but the TOML precedence copies it.
        self.assertTrue(any("is_building" in row for row in CARDS.values()))
        # Generator-derived keys the engine reads.
        for key in ("damage_mode",):
            self.assertTrue(any(key in row for row in PROJECTILES.values()), key)
        for key in ("rolling", "waves"):
            self.assertTrue(any(key in row for row in SPELLS.values()), key)

    def test_nested_buff_and_spawn_dict_keys_are_reachable(self):
        buff = {}
        for row in SPELLS.values():
            buff.update(row.get("buff_data") or {})
        missing = [key for key in ENGINE_BUFF_KEYS if key not in buff]
        self.assertEqual(missing, [], missing)
        if SPAWN_ALL:
            sample = next(iter(SPAWN_ALL.values()))
            for key in ENGINE_SPAWN_DICT_KEYS:
                self.assertIn(key, sample)


class CostResolutionTest(unittest.TestCase):
    def _shipped_cards(self):
        gamedata = _load("gamedata.json")
        items = list(gamedata["items"]["spells"])
        items += _load("cards.json")["items"]
        return [card for card in items
                if card.get("name") and card.get("manaCost") is not None]

    def test_alias_rows_answer_the_card_cost(self):
        self.assertEqual(cost("FireballSpell"), 4)
        self.assertEqual(cost("LogProjectileRolling"), 2)
        self.assertEqual(cost("Log"), 2)
        self.assertEqual(cost("Fireball"), 4)
        # A row's own name must beat another row's englishName: both Lightning
        # (6) and GlobalLightning (display name "Lightning", 1) are shipped.
        self.assertEqual(cost("Lightning"), 6)
        self.assertEqual(cost("GlobalLightning"), 1)
        self.assertEqual(cost("Zap"), 2)
        self.assertEqual(cost("Miner"), 3)
        self.assertEqual(cost("Knight"), 3)
        self.assertIn(("Lightning", "GlobalLightning", 6, 1),
                      COST_NAME_COLLISIONS)

    def test_every_row_reachable_from_a_shipped_card_has_a_cost(self):
        cards = self._shipped_cards()
        reachable = set()
        for card in cards:
            for key in ("name", "englishName"):
                label = card.get(key)
                if not label:
                    continue
                reachable.add(label)
                reachable.add(resolve(label))
            projectile = (card.get("projectileData") or {}).get("name")
            if projectile:
                reachable.add(projectile)
            for key in ("summonCharacterData", "summonCharacterSecondData"):
                child = (card.get(key) or {}).get("name")
                if child:
                    reachable.add(child)
                    reachable.add(resolve(child))
            spawn = SPAWN_ALL.get(card["name"])
            if spawn:
                for child, _, _ in spawn["children"]:
                    reachable.add(child)
                    reachable.add(resolve(child))
        # Rows a shipped card leaves behind are reachable too.
        for name in list(reachable):
            if not name or name not in CARDS:
                continue
            row = CARDS[name]
            for key in ("spawn_character", "spawn_pathfind_morph",
                        "death_spawn_character"):
                child = row.get(key)
                if child:
                    reachable.add(child)
                    reachable.add(resolve(child))
        unresolved = sorted(name for name in reachable
                            if name and cost(name) == 99)
        self.assertEqual(unresolved, [], unresolved)
        for card in cards:
            self.assertNotEqual(cost(card["name"]), 99, card["name"])
            self.assertNotEqual(cost(resolve(card["name"])), 99,
                                resolve(card["name"]))


if __name__ == "__main__":
    unittest.main()
