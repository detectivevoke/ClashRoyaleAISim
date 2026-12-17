# Real-game champion and hero abilities

Read 2026-12-01. The benchmark is the real game. Authority order:
Supercell notes and the wiki, then the live 16.635.8 rows (served since 2026-11-03), then crforge.
crforge is never cited here.

Tests: `src/crsim/tests/test_real_abilities.py`. It runs against `abilities.py`, `champion_abilities.py` and `hero_abilities.py`. Run it with
`cd src/crsim/tests && python -m unittest test_real_abilities`.
Result: 33 tests, OK, 7 expected failures. Each expected failure is a mismatch with the real game.

## Sources

| Tag | Source |
|---|---|
| AUG | Supercell, [final August balance changes](https://supercell.com/en/games/clashroyale/blog/news/final-august-balance-changes-826/) (2026-08-04, updated 2026-08-26) |
| OCT | Supercell, [October balance changes 2026](https://supercell.com/en/games/clashroyale/blog/release-notes/october-balance-changes-2026/) (2026-10-06 and 2026-10-19) |
| WIKI | clashroyale.fandom.com through its MediaWiki API: each champion page, each `*/Hero` page, and Heroes. These give the ability tables, the level-11 `#vardefine` values and History. |
| ROW | `src/crsim/data/tables/*.toml`: the live 16.635.8 `[ABILITY.*]`, `[AEO.*]` and `[BUFF.*]` rows |

## Shared rules (all settled)

| Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|
| Single use | Since 2026-08-04 every ability is single-use except Boss Bandit's. Supercell: "all abilities, except for Boss Bandit … will now be single-use". | AUG; WIKI History "4/8/2026 … single use" on Mighty Miner, Little Prince, Goblinstein, Knight, Giant, Musketeer, Ice Golem and Wizard heroes | `MaxCharges` 1 on every row; a second command is refused with `no_charges` | match |
| Boss Bandit | 2 uses with a 3 s cooldown between them (2025-07-08) | WIKI | 2 charges, `Cooldown` 3000. A use at +2950 ms is refused, +3000 ms is accepted, a third is refused. | match |
| Champion ability elixir | AQ 1, GK 1, SK 2, MM 1, Monk 1, LP 3, BB 1, Goblinstein 2 | WIKI infobox `AbilityCost` | the same | match |
| Hero ability elixir | Knight 2, Giant 2, Mini P.E.K.K.A 1, Musketeer 3, Ice Golem 2, Wizard 1, Goblins 1, Mega Minion 2, Barbarian Barrel 1, Magic Archer 2, Balloon 2, Bowler 2, Dark Prince 3, Tombstone 5 (6 → 5 on 2026-07-06), Berserker 3, Valkyrie 3, Electro Wizard 2, Ice Wizard 2 | WIKI Heroes list and Hero infoboxes. The Hero Wizard page's infobox says 2, but its list and ability table say 1. | the same | match |
| Champion cast times | AQ, SK, MM, BB, Goblinstein 0.933 s; LP 0.944 s; Monk 0.7 s (0.93 → 0.7 on 2026-10-06); GK none | WIKI tables; OCT | `CastTime` 933 / 944 / 700 / 0 | match |
| Wiki "cooldown" columns | AQ 17 s, GK 12 s, SK 20 s, MM 13 s, Monk 17 s, LP 30 s | WIKI | none | Stale since 2026-08-04 (AUG). Not a mismatch. |

## Champions

| Champion | Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|---|
| Golden Knight | dash damage, level 11 | **335** | WIKI `dash_11`; ROW `DashDamage 131` | **793**: `card_data_all.py` GoldenKnight `dash_damage` 310 | **MISMATCH** |
| Golden Knight | dash chain range | **5 tiles** (5.5 → 5 on 2026-10-06, with a fix so he targets the edge of a body's collision radius) | OCT; ROW `DashSecondaryRange 5000` | **5500**: `card_data_all.py` `dash_secondary_range` | **MISMATCH** |
| Golden Knight | search shape | 5 tiles | OCT; ROW `GoldenKnight_Charge_Shape` r 5000 | `GK_SHAPE_RADIUS` 5000 | match |
| Golden Knight | dash count | 10 | WIKI | `dash_count` 10 | match |
| Golden Knight | speed while pending | Very Fast (120), twice Medium (60) | WIKI ability table | `_buff(200)` = 2.0× | match |
| Archer Queen | hit speed in the cape | **+180%**, i.e. 2.8× as fast: one bolt every 1200 / 2.8 ≈ 429 ms, about 450 ms on 50 ms steps | WIKI table "+180%"; community guides "+180%" | `_buff(280)` = 2.8×; measured gaps fall in 400–450 ms | match. CONTENT_PLAN's "≈315 ms" read 280 as +280%, which is wrong. The wiki prose ("80%") and its DPS column (×1.80) contradict its own table. |
| Archer Queen | duration and speed | 3.5 s; Slow (45) | WIKI | `BuffTime` 3500; ×0.75 | match |
| Skeleton King | count | 6 with no souls, up to 16 (10 souls) | WIKI | `min(16, 6 + souls)` | match |
| Skeleton King | summoned skeletons | Clones with 1 hit point and 81 damage. Clones and summoned skeletons give no soul. | WIKI | `SkeletonKingSkeleton` marked clone (1 HP, 81 dmg). A clone's death gives no soul. | match |
| Skeleton King | radius | WIKI prose: "4-tile radius". ROW: Radius 3500, SpawnMinRadius 2500. | WIKI vs ROW | 2500–3000 from him | unsettled. The prose is loose and no test is written. |
| Mighty Miner | bomb | 332 at level 11, knockback 1.8 tiles, air and ground, 1 s after the drop | WIKI `escape_11`, prose | 332, push 1800 | match |
| Mighty Miner | bomb vs crown towers | Full damage. WIKI has no crown column for the bomb, though pages with reduced tower damage list one. ROW `MightyMinerExplosion` has no `CrownTowerDamagePercent`. | WIKI, ROW (medium) | 332 on a princess tower | match |
| Mighty Miner | lane switch | horizontal mirror | WIKI | x → 18000 − x | match |
| Monk | reduction | 65% (from 80% on 2025-07-08), 4 s | WIKI | `MONK_REDUCTION` 65, 4000 ms | match |
| Monk | deflect | Projectiles go back to the shooter; spells go to the nearest enemy crown tower; immune to knockback and Tornado pull (2025-12-12: any knockback) | WIKI | implemented (`_deflect`, NO_PUSHBACK) | match (covered by `test_champion_abilities`) |
| Little Prince | Guardienne | 1600 HP; damage 232 (217 → 232 on 2026-08-26) | WIKI `guard_hp_11`; AUG | `ChampionGuard` 1600 / 232 | match |
| Little Prince | charge | 320 damage (256 → 320 on 2026-08-26), 4-tile dash, 2.5-tile push | AUG; WIKI | `LP_CLEAVE_DAMAGE` 125 → 320, `LP_AHEAD` 4000, `LP_PUSH` 2500 | match |
| Boss Bandit | warp | Invisible 1 s, then 6 tiles back | WIKI | 1000 ms, −6000 | match |
| Goblinstein | link | 188 ability DPS (214 → 188), i.e. 94 every 0.5 s; crown 23; width 2 tiles; 3.5 s (4 → 3.5 on 2026-09-16); air and ground | AUG; WIKI | 94 / 23 / 2000 / 3500 | match. The WIKI `link_11 = 107` predates AUG. |

## Heroes

| Hero | Fact | Real | Source | Module | Verdict |
|---|---|---|---|---|---|
| Mega Minion | warp damage | **399** | AUG ("373 → 399"); WIKI `warpdmg_11` | **422**: `hero_abilities.DOUBLE_SPIT_DAMAGE` 165 × 2.56. ROW `EXT.MegaMinionSpit_DoubleDamage` is also 165, so the live row disagrees with the notes. | **MISMATCH** (medium) |
| Mega Minion | crown-tower damage | **full** for the normal spit: 498 at level 16 (312 at 11) is taken off towers 211 times in 156,000 recorded games, 15.6 expected by chance | recorded games of November 2026, same data version (docs/AI.md); AUG and WIKI say ×0.25 permanent, which the recordings contradict. The warp hit's share is unknown. | full | match |
| Valkyrie | whirlwind | 97 every 0.25 s, r 2.5, tower −50% (48), 15% reduction, 3.5 s, search 5.5 tiles | WIKI | the same | match |
| Valkyrie | speed buffs | `SpeedMultiplier` 200 / 250 means 2.0× / 2.5×. The same column on the GK charge shows as Very Fast (120) from Medium (60). | WIKI (GK) + ROW | **3.0× / 3.5×**: `hero_abilities.VALK_CHARGE_SPEED`, `VALK_CHAIN_SPEED` | **MISMATCH** (medium) |
| Knight | shield, radius | 512 (`Shild_11`); 6.5 tiles (7.5 → 6.5 on 2026-03-02) | WIKI | 512, 6500 | match |
| Knight | taunt length | WIKI: 5 s for shield and taunt. ROW: `ValidDuration` 4000; self-buff 5000. | WIKI vs ROW | 4000 taunt / 5000 self-buff | Unsettled. The same wiki table still shows the 7.5-tile radius and 0.933 s cast, so it is stale. |
| Giant | hurl | landing 135, stun 2 s, highest-HP troop | WIKI `imp_dmg_11` | 135, 2000 ms | match |
| Giant | reach and throw | WIKI: "within 2 tiles", throw 9 tiles (in a hidden table). ROW: reach 2500, push 23000 across. | WIKI vs ROW | 2500 / clamped across the arena | unsettled (low) |
| Musketeer | turret | 1536 HP, 10 s life, knockback 204 | WIKI | 1536, 204 | match |
| Musketeer | turret position | "a turret **3 tiles forward**". ROW `RelativeY = 5` is in tiles, like every `RelativeX/Y` (Goblin Drill evo uses ±1). | WIKI; ROW | **5 game units** ahead (`hero_abilities.TURRET_OFFSET_Y`) | **MISMATCH** |
| Musketeer | turret deploy | WIKI History (2026-01-12): 1 s → 2 s. WIKI table: 1 s. ROW: 1000. | WIKI vs ROW | 1000 | unsettled |
| Mini P.E.K.K.A | Breakfast Boost | Cook time 22 s (2026-02-02); +1 level with no pancakes; heal 30% (2026-01-12) | WIKI | 22000, +1/+2/+3/+5, 30% of missing HP | Match on the numbers. Whether the 30% is of missing or maximum HP is unsettled (WIKI prose: "healing himself for 30%"). |
| 12 others | effects | Balloon, Barbarian Barrel, Berserker, Bowler, Dark Prince, Electro Wizard, Goblins, Ice Golem, Ice Wizard, Magic Archer, Tombstone, Wizard: real abilities exist (WIKI Heroes) | WIKI | `hero_abilities_more.py` registers all 12 in `abilities.EFFECTS`; level-11 numbers pinned in `test_hero_abilities_more.py`. The engine still plays the hero Goblins and hero Barbarian Barrel cards as the plain cards (no `GoblinHero` / `BarbLogBarbarianHero` body), see the development notes. | match (effects) |

Real numbers for the 12 missing heroes, for whoever ports them:
- **Ice Golem:** 69 per blast; the third blast slows instead of freezing (AUG). The WIKI gives r 4 tiles, −30%, 3 blasts.
- **Ice Wizard:** freeze damage 89 → 46 (OCT).
- **Electro Wizard:** the attack delay after the ability was removed (OCT, 10-19).
- **Goblins:** 2 goblins (3 → 2), banner deploy 1 s, banner lasts 5 s (AUG; WIKI).
- **Berserker:** bear form 3.5 s (4 → 3.5 on 08-26), bear damage 167 (AUG; WIKI).
- **Tombstone:** Tomb Queen 4224 HP, 422 damage, 7-tile sight (AUG).
- **Bowler:** 2.5 s cast, then 3 long-range shots over 7.3 s; 508 damage (crown 254) (WIKI).
- **Balloon:** Skeletrooper to the nearest ground unit within 6 tiles, landing 263 (crown 27) (WIKI).
- **Barbarian Barrel:** second roll 116 plus a 50% heal (WIKI).
- **Magic Archer:** 3.5-tile dart back, decoy 271 HP, triple shot 48 each (WIKI).
- **Dark Prince:** dismount 307 spawn damage; rhino 1356 HP (WIKI).
- **Wizard:** tornado 43, +50%, 2 s (WIKI).

## Mismatches, ranked by gameplay impact

| # | What | Real | Module | Constant to change |
|---|---|---|---|---|
| 1 | ~~Hero Mega Minion crown-tower damage~~ | recorded games show full damage (see the table above) | ×1 (312) | None: the ×0.25 was removed again. |
| 2 | Golden Knight dash damage | 335 | 793 | `src/crsim/card_data_all.py` `'GoldenKnight'` `dash_damage` 310 → **131**. This is data drift from the live row `DashDamage 131`. |
| 3 | ~~12 hero abilities have no effect~~ | see above | done: `src/crsim/hero_abilities_more.py`. Where the wiki's level-11 number and the row's base disagree the wiki wins: Skeletrooper landing 263 (row 230), Bowler siege 508 (row 384), Magic Archer triple shot 48 (row 46), Barbarian Barrel re-roll 116 (row 215) | none |
| 4 | Golden Knight dash chain range | 5000 | 5500 | `src/crsim/card_data_all.py` `'GoldenKnight'` `dash_secondary_range` 5500 → **5000** |
| 5 | Hero Valkyrie speed | 2.0× pending / 2.5× spinning | 3.0× / 3.5× | `hero_abilities.VALK_CHARGE_SPEED` 3.0 → **2.0**, `VALK_CHAIN_SPEED` 3.5 → **2.5**. Better: read them through `battle._buff_multiplier(200/250)` as `champion_abilities` does. |
| 6 | Hero Musketeer turret position | about 3 tiles ahead | 5 units ahead | `hero_abilities.TURRET_OFFSET_Y` 5 → **1500** (the wiki's 3 tiles). The row's 5 may mean 5 tiles (2500), so medium confidence on the value; high that units are wrong. |
| 7 | Hero Mega Minion warp damage | 399 | 422 | `hero_abilities.DOUBLE_SPIT_DAMAGE` 165 → **156** (156 × 2.56 = 399). Medium: the live row still says 165. |

## Open questions answered

| Question | Answer |
|---|---|
| Is 280 2.8× faster? | Yes. +180% attack speed; about 429 ms between bolts, 400–450 ms on steps. |
| Is GK 335 at level 11? | Yes. The engine plays 793. |
| What is GK's chain? | 10 dashes, 5-tile range, stops after a crown tower. |
| How many skeletons does SK summon, with what HP? | 6–16; 1-HP clones that deal 81. |
| Does the MM bomb hit crown towers in full? | Yes, 332. |
| What does the Monk do? | 65% reduction, 4 s, deflect, cast 0.7 s. |
| What are the Guardienne's stats? | 1600 HP, 232 damage; charge 320. |
| How does the BB warp work? | Invisible 1 s, 6 tiles back; 2 uses, 3 s apart. |
| What does the Goblinstein link do? | 94 every 0.5 s, crown 23, 3.5 s, 2-tile width. |
| Is every ability single-use? | Yes, except Boss Bandit. |
