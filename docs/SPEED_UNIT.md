# Movement speed unit

**Verdict: the engine is right.** A card's `speed` column is spent as that many game
units per 50 ms tick, so Medium (60) walks 1200 units/s = **1.2 tiles/s**, Slow (45)
0.9, Fast (90) 1.8, Very Fast (120) 2.4. The "60 tiles per minute = 1.0 tile/s" reading
has no source and is contradicted by the game's own traces and by community timings.
No engine change; no pins moved except the wording of one test that called the refuted
reading "the reference".

Pinned by `src/crsim/tests/test_economy_speed.py`:
`RealGameSpeedScaleTest` (both tests) and `test_movement_speed_is_consumed_as_game_units_per_tick`.

## Where the 1.0 tile/s reading came from

- The Fandom wiki's Cards page, section "Movement Speeds", lists only the tiers
  ("Cards that have a speed of 60 are classified as Medium", 30 / 45 / 60 / 90 / 120 / 135)
  with **no unit**. Its Glossary and the card pages give no unit either (checked through
  the wiki's MediaWiki API, 2026-12-01).
- the development notes 3.4 wrote "30 / 45 / 60 / 90 / 120 tiles per
  minute" with no citation; `test_economy_speed.py`, `CARD_FIDELITY.md`,
  `REAL_GAME_STATS.md` and `card_audit/s5.md` copied it as the reference convention.
- Web searches (RoyaleAPI, Liquipedia, deckshop-style stat sites, Reddit) found no
  published tiles/s conversion. Third-party pages quote the tier only ("Very Fast (120)").

## Evidence 1: the game's own traces (decisive)

`src/crsim/tests/data/replays/` holds three battles recorded in the game itself
(crforge's reference streams: "held tick by tick to battles recorded in the game",
data version 16.635.8). Per-frame displacement of every walking row, modal value:

| row | speed column | recorded units/frame |
|---|---|---|
| LavaHound, ElectroGiant | 45 | 44-45 |
| Knight, Barbarian, Phoenix, MegaKnight, LavaPups, MegaMinionHero | 60 | 59-60 |
| Skeleton, Minion, SkeletonWarrior, Assassin, TombstoneHeroSkeleton, DartBarrell | 90 | 89-90 |
| Goblin_Stab, SpearGoblin | 120 | 119-120 |

(RamRider shows 120 = 60 x its charge multiplier; Miner's 650 is its tunnel row.)
The tiles-per-minute reading would be 37.5 / 50 / 75 / 100. Every row rejects it.

The frame is 50 ms of real time, from two independent public anchors in the same traces:

- elixir rises 178 (of 10000 per elixir) a frame: 10000 / 178 x 50 ms = **2.81 s per
  elixir**, the documented single-elixir rate (2.8 s);
- the rate doubles to 357 on **frame 2401 = 120 s**, the documented start of double elixir
  at one minute remaining of three.

A tile is 1000 units: the princess towers sit at x = 3500 and 14500 (symmetric about
9000) in an arena 18 tiles wide, king towers at y = 3000 / 29000 of 32 tiles; the wiki's
tile ranges (Musketeer 6 tiles) are the rows' 6000.

So in the real game Medium = 60 units / 50 ms = 1.2 tiles/s.

The engine reproduces these traces tick for tick (`test_replay.py`
`test_recorded_walk_positions_are_tick_exact` and the real_ladder position tests), so a
scale error would have shown as position divergence from the first walking tick; it does
not.

## Evidence 2: community stopwatch timings

Fandom discussion "Troop speed in relation to arena size" (2016-08-13), training camp,
each troop "deployed in front of the tower", walking to the enemy tower:

| troop (tier) | community | engine first tower damage, deployed at (3500, 9500) | tiles/min reading |
|---|---|---|---|
| Knight (60) | reached ~12 s, swung in the 13th | 12.65 s | ~14.8 s |
| Giant (45) | ~16 s, 17th | 16.10 s | ~18.9 s |
| Mini P.E.K.K.A (90) | ~8 s, 9th | 9.20 s | ~10.6 s |
| Hog Rider (120) | ~6 s, 7th | 7.30 s | ~8.4 s |

The engine lands inside each window (to the end of the swing second plus 0.5 s for the
exact deploy spot); the 1.0 tile/s reading lands 1.1-2.8 s late on every troop. The
timings are second-resolution and the deploy point is approximate, so they corroborate;
the traces decide. A newer guide (ClashDecks Hog Rider guide) says Hog reaches the
tower "approximately 3.5 seconds from the bridge"; the engine's Hog played at the bridge
(y 14500) walks ~3.2 s after its 1 s deploy and deals damage at 5.2 s, consistent.

## Evidence 3: crforge's movement code

`pathfinding/move/SpeedConfig.java`: "Every speed is raw game units per tick: at 20 ticks
per second a speed of 60 is 1200 game units per second, or 1.2 arena tiles per second."
`SpeedBudget.java`: the budget is the speed column times percent modifiers (charge
multiplier, buffs) only; no global speed multiplier. `RouteFollower.java`: one
displacement per 250 units of budget, so 60 is one 60-unit step per tick. `UnitData.java`:
"Nothing here is converted. A speed of 60 is 60 game units per step." crforge holds this
against the same recordings, so it is a consequence of the traces, not an independent
assumption.

## Consequences

- `docs/REAL_GAME_STATS.md` open item: closed (engine matches).
- Card-audit speed rows: "engine tier = wiki tier" now also means the real tiles/s.
- the development notes speed range corrected to 0.6-2.4 tiles/s (Very Slow .. Very Fast;
  Ultra Fast 135 = 2.7).
