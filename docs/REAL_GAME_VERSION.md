# Real game version vs. the simulator's data

Measured **2026-11-30** on `60a2e50`. The question: the simulator's tables are labelled "16.635.8".
How far is that from the live game, what has changed since, what does the live game have that the
engine lacks, and how do we refresh?

## 1. Short answer

| | Value |
|---|---|
| Our data version | **16.635.8** (content sha `062a11e0500c03cc041f123413b1ef1846b539a4`), recorded on client **16.635.13** (`tests/data/replays/*_scenario.json`: `client_version` 16.635.13, `content_version` 16.635.8) |
| What 16.635 is | The **2026-10-27 update** ("New Season: King vs. King", Season 89): client 16.635.1, which shipped data 16.635.1, then 16.635.3 the same day. **Data 16.635.8 was first served on 2026-11-03.** |
| Live client today | **16.635.13** (Google Play/APKPure 160635013, 2026-11-16). Since the required update of 2026-11-19 the server accepts 16.635.10 and newer. |
| Live data today | **16.635.8**. No new data version has been served since 2026-11-03 (crforge `docs/game-versions.md`, updated through 2026-11-28). |
| **Version gap** | **None.** The data in the repo is the data live on 2026-11-30. |
| Balance changes since our data | **0**. Supercell made no balance changes at the start of Season 89. They moved the November changes forward to 2026-10-19 because of the CRL World Finals, and our tables already contain those. |
| Next change | **Season 90, expected 2026-12-07**: Barbarian King (champion), Evo Archer Queen, and about 13 balance changes still at the WIP stage. None of it is live yet (§3.3). |

The game is **current at the table level**, but the engine does not fully reflect those tables.
`generate_card_data.py` merges three sources:
- the 16.635.8 TOML tables;
- an older client JSON catalogue in `src/clasher_new`, last touched in August 2026, which carries pre-2026 columns;
- curated Hog-deck rows in `card_data.py`, which win over the tables.

So several numbers the engine plays with predate the current balance (§4). That drift, not the version gap, is
the real work.

## 2. How the versions were established

- **Client/data pairs.** crforge's `docs/compatibility.md` and `docs/game-versions.md` (github.com/voonhous/crforge,
  main @ `1f4243c4`, 2026-11-28) record every client and data version they have seen:
  - each data version's content sha and first-seen date;
  - the server's minimum-client checks (16.635.1–.9 refused since 2026-11-19; 16.635.10+ accepted, served data 16.635.8);
  - `crforge-data.lock` = `version=16.635.8`, `compatible=16.635.8`.
- **Release dates.** APKPure's version list:

  | Build | Date |
  |---|---|
  | 160635001 | 2026-10-27 |
  | 160635007 | 2026-10-31 |
  | 160635009 | 2026-11-04 |
  | 160635010 | 2026-11-07 |
  | 160635013 | 2026-11-16 |

  The previous line was 160402xxx (16.402, 2026-09-11 to 2026-10-07).
- **Supercell's blog** (supercell.com/en/games/clashroyale/blog), as of 2026-11-30, lists only these posts after 2026-10-27:
  Merge Tactics S12 (11-30), End of Support (11-26), Crown Series (11-25). There is no balance post for November.
- **Spot checks of our tables against the published changes.** Each was computed at level 11 with
  `battle._stat` from the checked-in TOML rows. All 14 match the post-change value:

  | Change | Date | Table value |
  |---|---|---|
  | Dart Goblin 151→143 | 10-19 | `BlowdartGoblinProjectile` 143 |
  | Cannon Cart 212→202, mass 3→6 | 10-19 | 202, Mass 6 |
  | Minion Giant dmg 168→153 | 10-19 | `MinionGiant_Projectile` base 60 → 153 |
  | Minion Giant hit 1.5→1.7 s | 10-05 | HitSpeed 1700 |
  | Barbarian Barrel 232→215 | 10-05 | 215 |
  | Royal Ghost HP 1210→1152, dmg 261→263 | 10-05 | 1152 / 263 |
  | Lava Hound dmg 53→71 | 10-05 | `LavaHoundProjectile` 71 |
  | Golden Knight dmg 161→168 | 10-05 | 168 |
  | Wall Breakers 281→302 | 10-05 | 302 |
  | Elixir Collector life 93→110 s, 13→15 s/elixir | 10-05 | LifeTime 110000, ManaGenerateTimeMs 15000 |
  | Three Musketeers HP 883→906 | 10-05 | `ThreeMusketeer_Rework` 906 |
  | Flying Machine 171→179 | 10-19 | `DartBarrellProjectile` 179 |
  | Skeleton Barrel death dmg 145→163 | 10-19 | `AEO.SkeletonBalloonExplosion` base 64 → 163 |
  | Hero Ice Wizard ability dmg 89→46 | 10-05 | base 18 → 46; snowman 104 → 266, which matches the 266 that the Season 90 WIP list nerfs |

## 3. Dated changelog (battle-relevant only)

"In 16.635.8 tables" means the change is visible in `src/crsim/data/tables` / `hero_forms`. "In engine"
means `card_data_all.py` plays it. Values are at level 11.

### 3.1 Before our data (context: Season 88, all included in 16.635.8)

**2026-10-05, Season 88** (data 16.402.19). Source: riggedroyale.com/blog/clash-royale-balance-changes-october-2026, from Supercell's notes. 21 changes:

| Change | In 16.635.8 tables | Engine row |
|---|---|---|
| Hero Ice Wizard ability damage 89→46 | yes | yes (hero toml) |
| Barbarian Barrel 232→215 | yes | yes |
| Skeletons spawn radius 0.74→0.53 tiles (superseded 10-19) | n/a | engine `SUMMON_RADIUS_OVERRIDES` = 500 |
| Evo Cannon barrage 281→261 | evo table | evo not played |
| Royal Ghost HP 1210→1152 | yes | yes |
| Royal Ghost dmg 261→263 | yes | yes |
| Minion Giant hit speed 1.5→1.7 s | yes | yes |
| Elixir Collector life 93→110 s | yes | yes |
| Elixir Collector 13→15 s per elixir | yes | **no**: row has `mana_generate_time_ms` 9000 |
| Ram Rider 250→271 | yes | yes |
| Goblin Barrel first hit 0.4→0.3 s | yes | not checked |
| Lava Hound dmg 53→71 | yes | yes |
| Lava Hound hit 1.3→1.5 s | yes | yes |
| X-Bow 58→61 | yes | not checked |
| Wall Breakers 281→302 | yes | yes |
| Goblin Drill tower spawn damage 0→20 | yes | not checked |
| Three Musketeers HP 883→906 | yes (`ThreeMusketeer_Rework`) | **no**: plays the old `ThreeMusketeer` row (720 HP, Musketeer projectile) |
| Monk ability cast 0.93→0.7 s | yes | ability not implemented |
| Golden Knight dmg 161→168 | yes | yes |
| Golden Knight dash 5.5→5 tiles | yes (5000) | **no**: `dash_secondary_range` 5500 |
| Evo Elite Barbarians sight 4.5→6 tiles (bug fix) | evo table | evo not played |

**2026-10-19, Season 88 mid-season** (data 16.402.22; the November changes moved forward). Source: riggedroyale.com/blog/clash-royale-mid-season-balance-changes-october-2026, relaying RoyaleAPI. 12 changes:

| Change | In 16.635.8 tables | Engine row |
|---|---|---|
| Cannon Cart 212→202 | yes | yes |
| Cannon Cart mass 3→6 | yes | yes |
| Dart Goblin 151→143 | yes | yes |
| Minion Giant 168→153 | yes | `MinionGiant_Projectile` is an EXT row the generator never emits (§4) |
| Rune Giant buff after death 5→0.5 s | yes | ability not implemented |
| Evo Skeleton Barrel death dmg 192→163 | evo table | evo not played |
| Hero Electro Wizard post-ability delay 0.5→0 s | yes | ability effect not implemented |
| Electro Dragon first hit 0.7→0.5 s | yes | not checked |
| Flying Machine 171→179 | yes | yes |
| Void 2–4 target damage 296→307 | yes | Void spell is inert (`DarkMagic` has no row) |
| Skeleton Barrel death dmg 145→163 | yes (AEO) | **no**: `SkeletonContainer.death_damage` 52 → 133 |
| Skeletons spawn radius 0.53→0.66 tiles (bug fix) | spell row not in repo | engine 500 (0.5 tiles); unverified |

**2026-10-27, client 16.635.1** (data 16.635.1/16.635.3). Source: supercell.com …/release-notes/new-season-king-vs-king/.
- **New Evo Giant.** Pass Royale, Season 89 from 11-02. Table `giant_ev1.toml` + `giant_ev1_spell.toml` present.
- **New Evo Mirror.** Shop from 11-09. Table `mirror_ev1_spell.toml` present.
- **Mechanic fixes:**
  - Mega Knight no longer immune to the Evo Hunter net while jumping.
  - Evo Mega Knight no longer immune to Tornado while attacking.
  - Bandit no longer knocked back by the Evo Wizard shield.
  - Evo Wall Breakers deal death damage when pulled by Fisherman.
  - Evo Battle Ram charge interrupted by Zap while self-pushing.
  - Hero Ice Wizard refunds elixir if defeated before his projectile lands.

  These are client rules: they live in crforge's Java battle core, not in rows.
- **No balance changes.**

**2026-11-03, data 16.635.8** (our version). Served to client 16.635.1 without a client update. Supercell
published no balance notes, and crforge records "Balance notes: not known".

### 3.2 Between 16.635.8 and today (2026-11-30)

| Date | Change | Affects battle |
|---|---|---|
| 2026-11-05 / 11-13 | Clients 16.635.10 / 16.635.13 released, **same data 16.635.8** | no |
| 2026-11-19 | Required update: minimum client 16.635.10, **no new data** | no |
| 2026-11-25 | "Crown Series" announced: best-of-3 duel with four 8-card decks, level caps 11–16 by league | a new mode (deck/level rules only), not a rule change |

**Balance changes affecting existing cards: 0.** New cards, evolutions, heroes or tower troops: 0.

### 3.3 Announced, not live (Season 90, expected 2026-12-07)

These are not to be imported until the data ships.
- **Barbarian King** (Champion, 7 elixir). Pre-release numbers relayed from RoyaleAPI:
  - 3520 HP, 384 dmg, 1.5 s hit;
  - "King Rage" passive;
  - "Gauntlet Grab" pull/stun ability.
- **Evo Archer Queen.** The first champion evolution: cloaked, with 2 Sneaky Archers.
- **WIP balance** (RoyaleAPI, 2026-11-20, 13 cards):

  | Type | Changes |
  |---|---|
  | Nerfs | Hero Ice Wizard (freeze 5→4.5 s, snowman 266→81 HP, no slow on death); Hero Valkyrie (spin damage reduction 15→10%); Royal Chef (first pancake 7→15 s, cooking 38→76 s); Furnace; Evo Elite Barbarians; Evo Battle Ram; Evo Cannon |
  | Buffs | Ram Rider; Royal Giant; P.E.K.K.A (3760→3891 HP, 842→867 dmg); Executioner; Void |
  | Rework | Giant Skeleton (sight 5→5.5 tiles) |

  Our tables hold the pre-change values: P.E.K.K.A 3760/842 and snowman 266.

### 3.4 Longer context (2025-06 → 2026-11)

This content predates 16.635 and is already in our tables. It explains why so many rows exist.

| Date | Content |
|---|---|
| 2025-07-07 | Spirit Empress |
| 2025-09-01 | Vines |
| 2025-11-24 | Heroes introduced (Mini P.E.K.K.A, Musketeer, Knight, Giant) and card level 16 |
| 2026-01 to 2026-10 | 14 more heroes, 18 live in total: Wizard, Ice Golem, Goblins, Mega Minion, Barbarian Barrel, Magic Archer, Balloon, Dark Prince, Bowler, Tombstone, Valkyrie, Berserker, Ice Wizard (09-07), Electro Wizard (10-05) |
| 2026-07-06 | Ronin |
| 2026-08-04 | Hero and Champion abilities (except Boss Bandit's) became single-use per deployment; Void reworked to 5 elixir |
| 2026-09-07 | Minion Giant |

- **Evolutions:** 45 are live. Those added in the window were Inferno Dragon, Skeleton Barrel, Furnace, Baby Dragon, Skeleton Army, Royal Ghost, Royal Hogs, Minion Horde, Princess, Elite Barbarians, Electro Giant, Giant and Mirror.
- **Tower troops:** 4 live (Tower Princess, Cannoneer, Dagger Duchess, Royal Chef). None are new in the window.

Sources: Supercell release notes (june-update-2025, december-update-2025, march-update-2026, june-update-2026,
new-season-k-h-a-o-s, new-season-minion-academy, new-season-shocktober, new-season-king-vs-king), alviran.net hero
and evolution release lists, royaletracker.gg, timesaver.gg, riggedroyale.com. Dates for Hero Ice Golem, Evo Furnace,
Evo Royal Hogs and the tower troops are third-party only.

## 4. Inventory: what ships vs. what the engine plays

### 4.1 What ships in the repo (all 16.635.8)

| Source | Content |
|---|---|
| `src/crsim/data/tables/*.toml` | **233** client `csv_logic` files, among them every evolution of the live game. That is **44 character evos** plus `mirror_ev1_spell` = 45, matching the 45 live. There is also `ronin`, `minion_giant`, `vines`, `three_musketeer_rework`, `chef_tower`, `cannoneer`, `dagger_duchess`, `princesstower`, `king_tower`, plus event rows (`superhogrider`, `triwizardspawn`, …) |
| `src/crsim/data/hero_forms/*.toml` | **18 heroes × (form + spell)**. This is exactly the 18 live heroes: Knight, Giant, Mini P.E.K.K.A, Musketeer, Wizard, Ice Golem, Goblins, Mega Minion, Barbarian Barrel, Magic Archer (`elite_archer`), Balloon, Dark Prince, Bowler, Tombstone, Valkyrie, Berserker, Ice Wizard, Electro Wizard |
| `card_data_all.py` | `CARDS` 277 rows, `PROJECTILES` 133, `SPELLS` 81, `SPAWN_ALL` 66, `HERO_FORMS` 42, `COSTS` 416 keys |
| `src/clasher_new/gamedata.json` | A **146-row card catalogue**, older than 16.635 (last edited 2026-08-12). It drives aliases, costs, card rarity, `SPAWN_ALL` and spell rows |

### 4.2 What the engine plays

For per-card detail see `docs/MECHANICS_MATRIX.md` (142 playable catalogue cards: 438 I / 52 D / 41 M cells) and
the development notes.

| Feature | State |
|---|---|
| Base cards | 132/142 catalogue cards build a body or spell. Kind is missing for TriWizards, SuperKnight, SkeletonWarriors_SpookyChess and GoblinRocketSilo (event cards). Six spells are inert: Mirror, Warmth, GlobalLightning, **Void** (`DarkMagic`), **Goblin Curse**, **Spirit Empress** (`MergeMaiden`) |
| Heroes | 18 hero bodies spawn with their stats, and the cast/charge path works. **Ability effects are not implemented**: hero abilities are data-only |
| Champions | Archer Queen, Golden Knight, Skeleton King, Mighty Miner, Monk, Little Prince, Goblinstein, Boss Bandit and Rune Giant's ability play as plain bodies; `activate_ability` returns false |
| Evolutions | `match_side.py` keeps the evo slot and cycle bookkeeping, but **no evolved form is ever spawned** (CARD_FIDELITY §"evolution"). All 45 evo tables are present and unused |
| Tower troops | Towers are hard-coded `PrincessTower` / `KingTower` (`battle.py:1033`). **Cannoneer, Dagger Duchess and Royal Chef cannot be selected.** `Cannoneer` / `DaggerDuchess` / `TowerPrincess` resolve to `King_*Towers` loadout rows and fail to construct (CARD_FIDELITY.md:419) |
| Modes | 1v1 ladder timeline only (180 s + 120 s overtime, `DEFAULT_TIMELINE`). Not modelled: 2v2, Triple Elixir / C.H.A.O.S, Merge Tactics, Crown Series, boosted-card levels |

### 4.3 Live content missing from the engine

**Cards that are live on ladder but not playable at all.** Their cost resolves to 99 and they are absent from the catalogue and `SPAWN_ALL`:

| Card | Released | Table | `CARDS` row |
|---|---|---|---|
| Vines | 2025-09-01 | `vines.toml` | none |
| Ronin | 2026-07-06 | `ronin.toml` + `ronin_spell.toml` | yes |
| Minion Giant | 2026-09-07 | `minion_giant.toml` | yes, but its projectile `MinionGiant_Projectile` is an `[EXT]` of `MergeMaidenProjectile_Mounted` and is not in `PROJECTILES` |

**Cards that are playable but play an outdated or inert form:**
- **Three Musketeers** plays the pre-rework `ThreeMusketeer` row: 720 HP at level 11, Musketeer projectile. Live is `ThreeMusketeer_Rework`: 906 HP, ranged 80-base shot plus bayonet.
- Void, Goblin Curse, Spirit Empress and Mirror are inert spells (above).
- **Furnace** resolves to the old `FirespiritHut` building (4 elixir). The live Furnace is the reworked
  walking troop `Furnace_rework`: the Oct-2025 notes give its movement speed as "Slow → Medium". That row exists
  in the tables but is not in the catalogue (cost 99).

**Missing systems:**
- 45 evolutions, including the newest Evo Giant and Evo Mirror;
- 18 hero abilities and 9 champion abilities;
- 3 tower troops;
- charge/dash state (Prince, Dark Prince, Battle Ram, Ram Rider, Bandit, Mega Knight, Golden Knight);
- projectile multiplicity (Princess, Hunter, Firecracker);
- projectile child spawns (Goblin Barrel, Barbarian Barrel, Royal Delivery).

See MECHANICS_MATRIX §5.

**Not live yet:** Barbarian King and Evo Archer Queen (2026-12-07).

### 4.4 Engine rows that disagree with the shipped 16.635.8 tables

I compared every `CARDS` / `PROJECTILES` row against the TOML row of the same name: 270 rows, 46 differing numeric
columns. (Throwaway script: compare `snake_case(toml key)` with the generated key.) The differences come from two
causes:

1. **Curated rows win over the tables** (`card_data.py`, `PROTECTED_PROJECTILES`, `SPELL_CROWN_PERCENT_OVERRIDES`).

   | Row | Engine | Table (live) | Note |
   |---|---|---|---|
   | Skeleton hit_speed / load_time | 1000 / 500 | **1100 / 600** | the Oct-2025 Skeletons nerf (1.0→1.1 s) never reached the engine |
   | Musketeer load_time | 200 | 300 | |
   | Cannon hit_speed / load_time | 900 / 0 | 1000 / 100 | |
   | IceSpirits HP | 230 | **215** | level 11 |
   | IceSpiritsProjectile buff_time | 1200 | 1100 | |
   | LogProjectileRolling damage | 290 | **268** | 240 Legendary vs 105 Common, at level 11 |
   | LogProjectileRolling crown % | −80 | −87 | |
   | Fireball crown % | −77 (override) | −70 | the generator calls −77 "the published rule"; the 16.635.8 row says −70 |
   | SnowballSpell crown % / buff_time | −70 / 2500 | −75 / 3000 | |
   | TowerCannonball base | 83 | 79 | |

   Hog Rider, Musketeer, Fireball and Knight HP/damage agree at level 11: they differ only in rarity base.
2. **Columns the TOML merge does not map** keep the older `src/clasher_new` JSON value. The merge maps only the 28
   `FIELD_MAP` columns, and the JSON value sits on the JSON's rarity base. The row's rarity is then forced to Common, so
   these columns scale on the wrong curve:

   | Column | Engine | Table | Engine reads it? |
   |---|---|---|---|
   | Prince charge damage | 1254 | 783 | yes (`movement.py:762`) |
   | Ram Rider ram charge | 1126 | 542 | yes |
   | Battle Ram charge | 691 | 573 | yes |
   | Dark Prince charge | 793 | 532 | yes |
   | Dark Prince shield | 384 | 240 | yes (`battle.py:359`) |
   | Guards shield | 384 | 256 | yes |
   | Mega Knight jump damage | 1136 | 537 | yes (`targeting.py:1518`) |
   | Bandit dash damage | 819 | 389 | yes |
   | Golden Knight dash damage | 793 | 335 | yes |
   | Golden Knight dash range | 5500 | 5000 | |
   | Electro Giant reflect damage | 307 | 192 | |
   | Electro Giant reflect crown damage | 80 | 38 | |
   | Inferno Dragon `variable_damage3` | 896 | 422 | |
   | Inferno Tower `variable_damage3` | 1024 | 847 | |
   | Mighty Miner `variable_damage3` | 1024 | 409 | |
   | Monk `variable_damage3` | 1075 | 422 | |
   | Elixir Collector `mana_generate_time_ms` | 9000 | 15000 | |
   | Ghost invisibility timer | 1800 | 2000 | |
   | Miner crown % | −75 | −80 | |
   | Phoenix egg / Super Hog spawn start | 4300 / 1000 | 3800 / 3000 | |
   | Skeleton Barrel death damage | 133 | 163 | the live value is on `AEO.SkeletonBalloonExplosion` via `DeathAreaEffect`, which the generator does not follow |

## 5. Machine-readable data sources

| Source | Freshness | Licence | Battle stats? | Verdict |
|---|---|---|---|---|
| **crforge `tables` module** (github.com/voonhous/crforge, `tables/`, docs/game-tables.md) | Builds **any** served data version from Supercell's asset CDN by content sha. 16.635.8 is current; crforge moves its lock within days of a new version | Code **Apache-2.0**. The *data* is Supercell's: crforge never ships it and builds it locally ("so that this project never ships the game's data"). Usage falls under Supercell's Fan Content Policy | **Yes, complete.** One JSON per client table: `characters`, `buildings`, `projectiles`, `character_buffs`, `area_effect_objects`, `spells_characters/buildings/other/evolved/hero_form`, `rarities`, `character_abilities`, `actions`, `globals`, `battle_timelines`, `game_modes`, … with EXT inheritance, patches and operators resolved the way the client resolves them | **Recommended** |
| Our checked-in `src/crsim/data/tables/*.toml` | 16.635.8 | Supercell data committed into the repo (same fan-content caveat; crforge avoids committing it) | Raw client TOML. EXT rows are *unresolved*, which is why `MinionGiant_Projectile` and the AEO death damage are lost | Keep as a fixture; do not grow it by hand |
| RoyaleAPI `cr-api-data` (github.com/RoyaleAPI/cr-api-data) | **Stale**: last push 2023-12-18, before heroes, Vines, Ronin and every 2024–2026 balance change | No licence file (`license: null`) | Old `cards_stats_*.json`. Same schema family as `src/clasher_new/*.json` | Rejected |
| Official API (developer.clashroyale.com `/v1/cards`) | Live | Supercell API ToS; key and IP allow-list | No. Names, ids, elixir, rarity, max level and max evolution level only | Useful only to check catalogue membership (which cards exist) |
| Fandom wiki / RoyaleAPI blog | Live | CC BY-SA (Fandom) | Human-readable level-11 stats and balance history | Changelog cross-checks only |

## 6. Refresh plan

There is no version jump to make today. The plan has two goals: make the engine play exactly what 16.635.8
contains, and make the next data version (Season 90) a mechanical import.

**Step 1. Get resolved tables (0.5 day).**

```
git clone https://github.com/voonhous/crforge && cd crforge && git checkout 1f4243c4
./gradlew -q :tables:gameTables -Pcrforge.assetSource=cdn -Pcrforge.dataVersion=16.635.8
```

The output goes to `~/.crforge/tables/16.635.8/*.json`.
- Each file has a header `{table, id, version, content_sha}`, then `rows` by name, each `{index, class, columns}` in the client's own column names.
- Check that the `content_sha` is `062a11e0…539a4`, the sha our replays name.
- Do not commit the output: read it from a local path given by an env var or CLI flag, as crforge does. Optionally keep a small fixture subset for CI.

**Step 2. Teach `generate_card_data.py` the table format (1–2 days).** Replace the three-source merge with one loader:

| Generated output | Comes from |
|---|---|
| `CARDS` | `characters.json` + `buildings.json` rows. All columns go through the existing `snake()`, filtered by `CARD_KEYS`, instead of the 28-entry `FIELD_MAP`. `is_building` is the table the row came from. `death_damage` / `death_damage_radius` / `death_push_back` are taken from the `area_effect_objects` row named by `DeathAreaEffect` when present (Skeleton Barrel) |
| `PROJECTILES` | `projectiles.json` (EXT already resolved, so `MinionGiant_Projectile` appears). `DamageScalingMode` → `damage_mode` as today |
| `SPELLS` | `spells_other` / `area_effect_objects` / `projectiles` by the spell row's `Projectile` / `AreaEffectObject` column |
| Catalogue (`COSTS`, `ALIASES`, `SPAWN_ALL`, card rarity) | `spells_characters` / `spells_buildings` / `spells_other` columns `ManaCost`, `Rarity`, `SummonCharacter`, `SummonNumber`, `SummonRadius`, `SummonCharacterSecond`, `SummonCharacterSecondCount`, `SummonDeployDelay`. This retires `src/clasher_new/gamedata.json` as a source, and Vines, Ronin and Minion Giant become catalogue cards. The exact column names must be read from the built JSON; these are the client names seen in our TOML |
| Evolutions | `spells_evolved` |
| `HERO_BY_BASE` / `HERO_FORMS` | `spells_hero_form` |
| Ability rows | `character_abilities` |
| Scaling curves | `rarities` (replacing the hard-coded tables in `scaling.py`, after a diff) |
| Elixir timeline | `battle_timelines` |

Keep `rarity` = the row's declared rarity (crforge semantics), as the generator already does.

**Step 3. Decide the curated overrides (1 day).** Re-derive each one in §4.4(1) and drop it unless a 16.635.8 recording contradicts the table:
- Skeleton 1000/500;
- Musketeer load 200;
- Cannon 900/0;
- Log 240/−80;
- Fireball −77;
- Ice Spirit 90 HP / 1200;
- TowerCannonball 83.

The replays *are* 16.635.8 recordings, so the table should match them. Where a pin moves, change it and write the reason beside it.

**Step 4. Regenerate and re-pin (1–2 days).** Run the full suite (`test_replay`, `test_harness`, `tools/divergence.py --stream all --no-fold`).
- Expect pinned numbers to move in the breadth tests that read `card_data_all`: charge, shield, dash, death damage, Skeletons, Log, Fireball, Ice Spirit, Elixir Collector.
- Expect first-divergence ticks to move, hopefully later.

**Step 5. Content the data alone cannot fix (engine work, weeks; separate owners).**
- Three Musketeers rework body and attack selection;
- Vines, Void, Goblin Curse, Spirit Empress, Mirror effects;
- evolution spawn (45 rows);
- hero and champion ability effects;
- tower-troop selection (Cannoneer, Dagger Duchess, Royal Chef);
- the client-rule fixes from 2026-10-27 (§3.1), which are Java battle-core rules to port from crforge.

**Step 6. Season 90 (about 2026-12-07+, 0.5 day of data once crforge or we add the pair).**
1. Read the new data version and its content sha from the client fingerprint (crforge `game-versions.md` will list it).
2. Add it to crforge's `tables/src/main/resources/org/crforge/tables/data-versions.json` if crforge has not.
3. Build it into a **separate** folder (`tables/<new version>/`).
4. Keep 16.635.8 for the replay tests: recordings are evidence only for their own data version, and crforge refuses to mix them.
5. Generate a second `card_data_<version>.py` or select the version at runtime.

Barbarian King and Evo Archer Queen also need engine work: a new champion ability, and the champion-evo slot rule.

### Risks to tick-exact tests

- The three replay streams (`knight`, `real_ladder`, `scripted_ladder`) are **16.635.8 recordings**. Refreshing to 16.635.8
  tables cannot invalidate them in principle. But rows they exercise are currently curated (Skeleton, Musketeer, Hog,
  Log, Fireball, Ice Spirit, Cannon), so a pinned tick window may move either way. Decide each override with
  `divergence.py`, not by assumption.
- Rarity-curve change: once every column scales on its declared Common base, values like Mega Knight jump damage and
  Prince charge drop by roughly 40–60%. Tests that pinned the inflated numbers must be re-pinned with the table value
  and a reason.
- Moving to the Season 90 data **will** invalidate every replay-pinned window. Never swap the default version without
  new recordings. Keep versioned tables, as crforge does.
- The CDN fetch depends on Supercell's asset CDN and on crforge's decoder for the current client schema. A new client
  `major.minor` may need a new `schema/<client>.json` from crforge before tables can be built.
- Licensing: committing more Supercell data (the 233 TOML files are already committed) is the conservative risk. Prefer
  building locally, as crforge does.

## 7. Sources

- crforge: `docs/compatibility.md`, `docs/game-versions.md`, crforge's docs/game-tables.md, `crforge-data.lock` @ `1f4243c4` (github.com/voonhous/crforge)
- APKPure version list: apkpure.net/clash-royale/com.supercell.clashroyale/versions
- Supercell blog: supercell.com/en/games/clashroyale/blog/ (King vs. King 2026-10-27, Crown Series 2026-11-25)
- Season 88: riggedroyale.com/blog/clash-royale-balance-changes-october-2026 and …/clash-royale-mid-season-balance-changes-october-2026; royaleapi.com/blog/season-88-balance-final-october-2026 (403 to automated fetch)
- Season 89/90: timesaver.gg/blog/clash-royale-season-89-king-vs-king, timesaver.gg/blog/barbarian-king-clash-royale, riggedroyale.com/blog/clash-royale-new-cards-december-2026, royaleapi.com/blog/season-90-balance-wip-december-2026 (403)
- Heroes and evolutions release order: alviran.net/blog/clash-royale-heroes-list-release-dates-2026/, alviran.net/blog/clash-royale-evolutions-in-order-release-dates-2026/
- RoyaleAPI cr-api-data: github.com/RoyaleAPI/cr-api-data (last push 2023-12-18)
