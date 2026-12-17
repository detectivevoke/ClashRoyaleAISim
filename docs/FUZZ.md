# Invariant fuzzing (tools/fuzz_engine.py)

Campaign of 2026-12-01 on `main` at 8fbaa77. The fuzzer looks for crashes and impossible
states that the hand-written tests miss. It never compares numbers with crforge or the real
game; it only checks rules that must always hold.

## Status of F6, F7, F9 and F11

* **F6, F7, F9: fixed** in `battle.py` (sections below). Their reproducers run as ordinary
  tests (`FIXED` in `test_invariants_fuzz.py`); `DeckSlotIdentity` covers the other F9 pairs.
* **F11** (found on main 06871a8, smoke seed 95): the Little Prince's Royal Rescue guard
  (ChampionGuard) was created on a river cell and stood there deploying. Reproducer
  `little_prince_guard_spawned_on_water.json` (LittlePrince at (15595, 8479), ability at tick
  261, guard at (16284, 16775), cell (32, 33), at tick 311). The F5 guard-spawn fix (c521dd3)
  moves it off the water; the reproducer is an ordinary test.

## The tool

`python tools/fuzz_engine.py --cases N --jobs 3 --out runs/fuzz` runs N seeded cases.
Each case is a plain JSON dict, so any failure replays exactly with
`--repro case.json`. `--shrink <dir>` reduces one case per failure signature with ddmin. It
cuts the run after the failing tick, drops the fork, the determinism rerun, actions, heroes
and levels where it can, and writes `<dir>/repros/<signature>.json`.

There are two kinds of case:

* **battle** (86%): two random 8-card decks from the playable pool (138 cards: troops,
  spells, buildings, champions, Mirror, MergeMaiden variants), random card and king levels
  9-15, and sometimes 1-2 hero-form cards. A driver plays every 3/6/10/16 ticks:
  * legal plays: a card from the hand, enough elixir, a point the deploy rule accepts. Points
    are biased to the arena edges, the deploy-area borders, the bridges and the banks; spells
    can land anywhere in the arena.
  * hero ability activations on random units, dead ones and enemies included.
  * 0/10/25% deliberately illegal plays that must be refused without changing anything: a
    card in the queue, a card not in the deck, a troop outside the deploy area, a spell off
    the arena.

  Most battles run 400-1600 ticks, 20% run up to 3800, and 10% are played to the end. In 30%
  of battles the board is forked with `Bridge.fork` mid-game:
  * a twin is stepped in lockstep with the same actions (fork fidelity);
  * a rogue is stepped with divergent random actions, interleaved tick by tick with the
    original (fork independence).

  Fork battles, plus 25% of the others, are re-run without the fork and compared with
  `tools/bench_engine.py`'s `BoardHasher`, cumulated per tick (determinism, and proof the
  forks never leaked).
* **fold** (14%): a random, well-formed §1.1 event log, folded with `replay_from_seed`. Its
  lines can be plays (some with `t: spell` and `deploy_ticks`), ability lines on the tick of
  their hero's play, `hand_change`, `tower_destroyed`, `overtime`, `match_end`, re-label
  repairs and desync lines. The checks:
  * the same log folded twice is bit-identical;
  * `fold(log, stop)` equals `fold(log[<=stop], stop)`;
  * the folded board is then stepped 50-300 more ticks under the per-tick invariants.

Invariants are checked after every play and every tick:

| check | rule |
| --- | --- |
| `exception_*` | no exception from play_card, activate_ability, step, fork or the fold |
| `hp_above_max`, `hp_negative`, `shield_range` | 0 <= hp <= max, 0 <= shield <= shield max |
| `alive_at_zero_hp` / `zero_hp_deploying` | no live unit at 0 hp (documented token rows exempt; a deploying one is reported separately) |
| `outside_arena`, `non_integer_position` | every unit at integer x in [0, 18000) and y in [0, 32000) |
| `ground_unit_in_water` / `ground_unit_clips_water` | no ground, non-jumping, non-jumping/dashing unit whose centre sits in a river cell for 2+ ticks. *in*: the points 250 units away on each side are water too. *clips*: the centre is just over a bank. The key says whether the unit was spawned there or walked in, and in which state. Since the F3 decision a unit that walked or was pushed in is reported only with `--strict-water` |
| `elixir_range`, `elixir_conservation` | 0 <= elixir <= 10, and `elixir + spent + wasted == start + regen`, where regen is recomputed from the timeline every tick (production stop honoured) |
| `play_cost_mismatch` | an accepted play spends exactly `play_cost * 10000` (capped by the bar) |
| `refused_play_changed_state`, `legal_play_refused`, `illegal_play_accepted` | a refused play changes nothing; a legal play is accepted; an illegal one is refused |
| `hand_permutation`, `hand_slot_stuck_empty` | the 4 slots plus the queue are a permutation of the deck indices; an empty slot refills within the cooldown |
| `crowns_mismatch`, `crowns_decreased`, `crowns_range`, `tower_revived`, `king_dead_match_running`, `winner_*` | crowns_lost equals the dead towers (3 once the king is dead), crowns never fall, a dead tower stays dead, a dead king ends the match, a winner never has fewer crowns |
| `dead_unit_on_board`, `dead_unit_acted` | no dead or removed unit is still listed after a step, and no new projectile has an owner that was already dead |
| `nondeterminism`, `fork_fidelity`, `fork_independence`, `fold_prefix_mismatch` | same case gives the same per-tick hash; a fork matches its source; forks never change the source; a truncated fold matches the truncated log's fold |

## Campaign

* 2000 cases (seeds 1-2000): 1716 battles and 284 folds, 2,636,357 ticks.
* 825 determinism re-runs and 535 forked battles.
* 3 processes, about 70 minutes.
* 505 cases were fully clean (295 battles, 210 folds).
* 30 failure signatures, which come from **10 distinct root causes** (below).

These never fired once:

* the elixir range and conservation checks;
* the hand checks;
* the HP and shield ranges and alive-at-zero-HP;
* the crown and tower bookkeeping (apart from the tiebreaker tick, F10);
* dead units acting;
* nondeterminism (825 re-runs) and fork independence: no fork ever changed its source;
* the fold prefix rule and refused plays changing state.

Reproducers live in `src/crsim/tests/data/fuzz_repros/`. Each one is an `expectedFailure` in
`src/crsim/tests/test_invariants_fuzz.py` (`KnownFailures`, `TiebreakerKingDeath`), named after
its root cause. When a fix lands, the test passes unexpectedly. Add its name to `FIXED` in
that file, so that it runs as an ordinary regression test, and mark its section here as fixed
(F4, F5 and F8 so far). `SmokeTest` runs 4 battles, 2 forked battles and 2 folds that are clean today, cut
short, in about 25 s. It also has a planted-violation test, which proves the checker reports
failures.

Replay any reproducer with
`python tools/fuzz_engine.py --repro src/crsim/tests/data/fuzz_repros/<file>`.

### F1. Spell projectile owned by a fallen king crashes `_impact` (crash)

* **Signatures:** `exception_fold|AttributeError@battle.py:1571:deal_area_damage` (19 fold
  cases) and `exception_step|...` (1 case: the king fell to troops, then a spell was played).
* **Reproducer:** `fallen_king_spell_projectile.json`. Fold `tower_destroyed` on team 1's
  king at tick 1, then team 1 plays Rocket at tick 2. The crash comes at tick 56, when the
  Rocket lands. Test: `test_fallen_king_spell_projectile_crashes_impact`.
* **Trace:**

  ```
  bridge.py:461 step -> battle.py:2079 step -> :2002 _tick_projectiles -> :2018 _impact
  -> :1571 deal_area_damage: AreaDamage.damage(attacker.target, ...)
  AttributeError: 'NoneType' object has no attribute 'target'
  ```
* **Suspected root cause:** `_tick_spawns` gives a spell projectile `owner = find_king(side)`.
  Once that king has been removed the owner is `None`, and `_impact` and `deal_area_damage`
  dereference it without a check. A plain battle stops at game over, so only paths that step
  past the end hit it:
  * the fold (`Bridge.step` uses `continue_after_end=True`);
  * the recordings' replay.

  This is the same crash as `test_harness.test_scripted_ladder_full_stream_divergence`'s
  `expectedFailure` (Arrows at tick 2345). The fuzzer shows it is general, not specific to
  that recording.
* **Owner:** engine, `battle.py` (`_impact` / `deal_area_damage`, spell projectile
  ownership).

### F2. `Bridge.fork` does not reproduce its source: rebuilt per-unit wiring (fixed)

* **Signatures:** `fork_fidelity|<row>` (37 cases).
  * Rows: BattleRam, Prince, DarkPrince, DarkPrinceHero, PrinceBuff (charge units).
  * Also PrincessTower, KingTower and `board` (towers, with a Ghost on the board).
* **Reproducers:**
  * `fork_drops_charge_wiring.json`: one BattleRam played at tick 0, forked at tick 90. The
    fork's ram is 60 units off at tick 91. Test: `test_fork_drops_charge_wiring`.
  * `fork_resets_tower_targeting.json`: a Ghost played at tick 12, forked at tick 127. At
    tick 265 the fork's Princess tower is attacking (state 2) while the original's stands
    (state 0). Test: `test_fork_resets_tower_targeting`.
* **Evidence:**
  * A full object-graph walk finds no mutable object shared between a fork and its source,
    and the original never diverged from a no-fork re-run. So forks are independent but not
    faithful.
  * A field-by-field diff right after the fork shows the BattleRam's
    `movement_queries.set_charge_strike` / `charge_progress` and `hit_queries.charge_progress`
    / `charged_damage` / `reset_charge` reverted from the closures
    `movement.apply_row_columns` / `_install_charge_queries` installed to the class defaults.
  * Every unit's `selection._dash_movement` and `selection_result` are also `None` in the fork.
* **Suspected root cause:** `Bridge.fork` calls `unit._setup_queries()` for every unit to
  rebind the bound methods. That builds a brand-new `SelectionChain` and new
  `UnitMovementQueries` / `UnitHitQueries`, which throws away every piece of runtime wiring
  installed after construction: the charge closures, the dash context, the dasher, the turn
  action, and the chain state a tower carries (the Ghost case; the exact field is not
  isolated). Counterfactual search (`bridge.counterfactual`) and anything else that forks
  therefore explores a slightly different game.
* **Owner:** bridge, `bridge.py` (`fork`); it may need a `Unit.rebind()` in `battle.py` that
  re-points the existing chain and queries instead of rebuilding them.
* **Fixed:** `Bridge.fork` is now one deep copy and rebuilds nothing. Closures (and nested
  functions' default arguments) are copied with their cells through the deep copy's memo
  (`bridge._deepcopy_closures`); the `id(entity)`-keyed maps (chain views, `battle.views`,
  the spatial index's slots) are re-keyed through the memo; module constants are shared, as
  two fresh battles share them. `test_fork_fidelity` checks both reproducers and every
  shipped card and hero form (both sides, each tower troop, two fork ticks): BoardHasher
  equal every tick, the whole object graph identical after the run, nothing mutable shared.
  Fork cost is unchanged or lower (4.4 / 17.7 / 28.5 ms before, 4.3 / 17.7 / 23.5 ms after,
  on boards of 7 / 23 / 31 units).

### F3. Ground units walk on the river after a crowd push (crforge-faithful; kept)

* **Signatures:**
  * `ground_unit_in_water|entered_in_state_1` (744 cases) and
    `ground_unit_clips_water|entered_in_state_1` (1522), mostly Skeleton, Goblin,
    SpearGoblin, SkeletonWarrior, Barbarian, Wallbreaker, FireSpirits and MiniZapMachine;
  * `...|entered_in_state_2` (1 case, a Ghost attacking from the river).
* **Reproducer:** `pushed_ground_unit_walks_on_water.json`. SkeletonArmy at (9000, 14500)
  on the bank, then an Archer behind it. At tick 22 a skeleton is pushed to (7678, 15266),
  in mid-river and far from either bridge, and walks there for 5+ ticks. Test:
  `test_pushed_ground_unit_walks_on_water` (still an `expectedFailure`, by decision).
* **Cause:** in crforge, `GridMove` tests water only for a deploying unit or a "stuck" push,
  and `Displacement` documents that "a unit pushed off a bridge walks on the water beside it,
  which is not checked" (`pathfinding/move/Displacement.java`, `GridMove.java`). The port
  faithfully lets crowd pushes and avoidance put a ground unit on a river cell.
* **Decision (2026-12-01, bounds-fix): no behaviour change.** The community record points the
  other way from "never in the water": the real game has let crowd pushes carry ground troops
  over the river.
  * The long-known Ice Golem + Clone exploit pushes troops across the river without a bridge
    by crowding them (Sportskeeda, "5 Best Glitches in Clash Royale").
  * The Korean NamuWiki bug list (Clash Royale / bugs and errors) describes ground units pushed
    by other units crossing to the other side of the river, mostly Skeleton Army, and calls it
    hard to call a bug.
  * Supercell's fixes target specific causes rather than the crowd push in general: the
    February 2017 update compressed Skeleton Army's spawn pattern by the river because the
    skeletons spawned on top of the river (Liquipedia Skeleton Army changelog), and the
    31 March 2025 update fixed "Troops being able to cross the river when knocked upwards by
    Mega Knight Evolution" (supercell.com release notes, April update).

  The checker therefore no longer reports `entered_in_state_*` water by default. `--strict-water`
  (or `CRSIM_FUZZ_STRICT_WATER=1`) restores it, and the F3 reproducer runs strict.

  So the crowd push onto water is kept, crforge-faithful. Revisit it only with recorded
  real-game footage of a crowded bank that shows the push stopping at the water. F4, the
  Tornado-driven case, is fixed separately (below).
* **Owner:** movement (`movement.py` Displacement / grid move). Benchmark: real game.

### F4. Tornado drags a ground unit onto the river (fixed)

* **Signature:** `ground_unit_clips_water|entered_in_state_1` (inside the counts above).
* **Reproducer:** `tornado_pulls_ground_unit_onto_water.json`. Wallbreakers at (12000, 14500),
  then an enemy Tornado at (16999, 14999). At tick 23 a Wallbreaker stood at
  (15985, 15080), on water. Test: `test_tornado_pulls_ground_unit_onto_water`, now an
  ordinary test. Main's drift had already moved this reproducer's play, so the fix is pinned
  by `test_river_and_bounds.TornadoKeepsGroundOffWaterTest`: a Tornado on the river at
  (9000, 16000) packed Barbarians against the bank, and one walked mid-river from
  (9672, 14999) to (9674, 15819) while the Tornado held it.
* **Cause:** the pull's own move refused water, but the victim's next displacement did not.
  In crforge, `BuffPush.push` sets `pushStuck` on a victim that is neither air nor hovering
  (`BuffPush.java:117`), and `Displacement` passes it to `GridMove`, which then keeps the
  whole step off the water: the walk and the crowd pushes as well as the pull.
* **Fix:** `Battle._zone_pull_tick` writes the stuck mark on every pulled ground victim.
  `movement.displacement` reads it even with no push counted, because the port applies the
  pull as a direct move rather than as a push in the accumulators.

### F5. Impact and spawner children are created on the river (fixed for impact, area and guard spawns)

* **Signatures:** `ground_unit_in_water|spawned_in_water` (220) and
  `ground_unit_clips_water|spawned_in_water` (280).
  * Rows: Skeleton (Graveyard), Goblin (GoblinBarrel), DeliveryRecruit (RoyalDelivery),
    ElixirGolem2/4 (death split), SantaPresent, SkeletonContainer, SpearGoblin, Barbarian.
* **Reproducer:** `impact_spawn_left_on_water.json`. Team 1 plays RoyalDelivery at
  (17328, 15352), a river cell. The DeliveryRecruit deployed there. Test:
  `test_impact_spawn_left_on_water`, now an ordinary test. The deploy mask had since moved
  the RoyalDelivery drop onto land. The fix is pinned by
  `test_river_and_bounds.ImpactAndAreaSpawnsLandOffWaterTest`.
* **Fixed, following crforge and the real game:**
  * `_queue_impact_children` relocates a ground child off water with `Relocation.relocate`
    (`CharacterSpawns.impactSpawn`, `:505-522`). This covers GoblinBarrel, RoyalDelivery,
    BarbLog's Barbarian and every other impact spawn.
  * `_spell_spawn_point` relocates the Graveyard's skeleton point
    (`CharacterSpawns.spawnPoint`, `:1440-1455`).
  * The Little Prince's ChampionGuard is called on land behind him (`spawnGuard`,
    `:874-884`), and a charge that ends on water is moved off it (the dash-stop relocation,
    `CharacterEntity.java:2248-2262`). This was found by the smoke seed 95 after main
    drifted: a guard at (16284, 16775).
* **Not changed: death and spawner rings.** crforge's `SpawnPlacement.position` asks
  `SpawnPassable` only when it places with no radius (in front of the source). A ring
  (ElixirGolem's split, SkeletonContainer's skeletons) is not tested for water in crforge
  either, and no real-game evidence was found for relocating ring children, so they stay
  crforge-faithful. The port's radius-0 spawner path also lacks crforge's in-front offset and
  its `SpawnPassable` turns. That is a placement-fidelity gap, separate from water, and is
  left to the spawn owner.

### F6. `play_card` accepts a spell aimed off the arena (fixed)

* **Fix:** `play_card` refuses a spell (deploy_mask `card_rules(card).spell`) whose raw
  point is outside [0, 18000) x [0, 32000), before anything is spent; a Mirror's repeat
  re-enters the same check, so the Mirror is not paid either. crforge clamps the point in
  (`PlacementSearch.find`); the real client cannot aim there and `inject` already refused it.
  `test_illegal_placement` was re-pinned (5 off-arena Fireball rows refused, 52 -> 57
  refusals) and `test_spend_cycle_sweep` drew its spell tiles in 1000-unit steps (mostly off
  the arena): now 500-unit cells, same RNG calls, every pin unchanged.

* **Signature:** `illegal_play_accepted|spell_outside_arena` (309 cases).
* **Reproducer:** `spell_outside_arena_accepted.json`. Earthquake at (18000, 31015) is
  accepted and costs 3. Test: `test_spell_outside_arena_accepted`.
* **Suspected root cause:** `play_card` only checks placement for troops. A spell, or a spell
  repeated by Mirror, is queued at any point. Some downstream effects of these off-arena
  spells are F8 (a Tornado at y = -300 pulls units off the arena). The real game cannot aim
  outside the arena.
* **Owner:** engine play API (`battle.py` `play_card`; the bridge's `inject` already refuses
  off-arena points).

### F7. A card outside the deck is played while a hand slot is empty (fixed)

* **Fix:** `can_play` refuses `_deck_index` -1. Nine test modules forced a card into hand with
  `hand.slots[n] = battle._deck_index(side, card)` and relied on this hole for cards outside
  the deck; they now use `tests/hand_support.force_card`, which appends the card to the deck.

* **Signature:** `illegal_play_accepted|card_not_in_deck` (16 cases, partly F9's).
* **Reproducer:** `empty_slot_plays_card_not_in_deck.json`. Team 1 plays Log and then
  Firecracker, so two slots are waiting to refill. A play of FireSpirits, which is not in the
  deck, is then accepted. Test: `test_empty_slot_plays_card_not_in_deck`.
* **Suspected root cause:** `_deck_index` answers -1 for a card that is not in the deck.
  `Hand.slot_of(-1)` then matches an `EMPTY` (-1) slot, so `can_play` is True and
  `MatchSide.play(-1)` plays and cycles `deck[-1]` while the engine spawns the foreign card.
* **Owner:** engine play API (`battle.py` `can_play` / `_deck_index`, `hand.py` sentinel).

### F8. Pushes, pulls and flight take units off the arena (fixed)

* **Signatures:** `outside_arena|<row>` (7 cases: ArcherQueen, Firecracker, Miner, GoldenKnight,
  Musketeer, InfernoDragon, Minion).
* **Reproducers:** the tests below are now ordinary tests.
  * `tornado_pull_leaves_arena.json`: ArcherQueen at (1, 1000), then a Tornado at (0, 1999).
    The queen ended at x = -1. Test: `test_tornado_pull_leaves_arena`.
  * `pushback_leaves_arena.json`: an enemy GoldenKnight at (290, 22874) under a Fireball
    from (3149, 22057). The pushback left it at x = -389. Test: `test_pushback_leaves_arena`.
  * `air_unit_leaves_arena.json`: an InfernoDragon at (656, 6445) ended attacking at
    x = -42. The mechanism is a projectile pushback too: `_push_unit` from (2959, 8921),
    1800, at tick 625. Test: `test_air_unit_leaves_arena`.
  * Firecracker and Miner: a Tornado aimed at y = -300 (F6) pulled them to y < 0.
* **Cause:** `_push_unit` and the Tornado pull move a body directly. They tested the target's
  cell with `div_or_zero`, which truncates toward zero, so any x or y in (-500, 0) read as
  cell 0 and was accepted. The pull's overshoot clamp also floor-divides, which gave y = -1.
  Walking and flying go through `grid_move`, which already stops at the edge cell.
* **Fix:** `Battle._inside_arena` clamps the displaced point to the arena per axis, as
  `GridMove`'s edge snap does, and the step along the edge is kept. This re-pinned
  `test_knockback_jump`: the right-wall push is now (17999, y + 103), was refused whole; the
  left-wall push now stops at x = 0, was x = -149. The card-blind `can_place_troop` tests the
  raw point. The card-aware rule keeps crforge's MapCheck, which accepts x >= -499 and then
  moves the drop onto the arena (`test_river_and_bounds`).

### F9. `_deck_index` conflates deck cards that share a body row (fixed)

* **Fix:** `_deck_index` matches a deck card's own name first (hand in slot order, then the
  deck) and a row alias only when no deck card carries the requested name.
  `test_stress_matrix` seed 6 (Minions + MinionHorde) was re-pinned.

* **Signature:** `play_cost_mismatch|<row>` (16 cases: Minion, Skeleton, GlobalLightning,
  Lightning).
* **Reproducer:** `deck_index_conflates_shared_row.json`. The deck holds Minions and
  MinionHorde; playing Minions at tick 0 spends 5 elixir, MinionHorde's cost, and cycles
  MinionHorde. Other pairs seen:
  * Skeletons + SkeletonArmy: Skeletons spends 3;
  * Lightning + GlobalLightning: 1 instead of 6, or 6 instead of 1;
  * GoblinGang + Goblins: plays Goblins while it is not in the hand.

  Test: `test_deck_index_conflates_cards_sharing_a_row`.
* **Suspected root cause:** `_deck_index` matches a deck card when its name *or its resolved
  row* is in `{card, resolve(card)}`. Two different cards that summon the same row are
  therefore one card. `can_play` checks the requested card's cost, but `play` charges and
  cycles the other card. That card's cost is capped by the bar, so a 5-cost card can be
  played on 3 elixir.
* **Owner:** engine play API (`battle.py` `_deck_index`). The exact name should be matched
  first, and the row only as a fallback for aliases.

### F10. A king killed by the tiebreaker drain ends the match one tick late

* **Signature:** `king_dead_match_running|game_over` (1 case, seed 1370, tick 6075).
* **Reproducer:** reduced by hand, because the shrinker needs 6000 ticks per trial:
  `Bridge(seed=5)`, `set_clock(6000)`, the side-1 king set to 1 hp, then `step(1)`. After the
  step the king is dead and removed, but `game_over` is False. The next step ends the match
  (winner 0, 3-0). Test:
  `TiebreakerKingDeath.test_a_king_the_tiebreaker_drains_ends_the_match_on_that_tick`.
* **Suspected root cause:** `Battle.step` runs `_cleanup`, then `_check_win`, whose
  `_tiebreaker_drain` takes the king to 0 *after* the fallen-king test, then `_cleanup`
  again, which kills it. No second `_check_win` follows. crforge's tiebreaker ends the match
  on the drain step that sees a tower below 1 (comment in `_check_win`). The effect is one
  extra simulated tick.
* **Owner:** engine win rule (`battle.py` `_check_win` / `_tiebreaker_drain`).

## Campaign of 2026-12-02 (READY_CHECKLIST S4, fuzz-fix-2)

200 cases (`--cases 200 --jobs 2 --fresh`): 264965 ticks, 8 signatures.
Each was shrunk (`--shrink`) and has a reproducer in `src/crsim/tests/data/fuzz_repros`, run as
an ordinary test in `test_invariants_fuzz.py` (`KnownFailures`, `SpawnedOnWater`, `ElixirLedger`).

| signature | hits | cause | outcome |
|---|---|---|---|
| `elixir_conservation\|step` | 31 | Elixir Golem kill payouts, collector pumps, ManaOnDeath and ability refunds added elixir outside `spent` and the regeneration | engine: every such payout goes through `MatchSide.gain`, counted in `side.earned`; the ledger is `elixir + spent + wasted == start + regen + earned` (`elixir_golem_kill_payout_unledgered.json`, seed 5's refund in `ElixirLedger`) |
| `ground_unit_clips_water\|spawned_in_water` | 24 | see F12 | checker (F12) |
| `ground_unit_in_water\|spawned_in_water` | 23 | see F12 | checker (F12) |
| `dead_unit_on_board\|goblinstein_doctor` | 1 | a hero effect kills in `AbilitySystem.after_units`, after `Battle.step`'s cleanups, so the body stayed listed dead for a step | engine: `step` runs `_cleanup` after `after_units` when a body died there (`hero_effect_kill_left_on_board.json`) |
| `dead_unit_on_board\|SuspiciousBush` | 1 | the same | the same (`hero_effect_kill_left_on_board_bush.json`) |
| `projectile_far_outside\|SuperEliteArcherArrow`, `...\|EliteArcherHero_arrow_projectile` | 1 + 1 | the archers' arrows are line bodies that fly their 11000 ProjectileRange from the bow (crforge `ProjectileEntity.aim`), past the edge like the Log | checker: a line body is bounded by range + 1000 from its start (`projectile_past_range`; `line_arrow_flies_past_edge.json`) |
| `legal_play_refused\|Mirror` | 1 | the classifier asked `can_place_troop` with the Mirror row's mask instead of the repeated card's (the env's `_placed_card` already resolves it) | checker (`mirror_classified_by_own_mask.json`) |

### F12. Ground units made on the river (crforge-faithful; kept)

* **Checker artifacts:** a fork's rogue checker and a fold's tail checker started their
  `first_seen` at their own tick, so a unit already on the water (pushed there, F3) read as made
  there (seed 53's DeliveryRecruit in the rogue fork; folds 8, 52, 78, 118, 132). The rogue
  checker now inherits the source's history, and a unit present when a checker starts has the
  origin `present_at_start`.
* **Spawns:** crforge's `SpawnPlacement.ring` places a ring child (death split, spawner, Witch)
  with a passable test that is always true, and the placement is settled by recorded battles;
  `CharacterSpawns.deathSpawnRow`'s single child with no passable point stands at x + 1 (a
  Skeleton Barrel's container killed over the river); `CardPlacement` clamps a formation only
  into its y interval (Goblinstein, MiniSparkys at the bank). The child then walks off.
  Relocating rings would also break the crforge pin
  `test_death_and_clone.test_a_container_blasts_for_52_then_makes_seven_deploying_skeletons`.
  Played troops and impact spawns are moved off the water (deploy mask, `Relocation.relocate`)
  and stay pinned by `test_river_and_bounds` and the strict water reproducers.
* **Invariant now:** by default the checker fails `ground_unit_stuck_in_water` when a ground
  unit has spent more than 200 ticks *walking* (MOVING) on the water in one stay, whatever its
  origin; standing or attacking there (a pushed Princess shooting from the bank, a SantaPresent
  dropped there) is F3's kept behaviour. `--strict-water` reports every water entry as before.
  Reproducers `ring_spawn_on_water_walks_off.json` (SuperWitch's skeleton) and
  `death_spawn_on_water_walks_off.json` (SkeletonBalloon's container) pin both modes.

## Not failures (by design of the checks)

* **Rolling projectiles** (the Log) roll their full range past the arena edge, as in the game,
  so they are exempt from the projectile bounds check.
* **Zero-HP token rows** (SantaPresent, SuperMiniPekkaPancakes, RageBottle) are documented
  tokens (`test_smoke_all_cards`), so they are exempt from alive-at-zero-HP.
* **Fold ability lines** that name no live body are a documented loud refusal
  (`Bridge.activate_ability` raises ValueError). The generator puts each ability line on its
  hero's play tick, ordered after the play.

## Re-running

The cases are built with Bridge's start lock off (`"start_cooldown": true` in a case turns it on). The campaign predates the 4.5 s lock (match-rules M7), and with the lock every tick-0 play in a reproducer would be refused. In that case the reproducer passes without reproducing anything. Smoke seed 98 was replaced by 101 when drift made it aim an Earthquake off the arena (F6, since fixed).

```
python tools/fuzz_engine.py --cases 2000 --jobs 3 --out runs/fuzz     # ~70 min
python tools/fuzz_engine.py --shrink runs/fuzz --jobs 3              # minutes per signature
python -m unittest test_invariants_fuzz        # from src/crsim/tests, ~30 s
```

`results.jsonl` is appended per case and resumable. Seeds already in it are skipped unless
`--fresh` is given.
