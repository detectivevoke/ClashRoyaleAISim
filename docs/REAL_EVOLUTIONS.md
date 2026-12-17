# Real-game audit of the 45 evolutions

Audit date: 2026-12-01. The benchmark is the live game after every evolution balance change through
Oct 2026, plus the Nov 2026 season (Evo Giant, Evo Mirror). Tests are in
`src/crsim/tests/test_real_evolutions.py`: 68 tests, 5 of them `expectedFailure`.

**What was compared.** Each fact is checked against the evolution module on main
(`src/crsim/evolutions/<card>.py`). Nine evolutions have no module yet: Archers, Barbarians, Bats,
Bomber, Knight, Mirror, Mortar, Royal Giant and Skeletons. For those the fact is checked against the
shipped 16.635.8 row in `src/crsim/data/tables`.

**Levels.** Real values are level 11. Module values are level-1 bases, so they are compared on the
Common curve: 75 → 192, 32 → 81, 104 → 266.

**Integration.** When this audit was written `Battle` took no `slot_flags` and never spawned an
evolved form (it does now: `Battle(slot_flags=...)`, docs/API.md). Every module is therefore driven through its own harness, and
`RealEvoIntegration` is `expectedFailure`.

**Rule when sources disagree.** A Supercell balance note outranks the rows only when it is newer
than them. The rows are from 16.635.8 (Nov 2026). A note older than the rows with no later change
listed counts as a conflict to verify, not a mismatch.

## Sources

Every row below names its source by key. The keys are explained here.

**Supercell balance and season notes.** All live under
`supercell.com/en/games/clashroyale/blog/`. They are official, so confidence is high.

| Key | Path |
|---|---|
| S-May24 | `release-notes/may-balance-changes/` |
| S-Oct24 | `release-notes/october-balance-changes` |
| S-Jan25 | `release-notes/january-balance-changes-2` |
| S-Jun25 | `release-notes/june-balance-changes-2` |
| S-Aug25 | `release-notes/august-balance-changes-2` |
| S-Sep25 | `release-notes/september-balance-changes` |
| S-Oct25 | `release-notes/october-balance-changes-2` |
| S-Nov25 | `release-notes/november-balance-changes-2` |
| S-Dec25 | `release-notes/december-balance-changes` |
| S-Feb26 | `news/february-balance-changes-26/` |
| S-Mar26 | `release-notes/march-balance-changes-2026` |
| S-Apr26 | `release-notes/april26-balance-changes/` |
| S-May26 | `release-notes/may-balance-changes-2026` |
| S-Jun26 | `release-notes/june-balance-changes-2026` |
| S-Jul26 | `release-notes/july-balance-changes-2026-2` |
| S-Aug26 | `news/final-august-balance-changes-826/` |
| S-Sep26 | `release-notes/september-balance-changes-2027/` (posted 23 Sep 2026) |
| S-Oct26 | `release-notes/october-balance-changes-2026` |
| S-Nov26 | `release-notes/new-season-king-vs-king` |

**Other sources.** Confidence is medium unless marked low in the table.

| Key | Source |
|---|---|
| wiki | clashroyale.fandom.com, Card Evolution and `<Card>/Evolution` pages. The site returns HTTP 402 to fetches, so only search-result snippets were read. |
| RA | royaleapi.com blog, through search snippets |
| TS | timesaver.gg |
| SK | sportskeeda.com |
| SM | seemeta.com balance tracker |
| TC | trophycoach.com |
| LQ | liquipedia.net |
| TG | theriagames.com |

## Verdicts by evolution

Verdicts:
- **match**: the module or row agrees with the real game.
- **MISMATCH**: they disagree. The test is `expectedFailure`.
- **conflict**: sources disagree, or the newer rows contradict an older note. There is no test, and
  the fact needs checking.
- **unverified**: no real-game number was found, so the module's row value stands.

### Witch (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Heal per first-wave skeleton | 153, and only from the first wave | S-Aug26 | 153 (1200 × 50 ms, L1 60) | match |
| Max HP with overheal | 1451 | S-Aug26 | 839 × 173% = 1451 | match |
| Interval waves | 4 skeletons every 7 s | wiki | 4 every 7 s | match |
| First ordinary wave after deploy | 8 s (first wave at 1 s, then every 7 s) | wiki snippet, medium | 9 s: `INTERVAL_DELAY_TICKS` 20 plus `INTERVAL_START_COUNTER` 8000 | **MISMATCH** |

### Mega Knight (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Uppercut cadence | Every other attack | S-Aug26 | Every 2nd attack | match |
| Knockback | 4 tiles for all weights | S-Aug26 | `PUSH_STRENGTH` 4000 | match |
| No follow-up jump onto the knocked unit | — | wiki | Follow-up off | match |
| 900 ms airborne, 400 ms root, 430 deploy splash | not found | — | rows | unverified |

### Firecracker (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Big sparks | r 2.5 tiles, 3 s | S-May24, wiki | 2500, 3000 | match |
| Small sparks | 5 of them, r 1.2 tiles, 2.5 s | S-May24, wiki | 5, 1200, 2500 | match |
| Slow and tick | 15% slow, 0.25 s tick | S-May24, wiki | 0.85, 250 | match |
| Spark DPS at L11 | About 192. Sources disagree: wiki 76 at L1 (308 at L16), TG 192 at L11, LQ 40 at L1 | wiki, TG, LQ; medium | 51 (`BUFF_DPS_BASE` 20) | **MISMATCH** |
| Spark crown share | Wiki King's Tower page: about 6–7% of full damage | wiki, low | −70% (30%) | conflict |

### Battle Ram (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Side-push knockback | 2 tiles | S-Sep26 | 2000 | match |
| Heavy troops pushed? | No | S-May24 | P.E.K.K.A, Mighty Miner and Golem are hit but not moved | match |
| Death spawn | 2 evolved Barbarians: rage 5 s, no bonus HP | S-May24, S-Aug26 | `Barbarian_EV1` × 2; row 5000, no HP% | match |
| Push damage 212, radius 1 tile | not found | — | rows | unverified |

### Skeleton Barrel (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Container drops | At 75% HP and on death; 7 skeletons each; r 2 tiles | wiki | Same | match |
| Death damage | 163 (192 → 163, Oct 2026) | SM, TC, wiki version history | 163 | match |

### Cannon (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Barrage | 9 bombs, 261, r 2 tiles | SM, wiki; 281 → 261 in Oct 2026 | 9, 261, 2000 | match |
| Crown damage | About 25–29% of the bomb, so 65–75 | wiki, low | 53 | conflict |
| Landing time 1.1–1.3 s | not found | — | rows | unverified |

### Lumberjack (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Ghost | Untargetable, about 5.5 s, crown −50% | wiki, S-Jun26 | −50% | match |

### Elite Barbarians (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Spear range | 3–4.5 tiles | S-Sep26 | min 3000, `CustomRange` 4500 | match |
| Spear damage and rage | 220, rage trail 2 s | S-Aug26, S-Sep26 | rows | match |

### Goblin Barrel (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Decoy barrel | Mirrored to the other lane, 3 decoy Goblins | wiki | x' = 18000 − x | match |
| Decoy damage | 66 | S-Aug26 | 66 | match |

### Tesla (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Pulse | r 6 tiles, 0.5 s stun, 148 | wiki, S-May26 | 6000, 500, 148 | match |
| Pulse on destruction | None (removed Oct 2024) | S-Oct24 | None | match |

### Furnace (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Spawn timers | Hot spawn 2.4 s, normal 5 s | S-Sep25, wiki | 2400, 5000 | match |
| Body type | Ranged troop since the Aug 2025 rework | S `new-season-fired-up` | Engine plays the `Furnace_rework` troop (2026-12, `BLOCKED` cleared) | match |

### Baby Dragon (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Cycles | 2 | S-Oct25 | 2 | match |
| Wind | 8×9 tiles, allies +30%, enemies −30% | S-Dec25, wiki | Same | match |
| Wind duration | About 6 s, 2 s after death | gamingonphone; wiki says 5 s | 6000 / 2000 | match (low) |

### Zap (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Zaps | Two at full damage, 192 each, r 2.5 then 3 tiles, 0.5 s stun | S-Oct24, RA, wiki | Same | match |
| Crown damage | 48 | S-Jun26 | 48 | match |
| Delay between zaps | Not published. Only a pre-Oct-2024 "about 1 s" (SK) | — | 1450 ms (row) | unverified |

### Skeleton Army (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Units | 15 skeletons plus a General, shield 81 | RA | 15, 81 | match |

### Royal Hogs (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Landing damage | 43 | S-May26 | 43 | match |
| Height and landing radius | not found | — | rows | unverified |

### Royal Ghost (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Summons | 2 Souldiers; area damage 81 | S-Apr26 | 2, 81 | match |

### Musketeer (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Snipe | 3 snipes, 30 tiles, 392 | S Nov 2024, wiki | 3, 30000, 392 (normal 218) | match |

### Valkyrie (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Tornado | r 5 tiles, 0.5 s, 42 per tornado | S-Dec25, S-Aug26 | 5000, 500, 42 per swing | match |

### Giant Snowball (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Roll | 4 tiles in 0.75 s | S-Aug26, S-Aug25 | 4000 at 300 per step: about 0.7 s | match |
| Slow | 3 s | S-May26 | 3000 | match |
| Crown damage | 45 | S-Jun26 | 46 | match (±1) |

### Inferno Dragon (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Beam | 4 stages; keeps its stage on retarget; 7 s charge duration | RA, S-Jun26 | 4 stages, 7000 decay | match |

### Wizard (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Shield and blast | Shield 176; blast 281, r 3, knockback 3 tiles | S-Sep26, S-Jun25, S-Oct24 | 176, 281, 3000, 3000 | match |

### Electro Dragon (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Chain | Endless re-chain | SK | Endless | match |
| Chain radius | 3.5 tiles | SK, low | `CHAIN_RANGE` 4000 | conflict |
| Extra chain damage | 64 | S-Mar26 | rows | unverified |

### Electro Giant (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Level Damper | Every 6 s, r 6 tiles, −1 level | RA (Threads), S Shocktober | 6000, 6000, −1 | match |
| First pulse time, duration, effect on buildings | not found | — | 2.5 s, whole match | unverified |

### Dart Goblin (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Poison | Tiers 64 / 128 / 307 on darts 1 / 4 / 7; cloud 1 s | S-Jun26, S-Aug25 | Same | match |

### Archers (cycles 2, rows only)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Power shot damage | 140 (125% of 112) | S-Aug26 | Row 125% | match |
| Power shot range | 4 tiles (4.5 → 4) | S-Aug25 | Row `power_shot_min_range` 4500 and stats tag 4500 | conflict: the rows are newer, so verify |

### Princess (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Icy volley cadence | Every other volley (was every third) | S-Aug26 | Icy, plain, icy, plain | match |
| Slow | 30%; area 5.5 s, r 3 tiles | S-Aug26, ldplayer | Same | match |

### Minion Horde (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Ghost | Per minion, 3 s, hit speed −33% | S-Aug26, TC | Same | match |

### Executioner (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Close axe | 240 within 2.5 tiles; knockback 1 tile; axe range 7 tiles | S-Jul26, S-Mar26, S-Aug26 | 240, 2500, 1000, 7000 | match |

### P.E.K.K.A (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Heal tiers | Below 990 / below 1990 / larger; overheal 150% | S-Jan25, LQ | Same | match |
| Heal per takedown | 430 / 819 / 1551 | S-Feb26 | 168 / 320 / 606 | **MISMATCH** |

### Royal Recruits (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Charge | 2.5 tiles, 266 | S-Oct25, S-Jan25 | 10 × 250 = 2500, 266 | match |

### Goblin Drill (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Submerges | At 66% and 33% HP; 2 then 1 Goblins; damage on the first appearance only | SK, S-Nov25, S-May26, S-Oct24 | Same | match |

### Wall Breakers (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Barrel damage to troops | 192 | S-Apr26 | 192 | match |
| Crown share and radius | not found | — | −50%, r 2 tiles | unverified |

### Goblin Cage (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Capture | Cycles 1 → 2; 366 damage per second; 0.3 s cooldown; pull from 3 tiles | S-Aug26 | Same | match |

### Hunter (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Net | 3 s snare, 5 s cooldown, 4-tile range | S-Jun25 | Same | match |
| First net timing | Before the first shot (first hit 0.7 s) | RA, SK | 1000 ms initial cooldown | unverified |

### Giant (cycles 1, new Nov 2026)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Rage trail | Starts at 50% HP; circles of 2 / 2.5 / 3 / 3.5 tiles; 1.5 s each; +30% | S-Nov26 (mechanic), TS (numbers, low–medium) | Same | match |

### Goblin Giant (cycles 1)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Goblin spawns | Below 50% HP, the Giant drops Goblins 2.5 tiles behind him every 2.2 s | S-Sep25, SK | Same | match |

### Ice Spirit (cycles 2)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Blasts | 2 blasts of 110; freeze 1.1 s | S-Jan25, S-Jun25 | Same | match |
| Gap between blasts | not found | — | 3 s, follows the unit | unverified |

### Rows-only evolutions

| Evolution | Fact | Real | Source | Row | Verdict |
|---|---|---|---|---|---|
| Knight | Damage reduction while not attacking | 60% | Supercell, Aug 2023 | 60 | match |
| Barbarians | Rage after a hit; bonus HP | 5 s; none | S-Aug26 | 5000; no HP% | match |
| Bats | HP; overheal cap | +50%; 2× | SK | 150%; 200 | match |
| Skeletons | Group cap | 8 | S Oct 2023 | 8 | match |
| Bomber | Bounces; bounce range; damage | 2; 3 tiles; 212 | S-Sep26 | 2; 3000; 212 | match |
| Mortar | Hit speed; Goblin deploy | 4.7 s; 0.5 s | S-Aug26, S-Jun26 | 4700; 500 | match |
| Royal Giant | Recoil damage; push | 81; 1 tile | TS citing wiki | 81; 1000 | match |
| Royal Giant | Recoil radius | 2.5 tiles | TS, medium | AEO radius 3000 | conflict |
| Mirror | Cycles; level | 2; +1 level | S-Nov26, TS | 2; `MIRROR_LEVEL_OFFSET` 1 | match |

### Integration

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Evolved play | An evo-slot play spawns the evolved form | Supercell March update 2026 | `Battle` has no `slot_flags` and spawns base rows only | **MISMATCH** |

## Mismatches by gameplay impact

1. **Evolved plays never happen in `Battle`.** (At the time of the audit; fixed since.) Fix: `Battle.__init__` `slot_flags` plus an evolved spawn
   (`match_side.py` already does the bookkeeping).
2. ~~**Furnace is a building, not a troop.**~~ Fixed 2026-12: every Furnace spelling plays the
   reworked `Furnace_rework` troop (card_data_all `REWORKED_ROWS`), and `furnace.BLOCKED` is
   cleared, so Evo Furnace plays from an evo slot.
3. **P.E.K.K.A heal is about 2.56× too small.** Fix: `pekka.TIERS` HealPerSecond values. Either
   the module's heal scale (`heal_amount`) or the row reading is off by one Common level-1 → 11
   factor.
4. **Firecracker spark DPS is about 3.8× too low** (medium confidence). Fix:
   `firecracker.BUFF_DPS_BASE`, or `firecracker` buff-hit damage treating DamagePerSecond 20 as
   damage per 250 ms hit.
5. **Witch first ordinary wave is 1 s late** (medium confidence). Fix:
   `witch.INTERVAL_START_COUNTER` 8000 → 7000, or `INTERVAL_DELAY_TICKS` 20 → 0.

**Conflicts to verify (no test):**
- Archers power-shot range: row 4500 vs Supercell's 4 tiles (S-Aug25).
- Cannon crown damage: 53 vs about 65–75.
- Firecracker spark crown share: −70% vs about 6–7%.
- Electro Dragon chain radius: 4 vs 3.5 tiles.
- Royal Giant recoil radius: 3 vs 2.5 tiles.
