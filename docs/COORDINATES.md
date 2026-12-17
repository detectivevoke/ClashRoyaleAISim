# crsim coordinates and timebase

Status: measured from `src/crsim` on 2026-11-30 with short scripts that import the
engine (not copied from prose), and pinned by
`src/crsim/tests/test_coordinates.py`, `test_formation_rules.py`,
`test_spawn_placement_all.py`, `test_area_geometry.py` and
`test_graveyard_bombs.py`. This answers §4.1 and §4.2 of
the development notes.

**Contract in one paragraph.** crsim's arena is **18 x 32 tiles** of **1000 game
units**, stored as **36 x 64 routing cells** of 500 units: **18000 x 32000 game
units**. `y = 0` is side 0's back row; side 1 is the 180-degree image of side 0.
The river is the band `y = 15000..17000` (`[15000, 17000)`, centre **16000**), and
the two bridge centres are `x = 3500` and `x = 14500` at `y = 16000`. One tick is **50 ms** and
`time_ms = tick * 50`, always; seconds convert to ticks by multiplying by 20 (see
§1). The perception frame is also 18 x 32 with the river at its midpoint, so
**there is no grid rescale** between the two: only a pixel-rectangle map plus the
side-1 rotation. Do **not** use the 18 x 34 reference-engine row from §4.2 as
crsim geometry.

Formation geometry is measured in §4: a deploy point is the formation centre,
the ring radius falls back to the first child's collision radius when the row
publishes none, then widens by `577 / (sine1024(90 / primaryCount) * 1000 / 1024)`;
seven slots put one body on the point and six on a ring, eight or more spiral;
the lane mirror negates width, side 0 negates length, ground formations clamp
into the point's open column, and every child is held 250 units inside the arena.
Spell geometry is in §5: area spells use a surface-to-surface disc
(`distance < radius + victim collision radius`), The Log rolls a rectangular
**3900 across x 1200 along** corridor for 10100 units, and Graveyard-family
spawns land on a **3000..4000** annulus.

---

## 1. One timebase (§4.1)

### The conversion

```
time_ms = tick * TICK_MS          # TICK_MS = 50, exactly
tick    = time_ms // TICK_MS      # only meaningful when time_ms is a multiple of 50
seconds -> ticks:  ticks = seconds * 20
seconds -> ms:     ms    = seconds * 1000
```

- 50 ms per tick, **20 ticks per second**. There is no 10/s tick rate in crsim.
- `Battle.step` advances the integer `tick` by exactly one; `time_ms` is
  recomputed from it after every step (`self.time_ms = self.tick * TICK_MS` in
  `battle.py`), so the two clocks cannot accumulate drift.
- `Battle.step(dt=1 / 20, continue_after_end=False)` accepts a seconds argument
  and **ignores it**. Passing `dt=0.5` still advances 50 ms. Do not treat `dt` as
  a clock. `battle_state.py`'s legacy wrapper is the only caller that consumes
  seconds: it keeps an accumulator and steps whole `TICK_SECONDS` (0.05 s).
- The seconds-to-ticks rule is therefore **multiply the published duration in
  seconds by 20**. The engine does not round: a duration that is not a multiple
  of 0.05 s must be converted by the caller (ms by 1000, then integer division
  by 50). Do not feed a fractional tick into `Battle`.
- Seconds exist in only two places: the `battle_state.py` compatibility API
  (`TICK_SECONDS = 0.05`, `self.time = tick * TICK_SECONDS`) and the timeline
  data rows, whose lengths are written in seconds and multiplied by 1000 at load.
- The real game's `attackCooldown` is published in seconds at **10/s** (Knight
  12 ticks / 1.2 s). crsim stores the same interval as **milliseconds**
  (`hit_speed = 1200`) and divides by 50 to count its own 20/s steps. The
  10/s number is a *publication* convention, never a step size.

### Every conversion site in `src/crsim`

`TICK_MS` is defined three times (battle, movement, targeting) and the same 50 ms
value is also hard-coded in the timeline, match-side elixir and lifetime decay.
All of them currently agree; the last subsection lists what a rate change would
break.

Line numbers are deliberately not quoted: `battle.py` is edited concurrently in
this working tree and moved by hundreds of lines while this document was being
verified. Every row instead names the file and quotes the code, so `grep -n` can
re-find it.

| File | Code | What it does |
|---|---|---|
| `battle.py` | `TICK_MS = 50` | the canonical constant |
| `battle.py` | `def step(self, dt=1 / 20, continue_after_end=False)` | seconds-shaped argument, ignored |
| `battle.py` | `self.time_ms = self.tick * TICK_MS` | **the conversion**, before and after each step |
| `battle.py` | `entity.pending_damage_duration_ms = max(0, entity.pending_damage_duration_ms - TICK_MS)` | per-tick ms countdown (three sites) |
| `battle.py` | `unit.wait_countdown = max(0, unit.wait_countdown - TICK_MS)` | deploy wait (ms) |
| `battle.py` | `unit.activation_delay_ms = max(0, unit.activation_delay_ms - TICK_MS)` | king activation (ms) |
| `battle.py` | `unit.spawn_elapsed += TICK_MS` | spawner interval (ms) |
| `battle.py` | `unit.deploy_countdown = max(0, unit.deploy_countdown - TICK_MS)` | deploy state (ms) |
| `battle.py` | `entity.delay += TICK_MS` | entity age (ms) |
| `battle.py` | `unit.target.attack_block_timer_ms = max(..., TICK_MS)` | stun lock (ms) |
| `battle.py` | `self.buff_period = frequency or ... or TICK_MS` | default zone tick (ms) |
| `battle.py` | `king.activation_delay_ms = 3300 + TICK_MS`, `+= TICK_MS` | king wake (ms) |
| `movement.py` | `TICK_MS = 50` | second definition, not imported |
| `movement.py` | `increment = TICK_MS`; `component.move_time_ms += increment` | movement clock (ms) |
| `movement.py` | `div_or_zero(component.dash_time_ms, TICK_MS)` | dash guard in ticks |
| `movement.py` | `component.dash_time_ms -= TICK_MS` | dash clock (ms) |
| `targeting.py` | `TICK_MS = 50` | third definition, not imported |
| `targeting.py` | `base = TICK_MS` | attack timer base (ms) |
| `targeting.py` | `attack_start_delay_ms = max(..., TICK_MS) - TICK_MS` | start delay (ms) |
| `targeting.py` | `scale_time_step(TICK_MS)` | the attack-step unit |
| `targeting.py` | `step = TICK_MS` | hit timer step (ms) |
| `targeting.py` | `attack_timer_ms % cfg.hit_speed > TICK_MS` | mid-hit test |
| `targeting.py` | `target_lost_timer_ms += TICK_MS` | retarget timer (ms) |
| `targeting.py` | `attack_timer_ms % hit_speed > TICK_MS` | mid-hit test (two sites) |
| `targeting.py` | `hit_in_progress = attack_timer_ms % hit_speed > TICK_MS` | hit state |
| `targeting.py` | `burst_delay_timer_ms = TICK_MS` | burst delay (ms) |
| `targeting.py` | `burst_progress_ms = TICK_MS` | burst progress (ms) |
| `targeting.py` | `next_ = burst_delay_timer_ms + TICK_MS` | burst clock (ms) |
| `timeline.py` | `sorted(time * 1000 for time in row.event_times)` | timeline seconds -> ms |
| `timeline.py` | `section_lengths[...] * 1000` | seconds -> ms |
| `timeline.py` | `rate_lengths[...] * 1000` | seconds -> ms |
| `timeline.py` | `cooldown_lengths[...] * 1000` | seconds -> ms |
| `timeline.py` | `ms = tick * 50` | **hard-coded 50**, not `TICK_MS` |
| `timeline.py` | `delta = ms - self.time_ms` | ms delta for timeline counters |
| `match_side.py` | `max(production_stop_ms, 50) - 50` | elixir-stop 50 ms step |
| `match_side.py` | `max_mana * 500000 // full_bar_ms` | elixir per tick; `500000 = 10000 * 50` |
| `hit_points.py` | `div(div(i32(maximum * 100000), life_time_ms), 20)` | lifetime decay per tick, assumes 20/s |
| `battle_state.py` | `TICK_SECONDS = 0.05` | seconds-side constant |
| `battle_state.py` | `self.time = self.battle.tick * TICK_SECONDS` | ticks -> seconds (legacy API) |
| `battle_state.py` | `def step(self, dt=0.05)` | legacy seconds step |
| `battle_state.py` | `while self._accumulator >= TICK_SECONDS - 1e-9` | seconds -> whole ticks |
| `battle_state.py` | `int(position.x * 1000)`, `int(delay * 1000)` | tiles -> units, s -> ms |
| `battle_state.py` | `unit.entity.x / 1000.0` | units -> tiles |
| `battle_state.py` | `when_ms / 1000.0`, `x / 1000.0` | ms -> s, units -> tiles |
| `battle_state.py` | `row = int(position.y * 2)`, `col = int(position.x * 2)` | tiles -> 500-unit routing cells (a second river description; see §2) |

`entity.py` and `movement.py` document "50 per tick at 20 ticks per second" in
docstrings but contain no arithmetic of their own.

### What a rate change would break

- `battle.time_ms`, `movement.TICK_MS` and `targeting.TICK_MS` are independent
  constants; changing one leaves the other two at 50 and the battle desynchronises
  between systems.
- `timeline.advance` and `MatchSide._regenerate` contain the value 50 as a
  literal; `HitPoints.decay_step_of` contains the rate as the divisor 20. These
  three would not follow a new `TICK_MS`.
- `test_coordinates.py` pins `TICK_MS == 50`, `time_ms == tick * 50` and
  `1000 // TICK_MS == 20`, so the *battle* clock and the published constant are
  caught. It does not by itself catch the three duplicate definitions; a grep for
  the rows above is the audit.

---

## 2. One geometry (§4.2)

### Measured crsim values

Source: `tilemap.py` (`CELL_UNITS = 500`, `standard_1v1()`), `_tilemap_data.py`
(`TILEMAP_WIDTH = 36`, `TILEMAP_HEIGHT = 64`), `battle.py` (`WIDTH = 36`,
`HEIGHT = 64`, `TOWER_POSITIONS`). Re-measured by importing those objects and
walking the published cell words; no value below is copied from the requirement
doc.

| Property | Routing cells (500 u) | Tiles (1000 u) | Game units |
|---|---|---|---|
| Arena size | 36 x 64 | **18 x 32** | **18000 x 32000** |
| Origin | row 0 / col 0 | (0, 0) | side 0's back-left corner |
| River band | rows **30-33** | rows 15-16, centre **16.0** | y **15000-17000**, centre **16000** |
| Left bridge deck | cols **5-8**, centre 7.0 | x 2.5-4.5, centre **3.5** | x **2500-4500**, centre **3500** |
| Right bridge deck | cols **27-30**, centre 29.0 | x 13.5-15.5, centre **14.5** | x **13500-15500**, centre **14500** |
| Side 0 king | (18, 6) | (9, 3) | (9000, 3000) |
| Side 0 left princess | (7, 13) | (3.5, 6.5) | (3500, 6500) |
| Side 0 right princess | (29, 13) | (14.5, 6.5) | (14500, 6500) |
| Side 1 king | (18, 58) | (9, 29) | (9000, 29000) |
| Side 1 left princess | (7, 51) | (3.5, 25.5) | (3500, 25500) |
| Side 1 right princess | (29, 51) | (14.5, 25.5) | (14500, 25500) |

Water cells, as the map stores them (`~` water, digit = road id, `X` not
placeable). Rows 0-28 and 34-63 have no water; rows 30-33 are:

```
row 30  ~~~~~1111~~~~~~~~~~~~~~~~~~2222~~~~~
row 31  ~~~~~0110~~~~~~~~~~~~~~~~~~0220~~~~~
row 32  ~~~~~0110~~~~~~~~~~~~~~~~~~0220~~~~~
row 33  ~~~~~1111~~~~~~~~~~~~~~~~~~2222~~~~~
         0123456789...               ...345
```

So the four routing rows are water everywhere except the two 4-cell decks. The
decks are 4 cells wide on every river row (cols 5-8 and 27-30), which is what
`can_place_troop` uses: it rejects a cell only when the water bit is set. Routing
is narrower: it follows road-id cells, which are cols 6-7 / 28-29 on rows 31-32
(the `0` cells at 5/8 and 27/30 are dry but carry no road id) and all four deck
cells on rows 30 and 33.

### The three frames

| | crsim (measured here) | reference engine (§4.2, itzik) | perception (§4.2) |
|---|---|---|---|
| Grid | **18 x 32 tiles** (36 x 64 cells) | 18 x 34 | **18 x 32** |
| y = 0 | **side 0's back row** (side 1 is its 180-degree image) | own back row | own back row |
| River | rows 15-16, centre **16.0** | rows 16-18, centre 17.0 | row **16** |
| Bridges | x = **3.5 / 14.5**, y = 16.0 | points (4, 17) and (14, 17) | x ~ **4 / 14** |
| Unit | 500 u/cell, 1000 u/tile | tile | pixel rect 618 x 878 for the 18 x 32 grid |

Reconciliation:

- **crsim is 18 x 32, not 18 x 34.** It is a port of crforge, and the crforge
  copy vendored in `cr_reference/crforge` also stores 36 x 64 cells of 500 units
  (`TileMap.standard1v1`, `Standard1v1Battle` placing side 0 at `row * CELL_UNITS`). The
  18 x 34 row describes itzik's corrected engine, a different codebase. At 32
  rows the river centre is row 16; at 34 rows it is row 17. Both are the arena
  midpoint; the *index* differs only because the row count differs.
- **crsim matches perception row for row.** River centre 16000 units = tile 16.0
  of 32 in both. No rescale, no half-tile offset on y.
- **Bridge x is 3.5 / 14.5, not 4 / 14.** The extra half tile is the bridge
  *centre* versus a rounded cell coordinate. §4.2 already warns that the
  `x in {3,4} / {13,14}` band was an observation marker, not geometry. Treat the
  perception `4` as a coordinate and the error is 500 units; treat it as a
  column index (centre 4.5) and it is 1000 units. Either way the 1-tile tolerance
  in the landmark test holds; do not tighten it without a real frame.
- **The engine itself never mirrors by side.** `TOWER_POSITIONS` stores absolute
  coordinates: side 0 at low y, side 1 at high y. The 180-degree relation is a
  property of the data (`mirror(king0) == king1`, `mirror(left0) == right1`),
  not a transform applied at runtime. Callers that want side 1's own frame must
  apply it themselves, exactly as `the legacy Gym environment` does.

### Conversion: perception display pixels <-> crsim game units

The vision stack's rectangle is `x 50..668`, `y 103..981` in a 720 x 1280
display for the 18 x 32 grid:

```
px_per_tile_x = (668 - 50) / 18 = 34.333333...
px_per_tile_y = (981 - 103) / 32 = 27.4375
```

Note the pixels are **not square** (34.33 x 27.44); map each axis separately.

```python
# canonical crsim game units -> perception pixels of an observer's screen
def crsim_units_to_perception_px(x, y, observer_side=0):
    if observer_side == 1:                 # side 1's screen is the map rotated 180 deg
        x = 18000 - x
        y = 32000 - y
    px = 50 + (x / 1000.0) * ((668 - 50) / 18.0)
    py = 981 - (y / 1000.0) * ((981 - 103) / 32.0)
    return px, py

# inverse
def perception_px_to_crsim_units(px, py, observer_side=0):
    x = ((px - 50) / ((668 - 50) / 18.0)) * 1000.0
    y = ((981 - py) / ((981 - 103) / 32.0)) * 1000.0
    if observer_side == 1:
        x = 18000 - x
        y = 32000 - y
    return x, y
```

These are implemented and tested in `src/crsim/tests/test_coordinates.py`; the
engine is deliberately left in game units.

**The y-flip.** Perception's `y = 0` is the *observer's* back row; crsim's
`y = 0` is *side 0's* back row. For an observer on side 0 the two origins
coincide (the visualiser draws `y = 0` at the bottom, `crsim_visualizer.w2s`
uses `32 - y`), so no flip is needed. For an observer on side 1, their back row
is crsim `y = 32000`, so `y` must become `32000 - y`. Their screen is also the
map rotated 180 degrees, so `x` becomes `18000 - x` at the same time; the
rotation is the same relation `environment.py` uses for side-1 observations
(`18 - x, 32 - y`). Dropping the x flip leaves a mirror image and swaps the
lanes (the observer's left bridge would be reported as the map's right one). If
the pipeline only ever consumes side 0's screen, no flip applies at all.

Do not confuse this perception/observer flip with the formation side-0 flip in
§4.3. The formation flip is part of the placement formula (`dy = -dy` for side
0); the perception flip is a frame conversion and is not applied by the engine.

### Landmark pixels (observer side 0)

| Landmark | crsim units | perception pixels |
|---|---|---|
| Side 0 king (own) | (9000, 3000) | (359.0, 898.6875) |
| Side 1 king (enemy) | (9000, 29000) | (359.0, 185.3125) |
| Left bridge | (3500, 16000) | (170.1667, 542.0) |
| Right bridge | (14500, 16000) | (547.8333, 542.0) |
| River centre line | y = 16000, any x | py = 542.0 |

The rectangle corners map exactly: `px 50 -> x 0`, `px 668 -> x 18000`,
`py 981 -> y 0`, `py 103 -> y 32000`. For observer side 1, apply the 180-degree
rotation first; the same four landmarks then swap roles (own king is at
crsim (9000, 29000), the left bridge is at 14500).

### Tests that pin §2

`python -m unittest discover -s src/crsim/tests -p "test_*.py"` runs
`test_coordinates.py` (13 tests):

| Test | Pins |
|---|---|
| `test_the_tick_constant_is_fifty_milliseconds_and_twenty_ticks_make_a_second` | `TICK_MS == 50`, 20 ticks/s |
| `test_battle_time_is_tick_times_fifty_after_every_step` | `time_ms == tick * 50` at ticks 1, 2, 37, 100 |
| `test_step_ignores_its_dt_argument_and_advances_exactly_one_tick` | `dt` is not a clock |
| `test_a_ten_hertz_attack_cooldown_is_not_the_crsim_tick_rate` | Knight 1200 ms = 24 crsim ticks, 12 game ticks |
| `test_the_arena_is_eighteen_by_thirty_two_tiles_of_a_thousand_units` | 36 x 64 cells, 18000 x 32000 units, 18 x 32 tiles |
| `test_the_river_is_the_four_routing_rows_around_the_arena_midpoint` | water rows exactly 30-33, centre 16000 |
| `test_the_bridges_are_the_only_dry_columns_across_the_river` | decks 5-8 / 27-30, centres 3500 / 14500 |
| `test_the_six_towers_stand_at_the_measured_cells_and_units` | all six towers in units, cells and tiles |
| `test_side_one_towers_are_the_side_zero_towers_mirrored_through_the_centre` | 180-degree data relation, slot swap |
| `test_side_zero_owns_the_low_y_half_and_side_one_the_high_half` | deploy halves and the river as a wall |
| `test_perception_pixels_and_crsim_units_round_trip_for_the_landmarks` | round trip <= 1 unit, both observers |
| `test_perception_grid_landmarks_land_within_one_tile_of_the_crsim_landmarks` | kings and both bridges <= 1 tile |
| `test_the_display_rectangle_puts_the_landmarks_at_known_pixels` | the pixel numbers in the table above |

---

## 3. Troop deploy masks

`Battle.can_place_troop(side, x, y, card=None)` is the whole rule, in game units.
It converts to a 500-unit cell (`col = x // 500`, `row = y // 500`) and applies,
in order:

1. The cell must be inside the 36 x 64 map.
2. `grid.water(col, row)` must be false. This alone forbids the four river rows
   except the two decks.
3. No living `king`, `princess` or `building` may be closer than
   `collision_radius + 500` to the point (strict `<`). This is the port's
   tower/building no-deploy circle.
4. A **tunnelling** card (its row has a non-zero `spawn_pathfind_speed`, e.g.
   Miner 650, GoblinDrillDig 300) may be placed on the enemy side: only the
   column margin `2 <= col < 34` applies (collide-tested by water and the tower
   circle as usual).
5. Every other card is confined to its own half:

| Side | Allowed routing rows | Allowed y (units) | Extra corner exclusion |
|---|---|---|---|
| 0 | **0-29** | 0-14999 | rows 0-1 only cols 11-24; rows 28-29 only cols 2-33 |
| 1 | **34-63** | 17000-31999 | rows 34-35 only cols 2-33; rows 62-63 only cols 11-24 |

So the two back rows allow only the central 14 columns (11-24); the two rows
next to the river allow every column except the four corner columns (0-1 and
34-35). Rows 30-33 are blocked by the water test before the half test sees them.
Measured probes:

```
can_place_troop(0, 9000, 10000) = True      # side 0 own half
can_place_troop(0, 9000, 20000) = False     # enemy half
can_place_troop(0, 9000, 15500) = False     # river band
can_place_troop(0, 2500, 500)   = False     # back row, non-central column
can_place_troop(0, 9000, 500)   = True      # back-row centre
can_place_troop(1, 9000, 22000) = True
can_place_troop(1, 9000, 16500) = False
can_place_troop(1, 15500, 31500) = False    # back row, non-central column
```

### The deploy-column interval

`Battle._deploy_column_interval(side, x)` is the horizontal clamp used by §4.
It scans the 32 rows of the map at the point's 1000-unit column, calls
`can_place_troop` at each row centre (`row * 1000 + 500`), and takes the open
span. The odd side's low edge is shifted half a tile and then lowered by 1
(`lo - 1`); a span of `HEIGHT * 250 = 8000` units or more returns `None`
("wide, do not clamp").

Measured:

| Side | x (units) | interval `(lo, hi)` |
|---|---|---|
| 0 | 9000 | (0, 14500) |
| 0 | 2500 | (1000, 14500) |
| 0 | 1500 | (1000, 14500) |
| 1 | 3500 | (17499, 30000) |

`test_coordinates.py::ArenaGeometryTest::test_side_zero_owns_the_low_y_half_and_side_one_the_high_half`
pins the half and river walls. `test_spawn_placement_all.py::ClampTest` pins the
intervals above through the placed bodies (Rascals at (3500, 18000) side 1
clamps to 17499; Rascals at (1500, 14500) side 0 clamps to 14500).

---

## 4. Formation geometry

Source: `battle.py::play_card` (the `SPAWN`/`SPAWN_ALL` branch) and
`fixedmath.sine1024`. The reference is crforge
`CardPlacement.java` / `Formation.java` at
`1f4243c4aec474199ba83edc329b651686c350c6`. Measured by playing each card at
tile (9000, 10000), side 0 level 11, and reading `battle.pending_spawns`.

### 4.1 Published radius, fallback and slot count

- A card's formation row is `SPAWN` / `SPAWN_ALL`; `count` is the body count and
  `radius` the published formation radius.
- If `radius` is falsy, the port falls back to the **first child's own
  `spawn_radius`**, then that child's **`collision_radius`**. This is why
  Minions (published radius 0) and Archer (0) both use 500. Minions ships 0 and
  the fallback 500 is what places its three bodies 1000 units apart.
- `primary = groups[0][1]` (the first group's count). `secondary` is the sum of
  the remaining groups' counts.
- `slots = count` for a single group, or `2 * max(primary, secondary)` for two
  or more groups.
- `angle_shift = first child's spawn_angle_shift` (the first row's value, applied
  to the whole formation).

Measured fallback/widening (one group unless noted):

| Card | count | published r | used r | slots | widened r | furthest body |
|---|---|---|---|---|---|---|
| Minions | 3 | 0 | 500 (collision) | 3 | 577 | 577 |
| Archer | 2 | 0 | 500 (collision) | 2 | 500 | 500 |
| Skeletons | 3 | 500 | 500 | 3 | 577 | 577 |
| Goblins | 4 | 700 | 700 | 4 | 1077 | 1076 |
| Barbarians | 5 | 700 | 700 | 5 | 1311 | 1311 |
| MinionHorde | 6 | 600 | 600 | 6 | 1341 | 1341 |
| RoyalRecruits_Chess | 8 | 100 | 100 | 8 | 303 | 303 |
| SkeletonArmy | 15 | 0 | 500 (collision) | 15 | 2774 | 2772 |
| Bats | 5 | 750 | 750 | 5 | 1405 | 1404 |
| GoblinGang | 3+3 | 1000 | 1000 | 6 | 1154 | 1154 |

`furthest body` can be 1-2 units below `widened r` because each component is
`sine1024(angle) * radius // 1024`, truncating toward zero. It is not a different
radius.

### 4.2 Per-primaryCount widening

For `slots >= 3` the radius is widened by the first group's count, not by
`slots`:

```
sine        = 90 // primary
denominator = sine1024(sine) * 1000 // 1024
radius      = radius * 577 // denominator
```

The divisions truncate in that order. `primary == 1` gives
`sine1024(90) == 1024`, denominator 1000, so Rascals' 3000 becomes
`3000 * 577 // 1000 = 1731`; the boy stands on the length axis and the two girls
interleave at `(10223, 8777)` and `(7777, 8777)` from (9000, 10000) side 0.
Only a three-slot ring happens to widen by exactly `577/500`. `slots < 3` is not
widened.

### 4.3 The seven-slot special case

`slots == 7` puts **index 0 on the point** and the other **six on a ring**; there
is no count-specific turn and no lane mirror for those six. `angle_shift` still
applies. Measured by temporarily giving Goblins seven bodies (radius 700):

```
centre         (9000, 10000)
index 1        (9000,  8059)
index 2        (7319,  9030)
index 3        (7319, 10970)
index 4        (9000, 11941)
index 5        (10681, 10970)
index 6        (10681,  9030)
```

The ring radius is `700 * 577 // 208 = 1941`; the denominator
`sine1024(90 // 7) * 1000 // 1024` is 208 (`sine1024(12)` is 213).
`test_formation_rules.py::WideningTest::test_seven_slots_centre_the_first_and_ring_the_other_six`
pins these seven points exactly.

### 4.4 Eight or more: the spiral

For `slots >= 8` (after the seven-slot branch) each body is pulled along its
angle by a seven-step cycle:

```
step   = (3 * slot_index) % 7
radius = widened_radius * step // 6
```

So index 0 and every seventh index after it land on the point, and the radii
cycle `0, 3/6, 6/6, 2/6, 5/6, 1/6, 4/6`. Measured SkeletonArmy (15 slots,
widened 2774):

```
radii: 0, 1385, 2772, 923, 2309, 461, 1848, 0, 1387, 2772, 923, 2309, 461, 1848, 0
```

There are 13 distinct `(x, y)` points among the 15 bodies (indices 0, 7, 14
coincide on the point).

### 4.5 Angle, count turn, lane mirror, side-0 flip

For the non-special, single-group branches:

```
shift = angle_shift + {2: 90, 3: 180, 4: 45, 5: 180}.get(slots, 0)
angle = (360 * slot_index) // slots + shift
reflected_lane = 1 if slots in (2, 3) else 2
reflect = (lane of the deploy point == reflected_lane)
```

- `dx = sine1024(angle + 180) * radius // 1024`
- `dy = sine1024(angle + 90) * radius // 1024`
- **side 0 negates `dy`.** Side 1's canonical formation points toward +y; side 0
  mirrors it toward -y.
- If `reflect`, `dx` is negated. For 2- and 3-slot formations this happens on
  lane 1; for 4-6 and 8+ slots it happens on lane 2. The one-slot centre and the
  seven-slot special case do not reflect at all.

A two-group formation replaces this angle pair with the interleaved
primary/secondary phases (`Formation.java` 113-141), including the negated
`y_divisor`; Rascals and GoblinGang in §4.1 are its measured cases.

Measured with Minions (3 slots, widened 577):

| Deploy point | side | lane | offsets from the point |
|---|---|---|---|
| (9000, 10000) | 0 | 2 | (0, +577), (+499, -288), (-499, -288) |
| (2500, 14500) | 0 | 1 | (0, +577), (-499, -288), (+499, -288) |
| (9000, 22000) | 1 | 2 | (0, -577), (+499, +288), (-499, +288) |

The lane-1 row is the lane-2 row with `dx` negated; the side-1 row is the
side-0 row with `dy` negated.

Bats add the published `spawn_angle_shift = 45` to the five-slot 180-degree turn,
and the lane-2 width mirror flips `dx`, so the first body is at
`(8007, 10993)` from (9000, 10000): `(-993, +993)`, not on the length axis.

### 4.6 Column clamp and creation inset

After the offset:

1. **Ground clamp.** If the child is not flying and the point's column interval
   is not `None`, `py` is clamped into `(lo, hi)`:
   `py = min(py, hi) if py > lo else lo`. Flying children skip this.
2. **Creation inset.** Every child, flying or not, is then held 250 units inside
   the arena on both axes:
   `px = clamp(px, 250, 17500)`, `py = clamp(py, 250, 31750)`.

Measured:

| Case | Deploy point | Interval | Result |
|---|---|---|---|
| Rascals, side 1 | (3500, 18000) | (17499, 30000) | boy raw 16269 -> **17499**; girls 19223 |
| Rascals, side 0 near edge | (1500, 14500) | (1000, 14500) | boy raw 16231 -> **14500**; girls x 277 / 2723 |
| Minions, flying | (2500, 14500) | (1000, 14500) | first body **15077**, past the interval |
| Bats, near left edge | (1000, 10000) | (1000, 14500) | min x = **250** |
| Bats, near right edge | (17000, 10000) | (1000, 13500) | max x = **17750** |
| Bats, near top edge | (9000, 500) | (0, 14500) | min y = **250** |
| Bats, near bottom edge | (6000, 31500), side 1 | (17499, 31000) | max y = **31750** |

The column interval is measured in §3. The 250 inset is `CardPlacement.java`
213-214; without it a RascalGirl at (1500, 14500) was created at x = -947.

### 4.7 Tests that pin §4

`python -m unittest crsim.tests.test_formation_rules` runs 5 tests:

| Test | Pins |
|---|---|
| `WideningTest::test_the_ring_radius_follows_the_primary_count_sine_for_two_to_eight` | fallback radius, 2-8 slot widening, truncated components |
| `WideningTest::test_seven_slots_centre_the_first_and_ring_the_other_six` | the exact seven points above, ring 1941 |
| `AngleShiftTest::test_bats_first_body_is_turned_by_the_published_45_degrees` | `spawn_angle_shift = 45`, five-slot 180 turn, lane-2 width mirror |
| `CreationInsetTest::test_every_child_is_held_250_units_inside_all_four_arena_edges` | all four 250-unit edges |
| `TwoGroupTest::test_rascals_uses_its_one_boy_as_the_primary_ring` | primaryCount 1 -> 1731, two-group interleave |

`python -m unittest crsim.tests.test_spawn_placement_all` runs 18 tests. The
formation-relevant ones are:

| Test | Pins |
|---|---|
| `SpawnAllTableTest::test_every_measured_body_matches_the_recomputed_formula` | every playable summon against the formula, tile (9000, 10000) |
| `SpawnAllTableTest::test_ring_radius_is_widened_by_the_primary_count_sine` | 21 card-specific widened radii (e.g. Minions 577, Goblins 1077, SkeletonArmy 2774) |
| `SpawnAllTableTest::test_single_body_cards_land_exactly_on_the_tile` | one slot is the centre even when a radius is published |
| `TwoGroupTest::test_goblin_gang_interleaves_three_goblins_and_three_spear_goblins` | two-group interleave at 1154 |
| `ClampTest::test_a_ground_formation_is_clamped_into_the_column_interval` | side-1 low-edge clamp to 17499 |
| `ClampTest::test_a_flying_formation_ignores_the_column_interval` | flying bypasses the clamp (15077 > 14500) |
| `ClampTest::test_a_near_edge_play_stays_inside_the_creation_inset` | 250 inset on all multi-body cards |
| `SideAndLaneTest::test_side_zero_negates_the_formations_length` | `dy -> -dy` for side 0 |
| `SideAndLaneTest::test_the_lane_mirror_negates_the_width_on_a_lane_one_tile` | lane-1 `dx -> -dx` for 3 slots |
| `ReferenceConformanceTest::test_the_ring_widens_by_the_primary_count_sine` | primaryCount widening for 15-slot and 8-slot cards |
| `ReferenceConformanceTest::test_bats_uses_the_published_45_degree_angle_shift` | Bats' first body |

---

## 5. Spell geometry

### 5.1 Area spells: a surface-to-surface disc

`combat.AreaDamage` / `within_circle_shape` uses, for a non-building victim:

```
(dx*dx + dy*dy) < (spell.radius + victim.collision_radius) ** 2
```

That is **surface-to-surface and strict**: a victim whose surface just overlaps
the spell circle is hit, and a victim exactly at `radius + victim_radius` misses.
It is not a centre-only `distance < radius` rule. A building has its query point
clamped into its own square (centre +/- collision radius), and the clamped offset
must lie strictly inside the spell radius on each axis.

Measured edge offsets (level 11; last hit is the next unit below the edge). The
radius is the one the port builds the impact with: a projectile spell takes the
`SPELLS` row's radius, which is why Arrows is 3500 and not `ArrowsSpell`'s 1400.

| Spell | effective radius | Knight r=500 edge | PrincessTower r=1000 edge |
|---|---|---|---|
| Fireball | 2500 | hit <= 2999, miss 3000 | hit <= 3499, miss 3500 |
| Arrows | 3500 | hit <= 3999 | hit <= 4499 |
| Zap | 2500 | hit <= 2999 | hit <= 3499 |
| Rocket | 2000 | hit <= 2499 | hit <= 2999 |
| RoyalDelivery | 3000 | hit <= 3499 | hit <= 3999 |

The building square changes the diagonal: a Fireball on a PrincessTower hits at
(2760, 2760) and misses at (2770, 2770), while the plain circle would reach
further. `test_area_geometry.py::SpellBoundaryTest` pins the axis edges, the
uniform damage inside the disc, the Knight diagonal and the tower square clamp.

### 5.2 The Log: a rectangular rolling corridor

The published row (`card_data.Projectiles["LogProjectileRolling"]`) is:

```
radius    = 1950      # half-width ACROSS the lane
radius_y  =  600      # half-height ALONG the lane
range     = 10100     # 10.1 tiles of travel
speed     =  200      # units per tick
```

So the full corridor is **3900 across x 1200 along** (3.9 x 1.2 tiles) for a
**10.1-tile** roll. In `_tick_rolling`, `vertical = abs(dy) >= abs(dx)`; for a
vertical roll `width = radius`, `height = radius_y`, and for a horizontal roll
they swap. The hit test is:

```
abs(victim.x - projectile.x) <= width  + victim.collision_radius
abs(victim.y - projectile.y) <= height + victim.collision_radius
```

The victim's collision radius is added on both axes, so the corridor is
surface-to-surface. The port's comparison is inclusive on both the near and far
edges; crforge's `ShapeTests.boxOverlap` is inclusive on the near edge and
strict on the far edge. `test_area_geometry.py::RollingLogBoxTest` pins the
port's inclusive far edge (a Knight at +2450 across still takes damage; 2451
does not) and records the disagreement with the reference. Do not describe the
corridor as a 1950-radius circle: it is a rectangle.

`test_card_mechanics.py::LogRollingCorridorTest` pins the row numbers
(1950/600/10100, 3.9 x 1.2 x 10.1 tiles) and the rectangular band against
in-band/out-of-band Cannons. `test_spell_troop_damage.py::LogCorridorTest` pins
that the roll damages every ground troop along the path and spares air and
out-of-band troops.

### 5.3 Spawner rings

`Battle._spell_spawn_point(x, y, inner, outer)` draws a deterministic point in a
ring around the cast point:

```
inner = max(0, min(inner, outer))
radius = inner + battle_random.next(outer - inner)   if outer > inner else outer
angle  = radians(battle_random.next(3600) / 10.0)     # 0.1-degree steps
px, py = int(x + radius*cos(angle)), int(y + radius*sin(angle))
clamp px, py to [250, arena - 250]
```

The engine's ring rows, measured:

| Spell row | inner (`spawn_min_radius`) | outer (`radius`) | cadence | first delay | life |
|---|---|---|---|---|---|
| Graveyard | 3000 | 4000 | 500 ms | 2200 ms | 9500 ms |
| SkeletonKingGraveyard | 3000 | 4000 | 250 ms | 250 ms | 10000 ms |

Graveyard emits `1 + (9500 - 2200) // 500 = 15` Skeletons. Measured first
arrival is the **2250 ms** tick (the 2200 ms delay resolves on the first 50 ms
tick), and the 15 observed bodies lie at distances **2989..3971** from the cast
point. The draw itself is in `[3000, 4000)`; the small under-shoot is integer
truncation plus the first observed deploy position, so the test's tolerance is
2900..4100, not a hard 3000 floor. `test_graveyard_bombs.py` pins the row values,
the 15-body count, the first tick and the ring distances.

This ring rule applies to **spawner spells**. An instant area spell (Fireball,
Zap, Rocket, RoyalDelivery) does not scatter its hit points on a ring: it applies
§5.1 at the aim point.

---

## 6. Residual risk

1. **The display rectangle is an assumption, not a measurement.** 720 x 1280,
   x 50-668, y 103-981 come from §4.2 of the requirement doc; they are not
   verifiable in this repo (`cr_vision_stack` is out of scope). The non-square
   pixels (34.33 x 27.44) show the rectangle already folds in a vertical scale,
   and Clash Royale renders the arena with perspective: a uniform affine map
   will be correct at the river and wrong by up to a tile near the far towers.
   Replace the rectangle with a four-point homography once a real frame is
   available. One tile is the current contract, not a precision claim.
2. **"Own back row" has no stated observer.** We assume the frame is always from
   one of the two players and that side 1's screen is the 180-degree rotation
   (y and x flip). If perception instead measures `x` from screen-left for both
   players, only `y` flips and every left/right decision is mirrored. The known
   landmarks (two kings on the centre column, a symmetric bridge pair) cannot
   distinguish rotation from reflection; a single asymmetric landmark on a real
   frame would settle it. This is the largest bridge risk in this document.
3. **The 18 x 34 row must not leak into crsim.** Mixing a 32-row grid with
   reference rows 16-18 shifts the river half a tile and the bridge by about a
   tile. crsim is 18 x 32; use 32-row indices everywhere on this side.
4. **`BattleState.in_river` is a second, narrower river description.** It has no
   callers in `src/crsim`, but it treats rows 31-32 as water at bridge columns 5,
   8, 27 and 30 (it excludes only 6, 7, 28 and 29), where the tile map publishes
   dry deck cells. The tile map is authoritative (routing and
   `can_place_troop` use it); do not build placement or event filtering on
   `in_river`.
5. **Half-tile ambiguity in `x ~ 4 / 14`.** The tests allow 1 tile so that both
   the coordinate reading (4.0) and the column-index reading (4.5) pass. If a
   bridge anchor is used for calibration, convert it through this document's
   centre (3.5 / 14.5) and not through the rounded marker.
6. **The timebase is duplicated, not centralised.** Three `TICK_MS = 50`
   definitions plus literal `50`s in the timeline, elixir and decay mean a future
   rate change can split the clock. The tests catch the battle clock and the
   constant's value, not the duplicates. A single `timebase` module would be the
   structural fix; this document only makes the current state auditable.
7. **The Log's far edge is inclusive where the reference is strict.** The port
   hits a Knight at +2450 across the roll (the reference stops at 2449) and a
   victim 1100 beyond the endpoint (the reference stops at 1099). The near edges
   agree. `test_area_geometry.py` records this as a known disagreement rather
   than a passing reference match; do not tighten a consumer to the reference
   edge without changing the engine.
8. **The spawner ring's lower bound is not a hard floor on an observed body.**
   The draw is `[inner, outer)`, but `int()` truncation and the first deploy
   position can put an observed body a few units inside `inner` (2989 seen for a
   3000 ring). Filter Graveyard bodies with a tolerance (the test uses
   2900..4100), not with `distance >= 3000`.
