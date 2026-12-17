# 2.8 Hog playbook: the mechanisms, how hog28 plays them, how we measure them

The 2.8 Hog Cycle (Hog Rider, Musketeer, Knight, Cannon, Ice Spirits, Skeletons,
Fireball, The Log) wins in several ways; Fireball + Log on a Witch is one of them.
This page lists each mechanism, how `crsim.rl.experts.hog28` implements it (in
the rules, which are also the search's candidate set and prior), the sim check
of its numbers (the live game is the benchmark), and the behaviour stat and
ablation that show whether it pays.

Sources: community guides (Sportskeeda 2.6 Hog guide, Nova's
"Hog guide by the best Hog players", the CR wiki Deck:Advanced page, a 2.6 Hog
guide on GitHub) and the live-game numbers in
`src/crsim/data/real_game/real_game_stats.json` (docs/REAL_GAME_STATS.md).

**Where it lives.** Every mechanism is a feature flag of `Hog28Expert`
(`hog28.FEATURES`); `Hog28Expert(disable=("pig_push",))` or
`make_bot("hog28-no:pig_push+kite")` switches it off. The rules' candidate
list is what the PUCT search (`crsim.rl.search`) expands and its order is the
search prior, so each mechanism's placements (wait, predictive Log, pig-push
spot, 4-3 Cannon tile, kite tiles) are search candidates too, and the network
learns them from the visit counts. Each play carries a rule tag
(`expert.events`); `experts.evaluate` counts the tags per game.

## Numbers checked in the sim (level 11, tournament standard)

| check | sim | live game | script |
|---|---|---|---|
| Fireball damage / to a crown tower | 688 / 159 | 688 / 159 | `calc.ENGINE` |
| The Log damage / to a crown tower | 268 / 35 | 268 / 35 | `calc.ENGINE` (614/123 before the 2026-12-02 card-data merge) |
| Fireball + Log kill Witch 839, Wizard 755, Musketeer 720 | yes (956) | yes | `test_hog28_expert` |
| Fireball alone kills Witch / Wizard / Musketeer | no | no | same |
| The Log kills Goblin 202, Spear Goblin 133, Skeleton 81, Princess 261, Dart Goblin 261 | yes | yes | same |
| Fireball kills a Minion (230) / Minion Horde member | yes | yes | same |
| Ice Spirit freeze resets an Inferno Tower's ramp | yes: after a 4 s ramp the Inferno does 3602 to a Golem in the next 3 s, 1926 with a freeze; after the freeze it restarts at the first-stage rate (218 per 0.5 s vs 1235 before) | yes | `PlaybookNumbersTest` |
| A Cannon pulls a Hog off the princess tower | Hog over the left bridge: 1268 tower damage with no Cannon, 0 with a Cannon at the centre spot (W/2 - 1000, 10.5k) or at the 4-3 tile (W/2 - 2500, 12k) | yes | same |
| Pig push past the Cannon | Skeletons placed behind the Hog: 641 tower damage against the 4-3 Cannon, 0 against the deeper centre spot (1677 with no Cannon) | yes (placement-dependent) | same |
| Skeletons + tower vs a Mini P.E.K.K.A. | the Mini P.E.K.K.A. alone takes the 3052-HP tower; with 3 Skeletons in front it does 755 and dies | yes | same |

The "verify" rows are pinned in `test_hog28_expert.PlaybookNumbersTest`.

## Offence

| # | mechanism | hog28 (feature: rule tags) | stat |
|---|---|---|---|
| 1 | Elixir-trade Hog: send it when the opponent is low or just over-committed; a 6+ elixir card at its back gets an opposite-lane Hog | `elixir_punish`: `hog_low_elixir` (estimate <= 3 from public plays), `hog_punish_tank` (last play cost >= 6 within 3 s at the back: Hog in the other lane) | tag rate; ablation vs `cb_beatdown` |
| 2 | Counter-out-of-cycle Hog | `counter_cycle`: `hog_counter_out` (every seen counter among its last 4 plays), `hog_probe` (deck not known yet) | "hog w/ counter out" (true hand, scored by the harness) |
| 3 | Hog + support per counter | `hog_support`: `hog_with_spirit` (building counter in hand: Hog + Ice Spirit on the building, the freeze resets an Inferno), `hog_with_log` (swarm counter in hand, Log held), `support_spirit`, `support_log`, `support_fireball` (stacked defence >= 4 elixir); `pig_push`: Skeletons/Ice Spirit behind the Hog when a building stands on their side; `predictive_log`: the Log rolled at the tower front as the Hog arrives when a swarm counter is in hand | tag rates; ablations vs `cb_building`, `cb_swarm`, `cb_bait` |
| 4 | Counter-push | `counter_push`: `hog_split_push` (a surviving Knight/Musketeer crossing the river -> Hog in the other lane) | ablation |
| 5 | Spell cycling and chip | `chip`: `finish_tower` (crown-tower damage >= tower HP, calculator), `chip_fireball` (overtime / last 15 s at 8+ elixir: Fireball the weakest tower); lanes: the Hog goes to the weaker tower, a fallen tower's lane goes to the king | ablation |
| 6 | Double elixir dual-lane pressure | `double_pressure`: Hog threshold 8 -> 6 elixir in double; counter-push in the other lane via #4 | ablation |

## Defence

| # | mechanism | hog28 | stat |
|---|---|---|---|
| 7 | Cannon 4-3 centre pull, shifted toward the attacked lane; pre-placed from the tracked cycle | `cannon_43`: `cannon_pull` at (W/2 -+ 2500, river - 4 tiles) (off: the deeper centre spot); `cannon_preplace`: at 9+ elixir, when the opponent's building-targeter is back in its hand by the tracked cycle, the Cannon goes down first | tag rate; ablation vs Hog/Giant/Golem decks |
| 8 | Kiting, king activation | `kite`: `skel_kite`, `spirit_kite` (toward the centre so both princess towers shoot), `kite_king` (a lure toward the king when it is asleep and the troop is deep) | ablation vs `cb_minipekka`, `cb_beatdown` |
| 9 | Skeletons distract single-target heavy hitters | `skel_distract`: `skel_surround` (Hog), `skel_distract` (when kiting is off) | Skeletons vs Mini P.E.K.K.A. check above |
| 10 | Spell-aware placement | `spell_aware`: Musketeer placed out of one Fireball radius from our Cannon/troops; Skeletons/Ice Spirit preferred (+0.75) when every small spell the opponent showed is out of hand, else Knight (-0.75) | ablation vs `cb_splash` / `cb_bait` |
| 11 | Air defence | `air_defence`: `musk_air` behind the tower, `spirit_air`, `fireball_air` (Fireball when the kill value >= 4, e.g. Minion Horde); the Log is never used on air (calculator `ground_only`) | ablation vs `cb_swarm` (Balloon, Minions) |
| 12 | Minimal-elixir defence, no leak | `min_elixir`: cost penalty 0.15 / elixir in the answer score; the leak rules spend at 9+ | leak / game |

## Meta

| # | mechanism | hog28 | stat |
|---|---|---|---|
| 13 | Cycle tracking for both sides | `cycle_track`: own Hog as the next card -> cycle a cheap card at 6+; the opponent's seen cards, counters in/out of hand, small spells, win condition due back (all from `Battle.plays`) | off = the expert plays blind to the opponent's cycle |
| 14 | Tower-HP awareness | `tower_aware`: from 120 s, ahead (crowns, else weakest-tower HP lead > 15 %) -> no pressure Hogs, only counter-out / punish; behind -> pressure at 5 elixir | ablation |

## Does each mechanism pay? (ablations)

Rules-only, current engine (after the 2026-12-02 card-data merge), 2026-12-02.
Wins out of 100 games per row: `mixed` 40 (seeds 2000-2019 and 2100-2119) plus
`cb_bait`, `cb_building`, `cb_swarm` 20 each (seeds 2000-2019). "on" is the
expert with every feature on, each other row switches the named feature(s) off
from there. One row's sampling error is about 5 wins; the seed sets alone moved
`mixed` from 6/20 to 14/20 for the same player, so single-feature differences
below ~10 are noise.

| configuration | mixed /40 | cb_bait /20 | cb_building /20 | cb_swarm /20 | total /100 |
|---|---|---|---|---|---|
| all features on | 20 | 6 | 15 | 9 | 50 |
| `hog_support` off | 17 | 6 | 13 | 8 | 44 |
| `cannon_43` off | 18 | 9 | 13 | 13 | 53 |
| `tower_aware` off | 19 | 7 | 16 | 10 | 52 |
| `cannon_preplace` off | 24 | 6 | 15 | 9 | 54 |
| `chip` off | 23 | 6 | 17 | 10 | 56 |
| `kite` off | 21 | 7 | 19 | 9 | 56 |
| `spell_aware` off | 23 | 6 | 16 | 13 | 58 |
| `pig_push` + `predictive_log` off | 21 | 9 | 18 | 11 | 59 |
| the nine above (and `reserve`) off, `hog_support` on | 28 | 12 | 15 | 11 | 66 |
| the pre-feature rules (commit 3e31538) | 25 | 14 | 16 | 11 | 66 |

An earlier pass at 10 games per opponent over every feature (same four
opponents, before the own-half Log fix) was too noisy to rank anything: every
single-feature row fell within 50-70 % of the all-on 55 %.

**Decision.** `hog28.DEFAULT_OFF` = `cannon_43`, `cannon_preplace`, `kite`,
`pig_push`, `predictive_log`, `chip`, `spell_aware`, `tower_aware`, `reserve`:
the rules player runs without them (`make_bot("hog28-all")` turns everything
on, `"hog28-with:pig_push"` one at a time). They are not dropped: the search
(`search.candidates`) adds the all-features expert's plays to every node's
candidate set at a low prior, so pig pushes, predictive Logs, 4-3 Cannons,
kite and king-lure tiles are searchable, and the network can learn them from
the visit counts when they pay. Rule-played, they cost elixir at the wrong
moments more often than they paid against these bots.

**With search.** Measuring each mechanism on/off under search needs ~5 CPU-min
per game at budget 8; the budget/horizon sweep in the development notes §9 took the
available node time. The per-mechanism search ablation is the next measurement.
