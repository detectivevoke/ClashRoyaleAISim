# Real-game interactions vs the engine

Tests: `src/crsim/tests/test_real_interactions.py` (47 tests, 4 expected failures).
Run: `cd src/crsim/tests && python -m unittest test_real_interactions`.

Scope: how cards INTERACT (targeting, pushback, river, lanes, spell target
rules, resets, deploy timing, elixir, tower targeting, splash, collision), not
card stats. Facts already pinned by `test_real_engagements.py` /
`test_real_game_mechanics.py` are not repeated (Hog river jump, Knight on the
bridge, Minions over the river, Giant / Lava Hound ignoring troops, centre Cannon
pulling a Hog, Log pushing a Giant, Log / Earthquake vs air, Zap vs air, Zap
resetting Sparky and Inferno, Tornado waking the King, Fireball pushing a Knight
but not a Giant, Freeze stopping a tower, King activation by spells / lost
princess).

Confidence: **H** = Supercell patch notes / official text or universal community
knowledge; **M** = wiki / community guides agree, no first-party number; **L** =
single or indirect source.

## Sources

- [S1] Supercell, Balance changes Feb 2022: Prince and Dark Prince "can now jump over the river"; dev note "hogs can jump, rams can jump". https://supercell.com/en/games/clashroyale/blog/release-notes/balance-changes-feb-2022-2
- [S2] Supercell, Balance changes Aug 2022: Fireball pushback 1.8 -> 1 tile; Elixir Golem pays +1 / +0.5 per Golemite / +0.5 per Blob, "still 4 in total". https://supercell.com/en/games/clashroyale/blog/release-notes/balance-changes-august-2022-2
- [S3] RoyaleAPI Lightning card: damages "and stun[s]" up to three troops or buildings with the most HP. https://royaleapi.com/card/lightning ; Clash Royale balance notes: Sparky, Inferno Tower and Inferno Dragon "will still be reset by stun/freeze effects".
- [S4] RoyaleAPI, Cannoneer / tower-troop article: a tower notices a troop in its sight range and keeps shooting it while it stays in range. https://royaleapi.com/blog/cannoneer-january-2024
- [S5] Clash Royale wiki (Tower Princess, Glossary, battle basics): distraction / retarget, "if no target is found, they advance to the nearest Crown Tower". https://clashroyale.fandom.com/wiki/Tower_Princess
- [S6] Long-standing community knowledge (RoyaleAPI matchups, wiki card pages, pro guides): lock-on, building pulls, Valkyrie 360 splash, Wizard target splash, deploy-time vulnerability, mass pushing.

## Results

| id | fact (real game) | src | conf | engine | verdict |
|---|---|---|---|---|---|
| I1 | A troop hitting a tower keeps it when an enemy troop arrives (lock-on) | S6 | H | keeps tower | match |
| I2 | A walking troop turns on an enemy entering its sight (distraction) | S5,S6 | H | turns | match |
| I3 | Knight (sight 5.5 t) ignores a troop 8 tiles away | S6 | M | ignores | match |
| I4 | After a kill a troop retargets the closest remaining enemy | S6 | H | closest | match |
| I5 | Hog Rider ignores a Knight in its path | S6 | H | ignores | match |
| I6 | A centre building 4 tiles from the river pulls a bridge Giant; no tower touched | S6 | H | pulled | match |
| I7 | A Giant already hitting a tower ignores a building placed afterwards | S6 | H | keeps tower | match |
| T1 | Crown tower acquires the closest troop in range | S4,S6 | H | closest | match |
| T2 | Crown tower stays on its target when a closer troop arrives | S4,S6 | H | stays | match |
| T3 | King does not wake from a troop merely standing in its range | S6 | H | asleep | match |
| P1 | Fireball pushback ~1 tile (since Aug 2022) | S2 | H | ~1000 | match |
| P2 | The Log pushback ~0.7 tile | S6 (game data 700) | M | ~700 | match |
| P3 | The Log pushes a Golem too | S6 | M | pushed | match |
| P4 | Snowball pushes a Knight | S6 | H | pushed | match |
| P5 | Snowball does not push a Golem (heavy) | S6 | M | 0 | match |
| P6 | Tornado pulls air troops | S6 | H | pulled | match |
| P7 | Tornado drags a Golem | S6 | H | dragged | match |
| P8 | Mega Knight landing pushes nearby troops, not a Golem | S6 | M | pushed / 0 | match |
| **P9** | **Bowler boulder knocks a still troop back ~1 tile along its roll** | S6 | M | **0** | **mismatch** |
| **P10** | **Bowler knockback is away from the Bowler, never toward it** | S6 | H | **~1 tile toward the Bowler** | **mismatch** |
| R1 | Royal Hogs jump the river | S1 | H | jump | match |
| R2 | Ram Rider's ram jumps the river | S1 | H | jump | match |
| R3 | Prince jumps the river | S1 | H | jump | match |
| R4 | Dark Prince jumps the river | S1 | H | jump | match |
| R5 | Knight from the same spot uses the bridge (control) | S6 | H | bridge | match |
| L1 | Left/right of the centre line picks the left/right bridge | S6 | H | yes | match |
| L2 | In a lane whose princess fell, a troop goes for the King | S6 | H | King | match |
| A1 | Fireball hits air | S6 | H | yes | match |
| A2 | Poison hits air | S6 | H | yes | match |
| A3 | Barbarian Barrel does not hit air | S6 | H | no | match |
| A4 | Freeze stops air troops | S6 | H | yes | match |
| X1 | Freeze resets the Inferno Tower ramp | S3 | H | reset | match |
| **X2** | **Lightning stuns and resets the Inferno Tower ramp** | S3 | H | **no stun, stays at 1024/beam** | **mismatch** |
| X3 | Electro Wizard (deploy zap / hits) resets the Inferno ramp | S3 | H | reset | match |
| X4 | Fireball does not reset the Inferno Tower | S3,S6 | H | no reset | match |
| X5 | The Log does not reset the Inferno Tower | S3,S6 | H | no reset | match |
| D1 | Zap lands within ~0.25 s (no travel) | S6 | H | yes | match |
| D2 | Fireball has travel time from the King (> 0.5 s across the arena) | S6 | H | yes | match |
| D3 | Deploying troops are hittable: Zap clears a landing Skeleton Army | S6 | H | cleared | match |
| D4 | A crown tower already shoots a troop during its deploy time | S6 | M | shoots | match |
| E1 | Killing a normal troop pays no elixir | S6 | H | 0 | match |
| **E2** | **Elixir Golem pays the opponent 4 elixir (1 + 2x0.5 + 4x0.5)** | S2 | H | **0** | **mismatch** |
| S1 | Valkyrie's spin hits behind her (360 area on herself) | S6 | H | yes | match |
| S2 | Wizard splash is centred on its target | S6 | H | yes | match |
| C1 | A Golem shoves a light body out of its path and keeps walking | S6 | M | shoved | match |
| C2 | Overlapping bodies separate inversely to mass (Skeleton moves >3x the Golem) | S6 | M | yes | match |

46 facts, 42 matches, 4 mismatches (the Bowler pair is one root cause).

## Mismatches ranked by gameplay impact

1. **Elixir Golem pays the opponent nothing (E2)**. Real: +1 / +0.5 / +0.5 per
   body, 4 total, to the opponent. Engine: 0. Every Elixir Golem game gives the
   defender up to 4 fewer elixir, enough to swing the deck's whole matchup.
   Root cause (mechanic): the rows carry `mana_on_death_for_opponent`
   (1000 / 500 / 500 milli-elixir) but `Battle._death_mana` only reads
   `mana_on_death` and pays the dying unit's own side; the opponent field is never
   read (grep: only `tools/generate_card_data.py` mentions it). Owner: engine
   (battle.py death slot); needs half-elixir precision via `MatchSide.add`.
2. **Lightning has no stun (X2)**. Real: Lightning stuns its (up to three) targets
   and resets Inferno Tower / Inferno Dragon / Sparky and charges. Engine: no stun
   buff on the Lightning row, so an Inferno keeps its top-stage beam. Lightning is
   the standard Inferno answer, so Inferno / Sparky matchups are off. Root cause:
   data or spell-area mechanic (the Lightning row in card_data_all has no `buff`
   / `buff_time`, unlike Zap's ZapFreeze); check how the real row applies its stun
   (possibly a hit buff on the bolt). Note the separate known damage mismatch
   (1689 vs 1057, test_real_game_mechanics.test_lightning_1057). Owner: spell
   data / area-effect owner.
3. **Bowler boulder knockback (P9, P10)**. Real: the boulder rolls along a line,
   hitting and pushing every troop it passes along its travel, away from the
   Bowler. Engine: `BowlerProjectile` (pushback 1000) lands as a point impact at
   the target and `_impact` pushes each victim away from the impact point, so a
   centred victim gets no push and a troop that walked past the point is pushed
   ~1 tile TOWARD the Bowler. Bowler is a defensive staple; the toward-push drags
   attackers into its splash and tower range. Root cause (mechanic): rolling
   projectile modelled as a point impact; push direction should follow the
   projectile's travel vector (the Log's rolling band does this). Owner: projectile
   / impact code (battle.py `_impact`, `_push_unit` direction).

## Not tested / open

- **Miner tunnel path**: the engine routes the tunnel through the bridge (x 13400
  at the river for a centre drop) rather than a straight line. Community belief
  is split (some clips show the dirt trail following the bridges); the engine's
  route is ported from crforge and recording-checked, so no claim is made. L.
- **Battle Ram river**: the engine walks it over the bridge (`jump_enabled`
  False). Supercell's "rams can jump" most likely refers to Ram Rider; not
  asserted. L.
- **Attacking troop vs a Golem walking into it**: the engine steers the Golem
  around a light troop that is attacking in place instead of shoving it; real
  behaviour not documented precisely enough. L.
- Tornado pull strength vs mass: the Tornado buff row has `push_mass_factor` 0
  (mass-independent); no reliable real-game number found.
