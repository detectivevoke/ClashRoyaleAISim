# Real-game card stats audit

Audit of every ladder card's stats in the engine (`src/crsim`) against the live Clash
Royale game, retrieved **2026-11-30**. Reproduce with:

    python tools/real_stats_snapshot.py --cache <dir>   # rebuild the snapshot (about 10 requests)
    python tools/real_stats_check.py                    # every mismatch, with its cause
    python tools/real_stats_check.py --summary
    python tools/real_stats_check.py --table-sweep      # engine rows vs the shipped tables

The snapshot is `src/crsim/data/real_game/real_game_stats.json`. Every value in it
carries its URL, the page revision timestamp and the retrieval date.

## Current totals (2026-12-01, after the real-data rows merge)

`python tools/real_stats_check.py --summary` on main + the real-data branch
with the checker's card map pointed at the rows
the engine actually plays (`Furnace` -> `Furnace_rework`, `ThreeMusketeers` ->
`ThreeMusketeer_Rework`, `TriWizards` -> `TriWizard`, all via `card_data_all.resolve`
and the formation's first child). The old map expected `FirespiritHut`,
`ThreeMusketeer` and `TriWizards`, which produced 2 false "mapping" mismatches and
compared Furnace against the retired 2023 building, so Furnace looked unfixed. It is
fixed: 727 HP, 179 damage, 1.7 s hit speed, speed 60, air and ground, all matching.

* 131 cards checked, **176 mismatches** (was 188 with the wrong map, 262 at the
  2026-11-30 audit below):
  * **39 engine-side on 12 cards** (the engine is wrong): Berserker, Princess,
    Skeleton Barrel, Suspicious Bush (no damage computed, 4 levels each), Minion Giant
    (153 vs 168 damage), Goblin Drill (plays the 2560 HP dig row, no lifetime/spawn),
    Goblinstein (melee monster row first), Void (no damage), Vines (1.4 s vs 2.0 s, no
    crown damage), Party Rocket (no radius), Rocket Silo (missing), Furnace
    (Fire Spirit every 5.0 s vs the wiki's 7 s spawn speed);
  * 43 wiki-side on 23 cards (engine equals the shipped client table);
  * 94 rarity labels (no stat effect for troops/buildings).
* 119 of 131 cards have no engine-side mismatch.
* Furnace, Three Musketeers and Wizard Trio: no mapping mismatch remains. Their
  remaining rows are a rarity label each, wiki-side display values (Three Musketeers
  first hit, Wizard Trio's primary table, Furnace range 5.5 vs 6), and Furnace's spawn
  cadence above.

### Decisions: stale wiki value vs shipped table (2026-12-01)

Authority order: documented real-game behaviour > shipped tables > crforge. A wiki
value only wins when it is the *newest* documented value; both cases below are older
wiki values, so the data keeps the shipped number and the checker reads the newer
source. Pinned by `test_real_data_rows.StaleWikiValueTest`.

| card | wiki says | shipped table | decision | evidence |
|---|---|---|---|---|
| Minion Giant damage@11 | 168 (Cards table, rev 2026-11-29) | 153 (`MinionGiant_Projectile` base 60) | **table (153)**; wiki stale | Supercell's 2026-10-19 mid-season change "Minion Giant damage 168 -> 153" (riggedroyale.com, relaying RoyaleAPI; docs/REAL_GAME_VERSION.md section 2). The same Cards-table row still shows the pre-2026-10-05 1.5 s hit speed, which the wiki's own Version History corrects to 1.7 s, so the row was not updated after either change. The checker's `PATCH_NOTES` carries the 10-19 value (the snapshot's Version History stops at 10-05). |
| Furnace spawn interval | 7 s (card page, rev 2026-08-14) | 5000 ms (`ACTION.Furnace_rework_continuous_spawn` Interval 5000, StartCounterAt 1950) | **table (5 s)**; card page stale | Supercell 2025-08-04 notes nerfed the reworked Furnace "Spawn Speed: 5s -> 7s" (supercell.com/.../release-notes/august-balance-changes-2). The live 16.635.8 table (cut after the 2026-08-04 Spirit nerf: FireSpirits 215 HP at 11) says 5000, and the newer wiki Cards page Spawners table (rev 2026-11-29) says "1 every 5 seconds", so the spawn speed was restored after 2025-08. A search-engine extract attributes "Spawn Speed: 7s -> 5s (-29%)" as Fire Spirit compensation to Supercell's final August 2026 post, but the fetched page did not show that line, so it is not relied on. The card page is stale in other fields too (1.8 s hit speed vs the Cards table's 1.7 s). The checker now prefers the Spawners table for `spawn_interval_ms`; only Furnace's value changes. |

Open on Furnace (not changed here): whether `StartCounterAt 1950` means the first
spawn at 1950 ms (the generator's `spawn_start_time`) or at 5000 - 1950 = 3050 ms.
No documented source times the first Fire Spirit.

### Re-run after the data follow-ups (2026-12-01)

`python tools/real_stats_check.py --summary` after the decisions above, the
Berserker attack-sequence damage and the AEO death-damage columns: 131 cards,
**167 mismatches** (176 before): 94 rarity labels, 43 `table_agrees`, and **30
engine-side on 9 cards**. Minion Giant (stale wiki, above), Furnace (stale card
page, above) and Berserker (now 40 -> 102 at 11) left the list.

| card | mismatch | root cause | owner |
|---|---|---|---|
| Princess | damage@11..16 None vs 168 | `CHARACTER.Princess` fires `Projectile = PrincessProjectileDeco` (no damage); the damaging arrow is `CustomFirstProjectile = PrincessProjectile` (66 -> 168) of a `GroupProjectiles` volley of 5. The generator drops `CustomFirstProjectile` and the engine has no first-projectile / grouped-volley path | engine (projectile fire path), plus a generator column `custom_first_projectile` once the engine reads it |
| Skeleton Barrel | damage@11..16 None vs 81 | checker attribution: the wiki's `dmg_11` 81 is the Skeletons' hit (32 Common -> 81), not the barrel's; the barrel body is a kamikaze with no attack. Its real damage is the death blast (163 at 11), which the engine deals unscaled (64) | battle.py: level-scale death damage (diff in the data-followups report); checker: compare the barrel's blast, not `dmg_11` |
| Suspicious Bush | damage@11..16 None vs 256 | the 256 is `BushGoblin` (`spawn_damage` 100 -> 256). The bush spawns its two goblins through `DeathAreaEffect = SuspiciousBush_DummyAEO` -> `ActionGroup` (675/625 ms), which neither the generator nor the engine models, so playing the card spawns no goblins | engine (AEO start actions) + generator (death spawn from the action group) |
| Goblin Drill | hp 2560 vs 1313; lifetime, spawn interval missing | the card resolves to `GoblinDrillDig` (the tunnelling body, 1000 HP -> 2560) and the engine leaves it standing; the building `GoblinDrill` (513 -> 1313, 10 s life, goblin every 3 s) is the dig row's `spawn_pathfind_morph` and is never reached | engine (deploy/tunnel morph) |
| Goblinstein | first hit 800 vs 500, range 1200 vs 5500, targets | checker compares the formation's first child (the melee monster `Goblinstein`) with the wiki's primary table, which describes the doctor (`goblinstein_doctor`); no shipped row is read for the monster | checker map (data-followups) |
| Party Rocket | radius None vs 4000 | `GoblinPartyRocket` spell row has radius 0 and fires `GoblinMorphProjectile`; the rocket's area is not generated | generator (data) |
| Rocket Silo | missing | no `GoblinRocketSilo` row in the shipped 16.635.8 tables the generator reads | data refresh (needs the row) then engine |
| Vines | duration 1400 vs 2000, crown damage None | the spell row takes `AEO.Vines_AeO` LifeDuration 1400; the snare lasts `ACTION.Vines_Air_To_Ground` TotalDuration 2000 and the damage is `BUFF.Vines_Trap_Snare_Base` (60 dps, 14 per hit to towers), applied by size-selected EXT buffs the engine does not model | engine (scripted spell) |
| Void | damage and crown damage None | `DarkMagic` is a scripted 3-strike spell whose damage depends on the number of targets; the row has damage 0 | engine (scripted spell) |

### Data-shipped pass (2026-12-01)

`real_stats_check.py --summary`: **166 mismatches** (167 before; Party Rocket
radius left the list). The checker does not compare most of what moved here, so
`src/crsim/tests/test_data_shipped.py` and the card audits / engagement tests pin
it (level 11, real number in brackets):

* Generator reads `VariableDamage2/3` and their times: Inferno Dragon
  35/120/422, Inferno Tower 43/158/847, Mighty Miner 43/204/409 (the 2023 ramps
  scaled as Common gave 256/896, 192/1024, 512/1024). Mighty Miner's shipped
  `VariableDamageTime1` is 2000 (2023: 2250), so its fifth hit is stage two.
* Generator reads the full `IgnoreBuff` list (always a list now).
* The internal area effects troops make read their shipped AEO rows:
  BattleHealerHeal radius 3000, 25 a pulse [4 x 25]; Lumberjack's BarbarianRage
  5.5 s / 1 s / +30% and its damage 179; ElectroWizardZap 192 in 3 tiles;
  IceWizardCold 84 / -30% 2.5 s; FreezeIceGolemite -30% 2.5 s; HealSpirit
  157/s; SkeletonKingGraveyard ring 2500..3500. BattleHealerHeal keeps its 50 ms
  life (the engine's Zone would re-apply a 1000 ms AEO's buff every pulse).
* Projectile `TargetBuff` rows from the tables: Ice Wizard / Snowball /
  Fisherman slow -30% (2023 -35%).
* Party Rocket lands its chained `GoblinMorphAOEDamage` (9999, 0 to towers) in 4
  tiles; the goblin morph is not modelled.
* Rage's own row no longer copies RageDamage's 70: main's
  `_area_object_damage` lands the spawned RageDamage, so the copy dealt 358.
* battle.py: death blasts scale with the dying unit's level on the AEO rarity
  (Balloon 240, Bomb Tower 222, Giant Skeleton 688, Golem 225, Golemite 99, Ice
  Golem 84, Skeleton Barrel 163); a zone's crown share is taken per second then
  cut to one hit (crforge BuffComponent): Tornado 25 a tick [25] (was 26).
* movement.py: the charge/dash columns are read from the body's own row, so the
  Ram Rider's Ram charges [542] (was 271).

Still open (engine, not data): the Ice Golem death slow and the Electro / Ice
Wizard deploy areas need a death/spawn AEO path; Heal
Spirit heals 800 in the engine (buff tail outlives the area) vs ~400 real.

The sections below are the 2026-11-30 baseline audit; rows marked fixed there no
longer appear in the checker output.

## Bottom line (2026-11-30 baseline)

* **The data version gap is zero.** The shipped client tables the engine was built on
  (`src/crsim/data/tables/*.toml`, the "16.635.8" data) already contain the latest
  balance change (2026-10-05: Lava Hound 71 damage / 1.5 s, Royal Ghost 1152 HP,
  Ram Rider 271, X-Bow 61, Wall Breakers 302, Golden Knight 168, Minion Giant 1.7 s,
  Elixir Collector 110 s, Battle Ram 6.5-tile sight; the 2026-09-08 Wizard 0.5 s first
  hit and Zappies 2.3 s). Wherever the engine reads those tables, it matches the live
  game.
* **The errors come from the engine not reading those tables.** There is a second,
  older data set in the repo: `src/clasher_new/*.json` is RoyaleAPI's cr-api-data dump
  of **2023-10-18** (122 of its 125 character rows are byte-identical to cr-api-data
  commit d5461b0a; the other 3 have hand-patched level-11 values), labelled "16.635.8"
  in the generated headers. The curated rows in `src/crsim/card_data.py`, every spell
  row, and every card whose row was renamed by a rework come from that 2023 dump.
* 131 cards checked (every ladder card plus the Tower Princess; 13 event-only cards
  skipped). 262 field mismatches in total:
  * **140 engine-side mismatches on 40 cards** (the engine is wrong): 68 damage, 20
    hit points, 11 crown-tower damage, 9 timing, 8 missing cards, 7 targeting, 3 range,
    3 spawn, 3 first-hit, 2 speed, 2 radius, 2 cost, 1 lifetime, 1 card mapping
    (counts include the derived level 14/15/16 rows);
  * 36 wiki-side mismatches where the engine equals the shipped client table and the
    wiki disagrees (stale wiki numbers or wiki display conventions; listed for
    completeness, not engine bugs);
  * 86 rarity-label mismatches: the engine scales 86 cards' rows with the Common
    table. For troops and buildings this has no stat effect **at or above the card's
    rarity first level** (the shipped tables re-base every row to the Common curve,
    and hit points / damage at levels 11, 14, 15 and 16 all match). Below it the
    Common curve kept scaling down (Archer Queen at side level 9: 828 HP vs real
    1000); since 2026-12-01 `play_card` floors the level at the card's real rarity
    first level (Rare 3, Epic 6, Legendary 9, Champion 11) via
    `scaling.card_level_floor` and `card_data_all.CARD_RARITY`. For spells it is the cause of the largest errors below.
* 91 of 131 cards have no engine-side mismatch at all.

By cause (engine-side): generator override / dropped column 43, spell number from the
2023 dump scaled as Common 34, card reworked but the engine plays the 2023 row 26,
spell row changed since 2023 18, card key / formation / missing row 11, stale curated
2023 row 8.

## Real game state and level convention

| item | value | source |
|---|---|---|
| season | 89, "King vs King" (2 Nov 2026 - ) | wiki Version History |
| latest balance change | 2026-10-05 | wiki Version History |
| card level cap | 16, since the Level 16 Update of 2025-11-24 | wiki card pages' History |
| tournament standard | level 11 (the wiki's Cards tables) | wiki Cards |
| levels per rarity | Common 1-16, Rare 3-16, Epic 6-16, Legendary 9-16, Champion 11-16 | wiki Cards |
| level scaling | base at the rarity's first level x the rarity multiplier / 100, truncated; multipliers 110, 121, 133, 146, 160, 176, 193, 212, 233, 256, 281, 309, 339, 372, 409 ... (Common index = level - 2) | cr-api-data rarities.json; identical to `scaling.py` |
| king tower level | the card level convention is per card; tower troops scale with the king level (`scaling.py` KING_/TOWER_ modes) | unchanged |
| speed tiers | Very Slow 30, Slow 45, Medium 60, Fast 90, Very Fast 120, Ultra Fast 135 | wiki Cards |

`scaling.py`'s rarity tables equal the real multipliers, so level 16 = level 11 x
m[16]/m[11] for every rarity (Common 409/256). The level-scaling code is right; what it is
fed is not always right (see the spell section).

**Speed units (settled 2026-12-01, docs/SPEED_UNIT.md).** The wiki publishes only the
tier number. The engine spends `speed` game units per 50 ms tick (60 -> 1.2 tiles/s), and
that is the real game's convention: the game's own recorded traces move every walking
row its speed column per 50 ms frame (Knight 60, Skeleton 90, Spear Goblin 120, Lava
Hound 45), and 2016 community stopwatch timings (Knight, Giant, Mini P.E.K.K.A, Hog Rider
walking to the enemy tower) agree with the engine and reject the unsourced "60 tiles per
minute = 1.0 tile/s" reading. Pinned by `test_economy_speed.RealGameSpeedScaleTest`.
Not a mismatch.

## Sources

| source | what it gave | freshness |
|---|---|---|
| Clash Royale Fandom wiki via its public MediaWiki API (`https://clashroyale.fandom.com/api.php`) | every card page: Card Infobox (cost, rarity, type), the attribute table (hit speed, first hit, speed, deploy time, range, target, count, transport, lifetime, splash radius, spawn speed, projectile speed), the level-11 `#vardefine` hit points / damage | page revisions 2026-05 .. 2026-11; several pages lag the latest balance changes |
| wiki `Cards` page | tournament-level (11) comparison tables: cost, hit points, damage, attack period, range, count, crown-tower damage, lifetime | more current than the card pages for most 2026 changes |
| wiki `Version History` (revision 2026-11-07) | 19 balance changes newer than both pages, applied as absolute values (`VERSION_HISTORY_OVERRIDES` in `tools/real_stats_snapshot.py`) | current |
| RoyaleAPI cr-api-data (`https://github.com/RoyaleAPI/cr-api-data`, last data commit d5461b0a, 2023-10-18) | raw client columns and rarity multipliers | stale; used to identify the 2023 data inside the engine |
| the repo's own shipped tables `src/crsim/data/tables/*.toml` | current client rows, used to classify causes | current (contain the 2026-10-05 changes) |

royaleapi.com, statsroyale.com and the wiki's HTML pages answer automated clients with a
Cloudflare challenge (HTTP 403), so they were not used; the MediaWiki API is a normal
public endpoint. Where the two wiki sources disagree the checker uses Version History,
then the Cards table, then the card page, and prints the other value as a note. Every
case where the engine equals the shipped client table but the wiki differs was checked
against the shipped table and is listed as wiki-side.

## Top 20 most impactful mismatches

Ranked by how much they change a fight (size of the error x how often the card is
played x whether it changes behaviour, not just a number). Values at level 11 unless
stated; level 16 errors scale with them.

| # | card | engine | real | cause |
|---|---|---|---|---|
| 1 | The Log | 614 damage, 123 to towers | 268, 35 | spell path scales the 2023 LogProjectileRolling (Legendary base 240, -80%) with the Common table; the shipped row is 105 Common, -87% (2.3x too strong, 3.5x to towers) |
| 2 | Lightning | 1689 per strike, 507 to towers | 1057, 265 | 2023 Epic base 660 scaled as Common; shipped LighningSpell is 413 Common, -75% |
| 3 | Poison | 145 per second, 44 to towers | 92, 21 | 2023 Epic buff dps 57 scaled as Common; shipped 36 dps, -78% |
| 4 | Barbarian Barrel | 386 | 215 | 2023 Epic base 151 scaled as Common; shipped BarbLogProjectileRolling 84 (2026-10-05 nerf included) |
| 5 | Tornado | 135 per 0.5 s tick | 84 | 2023 Epic dps 106 scaled as Common; shipped 60 dps at 550 ms, -70% |
| 6 | Heal Spirit | **fixed 2026-12-01**: was the retired Heal spell (no body) | a 1-elixir troop, 215 HP, 110 damage, heals 400 (4 x 100) in 2.5 tiles | `Heal`/28000016 now plays HealSpirit (`generate_card_data.SUMMON_TROOP_SPELLS`); the impact makes the HealSpirit heal area (`Battle._impact_area_effect`, 157/s from the 16.635.8 table); `tests/test_heal_spirit.py` |
| 7 | Minion Giant, Rune Giant, Suspicious Bush | attack any ground unit; Minion Giant deals 0 damage and has no cost | building-only targeting; Minion Giant 168 damage, cost 4 | `generate_card_data.py` FIELD_MAP drops `TargetOnlyBuildings` for table-only rows (also DarkPrinceHero_Mount, GoblinDemolisher_kamikaze_form, Wallbreaker_mini, TombstoneHero_Monster_Active); MinionGiant_Projectile has no damage and the card has no cost row |
| 8 | Furnace | the 2023 building: 848 HP, no attack, Fire Spirit every 5 s, 28 s life | a troop since its rework: 727 HP, 179 damage, 1.7 s, range 6, air & ground, speed 60 | card still plays the 2023 FirespiritHut row; no current row in the shipped tables. **Fixed 2026-12-01**: `Furnace` plays `Furnace_rework` |
| 9 | Three Musketeers | 2023 row: 720 HP, 218 damage, 1.0 s | 906 HP (2026-10-05), 204, 1.3 s | card plays `ThreeMusketeer`; the shipped table has `ThreeMusketeer_Rework`. **Fixed 2026-12-01**: plays `ThreeMusketeer_Rework` |
| 10 | Freeze | 184 damage, 56 to towers, 4.0 s | 148, 38, 3.5 s (2026-09-08) | 2023 spell row (Epic 72) scaled as Common; shipped AEO is 58/15 Common, 3.5 s |
| 11 | Earthquake | 99 per tick, 65 to towers | 81, 49 | 2023 Rare dps 39 scaled as Common; shipped 32 dps, -40% |
| 12 | Rage | 6.0 s, +35%, no damage | 4.5 s, +30%, 179 damage on cast | 2023 spell row; the shipped RageBottle/RageDamage rows are not read |
| 13 | Berserker, Princess | Unit.damage 0 and no damaging projectile (Princess fires `PrincessProjectileDeco`) | 102 and 168 damage | the row the engine reads publishes no damage (not run-verified) |
| 14 | Skeleton (Skeletons, Skeleton Army, Graveyard, Witch, Tombstone, Skeleton King) | 1.0 s hit speed, 500 ms load | 1.1 s, 600 ms | curated `card_data.py` Skeleton row (2023) shadows the table |
| 15 | Royal Delivery | 437 landing damage | 384 | 2023 base 171; shipped 150 |
| 16 | Ice Spirit | 230 HP | 215 | curated 2023 IceSpirits row (90) shadows the table's 84 (2026-08-04 -6%) |
| 17 | Cannon | 0.9 s hit speed, 0 load | 1.0 s, 100 ms | curated 2023 Cannon row |
| 18 | Spell crown-tower shares | Zap 58, Arrows 31/wave, Giant Snowball 54 (2.5 s stun), Rocket 371 | 48, 25, 45 (3.0 s), 342 | 2023 shares (-70/-75/-70/-75) vs shipped (-75 via TowerDamage 19 / -80 / -75 / -77); Miner's row share -75 vs -80 |
| 19 | 8 cards missing | Goblin Curse, Mirror, Rocket Silo, Spirit Empress, Vines, Void, Warmth, Wizard Trio have no engine row; Ronin and Minion Giant have no cost (99) | in the ladder pool | not generated |
| 20 | Musketeer | first hit 800 ms (load 200) | 700 ms (load 300) | curated 2023 Musketeer row; its hit points/damage only agree at level 11 by rounding (340 Rare vs 282 Common) |

Also notable but smaller or uncertain: Goblin Drill is played as `GoblinDrillDig`
(2560 HP) while the wiki gives the drill building 1313 HP; Goblinstein's first body is
the melee monster (range 1.2) while the wiki's primary table is the ranged doctor;
Skeletons' summon radius 500 vs 530 (2026-10-05; settled for 500, see the decision below); Phoenix egg `SpawnStartTime` 4300 vs
3800 and Santa Hog Rider 1000 vs 3000 in the table sweep.

## Skeletons summon radius: decision (2026-12-01)

**The engine keeps 500. The wiki's 530 is a superseded entry, and the audit xfails
are closed as wiki-side** (`test_card_audit_s5` / `s6` `test_summon_radius_500`).

The claim is the wiki Version History for 2026-10-05: "Spawn Radius decreased to
0.53 tiles (from 0.74)". The engine and the shipped data say 500 (0.5 tiles).
Setting 530 moved 29 tick-exact recording pins:
- `test_hero_split_recording` x16, `test_lavahound_damage` x5,
  `test_movement_first_step` x3, `test_projectile_matrix` x2, `test_stress_matrix` x1;
- the real_ladder unit position 1803 -> 2063.

Evidence:
1. **Our data is newer than the change.** Data 16.635.8 was first served on
   2026-11-03. It is still live: no new data was served through 2026-11-30, per
   `docs/REAL_GAME_VERSION.md` §1 and §3.2. That is after both the 2026-10-05
   balance update (data 16.402.19) and the 2026-10-19 mid-season update (data
   16.402.22). The 16.635.8 row cannot predate the change.
2. **The recordings are 16.635.8 battles.** The `knight`, `real_ladder` and
   `scripted_ladder` streams (`REAL_GAME_VERSION.md` §6, "Risks") place the three
   Skeletons on radius 500 tick-exact. The 29 pins above agree with 500 and break
   at 530. They are the closest thing to the live game we have, and they are
   newer than the wiki entry.
3. **The 2026-10-05 number was not final.** Supercell's own notes give no
   Skeletons number, only a tighter spread; 0.74 -> 0.53 is community data from
   RoyaleAPI. The mid-season update of 2026-10-19 lists a Skeletons spawn-radius
   bug fix (0.53 -> 0.66 tiles, relayed from RoyaleAPI; `REAL_GAME_VERSION.md`
   §3.1). So 0.53 was live for two weeks at most. The 0.66 figure is unverified:
   it fits neither the data nor the recordings, and nothing measures it.
4. **The shipped table has no radius column.** `csv_logic__characters__skeleton.toml`
   `[SPELL_CHARACTER.Skeletons]` carries only `StatsTags`. 500 is the summon
   formation the 16.635.8 build produces for the card: crforge's
   `CardPlacement` falls back to the child's collision radius, 500. The client
   JSON's 700 (`gamedata.json`, RoyaleAPI cr-api-data 2023) is older still.

To revisit: when a data version newer than 16.635.8 ships, rebuild its tables and
take the radius its recordings show. Only then re-measure these pins.

## Spells: engine vs shipped table vs wiki (level 11)

The spell rows the engine reads (`card_data_all.SPELLS`) are generated from the 2023
`cards_stats_spell.json` / projectile JSON, whose numbers are bases at the card's own
rarity (Epic base at level 6, Legendary at 9). The cast paths scale them with
`battle._rarity(card)`, which finds no rarity on a spell row and falls back to Common.
The shipped tables' spell rows (AEO / BUFF / PROJECTILE sections) are already re-based
to Common and match the live game, but the generator does not read the AEO and BUFF
sections at all.

| spell | engine (2023 row, Common scaling) | shipped table (Common) | real (wiki) |
|---|---|---|---|
| The Log | 240 -> 614, -80% -> 123 | 105 -> 268, -87% -> 35 | 268, 35 |
| Lightning | 660 -> 1689, -70% -> 507 | 413 -> 1057, -75% -> 265 | 1057, 265 |
| Poison | 57 dps -> 145, -70% | 36 dps -> 92, -78% | 92/s, 21/s |
| Tornado | 106 dps -> 135 per 500 ms | 60 dps at 550 ms -> 84 | 84 |
| Earthquake | 39 dps -> 99, -35% -> 65 | 32 dps -> 81, -40% -> 49 | 81, 49 |
| Freeze | 72 -> 184, 4.0 s | 58 / tower 15 -> 148 / 38, 3.5 s | 148, 38, 3.5 s |
| Barbarian Barrel | 151 -> 386 | 84 -> 215 | 215 |
| Royal Delivery | 171 -> 437 | 150 -> 384 | 384 |
| Zap | 75 -> 192, -70% -> 58 | 75 -> 192, tower 19 -> 48 | 192, 48 |
| Giant Snowball | 70 -> 179, -70% -> 54, 2.5 s | 70 -> 179, -75% -> 45, 3.0 s | 179, 45 |
| Arrows | 48 -> 122/wave, -75% -> 31 | 48 -> 122, -80% -> 25 | 122, 25 |
| Rocket | 580 -> 1484, -75% -> 371 | 580 -> 1484, -77% -> 342 | 1484, 342 |
| Fireball | 325 Rare (curated) -> 688, -77% -> 159 | 269 Common -> 688, -77% -> 159 | 688, 159 |
| Rage | 6.0 s, +35%, no damage | 4.5 s, +30%, RageDamage on cast | 179 damage, 46 to towers |

Fireball, Rocket, Zap, Arrows and Giant Snowball damage are right only because their
2023 base happens to be a Common (or curated Rare) number.

## Engine rows vs the shipped tables (`--table-sweep`)

51 engine values differ from the same row in `src/crsim/data/tables`: 18 rarity
labels (no effect, see above), 7 `target_only_buildings` dropped by the generator,
8 damage, 3 hit points, 3 load time, 2 hit speed, 6 crown-tower shares, 2 area
radii and 2 spawn start times. All 18 non-label values on curated rows (`Cannon`,
`FireballSpell`, `HogRider`, `IceSpirits`, `LogProjectileRolling`, `Musketeer`,
`Skeleton`, `MusketeerProjectile`, `TowerCannonball`) are the 2023 values. HogRider
(800 Rare vs 663 Common) and the Musketeer/MusketeerProjectile pair are different
bases on different curves that happen to land within 1 point of the table at the
audited levels (Hog Rider level 16: 2712 vs 2711), so they are not counted as stat
mismatches; Musketeer's load time is.

## Per-card mismatch table

Levels 14 and 15 are omitted here (they follow level 11 and 16; the checker prints
them). "right" says which side is correct: **real** = the engine is wrong;
**engine (= shipped table)** = the engine equals the current client table and the wiki
is stale or uses a display value (for example Executioner's 2.4 s "attack period" is
the axe's round trip, the row's hit speed is 0.9 s). "first_hit" is
the wiki's First Hit Speed against the engine's `hit_speed - load_time`; the wiki is
not consistent about that column, so treat those rows as low confidence.

| card | field | engine | real | real source | right | likely cause |
|---|---|---|---|---|---|---|
| Arrows | crown_damage@11 | 31 | 25 | wiki Cards table / 3 hits | real | spell row from the 2023 JSON (changed since) (card page says 31) |
| Balloon | hp@11 | 1676 | 1679 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention |
| Barbarian Barrel | damage@11 | 386 | 215 | VH 2026-10-05 | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (other wiki source says 191) |
| Barbarian Barrel | damage@16 | 617 | 344 | VH 2026-10-05 (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Battle Healer | first_hit_ms | 400 | 300 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Berserker | damage@11 | None | 102 | wiki Cards table | real | generator drops a column of the current table (engine computes no damage) |
| Berserker | damage@16 | None | 163 | wiki Cards table (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Cannon | hit_speed_ms | 900 | 1000 | wiki Cards table | real | stale 2023 row (curated card_data.py) shadows the current table |
| Cannon | first_hit_ms | 900 | 1000 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Cannon Cart | damage@11 | 202 | 212 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention |
| Cannon Cart | damage@16 | 323 | 339 | wiki Cards table (derived) | engine (= shipped table) | wiki lag or wiki display convention |
| Dark Prince | hp@11 | 1200 | 1184 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention (other wiki source says 1200) |
| Dark Prince | hp@16 | 1918 | 1894 | wiki Cards table (derived) | engine (= shipped table) | wiki lag or wiki display convention |
| Dark Prince | first_hit_ms | 400 | 600 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Dart Goblin | damage@11 | 143 | 151 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention (other wiki source says 156) |
| Dart Goblin | damage@16 | 229 | 241 | wiki Cards table (derived) | engine (= shipped table) | wiki lag or wiki display convention |
| Earthquake | damage@11 | 99 | 81 | wiki Cards table / 3 hits | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (other wiki source says 84) |
| Earthquake | damage@16 | 159 | 130 | wiki Cards table / 3 hits (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Earthquake | crown_damage@11 | 65 | 49 | wiki Cards table / 3 hits | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 53) |
| Electro Dragon | first_hit_ms | 500 | 800 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Executioner | hit_speed_ms | 900 | 2400 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention |
| Flying Machine | damage@11 | 179 | 171 | wiki Cards table | engine (= shipped table) | wiki lag or wiki display convention |
| Flying Machine | damage@16 | 286 | 273 | wiki Cards table (derived) | engine (= shipped table) | wiki lag or wiki display convention |
| Freeze | damage@11 | 184 | 148 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (other wiki source says 115) |
| Freeze | damage@16 | 294 | 237 | wiki Cards table (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Freeze | crown_damage@11 | 56 | 38 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 35) |
| Freeze | duration_ms | 4000 | 3500 | VH 2026-09-08 | real | spell row from the 2023 JSON (changed since) |
| Furnace | hp@11 | 848 | 727 | wiki Cards table | real | card reworked; engine plays the 2023 row |
| Furnace | hp@16 | 1356 | 1163 | wiki Cards table (derived) | real | card reworked; engine plays the 2023 row |
| Furnace | damage@11 | None | 179 | wiki Cards table | real | card reworked; engine plays the 2023 row (engine computes no damage) |
| Furnace | damage@16 | None | 286 | wiki Cards table (derived) | real | card reworked; engine plays the 2023 row (engine computes no damage) |
| Furnace | hit_speed_ms | 6000 | 1700 | wiki Cards table | real | card reworked; engine plays the 2023 row |
| Furnace | speed | None | 60 | wiki card page | real | card reworked; engine plays the 2023 row |
| Furnace | range | None | 6000 | wiki card page | real | card reworked; engine plays the 2023 row |
| Furnace | targets | Ground | Air & Ground | wiki card page | real | card reworked; engine plays the 2023 row |
| Furnace | spawn_interval_ms | 5000 | 7000 | wiki card page | real | card reworked; engine plays the 2023 row |
| Giant Snowball | crown_damage@11 | 54 | 45 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (card page says 54) |
| Goblin Curse | presence | missing | in game, cost 2 | wiki card page | real | card key / formation / missing row (no engine row for card key 'GoblinCurse' (resolves to 'GoblinCurse')) |
| Goblin Drill | hp@11 | 2560 | 1313 | wiki Cards table | real | generator drops a column of the current table (other wiki source says 202) |
| Goblin Drill | hp@16 | 4090 | 2101 | wiki Cards table (derived) | real | generator drops a column of the current table |
| Goblin Drill | lifetime_ms | None | 10000 | wiki Cards table | real | generator drops a column of the current table |
| Goblin Drill | spawn_interval_ms | None | 3000 | wiki card page | real | generator drops a column of the current table |
| Goblin Gang | first_hit_ms | 400 | 600 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Goblin Hut | spawn_interval_ms | None | 2200 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Goblins | first_hit_ms | 400 | 600 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Goblinstein | first_hit_ms | 800 | 500 | wiki card page | real | card reworked; engine plays the 2023 row |
| Goblinstein | range | 1200 | 5500 | wiki card page | real | card reworked; engine plays the 2023 row |
| Goblinstein | targets | Ground | Air & Ground | wiki card page | real | card reworked; engine plays the 2023 row |
| Graveyard | duration_ms | 9500 | 9000 | wiki card page | real | spell row from the 2023 JSON (changed since) |
| Heal Spirit | body_row | HealSpirit | HealSpirit | client card definition | fixed 2026-12-01 | was: card 'Heal' played the retired spell row 'Heal' |
| Heal Spirit | hp@11 | None | 215 | wiki Cards table | real | generator drops a column of the current table (engine computes no hp) |
| Heal Spirit | hp@16 | None | 344 | wiki Cards table (derived) | real | generator drops a column of the current table (engine computes no hp) |
| Heal Spirit | damage@11 | None | 110 | wiki Cards table | real | generator drops a column of the current table (engine computes no damage) |
| Heal Spirit | damage@16 | None | 176 | wiki Cards table (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Heal Spirit | deploy_time_ms | None | 1000 | wiki card page | real | generator drops a column of the current table |
| Heal Spirit | speed | None | 120 | wiki card page | real | generator drops a column of the current table |
| Heal Spirit | range | None | 2500 | wiki card page | real | generator drops a column of the current table |
| Heal Spirit | targets | None | Air & Ground | wiki card page | real | generator drops a column of the current table |
| Heal Spirit | transport | None | Ground | wiki card page | real | generator drops a column of the current table |
| Heal Spirit | area_radius | None | 1500 | wiki card page | real | generator drops a column of the current table |
| Ice Spirit | hp@11 | 230 | 215 | wiki Cards table | real | stale 2023 row (curated card_data.py) shadows the current table |
| Ice Spirit | hp@16 | 368 | 343 | wiki Cards table (derived) | real | stale 2023 row (curated card_data.py) shadows the current table |
| Lightning | damage@11 | 1689 | 1057 | wiki card page (per hit; Cards table total 3171) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Lightning | damage@16 | 2699 | 1691 | wiki card page (per hit; Cards table total 3171) (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Lightning | crown_damage@11 | 507 | 265 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 286) |
| Minion Giant | cost | None | 4 | wiki Cards table | real | card key / formation / missing row |
| Minion Giant | damage@11 | None | 168 | wiki Cards table | real | generator drops a column of the current table (engine computes no damage) |
| Minion Giant | damage@16 | None | 269 | wiki Cards table (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Minion Giant | targets | Ground | Buildings | wiki card page | real | generator drops a column of the current table |
| Minion Giant | transport | Air | Ground | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Mirror | presence | missing | in game, cost None | wiki card page | real | card key / formation / missing row (no engine row for card key 'Mirror' (resolves to 'Mirror')) |
| Musketeer | first_hit_ms | 800 | 700 | wiki card page | real | stale 2023 row (curated card_data.py) shadows the current table |
| Party Hut | deploy_time_ms | 1000 | 3500 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Party Hut | lifetime_ms | 30000 | 20000 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Party Rocket | radius | None | 4000 | wiki card page | real | spell row from the 2023 JSON (changed since) |
| Phoenix | first_hit_ms | 600 | 500 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Poison | damage@11 | 145 | 92 | wiki Cards table / 8 hits | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Poison | damage@16 | 233 | 147 | wiki Cards table / 8 hits (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Poison | crown_damage@11 | 44 | 21 | wiki Cards table / 8 hits | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 22) |
| Princess | damage@11 | None | 168 | wiki Cards table | real | generator drops a column of the current table (engine computes no damage) |
| Princess | damage@16 | None | 268 | wiki Cards table (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Princess | area_radius | 2500 | 2000 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Rage | damage@11 | None | 179 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (engine computes no damage) |
| Rage | damage@16 | None | 286 | wiki Cards table (derived) | real | spell row from the 2023 JSON (changed since) (engine computes no damage) |
| Rage | crown_damage@11 | None | 46 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (card page says 54) |
| Rage | duration_ms | 6000 | 4500 | wiki card page | real | spell row from the 2023 JSON (changed since) |
| Rascals | hp@11 | 1832 | 1868 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Rascals | hp@16 | 2928 | 2984 | wiki card page (derived) | engine (= shipped table) | wiki lag or wiki display convention |
| Rocket | crown_damage@11 | 371 | 342 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (card page says 371) |
| Rocket Silo | presence | missing | in game, cost 7 | wiki card page | real | card key / formation / missing row (no engine row for card key 'GoblinRocketSilo' (resolves to 'GoblinRocketSilo')) |
| Ronin | cost | None | 5 | wiki Cards table | real | card key / formation / missing row |
| Royal Delivery | damage@11 | 437 | 384 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (other wiki source says 133) |
| Royal Delivery | damage@16 | 699 | 614 | wiki Cards table (derived) | real | spell row from the 2023 JSON (changed since) |
| Rune Giant | targets | Ground | Buildings | wiki card page | real | generator drops a column of the current table |
| Skeleton Army | hit_speed_ms | 1000 | 1100 | wiki Cards table | real | stale 2023 row (curated card_data.py) shadows the current table |
| Skeleton Barrel | damage@11 | None | 81 | wiki card page | real | generator drops a column of the current table (engine computes no damage) |
| Skeleton Barrel | damage@16 | None | 129 | wiki card page (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Skeletons | hit_speed_ms | 1000 | 1100 | wiki Cards table | real | stale 2023 row (curated card_data.py) shadows the current table |
| Skeletons | summon_radius | 500 | 530 | VH 2026-10-05 | engine (= live 16.635.8 data and its recordings) | wiki-side: superseded entry; see "Skeletons summon radius: decision" |
| Spirit Empress | presence | missing | in game, cost 6 | wiki card page | real | card key / formation / missing row (no engine row for card key 'MergeMaiden' (resolves to 'MergeMaiden')) |
| Suspicious Bush | damage@11 | None | 256 | wiki card page | real | generator drops a column of the current table (engine computes no damage) |
| Suspicious Bush | damage@16 | None | 409 | wiki card page (derived) | real | generator drops a column of the current table (engine computes no damage) |
| Suspicious Bush | range | 1600 | 500 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| Suspicious Bush | targets | Ground | Buildings | wiki card page | real | generator drops a column of the current table |
| Tesla | first_hit_ms | 400 | 500 | wiki card page | engine (= shipped table) | wiki lag or wiki display convention |
| The Log | damage@11 | 614 | 268 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (other wiki source says 266) |
| The Log | damage@16 | 981 | 427 | wiki Cards table (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| The Log | crown_damage@11 | 123 | 35 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 40) |
| Three Musketeers | hp@11 | 720 | 906 | VH 2026-10-05 | real | card reworked; engine plays the 2023 row (other wiki source says 883) |
| Three Musketeers | hp@16 | 1152 | 1449 | VH 2026-10-05 (derived) | real | card reworked; engine plays the 2023 row |
| Three Musketeers | damage@11 | 218 | 204 | wiki Cards table | real | card reworked; engine plays the 2023 row |
| Three Musketeers | damage@16 | 349 | 326 | wiki Cards table (derived) | real | card reworked; engine plays the 2023 row |
| Three Musketeers | hit_speed_ms | 1000 | 1300 | wiki Cards table | real | card reworked; engine plays the 2023 row |
| Three Musketeers | first_hit_ms | 800 | 700 | wiki card page | real | card reworked; engine plays the 2023 row |
| Tornado | damage@11 | 135 | 84 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Tornado | damage@16 | 216 | 134 | wiki Cards table (derived) | real | spell number from the 2023 JSON (card-rarity base) scaled as Common |
| Tornado | crown_damage@11 | 23 | 25 | wiki Cards table | real | spell number from the 2023 JSON (card-rarity base) scaled as Common (card page says 29) |
| Vines | presence | missing | in game, cost 3 | wiki card page | real | card key / formation / missing row (no engine row for card key 'Vines' (resolves to 'Vines')) |
| Void | presence | missing | in game, cost 5 | wiki card page | real | card key / formation / missing row (no engine row for card key 'DarkMagic' (resolves to 'DarkMagic')) |
| Warmth | presence | missing | in game, cost 1 | wiki card page | real | card key / formation / missing row (no engine row for card key 'WarmSpell' (resolves to 'WarmSpell')) |
| Wizard Trio | presence | missing | in game, cost 7 | wiki card page | real | card key / formation / missing row (no engine row for card key 'TriWizards' (resolves to 'TriWizards')) |
| Zap | crown_damage@11 | 58 | 48 | wiki Cards table | real | spell row from the 2023 JSON (changed since) (card page says 58) |

Rarity-label mismatches (no stat effect for troops/buildings at or above the rarity's first level, which `play_card` now floors to; the cause of the spell
errors): all 86 are scaled with the Common table; the card rarities are Archer Queen (Champion), Baby Dragon (Epic), Balloon (Epic), Bandit (Legendary), Barbarian Barrel (Epic), Barbarian Hut (Rare), Battle Healer (Rare), Battle Ram (Rare), Bomb Tower (Rare), Boss Bandit (Champion), Bowler (Epic), Cannon Cart (Epic), Clone (Epic), Dark Prince (Epic), Dart Goblin (Rare), Earthquake (Rare), Electro Dragon (Epic), Electro Giant (Epic), Electro Wizard (Legendary), Elixir Collector (Rare), Elixir Golem (Rare), Executioner (Epic), Fireball (Rare), Fisherman (Legendary), Flying Machine (Rare), Freeze (Epic), Giant (Rare), Giant Skeleton (Epic), Goblin Barrel (Epic), Goblin Cage (Rare), Goblin Demolisher (Rare), Goblin Drill (Epic), Goblin Giant (Epic), Goblin Hut (Rare), Goblin Machine (Legendary), Goblinstein (Champion), Golden Knight (Champion), Golem (Epic), Graveyard (Legendary), Guards (Epic), Heal Spirit (Rare), Hunter (Epic), Ice Golem (Rare), Ice Wizard (Legendary), Inferno Dragon (Legendary), Inferno Tower (Rare), Lava Hound (Legendary), Lightning (Epic), Little Prince (Champion), Lumberjack (Legendary), Magic Archer (Legendary), Mega Knight (Legendary), Mega Minion (Rare), Mighty Miner (Champion), Miner (Legendary), Mini P.E.K.K.A. (Rare), Minion Giant (Rare), Monk (Champion), Mother Witch (Legendary), Night Witch (Legendary), P.E.K.K.A. (Epic), Party Hut (Legendary), Party Rocket (Legendary), Phoenix (Legendary), Poison (Epic), Prince (Epic), Princess (Legendary), Ram Rider (Legendary), Rocket (Rare), Ronin (Legendary), Royal Ghost (Legendary), Royal Hogs (Rare), Rune Giant (Epic), Skeleton Army (Epic), Skeleton King (Champion), Sparky (Legendary), Suspicious Bush (Rare), The Log (Legendary), Tombstone (Rare), Tornado (Epic), Valkyrie (Rare), Wall Breakers (Epic), Witch (Epic), Wizard (Rare), X-Bow (Epic), Zappies (Rare).

## Limitations

* Levels 14-16 for the real side are derived from the level-11 value and the real
  multipliers (rounding margin 0.6%); the level-11 values are the wiki's published
  integers.
* The wiki is community-maintained; card pages lag (Lava Hound's page still showed
  53 damage / 1.3 s), and the Cards table and card pages disagree on 43 of 184
  level-11 hit point / damage pairs (more than 1 point apart). The
  checker prints the other source next to every hit point / damage mismatch.
* First-hit, spawn-speed and "attack period" columns are wiki display conventions,
  not raw columns; mismatches there are flagged as low confidence.
* Evolutions, Heroes, champion abilities, death damage, shields of multi-unit cards
  (other than subtracting Guards/Recruits shields) and tower troops other than the
  Tower Princess were not audited.
* Damage the engine computes as "none" (Berserker, Princess, Minion Giant) was read
  from the rows the engine loads, not from a running battle.
