"""Compare the engine's card stats with the real game's.

Loads the checked-in real-game snapshot (src/crsim/data/real_game/real_game_stats.json,
built by tools/real_stats_snapshot.py from the Fandom wiki and RoyaleAPI's
cr-api-data) and prints every field where the engine disagrees with the real game,
with the most likely cause.

Engine side: computed exactly as the engine does it. A card is played by its client
card key (``GoblinGang``, ``SkeletonArmy``, ``Lightning``); ``Battle.play_card``
resolves it to a row (``card_data_all.resolve``, spells by ``SPELL_CARDS``), the body
is the formation's first child, its stats are ``card_data.CARDS[body]`` (the curated
crforge rows) or ``card_data_all.CARDS[row]``, scaled by ``battle._rarity`` through
``scaling.scale``. A ranged unit's damage is its projectile's; a spell's is the
spell or projectile row the cast path reads.

Real side, per field, by precedence:
  1. a Version History balance change newer than both wiki pages (absolute value);
  2. level-11 hit points / damage / hit speed / cost / count: the wiki ``Cards``
     comparison table (shield subtracted from "Base+Shield", multi-wave spells
     divided by their wave count), else the card page's level-11 ``#vardefine``;
  3. other attributes: the card page's attribute table.
Levels 14-16 are derived from the real level-11 value with the real rarity
multipliers (round(v11 * m[L] / m[11])), so they carry a +-0.6% margin.

Cause column. For each mismatch the same field is also read from
  * the shipped tables in src/crsim/data/tables (crforge's TOML of the current
    client, the "16.635.8" data; every row re-based to the Common curve), and
  * cr-api-data's 2023-10-18 client dump (the same data src/clasher_new/*.json and
    the curated src/crsim/card_data.py were generated from),
and classified as:
  stale_2023      engine == 2023 dump != shipped table: a curated/clasher_new row
                  (crforge override or JSON fallback) shadows the current table;
  override        engine != shipped table and != 2023: generator/crforge override;
  table_agrees    engine == shipped table: the shipped client data itself differs
                  from the wiki (wiki lag, a wiki display convention, or a balance
                  change after the table was cut);
  no_table_row    the shipped tables have no row for the body;
  mapping         formation / name / missing-card problems;
  rarity_label    the scaling rarity differs from the card's (values may still agree);
  spell_rarity    a spell scaled with the Common table (spell rows carry no rarity, so
                  battle._rarity falls back to Common) although the card is not Common;
  spell_row       a spell mismatch with the right rarity (row, wave or share differs).

    python tools/real_stats_check.py                 # every mismatch, grouped by card
    python tools/real_stats_check.py --summary       # counts only
    python tools/real_stats_check.py --markdown      # the per-card table for the doc
    python tools/real_stats_check.py --json OUT      # machine-readable mismatch list
    python tools/real_stats_check.py --table-sweep   # engine rows vs the shipped tables
    python tools/real_stats_check.py Knight "Hog Rider"

Exit status is 0; this is an audit, not a gate.
"""

import argparse
import glob
import json
import os
import re
import sys
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim import battle  # noqa: E402
from crsim import card_data  # noqa: E402
from crsim import card_data_all as cda  # noqa: E402
from crsim.combat import crown_tower_damage  # noqa: E402
from crsim.scaling import COMMON, EPIC, LEGENDARY, RARE, CHAMPION, PackedLevel, STANDARD, scale  # noqa: E402

SNAPSHOT = os.path.join(ROOT, "src", "crsim", "data", "real_game", "real_game_stats.json")
TABLES = os.path.join(ROOT, "src", "crsim", "data", "tables", "*.toml")
LEVELS = (11, 14, 15, 16)
FIRST_LEVEL = {"Common": 1, "Rare": 3, "Epic": 6, "Legendary": 9, "Champion": 11}
RARITY_TABLES = {"Common": COMMON, "Rare": RARE, "Epic": EPIC, "Legendary": LEGENDARY,
                 "Champion": CHAMPION}

T, B, S, TOWER = "troop", "building", "spell", "tower"
# Wiki title -> (client card key the engine is played with, client body row, kind).
CARD_MAP = {
    "Archer Queen": ("ArcherQueen", "ArcherQueen", T),
    "Archers": ("Archer", "Archer", T),
    "Arrows": ("Arrows", "Arrows", S),
    "Baby Dragon": ("BabyDragon", "BabyDragon", T),
    "Balloon": ("Balloon", "Balloon", T),
    "Bandit": ("Assassin", "Assassin", T),
    "Barbarian Barrel": ("BarbLog", "BarbLog", S),
    "Barbarian Hut": ("BarbarianHut", "BarbarianHut", B),
    "Barbarian Launcher": ("BarbarianLauncher", "BarbarianLauncher", B),
    "Barbarians": ("Barbarians", "Barbarian", T),
    "Bats": ("Bats", "Bat", T),
    "Battle Healer": ("BattleHealer", "BattleHealer", T),
    "Battle Ram": ("BattleRam", "BattleRam", T),
    "Berserker": ("Berserker", "Berserker", T),
    "Bomb Tower": ("BombTower", "BombTower", B),
    "Bomber": ("Bomber", "Bomber", T),
    "Boss Bandit": ("BossBandit", "BossBandit", T),
    "Bowler": ("Bowler", "Bowler", T),
    "Cannon": ("Cannon", "Cannon", B),
    "Cannon Cart": ("MovingCannon", "MovingCannon", T),
    "Clone": ("Clone", "Clone", S),
    "Dark Prince": ("DarkPrince", "DarkPrince", T),
    "Dart Goblin": ("BlowdartGoblin", "BlowdartGoblin", T),
    "Earthquake": ("Earthquake", "Earthquake", S),
    "Electro Dragon": ("ElectroDragon", "ElectroDragon", T),
    "Electro Giant": ("ElectroGiant", "ElectroGiant", T),
    "Electro Spirit": ("ElectroSpirit", "ElectroSpirit", T),
    "Electro Wizard": ("ElectroWizard", "ElectroWizard", T),
    "Elite Barbarians": ("AngryBarbarians", "AngryBarbarian", T),
    "Elixir Collector": ("ElixirCollector", "ElixirCollector", B),
    "Elixir Golem": ("ElixirGolem", "ElixirGolem1", T),
    "Executioner": ("AxeMan", "AxeMan", T),
    "Fire Spirit": ("FireSpirits", "FireSpirits", T),
    "Fireball": ("Fireball", "Fireball", S),
    "Firecracker": ("Firecracker", "Firecracker", T),
    "Fisherman": ("Fisherman", "Fisherman", T),
    "Flying Machine": ("DartBarrell", "DartBarrell", T),
    "Freeze": ("Freeze", "Freeze", S),
    "Furnace": ("Furnace", "Furnace_rework", T),
    "Giant": ("Giant", "Giant", T),
    "Giant Skeleton": ("GiantSkeleton", "GiantSkeleton", T),
    "Giant Snowball": ("Snowball", "Snowball", S),
    "Goblin Barrel": ("GoblinBarrel", "GoblinBarrel", S),
    "Goblin Cage": ("GoblinCage", "GoblinCage", B),
    "Goblin Curse": ("GoblinCurse", "GoblinCurse", S),
    "Goblin Demolisher": ("GoblinDemolisher", "GoblinDemolisher", T),
    "Goblin Drill": ("GoblinDrill", "GoblinDrill", B),
    "Goblin Gang": ("GoblinGang", "Goblin", T),
    "Goblin Giant": ("GoblinGiant", "GoblinGiant", T),
    "Goblin Hut": ("GoblinHut", "GoblinHut", B),
    "Goblin Machine": ("GoblinMachine", "GoblinMachine", T),
    "Goblins": ("Goblins", "Goblin", T),
    "Goblinstein": ("Goblinstein", "Goblinstein", T),
    "Golden Knight": ("GoldenKnight", "GoldenKnight", T),
    "Golem": ("Golem", "Golem", T),
    "Graveyard": ("Graveyard", "Graveyard", S),
    "Guards": ("SkeletonWarriors", "SkeletonWarrior", T),
    "Heal Spirit": ("Heal", "HealSpirit", T),
    "Hog Rider": ("HogRider", "HogRider", T),
    "Hunter": ("Hunter", "Hunter", T),
    "Ice Golem": ("IceGolemite", "IceGolemite", T),
    "Ice Spirit": ("IceSpirits", "IceSpirits", T),
    "Ice Wizard": ("IceWizard", "IceWizard", T),
    "Inferno Dragon": ("InfernoDragon", "InfernoDragon", T),
    "Inferno Tower": ("InfernoTower", "InfernoTower", B),
    "Knight": ("Knight", "Knight", T),
    "Lava Hound": ("LavaHound", "LavaHound", T),
    "Lightning": ("Lightning", "Lightning", S),
    "Little Prince": ("LittlePrince", "LittlePrince", T),
    "Lumberjack": ("RageBarbarian", "RageBarbarian", T),
    "Magic Archer": ("EliteArcher", "EliteArcher", T),
    "Mega Knight": ("MegaKnight", "MegaKnight", T),
    "Mega Minion": ("MegaMinion", "MegaMinion", T),
    "Mighty Miner": ("MightyMiner", "MightyMiner", T),
    "Miner": ("Miner", "Miner", T),
    "Mini P.E.K.K.A.": ("MiniPekka", "MiniPekka", T),
    "Minion Giant": ("MinionGiant", "MinionGiant", T),
    "Minion Horde": ("MinionHorde", "Minion", T),
    "Minions": ("Minions", "Minion", T),
    "Mirror": ("Mirror", "Mirror", S),
    "Monk": ("Monk", "Monk", T),
    "Mortar": ("Mortar", "Mortar", B),
    "Mother Witch": ("WitchMother", "WitchMother", T),
    "Musketeer": ("Musketeer", "Musketeer", T),
    "Night Witch": ("DarkWitch", "DarkWitch", T),
    "P.E.K.K.A.": ("Pekka", "Pekka", T),
    "Party Hut": ("GoblinPartyHut", "GoblinPartyHut", B),
    "Party Rocket": ("GoblinPartyRocket", "GoblinPartyRocket", S),
    "Phoenix": ("Phoenix", "Phoenix", T),
    "Poison": ("Poison", "Poison", S),
    "Prince": ("Prince", "Prince", T),
    "Princess": ("Princess", "Princess", T),
    "Rage": ("Rage", "Rage", S),
    "Raging Prince": ("PrinceBuff", "PrinceBuff", T),
    "Ram Rider": ("RamRider", "Ram", T),
    "Rascals": ("Rascals", "RascalBoy", T),
    "Rocket": ("Rocket", "Rocket", S),
    "Rocket Silo": ("GoblinRocketSilo", "GoblinRocketSilo", B),
    "Ronin": ("Ronin", "Ronin", T),
    "Royal Delivery": ("RoyalDelivery", "RoyalDelivery", S),
    "Royal Ghost": ("Ghost", "Ghost", T),
    "Royal Giant": ("RoyalGiant", "RoyalGiant", T),
    "Royal Hogs": ("RoyalHogs", "RoyalHog", T),
    "Royal Recruits": ("RoyalRecruits", "Recruit", T),
    "Rune Giant": ("GiantBuffer", "GiantBuffer", T),
    "Skeleton Army": ("SkeletonArmy", "Skeleton", T),
    "Skeleton Barrel": ("SkeletonBalloon", "SkeletonBalloon", T),
    "Skeleton Dragons": ("SkeletonDragons", "SkeletonDragon", T),
    "Skeleton King": ("SkeletonKing", "SkeletonKing", T),
    "Skeletons": ("Skeletons", "Skeleton", T),
    "Sparky": ("ZapMachine", "ZapMachine", T),
    "Spear Goblins": ("SpearGoblins", "SpearGoblin", T),
    "Spirit Empress": ("MergeMaiden", "MergeMaiden", T),
    "Suspicious Bush": ("SuspiciousBush", "SuspiciousBush", T),
    "Tesla": ("Tesla", "Tesla", B),
    "The Log": ("Log", "Log", S),
    "Three Musketeers": ("ThreeMusketeers", "ThreeMusketeer_Rework", T),
    "Tombstone": ("Tombstone", "Tombstone", B),
    "Tornado": ("Tornado", "Tornado", S),
    "Valkyrie": ("Valkyrie", "Valkyrie", T),
    "Vines": ("Vines", "Vines", S),
    "Void": ("DarkMagic", "DarkMagic", S),
    "Wall Breakers": ("Wallbreakers", "Wallbreaker", T),
    "Warmth": ("WarmSpell", "WarmSpell", S),
    "Witch": ("Witch", "Witch", T),
    "Wizard": ("Wizard", "Wizard", T),
    "Wizard Trio": ("TriWizards", "TriWizard", T),
    "X-Bow": ("Xbow", "Xbow", B),
    "Zap": ("Zap", "Zap", S),
    "Zappies": ("MiniSparkys", "MiniZapMachine", T),
    "Tower Princess": ("PrincessTower", "PrincessTower", TOWER),
}
# Spells whose damage is dealt by the troops they drop, or that deal none.
NO_DIRECT_DAMAGE = ("Graveyard", "GoblinBarrel", "Clone", "Mirror", "Heal")
# Balance changes newer than every wiki source in the snapshot (the wiki's
# Version History stops at 2026-10-05). Same precedence as a Version History
# entry. Each cites its source; docs/REAL_GAME_VERSION.md section 2 spot-checks
# every one against the shipped 16.635.8 tables.
PATCH_NOTES = {
    ("Minion Giant", "damage_11"): (
        153, "patch 2026-10-19 (riggedroyale.com/blog/clash-royale-mid-season-balance-"
             "changes-october-2026, relaying RoyaleAPI): Damage 168 -> 153"),
}
# "Spawn Speed" on these pages is not a wave cycle (Phoenix: egg hatch time).
SPAWN_NOT_WAVES = ("Phoenix",)
# Event-only cards (not in the ladder card pool) are not audited.
EVENT_ONLY = ("Super Archers", "Super Ice Golem", "Super Knight", "Super Lava Hound",
              "Super Magic Archer", "Super Mini P.E.K.K.A.", "Super Witch", "Santa Hog Rider",
              "Terry", "Baby Goblins", "Cannoneer", "Dagger Duchess", "Royal Chef")

FIELDS = ("hit_speed_ms", "first_hit_ms", "deploy_time_ms", "speed", "range", "sight_range",
          "targets", "transport", "lifetime_ms", "area_radius", "spawn_interval_ms")
FIELD_CATEGORY = {"hit_speed_ms": "timing", "first_hit_ms": "first_hit", "deploy_time_ms": "timing",
                  "speed": "speed", "range": "range", "sight_range": "range",
                  "targets": "targets", "transport": "targets", "lifetime_ms": "lifetime",
                  "area_radius": "radius", "radius": "radius", "spawn_interval_ms": "spawn",
                  "count": "count", "summon_radius": "spawn", "duration_ms": "timing"}
TOLERANCE = {"range": 50, "sight_range": 50, "area_radius": 50, "radius": 50}
CATEGORY_ORDER = ("missing_card", "mapping", "cost", "rarity_label", "hp", "damage",
                  "crown_tower", "timing", "first_hit", "speed", "range", "targets", "radius",
                  "lifetime", "spawn", "count")


def value(item):
    return item["value"] if isinstance(item, dict) and "value" in item else item


def load_tables():
    rows = {}
    for path in sorted(glob.glob(TABLES)):
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        for kind in ("CHARACTER", "BUILDING", "PROJECTILE"):
            for name, row in (document.get(kind) or {}).items():
                if isinstance(row, dict):
                    rows.setdefault(name, row)
    return rows


# --------------------------------------------------------------------------- rows


class RowView:
    """One body row read the same way from the engine, the shipped table or the 2023 dump."""

    def __init__(self, kind, row, projectile=None, rarity=None):
        self.kind = kind          # "engine", "table", "crapi"
        self.row = row or {}
        self.projectile = projectile or {}
        self.rarity = rarity      # RarityTable for engine/table; name for crapi

    def col(self, snake):
        if self.kind == "table":
            camel = {"hit_speed": "HitSpeed", "load_time": "LoadTime", "speed": "Speed",
                     "deploy_time": "DeployTime", "range": "Range", "sight_range": "SightRange",
                     "life_time": "LifeTime", "area_damage_radius": "AreaDamageRadius",
                     "spawn_interval": "SpawnInterval", "attacks_air": "AttacksAir",
                     "attacks_ground": "AttacksGround", "flying_height": "FlyingHeight",
                     "target_only_buildings": "TargetOnlyBuildings", "hitpoints": "Hitpoints",
                     "damage": "Damage", "radius": "Radius", "shield_hitpoints": "ShieldHitpoints",
                     "projectile": "Projectile", "spawn_pause_time": "SpawnPauseTime",
                     "spawn_number": "SpawnNumber"}[snake]
            if camel not in self.row:
                return None
            return self.row.get(camel)
        return self.row.get(snake)

    def pcol(self, snake):
        if self.kind == "table":
            return self.projectile.get({"damage": "Damage", "radius": "Radius"}[snake])
        return self.projectile.get(snake)

    def scaled(self, column, level, from_projectile=False):
        if self.kind == "crapi":
            source = self.projectile if from_projectile else self.row
            per_level = source.get(column + "_per_level")
            rarity = source.get("rarity")
            if not per_level or rarity not in FIRST_LEVEL:
                return None
            index = level - FIRST_LEVEL[rarity]
            return per_level[index] if 0 <= index < len(per_level) else None
        base = self.pcol(column) if from_projectile else self.col(column)
        if not base:
            return None
        rarity = self.rarity
        if from_projectile and self.kind == "table":
            rarity = RARITY_TABLES.get(self.projectile.get("Rarity"), COMMON)
        return scale(STANDARD, base, PackedLevel.from_level(level, rarity), 1 if column == "damage" else 2,
                     rarity)

    def hp(self, level):
        return self.scaled("hitpoints", level)

    def damage(self, level):
        own = self.scaled("damage", level)
        if own:
            return own
        if self.projectile:
            return self.scaled("damage", level, from_projectile=True)
        return None

    def get(self, field):
        if not self.row:
            return None
        hit_speed = self.col("hit_speed")
        if field == "hit_speed_ms":
            return hit_speed or None
        if field == "first_hit_ms":
            if not hit_speed:
                return None
            return hit_speed - (self.col("load_time") or 0)
        if field == "speed":
            return self.col("speed") or None
        if field == "deploy_time_ms":
            return self.col("deploy_time")
        if field == "range":
            return self.col("range") or None
        if field == "sight_range":
            return self.col("sight_range") or None
        if field == "lifetime_ms":
            return self.col("life_time") or None
        if field == "area_radius":
            return self.col("area_damage_radius") or self.pcol("radius") or None
        if field == "spawn_interval_ms":
            # The wiki's "Spawn Speed" is the whole wave cycle: the pause plus the
            # in-wave interval between the wave's bodies.
            pause = self.col("spawn_pause_time") or 0
            interval = self.col("spawn_interval") or 0
            number = self.col("spawn_number") or 1
            if not pause:
                return interval or None
            return pause + interval * max(number - 1, 0)
        if field == "targets":
            if self.col("target_only_buildings"):
                return "Buildings"
            air = self.col("attacks_air")
            ground = self.col("attacks_ground")
            ground = True if ground is None else ground
            return "Air & Ground" if air and ground else ("Air" if air else "Ground")
        if field == "transport":
            return "Air" if self.col("flying_height") else "Ground"
        return None


class Engine:
    def __init__(self, title, card_key, body_row, kind, tables, crapi_rows):
        self.title = title
        self.card = card_key
        self.kind = kind
        self.is_spell = card_key in cda.SPELL_CARDS
        self.row = card_key if self.is_spell else cda.resolve(card_key)
        spawn = (card_data.SPAWN.get(card_key) or cda.SPAWN_ALL.get(card_key)
                 or card_data.SPAWN.get(self.row) or cda.SPAWN_ALL.get(self.row))
        self.spawn = spawn or {"count": 1, "radius": 0}
        children = self.spawn.get("children")
        self.body = children[0][0] if children else (self.row if self.is_spell else card_key)
        # battle.Unit: CARDS.get(card) (curated crforge rows) or ALL_CARDS[resolve(card)].
        self.body_row = self.body if self.is_spell else cda.resolve(self.body)
        self.data = {} if self.is_spell else (card_data.CARDS.get(self.body)
                                              or cda.CARDS.get(self.body_row) or {})
        self.spell = cda.SPELLS.get(self.row, {}) if self.is_spell else {}
        self.rarity = battle._rarity(self.body_row if not self.is_spell else self.row)
        projectile_name = self.data.get("projectile")
        engine_projectile = (card_data.PROJECTILES.get(projectile_name)
                             or cda.PROJECTILES.get(projectile_name, {})) if projectile_name else {}
        if engine_projectile and not engine_projectile.get("damage") and engine_projectile.get(
                "spawn_projectile"):
            # A carrier projectile (Firecracker) deals its damage through the one it spawns.
            projectile_name = engine_projectile["spawn_projectile"]
            engine_projectile = cda.PROJECTILES.get(projectile_name, {})
        self.view = RowView("engine", self.data, engine_projectile, self.rarity)
        self.projectile_rarity = battle._rarity(projectile_name) if projectile_name else None
        # The same body in the shipped tables and in the 2023 dump.
        table_row = tables.get(body_row) or tables.get(self.body_row)
        table_proj = tables.get((table_row or {}).get("Projectile", ""), {}) if table_row else {}
        self.table = RowView("table", table_row, table_proj,
                             RARITY_TABLES.get((table_row or {}).get("Rarity"), COMMON))
        crapi_row = crapi_rows.get(body_row) or crapi_rows.get(self.body_row)
        crapi_proj = crapi_rows.get((crapi_row or {}).get("projectile", "") or "", {})
        self.crapi = RowView("crapi", crapi_row, crapi_proj)

    def present(self):
        return bool(self.data) or bool(self.spell)

    def cost(self):
        cost = cda.cost(self.card)
        return None if cost == 99 else cost

    def hp(self, level):
        if self.is_spell:
            return None
        if self.kind == TOWER:
            return scale(STANDARD, self.data.get("hitpoints", 0),
                         PackedLevel.from_level(level, self.rarity), 6, self.rarity)
        return self.view.hp(level)

    def damage(self, level):
        if self.is_spell:
            return self.spell_damage(level)
        if self.kind == TOWER:
            projectile = self.view.projectile
            rarity = self.projectile_rarity or COMMON
            return scale(STANDARD, projectile.get("damage", 0),
                         PackedLevel.from_level(level, rarity), 5, rarity) or None
        own = self.view.scaled("damage", level)
        if own:
            return own
        projectile = self.view.projectile
        if projectile.get("damage"):
            rarity = self.projectile_rarity
            return scale(STANDARD, projectile["damage"], PackedLevel.from_level(level, rarity),
                         projectile.get("damage_mode", 1) or 1, rarity)
        return None

    def _stat(self, base, level, mode=1):
        if not base:
            return 0
        return scale(STANDARD, base, PackedLevel.from_level(level, self.rarity), mode, self.rarity)

    def spell_damage(self, level):
        spell = self.spell
        if not spell:
            return None
        if spell.get("projectile"):
            row = cda.PROJECTILES.get(spell["projectile"], {})
            base = spell.get("damage")
            if base is None:
                base = row.get("damage", 0)
            return self._stat(base, level, row.get("damage_mode", 1) or 1) or None
        if spell.get("damage"):
            return self._stat(spell["damage"], level)
        buff = spell.get("buff_data") or {}
        if buff.get("damage_per_second") and buff.get("hit_frequency"):
            return self._stat(buff["damage_per_second"], level) * buff["hit_frequency"] // 1000 or None
        return None

    def crown_damage(self, level):
        damage = self.spell_damage(level)
        if damage is None:
            return None
        percent = (self.spell.get("crown_tower_damage_percent")
                   or (self.spell.get("buff_data") or {}).get("crown_tower_damage_percent", 0))
        return crown_tower_damage(percent or 0, damage)

    def get(self, field):
        if field == "radius":
            return self.spell.get("radius") or None
        if field == "duration_ms":
            return self.spell.get("life_duration") or self.spell.get("buff_time") or None
        if field == "count":
            # The first child group: the wiki counts Goblin Gang's 3 Goblins and its
            # 3 Spear Goblins on separate rows.
            children = self.spawn.get("children")
            if children:
                return children[0][1]
            return self.spawn.get("count", 1) or 1
        if field == "summon_radius":
            return self.spawn.get("radius")
        return self.view.get(field)


class Real:
    def __init__(self, snapshot, title):
        self.title = title
        self.card = snapshot["cards"].get(title, {})
        self.multipliers = snapshot["meta"]["rarities_crapi"]

    def _vars(self, *names):
        variables = self.card.get("wiki_vars_11", {})
        for name in names:
            if name in variables:
                return value(variables[name])
        return None

    def get(self, field, kind):
        if (self.title, field) in PATCH_NOTES:
            amount, note = PATCH_NOTES[(self.title, field)]
            return amount, note.split(" (")[0]
        vh = self.card.get("version_history", {})
        if field in vh:
            return value(vh[field]), "VH " + vh[field]["note"].split(":")[0].replace(
                "balance change ", "")
        table = self.card.get("wiki_cards_table", {})
        page = self.card.get("wiki_page", {})
        if field == "hp_11":
            if "hp_11" in table:
                hp = value(table["hp_11"])
                shield = self._vars("shield_11", "Shield_11")
                if shield and hp > shield and kind == T:
                    hp -= shield
                return hp, "wiki Cards table"
            if kind == T:
                return self._vars("hp_11", "golem_hp_11", "hound_hp_11", "boy_hp_11",
                                  "giant_hp_11", "stab_hp_11"), "wiki card page"
            return None, None
        if field == "damage_11":
            if "damage_11" in table:
                damage = value(table["damage_11"])
                per_hit = self._vars("dmg_11")
                hits = self._vars("dmg_hits")
                if kind == S and hits and hits > 1:
                    # Damage over time / multi-wave: the table gives the total.
                    return (int(round(damage / hits)),
                            "wiki Cards table / %d hits" % hits)
                if kind == S and per_hit:
                    # The Cards table gives a multi-hit spell's total (Arrows 3 waves,
                    # Lightning 3 strikes); the engine's number is one hit.
                    ratio = damage / per_hit
                    if ratio >= 1.9 and abs(ratio - round(ratio)) <= 0.05:
                        return per_hit, "wiki card page (per hit; Cards table total %s)" % damage
                return damage, "wiki Cards table"
            if kind == T:
                return self._vars("dmg_11", "golem_dmg_11", "hound_dmg_11", "boy_dmg_11",
                                  "giant_dmg_11", "stab_dmg_11"), "wiki card page"
            return None, None
        if field == "crown_damage_11":
            if "crown_damage_11" in table:
                crown = value(table["crown_damage_11"])
                hits = self._vars("dmg_hits")
                if kind == S and hits and hits > 1:
                    return int(round(crown / hits)), "wiki Cards table / %d hits" % hits
                return crown, "wiki Cards table"
            return self._vars("crown_dmg_11"), "wiki card page"
        if field == "hit_speed_ms" and "hit_speed_s" in table:
            return int(round(value(table["hit_speed_s"]) * 1000)), "wiki Cards table"
        if field in ("cost", "count") and field in table:
            return value(table[field]), "wiki Cards table"
        if field == "count":
            return None, None  # the card page's count is per attribute table, not per card
        if field == "lifetime_ms" and "lifetime_s" in table:
            return int(round(value(table["lifetime_s"]) * 1000)), "wiki Cards table"
        if field == "spawn_interval_ms":
            # The Cards page's Spawners table ("1 every 5 seconds") is a newer
            # revision than most card pages; prefer it like the Cards table above.
            # Only Furnace differs: page 7 s (revision 2026-08-14, also still 1.8 s
            # hit speed) vs Spawners 5 s (2026-11-29) and the shipped 5000 ms.
            period = (self.card.get("wiki_cards_other", {}).get("Spawners", {})
                      .get("Spawn Count and Period", ""))
            match = re.search(r"every ([0-9.]+) seconds", period, re.I)
            if match:
                return (int(round(float(match.group(1)) * 1000)),
                        "wiki Cards table (Spawners)")
        if field in page:
            return value(page[field]), "wiki card page"
        return None, None

    def other_source(self, field):
        """The card page's value where the Cards table was used and the two differ."""
        table = self.card.get("wiki_cards_table", {})
        if field == "hp_11" and "hp_11" in table:
            return self._vars("hp_11")
        if field == "damage_11" and "damage_11" in table:
            return self._vars("dmg_11")
        if field == "hit_speed_ms" and "hit_speed_s" in table:
            return value(self.card.get("wiki_page", {}).get("hit_speed_ms"))
        return None

    def at_level(self, v11, level):
        rarity, _ = self.get("rarity", None)
        if v11 is None or rarity not in FIRST_LEVEL:
            return None
        if level == 11:
            return v11
        table = self.multipliers[rarity]
        first = FIRST_LEVEL[rarity]

        def mult(lv):
            steps = lv - first
            return 100 if steps == 0 else table[steps - 1]
        return int(round(v11 * mult(level) / mult(11)))


def classify(engine_value, table_value, crapi_value, has_table):
    if not has_table:
        return "no_table_row" + (" (engine = 2023 dump)" if engine_value == crapi_value
                                 and crapi_value is not None else "")
    if engine_value == table_value:
        return "table_agrees"
    if crapi_value is not None and engine_value == crapi_value:
        return "stale_2023"
    return "override"


def compare(snapshot, titles=None):
    tables = load_tables()
    crapi_rows = {}
    for name in ("cards_stats_characters", "cards_stats_building", "cards_stats_projectile"):
        crapi_rows.update(snapshot["crapi_rows"].get(name, {}))
    mismatches, checked = [], []
    for title, (card_key, body_row, kind) in sorted(CARD_MAP.items()):
        if titles and title not in titles:
            continue
        real = Real(snapshot, title)
        engine = Engine(title, card_key, body_row, kind, tables, crapi_rows)
        checked.append(title)

        def add(field, eng, rv, source, category, cause="", note=""):
            mismatches.append({"card": title, "field": field, "engine": eng, "real": rv,
                               "source": source, "category": category, "cause": cause,
                               "note": note})

        if not engine.present():
            cost, _ = real.get("cost", kind)
            add("presence", "missing", "in game, cost %s" % cost, "wiki card page",
                "missing_card", "mapping",
                "no engine row for card key %r (resolves to %r)" % (card_key, engine.row))
            continue
        if kind == T and body_row != engine.body_row and body_row not in (engine.body,):
            add("body_row", engine.body_row, body_row, "client card definition", "mapping",
                "mapping", "card %r plays row %r" % (card_key, engine.body_row))

        rv, source = real.get("cost", kind)
        if rv is not None and engine.cost() != rv:
            add("cost", engine.cost(), rv, source, "cost", "mapping")
        rarity, source = real.get("rarity", kind)
        if rarity in RARITY_TABLES and engine.rarity.name != rarity:
            add("rarity", engine.rarity.name, rarity, source, "rarity_label", "rarity_label",
                "row scaled with the %s table" % engine.rarity.name)

        for field, getter in (("hp", engine.hp), ("damage", engine.damage)):
            if kind == S and card_key in NO_DIRECT_DAMAGE:
                continue
            rv11, source = real.get(field + "_11", kind)
            if rv11 is None:
                continue
            for level in LEVELS:
                ev = getter(level)
                rv = real.at_level(rv11, level) if kind != TOWER else (rv11 if level == 11 else None)
                if rv is None:
                    continue
                margin = 1 if level == 11 else max(1, int(round(rv * 0.006)))
                if ev is not None and abs(ev - rv) <= margin:
                    continue
                if kind == S:
                    real_rarity = real.get("rarity", kind)[0]
                    cause = ("spell_rarity" if engine.rarity.name != real_rarity
                             else "spell_row")
                else:
                    tv = engine.table.hp(level) if field == "hp" else engine.table.damage(level)
                    cv = engine.crapi.hp(level) if field == "hp" else engine.crapi.damage(level)
                    near = (lambda a, b: a is not None and b is not None and abs(a - b) <= 1)
                    if not engine.table.row:
                        cause = classify(ev, tv, cv, False)
                    elif near(ev, tv):
                        cause = "table_agrees"
                    elif near(ev, cv):
                        cause = "stale_2023"
                    else:
                        cause = "override"
                other = real.other_source(field + "_11") if level == 11 else None
                note = ("other wiki source says %s" % other
                        if other is not None and other != rv11 else "")
                if ev is None:
                    note = ("engine computes no %s; " % field) + note
                add("%s@%d" % (field, level), ev, rv,
                    source + ("" if level == 11 else " (derived)"), field, cause, note)
        if kind == S and card_key not in NO_DIRECT_DAMAGE:
            rv, source = real.get("crown_damage_11", kind)
            ev = engine.crown_damage(11)
            if rv is not None and (ev is None or abs(ev - rv) > 1):
                real_rarity = real.get("rarity", kind)[0]
                real_damage = real.get("damage_11", kind)[0]
                engine_damage = engine.spell_damage(11)
                damage_ok = (real_damage is not None and engine_damage is not None
                             and abs(engine_damage - real_damage) <= 1)
                add("crown_damage@11", ev, rv, source, "crown_tower",
                    "spell_rarity" if engine.rarity.name != real_rarity and not damage_ok
                    else "spell_row",
                    "card page says %s" % real._vars("crown_dmg_11"))

        for field in FIELDS + ("radius", "duration_ms", "count", "summon_radius"):
            if kind == S and field not in ("radius", "duration_ms"):
                continue
            if kind != S and field in ("radius", "duration_ms"):
                continue
            if field == "count" and kind not in (T,):
                continue
            if field == "spawn_interval_ms" and title in SPAWN_NOT_WAVES:
                continue
            rv, source = real.get(field, kind)
            if rv is None:
                continue
            ev = engine.get(field)
            if isinstance(rv, (int, float)) and isinstance(ev, (int, float)):
                if abs(ev - rv) <= TOLERANCE.get(field, 0):
                    continue
            elif ev == rv:
                continue
            if field in ("count", "summon_radius", "radius", "duration_ms"):
                cause = ("mapping" if field == "count" else "spell_row"
                         if field in ("radius", "duration_ms") else "")
            else:
                tv = engine.table.get(field)
                cv = engine.crapi.get(field)
                cause = classify(ev, tv, cv, bool(engine.table.row))
            add(field, ev, rv, source, FIELD_CATEGORY[field], cause)
    return checked, mismatches


# Engine column -> shipped-table column, for the engine-vs-table sweep.
TABLE_COLUMNS = {
    "hitpoints": "Hitpoints", "damage": "Damage", "hit_speed": "HitSpeed",
    "load_time": "LoadTime", "range": "Range", "minimum_range": "MinimumRange",
    "sight_range": "SightRange", "collision_radius": "CollisionRadius", "speed": "Speed",
    "deploy_time": "DeployTime", "life_time": "LifeTime", "attacks_air": "AttacksAir",
    "attacks_ground": "AttacksGround", "target_only_buildings": "TargetOnlyBuildings",
    "flying_height": "FlyingHeight", "spawn_interval": "SpawnInterval",
    "spawn_number": "SpawnNumber", "spawn_pause_time": "SpawnPauseTime",
    "spawn_start_time": "SpawnStartTime", "death_spawn_count": "DeathSpawnCount",
    "area_damage_radius": "AreaDamageRadius",
    "crown_tower_damage_percent": "CrownTowerDamagePercent", "projectile": "Projectile",
    "rarity": "Rarity", "mass": "Mass",
}
PROJECTILE_COLUMNS = {"damage": "Damage", "radius": "Radius", "speed": "Speed",
                      "crown_tower_damage_percent": "CrownTowerDamagePercent",
                      "rarity": "Rarity"}


def table_sweep():
    """Every row the engine reads vs the same row in the shipped tables.

    The engine row is ``card_data.CARDS`` (curated) when it has one, else
    ``card_data_all.CARDS``; projectiles likewise. Only columns the table sets are
    compared; a column the table leaves unset is the client default (0/false).
    """
    tables = load_tables()
    out = []
    for kind, engine_rows, curated, columns in (
            ("character", cda.CARDS, card_data.CARDS, TABLE_COLUMNS),
            ("projectile", cda.PROJECTILES, card_data.PROJECTILES, PROJECTILE_COLUMNS)):
        for name in sorted(set(engine_rows) | set(curated)):
            table_row = tables.get(name)
            if not isinstance(table_row, dict):
                continue
            row = curated.get(name) or engine_rows.get(name) or {}
            source = "card_data.py (curated)" if name in curated else "card_data_all.py"
            for engine_col, table_col in columns.items():
                if table_col not in table_row:
                    continue
                tv = table_row[table_col]
                ev = row.get(engine_col)
                if isinstance(tv, bool) or isinstance(ev, bool):
                    if bool(tv) != bool(ev):
                        out.append((kind, name, engine_col, ev, tv, source))
                    continue
                if (ev in (None, "") and tv in (0, "")) or ev == tv:
                    continue
                out.append((kind, name, engine_col, ev, tv, source))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--json", help="write the mismatch list to this path")
    parser.add_argument("--table-sweep", action="store_true",
                        help="list every engine row value that differs from the shipped tables")
    parser.add_argument("cards", nargs="*", help="limit to these wiki card titles")
    args = parser.parse_args()
    if args.table_sweep:
        rows = table_sweep()
        for kind, name, column, ev, tv, source in rows:
            print("%-10s %-32s %-26s engine=%-24r table=%-24r %s" % (
                kind, name, column, ev, tv, source))
        by_column = {}
        for item in rows:
            by_column[item[2]] = by_column.get(item[2], 0) + 1
        print("\n%d engine values differ from the shipped tables; by column: %s" % (
            len(rows), ", ".join("%s %d" % kv for kv in sorted(by_column.items()))))
        return 0
    with open(SNAPSHOT, encoding="utf-8") as stream:
        snapshot = json.load(stream)
    checked, mismatches = compare(snapshot, set(args.cards) or None)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as stream:
            json.dump({"checked": checked, "mismatches": mismatches}, stream, indent=1)
    counts, cards_hit, causes = {}, {}, {}
    for item in mismatches:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
        cards_hit.setdefault(item["category"], set()).add(item["card"])
        cause = item["cause"].split(" ")[0] or "-"
        causes[cause] = causes.get(cause, 0) + 1
    if args.markdown:
        print("| card | field | engine | real | real source | cause | note |")
        print("|---|---|---|---|---|---|---|")
        for item in mismatches:
            print("| %s | %s | %s | %s | %s | %s | %s |" % (
                item["card"], item["field"], item["engine"], item["real"], item["source"],
                item["cause"], item["note"]))
    elif not args.summary:
        current = None
        for item in mismatches:
            if item["card"] != current:
                current = item["card"]
                print("\n== %s" % current)
            print("  %-16s engine=%-12s real=%-12s %-14s [%s] %s" % (
                item["field"], item["engine"], item["real"], item["cause"], item["source"],
                item["note"]))
    meta = snapshot["meta"]
    print("\nreal-game snapshot retrieved %s (season %s, last balance change %s, level cap %s)" % (
        meta["retrieved"], meta["game_state"]["season"],
        meta["game_state"]["latest_balance_change"], meta["game_state"]["card_level_cap"]))
    print("cards checked: %d (event-only cards skipped: %d), mismatches: %d, cards with any: %d" % (
        len(checked), len(EVENT_ONLY), len(mismatches), len({m["card"] for m in mismatches})))
    for category in CATEGORY_ORDER:
        if category in counts:
            print("  %-13s %4d mismatches on %3d cards" % (
                category, counts[category], len(cards_hit[category])))
    print("by cause: " + ", ".join("%s %d" % item for item in sorted(causes.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
