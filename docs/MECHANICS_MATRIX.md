# Mechanics matrix

Card-by-mechanic measurement of every playable card in the client catalogue, against the
current engine. This file is the single source of truth for "what is wired, what is only data,
and what is absent".

Measured **2026-11-30** on the working tree that became the matrix commit `f3dab4a`; the engine
code in `battle.py`, `targeting_config.py`, `card_data_all.py`, `bridge.py` and
`tools/generate_card_data.py` is unchanged through `cfc8d04` (later commits in that window added
tests and docs). Test counts were re-counted at `cfc8d04`. Facts were produced by throwaway
throwaway scripts (`catalogue_dump.py`, `mech_counts.py`, `build_matrix3.py`,
`firstdiv_mech2.py`) and by `tools/divergence.py`; no file under `src/` was changed by this
measurement.

## 1. Headline

| Measurement | Current value |
|---|---|
| Playable cards in the client catalogue | **142** (146 catalogue rows minus 4 `King_*Towers` tower-loadout rows) |
| Mechanics cells measured | **531** applicable cells across 15 mechanics |
| IMPLEMENTED (`I`) | **438** |
| DATA-ONLY (`D`) | **52** |
| MISSING (`M`) | **41** |
| First divergence, `real_ladder` (level 16) | **tick 396**, `unit_position`, Skeleton id 5000007 at (7113,29679) recorded vs (7112,29680) ours |
| First divergence, `scripted_ladder` (level 11) | **tick 193**, first divergent entity: TombstoneHero id 5000012, HP 529 recorded vs 528 ours; `unit_position` metric first at 202 |
| Replayed ticks | 2430 `real_ladder` / 3052 `scripted_ladder`; plays applied **16/18** and **30/32** |
| Recording streams | **3**: `knight`, `real_ladder`, `scripted_ladder` |
| Pinned tick-window assertions | **15** in `test_replay.py`; tower-HP windows **1257 / 757** (`real_ladder`) and **939 / 507** (`scripted_ladder`) |
| Tests | **79** test files, **1280** test methods (static count at `cfc8d04`); `test_card_names.py` **Ran 18 tests ... OK** |
| Stress | not re-run here; see `src/crsim/tests/stress_battle.py` |

First divergent tick by metric (from `tools/divergence.py --stream all --no-fold`):

| Stream | crowns | elixir | king_hp | princess_hp | unit_existence | unit_position |
|---|---:|---:|---:|---:|---:|---:|
| `real_ladder` | 1129 | 2037 | 1267 | 757 | 595 | **396** |
| `scripted_ladder` | 802 | 302 | 939 | 507 | 202 | **202** (entity first at **193**) |

The README's older `387 / 191` and `CARD_FIDELITY.md`'s `396 / 192` are stale snapshots; this
table is the re-measurement on the tree above. The harness's own pinned ceilings were also
moving under concurrent edits, so the divergence tool is the authoritative read here.

> **Superseded 2026-12-01 (main `6143edf`)** for the two divergence rows and this table:
> `python tools/divergence.py --stream all --no-fold` now gives `real_ladder` crowns 1064,
> elixir 1034, king_hp 1154, princess_hp 752, unit_existence 639, unit_position **627** (first
> divergent entity DartBarrell id 5000011, plays applied 14/18), and **errors on
> `scripted_ladder`** (`AttributeError: 'NoneType' object has no attribute 'target'`, an engine
> crash in `deal_area_damage`). Both streams are crforge outputs, not real-game recordings; the
> benchmark is the real game (the development notes), so these ticks measure distance from
> crforge only. Current numbers live in the development notes.

## 2. How to read the matrix

| Token | Meaning |
|---|---|
| `I` | IMPLEMENTED: the row column (or the engine's equivalent path) is read and a checked-in test pins the behaviour. |
| `D` | DATA-ONLY: the shipped row carries the column, but the engine never reads it (or reads only a different part of the payload). |
| `M` | MISSING: the client catalogue declares the mechanic but no row, engine path, or test exists for it. |
| `-` | Not a mechanic of that card (no projectile, no spawn, no shield, and so on). |

A cell's **row key** is the `Row key` column. For a projectile cell the evidence row is the
projectile name printed in the cell (looked up in `card_data_all.PROJECTILES`). For a spell cell
the row key is `SPELLS['<card>']`. A card whose display name resolves to a body row but is
played through its spell row (for example `RoyalDelivery`) is called out in `to 100%`.

## 3. Feature evidence (row key -> engine -> pin)

| Mechanic | Row key(s) | Engine function | Test that pins it |
|---|---|---|---|
| Cost | `COSTS`, `COST_BY_ROW` | `Battle._cost`, `card_data_all.cost` | `test_card_names.py` (`CostTest`) |
| Body / spell / building | `CARDS[row]`, `SPELLS[name]`, `PROJECTILES[name]` | `Unit.__init__`, `Battle._spawn`, `Battle.play_card` | `test_smoke_all_cards.py`, `test_card_names.py` (`RowSpawnTest`), `test_formation_rules.py` |
| Projectile | `CARDS[row].projectile`, `PROJECTILES[p].damage/radius/speed` | `Battle.launch_projectile`, `Projectile.__init__`, `_tick_projectiles`, `_impact` | `test_projectile_matrix.py` |
| Area radius | `area_damage_radius`, spell `radius`, projectile `radius` | `_impact`, `Battle.deal_area_damage`, `_tick_spells`, `_tick_rolling` | `test_combat.py`, `test_spell_troop_damage.py`, `test_spell_tower_damage.py` |
| Spawn schedule | `spawn_character`, `spawn_number`, `spawn_interval`, `spawn_pause_time`, `spawn_limit`, `spawn_start_time` | `_tick_unit` spawner block, `_queue_children`, `_tick_spells` | `test_spawner_cadence.py`, `test_spawners.py`, `test_graveyard_bombs.py` |
| Death spawn | `death_spawn_character`, `death_spawn_count`, `death_spawn_radius`, `death_spawn_deploy_time` | `Battle.on_death`, `_queue_children` | `test_spawners.py`, `test_graveyard_bombs.py` |
| Death damage | `death_damage`, `death_damage_radius`, `death_push_back` | `Battle.on_death` | `test_graveyard_bombs.py` |
| Buff | `buff_data`, `buff_time`, `buff_on_damage`, `buff_when_not_attacking_time`, `starting_buff_time`, `buff_on_kill_time` | `Zone.__init__`, `_tick_spells`, `_zone_damage_tick`, `_zone_buff_tick`, `_zone_heal_tick`, `Unit.apply_status`; `UnitHitQueries.buff_on_damage` is a no-op | `test_status_effects.py`, `test_status_breadth.py` |
| Shield | `shield_hitpoints` | `HitPoints.shield` / `DamageApplication.damage` exist, but `Unit.__init__` never seeds `shield` from the row | `test_combat.py` (primitive), `test_death_and_clone.py` (DarkPrince row 150 -> unit 0) |
| Clone | `SPELLS['Clone'].buff_data.clone`, `ignore_clone` | `Battle._clone_zone`, `Unit.is_clone` | `test_status_breadth.py` (`CloneTest`), `test_death_and_clone.py` (ignore_clone still missing) |
| Hero form | `HERO_BY_BASE`, `HERO_FORMS` | `Battle._spawn` row override, `Unit.hero_form`, `activate_ability` | `test_hero_forms.py` |
| Ability | hero-form toml `[ABILITY.*]`, client `abilityData` | `Battle.activate_ability` | `test_battle.py` (charge/cooldown), `test_hero_forms.py`, `test_hero_abilities.py` (18 rows), `test_log_event_coverage.py` |
| Target-only flags | `target_only_buildings`, `target_only_troops`, `target_only_towers`, `target_only_king_tower` | `TargetingConfig.for_unit`, candidate filters in `targeting.py` | `test_targeting_matrix.py` (`TargetOnlyBuildingsTest`) |
| Air / ground | `attacks_air`, `attacks_ground`, `flying_height`, spell `hits_air`/`hits_ground`, projectile `aoe_to_air`/`aoe_to_ground` | `TargetingConfig`, `_impact`, `_zone_targets`, `_tick_rolling` | `test_targeting_matrix.py`, `test_harness.py` (`SightAuditTest`) |
| Mobility (charge / dash) | `charge_range`, `dash_cooldown`, `dash_damage`, `dash_count` | `combat.py` and `targeting.py` have charge/dash scaffolding, but `Unit.__init__` never populates it; `UnitMovementRequests.charge_completed`/`dash_landed` are no-ops | `test_combat.py` (`NO_CHARGE` primitive), `test_movement_specials.py` (charge/dash never start) |

## 4. Matrix

`I` = implemented, `D` = data-only, `M` = missing, `-` = not applicable. Values are the shipped
client/row numbers where the card declares one. `YxN` is a declared projectile count; `YxN D`
means one projectile fires and the other N-1 are dropped.

### Troops (100)

| Card | Cost | Row key | Kind | Projectile | AoE | Spawn | Death spawn | Death dmg | Buff | Shield | Clone | Hero | Ability | Target-only | Air/Ground | Mobility |
|---|---:|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Knight | 3 | Knight | body I | --- | --- | --- | --- | --- | --- | --- | --- | KnightHero I | cast D | --- | G I | --- |
| Archer | 3 | Archer | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Goblins | 2 | Goblin | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Giant | 5 | Giant | body I | --- | --- | --- | --- | --- | --- | --- | --- | GiantHero I | cast D | bldg I | G I | --- |
| Pekka | 7 | Pekka | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Minions | 3 | Minion | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Balloon | 5 | Balloon | body I | --- | --- | --- | BalloonBombx1 I | --- | --- | --- | --- | BalloonHero I | cast D | bldg I | G I | --- |
| Witch | 5 | Witch | body I | Y I | 1500 I | Skeletonx4 D | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Barbarians | 5 | Barbarian | body I | --- | --- | --- | --- | --- | --- | --- | --- | BarbLogBarbarianHero I | cast D | --- | G I | --- |
| Golem | 8 | Golem | body I | --- | --- | --- | Golemitex2 I | 140 I | --- | --- | --- | --- | --- | bldg I | A+G I | --- |
| Skeletons | 1 | Skeleton | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Valkyrie | 4 | Valkyrie | body I | --- | 2000 I | --- | --- | --- | --- | --- | --- | ValkyrieHero I | cast D | --- | G I | --- |
| SkeletonArmy | 3 | Skeleton | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Bomber | 2 | Bomber | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Musketeer | 4 | Musketeer | body I | Y I | --- | --- | --- | --- | --- | --- | --- | MusketeerHero I | cast D | --- | A+G I | --- |
| BabyDragon | 4 | BabyDragon | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Prince | 5 | Prince | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | charge 300 D |
| Wizard | 5 | Wizard | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | WizardHero I | cast D | --- | A+G I | --- |
| MiniPekka | 4 | MiniPekka | body I | --- | --- | --- | --- | --- | --- | --- | --- | MiniPekkaHero I | cast D | --- | G I | --- |
| SpearGoblins | 2 | SpearGoblin | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| GiantSkeleton | 6 | GiantSkeleton | body I | --- | --- | --- | GiantSkeletonBombx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| HogRider | 4 | HogRider | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| MinionHorde | 5 | Minion | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| IceWizard | 3 | IceWizard | body I | Y I | 1500 I | --- | --- | --- | stun I | --- | --- | IceWizardHero I | cast D | --- | A+G I | --- |
| RoyalGiant | 6 | RoyalGiant | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| SkeletonWarriors | 3 | SkeletonWarrior | body I | --- | --- | --- | --- | --- | --- | 150 D | --- | --- | --- | --- | G I | --- |
| Princess | 3 | Princess | body I | Y M | 2500 D | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| DarkPrince | 4 | DarkPrince | body I | --- | 1100 I | --- | --- | --- | --- | 150 D | --- | DarkPrinceHero I | cast D | --- | G I | charge 350 D |
| ThreeMusketeers | 9 | ThreeMusketeer | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| LavaHound | 7 | LavaHound | body I | Y I | --- | --- | LavaPupsx6 I | --- | --- | --- | --- | --- | --- | bldg I | A+G I | --- |
| IceSpirits | 1 | IceSpirits | body I | Y I | 1500 I | --- | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| FireSpirits | 1 | FireSpirits | body I | Y I | 2300 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Miner | 3 | Miner | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| ZapMachine | 6 | ZapMachine | body I | Y I | 1800 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Bowler | 5 | Bowler | body I | Y I | 1800 I | --- | --- | --- | --- | --- | --- | BowlerHero I | cast D | --- | G I | --- |
| RageBarbarian | 4 | RageBarbarian | body I | --- | --- | --- | --- | --- | Rage M | --- | --- | --- | --- | --- | G I | --- |
| BattleRam | 4 | BattleRam | body I | --- | --- | --- | Barbarianx2 I | --- | --- | --- | --- | --- | --- | bldg I | G I | charge 300 D |
| InfernoDragon | 4 | InfernoDragon | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| IceGolemite | 2 | IceGolemite | body I | --- | --- | --- | --- | 40 I | IceWizardSlowDown M | --- | --- | IceGolemiteHero I | aura D | bldg I | A+G I | --- |
| MegaMinion | 3 | MegaMinion | body I | Y I | --- | --- | --- | --- | --- | --- | --- | MegaMinionHero I | cast D | --- | A+G I | --- |
| BlowdartGoblin | 3 | BlowdartGoblin | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| GoblinGang | 3 | Goblin | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| ElectroWizard | 4 | ElectroWizard | body I | --- | --- | --- | --- | --- | ZapFreeze D | --- | --- | ElectroWizardHero I | cast D | --- | A+G I | --- |
| AngryBarbarians | 6 | AngryBarbarian | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Hunter | 4 | Hunter | body I | Yx10 D | 70 D | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| AxeMan | 5 | AxeMan | body I | Y I | 1000 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Assassin | 3 | Assassin | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | dash 800 D |
| RoyalRecruits | 7 | Recruit | body I | --- | --- | --- | --- | --- | --- | 94 D | --- | --- | --- | --- | G I | --- |
| DarkWitch | 4 | DarkWitch | body I | --- | --- | Batx2 D | Batx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Bats | 2 | Bat | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Ghost | 3 | Ghost | body I | --- | 1000 I | --- | --- | --- | Invisibility D | --- | --- | --- | --- | --- | G I | --- |
| RamRider | 5 | Ram | body I | --- | --- | RamRiderx1 I | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | charge 300 D |
| MiniSparkys | 4 | MiniZapMachine | body I | --- | --- | --- | --- | --- | ZapFreeze D | --- | --- | --- | --- | --- | A+G I | --- |
| Rascals | 5 | RascalBoy | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| MovingCannon | 5 | MovingCannon | body I | Y I | --- | --- | BrokenCannonx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| MegaKnight | 7 | MegaKnight | body I | --- | 1300 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | dash 900 D |
| SkeletonBalloon | 3 | SkeletonBalloon | body I | --- | --- | --- | SkeletonContainerNewx1 I | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| DartBarrell | 4 | DartBarrell | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Wallbreakers | 2 | Wallbreaker | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| RoyalHogs | 5 | RoyalHog | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| GoblinGiant | 6 | GoblinGiant | body I | --- | --- | SpearGoblinGiantx2 I | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| Fisherman | 3 | Fisherman | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| EliteArcher | 4 | EliteArcher | body I | Y I | 250 I | --- | --- | --- | --- | --- | --- | EliteArcherHero I | cast D | --- | A+G I | --- |
| ElectroDragon | 5 | ElectroDragon | body I | Y I | --- | --- | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| Firecracker | 3 | Firecracker | body I | Y M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| MightyMiner | 4 | MightyMiner | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | MightyMinerLaneSwitch M | --- | G I | --- |
| SuperWitch | 6 | SuperWitch | body I | Y I | --- | Skeletonx4 D | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| ElixirGolem | 3 | ElixirGolem1 | body I | --- | --- | --- | ElixirGolem2x2 I | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| BattleHealer | 4 | BattleHealer | body I | --- | --- | --- | --- | --- | BattleHealerSelf D | --- | --- | --- | --- | --- | G I | --- |
| SkeletonKing | 4 | SkeletonKing | body I | --- | 1300 I | --- | --- | --- | --- | --- | --- | --- | SkeletonKing M | --- | G I | --- |
| SuperLavaHound | 8 | SuperLavaHound | body I | Y I | --- | --- | SuperLavaHound2x2 I | --- | --- | --- | --- | --- | --- | bldg I | A+G I | --- |
| SuperEliteArcher | 5 | SuperEliteArcher | body I | Y I | 250 I | --- | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| ArcherQueen | 5 | ArcherQueen | body I | Y I | --- | --- | --- | --- | ArcherQueenRapid M | --- | --- | --- | ArcherQueenRapid M | --- | A+G I | --- |
| SuperHogRider | 5 | SuperHogRider | body I | --- | --- | SantaPresentx1 D | --- | --- | DummyCollisionBoostEpic M | --- | --- | --- | --- | bldg I | G I | --- |
| GoldenKnight | 4 | GoldenKnight | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | GoldenKnightChain M | --- | G I | dashx10 D |
| SuperIceGolemite | 4 | SuperIceGolemite | body I | --- | --- | --- | --- | 40 I | Freeze M | --- | --- | --- | --- | bldg I | A+G I | --- |
| Monk | 5 | Monk | body I | --- | --- | --- | --- | --- | ShieldBoostMonk M | --- | --- | --- | Deflect M | --- | G I | --- |
| SuperArcher | 3 | SuperArcher | body I | Y I | 250 I | --- | --- | --- | SuperArcherTornado M | --- | --- | --- | --- | --- | A+G I | --- |
| RoyalRecruits_Chess | 7 | Recruit_Chess | body I | --- | --- | --- | --- | --- | --- | 94 D | no-clone D | --- | --- | --- | G I | --- |
| SkeletonDragons | 4 | SkeletonDragon | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| SuperHogRiderTerry | 4 | SuperHogRider_Terry | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | SuperHogJump M | bldg I | G I | dash M |
| SuperMiniPekka | 5 | SuperMiniPekka | body I | Y I | --- | SuperMiniPekkaPancakesx1 D | --- | --- | PancakesCurse D | --- | --- | --- | --- | --- | G I | --- |
| WitchMother | 4 | WitchMother | body I | Y I | --- | --- | --- | --- | VoodooCurse D | --- | --- | --- | --- | --- | A+G I | --- |
| ElectroSpirit | 1 | ElectroSpirit | body I | Y I | --- | --- | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| ElectroGiant | 7 | ElectroGiant | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | bldg I | G I | --- |
| PrinceBuff | 5 | PrinceBuff | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | charge 300 D |
| Phoenix | 4 | Phoenix | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| LittlePrince | 3 | LittlePrince | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | ChampGuardianAbility M | --- | A+G I | --- |
| TriWizards | 7 | --- | body M | --- | --- | --- | --- | --- | ZapFreeze M | --- | --- | --- | --- | --- | --- | --- |
| GoblinDemolisher | 4 | GoblinDemolisher | body I | Y I | 1500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| GoblinMachine | 5 | GoblinMachine | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| SuspiciousBush | 2 | SuspiciousBush | body I | --- | --- | --- | --- | --- | BushInvisibility M | --- | --- | --- | --- | --- | G I | --- |
| SuperKnight | 4 | --- | body M | --- | --- | --- | --- | --- | SuperKnight_ShieldBuff M | --- | --- | --- | --- | --- | --- | --- |
| Goblinstein | 5 | Goblinstein | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | Goblinstein_ability M | --- | G I | --- |
| SkeletonWarriors_SpookyChess | 7 | --- | body M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| GiantBuffer | 4 | GiantBuffer | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | Giantbuffer_ability M | --- | G I | --- |
| Berserker | 2 | Berserker | body I | --- | --- | --- | --- | --- | --- | --- | --- | BerserkerHero I | cast D | --- | G I | --- |
| BossBandit | 6 | BossBandit | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | BossBandit_ability M | --- | G I | --- |
| MergeMaiden_Normal | 3 | MergeMaiden_Normal | body I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| MergeMaiden_Mounted | 6 | MergeMaiden_Mounted | body I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |

### Buildings (16)

| Card | Cost | Row key | Kind | Projectile | AoE | Spawn | Death spawn | Death dmg | Buff | Shield | Clone | Hero | Ability | Target-only | Air/Ground | Mobility |
|---|---:|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Cannon | 3 | Cannon | building I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| GoblinHut | 4 | GoblinHut_Rework | building I | --- | --- | --- | SpearGoblinx1 I | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Mortar | 4 | Mortar | building I | Y I | 2000 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| InfernoTower | 5 | InfernoTower | building I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| BombTower | 4 | BombTower | building I | Y I | 1500 I | --- | BombTowerBombx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| BarbarianHut | 6 | BarbarianHut | building I | --- | --- | Barbarianx3 I | Barbarianx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Tesla | 4 | Tesla | building I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Elixir Collector | 6 | ElixirCollector | building I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Xbow | 6 | Xbow | building I | Y I | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| Tombstone | 3 | Tombstone | building I | --- | --- | Skeletonx2 I | Skeletonx4 I | --- | --- | --- | --- | TombstoneHero I | cast D | --- | G I | --- |
| FirespiritHut | 4 | FirespiritHut | building I | --- | --- | FireSpiritsx1 I | FireSpiritsx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| BarbarianLauncher | 5 | BarbarianLauncher | building I | Y I | 2000 I | Barbarianx1 D | --- | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| GoblinCage | 4 | GoblinCage | building I | --- | --- | --- | GoblinBrawlerx1 I | --- | --- | --- | --- | --- | --- | --- | G I | --- |
| GoblinDrill | 4 | GoblinDrillDig | building I | --- | --- | --- | --- | --- | --- | --- | no-clone D | --- | --- | --- | G I | --- |
| GoblinPartyHut | 5 | GoblinPartyHut | building I | Y I | --- | --- | SpearGoblinx3 I | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| GoblinRocketSilo | 7 | --- | building M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

### Spells (26)

| Card | Cost | Row key | Kind | Projectile | AoE | Spawn | Death spawn | Death dmg | Buff | Shield | Clone | Hero | Ability | Target-only | Air/Ground | Mobility |
|---|---:|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Fireball | 4 | SPELLS['Fireball'] | spell I | Y I | 2500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Arrows | 3 | SPELLS['Arrows'] | spell I | Y I | 3500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Rage | 2 | SPELLS['Rage'] | spell I | --- | 3000 I | --- | --- | --- | Rage I | --- | --- | --- | --- | --- | A+G I | --- |
| Rocket | 6 | SPELLS['Rocket'] | spell I | Y I | 2000 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| GoblinBarrel | 3 | SPELLS['GoblinBarrel'] | spell I | Y I | 1500 I | BarrelGoblinx1 D | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Freeze | 4 | SPELLS['Freeze'] | spell I | --- | 3000 I | --- | --- | --- | Freeze I | --- | --- | --- | --- | --- | A+G I | --- |
| Mirror | 1 | --- | spell M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G M | --- |
| Lightning | 6 | SPELLS['Lightning'] | spell I | --- | 3500 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Zap | 2 | SPELLS['Zap'] | spell I | --- | 2500 I | --- | --- | --- | ZapFreeze I | --- | --- | --- | --- | --- | A+G I | --- |
| Poison | 4 | SPELLS['Poison'] | spell I | --- | 3500 I | --- | --- | --- | Poison I | --- | --- | --- | --- | --- | A+G I | --- |
| Graveyard | 5 | SPELLS['Graveyard'] | spell I | --- | 4000 I | Skeletonx1 I | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Log | 2 | SPELLS['Log'] | spell I | Y I | 1950 I | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Tornado | 3 | SPELLS['Tornado'] | spell I | --- | 5500 I | --- | --- | --- | Tornado I | --- | --- | --- | --- | --- | A+G I | --- |
| Clone | 3 | SPELLS['Clone'] | spell I | --- | 3000 I | --- | --- | --- | clone I | --- | Y I | --- | --- | --- | A+G I | --- |
| Earthquake | 3 | SPELLS['Earthquake'] | spell I | --- | 3500 I | --- | --- | --- | Earthquake I | --- | --- | --- | --- | --- | G I | --- |
| BarbLog | 2 | SPELLS['BarbLog'] | spell I | Y I | 1300 I | Barbarianx1 D | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| Heal | 1 | SPELLS['Heal'] | spell I | --- | 4000 I | --- | --- | --- | Heal I | --- | --- | --- | --- | --- | A+G I | --- |
| Snowball | 2 | SPELLS['Snowball'] | spell I | Y I | 2500 I | --- | --- | --- | stun I | --- | --- | --- | --- | --- | A+G I | --- |
| RoyalDelivery | 3 | SPELLS['RoyalDelivery'] | spell I | Y I | 3000 I | DeliveryRecruitx1 D | Recruitx1 D | 150 D | --- | 94 D | --- | --- | --- | --- | A+G I | --- |
| GlobalClone | 3 | SPELLS['GlobalClone'] | spell I | --- | 30000 I | --- | --- | --- | clone I | --- | Y I | --- | --- | --- | A+G I | --- |
| GoblinPartyRocket | 5 | SPELLS['GoblinPartyRocket'] | spell I | Y M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G I | --- |
| WarmSpell | 1 | --- | spell M | --- | --- | --- | --- | --- | WarmUp M | --- | --- | --- | --- | --- | A+G M | --- |
| GlobalLightning | 1 | --- | spell M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G M | --- |
| DarkMagic | 3 | --- | spell M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G M | --- |
| GoblinCurse | 2 | --- | spell M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G M | --- |
| MergeMaiden | 6 | --- | spell M | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | A+G M | --- |

## 5. To 100%

Grouped by engine feature. "Cards blocked" is the blast radius a fix would unblock; one card can
appear in several groups.

| Engine feature | Missing cells | Cards blocked (blast radius) | Work |
|---|---|---|---|
| Body row absent | `Kind M` (4) | `TriWizards`, `SuperKnight`, `SkeletonWarriors_SpookyChess`, `GoblinRocketSilo` | add the `CARDS` rows (or mark the catalogue rows non-playable); no `Unit` can be built today |
| Inert spell row | `Kind`/`AoE`/`Air` `M` (6) | `Mirror`, `WarmSpell`, `GlobalLightning`, `DarkMagic`, `GoblinCurse`, `MergeMaiden` | give each a `SPELLS` row and an engine effect, or remove it from the playable set; they currently spend and cycle but do nothing |
| Shield seeding | `Shield D` (5) | `SkeletonWarriors`, `DarkPrince`, `RoyalRecruits`, `RoyalRecruits_Chess`, `RoyalDelivery` | `Unit.__init__` should seed `HitPoints.shield/shield_maximum` from `shield_hitpoints`; `DamageApplication` already consumes a shield |
| Charge / dash | `Mobility D/M` (9) | `Prince`, `DarkPrince`, `BattleRam`, `RamRider`, `Assassin`, `MegaKnight`, `GoldenKnight`, `PrinceBuff`, `SuperHogRiderTerry` | populate `TargetingConfig` from `charge_range`/`dash_*` and implement the state machine; today all nine are ordinary walkers |
| Ability effects | `Ability D/M` (27) | 17 hero forms (`Knight`, `Giant`, `Balloon`, `Barbarians`, `Valkyrie`, `Musketeer`, `Wizard`, `MiniPekka`, `IceWizard`, `DarkPrince`, `Bowler`, `IceGolemite`, `MegaMinion`, `ElectroWizard`, `EliteArcher`, `Berserker`, `Tombstone`) plus 10 `abilityData` champions (`MightyMiner`, `SkeletonKing`, `ArcherQueen`, `GoldenKnight`, `Monk`, `SuperHogRiderTerry`, `LittlePrince`, `Goblinstein`, `GiantBuffer`, `BossBandit`) | hero forms have the cast/charge path but no effect; `IceGolemite` applies its first AEO hit only. The 10 champions have no `hero_form` and `activate_ability` returns false |
| On-hit / self buffs | `Buff D/M` (17) | D: `ElectroWizard`, `Ghost`, `MiniSparkys`, `BattleHealer`, `SuperMiniPekka`, `WitchMother`. M: `RageBarbarian`, `IceGolemite`, `ArcherQueen`, `SuperHogRider`, `SuperIceGolemite`, `Monk`, `SuperArcher`, `TriWizards`, `SuspiciousBush`, `SuperKnight`, `WarmSpell` | wire `UnitHitQueries.buff_on_damage` and the `buff_when_not_attacking` timer; carry the client's nested `buffData`/`buffOnDamageData` into the generated rows. `Unit.apply_status` already exists |
| Projectile multiplicity / data | `Projectile D/M` (4), `AoE D` (2) | `Princess` (5 projectiles, 2500 AoE), `Hunter` (10 projectiles), `Firecracker` (explosion projectile, 0 damage today), `GoblinPartyRocket` (0-damage projectile) | implement `multiple_projectiles` / `multiple_targets`; repair `PrincessProjectileDeco` / `FirecrackerProjectile` damage and the `FirecrackerExplosion` sub-projectile |
| Projectile child spawn | `Spawn D` (4) | `GoblinBarrel` (3 Goblins), `BarbLog` (1 Barbarian), `RoyalDelivery` (1 DeliveryRecruit), `BarbarianLauncher` (1 Barbarian) | `_impact` never reads `spawn_character`/`spawn_character_count` from the projectile row; add the child spawn on impact |
| `spawn_start_time` | `Spawn D` (5) | `Witch`, `DarkWitch`, `SuperWitch`, `SuperHogRider`, `SuperMiniPekka` | the spawner starts at the play tick; read the row's `spawn_start_time` as the first wait |
| Spell-row death payload bypass | `Death spawn D`, `Death dmg D` (1 card) | `RoyalDelivery` | the card plays through `SPELLS['RoyalDelivery']`, so `CARDS['RoyalDelivery']`'s `death_spawn_character` and `death_damage` are never reached; either route the spell row's death columns or spawn the recruit from the projectile |
| `ignore_clone` | `Clone D` (2) | `RoyalRecruits_Chess`, `GoblinDrill` | `_clone_zone` clones any non-clone troop; honour `ignore_clone` |
| Target-only towers / king | `Target-only D` (0 playable) | none in the 142; the flag exists in `TargetingConfig` | no shipped playable row declares it, so this is a test-coverage gap, not a card gap |
| Partial status semantics | not counted above | `IceWizard`, `IceSpirits`, `ElectroSpirit`, `Snowball` | a projectile's `buff_time` is applied as a hard stun; the target's slow/hit-speed payload (`target_buff_data`) is not applied. `Freeze` is correctly a full stun |

### Counts by mechanic

| Mechanic | I | D | M | Applicable |
|---|---:|---:|---:|---:|
| Cost | 142 | 0 | 0 | 142 |
| Kind | 132 | 0 | 10 | 142 |
| Projectile | 51 | 1 | 3 | 55 |
| AoE | 43 | 2 | 0 | 45 |
| Spawn | 6 | 9 | 0 | 15 |
| Death spawn | 17 | 1 | 0 | 18 |
| Death damage | 3 | 1 | 0 | 4 |
| Buff | 16 | 6 | 11 | 33 |
| Shield | 0 | 5 | 0 | 5 |
| Clone | 2 | 2 | 0 | 4 |
| Hero form | 17 | 0 | 0 | 17 |
| Ability | 0 | 17 | 10 | 27 |
| Target-only | 19 | 0 | 0 | 19 |
| Air / ground | 132 | 0 | 6 | 138 |
| Mobility | 0 | 8 | 1 | 9 |
| **Total** | **438** | **52** | **41** | **531** |

## 6. Evidence notes

- `test_card_names.py` is the catalogue contract: every shipped display name resolves to exactly
  one row, every card id round-trips, every shipped cost is real, and every reachable row
  constructs. Run quoted for this document: `Ran 18 tests in 4.262s` / `OK`.
- `test_smoke_all_cards.py` pins the no-effect set (`Mirror`, `Clone`, `GlobalClone`, `WarmSpell`,
  `GlobalLightning`, `DarkMagic`, `GoblinCurse`, `MergeMaiden`). The matrix splits that set:
  `Clone`/`GlobalClone` are implemented by `_clone_zone`; the other six are the inert-spell group.
- `test_spawner_cadence.py` explicitly records that `SpawnStartTime` is not read; that is the
  `Spawn D` group, not an inference.
- `test_graveyard_bombs.py` pins the death-damage path on the bomb rows and the Graveyard cadence.
  It does not cover `RoyalDelivery`'s bypassed card-row death payload.
- `test_combat.py` pins the shield primitive (`HitPoints.shield` takes damage first) but no test
  seeds a shield from `shield_hitpoints`; the matrix therefore calls card shields `D`, not `I`.
- `test_status_breadth.py` (`CloneTest`) pins clone count, 1 HP, no shield, idempotence;
  `test_death_and_clone.py` confirms `ignore_clone`, shield preservation and clone-setup state are
  still missing.
- `test_hero_forms.py` pins the 17 hero bodies and their HP; `test_battle.py` pins one charge and
  the cooldown; `test_hero_abilities.py` pins all 18 shipped `[ABILITY.*]` rows' CastTime,
  TriggerDelay, Cooldown and MaxCharges; `test_log_event_coverage.py` pins charges from the event
  log. No test pins a hero's damage/heal/shield/dash effect except `IceGolemite`'s first AEO hit.
- `test_movement_specials.py` records that `charge_range`, `dash_*`, `jump_enabled` and Ghost
  invisibility are never read; that is the `Mobility D/M` and `Buff D` evidence.
- `test_targeting_matrix.py` pins all 19 `target_only_buildings` rows and the air/ground masks;
  `test_harness.py` pins effective sight over effective attack for every row.
