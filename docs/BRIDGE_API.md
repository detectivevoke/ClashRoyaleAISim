# Bridge API

What `src/crsim/bridge.py` provides to the vision stack, per
the development notes §1.1, §2, §6.2 and §6.3. Every
signature, precondition and failure mode below is pinned by a test:
`src/crsim/tests/test_bridge.py` (one §2 method per test class),
`src/crsim/tests/test_bridge_schema.py` (the shared schema, duplicate and
out-of-order behaviour), `src/crsim/tests/test_bridge_hand_parity.py` (the hand
API against the checked-in recordings), with fold-payload refusals in
`src/crsim/tests/test_log_event_coverage.py` and card-name resolution in
`src/crsim/tests/test_card_names.py`. Citations name the test method; the file
is given when it is not one of the two `test_bridge*` files.

The contract this serves is §1.1 of the requirements: the bridge appends
`PlayEvent`s and state is *derived* by folding the log. Nothing here accumulates
state across calls.

```text
Bridge(decks=None, levels=None, king_levels=(11, 11), seed=0x12345678,
       heroes=None, card_levels=None, player_words=None,
       tower_troops=None, tower_levels=None, start_cooldown=True,
       slot_flags=None)
```

```python
from crsim.bridge import Bridge
from crsim.evolution import EVOLUTION_SLOT

deck = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
        "FireballSpell", "LogProjectileRolling")
bridge = Bridge(decks=(deck, deck), levels=(11, 13), king_levels=(11, 13), seed=5,
                card_levels=({"Hog Rider": 14}, {}),
                tower_troops=("royal-chef", "Dagger Duchess"), tower_levels=(11, 13),
                slot_flags=([0, EVOLUTION_SLOT, 0, 0, 0, 0, 0, 0], None))
assert bridge.battle.start_cooldown is True            # the real 4.5 s lock, on by default
assert bridge.battle.play_card(0, "Knight", 9000, 9000) is False
bridge.inject(0, "hog-rider", 9000, 9000)               # inject ignores the lock and the deck
assert bridge.snapshot()["units"][0]["level"] == 14     # card_levels found by display name
bridge.seed(6)                                          # rebuilds with the same keywords
assert bridge.battle.tower_troops[1][1] == 13
```

`Bridge` wraps one `Battle`; the arguments are passed straight to it, and the
non-seed keywords are remembered so `seed()` can rebuild the battle with them.
`levels` are the per-side card levels and `king_levels` the King Towers',
`card_levels` is a per-team mapping of card name -> level, `tower_troops` /
`tower_levels` pick each side's tower troop (support-card name, plain name such
as `"Dagger Duchess"`, or vision class such as `"cannoneer-tower"`; see
`docs/API.md` "Construction"), `slot_flags` marks the evolution slots, and
`start_cooldown` (default **`True`**, unlike `Battle`) refuses every
`bridge.battle.play_card` for the first 90 ticks as the real client does; the
`inject*` calls never see it. `player_words` reproduces the
reference engine's hand deal
(`test_deck_parity.py::BridgeInitialHandTest.test_the_knight_bridge_hand_is_frame_zero`,
`::test_the_real_ladder_bridge_hand_is_frame_zero`). `EventBridge` is a
deprecated alias: `Bridge` records the output bus itself, and
`replay_from_seed` still returns an `EventBridge`.

All coordinates are crsim game units (see `docs/COORDINATES.md`): the arena is
18000 × 32000 units, a tile is 500 units, `y = 0` is team 0's back row. Cards
may be given as a row name (`"Knight"`), a client display name (`"The Log"`,
`"Goblin Barrel"`, `"P.E.K.K.A"`), or a numeric id from the shipped tables
(`26000000`); `card_name(card)` / `card_id(card)` convert. An unknown spelling
raises `KeyError` naming the card rather than answering `None`
(`InjectionTest.test_an_unknown_card_raises_with_its_name`,
`LevelTest.test_an_unknown_alias_still_raises`); every shipped display name
resolves to a known row, never passing through unchanged
(`test_card_names.py::ResolutionTest.test_every_shipped_display_name_resolves_to_a_row`).
`Bridge.inject` and `Battle.play_card` accept the display name; `play_card`
matches the deck slot through the same resolution, so
`play_card(0, "The Log", ...)` plays a `LogProjectileRolling` slot
(`test_card_names.py::PlayCardNameTest.test_a_display_name_plays_the_row_its_deck_slot_holds`).

---

## §2.1 `inject(team, card, x, y, deploy_ticks=0) -> unit_id | None`

Place one body for `team` at `(x, y)` with `deploy_ticks` of its deploy time
already elapsed. Returns the unit id, or `None` for a spell.

- **Pre:** `team in (0, 1)`; `(x, y)` finite and inside the arena; `x < 18000`,
  `y < 32000` (upper bounds are exclusive; `NaN`/`inf` are refused);
  `deploy_ticks` a non-negative `int` (`bool` is refused).
  `InjectionTest.test_the_arena_bounds_are_exclusive_and_nan_is_refused`,
  `InjectionTest.test_deploy_ticks_must_be_a_non_negative_integer`.
- **Post (body):** for a newly created body, a live unit exists with the given
  card at the (integer-truncated) point, and `deploy_countdown ==
  max(0, deploy_time_ms - deploy_ticks * 50)`. A Knight's 1000 ms deploy is 1000 at `deploy_ticks=0`,
  500 at 10 and 0 at 20 or more; the unit is `DEPLOYING` while the countdown is
  positive. `InjectionTest.test_both_teams_and_elapsed_deploy_offsets`,
  `::test_partial_and_over_elapsed_deploy_ticks`,
  `::test_a_float_tile_is_truncated_to_engine_units` (float `3500.9, 24000.2`
  places the body at `3500, 24000`).
- **Post (re-injection):** the same team + card within one tile
  (`|dx| <= 500` *and* `|dy| <= 500`) updates the existing unit's timer and
  returns its id; it never duplicates the unit and never puts a body that has
  **finished** deploying back into its deploy second. A body that is still
  deploying is stationary, so its observed elapsed time replaces the timer
  either way: 1000 -> 500 for 0 -> 10 elapsed ticks, and a later frame may also
  lengthen it.
  `InjectionTest.test_reinjection_is_idempotent_and_never_resets_the_deploy`,
  `::test_reinjection_may_shorten_a_pending_deploy_timer`,
  `test_bridge.py::InjectionTest.test_reinjecting_a_mid_walk_unit_does_not_reset_its_deploy`.
- **Post (spell):** returns `None` and queues the effect, creating no body.
  A card in `SPELL_CARDS` is its own spell row, not the body `resolve()` maps
  it to (`Rage` is the `Rage` zone, not a `RageBottle`); the curated projectile
  rows `FireballSpell`/`LogProjectileRolling` and the `PROJECTILES` rows are
  queued on the spawn path instead. `Rage` by name and its numeric id
  (`28000002`) fold identically.
  `test_bridge_schema.py::SpellInjectionTest.test_rage_by_name_is_the_same_effect_as_its_numeric_id`,
  `::test_zap_and_fireball_create_no_body_and_land`,
  `::test_a_float_tile_spell_does_not_crash_the_fixed_point_engine`,
  `PlayEventTest.test_a_spell_play_creates_no_body`.
- **Cards and levels:** the card is resolved to its row (`GoblinHut` ->
  `GoblinHut_Rework` for the body), and the level is looked up in
  `card_levels[team]` by the caller's spelling, then the resolved row, then any
  key that resolves to that row; the side `levels` default is the last resort.
  The chosen level is published in `observation()["units"][*]["level"]`.
  `test_bridge.py::CardLevelInjectionTest.test_inject_honours_card_levels_for_name_id_and_row`
  (`"GoblinHut"`, its id and `"GoblinHut_Rework"` all give level 5 / 673 HP
  with `card_levels=({"GoblinHut": 5}, {})`),
  `::test_the_default_level_is_the_side_default_everywhere` (level 11 / 1180 HP),
  `LevelTest.test_an_alias_finds_the_gamedata_level_entry`.
- **Bypasses** the deck, the elixir and the deployment-area rule: the bridge
  injects what the camera saw, not what a player could afford.
- **Failure mode prevented:** itzik's engine had `injectEnemy` hardcoded to team
  1 and no ally inject. Re-injecting a visible unit without its elapsed deploy
  time gives it a fresh deploy second, measured there as a **317 tower HP**
  standing subsidy. Pinned by `test_the_deploy_subsidy_is_measurable`.

`inject_hero(team, card, x, y, deploy_ticks=0)` is the same call, but builds the
card's **hero form** (`HERO_BY_BASE`) so the body carries an ability charge; it
refuses a card with no hero form (`ValueError`). The fold uses it for any card
an `ability` line declares. `test_bridge_schema.py::ControlEventTest.test_ability_folds_and_a_duplicate_is_idempotent`
(a play of `MegaMinion` + a later `ability` line yields `row == "MegaMinionHero"`).

### `inject_play`, `inject_evolved`

- `inject_play(team, card, x, y, deploy_ticks=0) -> [unit_id]` folds one card
  **play**: the formation `Battle.play_card` would place (Skeleton Army's 15
  bodies, Goblin Gang's spear and melee goblins), without the deck, the elixir or
  the deployment rule; `[]` for a spell; any single-body card is exactly
  `inject`. Every body's snapshot `card_id` is the played card's
  (CONTRACT D3). A key or display name of a card the team's deck holds plays the
  deck's row (`"fireball"` on the 2.8 Hog Cycle is `FireballSpell`). Pinned by
  `test_bridge_contract.py::FormationTest`, `test_bridge_inject_formation.py`.
- `inject_evolved(team, card, x, y, deploy_ticks=0)` places the card's evolved
  body (`Knight_EV1` as `unit.row`, `unit.card == "Knight"`, `unit.evolved`), with
  its evolution's hooks live. A card with no live evolution, or whose evolution
  summons no body, is injected as `inject` does. The fold uses it for a play line
  with `evolved: true`. Pinned by `test_evolution.py::BridgeEvolvedPlayTest`.
- Every `inject*` gives a SpawnAttach body its riders (Goblin Giant's two Spear
  Goblins, the Ram's rider), published with `attached: True`
  (`test_attached_riders.py`).

## §2.2 `step(count=1)`

Advance the battle. The engine runs **no built-in opponent**: over 100 ticks a
fresh bridge places zero units and spends zero elixir. Each step is diffed to
feed the §2.10 bus. Pinned by `StepModeTest.test_stepping_places_no_units`,
`::test_stepping_does_not_spend_elixir`.

## §2.3 `set_hand(team, cards) -> bool`

Force a team's four slots.

- **Pre:** exactly four cards. Any other length raises `ValueError` and leaves
  the hand, queue, deck and RNG unchanged
  (`test_bridge_hand_parity.py::ForcedHandRefusalTest.test_a_hand_must_be_four_cards`).
- **Post (true):** the slots hold those cards **in the given order**; the queue
  is the rest of the deck in deck order, so the next-card preview stays
  consistent (it is *not* the recorded frame's dealt queue).
  `HandTest.test_set_hand_then_get_hand_round_trips`,
  `test_bridge_hand_parity.py::FrameZeroHandTest.test_the_queue_preview_is_the_rest_of_the_deck_in_deck_order`,
  `test_log_event_coverage.py::HandChangeEventTest.test_hand_change_sets_four_slots_and_the_queue_deterministically`.
- **Post (false):** nothing changed — a card is not in the deck (a known card
  from another deck, or a nonsense name), or a card was named twice (the second
  copy has no unused slot to match).
  `HandTest.test_set_hand_refuses_a_card_not_in_the_deck`,
  `::test_set_hand_refuses_the_same_card_twice`,
  `test_bridge_hand_parity.py::ForcedHandRefusalTest.test_duplicate_cards_are_refused_unchanged`,
  `::test_cards_outside_the_deck_are_refused_unchanged` (fingerprints hand,
  queue, RNG, deck order and slots).
- **Raises (`KeyError`)** for an unknown numeric id, also unchanged
  (`ForcedHandRefusalTest.test_an_unknown_numeric_id_is_a_loud_refusal`).
- **Failure mode prevented:** the reference engine's hand queue was
  unshuffleable and unreadable, so a specific real hand could not be driven.

## §2.4 `get_hand(team) -> [card | None] * 4` and `get_queue(team) -> [card]`

Read back the slots and the queue as row names (`None` for an empty slot: the
slot a just-played card vacated). Needed to check that the perceived hand and
the injected hand agree; they otherwise diverge silently. Pinned by
`HandTest.test_set_hand_then_get_hand_round_trips`,
`::test_queue_keeps_the_remaining_deck` (eight-card deck, four in hand -> four
queued), `test_bridge_hand_parity.py::NotePlayedCardTest.test_a_recorded_knight_play_matches_at_its_own_tick`
(the immediate hand is `["Arrows", "Archer", None, "Goblins"]`),
`test_log_event_coverage.py::HandChangeEventTest` (queue is the rest of the deck
in deck order).

## §2.5 `note_played_card(team, card) -> bool`

Record a play **without placing a body**: the hand cycles and the cost is spent,
but no unit appears. Use this for the opponent's plays so the card-cycle channel
is populated in deployment as it is in training. Pinned by
`test_bridge.py::NotePlayedCardTest.test_note_played_card_cycles_the_hand_and_spawns_nothing`
(hand changed, body count unchanged, `side.spent > 0`), and for twenty plays per
recording/side the slot/queue/cooldown trajectory is identical to
`Battle.play_card`'s
(`test_bridge_hand_parity.py::NotePlayedCardTest.test_twenty_plays_match_play_card_for_every_recording_and_side`).

A card that is not in that team's deck raises `KeyError` and changes nothing
(`test_bridge_hand_parity.py::NotePlayedCardTest.test_note_played_card_refuses_a_card_outside_the_deck`).
A card that is in the deck but not in a slot returns `False` and changes
nothing, as `play_card` refuses it
(`test_bridge_hand_parity.py::NotePlayedCardTest.test_playing_a_card_that_is_only_queued_is_refused`).
With `slot_flags`, the play counts toward the card's evolution exactly as
`play_card` does; a play that is evolved is recorded with `evolved: True` in the
bridge's private log (docs/CONTRACT.md).

## §2.5b `activate_ability(team, unit_id=None, slot=None, card=None) -> bool`

Address a body by exact `unit_id`, or by `card` + 0-based `slot` among that
team's live bodies of the card (default 0), then run `Battle.activate_ability`.
Champions and hero forms go through `crsim.abilities.AbilitySystem`: the
ability costs its row's `ManaCost` in whole elixir, paid on the command; every
ability is single-use per deployment except Boss Bandit's (2 charges, 3 s
cooldown); a refused command pays nothing and returns `False`, with the reason
in `bridge.battle.abilities.last_refusal` (`"deploying"`, `"no_charges"`,
`"elixir"`, `"cooldown"`, ...). A bad selector, no live unit, the wrong team or
a body with no hero form raises `ValueError`. Pinned by
`test_ability_system.py`, `test_champion_abilities.py`,
`test_golden_knight_ability.py`, `test_hero_abilities.py`; `docs/API.md`
"Champion and hero abilities" has a worked example.

## §2.6 `set_tower_hp(team, side, fraction)` / `destroy_tower(team, side)`

- `set_tower_hp` **refuses** `fraction <= 0` or `> 1` (`ValueError`); it sets the
  tower to `round(fraction * max)`, at least 1, and returns `True`
  (`TowerHpTest.test_set_tower_hp_refuses_zero_and_negative`,
  `::test_set_tower_hp_sets_a_fraction`).
- `destroy_tower` removes the tower through the engine's own death path, so the
  crown is counted, the King is woken (3300 ms) and lanes retarget. Destroying
  it again returns `False`, adds no crown and emits no second bus record
  (`TowerHpTest.test_destroy_tower_runs_the_death_path`,
  `TowerControlTest.test_destroying_twice_adds_one_crown_and_one_bus_event`).
- A mistyped `team`/`side` raises `ValueError` instead of answering "no tower"
  (`TowerControlTest.test_a_bad_team_or_side_is_refused`).
- **Failure mode prevented:** writing `hp = 0` directly skips the crown, the King
  activation and the retargeting.

## §2.7 `snapshot() -> dict` and `fork() -> Bridge`

`snapshot()` returns plain, JSON-safe data with exactly the `SNAPSHOT_KEYS`
top-level set (`test_bridge_schema.py::ObservationTest.test_the_top_level_key_set_is_pinned`):

| key | shape |
|---|---|
| `tick` | int |
| `towers` | `TowerTable`, keyed by the JSON-safe string `"team:side"` (`"0:left"`). Tuple lookup `towers[(0, "left")]` still works. Each value is a row `{team, side, slot, hp, max, fraction}` (`TOWER_KEYS`) or `None` once destroyed |
| `units` | list of `{unit_id, card_id, card, row, team, side, x, y, position, hp, max, fraction, state, level, attached}` (`UNIT_KEYS`); towers are excluded, `row == card` (the base card: an evolved or hero body is not marked here), `side == team`, `position == (x, y)`. `card_id` is the card the body was played from (every Skeleton Army body is 26000012). `attached` is `True` for a rider riding its parent (Goblin Giant's two `SpearGoblinGiant`, the Ram's `RamRider`; `crsim.riders`): it is untargetable and is not a body of its own, so a consumer counting bodies per play skips it. Note the rider row `RamRider` shares its name with the Ram Rider card alias |
| `hands` | `{0: [card_name or None] * 4, 1: [...] * 4}` (a just-played slot is `None`) |
| `queue` | `{0: [card_name], 1: [card_name]}`; five entries immediately after a play, back to four after the refill step |
| `elixir` | `{0: int, 1: int}`, truncated to whole elixir |
| `phase` | 1, 2 or 3 |
| `crowns` | `{0: int, 1: int}` |
| `game_over` | bool |
| `winner` | 0, 1 or `None` |

Pinned by
`test_bridge_schema.py::ObservationTest.test_the_payload_is_json_serialisable_and_round_trips`
(the whole payload survives `json.dumps`/`loads`),
`::test_every_tower_row_carries_hp_side_and_slot` (six rows, row keys, tuple
lookup), `::test_every_unit_row_carries_row_side_position_hp_and_state`
(`level` is an int >= 1), `::test_crowns_elixir_hand_and_queue_are_present`,
`::test_a_destroyed_tower_is_a_json_null`. The `None` slot and five-card queue
are pinned by
`test_bridge_hand_parity.py::NotePlayedCardTest.test_a_recorded_knight_play_matches_at_its_own_tick`.

`fork()` returns a **fully independent** copy. Stepping it never changes the
parent's clock, tower HP, unit HP, RNG or projectile state; mutating a fork's
units, `views`, pending spells or seed leaves the parent untouched; two forks
stepped identically agree bit-for-bit. Pinned by the four `test_bridge.py::ForkTest`
tests plus `test_bridge_schema.py::SeedAndForkTest::test_mutating_a_fork_cannot_touch_the_parent`
and `::test_a_fork_does_not_share_a_projectile_in_flight`.

- **Failure mode prevented:** a fork that shares a bound hit sink or a `views`
  map keyed by `id(entity)` silently drops or misroutes damage. Both were real
  bugs found while writing this and are fixed in `Bridge.fork`.

## §2.8 `seed(value)`

Deterministic seeding; the same seed yields identical opening hands, elixir and
deck order, and a different seed diverges. Re-seeding after any step is
**refused** with `RuntimeError`, so a run cannot silently diverge
mid-experiment. Pinned by `SeedTest` (all three cases), and the deal itself by
`test_deck_parity.py::BridgeInitialHandTest.test_the_bridge_deals_the_order_of_its_two_seed_draws`.

## §2.9 `set_clock(ticks)`, `phase()`, `set_phase(phase)` and `enter_overtime()`

- `set_clock` moves to an absolute tick, advancing the timeline as an advance
  would; it **refuses to rewind** (`ValueError`).
  `ClockTest.test_set_clock_moves_the_tick_and_timeline`,
  `::test_set_clock_refuses_to_rewind` (100 then 50 raises).
- `phase()` reads 1/2/3 from the timeline's rate. `set_phase` forces a phase by
  reloading the timeline's rate entry; it raises `ValueError` for anything
  outside 1..3 and **refuses to lower** it (the timeline only moves forward).
  `ClockTest.test_phase_changes_elixir_rate` (phase 2 and 3 earn more elixir per
  tick than phase 1), `::test_phase_cannot_be_lowered`.
- `enter_overtime()` forces the timeline into its overtime *section* at the
  current tick, even when the crowns are unequal or the tick is early; a second
  call changes nothing (returns `False`). It does **not** change the elixir
  rate: the rate keeps its own clock, as crforge's `Timeline.advanceSection`
  does, so `phase()` is whatever the match clock says (1 before 120 s, 2 from
  120 s, 3 from 240 s). Forced at tick 12 it stays phase 1.
  `test_bridge_schema.py::DuplicateTest.test_duplicate_match_end_and_overtime_are_idempotent`
  (duplicate `overtime` lines fold identically and `phase() == 1`),
  `test_log_event_coverage.py::OvertimeEventTest.test_overtime_forces_the_section_and_keeps_the_rate`.

### The match clock (engine `DEFAULT_TIMELINE` + `Battle._check_win`; real-game ladder rules)

| time | ticks | elixir (`phase()`) | rule |
|---|---|---|---|
| 0-120 s | 0-2399 | 1×, 2.8 s per elixir (phase 1) | regulation |
| 120-180 s | 2400-3599 | 2×, 1.4 s (phase 2) | regulation, double elixir in the last minute |
| 180 s | 3600 | - | unequal crowns end the match; equal crowns enter overtime |
| 180-240 s | 3600-4799 | 2× (phase 2) | overtime (2 min), sudden death: the first crown ends it |
| 240-300 s | 4800-5999 | 3×, 0.93 s (phase 3) | overtime, triple elixir in its last minute |
| 300 s | 6000 | 3× | equal crowns: tiebreaker. Damage and attack timers are held, and every standing tower of both sides drains by the same step each tick (1/10/20/40/50 HP by the lowest tower's HP: <21/<200/<500/<1000/else). The side whose lowest tower is weaker loses its tower first and with it the match; identical lowest towers are a draw (`winner is None`) |

A fallen King ends the match at any time (3 crowns; both Kings on the same tick
is a draw), as does a third crown. `snapshot()["phase"]` is `timeline.rate + 1`;
nothing in the snapshot says "overtime" (read `bridge.battle.timeline.overtime()`).
The 180 s / 300 s decisions read the battle clock, not the timeline section, so an
early `enter_overtime()` does not move them. Pinned by `test_battle.py`
(`test_the_tiebreaker_drains_instead_of_ending_on_the_clock`,
`test_the_tiebreaker_drain_step_follows_the_published_thresholds`),
`test_double_king_death.py`, and `docs/REAL_GAME_MECHANICS.md` E3-E11; the
real-game sources for every row are in `docs/MATCH_RULES.md` M1-M5, M13-M15 (all "match").

## §2.10 `drain_events() -> [event]`

An output log accumulated since the last drain; draining clears it. Records are:

| kind | fields |
|---|---|
| `damage` | `tick`, `unit_id`, `team`, `card_id`, `amount`, `hp` |
| `killed` | `tick`, `unit_id`, `team`, `card_id` (also for a unit filtered out of `battle.units` this step) |
| `removed` | `tick`, `unit_id`, `team`, `card_id` |
| `tower_damage` | `tick`, `team`, `side`, `amount`, `hp` |
| `tower_destroyed` | `tick`, `team`, `side` |
| `match_end` | `tick`, `team` (winner), `side: None`; emitted once per match |
| `inject` | `tick`, `team`, `card_id`, `card`, `tile`, `deploy_ticks`, `spell` |

Pinned by `EventBusTest.test_tower_damage_is_reported`,
`::test_draining_clears_the_bus`, `test_bridge_schema.py::EventBusTest`
(`inject`, a tower fall's final `tower_damage` + `tower_destroyed`, a removed
unit's `killed`/`removed` identity, and `match_end` once).

This bus is *output*: it is not fed back into the battle. Feeding any of its
records to the fold is an unknown kind and is refused
(`OrderAndTickTest.test_every_unknown_kind_fails_loudly`). State is derived by
folding the §6.2 event log, not by replaying this bus.

## §2.11 `observation()`

The single observation reader; returns exactly `snapshot()`, so a rollout and an
update cannot read the same fact differently. Pinned by
`test_bridge.py::ObservationTest.test_observation_matches_snapshot`.

---

## §6.2 `replay_from_seed(events, decks=None, levels=None, king_levels=(11, 11), seed=0x12345678, stop_tick=None, *, tower_troops=None, tower_levels=None) -> EventBridge`

`tower_troops` / `tower_levels` are match setup (as `Bridge` takes them), not log
lines, so they are keyword-only.

Fold an append-only event log into a bridge. `events` may contain the kinds
below; anything else raises `ValueError` naming the offending kind, so an
output-bus record or a typo cannot be silently folded as a play.

| accepted line | spelling | effect | repeat |
|---|---|---|---|
| play | no `kind` (a §1.1 `PlayEvent`), or `kind: "play"`/`"spell"`, or `t: "play"`/`"spell"` | `inject_play` (the formation) at its `(tick, order)`, after the battle has stepped to that tick; `deploy_ticks` optional; `evolved: true` uses `inject_evolved` (a non-bool `evolved` is refused); a card an `ability` line declares uses `inject_hero` | idempotent within one tile; a spell at the same tick/tile is deduped |
| `tower_destroyed` | `kind` | the death path (crown, King wake, retarget); `team` and `side` required and valid | a second line adds no crown |
| `match_end` | `kind` | clock-only: the fold's step to its tick is its only effect; optional `team`/`side` validated; the engine's own win rule derives the result | idempotent |
| `overtime` | `kind` | forces the overtime section at that tick; the elixir rate keeps the clock's (§2.9) | later lines are no-ops |
| `ability` | `kind` | declares `card` a hero form (every play of it spawns the hero row) and activates a body by exact `unit_id` or 0-based `slot` | a spent charge is a no-op |
| `hand_change` | `kind` | sets four slots from `cards` (deck rows); a card not in the deck is refused | the same hand twice folds identically |
| `tower_hp` | `kind` | `set_tower_hp(team, side, fraction)` at its tick, after the same-tick lines before it; `fraction` in (0, 1]; on a fallen tower it does nothing | the later of two same-tick lines wins |
| `t: "repair"` | `t` only (`kind: "repair"` is refused) | re-label the latest earlier play of `from` as `to`; `edit: "re-label"` only | duplicate lines are dropped |
| `t: "desync"` | `t` only | diagnostic annotation, no board effect; `predicted`/`observed`/`unmatched` are non-negative ints | no-op |

Pinned by `test_bridge_schema.py::PlayEventTest` (fields and `t` aliases),
`::DuplicateTest` (play/spell/tower/match_end/overtime duplicates),
`::ControlEventTest` (ability, hand_change, repair, desync),
`OrderAndTickTest.test_every_unknown_kind_fails_loudly`, and
`test_log_event_coverage.py::AbilityEventTest` / `HandChangeEventTest` for the
two control payloads. `ObservationTest`'s fold cases pin the play path.

Ordering and preconditions:

- Events are sorted by `tick`, then optional `order`, then log position, so a
  reversed log folds like the sorted one and `order` tiebreaks same-tick events.
  `OrderAndTickTest.test_a_reversed_log_folds_like_the_sorted_log`,
  `::test_order_tiebreaks_same_tick_events`.
- A play at tick *t* is injected **after** the step to *t* and before the next
  step (`ReplayFromSeedTest.test_events_are_placed_where_the_log_says` asserts
  the last play is exactly on its tile; earlier plays have walked).
- Every payload is validated before a single tick is folded; a bad line late in
  the log leaves no half-folded board and never mutates the caller's log.
  `OrderAndTickTest.test_a_negative_tick_is_refused_not_clamped`,
  `::test_a_bad_tick_or_order_is_refused`,
  `::test_malformed_repair_and_desync_lines_are_refused`,
  `::test_a_tower_destroyed_event_needs_a_known_team_and_side`,
  `test_log_event_coverage.py::AbilityEventTest.test_ability_payloads_are_validated_loudly_and_do_not_touch_the_log`,
  `HandChangeEventTest.test_hand_change_is_refused_for_unknown_cards_and_keeps_the_log`.
- Folding the same log twice is **bit-identical** (SHA-256 of the JSON snapshot:
  towers, units, elixir, hands and queue).
  `ReplayFromSeedTest.test_folding_twice_is_identical`,
  `DuplicateTest.test_folding_the_same_log_twice_is_bit_identical`.
- A different seed folds differently
  (`ReplayFromSeedTest.test_a_different_seed_folds_differently`).
- `stop_tick` is a non-negative int (else `ValueError`). The fold ends exactly
  at `stop_tick` even if that is past the last event; an event exactly at
  `stop_tick` is applied; a repair or an ability after it cannot retype or arm
  anything before it.
  `StopTickTest.test_stop_tick_truncates_at_the_boundary` (0/10/15/20/50),
  `::test_a_negative_stop_tick_is_refused`,
  `test_bridge.py::ReplayFromSeedTest.test_stop_tick_truncates_the_fold`,
  `test_log_event_coverage.py::AbilityEventTest` (truncation folds the exact
  prefix), `HandChangeEventTest.test_hand_change_truncation_folds_the_exact_prefix`.
- Hero declaration is log-derived: `replay_from_seed` has no `heroes`,
  `card_levels` or `slot_flags` parameter (an evolved play says so on its own
  line); an `ability` line is what makes its card spawn the
  hero row (`ControlEventTest.test_ability_folds_and_a_duplicate_is_idempotent`).

## §6.3 `counterfactual(observed, events, alternatives, decks=None, levels=None, king_levels=(11, 11), seed=0x12345678, *, tower_troops=None, tower_levels=None)`

Try each `(event_index, replacement_or_None)` edit, re-fold, and return
`(best_edit, best_distance, results)`. `None` removes the event; `results` has
one `(index, replacement, distance)` entry per candidate. The distance weights
tower fractions ×100
(a tower present on one side only adds 1.0), then counts symmetric differences
in `(card_id, team, round(x/500), round(y/500))` units. Cost is one fold per
candidate, and neither the observed frame, the log nor any parent bridge is
mutated. Pinned by `test_bridge.py::CounterfactualTest` (recovers the true edit
from a corrupted log, with the unedited log strictly worse; reports every
candidate) and `test_bridge_schema.py::CounterfactualTest` (inputs restored
exactly, and a JSON-round-tripped observation — tower keys as strings — is
accepted with distance `0.0`).

---

## Failure modes at a glance

| call | input | result |
|---|---|---|
| `inject` | bad team, non-finite/out-of-arena point, negative/non-int `deploy_ticks` | `ValueError` |
| `inject` | unknown card name or id | `KeyError` naming it |
| `inject` | spell card | returns `None`, effect queued, no body |
| `inject` | re-injection within one tile | same unit id; a deployed body is never reset (a still-deploying timer follows the observed elapsed time) |
| `set_hand` | not four cards | `ValueError`, hand unchanged |
| `set_hand` | card absent from the deck, or named twice | `False`, hand/queue/deck/RNG unchanged |
| `set_hand` | unknown numeric id | `KeyError`, unchanged |
| `note_played_card` | card not in that team's deck | `KeyError`, unchanged |
| `note_played_card` | card in the deck but not in a slot | `False`, unchanged |
| `set_tower_hp` / `destroy_tower` | `team` not 0/1 or `side` not left/right/king | `ValueError` |
| `set_tower_hp` | `fraction <= 0` or `> 1` | `ValueError` |
| `set_tower_hp` / `destroy_tower` | tower already gone | `False` (no second crown/event) |
| `seed` | battle has stepped | `RuntimeError` |
| `set_clock` | rewind | `ValueError` |
| `set_phase` | not 1..3, or lower than now | `ValueError` |
| `activate_ability` | bad/missing selector, no live unit, wrong team, no hero form, slot out of range | `ValueError` |
| `activate_ability` | charge spent, on cooldown, short of elixir, still deploying | `False`, nothing paid (the fold treats it as a no-op) |
| `inject_hero` | card without a hero form | `ValueError` |
| `Bridge(...)` | unknown tower troop, tower level outside its rarity, more than two evolution slots | `ValueError` |
| `replay_from_seed` | unknown kind, bad tick/order/`stop_tick` | `ValueError` |
| `replay_from_seed` | malformed play/match/tower/tower_hp/ability/hand_change/repair/desync payload, or a `hand_change` card not in the deck | `ValueError`, log untouched |

## Known differences from the reference engine's numbers

| item | crsim | reference / real game |
|---|---|---|
| fork cost | ~13–19 ms (deep copy, measured on this tree) | 6.9–20 µs |
| tick rate | 50 ms (20/s) | game publishes attack cooldowns at 10/s |

The costs are measurements, not assertions: they are not pinned by a test and
depend on the machine. Neither difference changes the contract above; see
`docs/COORDINATES.md` for the timebase and the development notes for which
cards may be injected.

**Code-enforced but not covered by the bridge tests:** `step(count)` raises
`ValueError` for a negative count; `set_tower_hp` on a destroyed tower returns
`False`; a re-injection may also *lengthen* the timer of a body that is still
deploying (only the shortening and the never-reset-a-deployed-body directions
are pinned); `counterfactual` with an empty `alternatives` list returns
`(None, None, [])`. Of `counterfactual`'s `results` shape only the entry count
and `best`/`distance` are test-pinned; the tuple elements are
`(index, replacement, distance)` in the code.
