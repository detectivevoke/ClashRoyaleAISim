"""Generate src/crsim/card_data_all.py from the shipped game data.

card_data_all.py is GENERATED-ONLY: never edit it by hand. Every row, column
and override lives here (or in card_data.py / the shipped tables it reads);
run `python src/crsim/tools/generate_card_data.py` from the repo root after a
change and commit both files. test_generated_data.py fails when the committed
file differs from a fresh generation, so a hand edit is caught (hand-added rows
were dropped by the next regeneration more than once).

Usage: python src/crsim/tools/generate_card_data.py [output_path]
(default output: src/crsim/card_data_all.py)
"""
import glob
import json
import os
import re
import sys
import tomllib

sys.path.insert(0, "src")
from crsim.card_data import CARDS as curated_cards
from crsim.card_data import PROJECTILES as curated_projectiles

base = "src/crsim/data/legacy"
out = sys.argv[1] if len(sys.argv) > 1 else "src/crsim/card_data_all.py"

CARD_KEYS = (
    "rarity", "sight_range", "deploy_time", "speed", "hitpoints", "hit_speed", "load_time",
    "damage", "range", "minimum_range", "attacks_ground", "attacks_air",
    "target_only_buildings", "target_only_troops", "life_time", "projectile",
    "area_damage_radius", "collision_radius", "mass", "jump_height", "jump_speed",
    "kamikaze", "flying_height", "hitpoints_per_level", "damage_per_level",
    "death_spawn_count", "death_spawn_character", "death_spawn_radius",
    "death_spawn_deploy_time", "death_spawn_min_radius", "death_spawn_pushback",
    "spawn_angle_shift", "spawn_const_priority",
    "death_damage", "death_damage_radius", "death_push_back",
    "spawn_interval", "spawn_character", "spawn_number", "spawn_initial_delay",
    "spawn_pushback", "spawn_pushback_radius", "spawn_pause_time",
    "spawn_pathfind_speed", "spawn_pathfind_morph",
    # Columns the engine already reads on a character/building row but the old
    # key list dropped: the crown-tower damage share (Unit.crown_percent) and the
    # summon formation width used by _spawn's fallback.
    "crown_tower_damage_percent", "spawn_radius",
    # The rest of the combat-relevant columns a faithful port needs. They are
    # purely data today (the engine does not read them yet), but dropping them
    # at generation time made the shipped JSON unrecoverable from card_data_all.
    "charge_range", "damage_special", "load_first_hit", "load_after_retarget",
    "stop_time_after_attack", "stop_time_after_special_attack",
    "multiple_projectiles", "custom_first_projectile", "multiple_targets", "all_targets_hit",
    "special_min_range", "special_range", "special_load_time",
    "special_charge_time", "special_ignore_buildings",
    "special_attacks_to_ignore_list", "special_attack_interval",
    "attack_push_back", "melee_pushback", "is_melee_pushback_all",
    "target_only_towers", "target_only_king_tower",
    "buff_on_damage_time", "starting_buff_time", "buff_on_damage",
    "buff_when_not_attacking", "buff_when_not_attacking_time",
    "attached_character", "attached_character_height", "spawn_effect_once",
    "pushback", "ignore_pushback", "ignore_buff", "ignore_targets_with_buff",
    "fly_from_ground", "hovering", "jump_enabled",
    "grow_time", "grow_size", "heal_on_morph", "morph_time", "morph_keep_target",
    "morph_after_hits_count",
    "dash_immune_to_damage_time", "dash_cooldown", "dash_push_back",
    "dash_radius", "dash_damage", "dash_constant_time", "dash_landing_time",
    "dash_min_range", "dash_max_range", "dash_distance", "dash_count",
    "dash_secondary_range", "dashing_damage", "dashing_pushback",
    "dash_to_target_radius",
    "spawn_start_time", "spawn_limit", "destroy_at_limit",
    "spawn_character_with_deploy", "spawn_attach", "spawn_attach_max_rotation",
    "spawn_max_angle", "spawn_width", "summon_width",
    "summon_character", "summon_number", "summon_radius",
    "summon_character_second_count", "summon_deploy_delay",
    "summon_deploy_delay_second", "summon_character_level_index",
    "death_spawn_count2", "death_spawn_is_same_unit", "randomize_death_spawn",
    "death_spawn_allow_over_river", "death_inherit_ignore_list",
    "death_spawn_character2", "death_spawn_character3", "death_spawn_projectile",
    "kamikaze_time", "spawn_area_object", "spawn_area_object_level_index",
    "ingame_pathfind_speed", "projectile_start_radius", "projectile_start_z",
    "stop_movement_after_ms", "wait_ms", "dont_stop_move_anim",
    "is_summoner_tower", "no_deploy_size_w", "no_deploy_size_h",
    "attack_sequence", "variable_damage_time1", "variable_damage2",
    "variable_damage_time2", "variable_damage3", "melee_pushback2",
    "is_melee_pushback_all2", "melee_pushback3", "is_melee_pushback_all3",
    "self_as_aoe_center", "target_effect_y",
    # Stealth/untargetability: the engine has no path for these yet, but they
    # decide whether a unit can be selected, so a clone needs them.
    "hides_when_not_attacking", "hide_time_ms", "hide_before_first_hit",
    "special_attack_when_hidden", "untargetable_when_spawned",
    "allow_area_dmg_when_invisible", "ignore_clone", "ignore_resurrect",
    "appear_pushback_radius", "appear_pushback",
    "mana_collect_amount", "mana_generate_time_ms", "mana_generate_limit",
    "mana_on_death", "mana_on_death_for_opponent",
    "has_rotation_on_timeline", "turret_movement", "projectile_y_offset",
    "charge_speed_multiplier", "deploy_delay", "sight_clip", "sight_clip_side",
    "walking_speed_tweak_percentage", "shield_hitpoints", "shield_die_pushback",
    "rotate_angle_speed", "deploy_timer_delay", "retarget_each_tick",
    "retarget_after_attack", "attack_shake_time",
    "burst", "burst_delay", "burst_keep_target", "burst_affect_animation",
    "activation_time", "attack_dash_time", "building_target",
    "attack_state_damage", "speed_before_attack", "attack_state_count",
    "reflected_attack_buff_duration", "reflected_attack_radius",
    "reflected_attack_damage", "reflect_attack_crown_tower_damage",
    "deprioritize_targets_with_buff", "override_attack_finish_time",
    "attack_finish_time", "buff_on_kill_time", "buff_on50_hp_time",
    "buff_on_xhp_percent", "buff_on_xhp_time",
    "suck_elixir_speed", "capturable_building", "sight_range_for_characters",
    "neutral_object", "buff_after_hits_count", "buff_after_hits_time",
    "move_speed_by_friendly_mass", "move_radius_by_friendly_mass",
    "target_lowest_hp", "avoid_counting_for_buff_amount_stats",
    "group_damage_distribution_perc", "group_max_size",
    "custom_spawn_filter", "custom_clone_filter",
    "spawn_character2", "damage_effect_special", "projectile_effect_special",
    "projectile_special", "area_effect_on_hit",
)
PROJ_KEYS = (
    "rarity", "speed", "damage", "radius", "damage_per_level", "homing", "pushback",
    "crown_tower_damage_percent", "aoe_to_air", "aoe_to_ground", "buff_time",
    # Engine-read rolling-projectile physics. The client publishes the corridor
    # as radius_y and the travel as projectile_range; the engine reads `range`,
    # so the loader below aliases projectile_range onto range.
    "radius_y", "projectile_range", "spawn_area_effect_object",
    # Faithful-port columns: sub-projectiles, deflect/chained/drag behaviour,
    # trajectory shape and buff-on-hit references.
    "target_buff", "target_buff_data", "spawn_character", "spawn_character_count",
    "spawn_character_deploy_time", "spawn_radius", "spawn_count",
    "spawn_const_priority", "spawn_projectile", "spawn_chain",
    "spawn_axis_x", "spawn_axis_y", "gravity", "homing_time",
    "homing_min_distance", "deflect_behaviour", "deflect_radius",
    "chained_hit_radius", "chained_hit_count", "projectile_radius",
    "projectile_radius_y", "projectile_start_extra_radius",
    "only_own_troops", "only_enemies", "min_distance", "constant_height",
    "random_delay", "scatter", "drag_back_as_attractor", "drag_back_speed",
    "drag_self_speed", "drag_margin", "pushback_all", "apply_buff_before_damage",
    "check_collisions", "hide_when_delayed", "shakes_targets", "shakes_shooter",
    "use360_frames", "target_to_edge", "scale",
    # A boomerang (Executioner axe) sweeps out and back on this time.
    "pingpong_visual_time",
)
# The spell table is where the area-spawner spells (Graveyard, the Skeleton
# King's graveyard) publish their schedule; the client card JSON has none of it.
SPELL_KEYS = ("damage", "radius", "crown_tower_damage_percent", "life_duration",
              "only_enemies", "hits_ground", "hits_air", "pushback",
              "spawn_character", "spawn_interval", "spawn_initial_delay",
              "spawn_time", "spawn_min_radius", "spawn_number",
              "spawn_randomize_sequence", "spawn_pause_time", "spawn_clones",
              # The area spells publish their whole effect on the buff: Poison and
              # Earthquake tick damage from buff_data.damage_per_second, Rage's
              # multipliers live there too, and the top-level row has no number
              # for them at all.
              "buff", "buff_time", "buff_number", "only_own_troops", "hit_speed",
              "buff_data",
              # Faithful-port columns: targeting filters, deploy rules, duration,
              # summon metadata, and nested effect objects. `rarity` and the raw
              # `projectile` column stay out on purpose: spells scale as Common
              # and the generator re-points projectiles deliberately.
              "affects_hidden", "can_be_targeted", "clone", "boost",
              "ignore_buildings", "maximum_targets", "min_pushback",
              "pushback_all", "first_hit_to_target", "hit_biggest_targets",
              "no_effect_to_crown_towers", "projectiles_to_center",
              "projectile_start_height", "spawn_max_count", "spawn_max_radius",
              "spawn_from_min_to_max", "spawn_angle_shift",
              "death_spawn_character", "death_spell",
              "summon_character", "summon_number", "summon_radius", "summon_width",
              "summon_character_second_count", "summon_deploy_delay",
              "summon_deploy_delay_second", "summon_character_level_index",
              "controls_buff", "stay_after_parent_dies",
              "deflect_projectiles_enabled", "area_effect_object",
              "spawn_area_effect_object", "follow_behaviour", "hit_speed_offset",
              "life_duration_increase_per_level",
              "buff_time_increase_per_level", "instant_damage", "instant_heal",
              "heal_per_second", "duration_seconds", "spell_as_deploy",
              "can_place_on_buildings", "can_place_on_water",
              "touchdown_limited_deploy", "can_deploy_on_enemy_side",
              "hide_radius_indicator", "type_of_spell")

cards = {}
for filename in ("cards_stats_characters.json", "cards_stats_building.json"):
    is_building_table = filename == "cards_stats_building.json"
    for row in json.load(open(os.path.join(base, filename), encoding="utf-8")):
        name = row.get("name")
        if not name:
            continue
        entry = {k: row[k] for k in CARD_KEYS if row.get(k) is not None}
        # The table a row came from is the building fact: characters must not
        # inherit it, and a curated row like Cannon still has to be a building
        # even though the TOML precedence loop skips curated names.
        if is_building_table:
            entry["is_building"] = True
        cards[name] = entry

projectiles = {}
for row in json.load(open(os.path.join(base, "cards_stats_projectile.json"), encoding="utf-8")):
    name = row.get("name")
    if name:
        entry = {k: row[k] for k in PROJ_KEYS if row.get(k) is not None}
        # The engine's Projectile reads `range`; the client column for a rolling
        # projectile's travel is `projectile_range`.
        if entry.get("projectile_range") is not None:
            entry["range"] = entry["projectile_range"]
        projectiles[name] = entry

spells = {}
gamedata = json.load(open(os.path.join(base, "gamedata.json"), encoding="utf-8"))
# The card catalogue (gamedata items) is the only table that publishes each
# card's real rarity. The CHARACTER rows and the drawn tables carry
# Rarity = "Common" for every row, so take the rarity from the card instead and
# write the mapping out for the engine to read at runtime.
card_rarity = {}
for card in gamedata["items"]["spells"]:
    card_name = card.get("name")
    rarity = card.get("rarity")
    if not card_name or not rarity:
        continue
    summon = (card.get("summonCharacterData") or {}).get("name")
    for key in (card_name, summon,
                re.sub(r"[^a-z0-9]", "", card_name.lower()),
                re.sub(r"[^a-z0-9]", "", (summon or "").lower())):
        if key:
            card_rarity[key] = rarity
for row in json.load(open(os.path.join(base, "cards_stats_spell.json"), encoding="utf-8")):
    name = row.get("name")
    if name:
        spells[name] = {k: row[k] for k in SPELL_KEYS if row.get(k) is not None}
# Spells whose stats are only published on the card's projectile row (Arrows).
for card in gamedata["items"]["spells"]:
    name = card.get("name")
    projectile = card.get("projectileData") or {}
    if name and projectile and name not in spells:
        spells[name] = {
            "projectile": projectile.get("name"),
            "damage": projectile.get("damage", 0),
            "radius": projectile.get("radius", 0),
            "speed": projectile.get("speed", 600),
            "crown_tower_damage_percent": projectile.get("crownTowerDamagePercent", 0),
            "waves": card.get("projectileWaves", 1) or 1,
            "wave_interval": card.get("projectileWaveInterval", 0) or 0,
        }

# A few spells carry no damage of their own: the number lives on a projectile row
# whose name does not match the card. Without this, Lightning and Royal Delivery
# were playable and dealt nothing.
# The Log card resolves to a damage-less projectile row; the rolling row carries
# the number, the corridor and the 10.1-tile travel.
SPELL_PROJECTILE_SUBSTITUTE = {
    "RoyalDelivery": "RoyalDeliveryProjectile",
    "Log": "LogProjectileRolling",
    "BarbLog": "BarbLogProjectileRolling",
}
# Lightning has its number on a projectile row with no radius, so it must stay an
# instant area spell: copy the damage and the crown share, not a projectile.
SPELL_DAMAGE_ONLY = {"Lightning": "LighningSpell"}
# Fireball's published crown-tower share is 23% (-77); the shipped client JSON
# carries -70 (30%), which the reference recordings do not contain a Fireball to
# contradict. Prefer the published rule.
SPELL_CROWN_PERCENT_OVERRIDES = {"Fireball": -77, "FireballSpell": -77}
for name, projectile_name in SPELL_DAMAGE_ONLY.items():
    row = projectiles.get(projectile_name)
    if row is None:
        continue
    entry = dict(spells.get(name, {}))
    entry["damage"] = row.get("damage", 0)
    if row.get("crown_tower_damage_percent") is not None:
        entry["crown_tower_damage_percent"] = row["crown_tower_damage_percent"]
    spells[name] = entry
for name, projectile_name in SPELL_PROJECTILE_SUBSTITUTE.items():
    row = projectiles.get(projectile_name)
    if row is None:
        continue
    entry = dict(spells.get(name, {}))
    entry["projectile"] = projectile_name
    entry["damage"] = row.get("damage", 0)
    if row.get("radius"):
        entry["radius"] = row["radius"]
    if row.get("speed"):
        entry["speed"] = row["speed"]
    if row.get("crown_tower_damage_percent") is not None:
        entry["crown_tower_damage_percent"] = row["crown_tower_damage_percent"]
    entry.setdefault("waves", 1)
    spells[name] = entry
    # A rolling projectile needs its corridor and travel distance on the spell row
    # so _spawn can place it at the cast point and roll it forward.
    if projectile_name.endswith("Rolling"):
        for key in ("radius", "radius_y", "range", "crown_tower_damage_percent"):
            if row.get(key) is not None:
                spells[name][key] = row[key]
        spells[name]["rolling"] = True

for name, percent in SPELL_CROWN_PERCENT_OVERRIDES.items():
    if name in spells:
        spells[name]["crown_tower_damage_percent"] = percent
# Also carry buff_time on the spell rows so the instant path can apply a stun.
for name in ("LighningSpell", "SnowballSpell"):
    pass
for name, row in list(spells.items()):
    projectile_name = row.get("projectile")
    if projectile_name and projectiles.get(projectile_name, {}).get("buff_time"):
        row.setdefault("buff_time", projectiles[projectile_name]["buff_time"])
# RageDamage (the hit Rage lands on cast) is no longer overridden here: the
# internal-AEO pass below reads the shipped AEO.RageDamage (70 Common, -75), which
# is the current real game's 179 at level 11, 286 at 16 and 45 to a crown tower
# (wiki Cards table; Supercell June 2026 notes; docs/REAL_GAME_MECHANICS.md S5).
# The old 112 override (on the 2023 120 / -70 row) was overwritten by that pass.
SPELL_FIELD_OVERRIDES = {"Zap": {"buff_time": 500}}
for name, fields in SPELL_FIELD_OVERRIDES.items():
    if name in spells:
        spells[name].update(fields)
# The Battle Healer's two heal areas: the client JSON rows are older (radius
# 4000 / 2500, 48 / 95 heal per second). The 16.635.8 table's AEO and BUFF rows
# (radius 3000, HealPerSecond 40 / 79) give the real game's level-11 pulses of
# 25 per hit and 50 on spawn (Battle Healer card page: "200 (Spawn Healing) 100
# (Healing per hit)", four pulses each). The spell row keeps its name; the AEO
# row the spawn action names is BattleHealerSpawnHealArea.
with open("src/crsim/data/tables/csv_logic__characters__battlehealer.toml", "rb") as stream:
    _healer = tomllib.load(stream)
for spell_name, aeo_name in (("BattleHealerHeal", "BattleHealerHeal"),
                             ("BattleHealerSpawnHeal", "BattleHealerSpawnHealArea")):
    aeo = _healer.get("AEO", {}).get(aeo_name) or {}
    entry = spells.get(spell_name)
    if not aeo or entry is None:
        continue
    # Only the reach and the heal: the life and buff time stay the engine's
    # (the hit area's 50 ms life is what gives one four-pulse buff per hit).
    if aeo.get("Radius") is not None:
        entry["radius"] = aeo["Radius"]
    buff = _healer.get("BUFF", {}).get(aeo.get("Buff")) or {}
    if buff.get("HealPerSecond") is not None and entry.get("buff_data"):
        entry["buff_data"] = dict(entry["buff_data"], heal_per_second=buff["HealPerSecond"])
# The Heal Spirit's heal area (the AEO its projectile's SpawnAreaEffectObject
# makes on impact): the client JSON's HealSpiritBuff is older (HealPerSecond
# 189). The 16.635.8 table (csv_logic__characters__healspirit.toml AEO.HealSpirit
# / BUFF.HealSpiritBuff, and gamedata.json's own copy) gives radius 2500, one
# hit (HitSpeed 0), a 1000 ms buff of 157 heal per second at 250 ms: 4 pulses
# of 100 at level 11, the wiki's "400 (Healing)" ("4 pulses every 1 second").
with open("src/crsim/data/tables/csv_logic__characters__healspirit.toml", "rb") as stream:
    _heal_spirit = tomllib.load(stream)
_hs_aeo = _heal_spirit.get("AEO", {}).get("HealSpirit") or {}
_hs_buff = _heal_spirit.get("BUFF", {}).get(_hs_aeo.get("Buff")) or {}
if _hs_aeo and spells.get("HealSpirit"):
    _hs_entry = spells["HealSpirit"]
    for source, target in (("Radius", "radius"), ("LifeDuration", "life_duration"),
                           ("BuffTime", "buff_time"), ("HitSpeed", "hit_speed")):
        if _hs_aeo.get(source) is not None:
            _hs_entry[target] = _hs_aeo[source]
    if _hs_buff and _hs_entry.get("buff_data"):
        _hs_entry["buff_data"] = dict(_hs_entry["buff_data"],
                                      heal_per_second=_hs_buff["HealPerSecond"],
                                      hit_frequency=_hs_buff["HitFrequency"])
# The engine reads `spawn_number` on a spell row; the client schema publishes no
# such column for area spawners (Graveyard), so make the implicit one-per-tick
# count explicit instead of leaving a key the engine can never find.
for entry in spells.values():
    if entry.get("spawn_character"):
        entry.setdefault("spawn_number", 1)

# Card name -> summon row name, from the shipped card data.
aliases = {}
costs = {}
for card in gamedata["items"]["spells"]:
    name = card.get("name")
    summon = (card.get("summonCharacterData") or {}).get("name")
    if name and summon:
        aliases[name] = summon
        aliases[re.sub(r"[^a-z0-9]", "", name.lower())] = summon
    # The vision stack speaks the client's display name; it must resolve too.
    english = card.get("englishName")
    target = summon or name
    if english and target:
        aliases[english] = target
        aliases[re.sub(r"[^a-z0-9]", "", english.lower())] = target
for row in json.load(open(os.path.join(base, "cards.json"), encoding="utf-8"))["items"]:
    name = row.get("name")
    summon = (row.get("summonCharacterData") or {}).get("name")
    if name and summon:
        aliases[name] = summon
        aliases[re.sub(r"[^a-z0-9]", "", name.lower())] = summon

# Costs are built in two passes so a row's own name always wins over another
# row's englishName. The shipped catalogue has collisions (Lightning=6 and
# GlobalLightning's display name "Lightning"=1); a one-pass map made the winner
# depend on catalogue order.
COST_NAME_COLLISIONS = []
cost_rows = list(gamedata["items"]["spells"])
cost_rows += json.load(open(os.path.join(base, "cards.json"), encoding="utf-8"))["items"]
for card in cost_rows:
    name = card.get("name")
    mana = card.get("manaCost")
    if not name or mana is None:
        continue
    costs.setdefault(name, mana)
    costs.setdefault(re.sub(r"[^a-z0-9]", "", name.lower()), mana)
for card in cost_rows:
    english = card.get("englishName")
    mana = card.get("manaCost")
    if not english or mana is None:
        continue
    for key in (english, re.sub(r"[^a-z0-9]", "", english.lower())):
        if key in costs:
            if costs[key] != mana:
                COST_NAME_COLLISIONS.append(
                    (key, card.get("name"), costs[key], mana))
            continue
        costs[key] = mana

# Which units a card actually deploys, and in what formation. The curated Hog
# deck has its own SPAWN table; this covers every other shipped card, including
# the second summon of Goblin Gang and the card-name -> row-name mapping.
spawn_all = {}
# The shipped client JSON disagrees with crforge's own 16.635.8 runtime tables for
# a few summon radii; the tables are authoritative for the recordings we port.
# Skeletons: 500, not the wiki's 530 (VH 2026-10-05). Data 16.635.8 (2026-11-03)
# postdates that change, and its tick-exact recordings place the Skeletons on 500.
# See docs/REAL_GAME_STATS.md, "Skeletons summon radius: decision".
SUMMON_RADIUS_OVERRIDES = {"Skeletons": 500}
# gamedata.json drops two summon columns crforge's DeployCard reads: SummonWidth
# (Formation.java:144-145 lays a card with a width on a line: Royal Recruits,
# Royal Hogs) and SummonDeployDelaySecond (InitialDelay.select staggers the
# second group: the Rascal Girls). Their only copy here is the game's own card
# rows in RoyaleAPI cr-api-data (real_game_stats.json crapi_rows).
_real_rows = json.load(open("src/crsim/data/real_game/real_game_stats.json",
                            encoding="utf-8"))["crapi_rows"]["cards_stats_troop"]
SUMMON_WIDTH = {n: r["summon_width"] for n, r in _real_rows.items()
                if r.get("summon_width")}
SUMMON_DELAY_SECOND = {n: r["summon_deploy_delay_second"] for n, r in _real_rows.items()
                       if r.get("summon_deploy_delay_second")}
for card in gamedata["items"]["spells"]:
    name = card.get("name")
    number = card.get("summonNumber")
    summon = card.get("summonCharacterData") or {}
    if not name or not number or not summon.get("name"):
        continue
    children = [(summon["name"], number, 0)]
    second = card.get("summonCharacterSecondData") or {}
    second_count = card.get("summonCharacterSecondCount") or 0
    if second.get("name") and second_count:
        children.append((second["name"], second_count, card.get("summonDeployDelay", 0) or 0))
    spawn_all[name] = {
        "count": number + second_count,
        "radius": SUMMON_RADIUS_OVERRIDES.get(name, card.get("summonRadius", 0) or 0),
        "delay": card.get("summonDeployDelay", 0) or 0,
        "children": children,
    }
    if SUMMON_WIDTH.get(name):
        spawn_all[name]["width"] = SUMMON_WIDTH[name]
    if SUMMON_DELAY_SECOND.get(name):
        spawn_all[name]["delay_second"] = SUMMON_DELAY_SECOND[name]

# Spell-typed cards the client plays as the character they summon. The "Heal"
# card (28000016, Heal Spirit) is TID_CARD_TYPE_SPELL in spells_other, but its
# 16.635.8 row names SummonCharacter HealSpirit and no Projectile or
# AreaEffectObject: crforge CardRecords.card keeps a card that names a unit on
# the troop path, with "a card with no count summons one" (Math.max(SummonNumber,
# 1)). Real game: Heal Spirit is a 1-elixir troop. The retired 2016-2020 Heal
# spell (the SPELLS "Heal" row) is no card any more.
SUMMON_TROOP_SPELLS = {"Heal"}
for card in gamedata["items"]["spells"]:
    name = card.get("name")
    summon = card.get("summonCharacterData") or {}
    if name in SUMMON_TROOP_SPELLS and summon.get("name") and name not in spawn_all:
        spawn_all[name] = {"count": max(card.get("summonNumber") or 0, 1),
                           "radius": card.get("summonRadius", 0) or 0,
                           "delay": card.get("summonDeployDelay", 0) or 0,
                           "children": [(summon["name"], max(card.get("summonNumber") or 0, 1), 0)]}
# play_card finds a formation by the played name (or by the row it resolves
# to), but ALIASES send every display spelling ("Guards", "Wall Breakers",
# "EliteBarbarians") straight to the single body row, which has no formation:
# those cards deployed 1 Guard instead of 3, 1 Wall Breaker instead of 2 and
# 1 Elite Barbarian instead of 2. SPAWN_ALL answers each card's display name
# and its normalised spellings too, through a spelling index: iterating
# SPAWN_ALL still lists each card's formation once (the audits enumerate it).
spawn_spellings = {}
for card in gamedata["items"]["spells"]:
    name = card.get("name")
    if name not in spawn_all:
        continue
    for label in (card.get("englishName"), name):
        if not label:
            continue
        for key in (label, re.sub(r"[^A-Za-z0-9]", "", label),
                    re.sub(r"[^a-z0-9]", "", label.lower())):
            if key not in spawn_all:
                spawn_spellings.setdefault(key, name)

FORMATION_TABLE_SOURCE = '''class _FormationTable(dict):
    """Card formations keyed by card name; lookups also accept a card's display
    spellings ("Guards", "Wall Breakers", "wizardtrio"). Iteration, len() and
    items() list each card's formation once."""

    def __init__(self, rows, spellings):
        super().__init__(rows)
        self.spellings = spellings

    def _key(self, key):
        if dict.__contains__(self, key):
            return key
        return self.spellings.get(key, key)

    def __getitem__(self, key):
        return dict.__getitem__(self, self._key(key))

    def __contains__(self, key):
        return dict.__contains__(self, self._key(key))

    def get(self, key, default=None):
        return dict.get(self, self._key(key), default)
'''

spell_cards = {c["name"] for c in gamedata["items"]["spells"]
               if c.get("tidType") == "TID_CARD_TYPE_SPELL" and c.get("name")
               and c["name"] not in SUMMON_TROOP_SPELLS}

# Prefer crforge's own shipped character tables for rows outside the curated
# Hog deck; the two shipped JSON sets disagree for several of them.
FIELD_MAP = {
    "Hitpoints": "hitpoints", "Damage": "damage", "HitSpeed": "hit_speed",
    "LoadTime": "load_time", "Range": "range", "SightRange": "sight_range",
    "CollisionRadius": "collision_radius", "Speed": "speed",
    "DeployTime": "deploy_time", "LifeTime": "life_time", "Rarity": "rarity",
    "AttacksAir": "attacks_air", "AttacksGround": "attacks_ground",
    "FlyingHeight": "flying_height", "FlyDirectPaths": "fly_direct_paths",
    "SpawnPathfindSpeed": "spawn_pathfind_speed", "Projectile": "projectile",
    "DeathSpawnCount": "death_spawn_count", "DeathSpawnCharacter": "death_spawn_character",
    "SpawnInterval": "spawn_interval", "SpawnNumber": "spawn_number",
    "SpawnPauseTime": "spawn_pause_time", "SpawnCharacter": "spawn_character",
    "DeathSpawnRadius": "death_spawn_radius", "JumpHeight": "jump_height",
    "JumpSpeed": "jump_speed", "Mass": "mass", "IsBuilding": "is_building",
    # Building-only targeting is a column of the current table. Dropping it
    # left the rows that exist only in the tables (MinionGiant, RuneGiant
    # = GiantBuffer, SuspiciousBush, DarkPrinceHero_Mount,
    # GoblinDemolisher_kamikaze_form, Wallbreaker_mini,
    # TombstoneHero_Monster_Active) attacking any ground unit; the real cards
    # target buildings only (wiki card pages, docs/REAL_GAME_STATS.md #7).
    "TargetOnlyBuildings": "target_only_buildings",
    # The extra damage / dash / shield columns. Without them the rows kept the
    # 2023 dump's numbers, which are bases at the card's own rarity (Epic at
    # level 6, Legendary at 9) while the engine scales every row on the
    # Common curve: Prince charge 490 -> 1254 at level 11 (real 782 = shipped
    # 306), Bandit dash 320 -> 819 (real 388 = 152), Mega Knight jump 444 ->
    # 1136 (real 537 = 210), Ram Rider charge 440, Battle Ram 270, Dark Prince
    # charge 310 / shield 150, Guards shield 150, Golden Knight dash 310 /
    # secondary range 5500. The shipped tables are already Common-rebased.
    "DamageSpecial": "damage_special", "ChargeRange": "charge_range",
    "ChargeSpeedMultiplier": "charge_speed_multiplier",
    "DashDamage": "dash_damage", "DashMinRange": "dash_min_range",
    "DashMaxRange": "dash_max_range", "DashRadius": "dash_radius",
    "DashCooldown": "dash_cooldown", "DashPushBack": "dash_push_back",
    "DashCount": "dash_count", "DashSecondaryRange": "dash_secondary_range",
    "DashLandingTime": "dash_landing_time", "DashConstantTime": "dash_constant_time",
    "DashImmuneToDamageTime": "dash_immune_to_damage_time",
    "ShieldHitpoints": "shield_hitpoints", "DeathDamage": "death_damage",
    "AreaDamageRadius": "area_damage_radius", "JumpEnabled": "jump_enabled",
    # Elixir Collector / Elixir Barrel production. The live Collector pumps 1
    # every 15000 ms (2026-10 balance change; the 2023 row said 9000 and the Nov
    # 2025 notes 13 s): the table is the current value, so it wins.
    "ManaCollectAmount": "mana_collect_amount",
    "ManaGenerateTimeMs": "mana_generate_time_ms",
    # The damage ramp of Inferno Dragon / Inferno Tower / Mighty Miner. The
    # 2023 dump kept the ramp at the card's own rarity (InfernoDragon 100/350
    # Legendary, InfernoTower 75/400 Rare, MightyMiner 200/400) while the engine
    # scales the row on the Common curve: 256/896 and 192/1024 at level 11.
    # The shipped rows are Common-rebased: 47/165 -> 120/422 and 62/331 ->
    # 158/847 (wiki level 11: 35/120/422 and 43/158/847), MightyMiner 80/160 ->
    # 204/409.
    "VariableDamage2": "variable_damage2", "VariableDamage3": "variable_damage3",
    "VariableDamageTime1": "variable_damage_time1",
    "VariableDamageTime2": "variable_damage_time2",
    # Every buff the row is immune to. The 2023 dump kept only the first entry
    # (BattleRam "VoodooCurse"; the live row lists four), and rows that exist
    # only in the tables had none (BattleHealer ignores its own BattleHealerAll
    # and BattleHealerSpawnBuff). Normalised to a list below.
    "IgnoreBuff": "ignore_buff",
    # The special/ramp damage columns: the client JSON carried stale values
    # (Mega Knight jump 444, Prince charge 490, Bandit dash 320, Mighty Miner
    # stages 200/400 at 2.25 s, Inferno Dragon 100/350, Monk 140/420) which the
    # engine levels a second time. The tables' level-one values level to the
    # real game's level-11 numbers (wiki: Mega Knight jump 537, Prince charge
    # 783, Bandit dash 389, Dark Prince charge 532, Battle Ram charge 573,
    # Golden Knight dash 335, Mighty Miner 204/409 every 2 s, Inferno Dragon
    # 120/422, Monk combo 422).
    "DamageSpecial": "damage_special", "DashDamage": "dash_damage",
    # The elixir columns: the older JSON carried the Collector's pre-October-2026
    # ManaGenerateTimeMs (9000); the 16.635.8 row has 15000, the real game's
    # 15 s per elixir since 6 Oct 2026 (docs/REAL_GAME_VERSION.md).
    "ManaOnDeath": "mana_on_death",
    "ManaOnDeathForOpponent": "mana_on_death_for_opponent",
    # The hide counter of a row that hides while it does not attack (Tesla):
    # crforge HideHandler reads HideTimeMs and UpTimeMs.
    "HidesWhenNotAttacking": "hides_when_not_attacking",
    "HideTimeMs": "hide_time_ms", "UpTimeMs": "up_time_ms",
    # Electro Giant's reflection: the client JSON carries an older 120/80; the
    # 16.635.8 table's 75/38 is what gives the real game's 192 (97 to towers)
    # at level 11.
    "ReflectedAttackDamage": "reflected_attack_damage",
    "ReflectAttackCrownTowerDamage": "reflect_attack_crown_tower_damage",
    "ReflectedAttackRadius": "reflected_attack_radius",
    "ReflectedAttackBuffDuration": "reflected_attack_buff_duration",
    "ReflectedAttackBuff": "reflected_attack_buff",
    # Tower-troop rows (Cannoneer, DaggerDuchess, ChefTower) exist only in the tables;
    # without these the deploy mask gives their slot a 0x0 no-deploy box.
    "NoDeploySizeW": "no_deploy_size_w", "NoDeploySizeH": "no_deploy_size_h",
    "IsSummonerTower": "is_summoner_tower",
    # The Suspicious Bush (a table-only row): it creeps invisibly to a building
    # (BuffWhenNotAttacking BushInvisibility), splash still hits it
    # (AllowAreaDmgWhenInvisible) and it breaks at the building (Kamikaze).
    # main a9c13ce hand-added these three to card_data_all.py.
    "Kamikaze": "kamikaze", "BuffWhenNotAttacking": "buff_when_not_attacking",
    "AllowAreaDmgWhenInvisible": "allow_area_dmg_when_invisible",
}
# Death damage the tables publish on an area effect instead of the row: the
# Skeleton Barrel's container explodes with AEO.SkeletonBalloonExplosion (64
# Common -> 163 at level 11); the 2023 row's 52 gave 133.
DEATH_DAMAGE_FROM_AEO = {"SkeletonContainer": "SkeletonBalloonExplosion"}
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for kind, entries in document.items():
        if kind not in ("CHARACTER", "BUILDING") or not isinstance(entries, dict):
            continue
        for name, values in entries.items():
            if not isinstance(values, dict) or "Hitpoints" not in values:
                continue
            entry = dict(cards.get(name, {}))
            for source, target in FIELD_MAP.items():
                if source in values:
                    entry[target] = values[source]
            # A row whose hit is published only on its AttackSequenceList
            # (Berserker: three hits of 40, 102 at level 11 on the wiki) had no
            # damage at all. Take it when every hit of the sequence is the same;
            # a sequence of differing hits needs the engine's sequence support.
            sequence = [hit.get("Damage") for hit in values.get("AttackSequenceList", [])
                        if isinstance(hit, dict)]
            if ("Damage" not in values and sequence and sequence[0]
                    and all(hit == sequence[0] for hit in sequence)):
                entry["damage"] = sequence[0]
            # A curated card_data.CARDS row (refreshed from these same tables,
            # see card_data.py) wins column by column, so a body reached by
            # another spelling ("Skeletons" -> Skeleton) reads the same numbers
            # as the curated card. Before, curated names skipped the table
            # merge and kept the 2023 dump (Skeleton 1.0 s, Cannon 0.9 s).
            entry.update(curated_cards.get(name, {}))
            cards[name] = entry

# IgnoreBuff is a list in the tables and a single name in the 2023 dump: emit
# every row's as a list so a consumer reads one shape.
for entry in cards.values():
    ignored = entry.get("ignore_buff")
    if isinstance(ignored, str):
        entry["ignore_buff"] = [ignored] if ignored else []
# Two 16.635.8 table values the client JSON contradicts, which the special-attacks
# module (src/crsim/special_attacks.py, reading the tables) already uses: the
# PhoenixEgg hatches 3800 ms after it is made (the client says 4300, its
# SpawnPauseTime; real_ladder's egg 5000018 hatches 76 frames after it appears), and
# FishermanProjectile carries no TargetBuff (the client's IceWizardSlowDown 2500 ms
# slow is an older revision). Kept to these rows: other rows where the two sources
# differ (SuperHogRider SpawnStartTime, SuperMiniPekkaHit's buff) are unreviewed.
TABLE_SPAWN_START_ROWS = ("PhoenixEgg",)
TABLE_NO_BUFF_PROJECTILES = ("FishermanProjectile",)
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for name in TABLE_SPAWN_START_ROWS:
        values = document.get("CHARACTER", {}).get(name)
        if isinstance(values, dict) and "SpawnStartTime" in values and name in cards:
            cards[name]["spawn_start_time"] = values["SpawnStartTime"]

# The Golden Knight's dash columns come from the shipped 16.635.8 table, not the
# client JSON: the JSON's 310 / 5500 are not base-level values (the engine scaled
# 310 to 793 at level 11), the table's DashDamage 131 is (335 at level 11, the
# CONTENT_PLAN 2.2 number) and its DashSecondaryRange 5000 equals the ability
# row's DashRange 5000 ([ABILITY.GoldenKnightChain]). Assassin and MegaKnight
# show the same JSON/table split (320/152, 444/210) but are pinned against the
# recordings as they stand; they are left to the data owner.
DASH_FIELD_MAP = {"DashDamage": "dash_damage", "DashSecondaryRange": "dash_secondary_range"}
TABLE_DASH_ROWS = ("GoldenKnight",)
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for name, values in (document.get("CHARACTER") or {}).items():
        if name in TABLE_DASH_ROWS and isinstance(values, dict) and name in cards:
            for source, target in DASH_FIELD_MAP.items():
                if source in values:
                    cards[name][target] = values[source]

# Goblinstein's Monster: the 16.635.8 table sets TargetOnlyBuildings and
# IgnorePushback, which FIELD_MAP does not carry; without them the Monster
# swung at troops. Real game: the Monster is a building-targeting tank (RoyaleAPI
# card page "closest comparison is the Goblin Giant"; Sportskeeda "targeting
# enemy towers"). Kept to this row: other table rows carrying these columns are
# unreviewed.
TABLE_FLAG_FIELD_MAP = {"TargetOnlyBuildings": "target_only_buildings",
                        "IgnorePushback": "ignore_pushback"}
TABLE_FLAG_ROWS = ("goblinstein",)
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for name, values in (document.get("CHARACTER") or {}).items():
        if name in TABLE_FLAG_ROWS and isinstance(values, dict) and name in cards:
            for source, target in TABLE_FLAG_FIELD_MAP.items():
                if source in values:
                    cards[name][target] = values[source]

# A card row's rarity is the card's rarity, not the CHARACTER table's
# The declared column is crforge's own and is what the recordings were made
# with (it says Common for LavaHound, and only the Common curve gives the
# recorded 5721 HP at level 16). The client catalogue's rarity is emitted
# separately as CARD_RARITY for consumers that want the real-game rarity.

# A projectile scales by its own row's DamageScalingMode, re-based on its own
# rarity; crown-tower projectiles use the tower rules rather than the card rule.
PROJECTILE_MODES = {"KingTower": 3, "PrincessTower": 5, "Card": 1}
# crforge's own battle tables are the authoritative projectile source: the
# recordings were made from them, not from the client catalogue export. The
# decisive measurement is LavaHoundProjectile in real_ladder: the enemy princess
# tower loses 114 HP at level 16, which is PROJECTILE.LavaHoundProjectile's
# Damage=28 on the Common curve, not the client row's Damage=45/Legendary (86).
# Merge every column the table carries on top of the client row; client-only
# columns stay untouched. Rows that exist only in the tables are created too.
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
    "PingpongVisualTime": "pingpong_visual_time",
    # The area effect the impact makes (crforge ProjectileFlight.java:540-541,
    # BattleWorld.impactAreaEffect). Battle._impact_area_effect plays the heal
    # areas (HealSpiritProjectile -> HealSpirit); the rest stay data only.
    "SpawnAreaEffectObject": "spawn_area_effect_object",
}
# The curated card_data.PROJECTILES rows win over the tables column by column
# (they are refreshed from the tables, except MusketeerProjectile and
# TowerCannonball, which keep the numbers the wiki publishes; card_data.py).
# SnowballSpell and IceSpiritsProjectile used to keep their 2023 client rows
# (Snowball 75 / 2500 ms / -70, Ice Spirit 1200 ms); the shipped rows are the
# live ones (Snowball 70 / 3000 ms / -75 = the real 179 / 45 / 3 s; Ice Spirit
# 1100 ms), so real game > crforge.
CURATED_PROJECTILE_OVERRIDES = dict(curated_projectiles)
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    entries = document.get("PROJECTILE", {})
    if not isinstance(entries, dict):
        continue
    for name in sorted(entries):
        values = entries[name]
        if not isinstance(values, dict):
            continue
        entry = projectiles.setdefault(name, {})
        if values.get("DamageScalingMode") in PROJECTILE_MODES:
            entry["damage_mode"] = PROJECTILE_MODES[values["DamageScalingMode"]]
        for source, target in PROJECTILE_FIELD_MAP.items():
            if source in values and values[source] is not None:
                entry[target] = values[source]
        entry.update(CURATED_PROJECTILE_OVERRIDES.get(name, {}))
        if values.get("DamageScalingMode") in PROJECTILE_MODES:
            entry["damage_mode"] = PROJECTILE_MODES[values["DamageScalingMode"]]
        # The engine reads `range`; the table calls the travel projectile_range.
        if entry.get("projectile_range") is not None:
            entry["range"] = entry["projectile_range"]

for name in TABLE_NO_BUFF_PROJECTILES:
    for key in ("target_buff", "target_buff_data", "buff_time"):
        projectiles.get(name, {}).pop(key, None)

# A table's EXT projectile (Base = "PROJECTILE.X"): the base row's columns with the
# EXT's own on top, minus the base's per-level damage and scaling mode. The Royal
# Chef's spatula shot and pancake (chef_tower.toml), which tower_troops.py reads.
# Only that file: the other tables' EXT projectiles are evolution rows the evo
# owners emit (or not) deliberately.
EXT_PROJECTILE_FIELD_MAP = dict(PROJECTILE_FIELD_MAP)
EXT_PROJECTILE_FIELD_MAP.setdefault("ApplyBuffBeforeDamage", "apply_buff_before_damage")
for path in sorted(glob.glob("src/crsim/data/tables/*chef_tower.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    entries = document.get("EXT", {})
    for name in sorted(entries):
        values = entries[name]
        base_ref = values.get("Base", "") if isinstance(values, dict) else ""
        if not base_ref.startswith("PROJECTILE.") or name in projectiles:
            continue
        base_row = projectiles.get(base_ref.split(".", 1)[1])
        if base_row is None:
            continue
        entry = {key: value for key, value in base_row.items()
                 if key not in ("damage_per_level", "damage_mode")}
        for source, target in EXT_PROJECTILE_FIELD_MAP.items():
            if source in values and values[source] is not None:
                entry[target] = values[source]
        if values.get("DamageScalingMode") in PROJECTILE_MODES:
            entry["damage_mode"] = PROJECTILE_MODES[values["DamageScalingMode"]]
        projectiles[name] = entry

# Deliberate rule override applied after the authoritative TOML merge: the
# FireballSpell row carries -70 (-30% tower damage), but the published rule and
# the curated recordings use -77. The spell row's own override is separate.
for name in ("FireballSpell",):
    if name in projectiles and name in SPELL_CROWN_PERCENT_OVERRIDES:
        projectiles[name]["crown_tower_damage_percent"] = SPELL_CROWN_PERCENT_OVERRIDES[name]


# ---------------------------------------------------------------------------
# Spell rows from the shipped tables (real game > the 2023 dump).
#
# The spell rows above come from the 2023-10-18 cr-api-data dump in
# src/crsim/data/legacy, whose numbers are bases at the card's own rarity (Epic base
# at level 6, Legendary at 9) - but the engine scales every spell row on the
# Common curve, so The Log dealt 614 at level 11 (real 268), Lightning 1689
# (real 1057), Poison 145/s (real 92/s), Freeze lasted 4.0 s (real 3.5 s) and
# Rage did no damage (real 179). The shipped tables (src/crsim/data/tables, the
# live 16.635.8 client data, docs/REAL_GAME_VERSION.md) publish every spell
# re-based to Common in their AEO (area effect), BUFF and PROJECTILE sections;
# those rows reproduce the live numbers exactly (docs/REAL_GAME_STATS.md,
# "Spells: engine vs shipped table vs wiki"). Read them and mark the rows
# Common so battle._rarity scales them on the curve they were re-based to.
# ---------------------------------------------------------------------------
TABLE_SECTIONS = {}
for path in sorted(glob.glob("src/crsim/data/tables/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for section, entries in document.items():
        if isinstance(entries, dict):
            for name, values in entries.items():
                if isinstance(values, dict):
                    TABLE_SECTIONS.setdefault(section, {})[name] = values
TABLE_AEO = TABLE_SECTIONS.get("AEO", {})
TABLE_BUFF = TABLE_SECTIONS.get("BUFF", {})
TABLE_PROJECTILE = TABLE_SECTIONS.get("PROJECTILE", {})
TABLE_DAMAGE_TYPE = TABLE_SECTIONS.get("DAMAGE_TYPE", {})

# BUFF columns -> the buff_data keys the engine's Zone and instant path read. A
# column the TOML omits is the client default (0 / false), so it is reset: the
# 2023 buff carried values the live buff no longer has.
BUFF_FIELD_MAP = {
    "DamagePerSecond": "damage_per_second",
    "CrownTowerDamagePercent": "crown_tower_damage_percent",
    "HitFrequency": "hit_frequency", "SpeedMultiplier": "speed_multiplier",
    "HitSpeedMultiplier": "hit_speed_multiplier",
    "SpawnSpeedMultiplier": "spawn_speed_multiplier",
    "BuildingDamagePercent": "building_damage_percent",
    "HealPerSecond": "heal_per_second", "AttractPercentage": "attract_percentage",
    "PushSpeedFactor": "push_speed_factor", "PushMassFactor": "push_mass_factor",
    "LateralPushPercentage": "lateral_push_percentage",
}
BUFF_FLAG_MAP = {"EnableStacking": "enable_stacking", "ControlledByParent": "controlled_by_parent",
                 "Clone": "clone", "HitTickFromSource": "hit_tick_from_source"}


def table_buff(buff_name, current=None):
    values = TABLE_BUFF.get(buff_name)
    if values is None:
        return current
    buff = dict(current or {})
    buff["name"] = buff_name
    buff["rarity"] = values.get("Rarity", "Common")
    for source, target in BUFF_FIELD_MAP.items():
        buff[target] = values.get(source, 0) or 0
    for source, target in BUFF_FLAG_MAP.items():
        buff[target] = bool(values.get(source, False))
    return buff


# A projectile's TargetBuff is a shipped BUFF row too. The 2023 copies kept
# e.g. IceWizardSlowDown at -35% (live -30%, wiki "Slowdown -30%"), so every
# projectile buff the tables publish is read from them.
for _projectile in projectiles.values():
    _buff_name = _projectile.get("target_buff")
    if _buff_name and _buff_name in TABLE_BUFF:
        _projectile["target_buff_data"] = table_buff(_buff_name, _projectile.get("target_buff_data"))


def tower_share(base, tower):
    """A table's absolute TowerDamage as the engine's crown-tower percent.

    The AEO rows publish the tower number as its own base (Zap 75/19, Freeze
    58/15, RageDamage 70/18); the engine keeps a percent of the scaled damage.
    The ratio is 25.3-25.9% only because both bases are rounded integers: the
    official level-11 tower numbers are exactly a quarter (Supercell June 2026
    balance notes: Zap 48 of 192, Freeze 37 of 148, Rage 45 of 179), so the
    share is truncated to a whole percent (-75), not rounded (-74 would give
    Freeze 39 and Rage 47).
    """
    if not base:
        return 0
    return (tower * 100) // base - 100


def aeo_damage(values):
    """(BaseDamage, TowerDamage) of an AEO row's Damage column, or None."""
    damage = values.get("Damage")
    if isinstance(damage, str):
        damage = TABLE_DAMAGE_TYPE.get(damage)
    if isinstance(damage, dict) and damage.get("BaseDamage"):
        return damage["BaseDamage"], damage.get("TowerDamage")
    return None


# Spell cards released after the 2023 catalogue (or catalogued without a row):
# give each the shipped area effect its card casts, so the engine has a row.
# Their scripted behaviour (Goblin Curse's goblin morph, Vines' snare and
# air-to-ground pull, Void's damage split by target count, Warmth's freeze
# immunity) is ACTION / BUFF scripting the engine has no path for yet; the row
# carries the radius, duration, buff and the damage the tables publish.
NEW_SPELL_AEO = {"GoblinCurse": "GoblinCurse", "Vines": "Vines_AeO",
                 "DarkMagic": "DarkMagicAOE", "WarmSpell": "WarmAOE"}
for card_name, aeo_name in sorted(NEW_SPELL_AEO.items()):
    if aeo_name in TABLE_AEO:
        spells.setdefault(card_name, {})["area_effect_object"] = aeo_name
        spell_cards.add(card_name)
# The Mirror is resolved by Battle.play_card itself (it repeats the last card);
# it gets an explicit row so the catalogue has one, with no effect of its own.
spells.setdefault("Mirror", {"mirror": True, "rarity": "Common"})

# BattleHealerHeal keeps the row's 50 ms life: the engine's Zone re-applies its
# buff on every hit frequency while it lives, so the shipped LifeDuration 1000
# healed without a break (25 every 250 ms for as long as the healer kept
# hitting). The real game heals 4 x 25 per landed hit (wiki; one BuffTime 1000
# application), which the one-tick life reproduces.
INTERNAL_AEO_KEEP_LIFE = {"BattleHealerHeal"}

SPELL_TABLE_SOURCES = {}
for name, entry in sorted(spells.items()):
    # Only the playable spell cards: the internal area effects troops make
    # (ElectroWizardZap, BarbarianRage, the hero rows) keep their rows until
    # each is checked against its card's real numbers.
    if name in ("Heal",):
        # Heal is the retired spell (the card is the Heal Spirit troop now,
        # see RETIRED_SPELLS); its legacy row is left as it was.
        continue
    if name not in spell_cards:
        # An internal area effect a troop makes (BattleHealerHeal on every
        # hit, ElectroWizardZap on deploy, FreezeIceGolemite on death,
        # BarbarianRage on Lumberjack's death, IceWizardCold): its shipped AEO
        # row of the same name is the live number. The 2023 rows kept e.g.
        # BattleHealerHeal at radius 4000 / a Rare BattleHealerAll of 48 per
        # second (30 a pulse at level 11; live radius 3000, 40/s Common = 25 a
        # pulse) and FreezeIceGolemite's slow at 1500 ms (live 2500).
        values = TABLE_AEO.get(name)
        if values is None:
            continue
        entry["radius"] = values.get("Radius", entry.get("radius", 0)) or 0
        for source, target in (("LifeDuration", "life_duration"), ("HitSpeed", "hit_speed"),
                               ("BuffTime", "buff_time")):
            if target == "life_duration" and name in INTERNAL_AEO_KEEP_LIFE:
                continue
            entry[target] = values.get(source, entry.get(target, 0)) or 0
        entry["hit_speed"] = max(0, entry["hit_speed"])
        # The spawn ring goes with the radius: SkeletonKingGraveyard is 3500 /
        # 2500 live (the 2023 row 4000 / 3000; the same 500-unit band after the
        # skeleton's 500 collision radius).
        if "SpawnMinRadius" in values:
            entry["spawn_min_radius"] = values["SpawnMinRadius"]
        if values.get("Buff"):
            entry["buff"] = values["Buff"]
            entry["buff_data"] = table_buff(values["Buff"], entry.get("buff_data"))
        # Only the AEO's own damage: a chained SpawnAreaEffectObject (the
        # Lumberjack rage's BarbarianRageDamage) keeps its own row.
        damage = aeo_damage(values)
        if damage is not None:
            entry["damage"] = damage[0]
            if damage[1] is not None:
                entry["tower_damage"] = damage[1]
                entry["crown_tower_damage_percent"] = tower_share(damage[0], damage[1])
        entry["rarity"] = values.get("Rarity", "Common")
        SPELL_TABLE_SOURCES[name] = "AEO." + name
        continue
    projectile_name = entry.get("projectile")
    if projectile_name and projectile_name in TABLE_PROJECTILE:
        # A projectile spell (Log, Barbarian Barrel, Royal Delivery, Arrows,
        # Rocket, Fireball, Giant Snowball, Goblin Barrel): the number, the
        # tower share and the status time live on the projectile row.
        values = TABLE_PROJECTILE[projectile_name]
        entry["damage"] = values.get("Damage", 0) or 0
        if "CrownTowerDamagePercent" in values:
            entry["crown_tower_damage_percent"] = values["CrownTowerDamagePercent"]
        if values.get("BuffTime"):
            entry["buff_time"] = values["BuffTime"]
        entry["rarity"] = values.get("Rarity", "Common")
        # A projectile with no area of its own that lands an area effect
        # chain (Party Rocket: GoblinMorphProjectile -> GoblinMorphAOEFriend /
        # Foe, radius 4000 -> GoblinMorphAOEDamage 9999, 0 to towers): the
        # chain's radius and damage are the impact's. The row had radius 0, so
        # the rocket touched nothing (wiki: radius 4 tiles). The goblin morph
        # the chain's buffs perform is not modelled.
        if not values.get("Radius") and not entry["damage"]:
            chained = values.get("SpawnAreaEffectObject")
            seen = set()
            while chained in TABLE_AEO and chained not in seen:
                seen.add(chained)
                aeo = TABLE_AEO[chained]
                if not entry.get("radius") and aeo.get("Radius"):
                    entry["radius"] = aeo["Radius"]
                damage = aeo_damage(aeo)
                if damage is not None:
                    entry["damage"] = damage[0]
                    if damage[1] is not None:
                        entry["tower_damage"] = damage[1]
                        entry["crown_tower_damage_percent"] = tower_share(damage[0], damage[1])
                    # The area effect reaches air and ground (Filter
                    # aeo_all_*); the projectile row's own aoe flags were off.
                    if projectile_name in projectiles:
                        projectiles[projectile_name]["aoe_to_air"] = True
                        projectiles[projectile_name]["aoe_to_ground"] = True
                    break
                chained = aeo.get("SpawnAreaEffectObject")
        SPELL_TABLE_SOURCES[name] = "PROJECTILE." + projectile_name
        continue
    aeo_name = name if name in TABLE_AEO else entry.get("area_effect_object")
    values = TABLE_AEO.get(aeo_name) if aeo_name else None
    if values is None:
        continue
    entry["radius"] = values.get("Radius", entry.get("radius", 0)) or 0
    # A column the AEO row leaves out keeps the row's value: Clone's 500 ms
    # buff lives on its ACTION (SpawnCloneBufAction SpawnTime 500), not on
    # the AEO, and must not become 0.
    for source, target in (("LifeDuration", "life_duration"), ("HitSpeed", "hit_speed"),
                           ("BuffTime", "buff_time")):
        entry[target] = values.get(source, entry.get(target, 0)) or 0
    if values.get("Buff"):
        entry["buff"] = values["Buff"]
        entry["buff_data"] = table_buff(values["Buff"], entry.get("buff_data"))
    damage = aeo_damage(values)
    # Rage's damage is a second area effect it spawns on the cast (RageDamage,
    # 179 at level 11). The engine lands it from the row's
    # spawn_area_effect_object (battle._area_object_damage, which reads the
    # RageDamage row refreshed below), so the Rage row itself carries no damage:
    # copying RageDamage's number onto it dealt the 179 twice (358).
    projectile = TABLE_PROJECTILE.get(values.get("Projectile", ""))
    if damage is not None:
        entry["damage"] = damage[0]
        if damage[1] is not None:
            entry["tower_damage"] = damage[1]
            entry["crown_tower_damage_percent"] = tower_share(damage[0], damage[1])
    elif projectile is not None and projectile.get("Damage"):
        # Lightning: the AEO strikes with LighningSpell (413, -75).
        entry["damage"] = projectile["Damage"]
        entry["crown_tower_damage_percent"] = projectile.get("CrownTowerDamagePercent", 0) or 0
    else:
        entry["damage"] = 0
    entry["rarity"] = values.get("Rarity", "Common")
    entry["hit_speed"] = max(0, entry["hit_speed"])   # -1 = "no cadence" in the tables
    SPELL_TABLE_SOURCES[name] = "AEO." + aeo_name

# Goblin Curse's damage is the buff its action applies (BUFF.GoblinCurseDamage:
# 14 dps, 4 per hit to crown towers, -15% speed) for the AEO's 6 s.
if "GoblinCurse" in spells and "GoblinCurseDamage" in TABLE_BUFF:
    curse = TABLE_BUFF["GoblinCurseDamage"]
    spells["GoblinCurse"]["buff"] = "GoblinCurseDamage"
    spells["GoblinCurse"]["buff_time"] = curse.get("HitFrequency", 1000)
    buff = table_buff("GoblinCurseDamage")
    buff["crown_tower_damage_percent"] = tower_share(curse["DamagePerSecond"],
                                                     curse["CrownTowerDamagePerHit"])
    spells["GoblinCurse"]["buff_data"] = buff

# Spirit Empress (MergeMaiden) is a troop card (CHARACTER.MergeMaiden_Normal;
# the mounted form for a larger elixir spend is not modelled) and Wizard Trio
# (TriWizards) deploys the TriWizard plus an Electro Wizard and an Ice Wizard
# 350 ms later (AEO.TriWizardSpawn / ACTION.TriWizardSpawn; the zap and cold
# areas the action also drops are not modelled).
NEW_TROOP_CARDS = {"MergeMaiden": "MergeMaiden_Normal", "TriWizards": "TriWizard"}
for card_name, row_name in sorted(NEW_TROOP_CARDS.items()):
    if row_name in cards:
        spell_cards.discard(card_name)
        spells.pop(card_name, None)
        aliases[card_name] = row_name
        aliases[re.sub(r"[^a-z0-9]", "", card_name.lower())] = row_name
        # The display spellings ("Spirit Empress", "wizardtrio") pointed at the
        # card name, which now resolves on to the row: point them at the row so
        # resolve() stays idempotent.
        for key, target in list(aliases.items()):
            if target == card_name:
                aliases[key] = row_name
if "TriWizard" in cards:
    trio = {
        "count": 3, "radius": 0, "delay": 0,
        "children": [("TriWizard", 1, 0), ("ElectroWizard", 1, 350), ("IceWizard", 1, 350)]}
    # play_card looks a formation up by the played spelling first, so the
    # display spellings ("Wizard Trio", "wizardtrio") need it too.
    spawn_all.setdefault("TriWizards", trio)
    for key in ("Wizard Trio", "WizardTrio", "wizardtrio", "triwizards"):
        spawn_spellings.setdefault(key, "TriWizards")
# New cards whose row is their card name but which the client catalogue has no
# display entry for: "Minion Giant" / "miniongiant" found no row (a play by the
# display name failed). Point the normalized spelling at the row.
for row_name in ("MinionGiant", "Ronin", "Vines"):
    if row_name in cards or row_name in spells:
        aliases.setdefault(re.sub(r"[^a-z0-9]", "", row_name.lower()), row_name)
# Costs the shipped data does not publish for these cards: the wiki card pages
# (src/crsim/data/real_game/real_game_stats.json, retrieved 2026-11-30).
WIKI_CARD_COSTS = {"Vines": 3, "TriWizards": 7}

# A projectile the tables publish only as an EXT of another projectile
# (MinionGiant_Projectile = MergeMaidenProjectile_Mounted with Damage 60) had
# no row at all, so the Minion Giant fired a damage-less shot. Build those rows
# from their base row plus the EXT's own columns.
for ext_name, values in sorted(TABLE_SECTIONS.get("EXT", {}).items()):
    base_ref = values.get("Base", "")
    if not base_ref.startswith("PROJECTILE.") or ext_name in projectiles:
        continue
    base_values = TABLE_PROJECTILE.get(base_ref.split(".", 1)[1])
    if base_values is None:
        continue
    merged = dict(base_values)
    base_name = base_ref.split(".", 1)[1]
    engine_base = projectiles.get(base_name) or {}
    percent_damage = None
    for key, value in values.items():
        if key == "Base":
            continue
        # An EXT column can be a percent of its base row's value
        # (Archer_EV1_ArrowDoubleDamage Damage = ["%", 125]); resolve it, or the
        # engine receives a list where it expects a number.
        if isinstance(value, list):
            if (len(value) == 2 and value[0] == "%"
                    and isinstance(base_values.get(key), (int, float))):
                if key == "Damage":
                    percent_damage = value[1]
                value = base_values[key] * value[1] // 100
            else:
                continue
        merged[key] = value
    entry = {}
    for source, target in PROJECTILE_FIELD_MAP.items():
        if merged.get(source) is not None:
            entry[target] = merged[source]
    if merged.get("DamageScalingMode") in PROJECTILE_MODES:
        entry["damage_mode"] = PROJECTILE_MODES[merged["DamageScalingMode"]]
    if entry.get("projectile_range") is not None:
        entry["range"] = entry["projectile_range"]
    if percent_damage is not None and engine_base.get("damage"):
        # A percent of the row the engine plays, at that row's rarity: the
        # Common-rebased table base floors away the level-11 value
        # (Musketeer_EV1_snipe_projectile: 85 x 180% = 153 Common gives 391,
        # 103 Rare x 180% = 185 Rare gives the real 392, Supercell Nov 2024).
        entry["damage"] = engine_base["damage"] * percent_damage // 100
        if engine_base.get("rarity"):
            entry["rarity"] = engine_base["rarity"]
    projectiles[ext_name] = entry

# Every shipped row whose death blast is an area effect (DeathAreaEffect, or an
# OnDeathAction that spawns an AEO) takes the AEO's first-level damage and its
# rarity. The 2023 columns were neither: Golem 140, Golemite 62, IceGolemite 40,
# GiantSkeletonBomb 334 (Epic), MightyMinerBomb 334 (Champion). The AEO values
# at level 11 are the wiki's death damage: Golem 225, Golemite 99, Ice Golem 84,
# Giant Skeleton 688, Balloon 240, Bomb Tower 222, Skeleton Barrel 163 (after
# the 2026-10-19 change), Mighty Miner 332. death_damage_rarity is the AEO's
# Rarity (Common for all of them); the bomb rows declare Epic/Rare/Champion
# for the body, which would scale the blast on the wrong curve.
# SuperIceGolemite (event-only) names two damaging AEOs and keeps its row.
for section in ("CHARACTER", "BUILDING"):
    for row_name, values in sorted(TABLE_SECTIONS.get(section, {}).items()):
        if row_name in DEATH_DAMAGE_FROM_AEO or row_name == "SuperIceGolemite":
            continue
        candidates = [values.get("DeathAreaEffect")]
        action = TABLE_SECTIONS.get("ACTION", {}).get(values.get("OnDeathAction") or "", {})
        candidates.append(action.get("SpawnData"))
        damaging = [name for name in candidates
                    if name in TABLE_AEO and aeo_damage(TABLE_AEO[name])]
        if len(damaging) == 1:
            DEATH_DAMAGE_FROM_AEO[row_name] = damaging[0]
for row_name, aeo_name in sorted(DEATH_DAMAGE_FROM_AEO.items()):
    damage = aeo_damage(TABLE_AEO.get(aeo_name, {}))
    if row_name in cards and damage is not None:
        cards[row_name]["death_damage"] = damage[0]
        if TABLE_AEO[aeo_name].get("Radius"):
            cards[row_name]["death_damage_radius"] = TABLE_AEO[aeo_name]["Radius"]
        if TABLE_AEO[aeo_name].get("Rarity"):
            cards[row_name]["death_damage_rarity"] = TABLE_AEO[aeo_name]["Rarity"]

# Card costs the 2023 catalogue lacks (cards released after it): the shipped
# SPELL_CHARACTER / SPELL_HERO rows publish ManaCost (MinionGiant 4, Ronin 5).
TABLE_CARD_COSTS = {}
for section in ("SPELL_CHARACTER", "SPELL_BUILDING", "SPELL_OTHER"):
    for card_name, values in sorted(TABLE_SECTIONS.get(section, {}).items()):
        if values.get("ManaCost") is not None:
            TABLE_CARD_COSTS[card_name] = (values["ManaCost"], values.get("SummonCharacter"))

# Hero forms inherit their base row's stats and override a handful of columns.
def snake(key):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()


hero_forms = {}
for path in sorted(glob.glob("src/crsim/data/hero_forms/*.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    for section, entries in document.items():
        if section != "EXT":
            continue
        for name, values in entries.items():
            base_ref = values.get("Base", "")
            if base_ref.startswith(("CHARACTER.", "BUILDING.")):
                base_name = base_ref.split(".", 1)[1]
                if base_name in cards:
                    entry = dict(cards[base_name])
                    for key, value in values.items():
                        # A hero form may add a column its base row lacks: the
                        # hero Ice Wizard's SpawnCharacter IceWizardHeroFloatingCube
                        # (SpawnAttach, SpawnNumber 1) on an Ice Wizard that spawns
                        # nothing. Keeping only the base's columns dropped it, so
                        # no cube rode on him. Any CARD_KEYS column is taken.
                        if key != "Base" and (snake(key) in entry or snake(key) in CARD_KEYS):
                            entry[snake(key)] = value
                    cards[name] = entry
                    hero_forms[name] = base_name
            elif base_ref.startswith("PROJECTILE."):
                base_name = base_ref.split(".", 1)[1]
                if base_name in projectiles:
                    entry = dict(projectiles[base_name])
                    for key, value in values.items():
                        if key != "Base" and snake(key) in entry:
                            entry[snake(key)] = value
                    projectiles[name] = entry
                    hero_forms[name] = base_name

# The hero card table, card by card (review-4 R4-5). HERO_BY_BASE (below) is the
# EXT chain of every hero row to its base row, sub-rows included (Goblin_Stab ->
# GoblinHero_Base -> GoblinHero, BarbLogProjectileRolling ->
# BarbLogHeroProjectileRolling), so it cannot answer "what does a hero play of
# this card make": the Goblins card resolves to Goblin, whose chain entry is the
# Goblin_dummy, and BarbLog has no entry at all. The hero spell rows answer it:
# [SPELL_<kind>.<Card>] EvolvedSpells names <Card>_hero, whose [SPELL_HERO.*]
# row names the body (SummonCharacter, else the one SummonCharactersList member
# that is a hero form of the card, else LinkedChampionCharacter), its count
# (SummonNumber, Goblins 4) and, for a spell hero, the Projectile it throws.
hero_cards = {}
hero_card_projectiles = {}
hero_group_cards = set()
for path in sorted(glob.glob("src/crsim/data/hero_forms/*_spell.toml")):
    with open(path, "rb") as stream:
        document = tomllib.load(stream)
    hero_rows = {}
    for section, entries in document.items():
        if section == "SPELL_HERO":
            hero_rows.update(entries)
    for section, entries in document.items():
        if not section.startswith("SPELL_") or section == "SPELL_HERO":
            continue
        for card_name, values in entries.items():
            for variant in values.get("EvolvedSpells", ()):
                row = hero_rows.get(variant)
                if row is None:
                    continue
                body = row.get("SummonCharacter") or ""
                if not body:
                    listed = [name for name in row.get("SummonCharactersList", ())
                              if hero_forms.get(name) == card_name]
                    body = listed[0] if len(listed) == 1 else ""
                if not body and len(row.get("SummonCharactersList", ())) == 1:
                    body = row["SummonCharactersList"][0]
                body = body or row.get("LinkedChampionCharacter", "")
                if not body:
                    raise SystemExit("hero spell %s names no body" % variant)
                hero_cards[card_name] = body
                if row.get("Projectile"):
                    hero_card_projectiles[card_name] = row["Projectile"]
                if (row.get("SummonNumber", 1) or 1) > 1:
                    hero_group_cards.add(card_name)

# Crown-tower shares the recorded real games settle (156,160 pro games, level 16, the
# loss of a tower hit by nothing else; docs/AI.md):
# - Giant Skeleton's bomb takes 1100 off a tower, its plain damage. The 2023 row's
#   +100 doubled it; the shipped GiantSkeletonExplosion has no crown column.
# - The Miner takes 62, 124, 186 (20% of 310), the shipped CrownTowerDamagePercent -80.
# - The Hero Mega Minion's spit takes the full 498, also after his ability. The ×0.25
#   of the 2026-08-04 notes had been set on every hit; no shipped row carries it.
REAL_CROWN_PERCENT = {"GiantSkeletonBomb": 0, "Miner": -80}
for name, percent in REAL_CROWN_PERCENT.items():
    if name in cards:
        cards[name]["crown_tower_damage_percent"] = percent

# The live Cannon Cart has no death spawn: MovingCannon_trigger_at_health turns the same
# body into BrokenCannon at 50% of its hit points (special_attacks.HALF_HEALTH_FORMS). The 2023 row
# made a second, full-health cannon when the cart died.
for key in ("death_spawn_count", "death_spawn_character", "heal_on_morph"):
    cards["MovingCannon"].pop(key, None)
cards["MovingCannon"]["death_spawn_count"] = 0

# Party Hut: the real card lasts 20 s (clashroyale.fandom.com/wiki/Party_Hut,
# Lifetime "20 sec", revision 2026-10-01, snapshot real_game_stats.json); the
# shipped 16.635.8 table's LifeTime 30000 predates the live number. The real game
# is the benchmark, so the row is set to it.
REAL_LIFE_TIME = {"GoblinPartyHut": 20000}
for name, life in REAL_LIFE_TIME.items():
    if name in cards:
        cards[name]["life_time"] = life

# A row whose shipped key is lower case but whose aliases and summon data spell it
# capitalised: rename it so resolve() lands on a real row.
ROW_RENAMES = {"goblinstein": "Goblinstein"}
for old, new in ROW_RENAMES.items():
    if old in cards and new not in cards:
        cards[new] = cards.pop(old)

# crforge's own tables call the Skeleton Barrel's container "SkeletonContainerNew";
# the shipped building table calls the same row "SkeletonContainer". SkeletonBalloon
# names the crforge spelling in its death spawn, so map it to the real row.
ROW_ALIASES = {
    "SkeletonContainerNew": "SkeletonContainer",
    # Goblinstein's card data names its second child "Goblinstein_doctor",
    # while the shipped CHARACTER row (and crforge's own table) is
    # "goblinstein_doctor". Without the alias the child has no row at all.
    "Goblinstein_doctor": "goblinstein_doctor",
}
for old, new in ROW_ALIASES.items():
    if new in cards:
        aliases[old] = new

# ---------------------------------------------------------------------------
# Reworked cards (real game > the 2023 dump). The 2023 catalogue maps these
# cards to rows the live game no longer uses; the shipped tables carry the
# reworked rows.
# ---------------------------------------------------------------------------
# Three Musketeers: CHARACTER.ThreeMusketeer_Rework (354 HP -> 906, 1.3 s,
# load 700, ranged 80 -> 204 via EXT.ThreeMusketeer_Rework_Projectile; the
# bayonet melee attack below 1.6 tiles is an AttackSequence the engine does not
# model). Furnace: a troop since its rework, CHARACTER.Furnace_rework (284 HP ->
# 727, 1.7 s, range 5.5, air and ground, Furnace_Rework_Projectile 70 -> 179),
# spawning one FireSpirits every 5000 ms from 1950 ms
# (ACTION.Furnace_rework_continuous_spawn), written as the engine's
# spawner columns.
REWORKED_ROWS = {"ThreeMusketeer": "ThreeMusketeer_Rework", "FirespiritHut": "Furnace_rework"}
if "Furnace_rework" in cards:
    cards["Furnace_rework"].update({
        "spawn_character": "FireSpirits", "spawn_number": 1,
        "spawn_pause_time": 5000, "spawn_start_time": 1950})
for old, new in REWORKED_ROWS.items():
    if new not in cards:
        continue
    for key, target in list(aliases.items()):
        if target == old and key != old:
            aliases[key] = new
    # The retired row's own spelling is a card spelling too (the 2023
    # catalogue's client key: "FirespiritHut" for Furnace, "ThreeMusketeer"
    # for Three Musketeers). Skipping it left resolve("FirespiritHut") on the
    # 2023 building. The old row stays in CARDS for direct row access.
    aliases[old] = new
    aliases[re.sub(r"[^a-z0-9]", "", old.lower())] = new
    for formation in spawn_all.values():
        formation["children"] = [(new if child == old else child, count, delay)
                                 for child, count, delay in formation["children"]]
# Heal: the Heal spell was replaced by the Heal Spirit, a 1-elixir troop
# (CHARACTER.HealSpirit, 84 HP -> 215; its kamikaze shot HealSpiritProjectile
# 43 -> 110 and AEO.HealSpirit heals friends). "Heal" already aliases to the
# HealSpirit row, but as a SPELL_CARDS member play_card cast the retired spell.
RETIRED_SPELLS = {"Heal"}
spell_cards -= RETIRED_SPELLS
# Graveyard: AEO.Graveyard_rework lasts 9000 ms and its ActionGroup drops 12
# Skeletons at 2200..8200 ms (gaps of 500-600 ms) on fixed points. The engine's
# spawner emits 1 + (life - initial) // interval bodies on a fixed cadence, so
# the 12 bodies over 9000 ms need an interval in (6800/12, 6800/11]; 567 ms is
# the smallest such (last body 8437 ms vs the table's 8200). The fixed points
# are not modelled (the engine scatters inside the radius).
GRAVEYARD_REWORK = TABLE_AEO.get("Graveyard_rework")
if GRAVEYARD_REWORK and "Graveyard" in spells:
    delays = TABLE_SECTIONS["ACTION"]["Graveyard_rework_Group"]["SubActionsDelay"]
    life = GRAVEYARD_REWORK["LifeDuration"]
    count = len(delays)
    spells["Graveyard"].update({
        "life_duration": life, "radius": GRAVEYARD_REWORK["Radius"],
        "spawn_initial_delay": delays[0],
        "spawn_interval": (life - delays[0]) // count + 1,
        "spawn_delays": list(delays), "rarity": "Common"})

# Card row -> its cost. A body row name is reachable from several card names, so
# prefer an exact card spelling and then the cheapest (Skeletons' 1 beats
# SkeletonArmy's 3 for the row "Skeleton").
_RESOLVE_OVERRIDES = {"Hog Rider": "HogRider", "Ice Spirit": "IceSpirits",
                      "The Log": "LogProjectileRolling", "Skeletons": "Skeleton"}


def _resolve_name(name):
    if name in _RESOLVE_OVERRIDES:
        return _RESOLVE_OVERRIDES[name]
    if name in aliases:
        return aliases[name]
    return aliases.get(re.sub(r"[^a-z0-9]", "", name.lower()), name)


for card_name, mana in sorted(WIKI_CARD_COSTS.items()):
    for key in (card_name, re.sub(r"[^a-z0-9]", "", card_name.lower())):
        costs.setdefault(key, mana)
for card_name, (mana, summon) in sorted(TABLE_CARD_COSTS.items()):
    for key in (card_name, re.sub(r"[^a-z0-9]", "", card_name.lower()), summon):
        if key:
            costs.setdefault(key, mana)
# A card that exists only in the tables answers its cost by its display name
# ("Minion Giant" -> 4) but had no alias, so play_card accepted the play and
# _spawn found no row named "Minion Giant" (KeyError). Its normalised display
# name resolves to the card's own row, as the 2023 cards' spellings do.
TABLE_ONLY_CARD_ALIASES = {"MinionGiant": "MinionGiant"}
for card_name, row_name in sorted(TABLE_ONLY_CARD_ALIASES.items()):
    if row_name in cards:
        aliases.setdefault(re.sub(r"[^a-z0-9]", "", card_name.lower()), row_name)
# Costs the real game changed after the 2023 catalogue, which still answers the
# old one (real game > the 2023 dump). Void (DarkMagic): reworked to 5 elixir on
# 2026-08-04 (Supercell update notes, docs/REAL_GAME_VERSION.md) and 5 on the
# wiki Cards table (real_game_stats.json); the catalogue says 3. The shipped
# SPELL table publishes no ManaCost for it.
REAL_CARD_COST_OVERRIDES = {"DarkMagic": 5}
for card_name, mana in sorted(REAL_CARD_COST_OVERRIDES.items()):
    for key in list(costs):
        # Every spelling of the card: DarkMagic, darkmagic and the catalogue's
        # display name "Void".
        if key == card_name or _resolve_name(key) == card_name:
            costs[key] = mana
# Three Musketeers: the real game plays the reworked Musketeers (Version History
# 2026-10-05; Three Musketeers card page: 906 hit points, 204 ranged, 314
# melee, 1.3 s). The client card still summons the 2023 ThreeMusketeer row, so
# the card is pointed at the 16.635.8 table's ThreeMusketeer_Rework (Hitpoints
# 354, HitSpeed 1300, LoadTime 700, Common), which inherits the old row's
# columns the table leaves out (formation, deploy delay, projectile start).
# Its projectile is EXT.ThreeMusketeer_Rework_Projectile: MusketeerProjectile
# with Damage 80, Common. The bayonet (melee) attack is the engine's
# (battle.MELEE_SECOND_ATTACKS).
if "ThreeMusketeer_Rework" in cards and "ThreeMusketeer" in cards:
    _rework = dict(cards["ThreeMusketeer"])
    _rework.update(cards["ThreeMusketeer_Rework"])
    for _stale in ("hitpoints_per_level", "damage_per_level"):
        _rework.pop(_stale, None)
    _rework["projectile"] = "ThreeMusketeer_Rework_Projectile"
    cards["ThreeMusketeer_Rework"] = _rework
    if "MusketeerProjectile" in projectiles:
        _shot = dict(projectiles["MusketeerProjectile"])
        _shot.pop("damage_per_level", None)
        _shot.update({"damage": 80, "rarity": "Common"})
        projectiles["ThreeMusketeer_Rework_Projectile"] = _shot
    if "ThreeMusketeers" in spawn_all:
        spawn_all["ThreeMusketeers"]["children"] = [
            ("ThreeMusketeer_Rework", count, delay)
            for _, count, delay in spawn_all["ThreeMusketeers"]["children"]]
    for _key, _target in list(aliases.items()):
        if _target == "ThreeMusketeer":
            aliases[_key] = "ThreeMusketeer_Rework"

cost_by_row = {}
for key, amount in sorted(costs.items(), key=lambda kv: (_resolve_name(kv[0]) != kv[0], kv[1])):
    cost_by_row.setdefault(_resolve_name(key), amount)
# The 2023 ThreeMusketeer row is still the client card's summon: it keeps the
# card's cost although the card now resolves to the rework.
if "ThreeMusketeer_Rework" in cost_by_row and "ThreeMusketeer" in cards:
    cost_by_row.setdefault("ThreeMusketeer", cost_by_row["ThreeMusketeer_Rework"])

# A row a card fires (or substitutes) is reachable from that card and must answer
# the card's cost, not the 99 sentinel. FireballSpell and LogProjectileRolling are
# the two aliases the Hog Cycle deck actually plays.
_projectile_costs = {}
for card in gamedata["items"]["spells"] + \
        json.load(open(os.path.join(base, "cards.json"), encoding="utf-8"))["items"]:
    mana = card.get("manaCost")
    projectile = (card.get("projectileData") or {}).get("name")
    if mana is not None and projectile:
        _projectile_costs.setdefault(projectile, mana)
for row_name, amount in sorted(_projectile_costs.items()):
    cost_by_row.setdefault(row_name, amount)
for card_name, row_name in sorted(SPELL_PROJECTILE_SUBSTITUTE.items()):
    amount = costs.get(card_name)
    if amount is None:
        amount = costs.get(re.sub(r"[^a-z0-9]", "", card_name.lower()))
    if amount is not None:
        cost_by_row.setdefault(row_name, amount)
for card_name, row_name in sorted(SPELL_DAMAGE_ONLY.items()):
    amount = costs.get(card_name)
    if amount is None:
        amount = costs.get(re.sub(r"[^a-z0-9]", "", card_name.lower()))
    if amount is not None:
        cost_by_row.setdefault(row_name, amount)
# Any alias target reachable from a card name gets that card's cost too.
for key, amount in sorted(costs.items(), key=lambda kv: (_resolve_name(kv[0]) != kv[0], kv[1])):
    target = _resolve_name(key)
    if target != key:
        cost_by_row.setdefault(target, amount)
# A card's summoned children are reachable too (RascalGirl, the Goblinstein
# doctor); they inherit the parent's cost rather than answering 99.
for card_name, spawn in sorted(spawn_all.items()):
    amount = costs.get(card_name)
    if amount is None:
        amount = costs.get(re.sub(r"[^a-z0-9]", "", card_name.lower()))
    if amount is None:
        continue
    for child, _, _ in spawn["children"]:
        cost_by_row.setdefault(child, amount)
        target = _resolve_name(child)
        if target != child:
            cost_by_row.setdefault(target, amount)
cost_by_row = dict(sorted(cost_by_row.items()))
# Body rows a card leaves behind (death spawns) and morph targets are reachable
# from that card too; give them its cost when they are not separately sold.
for card in gamedata["items"]["spells"] + \
        json.load(open(os.path.join(base, "cards.json"), encoding="utf-8"))["items"]:
    mana = card.get("manaCost")
    if mana is None:
        continue
    # The catalogue's summonCharacterData still names a reworked card's
    # retired row (ThreeMusketeer for Three Musketeers); price it by the card.
    summoned = (card.get("summonCharacterData") or {}).get("name")
    if summoned in REWORKED_ROWS:
        cost_by_row.setdefault(summoned, mana)
    for key in ("name", "englishName"):
        label = card.get(key)
        if not label:
            continue
        row = cards.get(_resolve_name(label)) or cards.get(label)
        if not row:
            continue
        for field in ("spawn_character", "spawn_pathfind_morph",
                      "death_spawn_character"):
            child = row.get(field)
            if not child:
                continue
            cost_by_row.setdefault(child, mana)
            target = _resolve_name(child)
            if target != child:
                cost_by_row.setdefault(target, mana)
cost_by_row = dict(sorted(cost_by_row.items()))


with open(out, "w", encoding="utf-8") as fh:
    fh.write("# Generated from the shipped 16.635.8 game data.\n")
    fh.write("# Basic stats for every character/building row, plus projectile stats and\n")
    fh.write("# card-name -> summon-row aliases. Special mechanics are not implied by these.\n\n")
    fh.write("CARDS = {\n")
    for name in sorted(cards):
        fh.write("    %r: %r,\n" % (name, cards[name]))
    fh.write("}\n\nPROJECTILES = {\n")
    for name in sorted(projectiles):
        fh.write("    %r: %r,\n" % (name, projectiles[name]))
    fh.write("}\n\nSPELLS = {\n")
    for name in sorted(spells):
        fh.write("    %r: %r,\n" % (name, spells[name]))
    fh.write("}\n\nALIASES = {\n")
    for name in sorted(aliases):
        fh.write("    %r: %r,\n" % (name, aliases[name]))
    fh.write("}\n\n\n" + FORMATION_TABLE_SOURCE)
    fh.write("\n\nSPAWN_ALL = _FormationTable(%r, %r)\n\nHERO_BY_BASE = %r\n\nHERO_FORMS = %r\n\n"
             "HERO_CARDS = %r\n\nHERO_CARD_PROJECTILES = %r\n\nHERO_GROUP_CARDS = %r\n\n"
             "SPELL_CARDS = %r\n\nCOSTS = {\n"
             % (spawn_all, dict(sorted(spawn_spellings.items())),
                {base: hero for hero, base in sorted(hero_forms.items())},
                {hero: base for hero, base in sorted(hero_forms.items())},
                dict(sorted(hero_cards.items())),
                dict(sorted(hero_card_projectiles.items())),
                frozenset(sorted(hero_group_cards)),
                sorted(spell_cards)))
    for name in sorted(costs):
        fh.write("    %r: %d,\n" % (name, costs[name]))
    fh.write("}\n\n\n# normalize is pure and called per lookup (resolve, cost): memoised.\n")
    fh.write("_NORMALIZED = {}\n\n\ndef normalize(name):\n")
    fh.write("    value = _NORMALIZED.get(name)\n")
    fh.write("    if value is None:\n")
    fh.write("        import re\n")
    fh.write("        value = _NORMALIZED[name] = re.sub(r'[^a-z0-9]', '', name.lower())\n")
    fh.write("    return value\n\n\n")
    fh.write("OVERRIDES = {'Hog Rider': 'HogRider', 'Ice Spirit': 'IceSpirits',\n")
    fh.write("             'The Log': 'LogProjectileRolling', 'Skeletons': 'Skeleton'}\n\n\n")
    fh.write("COST_OVERRIDES = {'Hog Rider': 4, 'Ice Spirit': 1, 'The Log': 2,\n")
    fh.write("                  'Skeletons': 1, 'Fireball': 4, 'Cannon': 3,\n")
    fh.write("                  'Knight': 3, 'Musketeer': 4}\n\n\n")
    fh.write("def resolve(name):\n")
    fh.write("    if name in OVERRIDES:\n")
    fh.write("        return OVERRIDES[name]\n")
    fh.write("    if name in ALIASES:\n")
    fh.write("        return ALIASES[name]\n")
    fh.write("    return ALIASES.get(normalize(name), name)\n\n\n")
    fh.write("def cost(name):\n")
    fh.write("    if name in COST_OVERRIDES:\n")
    fh.write("        return COST_OVERRIDES[name]\n")
    fh.write("    if name in COSTS:\n")
    fh.write("        return COSTS[name]\n")
    fh.write("    value = COSTS.get(normalize(name))\n")
    fh.write("    if value is not None:\n")
    fh.write("        return value\n")
    fh.write("    # A body row name ('Skeleton', 'Ram') is not a card spelling, so look\n")
    fh.write("    # it up by the card that resolves to it rather than answering 99.\n")
    fh.write("    return COST_BY_ROW.get(resolve(name), 99)\n\n\n")
    fh.write("COST_BY_ROW = %r\n" % (cost_by_row,))
    # The card catalogue's real rarity per gamedata card name (the CHARACTER rows
    # all say Common); scaling.card_level_floor reads it for the level floor.
    fh.write("CARD_RARITY = %r\n" % (dict(sorted(
        (c["name"], c["rarity"]) for c in gamedata["items"]["spells"]
        if c.get("name") and c.get("rarity"))),))
    fh.write("COST_NAME_COLLISIONS = %r\n" % (sorted(COST_NAME_COLLISIONS),))
    fh.write("# Retired 2023 row -> the reworked row every card spelling plays.\n")
    fh.write("REWORKED_ROWS = %r\n" % (dict(sorted(REWORKED_ROWS.items())),))
print("cards", len(cards), "projectiles", len(projectiles), "aliases", len(aliases))
print("bytes", os.path.getsize(out))
