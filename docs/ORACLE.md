# Differential oracle: crsim (port) vs crforge

**Scope, read first.** The benchmark for this simulator is the **real game**. crforge
(https://github.com/voonhous/crforge, commit `1f4243c4`) is a third-party Java reimplementation,
and the "recordings" under `src/crsim/tests/data/replays/` are crforge's own example outputs, not
captures of the game. Everything below compares **the port against crforge**. A divergence says
"crsim does not do what crforge does"; it says nothing on its own about which engine matches the
game. Every group in the tables carries a **real-game check** column, `unverified` unless a
real-game source settles it. Never read crforge output as ground truth in a conclusion.

The oracle is still the fastest way to find *port* bugs: crsim was written as a tick-exact port of
crforge, so every divergence is either a port bug, a deliberate deviation, or a crforge rule that
should be re-checked against the game before porting.

## Tools

| file | what |
|---|---|
| `tools/crforge_oracle.py` | one scenario in both engines, first divergence + window, normalised per-tick dump |
| `tools/oracle_fuzz.py` | N random legal scenarios (or `--sweep`, one per card), ranked divergence table |
| `tools/oracle/OracleDriver.java` | batch driver over crforge's conformance jars (compiled into `runs/`) |
| `tools/oracle/specs/*.json` | validation scenarios: `knight_vs_knight`, `fireball_tower`, `early_play` |

## Build and run

Requirements: Java 21 on `PATH` (`java -version`), Python 3 with the repo's `src/` importable.

crforge itself is **not** built here. The oracle uses an existing build (read-only):

* jars: `%CRFORGE_LIB%`, default
  `crforge/conformance/build/install/conformance/lib` (a crforge checkout built with `./gradlew :conformance:installDist`)
  (`core-1.0-SNAPSHOT.jar`, `conformance-1.0-SNAPSHOT.jar`, jackson, aircompressor). On first use
  they are copied to `runs/crforge/lib/`.
* game tables: `%CRFORGE_TABLES%`, default `~/.crforge/tables/16.635.8` (content sha
  `062a11e0500c03cc041f123413b1ef1846b539a4`, built by crforge's `tables` module).

That build differs from the reference source (`cardauth_ab/cr_reference/crforge`) in four files
only, and only by debug `System.out.println` probes (`CardPlacement`, `CharacterEntity`,
`CharacterSpawns`, `Standard1v1Battle`: `PLACEPROBE`/`MADEPROBE`/`SPAWNPROBE2`/`PLAYUNIT`), no
logic. The driver discards everything the battle core prints. To rebuild crforge from source
instead: `./gradlew :conformance:installDist -Pcrforge.assetSource=<source>` in a crforge checkout,
then point `CRFORGE_LIB` at `conformance/build/install/conformance/lib`.

`tools/crforge_oracle.py` compiles the driver on first use (or when the `.java` is newer):

```
javac -d runs/crforge/classes -cp "runs/crforge/lib/*" tools/oracle/OracleDriver.java
```

The driver (`org.crforge.conformance.OracleDriver --tables DIR`) loads the tables once and reads
jobs from stdin, one JSON line each (`{"scenario","out","ticks","shape"}`). It runs each job
exactly as crforge's `ReplaySmokeRun.simulate` does under the terminal-aware schema (V2:
`ReplayScenario.translate` -> `ReplayBattle.build` -> `step` until `BattleMode.isOver()` or the
horizon, `ReplayBattle.checkItems` after each step), writes `SmokeObserver`'s observation per tick
plus `z`/`hz` (characters: `GridEntity.getZ()`/`getHeightOffset()`; projectiles: `getZ()`) and
`kind`, and answers one status line per job with the plays crforge ran (`match_code`, `placed`,
and the point it actually placed at). A mid-battle `UnsupportedOperationException` keeps the
partial trace (status `unsupported`).

### Commands

```
python tools/crforge_oracle.py --self-check                 # crforge vs itself + the 3 recordings
python tools/crforge_oracle.py --recording knight           # knight | real_ladder | scripted_ladder
python tools/crforge_oracle.py --spec tools/oracle/specs/knight_vs_knight.json
python tools/crforge_oracle.py --scenario some/scenario.json --ticks 2000 --keep-frames
python tools/oracle_fuzz.py -n 60 --jobs 3 --out runs/fuzz60
python tools/oracle_fuzz.py --sweep --jobs 3 --out runs/sweep
```

Options: `--window K` (ticks either side of the divergence), `--ignore a,b` (channels left out of
the first-divergence search; default `PrincessTower:state,KingTower:state`, `--ignore ''` for
none), `--raw-points` (give crsim the requested point instead of crforge's placed point),
`--keep-frames` (write both normalised traces to `<out>/<name>.normalised.json`; also disables
the early stop). Every run writes `<name>.scenario.json`, `<name>.crforge.jsonl` and
`<name>.report.json` under `--out` (default `runs/oracle`, untracked).

### Scenario spec

```json
{"name": "knight_vs_knight", "seed": 15, "words": [1, 2],
 "decks": [["Knight", "Archer", "Goblins", "Giant", "Minions", "Musketeer", "Fireball", "Arrows"], [...]],
 "card_level": 11, "tower_level": 11, "ticks": 900,
 "plays": [{"side": 0, "card": "Knight", "x": 3500, "y": 12500, "tick": 120}]}
```

`tick` is the tick a play **runs** on (crforge `t2`); its client stamp is `t = tick - 20`. The
spec becomes a crforge replay-shape scenario built on the `scripted_ladder` header (game mode
Ladder, location 15000000): deck entry `l = level - RelativeLevel - 1`, tower `sc.l =
tower_level - 1`, `hbd[i].kt = tower_level`, avatar `accountID = (hi=side, lo=words[side])`,
`rndSeed = seed`, and each play a `ct 153` command whose packed item `sel.pd` is
`cost<<28 | (deckIndex+1)<<22 | slotFlags<<19 | (l+RelativeLevel)<<10` (reproduces every `pd` of
the three recordings). Mirror (item depends on the battle) and evolution/hero slots are not
generated by specs; recordings with them run as given.

## How the two engines are lined up

**Setup.** crsim gets `Battle(decks, levels=(T,T), king_levels=(kt,kt), id_base=4999999,
card_levels=scenario_levels.card_levels(...), heroes={cards with el&2}, seed=rndSeed,
player_words=(avatar0.lo, avatar1.lo))`. With player words crsim takes the two player-data draws
and deals `draw + accountID.lo`, so frame 0 (hand, queue, rng) matches crforge with no forcing
(the old harness copied crforge's frame-0 hand into crsim; the oracle does not).

**Plays.** A play that runs on tick T is issued to `Battle.play_card` before the step that
produces observation T+1 (the convention of `tests/test_harness.py`); abilities (`ct 189`) go to
`Battle.activate_ability(cgid)` the same way. crsim has no `PlacementSearch` (it neither snaps a
point to a tile centre nor relocates a refused drop, see `tests/test_illegal_placement.py`), so
by default crsim is handed the point crforge actually placed the card at; each report lists the
moved plays and any play one engine accepted and the other refused ("PLAY MISMATCH").

**Entity ids.**

| crforge | crsim | mapping |
|---|---|---|
| towers 5000000-5000005: per side King, left Princess, right Princess (`5000000 + 3*side + {king 0, left 1, right 2}`) | towers created per side left, right, King | mapped by (side, slot) |
| characters from 5000006 in creation order | `id_base + 1 = 5000000` counter, same order | identity |
| projectiles: own id space from 4000000 | projectiles take ids from the character counter | not mapped: compared as a multiset of `(side, x, y)` |
| area effects: own ids, `kind = AreaEffectEntity` | `Battle.zones` (no id) | multiset of `(side, x, y)` |

crsim also spends character-counter ids on hits and projectiles; where that shifts a later
unit's id, the report shows `missing_in_crsim`/`extra_in_crsim` for the same row at the same tick.

**Row names.** crforge's `row` is the character data row name; crsim's is `Unit.row`
(`resolve_card_row(card)` or the hero/form override). Card names are identical in crforge's
tables and crsim's `src/clasher_new/gamedata.json` (all 142 shared ids carry the same name).

**Normalised frame** (both engines, `--keep-frames`):

```
{"tick", "rng" (unsigned 32-bit battle stream state),
 "sides": [{"elixir" (1/10000), "hand", "queue" (deck indices), "refill_ms"}] x2,
 "chars": {id: {"row","side","x","y","hp","max_hp","shield","state","z","hz"}},
 "proj": [(side,x,y)...], "area": [(side,x,y)...], "stopped"}
```

crsim characters are `Battle.units` not removed and not dead (a dead King stays, as in crforge).

**Channels.** A difference is keyed `Row:field` (`Knight:x`), `side:elixir|hand|queue|refill_ms`,
`rng`, `proj`, `area`, `missing_in_crsim:Row`, `extra_in_crsim:Row`. Two representation rules:

* tower view state: crforge 0 (idle), crsim 1, from tick 1 of every battle; ignored by default
  (still listed in the channel table of each report);
* a projectile in its first observed crforge tick may be absent in crsim (crsim creates a troop's
  or tower's shot one step later, already moved one step; positions agree from then on); crsim
  may not contradict it. Spell projectiles are created on the same step in both.

## Validation

All results: port vs crforge. Real-game check: unverified throughout.

**crforge vs itself** (`--self-check`): for `knight`, `real_ladder` and `scripted_ladder` the
driver's trace (oracle fields stripped) equals the checked-in `*.jsonl.gz` frame for frame (601,
2430, 3052 frames), two runs are byte-identical, and plain `ReplaySmokeRun` reproduces each
`*_reference.json` `trace_sha256` exactly (knight needs `--scenario-shape generated` and schema
V1; the ladders V2). So the oracle drives the same crforge that produced the recordings.

**Port vs crforge** (default ignore list):

| scenario | result | first divergence (port vs crforge) | real-game check |
|---|---|---|---|
| `--recording knight` (600 ticks) | **agree on all 601 ticks** (crforge moved the play (3500,14000) to (3499,14500); crsim given that point) | none | unverified |
| `specs/fireball_tower` (Fireball on the enemy left Princess, 300 ticks) | **agree on all 301 ticks** | none | unverified |
| `specs/knight_vs_knight` (one Knight each side) | diverge tick 145 | side-1 Knight walk: crforge (3437,19211), crsim (3427,19213); tick 144 equal | unverified |
| `specs/early_play` (Knight on tick 40) | diverge tick 41 | crforge refuses the play (match code 0x16 START_COOLDOWN, 4500 ms = 90 ticks); crsim plays it (`START_COOLDOWN_MS` is defined in `battle.py` but never checked) | unverified |
| `--recording real_ladder` | diverge tick 467 | `Tesla:state` crforge 0 / crsim 1 (idle building state); 5 plays crforge ran that crsim refused (Miner on the enemy side x2, LavaHound, Barbarians, Phoenix: placement rule and cascade) | unverified |
| `--recording scripted_ladder` | diverge tick 210 | `MegaMinionHero`/`Minion` positions (first air move after deploy); then TombstoneHero form split at 211; 4 plays crsim refused (Miner x2, Tombstone, Minions) | unverified |

Without the default ignore, every battle diverges at tick 1 on `PrincessTower:state` (0 vs 1).
With `--raw-points`, the Knight recording diverges at tick 221 (crsim puts the Knight at the
requested (3500,14000); crforge snaps it to (3499,14500)): the port has no `PlacementSearch`.

## Fuzz run

`python tools/oracle_fuzz.py -n 60 --jobs 3 --out runs/fuzz60` (seed 20261130, 60
scenarios, 1200 ticks each, both decks random from 138 cards both engines carry: the 141 shared
cards minus Mirror, MergeMaiden (variant card) and SuperMiniPekka (crforge refuses it mid-battle);
at most two champions a deck; plays from tick 110, every 10-120 ticks, chosen by a crsim planner
from hand and elixir; 493 s on 3 workers). All 60 completed in crforge; **0 of 60 agree to the
end**. Groups below are each scenario's first divergence (default ignore list), ranked; the
"trigger" column is the play that ran just before. **Port vs crforge; real-game check
unverified for every row** - before porting any crforge rule to fix a row, confirm the rule
against the game.

| # | mechanic | first-divergence channel | n | trigger (examples) | what differs | real-game check |
|---|---|---|---|---|---|---|
| 1 | projectile | `proj` (rolling log) | 7 | Log, BarbLog (fuzz007/010/011/018/031/032/034/051) | rolling projectile's first position: crforge y=11860 (side 0) / 20140 (side 1), crsim 14700 / 17300 | unverified |
| 2 | projectile | `proj` (other) | 3 | MergeMaiden_Mounted shot (fuzz012), RoyalDelivery (fuzz056) | crsim projectile position / a RoyalDelivery projectile crforge does not have | unverified |
| 3 | damage | `PrincessTower:hp` | 5 | Zap (fuzz027/038: 3004 vs 2994), Lightning (fuzz058: 3052 vs 2545), Poison (fuzz042), Rocket (fuzz015) | spell damage to crown towers | unverified |
| 4 | entity id allocation | `id_shift:<Row>` | 5 | a spell/projectile played just before a troop: GoblinPartyRocket, Rocket, GoblinBarrel, Poison, Snowball (fuzz003/009/013/022/023) | crsim spends a character id on the spell's projectile; crforge keeps projectiles in their own id space, so the next unit's id is +1 in crsim | unverified |
| 5 | state machine | `<Building>:state` | 5 | Tesla, Cannon, BombTower x2, Xbow | idle building view state crforge 0, crsim 1 (same as the towers) | unverified |
| 6 | area effect | `area` | 3 | GoblinCurse x2, GlobalClone (fuzz026/037/052) | crforge creates area-effect entities crsim does not model as zones | unverified |
| 7 | random stream | `rng` | 3 | Arrows x2 (fuzz008/036), Princess (fuzz001) | crsim draws the battle stream a different number of times (Arrows' wave jitter; Princess) | unverified |
| 8 | damage | `KingTower:hp` | 2 | Tornado (fuzz024/030): 4824 vs 4801 | Tornado's king activation / damage | unverified |
| 9 | spawn | `missing_in_crsim:RageBottle` | 2 | Rage (fuzz006/033) | crforge has a RageBottle character at the drop; crsim none | unverified |
| 10 | hand cycle | `side:hand` at tick 0 | 2 | Elixir Collector in the deck (fuzz017/047) | crsim ignores the row's `OmitFromStartingHand` for "Elixir Collector" | unverified |
| 11 | movement | `RoyalHog:position` | 2 | RoyalHogs (fuzz043/054) | formation: crforge x 4714/1714, crsim 6499/3499 | unverified |
| 12 | movement | `GoblinDrillDig:position` | 2 | GoblinDrill (fuzz048/049) | tunnel path: crforge 8485, crsim 6000 | unverified |
| 13 | movement | `Barbarian:position` | 2 | Barbarians near the map edge (fuzz021: y 440 vs 1000), Zap knock (fuzz002) | edge clamp of a formation; Zap pushback | unverified |
| 14 | row identity | `Row:row` | 4 | GoblinGang (Goblin_Stab vs Goblin), RamRider (RamRider vs Ram), GoblinGiant (SpearGoblinGiant vs GoblinGiant), Goblinstein (`goblinstein` vs `Goblinstein`) | crsim names the unit by another row | unverified |
| 15 | spawn | `missing_in_crsim:HealSpirit` | 1 | Heal (fuzz039) | crforge plays Heal as a HealSpirit character | unverified |
| 16 | elixir / legality | `side:elixir`, `crforge refused:DarkMagic` | 2 | DarkMagic (fuzz020, fuzz055) | crsim charges DarkMagic differently (crforge 3.26 vs crsim 5.26; another play crforge refuses for elixir) | unverified |
| 17 | movement (single) | Skeleton, Minion, Golem, GoblinDemolisher, Miner, BattleRam, Recruit_Chess | 7 | Tombstone, MinionHorde, Golem, GoblinDemolisher, Miner, BattleRam, RoyalRecruits_Chess | per-unit walk / deploy position (RoyalRecruits_Chess: crforge 17750, crsim 9470, full-lane deploy) | unverified |
| 18 | damage (single) | `IceSpirits:hp` | 1 | IceSpirits (fuzz014): 215 vs 230 | damage taken | unverified |
| 19 | tower moved | `PrincessTower:position` | 1 | MiniPekka/Wizard (fuzz041): 3500 vs 3484 | crsim lets a crown tower be pushed | unverified |
| 20 | spawn (extra) | `extra_in_crsim:SantaPresent` | 1 | SuperHogRider (fuzz059) | crsim spawns a SantaPresent crforge does not | unverified |

Channel prevalence (any tick, cascades included) in the same run: `proj` 50/60,
`PrincessTower:hp` 38, `area` 35, `PrincessTower:x/y` 23 (towers pushed in crsim), Bat 12,
Skeleton 10-13, `rng` 7.

### Per-card sweep

`python tools/oracle_fuzz.py --sweep --jobs 3 --out runs/sweep` plays each of 139 cards
once (side 0) against one Knight (side 1); 278 s. 0 agree: 37 cards first diverge on
`Knight:position` - the side-1 Knight walk of `knight_vs_knight`, the largest single root cause -
then `proj` 25, `id_shift:Knight` 9 (Arrows, BarbLog, Fireball ... the spell's projectile id), `area`
6 (BattleHealer, Clone, Earthquake ...), `PrincessTower:hp` 4 (Freeze, Lightning, Poison ...),
then one-card groups. crforge itself refuses GlobalLightning, SuperArcher and SuperEliteArcher
mid-battle (unmodelled area effect / projectile columns). `--sweep --solo` (no opposing Knight)
removes the side-1 walk from the picture; rerun it once that walk is fixed.

### Work queue (port vs crforge, each to be confirmed against the real game first)

1. Side-1 troop walk (knight_vs_knight tick 145; masks 37 sweep cards).
2. Rolling projectile start (Log/BarbLog), spell tower damage (Zap/Lightning/Poison/Rocket),
   Tornado king damage.
3. Projectile ids: crsim should not spend character ids on projectiles (crforge 4000000+ space).
4. Idle building/tower view state 0 vs 1; crown towers pushable in crsim.
5. Missing entities: RageBottle, HealSpirit, GoblinCurse/Clone area effects, row names
   (Goblin_Stab, RamRider, SpearGoblinGiant, goblinstein).
6. Battle start cooldown gate (90 ticks), `OmitFromStartingHand` for Elixir Collector,
   DarkMagic cost, PlacementSearch (snap/relocation, enemy-side Miner/Drill).
7. Formation/deploy: RoyalHogs, RoyalRecruits(_Chess) full-lane, Barbarians edge clamp,
   GoblinDrill tunnel.
8. Random-stream draws (Arrows, Princess).
