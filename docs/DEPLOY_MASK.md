# Deploy mask: crforge's deploy legality, ported

`src/crsim/deploy_mask.py` is a pure-function port of crforge's deploy legality
(`core/src/main/java/org/crforge/core/battle/deploy/` @ 1f4243c4: DeployMask.java,
MapCheck.java, PlacementSearch.java, MaskEntity.java, CardPlacement.place /
columnInterval). It reads no Battle state except through `board_from_battle`.
Tests: `src/crsim/tests/test_deploy_mask.py` (32 tests, OK).

## What it encodes

- **Map check** on the raw point (MapCheck.check): the bounds codes 0x0f-0x12 and
  0x13 for water / not-placeable cells. A spell skips it.
- **Deploy mask** (DeployMask.build): one flag per 1000-unit tile. An enemy tower
  closes its no-deploy box (princess 11x21, king 18x16) unless the card may go on
  the enemy side; every other building closes its footprint
  (`TileSizeOverride`, King = 2, else `(collision_radius + 499) // 500 + 1`).
  A fallen princess tower stops closing its box, which opens the **pocket**
  (tile rows 16..20 of its lane; the king box starts at row 21).
- **Enemy-side gate**: Miner and GoblinDrill (`CanDeployOnEnemySide`) and the
  spells are not held by the enemy boxes, only by the towers' footprints.
- **Nearest-legal relocation** (PlacementSearch.find): clamp, tile snap, rings
  0..30, nearest in the first ring that holds a legal tile, then the symmetrical
  snap (-1 x on the left half, -1 y for side 1, for ground non-building
  non-tunnelling units). No tile -> 0x17.
- **Spell clamping**: a spell searched for no unit lands on the tile centre of its
  clamped point (`clamp_spell`); the Goblin Barrel is searched as its goblin.
- **Column interval** (CardPlacement.columnInterval) from the mask with
  onBuildings off, replacing `Battle._deploy_column_interval`.

Entry points: `legal(side, card, x, y, board) -> bool`,
`relocate(side, card, x, y, board) -> (x, y) | None`, `clamp_spell(x, y, tile_map)`,
`place(...) -> Placement(code, x, y, interval)`, `board_from_battle(battle)`.

### Real-game rule

The pocket and the Miner rule are the real game's, not only crforge's:
`docs/REAL_GAME_ENGAGEMENTS.md` item 2 (pocket deploy after a Princess Tower
falls) and item 10 (Miner deploys anywhere on the arena), source S12, confidence H.
`RealGameRuleTest` uses the points of `test_real_engagements`
(`test_miner_can_be_deployed_on_the_enemy_side`,
`test_destroyed_princess_opens_the_pocket`). Note that with the port a Knight
dropped in the enemy half while the tower stands is **accepted and moved** back to
its own half, as crforge (and the real client) do. It is not refused. The
real-game test's `assertTrue(_play(...))` therefore passes either way. Only the
landing point shows the pocket. A pocket drop at y = 21000 (tile row 21, inside the
king box) lands on the pocket's last row, (14500, 20500).

### Data gaps (stated, not invented)

The card-level columns for troop/building cards (CanDeployOnEnemySide,
FullLaneDeploy, SpellAsDeploy, margins, row limits) are not in this repo's
generated tables. `CARD_COLUMNS` carries the reference-pinned values (Miner true:
BattleRecordsTest:395; Barbarians false: :389; RoyalRecruits FullLaneDeploy: :396;
GoblinDrill true and SpellAsDeploy). Spells read `SPELLS` where it publishes the
columns, otherwise they default to enemy/buildings/water true (Fireball enemy-side
true: SpellCardTest:37). Heal and RoyalDelivery are own-side. The Log and BarbLog
are own-side too (`SPELL_OWN_SIDE`; real game, Clash Royale Wiki card pages: "It can
only be deployed on the player's own side"): like a troop they take the pocket of a
fallen princess, and their water flag is true (`SPELL_OWN_SIDE_ON_WATER`; the Log's
wiki history, Clan Wars update 25/4/2018: placeable on the river once a crown tower
has fallen), which the princess boxes limit to that fallen lane's river.

## Wiring patch (not committed; battle.py is owned elsewhere)

```diff
diff --git a/src/crsim/battle.py b/src/crsim/battle.py
--- a/src/crsim/battle.py
+++ b/src/crsim/battle.py
@@ -34,6 +34,10 @@ from .combat import Area, AreaDamage, AreaQueries, DamageApplication, DamageQuer
 from .combat import crown_tower_damage, hit_application_apply, within_circle_shape
 from .deck_shuffle import order as deck_order
 from .deploy import select as initial_delay
+from .deploy_mask import OK as DEPLOY_OK
+from .deploy_mask import board_from_battle as deploy_board
+from .deploy_mask import legal as deploy_legal
+from .deploy_mask import place as deploy_place
 from .entity import GridEntity, SpatialIndex, SpatialQuery, has_flag, set_flag
 from .fixedmath import div_or_zero, guarded_sum_of_squares, isqrt, rotate1024, sine1024
 from .footprint_overlay import build_overlay
@@ -1195,8 +1199,15 @@ class Battle:
             return None
         return (lo - 1, hi) if odd else (lo, hi)
 
-    def can_place_troop(self, side, x, y):
-        """The deployment-area rule, in game units."""
+    def can_place_troop(self, side, x, y, card=None):
+        """The deployment-area rule, in game units.
+
+        With a card, crforge's rule (deploy_mask.legal): the map check on the
+        raw point, then a legal tile within 30 rings of the card's deploy mask.
+        Without one, the legacy card-blind raw-point rule.
+        """
+        if card is not None:
+            return deploy_legal(side, card, x, y, deploy_board(self))
         col = div_or_zero(x, CELL_UNITS)
         row = div_or_zero(y, CELL_UNITS)
         if not (0 <= col < WIDTH and 0 <= row < HEIGHT):
@@ -1275,6 +1286,13 @@ class Battle:
                 return self.play_card(side, last.name, x, y, delay_ms)
             finally:
                 self._mirror_replay = False
+        # crforge CardPlacement.place: the map check on the raw point, then the
+        # card's deploy mask and the nearest-legal search; the play lands on the
+        # point found (a spell on its clamped tile centre) or is refused.
+        placement = deploy_place(side, card, x, y, deploy_board(self))
+        if placement.code != DEPLOY_OK:
+            return False
+        x, y = placement.x, placement.y
         if (row in SPELL_CARDS and not ALL_SPELLS.get(row, {}).get("projectile")
                 and row not in ("FireballSpell", "LogProjectileRolling")):
             # An instant spell is still paid for and cycles its slot; returning
@@ -1286,11 +1304,6 @@ class Battle:
                 self.plays.append((self.time_ms + delay_ms, side, card, x, y))
             self.pending_spells.append((self.time_ms + delay_ms, side, row, x, y))
             return True
-        if (row in ("FireballSpell", "LogProjectileRolling")
-                or row in PROJECTILES or row in SPELL_CARDS):
-            pass
-        elif not self.can_place_troop(side, x, y):
-            return False
         index = self._deck_index(side, card)
         if not replaying:
             self.sides[side].play(index)
@@ -1324,7 +1337,7 @@ class Battle:
         # row's spawn_angle_shift as the whole formation's turn.
         angle_shift = first_data.get("spawn_angle_shift", 0) or 0
         origin_lane = assign_lane(self.tile_map, x, y, -1, 0)
-        interval = self._deploy_column_interval(side, x)
+        interval = placement.interval
         secondary = sum(children for _, children, _ in groups[1:]) if len(groups) > 1 else 0
         primary = groups[0][1] if groups else count
         base_slots = count if not secondary else 2 * max(primary, secondary)
```

Follow-ups once wired: the stale comment "A spell is aimed at the raw point" in
`play_card`; `_deploy_column_interval` becomes dead; the `expectedFailure`s in
`test_miner_deploy.py` and the defect pins in `test_illegal_placement.py` (header
cases 1-5) and `test_tunnel_breadth.py` need re-pinning to the port.

## Measurements (patch applied vs not)

Commands applied per recording:

| replay | before | after |
|---|---|---|
| real_ladder, harness `divergence_report` (L16) | 14/18 | **18/18** |
| scripted_ladder, `test_replay.ThirdReplayTest` loop (elixir topped up) | 29/32 | **32/32** |
| scripted_ladder, harness `divergence_report` (L11, no elixir top-up) | 22/32 | 30/32 |

The two remaining scripted harness refusals (ElectroGiant at ticks 1089 and 2485)
are `can_play` refusals (about 5 of 7 elixir), not placement: the deploy mask
accepts both points. That is the scripted elixir divergence (first tick 302).

The recording confirms the relocation. Scripted tick 585 SkeletonArmy commanded at
(3499, 22499) on top of the just-played Tombstone lands at (3499, 20499); its
skeletons appear around (3496, 20581). Ticks 1708/2823 MegaMinion commanded at
(9500, 6500) on the TombstoneHero land at (7500, 6500), and the recording has
MegaMinionHero at (7500, 6500). real_ladder Phoenix at (8500, 20500) (pocket) is
recorded at (8500, 20500).

Divergent ticks, harness metrics (before -> after):

| metric | real_ladder | scripted_ladder |
|---|---|---|
| king_hp | 1282 -> 1201 | 2032 -> 2109 |
| princess_hp | 1665 -> 1665 | 2511 -> 2511 |
| unit_position | 1742 -> 1835 | 2842 -> 2842 |
| elixir | 771 -> **29** | 2750 -> 2750 |
| crowns | 1059 -> 1084 | 1855 -> **908** |

Baseline (no wiring, 60a2e50):
- `tools/divergence.py --stream all --no-fold`, real_ladder first divergence:
  unit_position 594, unit_existence 639, princess_hp 752, elixir 1034, crowns
  1058, king_hp 1148. scripted_ladder: unit_position 210, unit_existence 211,
  elixir 302, princess_hp 507, crowns 802, king_hp 939.
- `test_replay`: 20 tests, 4 failures (King HP 1213 window at tick 1148, entity
  and LavaHound position at ~450, ThirdReplay 29 != 32).
- `test_harness`: 7 tests, 1 failure (real_ladder full-stream ceiling), 1 skip.
- test_illegal_placement, test_miner_deploy, test_tunnel_breadth,
  test_spawn_placement_all: 53 tests OK (3 expected failures).

With the wiring applied, the full test_replay / test_harness / divergence-tool
reruns and the full-suite comparison were **not** run; the lead cut them for time.
The harness metrics above come from the same `divergence_report` code path, so
ThirdReplayTest should go from 29 to 32 with the wiring (measured with the same loop).
(Confirmed later: on main 5e1e69c `test_all_recorded_scripted_ladder_deploy_commands_replay` passes and
`tools/divergence.py` applies 18/18 and 32/32 plays; the development notes.)
The King-HP re-test that was asked for: with the gate applied, real_ladder king_hp divergence
drops from 1282 to 1201 ticks, so applying the Miner under the new targeting rule
no longer pulls King HP earlier in aggregate. The first divergent tick was not
re-measured.
