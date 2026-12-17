# Real-game formations and level scaling

Audit of two areas no earlier suite covered, against the live game (2026-12-01).
Tests: `src/crsim/tests/test_real_formations_levels.py` (44 tests: 23 pass, 21 expected
failures, each docstring `real-game mismatch: <what>, real X vs engine Y`).
Body counts (already pinned by `test_real_engagements.CardMechanicsTest` and the
`test_card_audit_s1..s6` audits) and the level-11 / level-16 card stats (s1..s6,
`test_levels_all_cards`) are not repeated.

Everything is measured in a running `Battle`: `play_card`, `step`, then each body's first
position (offset from the snapped placement point), the time it finishes deploying (wait +
deploy countdown spent), its hit points / damage, and the crown towers' shots on a frozen
Golem.

## Sources

| key | source | confidence |
|---|---|---|
| WP | the card's Fandom wiki page via the MediaWiki API (fetched 2026-12-01): the "deployment is in a ... formation" sentence, strategy notes on lane splits, the History section | high for formation shape and History entries; medium for strategy notes |
| CA | RoyaleAPI cr-api-data d5461b0a (2023-10-18) in `real_game_stats.json` `crapi_rows`: the game's `summon_radius` / `summon_deploy_delay` and per-level HP / damage arrays | high for unchanged rows; the per-level arrays use the pre-rebase rarity bases (see below) |
| KT | wiki "King's Tower" and "Tower Princess" level tables (hand-written, levels 1-16) | high for 9-15 (they match the engine and older tests); low-medium for King L16 |

## 1. Formations

Placement (9500, 8500) = the tile right of the centre line on side 0's half; lanes split
at x = 9000. Offsets are dx, dy in game units (1000 per tile), side 0 forward = +dy.

| card (engine key) | real formation (WP) | engine measured | stagger real | engine stagger | verdict |
|---|---|---|---|---|---|
| Three Musketeers (`ThreeMusketeers`) | triangle; 0.1 s (1/12/2025); centred play splits | triangle r 923; 1.0/1.1/1.2 s; centred 2+1 | 0.1 s | 0.1 s | match |
| Guards (`SkeletonWarriors`) | triangle; 0.1 s (2/6/2020) | triangle r 923 | 0.1 s | 0.1 s | match |
| Spear Goblins | triangle; 0.1 s (2/6/2020) | triangle r 577 | 0.1 s | 0.1 s | match |
| Minions | triangle; 0.15 -> 0.1 s (2/6/2020) | triangle r 577 | 0.1 s | 0.1 s | match |
| Zappies (`MiniSparkys`) | triangle; 0.15 -> 0.1 s | triangle r 1154 | 0.1 s | 0.1 s | match |
| Skeletons | triangle; CA summon_radius 700, no stagger | triangle r 577 (radius 500) | none | none | **mismatch** (radius 700 vs 500) |
| Goblins | square; 0.2 s (6/6/2023) | square +-761 | 0.2 s | 0.2 s | match |
| Barbarians | star (5); 0.1 s | ring of 5, r 1311 | 0.1 s | 0.1 s | match |
| Bats | star (5); 0.1 s | ring of 5, r 1404 | 0.1 s | 0.1 s | match |
| Minion Horde | hexagon; 0.1 s | hexagon r 1341 | 0.1 s | 0.1 s | match |
| Goblin Gang | hexagon (3 Goblins + 3 Spear Goblins); 0.1 s | hexagon r 1154, goblins forward | 0.1 s | 0.1 s | match |
| Archers | horizontal line; 0.1 s (2/6/2020) | pair +-500 | 0.1 s | 0.1 s | match |
| Elite Barbarians (`AngryBarbarians`) | horizontal; 0.1 s | pair +-700 | 0.1 s | 0.1 s | match |
| Wall Breakers (`Wallbreakers`) | horizontal; 0.1 s | pair +-750 | 0.1 s | 0.1 s | match |
| Skeleton Dragons | horizontal, widened 6/6/2023; CA radius 1500 | pair +-1500 (3 tiles) | staggered (CA 100) | 0.1 s | match |
| Rascals | boy in front, girls behind; 0.1 s (2/6/2020) | boy dy +1731, girls dy -1223 | 0.1 s | **none** | **mismatch** (stagger) |
| Skeleton Army | 15 in a scatter formation; no stagger | spiral within 3 tiles | none | none | match |
| Royal Recruits | horizontal line "spanning the Arena"; centred 3+3, one tile off 4+2; 0.1 s | **hexagon r 1118**; centred 2+4, one tile off 0+6 | 0.1 s | 0.1 s | **mismatch** (shape, split) |
| Royal Hogs | "straight horizontal line"; centred 2+2, one tile off 3+1 | **all four on one x** (dy -150..0); 0+4 | CA 100 | 0.1 s | **mismatch** (shape, split) |

All formation cards: first body ready at exactly 1.0 s (WP "Deploy Time 1 sec") - match.
Lane / side mirroring (WP: every formation card, 2025 Quarter 1 Update "correctly mirrored
depending on which side of the Arena") - match for all 19 cards, both left/right lane and
bottom/top side.

### Display spellings (new)

The engine's `ALIASES` accept the in-game display names, but play_card then reads the
spawn entry of the resolved BODY row, so the whole formation is lost:

| played as | real | engine |
|---|---|---|
| "Skeleton Army" | 15 Skeletons | 3 Skeletons (the Skeletons card's row), still pays 3 |
| "Royal Recruits" | 6 Recruits | play refused (alias -> `SkeletonWarriors_SpookyChess`) |
| "Three Musketeers", "Goblin Gang" (1 Goblin), "Minion Horde", "Spear Goblins", "Royal Hogs", "Skeleton Dragons", "Zappies", "Elite Barbarians", "Wall Breakers" | full formation | 1 body |

"Bats", "Minions", "Archers", "Barbarians", "Goblins", "Skeletons", "Rascals" deploy the
right bodies. (No-space aliases `Guards`, `WallBreakers`, `EliteBarbarians` were already
pinned in `test_real_engagements`.)

## 2. Level scaling

Real convention (docs/REAL_GAME_STATS.md): cap 16 since 2025-11-24; Common 1-16, Rare
3-16, Epic 6-16, Legendary 9-16, Champion 11-16; tournament standard 11. The engine has
no tournament-cap mode (Battle default is 11 for every card and tower) and accepts levels
above 16 (the table keeps compounding; no real input can reach them, so not counted).

### Crown towers (KT), measured HP and first shot on a Golem

| king level | Princess HP / shot real | engine | King HP / shot real | engine |
|---|---|---|---|---|
| 9 | 2534 / 90 | 2534 / 90 | 4008 / 90 | 4008 / 90 |
| 10 | 2786 / 99 | 2786 / 99 | 4392 / 99 | 4392 / 99 |
| 12 | 3346 / 119 | 3346 / 119 | 5304 / 119 | 5304 / 119 |
| 13 | 3668 / 131 | 3668 / 131 | 5832 / 131 | 5832 / 131 |
| 14 | 4032 / 144 | 4032 / 144 | 6408 / 144 | 6408 / 144 |
| 16 | (pinned elsewhere: 4858 / 173) | 4858 / 173 | **7704** / 173 | **7728** / 173 |

King L16: mismatch, low-medium confidence (single hand-written wiki table; the engine's
7728 is the KING_ curve's 7032 x 1.099).

### Card bodies at levels 9, 13, 14, 15, 16

Reference: CA per-level arrays, only for rows whose CA level-11 value equals the 2026
wiki level-11 value (no balance change since 2023).

| card | rarity | fields | levels | verdict |
|---|---|---|---|---|
| Knight | Common | HP, damage (and a measured hit at 9/14/16: 167/267/323) | 9-16 | exact match |
| Skeletons | Common | HP, damage | 9-16 | exact match |
| Archers, Minions, Goblins | Common | HP | 9-16 | exact match |
| Musketeer | Rare | HP | 9-16 | exact match |
| Hog Rider | Rare | HP, damage | 9-16 | exact match |
| Prince, P.E.K.K.A, Baby Dragon | Epic | HP | 9-16 | within 0.7 % (source disagreement) |
| Mega Knight | Legendary | HP, damage | 9-16 | within 0.7 % |
| Miner, Princess, Ice Wizard | Legendary | HP | 9-16 | within 0.7 % |
| Archer Queen, Mighty Miner | Champion | HP | 11, 13-16 | within 0.7 % |

Source disagreement (not counted as a mismatch): CA scales each row from its rarity's
first level (Prince L6 1200 -> L16 1200 x 256 % = 3072); the shipped 16.635 client rows
are re-based to a Level-1 Common base with `Rarity = "Common"` (Prince 750 -> L16 750 x
409 % = 3067). Level 11 is identical; other levels differ by rounding only. The engine
follows the client rows, which should be the live game's; the 1 % pin catches any real
curve error (a wrong-rarity curve is off by 10 % or more).

Cards whose level-11 value changed since 2023 (Barbarians, Bomber, Royal Giant, Mini
P.E.K.K.A, Giant, Wizard, Golden Knight, Monk, Electro Wizard, ...) are left to the s1..s6
audits, which pin them at 11 and 16.

### Below the rarity's first level (new)

A Rare row (Musketeer, labelled Rare) is floored: side level 1 plays a level-3 Musketeer
(340) - match. The Epic, Legendary and Champion rows are labelled Common in the shipped
tables, so a side level below their first level keeps scaling down the Common curve:

| card | side level | real (first level) | engine |
|---|---|---|---|
| Archer Queen | 9 | 1000 (L11) | 828 |
| Princess | 5 | 216 (L9) | 148 |
| P.E.K.K.A | 3 | 2350 (L6) | 1777 |
| Mega Knight | 8 | 3300 (L9) | 3010 |

This contradicts REAL_GAME_STATS.md's "no stat effect" claim for the rarity labels; it
holds only at levels at or above the rarity's first level. No effect at the default 11.

## Mismatches ranked by gameplay impact

1. **Royal Recruits formation** (shape + 3/3 and 4/2 splits) - the card's identity is a
   two-lane line; the engine plays a 1.1-tile hexagon that goes 2+4 or 0+6. Cause:
   mechanic - the port of crforge `Formation` drops the line branch for a card with a
   `SummonWidth` (Formation.java:144-145, `x = index*width/(slots-1) - width/2`,
   zig-zag `y = radius*(index%2) - radius/2`), and `SPAWN_ALL` carries no width. Owner:
   `battle.py` play_card formation + `tools/generate_card_data.py` (emit summon_width).
2. **Royal Hogs formation** (stacked on one point; no 2/2 or 3/1 split). Same cause and
   owner as 1 (summon radius 1 plus a width line).
3. **Display-spelling aliases deploy one body** (Skeleton Army 3 instead of 15, Royal
   Recruits refused, nine others 1 body). High impact for any caller that passes display
   names (bridge / vision labels / replay commands). Cause: `play_card` looks up
   `SPAWN.get(card) or SPAWN_ALL.get(card) or SPAWN.get(row) or SPAWN_ALL.get(row)` where
   `row` is the body; the alias must map to the card's spawn key. Also the
   'Royal Recruits' alias points at an event row. Owner: `card_data_all.py` ALIASES
   (generator) and `battle.py` play_card.
4. **Rascals deploy stagger** missing (all three at 1.0 s, real 1.0/1.1/1.2 s). Data:
   `SPAWN_ALL['Rascals']` delay 0 (and the girls' group should be the second group).
   Owner: generator / card data.
5. **Champion / Legendary / Epic below their first level** scale down instead of
   flooring (only reachable with side levels < 11, e.g. a uniform level-9 battle). Data
   label: these rows are `Rarity = "Common"`; `_rarity` / the floor should use the card's
   real rarity. Owner: `scaling.py` / `battle._rarity` callers.
6. **Skeletons summon radius** 500 vs real 700 (CA), medium confidence (CA is 2023 data;
   no later wiki History change). The curated `SPAWN['Skeleton']` has 700 but is never read
   for the `Skeletons` key. Owner: card data.
7. **King's Tower level-16 HP** 7728 vs 7704, low-medium confidence (single source). Owner:
   scaling KING_ curve, only after a second source confirms.

Matches (23 tests): all triangle / square / star / hexagon / pair shapes, Skeleton Army
scatter, Skeleton Dragons 3-tile spacing, Rascal boy in front, Goblin stagger 0.2 s, 0.1 s
stagger on 15 cards, no stagger for Skeletons / Skeleton Army, 1 s deploy on every
formation card, left/right and top/bottom mirroring, Three Musketeers' centred 2+1 split,
crown towers at king levels 9-14 (HP and shot), King shot at 16, card bodies at 9-16 for
16 cards of every rarity, Rare floor, measured Knight hits by level.

## Status after the formation-fix pass (2026-12-01)

The file now has 46 tests: 44 pass, 2 expected failures.

1-2. **Fixed.** `SPAWN_ALL` carries `width` (SummonWidth, from the game's card rows in
   `real_game_stats.json`, equal to the shipped `csv_logic__spells_characters`: Recruits
   14000, Hogs 3500, Recruits_Chess 17000). `formation.offset` is the single port of
   crforge `Formation.offset`, line branch included, used by both `play_card` and
   `fold_formation`. Recruits split 3+3 centred / 2+4 one tile off; Hogs 2+2 / 1+3.
3. **Fixed.** `play_card` reads the card's formation through `card_aliases.shipped_card`
   and falls back to `card_aliases.play_row` for a stat-less alias row. Every
   multi-body card plays its whole formation by its client key, its English name and its
   vision key.
4. **Fixed.** `SPAWN_ALL['Rascals']` has `delay_second` 100 (SummonDeployDelaySecond),
   so the bodies are ready at 1.0 / 1.1 / 1.2 s.
5. **Fixed.** `play_card` floors the level with `scaling.card_level_floor` and the card
   catalogue's `CARD_RARITY`.
6. **Kept at 500 (expected failure, now against 530).** The newest dated source is
   Version History 2026-10-05 (530; CA's 700 is 2023). The 16.635.8 table that the
   recordings use has 500: real_ladder tick 367 is bit-identical at 500, and 530 broke 29
   recording tests. The deck row `SPAWN['Skeleton']` is unified on 500.
7. **Unchanged (expected failure).** There is no second source for 7704. The level-16
   recordings show 7728, but they are crforge output and so not independent.
