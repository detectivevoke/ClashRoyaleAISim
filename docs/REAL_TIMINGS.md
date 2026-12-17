# Real-game timings vs the engine

The benchmark is the real Clash Royale game (as of 2026-12-01), not crforge. Every fact
below is a test in `src/crsim/tests/test_real_timings.py`; a mismatch is an
`expectedFailure` whose docstring reads "real-game mismatch: <what>, real X vs engine Y".
Engine values were measured by running battles at level 11 (50 ms ticks, 1000 game units
per tile) on `99bb4a3`.

Timing facts already pinned elsewhere are not repeated: tower hit speeds (0.8 s / 1.0 s),
King activation, elixir rates and double/triple elixir, Elixir Collector, Freeze duration,
Zap stun, Sparky's 4 s hit speed and Zap reset, Inferno Tower stage counts and reset,
Graveyard first Skeleton and count, Knight deploy and first hit (`test_real_game_mechanics.py`,
`test_real_engagements.py`), and row-level `hit_speed - load_time` checks
(`docs/REAL_GAME_STATS.md`).

**Confidence:** **official** = Supercell notes; **wiki** = Clash Royale Fandom wiki card
pages and their Version History, read through the wiki's MediaWiki API (`api.php?action=parse`)
on 2026-12-01, and the 2026-11-30 snapshot in `src/crsim/data/real_game/real_game_stats.json`;
**derived** = the wiki's game-data speed number under the engine's units-per-tick
convention (the tiles/s conversion is still open, see `REAL_GAME_STATS.md` "Speed units").

## Summary

| | Count |
|---|---:|
| Facts tested | 94 tests (58 per-card first hits, 8 deploy + first hit, 28 spell, tunnel and charge timings) |
| Match | 83 |
| **Mismatch** | **10** |
| Disputed (skipped) | 1 (charge run-up distance) |

Mismatches, ranked by gameplay impact:

| # | Fact (test) | Real (source, confidence) | Engine (measured) | Likely cause / owner |
|---|---|---|---|---|
| 1 | Goblin Drill spawns (`test_goblin_drill_spawns_a_goblin_every_3_seconds`) | First Goblin 1 s after deploy, then one every 3 s; 10 s life (wiki, VH 6 Oct 2025; wiki) | No Goblin in 7 s | Card resolves to `GoblinDrillDig` (the tunnelling body), which is placed as a building and never morphs into `GoblinDrill` (`spawn_pathfind_morph`), so `spawn_start_time`/`spawn_pause_time` never run. Engine (battle.py `_spawn` / building fallback), also noted in CARD_FIDELITY.md |
| 2 | Goblin Drill tunnel (`test_goblin_drill_burrows_from_the_king_at_300`) | Burrows from the King Tower at 300 (VH 7 Jun 2022; wiki); 11 tiles = 37 ticks | Surfaces at the target on the play's step (50 ms) | Same as #1: the `GoblinDrillDig` row's `spawn_pathfind_speed` 300 is not used because the body is built as a building, not as `underground` |
| 3 | Royal Delivery delay (`test_royal_delivery_lands_3_seconds_after_the_cast`) | Lands 3 s after the cast (wiki: "3 second delay", Deploy Time 3 sec; wiki) | Lands after 100 ms, Recruit at 150 ms | `RoyalDeliveryProjectile` speed 5000 from the King and no deploy delay; the spell's 3 s deploy is not modelled. Engine spell path (`_spawn` projectile branch) |
| 4 | Barbarian Barrel (`test_barbarian_barrel_releases_a_barbarian`) | A Barbarian pops out where the roll ends, deploy 0.5 s (wiki; wiki) | No Barbarian ever | `BarbLogProjectileRolling` has no end-of-roll spawn in the rolling path (`_tick_rolling`); also listed in CARD_FIDELITY.md |
| 5 | Rage duration (`test_rage_zone_is_gone_5_seconds_after_the_cast`) | 4.5 s since 4 Aug 2025, was 5.5 s (wiki VH; Supercell Aug 2025 notes via search; official) | Zone lives 6 s (row `life_duration` 6000, the Dec 2022 value) | Stale spell row (data owner) |
| 6 | Rage linger (`test_rage_lingers_1_second_after_leaving_the_radius`) | 1 s after leaving the radius since 4 Mar 2025, was 2 s (wiki VH; wiki) | 1.8 s (buff_time 2000, refreshed every 0.3 s) | Stale `buff_time` (data owner) |
| 7 | Rage boost (`test_rage_boost_is_30_percent`) | +30% since 6 Oct 2025, was +35% (wiki VH; wiki) | x1.35 | Stale buff multiplier (data owner). Affects every timing under Rage |
| 8 | Rage deploy (`test_rage_takes_effect_after_its_0_5_second_deploy`) | 0.5 s deploy before the zone acts (wiki infobox and strategy text; wiki) | Boost from the next step (50 ms) | Zone is created on the play; no spell deploy delay (engine `_tick_spells`/Zone) |
| 9 | Musketeer first hit (`FirstHitTest.test_musketeer`) | 0.7 s (wiki card page; wiki) | 0.8 s | Curated 2023 Musketeer row shadows the table (already in REAL_GAME_STATS.md, now confirmed in a battle) |
| 10 | Three Musketeers first hit (`FirstHitTest.test_three_musketeers`) | 0.7 s (wiki) | 0.8 s | Same Musketeer row |

## Matches

### Spell flight (derived unless noted)

| Fact | Real | Engine |
|---|---|---|
| Spells fly from the caster's King Tower; travel grows with distance | Wiki Fireball/Miner pages ("aim at the corner nearest your King to cut travel time"; wiki) | Start (9000, 3000); Fireball 1.2 s at 13 tiles vs 2.1 s at 23.6 tiles |
| Fireball speed | 600 (wiki) | 600 units/tick: 34 ticks for 19.8 tiles |
| Rocket speed | 350 (wiki) | 350 units/tick: 59 ticks for 19.8 tiles |
| Arrows speed (first volley) | 1100 since 3 Jun 2019 (wiki VH) | 1100 units/tick: 19 ticks for 19.8 tiles |
| Giant Snowball speed | 800 (engine data; wiki: "travel speed around that of the Arrows") | 800 units/tick |
| Goblin Barrel speed | 400 (wiki) | 400 units/tick; Goblins appear the tick after impact |
| Zap, Freeze land instantly | No flight (wiki) | Effect on the play's step |
| The Log rolls from the cast point at 200 | Projectile speed 200 since 20 Oct 2016 (wiki VH) | 200 units/tick |

### Pulses and delays

| Fact | Real (source) | Engine |
|---|---|---|
| Poison | Every 1 s for 8 s, first after 1 s (wiki Poison, Graveyard pages) | 8 pulses at 1.05 .. 8.05 s |
| Earthquake | Every 1 s for 3 s (wiki) | 3 pulses at 1.05, 2.05, 3.05 s |
| Tornado | Every 0.55 s for 1.05 s (wiki) | Pulses at 0.55 and 1.05 s |
| Graveyard cadence | A Skeleton every 0.5 s (wiki) | Every 500 ms |
| Goblin Barrel Goblins | Deploy 1.1 s after landing (wiki) | Move 1100 ms after appearing |
| Miner tunnel | From the King at burrow speed 650, then 1 s deploy (wiki Miner page, VH 24 Aug 2016) | Surfaces after distance / 650 ticks (0.85 s for 11 tiles, 2.05 s for 25.6 tiles) |

### Charges, dashes, ramps

| Fact | Real (source) | Engine |
|---|---|---|
| Charge speed (Prince, Dark Prince, Battle Ram) | Very Fast 120 (wiki, VH 23 Mar 2016) | 119-120 units/tick |
| Bandit dash | 0.8 s wind-up (VH 12 Jun 2017), dash speed 500 (wiki) | 16 ticks still, then 496-499/tick |
| Mega Knight jump | 0.9 s wind-up (VH 2 Aug 2022), jump speed 250 (wiki) | 17-18 ticks still (0.85-0.9 s, within one tick), then 249-250/tick |
| Sparky first shot | 1 s (VH 3 Nov 2020) | 1000 ms |
| Inferno Dragon ramp | 2 s per stage, then full (wiki Inferno pages) | Stage 2 from the 5th hit (+1.6 s after the first hit at 0.4 s, i.e. 2 s of attack), stage 3 2 s later |

### First hit in range (running battle, `FirstHitTest`)

Real = wiki card page "First Hit Speed" (Wizard 0.5 s per Supercell 8 Sep 2026; Dark Prince
0.4 s per wiki Version History 12 Feb 2018, the infobox's 0.6 s disagrees; Sparky 1 s per
VH 3 Nov 2020). The body appears already in range (deploy skipped), and the first hit is the
first damage (melee) or projectile launch (ranged).

Of the 58 cards, all but Musketeer and Three Musketeers (above) match: Knight 500, Hog Rider 600,
Valkyrie 100, Giant 500, Royal Giant 900, Golem 1000, Mega Knight 500, Electro Wizard 600,
Wizard 500, Baby Dragon 300, Witch 700, Executioner 500, Bowler 500, Princess 300, Dart Goblin
350, Archers 500, Firecracker 650, Bats 600, Minions 500, Minion Horde 500, Skeleton Army 500,
Spear Goblins 500, Barbarians 400, Elite Barbarians 500, Royal Hogs 400, Lumberjack 400,
Bandit 400, Prince 500, Dark Prince 400, Balloon 200, Lava Hound 1000, Electro Giant 1000,
Magic Archer 700, Hunter 700, Ram Rider 600, Ice Wizard 500, Bomb Tower 500, X-Bow 400,
Mortar 1000, Skeletons 500, Goblin Giant 800, Mega Minion 400, Fisherman 100, Bomber 200,
Royal Ghost 600, Night Witch 750, Guards 500, Cannon Cart 500, Archer Queen 300, Golden
Knight 200, Skeleton King 300, Monk 200, Little Prince 400, Zappies 800, Rascals 400,
Sparky 1000.

Left out as disputed (the engine equals the shipped table and the wiki page may lag; see
REAL_GAME_STATS.md): Goblins / Goblin Gang (engine 400, wiki 600), Electro Dragon (500 / 800),
Battle Healer (400 / 300), Tesla (400 / 500), Cannon (900 / 1000). Royal Recruits cannot be
measured (its alias resolves to `SkeletonWarriors_SpookyChess`, which has no stats row).

### Deploy then first hit (`DeployThenFirstHitTest`)

Played with the target already in range, the first attack comes at deploy + first hit
(RoyaleAPI "Secret Stats"; community): Knight 1.0 + 0.5, Golem 3.0 + 1.0, X-Bow 3.5 + 0.4,
Mortar 3.5 + 1.0, Princess 1.2 + 0.3, Sparky 1.0 + 1.0, Lava Hound 1.0 + 1.0, Royal Giant
1.0 + 0.9. The engine lands every one exactly 50 ms early (the play is queued one tick and
the deploy counts that tick), inside the one-tick tolerance.

## Disputed and not covered

* **Charge run-up distance** (skipped): the wiki infobox's "Charge Range" is Prince 2.5,
  Dark Prince 3 (the Evolution text "only 1.5 tiles", half of 3, agrees), Battle Ram 3.5
  tiles (its Version History says 4 tiles since Aug 2017). The engine starts charging after
  3.0 / 3.5 / 3.0 tiles, its rows' `charge_range` 300 / 350 / 300. Whether the infobox
  number is the run-up is unknown, so this is not counted.
* **Absolute flight seconds**: no community measurement of Fireball/Rocket seconds was
  found (one stat page claims Fireball 0.8 s across the arena, low confidence). The engine
  needs 1.7 s (Fireball) / 3.0 s (Rocket) from the King to a point 19.8 tiles away.
* **Arrows volley spacing**: the engine lands volley 1 at 0.90 s and volleys 2-3 together at
  0.95 s for a 21-tile throw; no source gives the real spacing.
* **Lightning**: the engine strikes on the play's step; the real strike delay was not found.
* **Ram Rider charge**: not measurable (the card makes only the `Ram` mount body; see
  REAL_GAME_ENGAGEMENTS.md #14).
* **Bandit dash after a 0 ms deploy**: a Bandit made by `_spawn(..., deploy_ms=0)` never
  dashes, while a played one does. Only test setups use a 0 ms deploy, so it is noted, not
  pinned.
