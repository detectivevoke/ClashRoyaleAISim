# Training environment (`crsim.env`)

`src/crsim/env.py` is a Gymnasium-style environment over the ported crsim battle.
The learner plays one team, and a pluggable opponent policy plays the other. It
does not change any engine file. It drives `Battle` through a `bridge.Bridge` and
encodes `Bridge.snapshot()`. It is tested by `src/crsim/tests/test_env.py`.

```python
import sys; sys.path.insert(0, "src")
from crsim.battle import HOG_CYCLE_2_8
from crsim.env import CrsimEnv, RewardConfig, ScriptedCycleBot

deck = ("GoldenKnight", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon", "Fireball", "Log")
env = CrsimEnv(decks=(deck, HOG_CYCLE_2_8), levels=(11, 11), card_levels=({"Knight": 13}, {}),
               tower_troops=("Dagger Duchess", "cannoneer-tower"), tower_levels=(11, 11),
               opponent="cycle", frame_skip=5, agent_team="random",
               max_ticks=600,                     # truncate at 30 s for this example
               reward=RewardConfig(win=1, loss=-1, crown=0.25, tower_damage=0.5))
obs, info = env.reset(seed=0)
done = False
while not done:
    mask = env.action_masks()                 # or obs["action_mask"] / info["action_mask"]
    action = env.action_space.sample(mask)    # replace with your policy
    obs, reward, terminated, truncated, info = env.step(action)
    done = terminated or truncated
assert truncated and info["tick"] == 600 and info["illegal_action"] is False
print(info["outcome"], info["crowns"])        # 1 win / 0 draw / -1 loss (None: unfinished), (mine, theirs)
```

`decks`, `levels`, `king_levels`, `card_levels`, `tower_troops` and
`tower_levels` are passed to the `Bridge` each `reset()` builds (see
`docs/API.md` "Construction"); the default deck is the 2.8 Hog Cycle. The env
builds its bridge with `start_cooldown=False`, so both sides may play from tick
0; the mask honours the lock whenever the battle has it on (every slot masked
until tick 90). `CrsimEnv` takes no `slot_flags` or `heroes` yet: an episode
plays no evolutions, and a champion's ability is not an action (champions still
fight).

The env works with and without `gymnasium`:

- **With `gymnasium`:** `CrsimEnv` subclasses `gymnasium.Env` and its spaces are
  `gymnasium.spaces`. `crsim.env.register()` registers `crsim/Crsim-v0`.
- **Without it:** the module provides duck-typed `Discrete`, `Box` and `Dict`
  spaces with `n`, `shape`, `dtype`, `sample(mask)`, `contains` and `seed`. Only
  `numpy` is required. Some Python installs do not have
  gymnasium installed, so the tests run on the fallback.

`action_masks()` follows the sb3-contrib `MaskablePPO` convention.

## Action space

`Discrete(1 + 4 * n_tiles)`:

- `0` is the no-op.
- `1 + slot * n_tiles + tile` plays hand slot `slot` (0..3) on tile
  `tile = row * cols + col`.

With the default `tile_size=1000` the grid is the client's 18 x 32 tiles, so
`n_tiles` is 576 and there are 2305 actions. With `tile_size=500` it is the
engine's 36 x 64 cells. A play lands on the tile centre.

Tiles are in the learner's perspective: row 0 is its own back row. Team 1's view
is the board rotated 180 degrees, so `(x, y)` becomes `(18000 - x, 32000 - y)`.
One policy can therefore play either side. Two helpers convert actions:

- `env.encode_action(slot, col, row)` builds an action.
- `env.decode_action(a, team)` returns `(slot, tile, game_x, game_y)`.

**Mask.** The mask is exactly the gates in `Battle.play_card`:

- `Battle.can_play`: the card is in the slot and there is enough whole elixir.
- `Battle.play_cost` for the Mirror. The Mirror is refused when there is nothing
  to repeat. Its placement follows the repeated card.
- Placement: the card's deploy mask from `src/crsim/deploy_mask.py`, the same
  rule `Battle.play_card` places every card with (`deploy_mask.place`; see
  `docs/DEPLOY_MASK.md`). Troops and buildings are held to their own half by the
  enemy towers' no-deploy boxes, and the pocket in front of a fallen princess
  tower opens. Every building's footprint is closed. Water and map edges are
  refused. Cards that may deploy on the enemy side (Miner, Goblin Drill, most
  spells) are not held by the enemy boxes. Heal and Royal Delivery are own-side
  only. A Mirror is placed as the card it repeats.

**Strict placement (a decision).** The engine is lenient. `deploy_mask.place`
accepts a drop on an illegal tile and pulls it to the nearest legal tile within
30 rings. For example, a Knight aimed at the enemy half lands on the river edge of the
learner's own half. The real client does not allow such a drop at all. So the
env masks a tile **in** only when the play lands on that very 1000-unit tile:
the search's ring 0 is legal (`deploy_mask.landing_tiles`). The only movement
allowed is inside the tile, from the symmetric snap (1 unit) or a building's
even-footprint snap to the tile corner. Any tile the engine would refuse or
relocate is masked **out**. The env therefore never issues a play that the
engine relocates, and an action always means "this card on this tile". At
`tile_size=500`, a cell is legal when its 1000-unit tile is legal. The play then
lands on that tile's snapped point, up to 250 units away.

**Speed.** Masks are cached at two levels. `action_masks()` memoises per team
until the next `step`. The per-card landing tiles are cached in a process-wide
cache keyed by map, team, tile size, the card's placement signature (the
`DeployRules` fields the landing reads, so troops placed alike share entries)
and **one board entity**. Board entities are alive towers and buildings,
including queued ones. Each entity only closes tiles, so a card's landing tiles
on a board are the AND of its per-entity entries. After the first few plays, a
mask is a few numpy ANDs. `exact_mask=True` calls `deploy_mask.place` for every
tile instead. It is slow and serves as the reference in the tests.

The strict rule is the module function `crsim.env.landing_tiles(battle, team,
card)`. It returns one bool per 1000-unit tile in game coordinates. `crsim.battle_state.BattleState.legal_tiles(player, card)` is `landing_tiles` in the
player's own view. Before this change,
it used the card-blind `can_place_troop`. That rule kept the pocket closed,
masked the Miner and Goblin Drill out of the enemy half, and differed at the
own King. `BattleState.can_place_troop` also takes an optional card, for the
lenient engine verdict.

**Battle-start lock.** The real game refuses every play for the first 4.5 s of
a battle while elixir keeps filling (client global
`LOGIC_BATTLE_START_COOLDOWN` = 4500; docs/MATCH_RULES.md M8). `CrsimEnv`
builds its `Bridge` with `start_cooldown=True` by default, so for both sides
the mask is the no-op only until tick 90 (`crsim.env.START_LOCK_TICKS`; 18
steps at `frame_skip=5`). Elixir is 6 at tick 0 and 7 whole at the first legal
play, which lands at 4500 ms. A card action inside the lock is a flagged
no-op (it raises with `strict=True`). `CrsimEnv(start_cooldown=False)` is an
explicit opt-out for unit tests that need a tick-0 play; never train with it.
`crsim.env.start_locked(battle)` is the shared test (`BridgeEncoder` and the
mask use it). Pinned by `test_env.RealGameRulesTest`.

**Simultaneous plays.** Both sides decide from the same board. The learner's
play is applied first. If it changed the board (a queued building), the
opponent's action is checked again on the new board. If it is no longer legal,
it is skipped and counted in `env.stats["opponent_preempted"]`.

**Masked-out actions.** A masked-out action is a no-op and sets
`info["illegal_action"]`. With `strict=True` it raises instead, and a play the
mask allowed but the engine refused also raises. The tests run with `strict=True`.

## Observation

The observation is a dict of fixed-size arrays, all in the learner's
perspective. `flat_obs=True` returns `flatten_observation(obs)`, a float32 vector
of length `flat_size(max_units)` that leaves out the mask.

| key | shape / dtype | content |
|---|---|---|
| `units` | `(max_units, 11)` f32 | `present, enemy, x/18000, y/32000, hp_fraction, hp/5000, air, building, deploying, level/16, evolved` (an evolved body looks different on the board, for either team). Towers are excluded and appear under `towers`. |
| `unit_cards` | `(max_units,)` i64 | card-vocabulary id of each unit's row |
| `towers` | `(6, 3)` f32 | rows: own left, own right, own king, then enemy left, right, king (left/right as the learner sees them). Columns: `alive, hp_fraction, hp/5000`. |
| `hand` | `(5,)` i64 | vocabulary ids of the 4 slots (0 = empty slot), then the next card |
| `hand_info` | `(4, 6)` f32 | `cost/10` (the Mirror's real cost), `playable` (any legal tile), `empty`, then the evolution readiness the client shows on a card in an evolution slot: `evo_slot` (the badge), `evo_progress` (cycle pips filled: count / `DarkElixirCost`), `evo_ready` (evolved art: the next play is evolved). A card also in the hero slot shows none (it always plays as its hero). All 0 in a battle without evolution flags |
| `scalars` | `(11,)` f32 | `elixir/10` (the HUD numeral, whole elixir, by default; `elixir_obs="exact"` adds the bar fraction from the 1/10000 counter), `opponent_elixir/10` (0 unless `observe_opponent_elixir`, which the real client hides), `tick/3600`, `overtime`, `phase1`, `phase2`, `phase3` (elixir rate one-hot), `crowns/3`, `opponent_crowns/3`, `next_card_cost/10`, `refill_cooldown/2000ms`, `next_card_evo_ready` (the preview shows the evolved art) |
| `action_mask` | `(n_actions,)` i8 | the mask above |

`CARD_VOCAB` is the list of row names, where 0 is `<empty>` and 1 is
`<unknown>`. `card_index(name)` looks up an id. The ids are stable while the
generated card tables are unchanged.

`units` lists the snapshot's units in creation order. If there are more than
`max_units` (default 64), the newest are dropped and `info["units_dropped"]`
counts them.

Projectiles in flight, spell zones and the opponent's hand are not in the
observation.

## Real-game fidelity (audit 2026-12-01)

The env is meant to train on the real game. What it does, checked against the
real client:

| item | real game | env | status |
|---|---|---|---|
| Battle-start lock | no play for 4.5 s, elixir fills (M8) | on by default, mask no-op only until tick 90 | fixed (was off in the env) |
| Starting elixir | 6 (M7) | 6 (`DEFAULT_TIMELINE`) | match |
| Elixir shown | a whole-elixir numeral plus a filling bar; the live HUD reader (`NumberDetector`) returns the numeral | `elixir_obs="hud"` (default): the whole elixir; `"exact"`: plus the bar fraction | fixed (was the exact 1/10000 value, which the live loop never supplies) |
| Own hand | 4 slots plus the next card | `hand` (5 ids), `hand_info`, `next_card_cost` | match |
| Own deeper cycle | not shown | not in the observation | match |
| Opponent hand, cycle order | hidden | not in the observation; `PolicyContext` reads only the policy's own hand | match, pinned (`test_the_observation_hides_the_opponents_hand_queue_and_elixir` re-deals the opponent and asserts every array unchanged) |
| Opponent elixir | hidden | 0 unless `observe_opponent_elixir=True` (a cheat, off by default) | match |
| Card levels | tournament standard 11; ladder levels 9-16 differ per player | every card and tower 11 by default (`Battle`); `sampler` levels `"tournament"` (all 11) or `"ladder"` (king 11-16, cards 0-2 below, opponent king within 1); unit `level` is observed | match (sampled per episode) |
| Decks | any 8 cards | 2.8 Hog Cycle both sides by default, `decks=` for others; `sampler` draws each side's deck independently from 30 meta decks (`crsim.rl.decks.META_DECKS`, with source and date) and/or random legal decks | match (sampled per episode) |
| Tower troop | each player picks (Princess, Cannoneer, Dagger Duchess, Royal Chef) | Princess by default; `tower_troops=` / `tower_levels=`; `sampler` tower troops `"random"` or a list, per side | match (sampled per episode) |
| Evolution slots | Evo + Hero + Wild slot since 2026-03-16: at most 2 evolutions, evolutions + champions <= 3 | `slot_flags=` (fixed) or the sampler's decks carry their evolution flags into `Battle(slot_flags=...)`; readiness is in `hand_info` / `next_card_evo_ready`, evolved bodies in `units` | match. Hero slots are not sampled: `Battle(heroes=...)` is one set for both sides |

The same lock applies to the legacy `CREnv` (below) and to the vision
observers (`crsim.rl.obs.BridgeEncoder`, `vision/harness/policy_obs.py`).
`vision/harness/closed_loop.py` runs with the lock by default; its selftest
keeps the pre-lock seed-11 game its first pins were measured on
(`start_cooldown=False`) and pins the lock-on games too. With the lock the same
seeds play other games, in which the spawn gate used to miss or double a few
plays (seed 11 recall 0.9 / precision 0.75, seeds 3 and 13 precision 0.83 /
0.85): a body the fold had lost while the real one was still on screen was
logged again. Since 2026-12-02 such a body is an orphan of its old pairing
(`spawn.SpawnGate(explained=...)`), and seeds 3, 5, 7, 11 and 13 are exact.

## Reward (`RewardConfig`)

Every term is from the learner's side. Set a weight to 0 to switch its term off.

| field | default | paid |
|---|---|---|
| `win` / `loss` / `draw` | 1 / -1 / 0 | on the terminal step, from `Battle.winner` (`None` is a draw) |
| `crown` | 0.25 | per crown taken, minus per crown lost |
| `tower_damage` | 0.5 | crown-tower HP fraction dealt minus taken, summed over the 3 + 3 towers (one whole tower is 1.0) |
| `elixir_waste` | 0 | per whole elixir leaked at the cap (`MatchSide.wasted`) |

## Opponents

`opponent=` takes any of these:

- `"random"`: `RandomPolicy`, uniform over the legal actions, with an optional
  `noop_prob`.
- `"noop"`: never plays.
- `"cycle"`: `ScriptedCycleBot`. It defends troops that cross into its half with
  its cheapest card, and at 8 or more elixir it pushes the lane whose enemy
  princess tower is weaker.
- A `Policy` subclass with `reset(seed)` and `act(obs, mask, ctx)`.
- A plain callable `f(obs, mask) -> action`, for example a frozen copy of the
  learner for self-play.

The opponent receives its own observation and mask, from its own perspective.
`ctx` (`PolicyContext`) gives the tile geometry and `is_spell_slot(slot)`.

Both sides decide on the same tick from the same board. The opponent's
observation is taken before the learner's play is applied.

## Episodes, seeding and frame skip

- **`frame_skip`** (default 5) is the number of 50 ms engine ticks per `step`,
  so 5 means 4 decisions per second. The loop stops early on the tick the match
  ends.
- **Termination.** `terminated` follows the engine's own end: a king falls,
  3 crowns, unequal crowns at 180 s, unequal crowns at 300 s, or the end of the
  tiebreaker drain. `truncated` is set only at `max_ticks` (default 7200, which
  is 360 s).
- **Seeding.** `reset(seed=s)` seeds one `numpy` generator. That generator draws
  the battle seed (and so the deal), the learner's side when
  `agent_team="random"`, and the opponent policy's seed. The same seed and the
  same actions reproduce every observation and reward bit for bit
  (`DeterminismTest`). `info["battle_seed"]` records the battle seed.
- **Reset.** A reset builds a fresh `Bridge`, about 3.5 ms. A deep copy of a
  template battle costs the same, so no pool is kept.
- **Event bus.** The env steps `bridge.battle` directly rather than through
  `Bridge.step`, because the bridge's per-step event diff about doubles the cost
  of an empty tick. `bridge.drain_events()` is therefore not fed during an
  episode. `env.bridge.snapshot()` and `env.bridge.fork()` work as usual, for
  example for search or for checking a state.

## Match setups (`sampler`)

`CrsimEnv(sampler=...)` takes a `crsim.rl.decks.EpisodeSampler` (or a deck-mode
string, or a dict of its fields) and draws each episode's match setup, each side
independently (`opponent_decks` may name another pool):

| field | values | what |
|---|---|---|
| `decks` | `fixed`, `meta`, `random`, `mixed` (`meta_prob`) | `META_DECKS`: 30 current-meta archetypes with their evolution cards, each with `source` and `date`; `random_deck`: 8 catalogue cards, at most 2 champions, 0-2 evolutions (evolutions + champions <= 3, the Evo + Hero + Wild slot rule) |
| `levels` | `fixed`, `tournament`, `ladder` | all 11; or king 11-16 (weighted), cards 0-2 below, tower troop clamped to its rarity, the opponent's king within 1 |
| `tower_troops` | `fixed`, `princess`, `random`, a list | uniform over the four selections, or over the list |
| `evolutions` | bool | False drops every evolution flag |

The sampler draws from its own generator, seeded from the episode's battle
seed, so the episode stream (battle seed, side, opponent seed) is the same with
or without it, and a run is still a pure function of its seed. With
`sampler=None` (the default) nothing extra is drawn or computed: the observation
is bit-identical to the pre-sampler env in its old columns and 0 in the
evolution columns, and the evolution columns cost nothing (they are read only
when the battle has an evolution flag or an evolved body). `info["deck_names"]`
names (learner's, opponent's) deck; `vec_env` puts it in each episode's `final`.
`python -m crsim.rl.ppo --decks mixed --levels ladder --tower-troops random`
trains on sampled setups.

The vision adapter takes the HUD's evolution pips: `BridgeEncoder.encode(...,
evo=[p0, p1, p2, p3, p_next])`, each `None` (no badge) or the fraction of pips
filled (1.0 = ready), and `LiveObserver.observe(..., evo=...)` passes it on. The
fold injects plays without counting cycles, so without `evo` the engine's counts
are right only for plays it made itself. `crsim.rl.obs.hud_evo(bridge)` gives an
exact HUD's readings; `test_rl_decks.VisionParityTest` checks the encoder with
exact HUD readings equals the env over a sampled episode.

Old checkpoints do not load: the observation grew by one unit column, three
hand columns and one scalar (`feat` 681 -> 758 at 64 units).

**Opponent model** (2026-12-02). Three more keys come from
`env.OpponentTracker`, which reads only `Battle.plays` (every play's time, side,
card and point, what the screen shows) and the clock: `opp_cards` (8 vocab ids,
the opponent's distinct cards in order of first play), `opp_info` (8 x 4:
`OPP_INFO_FEATURES` = seen, plays since its last play / 8, maybe in hand (4+ plays
since: a played card sits at the back of the 4-card queue), seconds since / 30)
and `opp_scalars` (`OPP_SCALAR_FEATURES` = the elixir estimate / 10: start 6, the
public 1x/2x/3x regeneration, cap 10, minus every visible play's cost; cards seen
/ 8). It never reads the opponent's elixir, hand or queue (R2 stays PASS). Packed,
`feat` is 758 -> 792 and `cards` 69 -> 77; `flat_obs` is unchanged. Checkpoints now
store the card vocabulary (`config["vocab"]`) and `ppo.load_policy` remaps the card
embedding by name, since new card data reorders the sorted vocabulary.

## Throughput (a desktop CPU, Python 3.14, one process)

Measured with
`python -m unittest test_env.ThroughputBenchmark` (or `python -m crsim.env`
from `src`), random vs random, `frame_skip=5`, full 180 s episode:

| measure | value |
|---|---|
| env steps/s | 80-110 (varies with load on the shared 16 cores) |
| engine ticks/s | 400-550 (20-27x real time) |
| reset | 3.6-5 ms |

About 97% of the time is in `Battle.step`: targeting, movement and routing. The
env's encoding and masking are about 3%. Throughput scales with `frame_skip`
and with the number of processes. Run one env per core, for example with
gymnasium's `AsyncVectorEnv` or SB3's `SubprocVecEnv`. The engine holds no
global state that changes between envs.

