# Real-game engagement matrix

The simulator should behave like the real Clash Royale client, not like crforge, the
third-party reimplementation it was ported from. This matrix collects well-documented
real-game engagements, puts each one through the engine and compares the outcomes.
The executable form is `src/crsim/tests/test_real_engagements.py`: one test per
engagement, and every mismatch is an `@unittest.expectedFailure` whose docstring starts
with `real-game mismatch:`.

- Date: 2026-11-30. Engine at `main` 60a2e50. No engine file was changed.
- Every card and tower is level 11 (tournament standard, the Battle default).
- Result: **129 engagements: 106 match, 23 mismatch.** Run
  `cd src/crsim/tests && python -m unittest test_real_engagements`. The run ends
  `OK (expected failures=23)` and takes about 80 s.
- **Re-run 2026-12-01 on `main` 6143edf:** `Ran 135 tests ... FAILED (expected
  failures=18, unexpected successes=3)`. The unexpected successes are mismatches the
  engine now gets right whose decorators were not removed:
  `test_ram_rider_is_one_body`, `test_arrows_clear_minion_horde`,
  `test_arrows_cover_a_4_tile_radius`. The per-row verdicts below are the 60a2e50
  measurement.
- **Current (2026-12-01, main fa3efa1; see the development notes):** `Ran 135 tests ... OK
  (expected failures=13)`: **135 engagements, 122 match, 13 mismatch**, no unexpected
  successes (the three above were un-decorated). The per-row table below is still the
  60a2e50 measurement; rows that now pass are no longer marked in the test file.
- Confidence: **H** means several independent sources agree, or the number follows from
  documented level-11 stats. **M** means one source, or sources that conflict.

## Sources

| id | source |
|----|--------|
| S1 | Supercell, September 2026 balance changes: Fireball Crown Tower damage 172 to 159 at level 11. https://supercell.com/en/games/clashroyale/blog/release-notes/september-balance-changes-2026 |
| S2 | RoyaleAPI, Season 36 balance (June 2022): The Log's tower share cut to 20%, which gives 58 at level 11. https://cr-api.com/blog/season-36-balance |
| S3 | RoyaleAPI, Season 46 balance (April 2023): Miner's Crown Tower damage at level 11 cut from 58 to 49. https://cr-api.com/blog/season-46-balance |
| S4 | RoyaleAPI and DeckShop tournament-standard damage tables: Poison 728 / 184 (DeckShop 736 / 184), Earthquake 246 / 162 (DeckShop 243 / 159). https://www.deckshop.pro/card/damage and https://royaleapi.com/card/poison/matchup |
| S5 | Official Clash Royale support article on Elixir: x1 for minutes 1-2, x2 for minute 3, overtime x2 for minute 4 and x3 for minute 5. https://support.clashroyale.com/hc/en-us/articles/49484936933403-Elixir |
| S6 | Wikipedia, "Clash Royale": a battle starts with 5 elixir, gains 1 every 2.8 s, caps at 10, lasts 3 min plus overtime. https://en.wikipedia.org/wiki/Clash_Royale |
| S7 | Clash Royale Wiki stats for Mega Knight, quoted by Timesaver.gg and Sportskeeda: 430 spawn damage, 537 jump damage, 268 per hit, jump range 3.5-5 tiles, 3,993 HP. https://timesaver.gg/blog/mega-knight-deck-clash-royale |
| S8 | Bandit: the dash triggers from 4-6 tiles, the Bandit is invulnerable while dashing and the dash hit does double damage. https://sportskeeda.com/esports/how-use-bandit-clash-royale and https://liquipedia.net/clashroyale/Bandit |
| S9 | Supercell, November 2025 balance changes: Elixir Collector produces 1 elixir every 13 s (was 12) and lives 1:33 (was 1:26). https://supercell.com/en/games/clashroyale/blog/release-notes/november-balance-changes-2 |
| S10 | Graveyard: the shipped client logic table `src/crsim/data/tables/csv_logic__characters__graveyard_rework.toml` has 12 spawn actions from 2.2 s to 8.2 s and LifeDuration 9000. A third-party 2026 guide gives 13 over 9 s. The 2017 notes gave 15 over 9 s. https://gamingpromax.com/clash-royale-graveyard-deck/ |
| S11 | King Tower: the shipped client table `csv_logic__characters__king_tower.toml` wakes the King on `king_tower_damaged() \|\| tower_destroyed()`, then waits a 3,300 ms activation. Tornado king activation in practice: https://clashroyale.fandom.com/wiki/Deck:Hog%27Nado and https://www.sportskeeda.com/esports/how-use-tornado-effectively-clash-royale |
| S12 | Clash Royale Wiki card pages (https://clashroyale.fandom.com/wiki/Cards): level-11 HP and damage, troop counts, spell radii (Zap 2.5, Fireball 2.5, Arrows 4 tiles), building lifetimes, Lava Hound's 6 Pups, Golem's 2 Golemites, the Inferno Tower's three-stage ramp, Sparky's charge reset on stun, Ice Wizard's slow, Lumberjack's Rage on death, Miner deploying anywhere, and the pocket opened by a fallen Princess Tower. |
| S13 | Lava Hound bursts into 6 Lava Pups. https://www.clasher.us/clash-royale/card/Lava_Hound |
| S14 | Ram Rider's bola slows by 85% (January 2019) and stops charges. https://clasher.us/clash-royale/card/Ram_Rider |
| S15 | Counters and duel outcomes. RoyaleAPI matchup pages (https://royaleapi.com/card/fireball/matchup). Fireball-vs-Musketeer and Poison-vs-Musketeer guides: https://www.148apps.com/clash-royale/how-to-use-fireball-effectively-in-clash-royale and https://www.touchtapplay.com/what-can-poison-kill-in-clash-royale/ |

The level-11 stats the engine ships come from the client tables (data version 16.635.8).
They match the published level-11 values for every troop and tower checked: Knight
1766/202, Musketeer 720, Wizard 755, Witch 839, Princess 261, Hog Rider 1696/318, Mega
Knight 3993/268, Princess Tower 3052, King Tower 4824, tower shot 109. So the base data
is right. Almost every mismatch below is a rule the engine skips or a stat it scales on
the wrong level curve.

## Mismatches, ranked by how often they matter in real matches

| # | engagement (test) | real outcome (source, confidence) | engine outcome | likely cause |
|---|---|---|---|---|
| 1 | ~~Starting elixir~~ (`test_match_starts_with_6_elixir`) | Resolved 2026-12-01: 6 elixir (client timeline row; current NamuWiki), see `docs/MATCH_RULES.md` M7. The "5" is pre-2018 text | 6 elixir | match; no longer a mismatch |
| 2 | Pocket deploy after a Princess Tower falls (`test_destroyed_princess_opens_the_pocket`) | The attacker may deploy troops in that lane on the enemy side (S12, **H**) | `play_card` refuses | `Battle.can_place_troop` uses fixed half-arena rows and ignores destroyed towers |
| 3 | Arrows radius 4 tiles (`test_arrows_cover_a_4_tile_radius`) | All 6 Minions on a 3-tile ring die (S12, **H**) | All 6 survive; a 2-tile ring loses 2 of 6 | `_spawn` fires only the first arrow of each of the 3 waves, each with ArrowsSpell's 1,400 impact radius plus jitter. The client sprays many arrows over the card's 4,000 radius. |
| 4 | Arrows on a fresh Minion Horde (`test_arrows_clear_minion_horde`) | Kills all 6 (S12, S15, **H**) | 1 Minion survives | Same cause as #3 |
| 5 | Poison total vs a troop (`test_poison_total_damage_is_728`) | 728 over 8 s (S4, **H**) | 1160 (+59%) | The buff's `damage_per_second` (57) is scaled on the Common curve (x2.56). It should use the buff row's Epic curve (x1.6 gives 91/s). |
| 6 | Poison vs a crown tower (`test_poison_crown_damage_184`) | 184 (S4, **H**) | 352 | Same as #5, plus the tower share |
| 7 | Earthquake vs a troop (`test_earthquake_troop_damage_is_246`) | 246 (S4, **H**) | 297 | The buff dps (39) is scaled on the Common curve. It should use the Rare curve (x2.1 gives 82/s). |
| 8 | Earthquake vs a crown tower (`test_earthquake_crown_damage_162`) | 162, or 159 per DeckShop (S4, **M**) | 195 | Same as #7 |
| 9 | Inferno Tower vs Giant (`test_inferno_tower_melts_a_giant`) | The Inferno ramps through 3 stages and melts the Giant (S12, **H**) | Stays at 43 per 0.4 s. The Giant destroys the Inferno, then dies to the towers. | The `variable_damage_time1/2` and `variable_damage2/3` columns are never read. Grep finds no use of them in `src/crsim`. |
| 10 | Miner deploys on the enemy side (`test_miner_can_be_deployed_on_the_enemy_side`) | Anywhere on the arena (S12, **H**) | Refused | `can_place_troop` has no CanDeployOnEnemySide exception. This is already pinned in `test_miner_deploy.py`. |
| 11 | Mega Knight jump (`test_mega_knight_jump_hit_is_537`) | 537 (S7, **H**) | 1136 | `dash_damage` (444) is scaled on the Common curve. It should use the Legendary curve (x1.21 gives 537). match (fixed in e9905f7): shipped DashDamage column, engine 537. |
| 12 | Mega Knight spawn damage (`test_mega_knight_spawn_damage_is_430`) | 430 area damage on landing (S7, **H**) | None (the first hit is the normal 268) | MegaKnightAppear spawn damage is not ported |
| 13 | Bandit dash (`test_bandit_dash_hit_is_388`) | 388 (2 x 194) (S8, S12, **H**) | 819 | `dash_damage` (320) is scaled on the Common curve. It should use the Legendary curve (x1.21). |
| 14 | Ram Rider (`test_ram_rider_is_one_body`) | One Ram Rider (S14, **H**) | Keeps spawning `Ram` bodies: 7 at 1 s, 47 at 2 s, 127 at 4 s | The `Ram` row's spawn columns (the rider attachment) are run as a repeating spawner |
| 15 | Prince charge (`test_prince_charge_hit_is_782`) | 782 (2 x 391) (S12, **H**) | 1254 | `damage_special` (490) is scaled on the Common curve. It should use the Epic curve (x1.6). |
| 16 | Ice Wizard slow (`test_ice_wizard_slows_its_target`) | Each hit slows the target by 35% (S12, **H**) | No slow (status multiplier stays 1.0) | The projectile's target buff (ice_wizardProjectile's slow) is not applied |
| 17 | Zap resets Sparky (`test_zap_resets_sparky_charge`) | A stun resets the charge, so the next shot needs a full reload (S12, **H**) | The shot is delayed only by the 0.5 s stun (tick 121 to 131) | A stun pauses the ZapMachine load timer but does not reset it |
| 18 | Graveyard skeleton count (`test_graveyard_spawns_12_skeletons`) | 12 Skeletons from 2.2 s to 8.2 s (S10, **M**: 13 per a third-party guide) | 15 from 2.2 s to 9.2 s | The engine uses the legacy SPELLS row (9.5 s, one Skeleton every 500 ms) instead of the shipped `Graveyard_rework` action group |
| 19 | Guards card (`test_guards_card_is_3_guards`) | 3 Guards (S12, **H**) | 1 | `ALIASES['Guards']` maps straight to the `SkeletonWarrior` row, so the `SkeletonWarriors` formation in `SPAWN_ALL` is skipped. match (fixed in 73356e8): engine 3 |
| 20 | Wall Breakers card (`test_wall_breakers_card_is_2`) | 2 (S12, **H**) | 1 | Same alias problem: `Wallbreaker` instead of `Wallbreakers`. match (fixed in 73356e8): engine 2 |
| 21 | Elite Barbarians card (`test_elite_barbarians_card_is_2`) | 2 (S12, **H**) | 1 | Same alias problem: `AngryBarbarian` instead of `AngryBarbarians`. match (fixed in 73356e8): engine 2 |
| 22 | Lumberjack death (`test_lumberjack_drops_rage_on_death`) | Drops a Rage spell where it dies (S12, **H**) | Rage zone after the bottle's 500 ms fall: match (2026-12-02; the test used to look one tick after the death) | `DEATH_SPAWN_ACTIONS` RageBarbarian -> RageBarbarianBottle -> BarbarianRage |
| 23 | Elixir Collector (`test_elixir_collector_produces_elixir`) | +1 elixir every 13 s for 93 s (S9, **H**) | Never adds elixir. It lives 110 s. | The `mana_collect_amount`, `mana_generate_time_ms` and `mana_on_death` columns are never read. The shipped row is also older than the November 2025 change (9 s, 110 s). |

Five causes account for most of the mismatches:

- **Wrong rarity curve for secondary stats.** Buff dps, `damage_special` and `dash_damage`
  are scaled as Common: Poison, Earthquake, Prince, Bandit and Mega Knight (#5-8, 11, 13,
  15). The primary `damage` and `hitpoints` columns are already right at level 11, so
  this is one scaling rule.
- **Unported mechanics.** Inferno ramp, Mega Knight spawn damage, Ice Wizard slow, Sparky
  reset, Lumberjack Rage, Elixir Collector production, pocket and Miner deployment (#2,
  9, 10, 12, 16, 17, 22, 23).
- **Card-name aliases that skip the formation.** Guards, Wall Breakers, Elite Barbarians
  (#19-21).
- **Spell geometry.** Arrows (#3-4).
- **Old crforge data where the shipped client tables are newer.** Graveyard, Elixir
  Collector (#18, #23).

## Matches

| engagement (test) | real outcome (source, conf.) | engine outcome |
|---|---|---|
| **Spell kill thresholds (single frozen target)** | | |
| Zap vs Skeleton / Bat / Spear Goblin | All die: 192 vs 81 / 81 / 133 (S12, H) | All die |
| Zap vs Goblin | Survives on 10 HP (S12, H) | 10 HP |
| Zap vs Minion | Survives on 38 HP (S12, H) | 38 HP |
| Log vs Princess / Dart Goblin / Goblin | All die: 290 vs 261 / 261 / 202 (S12, H) | All die |
| Log vs Archer | Survives on 14 HP (S12, H) | 14 HP |
| Arrows vs Archer / Minion / Firecracker | All die (S12, H) | All die |
| Snowball vs Bat | Dies (S12, H) | Dies |
| Snowball vs Goblin | Survives on 23 HP (179 dmg) (S12, M) | 23 HP |
| Fireball vs Musketeer | Survives on 31 HP (689 vs 720) (S1, S15, H) | 31 HP |
| Fireball vs Wizard / E-Wiz / Witch / Barbarian | Survive on 66 / 25 / 150 / 27 HP (S12, H) | Same |
| Fireball vs Magic Archer | Dies (529 HP) (S12, H) | Dies |
| Fireball + Zap vs Wizard | Dies (S15, H) | Dies |
| Fireball + Log vs Witch / Musketeer | Both die (S15, H) | Both die |
| Rocket vs Executioner / Elixir Collector | Both die (1484 dmg) (S12, H) | Both die |
| Rocket vs Bowler | Survives on 597 HP (S12, H) | 597 HP |
| Lightning vs Musketeer | Dies (S12, H) | Dies |
| Poison vs a Musketeer that stays inside | Dies (728 vs 720) (S4, S15, H) | Dies (the engine over-damages, see #5) |
| **Swarms and radii** | | |
| Zap on Bats / Skeleton Army right after deploy | All die (S12, H) | All die |
| Zap on Goblin Gang | 3 Spear Goblins die, 3 Goblins live (S12, H) | Same |
| Log on Goblin Gang / Skeleton Army | All die (S12, H) | All die |
| Zap on Minion Horde | All 6 survive (S12, H) | All 6 survive |
| Zap radius 2.5 tiles | 6 Knights on a 2.3-tile ring all hit (S12, H) | All hit |
| Fireball radius 2.5 tiles | 6 Knights on a 2.3-tile ring all hit (S12, H) | All hit |
| **Crown-tower damage** | | |
| Fireball | 159 (S1, H) | 159 |
| The Log | 58 (S2, H) | 58 |
| Zap | 58 (S12, M) | 58 |
| Arrows | 93 (S12, M) | 93 |
| Rocket | 371 (S12, M) | 371 |
| Miner per hit | 49 (S3, H) | 49 |
| **Crown towers** | | |
| Princess / King Tower HP | 3052 / 4824 (S12, H) | 3052 / 4824 |
| Princess Tower vs Skeleton / Goblin / Minion | 1 / 2 / 3 shots (S12, H) | 1 / 2 / 3 |
| Princess Tower shot | 109 every 0.8 s, 17 shots to kill a Knight (S12, H) | Same |
| King Tower shot | 109 every 1.0 s (S12, H) | Same |
| Lone Hog Rider at a Princess Tower | The Hog dies and the tower survives damaged (S12, H) | Same |
| King stays asleep while a Hog hits a Princess | Asleep (S11, H) | Asleep |
| A spell hitting the King wakes it | Wakes after 3.3 s (S11, H) | Wakes |
| A Princess Tower falls | +1 crown, the King wakes, the game goes on (S11, S12, H) | Same |
| The King Tower falls | 3 crowns, game over (S12, H) | Same |
| Tornado drags a Hog onto the King | The King wakes (S11, H) | Wakes, because the Hog hits the King |
| Freeze on a Princess Tower | The tower stops firing for about 4 s (S12, H) | No damage for 3.5 s, then shooting resumes |
| **Duels (equal level)** | | |
| Knight vs Valkyrie | Valkyrie wins (S15, H) | Valkyrie wins with 291 HP |
| Mini P.E.K.K.A vs Knight | Mini P.E.K.K.A wins (S15, H) | Wins with 784 HP |
| Mini P.E.K.K.A vs Valkyrie | Mini P.E.K.K.A wins (S15, H) | Wins with 592 HP |
| P.E.K.K.A vs Mega Knight | P.E.K.K.A wins (S15, H) | Wins with 2420 HP |
| Prince vs Knight | Prince wins (S15, H) | Prince wins (helped by the over-scaled charge, #15) |
| Knight vs Musketeer, point blank | Knight wins (S15, M) | Knight wins with 894 HP |
| Valkyrie vs Skeleton Army / Goblin Gang | Valkyrie wins (S15, H) | Wins |
| Skeleton Army vs Mini P.E.K.K.A / P.E.K.K.A / Knight | Skeleton Army wins (S15, H) | Skeleton Army wins |
| Minion Horde vs Baby Dragon | Minion Horde wins (S15, H) | Minion Horde wins |
| Wizard vs Skeleton Army | Wizard wins (S15, H) | Wizard wins |
| **Movement, targeting, pulls** | | |
| Hog Rider jumps the river | Crosses off the bridge (S12, H) | Crosses at x 11000-12900 |
| Knight uses the bridge | Crosses on the bridge (S12, H) | Crosses at x 13000-14100 |
| Minions fly straight over the river | Yes (S12, H) | Crosses at x ~10000-11000 |
| Giant ignores a Knight | Yes (S12, H) | The Knight is never hit |
| Lava Hound ignores a Musketeer | Yes (S12, H) | The Musketeer is never hit |
| Center Cannon pulls a Hog off both towers | No tower damage (S12, H) | Both towers keep 3052 |
| Log pushes back a Giant | Every ground troop is pushed (S12, H) | Pushed 700 units (Giant, Golem, P.E.K.K.A, Knight) |
| Log / Earthquake vs air | No damage (S12, H) | No damage |
| Zap vs air | Hits (S12, H) | 192 |
| **Card mechanics** | | |
| Skeleton Army 15, Minion Horde 6, Bats 5, Goblin Gang 3+3, Barbarians 5, Royal Hogs 4, Royal Recruits 6, Rascals 1+2, Goblin Barrel 3 | (S12, H) | All match |
| Ice Spirit freezes its target | Yes (S12, H) | Frozen for about 1 s |
| Clone copies have 1 HP | Yes (S12, H) | 1 HP |
| Golem dies into 2 Golemites | Yes (S12, H) | 2 |
| Lava Hound dies into 6 Pups | Yes (S13, H) | 6 |
| Tombstone releases 4 Skeletons at end of life | Yes (S12, H) | 4 |
| Cannon / Inferno Tower lifetime | 30 s after a 1 s deploy (S12, H) | 31 s from the play |
| Graveyard's first Skeleton | 2.2 s after cast (S10, M) | 2.2 s |
| Prince charge beats a normal hit, then normal hits follow | Yes (S12, H) | Yes (the value is wrong, #15) |
| Bandit dashes from range, then hits normally | Yes (S8, H) | Yes (the value is wrong, #13) |
| Sparky fires every 4 s | 4 s hit speed (S12, H) | 80 ticks |
| **Elixir and clock** | | |
| 1 elixir every 2.8 s | (S5, S6, H) | 10,000 units per 56 ticks |
| Elixir caps at 10 | (S6, H) | Caps |
| x2 in the last regulation minute | 1 / 1.4 s from 2:00 (S5, H) | Same |
| Overtime x2, then x3 in its last minute | (S5, H) | x2 at 185 s, x3 from 240 s |
| A tie at 3:00 goes to overtime | (S5, S6, H) | Same |
| A crown lead wins at 3:00 | (S6, H) | Same |
| The first crown in overtime wins | (S12, H) | Same |
| Overtime ends at 5:00 with a tiebreaker | (S5, H) | The tiebreaker starts at tick 6000 |

## Not covered (and why)

Some engagements were left out because no current number could be sourced reliably, or
because the engine's number could not be pinned to a real one:

- Golem, Balloon and Giant Skeleton death damage. The engine deals the unscaled row value
  (140 / 150 / 334). The 2025-2026 patches changed these, and no current level-11 value
  was found.
- Lightning's crown share, Freeze damage, Tornado damage.
- Exact troop-duel HP remainders. Real sources give winners, not HP.
- Hog Rider bridge-to-tower time.
- Goblin Barrel flight time.
- Exact pull tiles. The pull test uses a center Cannon at (9000, 11500), 3.5 tiles from the river.

Each of these is a candidate for an in-game recording.

## Part 2: the wider benchmark (2026-12-01)

The executable form is `src/crsim/tests/test_real_engagements_2.py` (same contract as
part 1: one test per engagement, every mismatch an `@unittest.expectedFailure` whose
docstring starts `real-game mismatch:`). It imports part 1's helpers and adds pulls,
death damage, ramps, resets, knockback, timings and river crossing.

- Engine at `main` 8fbaa77. No engine file was changed.
- Level 11 for every card and tower unless a test says otherwise.
- Result: **193 engagements: 144 match, 49 mismatch (#16 flipped at merge onto the deploy-mask main, then fixed by running the movement visit for attacking units).** Run
  `cd src/crsim/tests && python -m unittest test_real_engagements_2`. It ends
  `OK (expected failures=50)` in about 20 s.
- **Current (2026-12-01, main fa3efa1; see the development notes):** `Ran 198 tests ... OK
  (expected failures=42)`: **198 engagements, 156 match, 42 mismatch.** The per-row table
  below is the 8fbaa77 measurement; the test file's markers are authoritative.
- Confidence as in part 1: **H** = several sources agree, or an official patch note, or
  a rule that follows from documented level-11 stats; **M** = one source, or sources
  that conflict.

### Sources (part 2)

| id | source |
|----|--------|
| T1 | Fandom "Cards" comparison tables at level 11 (revision 2026-11-29) and card-page level-11 variables, plus the Fandom Version History entries after that revision. Checked in as `src/crsim/data/real_game/real_game_stats.json` (`wiki_cards_table`, `wiki_vars_11`, `version_history`), retrieved 2026-11-30. https://clashroyale.fandom.com/wiki/Cards |
| T2 | Supercell, June 2026 balance changes. Spell crown-tower damage: Arrows 93→75, Earthquake 159→147, Fireball 207→172, Freeze 45→37, Giant Snowball 54→45, Lightning 286→265, Poison 184→168, Rage 54→45, Rocket 371→342, The Log 41→35, Zap 58→48. Also Graveyard 13→12 Skeletons, Tesla 25 s lifetime. https://supercell.com/en/games/clashroyale/blog/release-notes/june-balance-changes-2026 |
| T3 | DeckShop damage table at level 11: The Log 268, Earthquake 243 (troops) / 849 (buildings), Poison 736, Lightning 1057, Royal Delivery 384, Barbarian Barrel 215, Tornado 84, Rage 179. https://www.deckshop.pro/card/damage |
| T4 | The Log's troop damage after the 2025 changes (266 → 268 in September 2025). https://mobilematters.gg/news/clash-royale/september-2025-balance-changes |
| T5 | RoyaleAPI, King Level 14 (2021): Princess Tower 4032 HP / 144, King Tower 6408 HP at level 14. https://royaleapi.com/blog/king-level-14 |
| T6 | River jumpers: the Fandom Epic page ("his trusty pony can also jump over the river, just like a hog") and Sportskeeda's Royal Hogs guide ("they can jump across the river"). https://clashroyale.fandom.com/wiki/Epic and https://www.sportskeeda.com/esports/how-use-royal-hogs-clash-royale |
| T7 | Freeze duration 4 s → 3.5 s on 2026-09-08 (T1 version history; seemeta summary). https://seemeta.com/en/clash-royale/balance-changes |
| T8 | Supercell, February 2022 balance changes: Prince and Dark Prince "can now jump over the river". https://supercell.com/en/games/clashroyale/blog/release-notes/balance-changes-feb-2022-2 |
| S12 | As in part 1: the Clash Royale Wiki card pages for mechanics (shields absorb the hit that breaks them, building-only targeting, air/ground targets, knockback, Lightning hits the 3 highest-HP targets and stuns, Inferno resets on a stun, Ice Golem death nova, Electro/Ice Wizard deploy effects). |

### Conflicts with part 1

T2 and T3/T4 are newer than four part-1 rows that still "match" because they pin the
engine's old numbers: `test_zap_crown_damage_58`, `test_arrows_crown_damage_93`,
`test_rocket_crown_damage_371`, `test_log_crown_damage_58` and
`test_archer_survives_log_on_14_hp` (Log 290). The live values are Zap 48, Arrows 75,
Rocket 342, Log 35 to towers and Log 268 to troops; part 2 pins those as mismatches.
Part 1's owner should re-pin those five rows. Part 1's mismatch #23 note is also stale:
the Elixir Collector's lifetime went back to 110 s on 2026-10-05 (T1), which is what the
engine ships.

Not tested because sources disagree by one point (rounding of level-11 values): Musketeer
721/217 (T1) vs the engine's 720/218, Hog Rider 1697/317 vs 1696/318, Fireball 688 vs 689.
Goblins' first hit (T1 says 0.6 s for the card, 0.3-0.4 s for every other Goblin) was
dropped for the same reason, and Royal Ghost's river jump because no source confirmed it.

### Mismatches, ranked by how often they matter in real matches

| # | engagement (tests) | real outcome (source, conf.) | engine outcome | likely cause |
|---|---|---|---|---|
| 1 | Spell crown-tower damage (`test_zap_crown_damage_48`, `..._log_..._35`, `..._snowball_..._45`, `..._arrows_..._75`, `..._rocket_..._342`, `..._poison_..._168`, `..._earthquake_..._147`, `..._lightning_..._265`, `..._freeze_..._37`, `..._tornado_..._25`, `..._rage_..._45`) | Zap 48, Log 35, Snowball 45, Arrows 75, Rocket 342, Poison 168, Earthquake 147, Lightning 265, Freeze 37 (wiki 38), Tornado 25, Rage 45 (wiki 46) (T2, H; Tornado T1, M) | 58, 58, 54, 93, 371, 352, 195, 507, 56, 46, 0 | The shipped `crown_tower_damage_percent` columns predate the June 2026 patch; Poison and Earthquake also carry the buff-curve bug (part 1 #5-8); Lightning the per-hit scaling below; Rage deals no damage at all. One data refresh plus the two scaling fixes. Rage (`test_rage_crown_damage_45`): match (fixed in 9567b58), engine 45. |
| 2 | Lightning (`test_lightning_hit_is_1057`, `test_baby_dragon_survives_lightning`, `test_executioner_survives_lightning`, `test_inferno_dragon_survives_lightning`, `test_sparky_survives_lightning`, `test_lightning_hits_the_three_highest_hp_targets`, `test_lightning_resets_the_inferno_tower`) | 1057 to each of the 3 highest-HP targets, with a 0.5 s stun that resets Inferno and Sparky (T1, T3, S12, H) | 1689 to every target in the radius, no stun: Baby Dragon, Executioner, Inferno Dragon and Sparky die; a Skeleton beside three bigger targets dies; the Inferno Tower keeps its 1024 stage | Spell damage scaled about x1.6 too high (the Epic step applied twice or on the wrong base); `GlobalLightning`'s target selection (top 3 by HP) and its stun buff are not ported. |
| 3 | The Log to troops (`test_log_damage_is_268`, `test_archer_survives_log_on_36`) | 268 (T1, T3, T4, H) | 290 | The shipped spell row predates the 2025 changes. Data refresh. |
| 4 | Buildings pushed (`test_fireball_does_not_move_a_cannon`, `test_log_does_not_move_a_cannon`) | Buildings never move (S12, H) | Fireball pushes a Cannon 1000 units, The Log 700 | `_push_unit` does not skip buildings (or `ignore_pushback` is not read). |
| 5 | River crossing (`test_prince_jumps_the_river`, `test_ram_rider_jumps_the_river`, `test_a_royal_hog_jumps_the_river`) | Ram Rider, Royal Hogs and the Prince (and Dark Prince) jump the river (T6, T8, H) | **Resolved:** all three jump. This row first said the Prince walks the bridge; that was stale, since Supercell's February 2022 balance changes gave the Prince and Dark Prince the river jump (T8), and the shipped Prince row carries JumpEnabled | Was: the jump flag was read from the card row instead of the body row (`Ram`, `RoyalHog`). |
| 6 | Death damage (`test_golem_death_damage_225`, `test_golemite_death_damage_99`, `test_ice_golem_death_damage_84`, `test_balloon_death_damage_240`, `test_giant_skeleton_death_damage_688`, `test_bomb_tower_death_damage_222`, `test_phoenix_death_damage_163`) | Golem 225, Golemite 99, Ice Golem 84, Balloon 240, Giant Skeleton 688, Bomb Tower 222, Phoenix 163 (T1 card variables, M) | 140, 62, 40, 150, 334, 105, 0 | `Battle._on_death` deals the row's `death_damage` unscaled, and the bomb rows (`BalloonBomb`, `GiantSkeletonBomb`, `BombTowerBomb`) use their own unscaled damage; it should scale by the card's level and rarity. Phoenix's death projectile (`PhoenixFireball`) does no damage. Phoenix (`test_phoenix_death_damage_163`): match (fixed in dd97d11, marker dropped a5dc79e), engine 163. |
| 7 | Ice Golem death slow (`test_ice_golem_death_slows`) | The death nova slows by 30% for 2.5 s (T1, M) | No slow | The death nova's buff is not applied. |
| 8 | Inferno stages (`test_inferno_tower_stages_43_158_847`, `test_inferno_dragon_stages_35_120_422`) | Tower 43/158/847, Dragon 35/120/422 (T1, H) | 43/192/1024 and 35/256/896 | `variable_damage2/3` are scaled on the wrong rarity curve (the ramp now exists; its values do not). Same family as part 1's rarity-curve cause. match (fixed in e9905f7): shipped VariableDamage2/3 columns, engine 43/158/847 and 35/120/422. |
| 9 | Deploy effects (`test_electro_wizard_spawn_zap_is_192`, `test_ice_wizard_spawn_damage_is_84`) | E-Wiz deploy zap 192 + 0.5 s stun in 3 tiles; Ice Wizard deploy blast 84 + -30% slow (T1, S12, H) | Neither is dealt; the first hit is the normal attack | Spawn-area-damage (`spawn_area_object`/`SpawnDamage`) not ported, like Mega Knight's (part 1 #12). |
| 10 | Charges (`test_dark_prince_charge_is_532`, `test_battle_ram_charge_is_573`, `test_ram_rider_charge_is_542`) | Dark Prince 532, Battle Ram 573, Ram Rider 2 x 271 (T1, H for the first two, M for Ram Rider after the 2026-10-05 change) | 793, 691, 271 (no charge bonus) | `damage_special` on the Common curve (part 1 #15); the Ram Rider's charge is not wired. match (fixed in e9905f7): shipped DamageSpecial columns, engine 532 / 573 / 542. |
| 11 | Barbarian Barrel and Royal Delivery (`test_barbarian_barrel_roll_is_215`, `test_royal_delivery_box_deals_384`) | 215 and 384 (T1 version history, T3, H) | 386 and 437 | Barbarian Barrel's roll is over-scaled; Royal Delivery uses an older value. |
| 12 | Tornado, Rage, Freeze (`test_tornado_total_damage_is_84`, `test_rage_deals_179`, `test_freeze_lasts_3_5_seconds`, `test_rage_boost_is_30_percent`) | Tornado 84 total; Rage deals 179 and boosts +30%; Freeze holds 3.5 s (T1, T3, T7; H for Freeze and Rage damage, M for the rest) | 270, 0, 3.95 s, +35% | Tornado's buff dps on the wrong curve and/or duration; Rage damage not modelled; stale Freeze and Rage rows. Rage damage (`test_rage_deals_179`): match (fixed in 9567b58), engine 179. |
| 13 | Poison vs Wizard (`test_wizard_survives_poison`) | 736 total leaves a Wizard (755) alive (T1, T3, H) | Dies (1160) | Part 1 #5 (buff dps on the Common curve). |
| 14 | Bowler knockback (`test_bowler_knocks_back_a_knight`) | The boulder knocks ground troops back (S12, H) | Hits without moving the Knight | The projectile's pushback column is not applied on unit projectiles. |
| 15 | Executioner vs Minion Horde (`test_executioner_beats_minion_horde`) | The Executioner wins (common counter, M) | The Executioner dies; one Minion is untouched | Probably the axe's out-and-back double pass is not modelled, so each throw kills fewer Minions. |
| 16 | Barbarians vs Mini P.E.K.K.A (`test_barbarians_beat_mini_pekka`) | The Barbarians win comfortably (S12, H) | **Fixed:** the Barbarians win with two left, on the snapped (9500, 20500) drop and head-on (was: the Mini P.E.K.K.A won on 46 HP) | Port bug, not crforge: `Battle._tick_unit` skipped the movement visit for ATTACKING and STANDING units, so an attacker was never pushed and the Barbarians behind it jammed. crforge `CharacterEntity.MovementComponent.visit` runs it in every state while the movement component is active (zero speed, no avoidance, push pass on). |

The causes behind most of part 2's mismatches:

- **Stale shipped data** (#1, #3, #11, #12): the client tables in the repo predate the June
  2026 crown-tower changes, the 2025 Log change and the 2026-09/10 changes. One refresh of
  the spell rows fixes 16 tests.
- **Scaling on the wrong curve, or not at all** (#2, #6, #8, #10, #13): death damage is
  never scaled; ramp stages, charges and buff dps use the Common curve; Lightning is
  over-scaled.
- **Unported mechanics** (#2 targeting and stun, #4, #5, #7, #9, #14, #15).

### Matches (143)

| group | engagements | real outcome (source, conf.) |
|---|---|---|
| Zap thresholds (9) | Ice / Fire / Electro / Heal Spirit survive; Princess, Dart Goblin, Rascal Girl survive on 69; Wall Breaker on 138; Bomber on 112 | T1, H |
| Snowball, Log, Barrel thresholds (9) | Snowball kills Spear Goblin and Skeleton; Fire Spirit (36), Minion (51), Princess (82) survive; Bomber and Firecracker survive The Log; The Log kills a Spear Goblin; Barbarian Barrel kills a Goblin | T1, H |
| Arrows thresholds (7) | Kill Princess, Dart Goblin, Bomber, Wall Breaker, Ice Spirit; Musketeer and Mega Minion survive | T1, H |
| Fireball thresholds (11) | Kills Ice Wizard (688 vs 688), Firecracker, Princess, Archer, Bomber, Zappy; Mega Minion, Bandit, Fisherman, Hunter, Electro Dragon survive | T1, H |
| Heavy spells (12) | Poison kills E-Wiz and Ice Wizard; Lightning kills Wizard, Witch, Mega Minion; Rocket kills Sparky, Inferno Dragon, Mortar, Tesla; Inferno Tower and X-Bow survive a Rocket; Earthquake (849 to buildings) destroys a Cannon | T1, T3, H (Earthquake M) |
| Shields (6) | Fireball and Lightning only pop a Dark Prince's shield; Fireball only pops a Royal Recruit's; Zap, The Log and Arrows leave a Guard on 81 | S12, T1, H |
| Elixir trades (11) | Log, Arrows and Barbarian Barrel clear a Goblin Barrel, Zap and Snowball do not; Fireball leaves Barbarians and a Three Musketeer alive; Arrows clear Minions and Spear Goblins; Zap clears Skeletons; Lightning kills three Three Musketeers | T1, S12, H |
| Splash vs swarm (17) | Wizard beats Minion Horde, Bats, Goblin Gang; Baby Dragon beats Skeleton Army and Bats; Executioner beats Skeleton Army and Bats; Bowler, Mega Knight and Dark Prince beat Skeleton Army; Valkyrie and Bowler lose to Minion Horde and Bats; Musketeer loses to Skeleton Army; Mini P.E.K.K.A loses to Bats; Barbarians beat a Knight | S12, S15, H (Dark Prince M) |
| Duels (8) | P.E.K.K.A beats Mini P.E.K.K.A, Prince, Knight; Mega Knight beats Valkyrie and Knight; Lumberjack beats Knight; Mega Minion beats Knight; Inferno Dragon melts a Giant | S12, S15, H (Lumberjack M) |
| Building pulls (16) | A centre Cannon / Tesla / Bomb Tower / Tombstone / Inferno Tower placed as the attacker crosses takes aggro before any crown tower: Hog x5, Giant x4, Golem x2, Royal Giant x2, Ram Rider, Balloon x2 | S12, H |
| Targeting rules (9) | Cannon and Bomb Tower cannot hit a Balloon; Tesla and Inferno Tower can; Mega Knight cannot hit a Minion; Hog, Golem and Royal Giant ignore a Knight; Balloon ignores a Musketeer | S12, H |
| King and towers (7) | A Fireball on a Princess Tower leaves the King asleep; a Log that reaches the King and Arrows on the King wake it; a Princess Tower reaches 7 tiles, not 10.5; level-14 towers 4032 / 6408 / 144; level-9 towers 2534 / 4008 / 90 | S11, T5, H (level 9 M) |
| Resets (6) | Zap resets the Inferno Dragon; Freeze, Ice Spirit and Electro Spirit reset the Inferno Tower; an Electro Wizard keeps an Inferno Dragon off its top stage; Freeze resets Sparky | S12, H |
| Knockback (2) | Fireball knocks back a Musketeer; Giant Snowball knocks back a Knight | S12, H |
| Death (1) | The Ice Golem's death nova kills a Skeleton | S12, H |
| First hit and deploy (10) | First hit after reaching range: Knight 0.5 s, Valkyrie 0.1, Mini P.E.K.K.A 0.5, P.E.K.K.A 0.5, Barbarian 0.4, Lumberjack 0.4, Skeleton 0.5, Mega Knight 0.5 (within 2 ticks); Golem deploys 2 s longer than a Knight (3 s vs 1 s); X-Bow's first shot comes ~1.9 s after a Cannon's (3.5 s deploy) | T1, H/M |
| River (2) | Giant and Valkyrie use the bridge | S12, H |
