# Vision <-> crsim contract

One boundary, three hops:

```
vision/harness/events.py      PlayEvent/MatchEvent/RepairEvent/DesyncEvent -> JSONL (append-only)
vision/harness/sim_bridge.py  CrsimBridge.fold(events) / predict(tick)    (tile x1000 here)
src/crsim/bridge.py           replay_from_seed(events, stop_tick=) -> Bridge.snapshot()
vision/harness/sim_bridge.py  PredictedUnit -> to_project_units -> project.PredictedUnit
```

Sources: the development notes §1.1 (schema), `docs/BRIDGE_API.md`
§2/§6.2 (fold), the development notes §5.5/§7.2/§17.3 (log). Tests:
`vision/tests/test_sim_contract.py` (vision side, folds through the real engine, never
the stub) and `src/crsim/tests/test_vision_contract.py` (sim side). Test names below
are `V::Class.test` (vision file) or `S::Class.test` (sim file). A test marked **xfail**
is written to the docs and decorated `@unittest.expectedFailure`; when the owner fixes
the disagreement it becomes an unexpected success and the decorator must go.

## Input lines (vision -> fold)

| field | type | units / values | owner | pinned by |
|---|---|---|---|---|
| `t` | str | `play`, `spell`, `match`, `ability`, `hand_change`, `tower_hp`, `body`, `repair`, `desync` (`snapshot` is vision-only, never folded; CrsimBridge drops it) | vision (§17.3) | `V::SchemaRoundTripTest.test_every_vision_event_type_validates_and_round_trips`, `S::RefusedLinesTest.test_unknown_line_types_are_refused_by_name`, `V::RepairDesyncTest.test_a_snapshot_is_never_an_input_line` |
| `kind` | str | `play`, `spell`, `tower_destroyed`, `match_end`, `overtime`, `ability`, `hand_change`, `tower_hp`, `body`; `repair`/`desync` only as `t` | §1.1 / bridge | `S::AcceptedLinesTest.test_each_accepted_spelling_folds_alone`, `S::RefusedLinesTest.test_unknown_kinds_are_refused_by_name` |
| `tick` | int >= 0 | crsim ticks, 50 ms (20/s); a play's tick is the **play** tick, not first sight | both | `V::TroopPlayTest.test_an_ally_troop_lands_on_its_tile_at_its_tick`, `S::RefusedLinesTest.test_shared_payload_refusals`, `V::DeployOffsetTest.*` |
| `order` | int, optional | same-tick tiebreak | bridge | `S::RefusedLinesTest.test_shared_payload_refusals` (`order float`) |
| `team` | int | 0 (camera owner, y = 0 back row, "ally") / 1 ("enemy") | both | `V::TroopPlayTest.test_both_teams_in_one_log`, `V::TroopPlayTest.test_the_engine_refuses_the_team_the_log_refuses` |
| `card` / `card_id` | str / int | vision writes `card_key` (`hog-rider`); bridge resolves row, display name, key or shipped id; unknown -> `KeyError` naming it | vision writes, bridge resolves | `V::TroopPlayTest.test_an_unknown_card_refuses_the_whole_fold_naming_it`, `V::BoundaryUnitsTest.test_the_vision_deck_keys_fold_as_plays`, D2/D5 (resolved), xfail D9-remainder |
| `tile` | 2-list of float | **vision: 18 x 32 tiles** (0..18, 0..32); **fold: game units** (0..18000, 0..32000, upper bound exclusive); CrsimBridge multiplies by 1000 and the engine truncates to int | sim_bridge converts | `V::TroopPlayTest.test_a_fractional_tile_truncates_to_engine_units`, `S::RefusedLinesTest.test_the_arena_bounds_are_game_units_and_exclusive`, xfail D8 |
| `conf` (`confidence`) | float | [0, 1]; vision validates, the fold refuses the same lines (D10) | vision + bridge | `V::TroopPlayTest.test_an_invalid_play_is_refused_by_the_log_before_the_fold`, `S::SourceConfidenceTest` (D10 resolved) |
| `source` | str | `vision` / `human` / `inferred`; vision validates, the fold refuses the same lines (D10) | vision + bridge | same as `conf` |
| `deploy_ticks` | int, optional | bridge-only play field (elapsed deploy); not in the vision schema | bridge | BRIDGE_API §6.2 (not set by vision) |
| `evolved` | bool, optional | absent = `false`. `true`: the play is the card's evolution (vision: the spawn gate sets it when a play's track votes are mostly a `*-evolution` sprite class, `spawn.evolved_votes`; bridge `note_played_card`: the deck slot's evolution count reached its cost; `replay_from_seed(slot_flags=...)`: the fold counts each evolution-slot card's plays as `MatchSide` does, the HUD's cycle counter, and marks the play at its cost itself, refusing a line whose own `evolved` disagrees). `card`/`card_id` stay the **base** card's; the fold injects the evolved row (`Knight_EV1`) as `unit.row` with `unit.card` the base card, so the vision class is unchanged. A multi-body card folds its whole evolved play body for body as `Battle.play_card` makes it (Royal Recruits/Hogs, Barbarians, Bats, Skeletons, Elite Barbarians, Wall Breakers, Minion Horde as `*_EV1` rows; Skeleton Army's 15 soldiers + general). A card whose evolution summons no body (evolved spells) or that has no live evolution folds as a plain play. Written on the wire only when true. Not `true`/`false` -> `ValueError` | vision writes, bridge folds | `test_evolution.BridgeEvolvedPlayTest`, `test_bridge_contract.EvolvedFormationTest`, `test_bridge_contract.EvolutionCountFoldTest`, `V::EvolvedPlayTest` |
| `side` | str | `left` / `right` / `king`; required for `tower_destroyed` | §1.1 | `V::MatchLineTest.test_the_engine_refuses_a_tower_destroyed_without_a_side`, `::test_the_log_refuses_a_tower_destroyed_without_a_side` |
| ability `card`, `unit_id` / `slot` | str, int >= 0 | `card` declares the hero form for every play of it; `slot` is the 0-based live body | §1.1 / bridge | `V::AbilityTest.test_an_ability_line_folds_through_the_real_engine`, `::test_an_ability_for_a_card_without_a_hero_form_is_refused`, `::test_the_vision_schema_carries_an_ability_line` |
| hand_change `cards` | 4 cards | must be in that team's deck; queue = rest of the deck in deck order | §1.1 / bridge | `V::HandChangeTest.test_a_hand_change_sets_the_slots_and_the_queue`, `::test_a_card_outside_the_deck_is_refused`, `::test_a_hand_is_four_cards`, `::test_the_vision_schema_carries_a_hand_change_line`, `::test_every_vision_deck_key_names_its_deck_slot` (D5 resolved) |
| tower_hp `side`, `fraction` | str, float | `left`/`right`/`king`; screen HP over the tower's maximum, in (0, 1] (a fallen tower is a `tower_destroyed` line, never 0). Written by `crsim.rl.live.LiveObserver` when its `TowerHpReconciler` accepts a correction, at the frame tick; `events.TowerHpEvent` on the vision side | live reconciler writes, bridge applies | `S::TowerHpLineTest.*`, `S::VisionValidatorAgreementTest.test_bridge_and_vision_validator_accept_the_same_lines`, `V::TowerHpTest.test_the_vision_schema_carries_a_tower_hp_line` |
| body `card`, `tile`, `at`, `hp` | str, pair, pair or absent, float or absent | the fold's correction of one EXISTING body (`harness.reconcile.BodyReconciler`): `card` its engine row (`Knight`, `Skeleton`; a spell is refused), `tile` where the camera sees it, `at` where the fold had it (the live body of that row nearest `at` within 1.5 tiles is the one corrected), `hp` an HP fraction in (0, 1]. Written at the frame tick | vision reconciler writes, bridge applies | `S::test_body_line.CorrectBodyTest.*`, `V::test_reconcile.BodyLineFoldTest.*` |
| repair `edit`, `from`, `to`, `why`, `accepted` | str, str, str, str, bool | only `edit: "re-label"` folds (and is the only edit `validate` accepts, `events.REPAIR_EDITS`); relabels the latest play of `from` at or before the repair tick; `accepted: false` is a no-op | vision writes, bridge applies | `V::RepairDesyncTest.*` |
| desync `predicted`, `observed`, `unmatched` | int >= 0 | annotation, no board effect | vision | `V::RepairDesyncTest.test_a_desync_has_no_board_effect` |
| extra keys (`reason`, `why`, ...) | any | ignored by both sides (§17.3 writes `reason`) | both | `S::AcceptedLinesTest.test_extra_wire_fields_are_ignored` |

Log rules (vision, `events.append`): a §5.5 duplicate signature returns `False`
(`V::MultiUnitTest.test_one_multi_unit_deploy_is_one_log_line`,
`V::SpellPlayTest.test_a_duplicate_spell_line_is_refused_by_the_log`); an earlier
non-annotation tick raises `RewriteRefused` unless `allow_backfill=True`, and the fold's
sort makes a backfilled log fold like the sorted one
(`V::BackfillDeterminismTest.test_a_backfilled_play_needs_the_flag_and_folds_like_the_sorted_log`).

## Outcomes (fold -> board)

| event | documented outcome | pinned by |
|---|---|---|
| troop play, team 0 / 1 | one body at `tile x 1000` at the event tick, `DEPLOYING` (state 4) for 20 ticks, then moving | `V::TroopPlayTest.*`, `V::DeployOffsetTest.test_the_fold_deploys_for_20_ticks_after_the_play_tick` |
| evolved troop play (`evolved: true`) | one evolved body (`row` = `*_EV1`, `card` = base, `evolved` true) with its evolution's hooks live (e.g. Evo Knight's damage reduction); a multi-body card's whole evolved formation; the snapshot unit carries `"evolved": true` (absent for a plain body) | `test_evolution.BridgeEvolvedPlayTest.test_the_fold_injects_the_evolved_row_and_refuses_a_non_bool`, `test_bridge_contract.EvolvedFormationTest`, `V::EvolvedPlayTest` |
| any play | no elixir spent, hand not cycled (inject bypasses deck and elixir) | `V::TroopPlayTest.test_a_play_neither_spends_elixir_nor_cycles_the_hand` |
| spell play | no body; damage only where it lands | `V::SpellPlayTest.test_a_spell_creates_no_body_and_damages_only_its_target` |
| multi-unit play | the card's formation (`Bridge.inject_play`: `Battle.play_card`'s bodies, no deck/elixir/deploy rule), all on the right team (D3 resolved) | `V::MultiUnitTest.*` |
| ability | the hero body enters `CASTING` (state 10); a duplicate line is a no-op | `V::AbilityTest.*` |
| hand_change | four slots in the given order, queue is the rest of the deck | `V::HandChangeTest.*` |
| tower_hp | `Bridge.set_tower_hp(team, side, fraction)` at its tick, after the lines before it in `(tick, order, line)` order (so the later of two same-tick lines wins); a fallen tower stays down. Because it is a log line, a checkpoint restore or a full re-fold replays it (`CrsimBridge.record` applies a line decided at the cursor's tick in place, and the caller passes it back after the vision log on every `fold`) | `S::TowerHpLineTest.*`, `V::TowerHpTest.test_a_checkpoint_restore_keeps_the_write`, `test_rl.LiveObserverTest.test_an_accepted_correction_is_a_tower_hp_line_a_restore_keeps` |
| body | `Bridge.correct_body` at its tick: the body nearest `at` is moved to `tile` (position, lane, route; target and timers kept; a building never moves; a ground body never onto water: no-op), `hp` written; with no `at` or no body near it, one deployed body of the row is placed (`inject`, deduped within one tile). A log line, so a restore or re-fold replays it | `S::test_body_line.CorrectBodyTest.*`, `V::test_reconcile.BodyLineFoldTest.test_incremental_fold_equals_a_full_fold_with_a_backfill` |
| overtime | the timeline's overtime section from its tick; the elixir rate keeps the match clock's (`phase` stays 1 before 120 s, 2x in overtime's first minute); duplicates are no-ops | `V::MatchLineTest.test_overtime_moves_the_section_but_not_the_rate` |
| tower_destroyed | tower row is `null`, opponent gains a crown | `V::MatchLineTest.test_tower_destroyed_runs_the_death_path` |
| match_end | clock only; the engine's win rule decides `game_over`/`winner` | `V::MatchLineTest.test_match_end_is_clock_only` |
| repair / desync | relabel / nothing | `V::RepairDesyncTest.*` |
| any bad line | `ValueError` (or `KeyError` for an unknown card) for the **whole** fold; caller's log untouched. `CrsimBridge(bad_lines="skip")` instead leaves the line out and lists it in `skipped` (G1) | `S::RefusedLinesTest.*`, `V::TroopPlayTest.test_skip_mode_folds_the_good_lines_and_reports_the_bad` |
| determinism | two folds (fresh adapter, same adapter, reversed log) are SHA-256 identical | `V::BackfillDeterminismTest.test_two_folds_are_bit_identical`, `S::AcceptedLinesTest.test_folding_the_full_log_twice_is_bit_identical` |

The sim side of these rows, as a log the fold reads (tiles already x1000, as
`CrsimBridge` writes them; vision writes 18 x 32 tiles, D8):

```python
from crsim.bridge import replay_from_seed

lines = [
    {"t": "play", "tick": 20, "team": 0, "card": "knight", "tile": [9000.4, 8000.0],
     "conf": 0.9, "source": "vision", "evolved": True},
    {"t": "play", "tick": 20, "team": 1, "card": "skeleton-army", "tile": [9000, 24000]},
    {"t": "tower_hp", "kind": "tower_hp", "tick": 60, "team": 1, "side": "left", "fraction": 0.75},
    {"t": "match", "kind": "tower_destroyed", "tick": 80, "team": 0, "side": "right"},
    {"t": "desync", "tick": 90, "predicted": 16, "observed": 15, "unmatched": 1},
]
snap = replay_from_seed(lines, stop_tick=100).snapshot()
assert snap["tick"] == 100 and snap["crowns"] == {0: 0, 1: 1}
assert snap["towers"]["1:left"]["fraction"] == 0.75 and snap["towers"]["0:right"] is None
evolved = [u for u in snap["units"] if u["team"] == 0]
assert [(u["card"], u["card_id"]) for u in evolved] == [("Knight", 26000000)]   # base card on the wire
assert len([u for u in snap["units"] if u["team"] == 1]) == 15                 # D3: the formation
try:
    replay_from_seed([dict(lines[0], evolved="yes")])
except ValueError as error:
    assert "evolved" in str(error)
```

## Output (fold -> vision)

| field | type | units | owner | pinned by |
|---|---|---|---|---|
| `Snapshot` top-level keys | dict | exactly `bridge.SNAPSHOT_KEYS` | bridge | `V::SchemaRoundTripTest.test_the_whole_typed_log_folds_through_the_real_engine` |
| `units[*].x/y`, `position` | int | game units (1000 per vision tile) | bridge | `V::PredictionRoundTripTest.test_tile_units_on_the_board_match_the_vision_tile` |
| `units[*].state` | int | `state.py` values (4 deploying, 10 casting); `PredictedUnit.state` is `str(int)` | bridge | `V::DeployOffsetTest.*`, `V::AbilityTest.*` |
| `towers` | `{"team:side": row or null}` | `fraction` in [0, 1] | bridge | `V::PredictionRoundTripTest.test_the_engine_snapshot_is_a_valid_vision_snapshot` |
| Snapshot as a vision `Snapshot` | JSON | survives `json.dumps` -> `events.from_wire` -> `validate == []` | both | same |
| `PredictedUnit.tile` | (float, float) | `x / 1000, y / 1000` | sim_bridge | `V::PredictionRoundTripTest.test_predictions_become_projection_units_in_tiles_with_team_words` |
| `project.PredictedUnit` | dataclass | tiles; team `0 -> "ally"`, `1 -> "enemy"`; `unit_id` preserved | sim_bridge | same |

## Disagreements found (60a2e50)

Each is an xfail test today. "Change" names the side that should move.

Status re-checked 2026-12-01 at 6143edf (`tests/test_sim_contract.py`: OK, expected
failures=11; `test_vision_contract.py`: OK, expected failures=2): **D1 is resolved for
vision**; D2-D11 and "all" still fail as described and keep their xfail.

**Vision-side pass 2026-12-01 (vision-contract, 09b11a5..fea8b43):** D1's test now
builds the log gate and passes; D4/D4b, D6, D7, D11 are fixed in `events.py` and D9
in `spawn.py`, each with its xfail removed. `tests/test_sim_contract.py`: OK,
expected failures=5 (D2, D3, D5, D8, and the D9 engine remainder);
`test_vision_contract.py`: OK, expected failures=2 (D10 and "all", whose only
remaining mismatches are D10's `source camera` / `conf 7`). Open engine-side: D2,
D3, D5, D9 remainder, D10; docs-first: D8.

**Engine-side pass 2026-12-01 (bridge-contract, the development notes applied):**
D2, D3, D5 and D10 are resolved and their five xfails removed; D9's engine remainder is
narrowed to `vines` and `rocket-silo` (no stats row; content, not an alias).
`tests/test_sim_contract.py`: expected failures=2 (D8, D9 remainder);
`test_vision_contract.py`: OK, no expected failures. Open: D8 (docs-first), D9 remainder.

| id | disagreement | change | test |
|---|---|---|---|
| D1 | **Resolved for vision (a837b5e, ded9a6b); test rewritten 09b11a5, no longer xfail.** The log gate is `SpawnGate(deploy_ticks=spawn.deploy_ticks)` and emits the play tick `first_seen - deploy_ticks(card)`; `live_spawn.new_gate` and `SpawnPipeline` (default `tick_convention="play"`) both build it, and the pipeline refuses a gate that disagrees with its declared convention. A bare `SpawnGate()` still emits the first sighting (that is `tick_convention="first_seen"`); the test now builds the log gate. Original finding: VISION_PLAN §7.2: logged tick = `first_seen - deploy_ticks(card)` (20). `spawn.py` emits `first_seen_tick` and defers the offset to "the caller", but neither `pipeline._write` nor `CrsimBridge._prepare` applies it, so every folded troop is still deploying when the camera first sees it walking (20 ticks late). | vision | `V::DeployOffsetTest.test_the_logged_tick_is_first_seen_minus_deploy_ticks` |
| D2 | **Resolved (bridge-contract hooks).** `card_aliases.play_row` maps every card spelling of The Log (`the-log`, `The Log`, `thelog`) to `LogProjectileRolling`; explicit `Log` / id 28000011 keep the SPELLS row. Original finding: The vision key `the-log` resolves to the `Log` spell row; the display name `The Log` resolves to `LogProjectileRolling`. Same tile, different tower damage (2929 vs 2994 HP left). | sim (alias table) | `V::SpellPlayTest.test_the_vision_log_key_is_the_same_card_as_the_display_name` |
| D3 | **Resolved (bridge-contract hooks).** The fold (`replay_from_seed`, `CrsimBridge._apply`) calls `Bridge.inject_play`, which places `Battle.play_card`'s formation (`fold_formation`, pinned body-for-body by `test_bridge_contract.FormationTest`); `inject` stays one body. Original finding: VISION_PLAN §5.5 / `events.MULTI_UNIT_CARDS`: one multi-unit line is one card play with several bodies. BRIDGE_API §2.1/§6.2: a play folds through `inject`, exactly one body. `skeleton-army` folds to a single Skeleton. | sim (fold should spawn the formation) | `V::MultiUnitTest.test_a_multi_unit_play_folds_to_the_cards_formation` |
| D4 / D4b | **Resolved (d9258e6).** `events.AbilityEvent` / `events.HandChangeEvent` parse (`t` or bare `kind`), validate, round-trip, append and fold through `CrsimBridge`; the hero-form and deck checks stay on the bridge side (events.py does not import crsim). Original finding: §1.1 (schema growth 2026-11-30) added `AbilityEvent` and `HandChangeEvent`, and the bridge folds both, but `events.py` has neither type: `from_wire` and `validate` refuse them, so vision cannot log them. | vision | `V::AbilityTest.test_the_vision_schema_carries_an_ability_line`, `V::HandChangeTest.test_the_vision_schema_carries_a_hand_change_line` |
| D5 | **Resolved (bridge-contract hooks).** `set_hand` / `note_played_card` match slots with `card_aliases.same_card` (same shipped card, else same row); two different shipped cards never share a slot. Original finding: BRIDGE_API says display names are accepted, but against the engine's own default deck a `hand_change` naming `fireball`, `Fireball` or `the-log` is refused (they resolve to `Fireball`/`Log`, not the deck rows `FireballSpell`/`LogProjectileRolling`). | sim (aliases) | `V::HandChangeTest.test_every_vision_deck_key_names_its_deck_slot` |
| D6 | **Resolved (1cd7aed):** `validate` requires `side` for `tower_destroyed` (overtime/match_end keep the optional side). Original finding: §1.1 requires `side` on a MatchEvent and the bridge refuses a `tower_destroyed` without one; `events.validate` accepts `side=None`, so `append` writes a line that kills the fold. | vision | `V::MatchLineTest.test_the_log_refuses_a_tower_destroyed_without_a_side` |
| D7 | **Resolved (f83143e):** `events.REPAIR_EDITS = ("re-label",)`; `validate` refuses any other edit. Original finding: BRIDGE_API §6.2 folds only `edit: "re-label"`; `RepairEvent` documents `insert`/`drop` and `validate` accepts any edit, so a logged `drop` kills the fold. | vision (or the bridge grows the edits, docs first) | `V::RepairDesyncTest.test_the_log_refuses_a_repair_edit_the_fold_cannot_apply` |
| D8 | Tile unit: §1.1 says "engine coords", `events.py`/VISION_PLAN write 18 x 32 tiles, BRIDGE_API says game units. `replay_from_seed` silently folds a raw vision line at (4, 8) game units (the corner); only CrsimBridge's x1000 is correct. | docs first (§1.1 must name the unit), then whichever side owns the conversion; recommend the bridge accept `tile_units` or §1.1 state game units | `V::BoundaryUnitsTest.test_a_raw_vision_line_folds_where_the_adapter_folds` |
| D9 | **Resolved for vision (3efd71a, d0aa8ca); engine remainder open.** The log gate (built with `deploy_ticks`) votes on `spawn.card_for_class(class)`: variant suffix stripped, body -> card (`CLASS_TO_CARD`), never-a-play classes (`NOT_A_CARD`) cast no vote, and `spawn.engine_folds` holds back a card the engine cannot inject (`gate.refused`). A bare `SpawnGate()` keeps classes (autogold's D vote). Remainder, sim side: **narrowed (bridge-contract hooks) to `vines` and `rocket-silo`** (no stats row; needs content). `ronin`, `baby-goblin`, `minion-giant`, `goblin-brawler` now place their shipped CARDS rows (`card_aliases.BOARD_ROWS`) and `royal-recruits` places `Recruit` (was `SkeletonWarriors_SpookyChess`); also `lightning`/`clone` now place the real cards, not `GlobalLightning`/`GlobalClone`. Was: 8 classes / 7 cards did not inject; pinned xfail `V::BoundaryUnitsTest.test_every_mapped_detector_card_folds_as_a_play`, vision proof `V::BoundaryUnitsTest.test_the_gate_logs_cards_not_detector_classes`. Original finding: §1.1 says the play field is a card; the gate logs `card_key(detector class)`, and 97 of the 201 card-like detector classes are bodies/sprites (`skeleton`, `minion`, `goblin`, `bat`, `royal-hog`, `elixir-golem-big`, ...) or `-evolution`/`-hero` variants. Each raises `KeyError` and loses the whole fold. | vision (class -> card map before logging) | `V::BoundaryUnitsTest.test_every_detector_card_class_folds_as_a_play` |
| D10 | **Resolved (bridge-contract hooks).** `_play_target` calls `fold_checks.check_play_provenance`: `source` in vision/human/inferred, `conf` (wins over `confidence`) a non-bool number in [0, 1]; same rules as `events.validate`. Original finding: §1.1 enumerates `source` and `confidence` is a probability; BRIDGE_API says every payload is validated, but the fold never reads them (`source="camera"`, `conf=7` fold silently). | sim | `S::SourceConfidenceTest.test_a_play_outside_the_section_1_1_source_and_confidence_is_refused` |
| D11 | **Resolved (370307c):** `validate` types a `t`-less line by its `kind` exactly as `from_wire` does and accepts the `card_id` reference; `CrsimBridge` hands a decimal `PlayEvent.card` back to the engine as an integer `card_id`, so an appended bare play folds. Original finding: §1.1 writes a PlayEvent with no `t`/`kind` (and `card_id`/`confidence`) and a MatchEvent with `kind` but no `t`; `from_wire` and the bridge accept both, `validate` refuses both (its no-`t` match branch only fires when `tick` is missing; it ignores the `card_id` alias). | vision | `V::SchemaRoundTripTest.test_bare_section_1_1_lines_validate` |
| all | Acceptance must be symmetric: one corpus, vision `validate` vs bridge fold; mismatches on 60a2e50 were D4, D6, D7, D10, D11; after fea8b43 only D10 (`source camera`, `conf 7`); **none after the bridge-contract hooks (xfail removed)**. | per row (sim: D10, resolved) | `S::VisionValidatorAgreementTest.test_bridge_and_vision_validator_accept_the_same_lines` |

## Live-path pass 2026-12-01 (vision-live2, merged a938d46; vision-identity)

Pinned by `vision/tests/test_contract_doc.py`; the behaviour itself by
`vision/tests/test_live_hardening.py`, `test_parent_identity.py`,
`test_cycle_multi_unit.py`.

- **Live loops fold with `bad_lines="skip"` (b336ccc, on fea8b43).** Both live loops get
  their engine from `sim_bridge.open_bridge`, whose default is `LIVE_BAD_LINES`
  (`bad_lines="skip"`): `SpawnPipeline`'s bridge and `live_spawn`'s capability bridge
  leave a refused line out of the fold and list it in `bridge.skipped`; the pipeline
  counts them in `n_fold_skipped`. A bare `CrsimBridge()` and
  `open_bridge(..., bad_lines="raise")` keep the strict whole-log refusal (G1).
- **D9 log-gate settings are explicit (2a7a052).** `SpawnGate` implies none of them;
  every gate whose lines are logged passes `deploy_ticks=deploy_ticks,
  card_map=card_for_class, foldable=engine_folds` (`live_spawn.new_gate` and
  `SpawnPipeline`'s default gate factory). A bare `SpawnGate()` keeps detector classes
  and the first-sighting tick (autogold's D vote).
- **The multi-unit list grew to the real game's (4d369c3).** `events.MULTI_UNIT_CARDS`
  is the one list (now 21 cards: every troop with a real-game count above 1 in
  `src/crsim/data/real_game/real_game_stats.json`, plus Goblin Gang and Rascals; added
  royal-hogs, wall-breakers, elite-barbarians, archers, zappies, skeleton-dragons,
  super-archers among others; goblinstein, monster + doctor landing apart, added
  2026-12-01). `spawn.MULTI_UNIT_CARDS` re-exports it and, since
  16c2c60, `cycle.py` imports it too (its own copy wrongly held lava-hound and
  elixir-golem). D3 (the fold spawns one body per multi-unit line) is unchanged.
- **Parent cards from bodies (6c913bc).** The detector names bodies, so the log gate
  (any `SpawnGate` with a `card_map`; `parents=` overrides) gathers one deploy's
  bodies and `identify.resolve_parent` names the card by body count, deck
  (`SpawnGate(deck=...)`), ledger/elixir and the owner's half: 6 minions ->
  `minion-horde`, 15 skeletons -> `skeleton-army`, goblins + spear goblins ->
  `goblin-gang`, 3 musketeers -> `three-musketeers`. Bodies explained by
  `offer(predicted=...)` (a predicted body of the same kind, or a predicted Goblin
  Barrel / Graveyard landing) are counted in `gate.explained`, and bodies outside the
  owner's half in `gate.unresolved`; neither is logged. Open, pipeline side: the live
  loops do not pass `predicted=` to `gate.offer` yet (they pass only `n_predicted`).

## End-to-end pass 2026-12-01 (vision-e2e, the development notes)

- D2/D3/D5 were found again from the policy side (a CREnv game folded from its own
  plays lost two Skeletons and hit towers with the wrong Log) and fixed concurrently
  by the bridge-contract hooks (`Bridge.inject_play`, `card_aliases`, 94ec3ec); the
  vision-e2e variant was dropped at the merge. `src/crsim/tests/test_bridge_inject_formation.py`
  pins `inject_play` against `Battle.play_card` tick by tick on the 2.8 Hog Cycle
  (skeletons both teams, Knight, The Log, Fireball, `set_hand` keys).
- `tests/test_sim_contract.py`: OK, expected failures=2 (D8, D9 engine remainder).
  `V::AbilityTest` folds the Dark Prince: the Mega Minion hero ability is now gated on
  a marked target (ability system 03cc7a3) and never casts on the test's empty board.
- The policy's observation is built from the fold by `harness/policy_obs.py`
  (`CrsimBridge.battle_at`), bit-identical to `CREnv.observe` on the same plays
  (`tests/test_policy_obs.py`).

## Gaps (documented behaviour, but risky; pinned, not xfail)

- **G1 one bad line loses the whole fold.** Any refusal (unknown card, bad side, bad
  repair) raises for the whole log; the live loop must validate against the bridge's
  rules before `append`, not after.
  **Mitigated (fea8b43):** `CrsimBridge(bad_lines="skip")` checks each line on its own
  (the fold's checks plus the mid-replay refusals: unknown card, tile off the arena,
  off-deck hand, re-label with no play), folds the rest and lists the refused lines in
  `bridge.skipped` (`V::TroopPlayTest.test_skip_mode_folds_the_good_lines_and_reports_the_bad`).
  The `CrsimBridge` default stays `"raise"`; the live loops opted in (b336ccc), see
  "Live-path pass" below.
- **G2 no deck/levels through the adapter.** `CrsimBridge` passes only `seed`, so the
  fold always uses the engine's default deck and levels; a `hand_change` naming the real
  match deck is refused unless it happens to be that deck.
- **G3 `predict(tick)` is a full re-fold** (`stop_tick=tick`), not §12.2's fork + step.
  **Resolved (7f0359f):** `CrsimBridge(incremental=True)`, the default, keeps one live
  engine and steps it, forking checkpoints for backfills; `incremental=False` keeps the
  full re-fold, and `bench_pipeline.py --section bridge_equiv` checks the two agree.
  `sim_bridge`'s module/class docstrings and `--check` say so since 374d0eb.
- **G4 a repair earlier than its play** is accepted by the log (annotations may point
  backwards) and refused by the fold (`V::RepairDesyncTest.test_a_repair_earlier_than_its_play_refuses_the_fold`).
  Vision should write the repair at its play's tick, as §17.3's sample does.
- **G5 Snapshot lines in the log** must be filtered before folding: `CrsimBridge` raises
  `BridgeError`, `replay_from_seed` raises `ValueError`.
  **Resolved for the adapter (b64acbb):** `CrsimBridge` and `StubBridge` drop snapshot
  lines, so `events.read(path)` folds as is; `replay_from_seed` still refuses them
  (`V::RepairDesyncTest.test_a_snapshot_is_never_an_input_line`).
- **G6 folded plays never cycle hands or spend elixir** (inject bypasses the deck), so the
  snapshot's `hands`/`elixir` do not reflect the log. This is the §2.5 failure mode
  ("opponent-cycle channel silently empty in deployment"); `note_played_card` exists but
  the fold does not call it.
- **G7 the snapshot hides the hero form**: `row == card` (`MegaMinion`, not
  `MegaMinionHero`); only `state == 10` shows an ability.
- **G8 extra keys are silently ignored on both sides**, so a misspelt optional field
  (`deploy_tick` for `deploy_ticks`) is lost without an error.
- **G9 naming differs across the boundary**: snapshots carry row names (`Skeleton`,
  `IceSpirits`), the log carries keys (`skeletons`, `ice-spirit`).
- **G10 "tile" means two sizes**: BRIDGE_API's tile (re-inject dedupe radius) is a
  500-unit routing cell, half a vision tile.
