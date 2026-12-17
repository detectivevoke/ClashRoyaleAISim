# Conformance with crforge's own tests

The engine is a tick-exact port of crforge (commit 1f4243c4). This page tracks how many of the
behaviours crforge pins in its own JUnit tests are pinned, and pass, in this port. The benchmark is
now the real game: every ported test carries a `real-game: verified|unverified|contradicted (source)`
line, and crforge assertions that look at odds with documented real-game behaviour are listed below
instead of being pinned blindly.

Source of the inventory: every `@Test` / `@ParameterizedTest` method under
`crforge/core/src/test/java/org/crforge/core/` (a parameterized method counts once). The
`crforge-build/conformance` module holds no unit tests of its own: it replays reference traces,
which this repo already checks through `test_replay.py` / `test_harness.py`.

## Totals

| | count |
|---|---:|
| crforge test methods (N) | 2157 |
| covered before this work (a) | 168 |
| ported now (b) | 179 |
| ported now and passing (c) | 175 |
| ported now, expected failures (d) | 4 |
| not applicable to the port | 583 |
| not yet ported | 1227 |

Re-run 2026-12-01 on main `6143edf` (`python -m unittest test_conformance_<area>` from
`src/crsim/tests`): 178 tests; combat 10 OK (1 expected failure), entity 13 OK, grid 45 OK,
match 5 with **1 unexpected success** (`test_both_kings_falling_together_end_in_a_draw`: the
engine now draws, the decorator should go), math 30 OK, routing 75 OK (2 expected failures). So
3 expected failures remain of the 4 above.

"Covered before" is matched by test name (exact snake_case, or a fuzzy match inside a test file
that names the Java class), plus a few classes checked by hand (RarityTable, ScalingGlobals,
RouteSearchHeap, BattleRandom, DeckShuffle, Hand, MatchSide, Timeline). It undercounts: behavioural
suites such as `test_dash.py`, `test_charge.py`, `test_mirror.py` or `test_tornado_breadth.py`
cover parts of `battle/unit` under other names, so some "not yet ported" rows are partly pinned
already.

"Not applicable" means the Java test exercises a crforge subsystem the port does not have as such:
the action-graph runtime (`battle/action`), the expression compiler and filter language, the
game-table loaders (`battle/data`), the replay/scenario file formats (`battle/replay`), crforge's
fidelity ledger and Java utilities, and `battle/unit` tests that drive those row/action machinery
(Expression, Filter, Row*, RunOn*, TagBits, ...).

The new tests live in `src/crsim/tests/test_conformance_<area>.py`; every test cites the Java test
as `XxxTest.java:<line> <method>`. Run them with
`cd src/crsim/tests && python -m unittest test_conformance_math test_conformance_grid test_conformance_routing test_conformance_combat test_conformance_entity test_conformance_match`.

| file | crforge classes | tests | result |
|---|---|---:|---|
| test_conformance_math.py | FixedMathTest, TrigTablesTest | 30 | 30 pass |
| test_conformance_grid.py | CellGridTest, TileMapTest, RouteTest, RelocationTest, PathfindingGlobalsTest, StandardArenaTileMapTest | 45 | 45 pass |
| test_conformance_routing.py | CellCostFieldTest, CellTestsTest, FootprintOverlayTest, GridSearchServiceTest, LaneAssignmentTest, ReferenceEndpointTest, RouteSearchWrapperTest, RouteSearchTest (buffers) | 75 | 73 pass, 2 xfail |
| test_conformance_combat.py | DrainTest, HealingTest, KillTest, TypedHitTest | 10 | 9 pass, 1 xfail |
| test_conformance_entity.py | GridEntityStateTest, GridEntityTest | 13 | 13 pass |
| test_conformance_match.py | LadderMatchTest (gates, king, princess crown, double-king draw, drain steps) | 5 | 4 pass, 1 xfail |

## Expected failures: the engine-fixer work queue

Each is a test kept red-but-expected (`@unittest.expectedFailure`); fixing the engine turns it into
an "unexpected success", at which point the decorator comes off.

| # | test | crforge test | root-cause guess | engine file | real game |
|---|---|---|---|---|---|
| 1 | `test_conformance_match.LadderMatchConformanceTest.test_both_kings_falling_together_end_in_a_draw` | LadderMatchTest.java:173 | `Battle._check_win` scans side 0 first and gives side 1 the win the moment a king is down; crforge keeps 3-3, runs the tiebreaker (3300 ms) and ends a draw (winner -1). The port has no draw winner value. | battle.py `_check_win` | verified: both kings down together is a draw |
| 2 | `test_conformance_routing.CellTestsConformanceTest.test_rejects_water_and_not_placeable_cells` | CellTestsTest.java:64 | `UnitMovementQueries.cell_test` reads only the water bit; crforge `CellTests.cellBlocked` also rejects the not-placeable and blocked bits (king-tower cells, arena corners). | battle.py `UnitMovementQueries.cell_test` | unverified |
| 3 | `test_conformance_routing.CellTestsConformanceTest.test_rejects_points_outside_the_arena` | CellTestsTest.java:71 | the same `cell_test` answers 0 off the map; crforge answers 1. | battle.py `UnitMovementQueries.cell_test` | unverified |
| 4 | `test_conformance_combat.HealingConformanceTest.test_every_recorded_case` | HealingTest.java:37 | `Unit.take_heal` uses unbounded Python ints where `Healing.heal` wraps at 32 bits; 185/2000 recorded cases (sums past 2^31, maximum x percent overflow, negative maxima) differ. No in-game value reaches them, so this is low priority. | battle.py `Unit.take_heal` | unverified |

Leads found while porting but not pinned (no crforge test isolates them; each may be a deliberate,
recording-driven choice, so check `test_replay.py` before changing anything):

- `UnitMovementQueries.endpoint` (battle.py) calls `select_endpoint` with the avoidance flag fixed
  at 1 and `flying_no_water` set from `air`, where crforge's `GridMovementQueries.endpoint` passes
  `air`, `KS_POS_TO_TARGET_FLYING_NO_WATER` and `KS_POS_TO_TARGET_GROUND_AVOID_BUILDINGS`. The
  effect is that a ground unit's endpoint never ranks down building-footprint cells. It also
  passes the raw overlay value where crforge passes `CellTests.overlayBlocks` (>= building cost),
  and answers a cell-centre target where crforge answers -1 with no reference. The four
  ReferenceEndpointTest tower scenarios give the same cells either way.
- `UnitMovementQueries.relocate` passes the unit's own y as the reference row; crforge's
  `GridMovementQueries.relocate` passes -1.

## Real-game check of crforge's assertions

| crforge assertion | status | note |
|---|---|---|
| Knight L11 202 damage / 1766 HP; Princess Tower L11 3052 HP, King Tower 4824 HP, tower shot 109 (LevelScalingTest) | verified | CR wiki / RoyaleAPI level-11 stat tables; pinned in test_scaling.py |
| Both kings destroyed together end in a draw (LadderMatchTest.java:173) | verified | crforge agrees with the real game; the **port** contradicts it (expected failure 1) |
| A princess tower is one crown, the king three (LadderMatchTest.java:79, :118) | verified | CR wiki "Crowns" |
| Elixir regen 2.8 s / 1.4 s / ~0.93 s per elixir at 1x / 2x / 3x (TimelineTest, SpellVariantTest's FULL_BAR_3X = 930) | verified | CR wiki "Elixir" |
| Ground troops cross the river only on the two bridges (GridSearchServiceTest.java:273, TileMapTest.java:81) | verified | CR wiki "Arena" |
| A side starts with 6 elixir (LadderMatchTest.java:69 comment; the port's timeline row agrees) | **possible contradiction** | community guides commonly say a battle starts at 5 elixir; check against docs/REAL_GAME_MECHANICS.md before acting. Not pinned as a number here. Since pinned as a real-game mismatch: `test_real_game_mechanics.ElixirTest.test_starting_elixir` and a `test_real_engagements` case (both expected failures at 6143edf: the engine starts at 6, the real game at 5). |
| A unit on the exact centre line takes the right lane (LaneAssignmentTest.java:372) | unverified | no authoritative real-game source |
| Tiebreaker drain steps 1/10/20/40/50 by lowest tower (LadderMatchTest.java:449) | unverified | the real game drains towers after overtime, rates undocumented |
| King tower never heals back to full (HealingTest.java:55: 900+400 -> 999) | unverified | no public source |
| Routing costs, overlays, endpoint ranking, gate masks, integer helpers | unverified | engine internals with no public documentation; crforge (its source and its example recordings) is the only reference here, as REMAINING_PLAN's authority order item 3 allows for gaps the real game leaves open |

## Coverage by area

| area | crforge tests | covered before | ported now (pass) | ported now (xfail) | n/a | not yet ported |
|---|---:|---:|---:|---:|---:|---:|
| battle | 29 | 1 | 0 | 0 | 15 | 13 |
| battle/action | 61 | 0 | 0 | 0 | 61 | 0 |
| battle/data | 150 | 0 | 0 | 0 | 150 | 0 |
| battle/deploy | 9 | 0 | 0 | 0 | 0 | 9 |
| battle/expression | 19 | 0 | 0 | 0 | 19 | 0 |
| battle/filter | 9 | 0 | 0 | 0 | 9 | 0 |
| battle/match | 30 | 15 | 4 | 1 | 3 | 7 |
| battle/projectile | 6 | 0 | 0 | 0 | 0 | 6 |
| battle/replay | 129 | 0 | 0 | 0 | 129 | 0 |
| battle/spawn | 8 | 0 | 0 | 0 | 0 | 8 |
| battle/unit | 1111 | 1 | 0 | 0 | 164 | 946 |
| fidelity | 9 | 0 | 0 | 0 | 9 | 0 |
| pathfinding | 43 | 0 | 13 | 0 | 0 | 30 |
| pathfinding/combat | 62 | 45 | 9 | 1 | 0 | 7 |
| pathfinding/grid | 144 | 20 | 119 | 2 | 3 | 0 |
| pathfinding/index | 25 | 0 | 0 | 0 | 0 | 25 |
| pathfinding/math | 31 | 0 | 30 | 0 | 1 | 0 |
| pathfinding/move | 112 | 26 | 0 | 0 | 0 | 86 |
| pathfinding/state | 24 | 0 | 0 | 0 | 0 | 24 |
| pathfinding/target | 126 | 60 | 0 | 0 | 0 | 66 |
| util | 20 | 0 | 0 | 0 | 20 | 0 |
| **total** | **2157** | **168** | **175** | **4** | **583** | **1227** |

## Coverage map by crforge test class

Generated on 2026-11-30 by an inventory pass over crforge's test sources: each Java test method is
matched to a `test_conformance_*` test citing it, to an existing test of the same (or a similar)
name in a file that names the Java class, or to a not-applicable rule; the rest are "not yet".

| area | class | tests | covered before | ported pass | ported xfail | n/a | not yet | port tests / note |
|---|---|---:|---:|---:|---:|---:|---:|---|
| battle | BattlePackageDependencyTest | 2 | 0 | 0 | 0 | 2 | 0 | Java package layering |
| battle | BattleRandomTest | 1 | 1 | 0 | 0 | 0 | 0 | test_timing.py |
| battle | BattleTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle | EntityHolderTest | 13 | 0 | 0 | 0 | 13 | 0 | Java entity container |
| battle | TargetLocksTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/action | ActionCompositesTest | 14 | 0 | 0 | 0 | 14 | 0 |  |
| battle/action | ActionContextTest | 6 | 0 | 0 | 0 | 6 | 0 |  |
| battle/action | ActionHolderTest | 8 | 0 | 0 | 0 | 8 | 0 |  |
| battle/action | ActionLeavesTest | 7 | 0 | 0 | 0 | 7 | 0 |  |
| battle/action | ActionRuntimeTest | 12 | 0 | 0 | 0 | 12 | 0 |  |
| battle/action | DamageTypeTest | 4 | 0 | 0 | 0 | 4 | 0 |  |
| battle/action | GhostEvoTest | 7 | 0 | 0 | 0 | 7 | 0 |  |
| battle/action | TargetIndicatorAttackTest | 3 | 0 | 0 | 0 | 3 | 0 |  |
| battle/data | ActionClassNamesTest | 3 | 0 | 0 | 0 | 3 | 0 |  |
| battle/data | ActionCycleTest | 2 | 0 | 0 | 0 | 2 | 0 |  |
| battle/data | ActionRowsTest | 55 | 0 | 0 | 0 | 55 | 0 |  |
| battle/data | BattleRecordsTest | 69 | 0 | 0 | 0 | 69 | 0 |  |
| battle/data | GameObjectFilterListTest | 4 | 0 | 0 | 0 | 4 | 0 |  |
| battle/data | GameTablesTest | 8 | 0 | 0 | 0 | 8 | 0 |  |
| battle/data | NewTableFormsTest | 7 | 0 | 0 | 0 | 7 | 0 |  |
| battle/data | ShippedGameTablesTest | 2 | 0 | 0 | 0 | 2 | 0 |  |
| battle/deploy | CardPlacementTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/deploy | FormationTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/deploy | MapCheckTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/deploy | PlacementSearchTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/expression | BattleFunctionsTest | 3 | 0 | 0 | 0 | 3 | 0 |  |
| battle/expression | ExpressionCompilerTest | 10 | 0 | 0 | 0 | 10 | 0 |  |
| battle/expression | ExpressionEvaluatorTest | 6 | 0 | 0 | 0 | 6 | 0 |  |
| battle/filter | GameObjectFilterTest | 9 | 0 | 0 | 0 | 9 | 0 |  |
| battle/match | DeckShuffleTest | 3 | 3 | 0 | 0 | 0 | 0 | test_deck_parity.py, test_timing.py |
| battle/match | HandTest | 2 | 2 | 0 | 0 | 0 | 0 | test_timing.py |
| battle/match | LadderMatchTest | 12 | 0 | 4 | 1 | 0 | 7 | test_conformance_match.py |
| battle/match | MatchSideTest | 5 | 5 | 0 | 0 | 0 | 0 | test_timing.py |
| battle/match | SpellVariantTest | 3 | 0 | 0 | 0 | 3 | 0 | MergeMaiden spell-variant picker not exposed as a unit |
| battle/match | TimelineTest | 5 | 5 | 0 | 0 | 0 | 0 | test_timing.py |
| battle/projectile | ProjectileActionsTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/projectile | ProjectilePendingDamageTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/replay | CommandTypesTest | 6 | 0 | 0 | 0 | 6 | 0 |  |
| battle/replay | GeneratedKingLevelTest | 1 | 0 | 0 | 0 | 1 | 0 |  |
| battle/replay | ReplayBattleTest | 4 | 0 | 0 | 0 | 4 | 0 |  |
| battle/replay | ReplayCaptureBlockTest | 7 | 0 | 0 | 0 | 7 | 0 |  |
| battle/replay | ReplayFolderTest | 1 | 0 | 0 | 0 | 1 | 0 |  |
| battle/replay | ReplayFormatTest | 6 | 0 | 0 | 0 | 6 | 0 |  |
| battle/replay | ReplayScenarioEveryFieldTest | 41 | 0 | 0 | 0 | 41 | 0 |  |
| battle/replay | ReplayScenarioNewerDataTest | 4 | 0 | 0 | 0 | 4 | 0 |  |
| battle/replay | ReplayScenarioTest | 47 | 0 | 0 | 0 | 47 | 0 |  |
| battle/replay | ScenarioArenaTest | 5 | 0 | 0 | 0 | 5 | 0 |  |
| battle/replay | ScenarioWriterTest | 7 | 0 | 0 | 0 | 7 | 0 |  |
| battle/spawn | SpawnPassableTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/spawn | SpawnPerformTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/spawn | SpawnPlacementTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | ActionDamageScalingTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | AngryBarbariansEvolutionTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | ArrowsDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | AttackSequenceEntryFormsTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BalloonHeroAbilityTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleAbilityDeliveredRefundTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleAbilityTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleActionSpawnTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleAirToGroundTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleAreaEffectFilterFormTest | 13 | 0 | 0 | 0 | 13 | 0 | data-driven action/row machinery |
| battle/unit | BattleAreaEffectFilterTargetsTest | 5 | 0 | 0 | 0 | 5 | 0 | data-driven action/row machinery |
| battle/unit | BattleAreaEffectLaunchTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| battle/unit | BattleAreaEffectLifeTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleAreaEffectSpawnTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleAreaEffectTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleAreaHitDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleAreaLinkPathTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleAreaSpawnRunTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleAttackActionTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleAttackFacingTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleAttackSelfActionTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleAttackSequenceBuffOnDamageTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleAttackSequenceEntryTest | 9 | 0 | 0 | 0 | 0 | 9 |  |
| battle/unit | BattleAttackSequenceTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleBlowdartEvoTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleBlowdartPoisonDrainTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleBodyOverDasherTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleBodyOverGuardTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleBodyOverTunnelTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleBomberEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleBossBanditTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleBuffAfterHitsTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleBuffDamageDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleBuffDamagePercentTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleBuffDeathSpawnStartTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleBuffHitSourceTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleBuffOnDamageDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleBuildingBesideBuildingContactTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleBuildingEvoTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleBuildingPlacementTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleCardPlayTest | 5 | 0 | 0 | 0 | 3 | 2 | port has no command queue; port has no command queue (replays schedule run ticks) |
| battle/unit | BattleCastIdSpecificBuffTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleChainHopOrphanTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleChampionCloneTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleChampionRefundTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleChampionTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleChampionViewsTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleChangeDataTest | 9 | 0 | 0 | 0 | 9 | 0 | data-driven action/row machinery |
| battle/unit | BattleCharacterRingSpawnTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleChargeTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleCircleKillDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleClientActionsTest | 2 | 0 | 0 | 0 | 2 | 0 | data-driven action/row machinery |
| battle/unit | BattleCloneTest | 37 | 0 | 0 | 0 | 0 | 37 |  |
| battle/unit | BattleCombatDisabledTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleContextBoardTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleContinuousDamageTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleDashImmuneFilterTest | 2 | 0 | 0 | 0 | 2 | 0 | data-driven action/row machinery |
| battle/unit | BattleDashLandingAreaGateTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDashLandingDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDashPushedRouteTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDashShieldLostPushTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleDashTargetHoldTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDashTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleDashUnderPullTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleDashWindupPushedStateTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDataVersionTest | 4 | 0 | 0 | 0 | 4 | 0 | data-driven action/row machinery |
| battle/unit | BattleDealDamageTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleDeathActionSlotTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDeathAreaInsetTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDeathHookTest | 13 | 0 | 0 | 0 | 0 | 13 |  |
| battle/unit | BattleDeathSpawnRowsTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDeathSwitchOrderTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDeathTickTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDeployingPushTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleDestroyedTowerSpawnTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDirectHitAreaGateTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleDirectHitDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleEarthquakeTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| battle/unit | BattleElectroDragonEvoTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleElectroGiantTest | 26 | 0 | 0 | 0 | 0 | 26 |  |
| battle/unit | BattleEliteArcherHeroTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleElixirTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleEnchantAreaCauseTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleEnchantGiverLeftTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleEnchantedBerserkerTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleEnchantedDashTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleEnchantedDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleEnchantedRidersTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleEnchantedSequenceTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleEnchantedSpawnTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleEndHitAcceptedTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleEvolutionTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleExecuteIfTrueTest | 3 | 0 | 0 | 0 | 3 | 0 | data-driven action/row machinery |
| battle/unit | BattleExpressionEnvironmentTest | 17 | 0 | 0 | 0 | 17 | 0 | data-driven action/row machinery |
| battle/unit | BattleFilterKindsTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleFiltersAndTagsTest | 2 | 0 | 0 | 0 | 2 | 0 | data-driven action/row machinery |
| battle/unit | BattleFishermanTest | 31 | 0 | 0 | 0 | 0 | 31 |  |
| battle/unit | BattleGiantHeroAbilityTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle/unit | BattleGoblinCageEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleGoblinDrillEvoTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleGoblinHutTest | 12 | 0 | 0 | 0 | 0 | 12 |  |
| battle/unit | BattleGoblinsteinTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle/unit | BattleGraveyardTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleGuardChargeAreaTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleHealSpiritTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleHeldDasherStunTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleHeroSlotTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleHitExpressionsTest | 4 | 0 | 0 | 0 | 4 | 0 | data-driven action/row machinery |
| battle/unit | BattleHitTargetActionTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleHookedAreaPushTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleHoveringTest | 12 | 0 | 0 | 0 | 0 | 12 |  |
| battle/unit | BattleHunterEvoTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleHunterFanNoTargetTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleIceGolemiteHeroSlowTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleIceSpiritEvoTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleImpactAreaInsetTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleImpactSpawnTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleInfernoDragonEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleIntervalRepetitionsTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleJumpCheckTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleJumpHeightTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKamikazeCurseDeleteTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKamikazeDiscardedHitTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleKamikazeDrainDeathTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKamikazeHealDropTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKamikazeKillDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKillActionTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKingKillTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKnightHeroShieldTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKnightHeroTauntBuildingTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleKnightHeroTauntCarrierTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleKnightHeroTauntDeployingTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleKnightHeroTauntLaneSwitchTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleKnightHeroTauntTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleKnightHeroTauntUnitTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleKnockCarrierTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleKnockDraggedFishermanTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleLandingFreezeReloadTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleLaserBallTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleLaserBallWaitingTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleLevelChangeTest | 13 | 0 | 0 | 0 | 0 | 13 |  |
| battle/unit | BattleLittlePrinceTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleLoadFirstHitTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleMarkPinTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleMegaKnightTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleMegaMinionHeroTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleMegaMinionMarkDiedTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleMegaMinionReturnTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleMergeMaidenTest | 16 | 0 | 0 | 0 | 0 | 16 |  |
| battle/unit | BattleMightyMinerTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| battle/unit | BattleMiniPekkaHeroQuestTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleMinimumRangeSelectionTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleMirrorEvolutionTest | 9 | 0 | 0 | 0 | 0 | 9 |  |
| battle/unit | BattleMirrorHeroTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleMirrorTest | 11 | 1 | 0 | 0 | 0 | 10 | test_mirror.py |
| battle/unit | BattleMonkComboTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleMonkTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleMorphIdListTest | 2 | 0 | 0 | 0 | 2 | 0 | data-driven action/row machinery |
| battle/unit | BattleMovementComponentBySpeedTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleMultipleTargetsTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleMusketeerHeroTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleMusketeerSnipeTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattlePekkaEvoContextTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattlePekkaEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattlePendingDamageTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle/unit | BattlePhoenixTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattlePingpongDeflectTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattlePingpongResumeStandTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattlePingpongReturnStunnedTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattlePlacementPreviewTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattlePlantedChampionTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattlePlayerDataTest | 5 | 0 | 0 | 0 | 5 | 0 | data-driven action/row machinery |
| battle/unit | BattleProjectileAreaDrainTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleProjectileBuffDrainTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleProjectileFlightTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleProjectileGroupBuffTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleProjectileHitDrainTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleProjectileUnmodelledHitTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattlePushbackEndRouteTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleQueuedHitDeathActionTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleRageBarbarianEvoTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleRageBottleTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleReferenceLossTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleRiderIgnoreListTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleRolledChampionTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| battle/unit | BattleRowColumnsTest | 3 | 0 | 0 | 0 | 3 | 0 | data-driven action/row machinery |
| battle/unit | BattleRowNoAttackTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleRowRefusalTest | 4 | 0 | 0 | 0 | 4 | 0 | data-driven action/row machinery |
| battle/unit | BattleRoyalHogEvoTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleRoyalHogGroundedTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleRunIfExistsTest | 5 | 0 | 0 | 0 | 5 | 0 | data-driven action/row machinery |
| battle/unit | BattleRunOnAttachedTest | 2 | 0 | 0 | 0 | 2 | 0 | data-driven action/row machinery |
| battle/unit | BattleRunOnInstigatorTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleRunOnResolvedConeTest | 5 | 0 | 0 | 0 | 5 | 0 | data-driven action/row machinery |
| battle/unit | BattleRunOnResolvedTest | 6 | 0 | 0 | 0 | 6 | 0 | data-driven action/row machinery |
| battle/unit | BattleSelectDrawTest | 3 | 0 | 0 | 0 | 3 | 0 | data-driven action/row machinery |
| battle/unit | BattleShapeSelectorTest | 7 | 0 | 0 | 0 | 7 | 0 | data-driven action/row machinery |
| battle/unit | BattleShapedFilterFormTest | 3 | 0 | 0 | 0 | 3 | 0 | data-driven action/row machinery |
| battle/unit | BattleShieldLostTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleShownAttackColumnsTest | 1 | 0 | 0 | 0 | 1 | 0 | data-driven action/row machinery |
| battle/unit | BattleSkeletonArmyEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleSkeletonBalloonEvoTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleSkeletonBarrelTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleSkeletonKingTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleSkeletonsEvoTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleSlapPushPhaseTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleSnowballEvoTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| battle/unit | BattleSpawnedChampionTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleSpawnerRowsInTurnTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleStartCooldownTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleStartingBuffTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleStunnedWindupPushTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleTableValueShapeTest | 5 | 0 | 0 | 0 | 5 | 0 | data-driven action/row machinery |
| battle/unit | BattleTagBitsTest | 4 | 0 | 0 | 0 | 4 | 0 | data-driven action/row machinery |
| battle/unit | BattleTargetIndicatorTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleTauntEndResumeTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleTauntTest | 10 | 0 | 0 | 0 | 0 | 10 |  |
| battle/unit | BattleTeslaTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleThreeMusketeersTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle/unit | BattleTornadoLayerTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleTornadoTest | 6 | 0 | 0 | 0 | 0 | 6 |  |
| battle/unit | BattleTowerDownRiderSpawnTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleTowerTargetingTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleTravellingHitDrainTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleTunnelTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| battle/unit | BattleUppercutAttractTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleUppercutWindTest | 26 | 0 | 0 | 0 | 0 | 26 |  |
| battle/unit | BattleValkyrieHeroTauntTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleVariablesTest | 3 | 0 | 0 | 0 | 3 | 0 | data-driven action/row machinery |
| battle/unit | BattleWaitingRidersTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleWaitingToDeployHitTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | BattleWallBreakerEvoTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | BattleWarpTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BattleWitchEvoTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BattleWizardDeployTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BattleWizardHeroTest | 13 | 0 | 0 | 0 | 0 | 13 |  |
| battle/unit | BerserkerHeroAbilityTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | BodyDeflectTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | BomberEvolvedDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | BuffComponentTest | 12 | 0 | 0 | 0 | 0 | 12 |  |
| battle/unit | ChainFirstSearchTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | ChefCookingTowerLostTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | ClearingKillEntryTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | CombatGateTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | DamageEntryReductionTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | DarkPrinceHeroTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | DeflectPassTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | DeflectTargetBuffTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | ElectroGiantEvolutionTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | EliteArcherHeroParallelShotTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | FirecrackerDeflectTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | FishermanDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | GoblinBarrelDeflectTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | GoblinsteinDeathAreaEndTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | GoldenKnightChargeTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | HunterDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | HunterNetDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | HunterVolleyQueuedTotalTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | IgnoreHeightDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | InstantCastRouteTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | MagicArcherDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | MinionHordeEvolutionTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | MonkDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | PlayerCommandsTest | 29 | 0 | 0 | 0 | 29 | 0 | Java command objects |
| battle/unit | PrincessDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | PrincessEvolutionTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | ProjectileBuffHiddenTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | RiderShotDeflectTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | RiderTest | 15 | 0 | 0 | 0 | 0 | 15 |  |
| battle/unit | RoninParryTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | RootlessDeflectTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| battle/unit | SkeletonKingChargesTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | SnowballRollDeflectTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | SpellCardTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| battle/unit | SpellDeflectTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| battle/unit | Standard1v1BattleTowersTest | 7 | 0 | 0 | 0 | 7 | 0 | alternate tower spawn groups / altered tables |
| battle/unit | TombstoneHeroTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | TowerShotDeflectTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| battle/unit | UnitSpawnerTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| battle/unit | UppercutAvoidanceTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| battle/unit | ValkyrieHeroAbilityTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| fidelity | FidelityLedgerTest | 9 | 0 | 0 | 0 | 9 | 0 |  |
| pathfinding | EntityFlagsTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| pathfinding | GridEntityStateTest | 8 | 0 | 8 | 0 | 0 | 0 | test_conformance_entity.py |
| pathfinding | GridEntityTest | 5 | 0 | 5 | 0 | 0 | 0 | test_conformance_entity.py |
| pathfinding | GridMovementAnswersTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| pathfinding | GridOverlayRotationTest | 2 | 0 | 0 | 0 | 0 | 2 |  |
| pathfinding | GridStateSetterTest | 19 | 0 | 0 | 0 | 0 | 19 |  |
| pathfinding/combat | AreaDamageTest | 8 | 1 | 0 | 0 | 0 | 7 | test_combat.py |
| pathfinding/combat | DamageApplicationTest | 13 | 13 | 0 | 0 | 0 | 0 | test_combat.py |
| pathfinding/combat | DrainTest | 3 | 0 | 3 | 0 | 0 | 0 | test_conformance_combat.py |
| pathfinding/combat | HealingTest | 2 | 0 | 1 | 1 | 0 | 0 | test_conformance_combat.py |
| pathfinding/combat | HitPointsTest | 8 | 8 | 0 | 0 | 0 | 0 | test_scaling.py |
| pathfinding/combat | KillTest | 1 | 0 | 1 | 0 | 0 | 0 | test_conformance_combat.py |
| pathfinding/combat | LevelScalingTest | 12 | 12 | 0 | 0 | 0 | 0 | test_scaling.py |
| pathfinding/combat | PackedLevelTest | 5 | 5 | 0 | 0 | 0 | 0 | test_level_scaling_damage.py, test_scaling.py |
| pathfinding/combat | RarityTableTest | 4 | 4 | 0 | 0 | 0 | 0 |  |
| pathfinding/combat | ScalingGlobalsTest | 2 | 2 | 0 | 0 | 0 | 0 |  |
| pathfinding/combat | TypedHitTest | 4 | 0 | 4 | 0 | 0 | 0 | test_conformance_combat.py |
| pathfinding/grid | CellCostFieldTest | 15 | 0 | 15 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | CellGridTest | 6 | 0 | 6 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/grid | CellTestsTest | 8 | 0 | 3 | 2 | 3 | 0 | test_conformance_routing.py; no port unit (overlayBlocks inlined) |
| pathfinding/grid | FootprintOverlayTest | 12 | 0 | 12 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | GridSearchServiceTest | 7 | 0 | 7 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | LaneAssignmentTest | 10 | 0 | 10 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | PathfindingGlobalsTest | 5 | 0 | 5 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/grid | ReferenceEndpointTest | 15 | 0 | 15 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | RelocationTest | 7 | 0 | 7 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/grid | RouteSearchHeapTest | 6 | 6 | 0 | 0 | 0 | 0 | test_grid.py |
| pathfinding/grid | RouteSearchTest | 16 | 14 | 2 | 0 | 0 | 0 | test_conformance_routing.py, test_grid.py |
| pathfinding/grid | RouteSearchWrapperTest | 9 | 0 | 9 | 0 | 0 | 0 | test_conformance_routing.py |
| pathfinding/grid | RouteTest | 13 | 0 | 13 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/grid | StandardArenaTileMapTest | 1 | 0 | 1 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/grid | TileMapTest | 14 | 0 | 14 | 0 | 0 | 0 | test_conformance_grid.py |
| pathfinding/index | SegmentTestsTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| pathfinding/index | SpatialIndexTest | 20 | 0 | 0 | 0 | 0 | 20 |  |
| pathfinding/math | FixedMathTest | 26 | 0 | 25 | 0 | 1 | 0 | test_conformance_math.py; no 3-axis helper in the port |
| pathfinding/math | TrigTablesTest | 5 | 0 | 5 | 0 | 0 | 0 | test_conformance_math.py |
| pathfinding/move | AlignedStaticCheckTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| pathfinding/move | AvoidanceHandlerTest | 24 | 0 | 0 | 0 | 0 | 24 |  |
| pathfinding/move | BuffPushTest | 6 | 1 | 0 | 0 | 0 | 5 | test_tornado_breadth.py |
| pathfinding/move | DashStartTest | 4 | 0 | 0 | 0 | 0 | 4 |  |
| pathfinding/move | DirectionInitializerTest | 5 | 0 | 0 | 0 | 0 | 5 |  |
| pathfinding/move | DisplacementTest | 13 | 0 | 0 | 0 | 0 | 13 |  |
| pathfinding/move | GridMoveTest | 4 | 4 | 0 | 0 | 0 | 0 | test_movement.py |
| pathfinding/move | MovementVisitTest | 14 | 10 | 0 | 0 | 0 | 4 | test_movement.py |
| pathfinding/move | PushPassTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| pathfinding/move | PushbackRequestTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| pathfinding/move | RoutePreparationTest | 13 | 0 | 0 | 0 | 0 | 13 |  |
| pathfinding/move | SingleNodeRouteTest | 3 | 0 | 0 | 0 | 0 | 3 |  |
| pathfinding/move | SpeedBudgetTest | 11 | 11 | 0 | 0 | 0 | 0 | test_movement.py |
| pathfinding/state | EntityStateVisitTest | 17 | 0 | 0 | 0 | 0 | 17 |  |
| pathfinding/state | HideHandlerTest | 7 | 0 | 0 | 0 | 0 | 7 |  |
| pathfinding/target | AttackTimerAdvanceTest | 12 | 12 | 0 | 0 | 0 | 0 | test_targeting.py |
| pathfinding/target | CandidateSelectorTest | 11 | 0 | 0 | 0 | 0 | 11 |  |
| pathfinding/target | DefaultTargetSelectionTest | 9 | 1 | 0 | 0 | 0 | 8 | test_targeting.py |
| pathfinding/target | DirectHitTest | 6 | 6 | 0 | 0 | 0 | 0 | test_combat.py |
| pathfinding/target | FirstHitAfterLockTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| pathfinding/target | HitApplicationTest | 19 | 8 | 0 | 0 | 0 | 11 | test_combat.py |
| pathfinding/target | MultiTargetLookupTest | 10 | 0 | 0 | 0 | 0 | 10 |  |
| pathfinding/target | RangeTestTest | 11 | 9 | 0 | 0 | 0 | 2 | test_targeting.py |
| pathfinding/target | ReferenceSetterTest | 4 | 4 | 0 | 0 | 0 | 0 | test_targeting.py |
| pathfinding/target | ReferenceValidatorTest | 12 | 0 | 0 | 0 | 0 | 12 |  |
| pathfinding/target | RemovalNoticeTest | 8 | 0 | 0 | 0 | 0 | 8 |  |
| pathfinding/target | TargetPriorityTest | 3 | 3 | 0 | 0 | 0 | 0 | test_targeting.py |
| pathfinding/target | TargetingGlobalsTest | 1 | 0 | 0 | 0 | 0 | 1 |  |
| pathfinding/target | TargetingVisitTest | 19 | 17 | 0 | 0 | 0 | 2 | test_targeting.py |
| util | DeepCopyTest | 9 | 0 | 0 | 0 | 9 | 0 |  |
| util | GameUnitsTest | 2 | 0 | 0 | 0 | 2 | 0 |  |
| util | ValidationUtilsTest | 9 | 0 | 0 | 0 | 9 | 0 |  |
