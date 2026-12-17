"""Breadth smoke sweep: every catalogue card and every row `resolve()` reaches.

Run:
    python -m unittest src.crsim.tests.test_smoke_all_cards

Harness
-------
Every playable card is a row of `items.spells` in `src/crsim/data/legacy/gamedata.json`
that has an id (146 today). Each card is put eight times into a fresh side 0
deck, the hand is forced to deck indices 0..3, and side 0 gets the full
100000-unit elixir bar (10 whole elixir, the cap). A side 1 Knight dummy is
injected at the target tile (9000, 14000), stunned, and attack timers are held
for the whole battle (`Battle.attack_timers_held`), so only a spell or an
on-landing blast can damage the dummy. The card is played with
`Battle.play_card`, the battle steps 100 ticks (5 s) through a `Bridge` so the
event bus is exercised too, and the observed bodies, projectile names, zones,
dummy damage, event count and body positions are compared with the pinned table
below. The tile is a legal side-0 deployment tile (`can_place_troop` is True);
spells ignore placement and land on it directly.

`spent` is the whole elixir the play took, `bodies` is every unit id first seen
during the 5 s window grouped by `Unit.card`, and `dmg` is the HP the spell or
effect took off the stunned dummy. Body counts for summoners are the count
produced inside the 5 s window, not the card's full lifetime. MegaKnight is the
only non-spell with nonzero `dmg` (430): that is its on-landing blast, the
card's MegaKnightAppear projectile (re-pinned from 268, which was the port's
invented melee-damage hit at the end of the deploy; real game 430 at level 11).

Pinned table (measured 2026-11-30 against the current engine)
-------------------------------------------------------------
| card | spent | bodies created | dmg to dummy |
| ---- | ----- | -------------- | ------------ |
| Knight | 3 | Knight x1 | 0 |
| Archer | 3 | Archer x2 | 0 |
| Goblins | 2 | Goblin x4 | 0 |
| Giant | 5 | Giant x1 | 0 |
| Pekka | 7 | Pekka x1 | 0 |
| Minions | 3 | Minion x3 | 0 |
| Balloon | 5 | Balloon x1 | 0 |
| Witch | 5 | Skeleton x4, Witch x1 | 0 |
| Barbarians | 5 | Barbarian x5 | 0 |
| Golem | 8 | Golem x1 | 0 |
| Skeletons | 1 | Skeleton x3 | 0 |
| Valkyrie | 4 | Valkyrie x1 | 0 |
| SkeletonArmy | 3 | Skeleton x15 | 0 |
| Bomber | 2 | Bomber x1 | 0 |
| Musketeer | 4 | Musketeer x1 | 0 |
| BabyDragon | 4 | BabyDragon x1 | 0 |
| Prince | 5 | Prince x1 | 0 |
| Wizard | 5 | Wizard x1 | 0 |
| MiniPekka | 4 | MiniPekka x1 | 0 |
| SpearGoblins | 2 | SpearGoblin x3 | 0 |
| GiantSkeleton | 6 | GiantSkeleton x1 | 0 |
| HogRider | 4 | HogRider x1 | 0 |
| MinionHorde | 5 | Minion x6 | 0 |
| IceWizard | 3 | IceWizard x1 | 0 |
| RoyalGiant | 6 | RoyalGiant x1 | 0 |
| SkeletonWarriors | 3 | SkeletonWarrior x3 | 0 |
| Princess | 3 | Princess x1 | 0 |
| DarkPrince | 4 | DarkPrince x1 | 0 |
| ThreeMusketeers | 9 | ThreeMusketeer_Rework x3 | 0 |
| LavaHound | 7 | LavaHound x1 | 0 |
| IceSpirits | 1 | IceSpirits x1 | 0 |
| FireSpirits | 1 | FireSpirits x1 | 0 |
| Miner | 3 | Miner x1 | 0 |
| ZapMachine | 6 | ZapMachine x1 | 0 |
| Bowler | 5 | Bowler x1 | 0 |
| RageBarbarian | 4 | RageBarbarian x1 | 0 |
| BattleRam | 4 | BattleRam x1 | 0 |
| InfernoDragon | 4 | InfernoDragon x1 | 0 |
| IceGolemite | 2 | IceGolemite x1 | 0 |
| MegaMinion | 3 | MegaMinion x1 | 0 |
| BlowdartGoblin | 3 | BlowdartGoblin x1 | 0 |
| GoblinGang | 3 | Goblin x3, SpearGoblin x3 | 0 |
| ElectroWizard | 4 | ElectroWizard x1 | 0 |
| AngryBarbarians | 6 | AngryBarbarian x2 | 0 |
| Hunter | 4 | Hunter x1 | 0 |
| AxeMan | 5 | AxeMan x1 | 0 |
| Assassin | 3 | Assassin x1 | 0 |
| RoyalRecruits | 7 | Recruit x6 | 0 |
| DarkWitch | 4 | Bat x2, DarkWitch x1 | 0 |
| Bats | 2 | Bat x5 | 0 |
| Ghost | 3 | Ghost x1 | 0 |
| RamRider | 5 | RamRider x2 | 0 |
| MiniSparkys | 4 | MiniZapMachine x3 | 0 |
| Rascals | 5 | RascalBoy x1, RascalGirl x2 | 0 |
| MovingCannon | 5 | MovingCannon x1 | 0 |
| MegaKnight | 7 | MegaKnight x1 | 430 |
| SkeletonBalloon | 3 | SkeletonBalloon x1 | 0 |
| DartBarrell | 4 | DartBarrell x1 | 0 |
| Wallbreakers | 2 | Wallbreaker x2 | 0 |
| RoyalHogs | 5 | RoyalHog x4 | 0 |
| GoblinGiant | 6 | GoblinGiant x1, SpearGoblinGiant x2 | 0 |
| Fisherman | 3 | Fisherman x1 | 0 |
| EliteArcher | 4 | EliteArcher x1 | 0 |
| ElectroDragon | 5 | ElectroDragon x1 | 0 |
| Firecracker | 3 | Firecracker x1 | 0 |
| MightyMiner | 4 | MightyMiner x1 | 0 |
| SuperWitch | 6 | Skeleton x4, SuperWitch x1 | 0 |
| ElixirGolem | 3 | ElixirGolem1 x1 | 0 |
| BattleHealer | 4 | BattleHealer x1 | 0 |
| SkeletonKing | 4 | SkeletonKing x1 | 0 |
| SuperLavaHound | 8 | SuperLavaHound x1 | 0 |
| SuperEliteArcher | 5 | SuperEliteArcher x1 | 0 |
| ArcherQueen | 5 | ArcherQueen x1 | 0 |
| SuperHogRider | 5 | SantaPresent x1, SuperHogRider x1 | 0 |
| GoldenKnight | 4 | GoldenKnight x1 | 0 |
| SuperIceGolemite | 4 | SuperIceGolemite x1 | 0 |
| Monk | 5 | Monk x1 | 0 |
| SuperArcher | 3 | SuperArcher x2 | 0 |
| RoyalRecruits_Chess | 7 | Recruit_Chess x8 | 0 |
| SkeletonDragons | 4 | SkeletonDragon x2 | 0 |
| SuperHogRiderTerry | 4 | SuperHogRider_Terry x1 | 0 |
| SuperMiniPekka | 5 | SuperMiniPekka x1, SuperMiniPekkaPancakes x2 | 0 |
| WitchMother | 4 | WitchMother x1 | 0 |
| ElectroSpirit | 1 | ElectroSpirit x1 | 0 |
| ElectroGiant | 7 | ElectroGiant x1 | 0 |
| PrinceBuff | 5 | PrinceBuff x1 | 0 |
| Phoenix | 4 | Phoenix x1 | 0 |
| LittlePrince | 3 | LittlePrince x1 | 0 |
| TriWizards | 7 | refused on the ladder (event card) | - |
| GoblinDemolisher | 4 | GoblinDemolisher x1 | 0 |
| GoblinMachine | 5 | GoblinMachine x1 | 0 |
| SuspiciousBush | 2 | SuspiciousBush x1 | 0 |
| SuperKnight | 4 | NOT PLAYED (no row) | - |
| Goblinstein | 5 | Goblinstein x1, Goblinstein_doctor x1 | 0 |
| SkeletonWarriors_SpookyChess | 7 | NOT PLAYED (no row) | - |
| GiantBuffer | 4 | GiantBuffer x1 | 0 |
| Berserker | 2 | Berserker x1 | 0 |
| BossBandit | 6 | BossBandit x1 | 0 |
| MergeMaiden_Normal | 3 | MergeMaiden_Normal x1 | 0 |
| MergeMaiden_Mounted | 6 | MergeMaiden_Mounted x1 | 0 |
| Cannon | 3 | Cannon x1 | 0 |
| GoblinHut | 4 | GoblinHut x1, SpearGoblin x2 | 0 |
| Mortar | 4 | Mortar x1 | 0 |
| InfernoTower | 5 | InfernoTower x1 | 0 |
| BombTower | 4 | BombTower x1 | 0 |
| BarbarianHut | 6 | Barbarian x3, BarbarianHut x1 | 0 |
| Tesla | 4 | Tesla x1 | 0 |
| Elixir Collector | 6 | Elixir Collector x1 | 0 |
| Xbow | 6 | Xbow x1 | 0 |
| Tombstone | 3 | Skeleton x3, Tombstone x1 | 0 |
| FirespiritHut | 4 | FireSpirits x1, FirespiritHut x1 | 0 |
| BarbarianLauncher | 5 | BarbarianLauncher x1 | 0 |
| GoblinCage | 4 | GoblinCage x1 | 0 |
| GoblinDrill | 4 | Goblin x1, GoblinDrill x2 | 84 |
| GoblinPartyHut | 5 | GoblinPartyHut x1 | 0 |
| GoblinRocketSilo | 7 | NOT PLAYED (no row) | - |
| Fireball | 4 | - | 688 |
| Arrows | 3 | - | 366 |
| Rage | 2 | - | 179 |
| Rocket | 6 | - | 1484 |
| GoblinBarrel | 3 | Goblin x3 | 0 |
| Freeze | 4 | - | 148 |
| Mirror | 1 | NOT PLAYED (no last card) | - |
| Lightning | 6 | - | 1057 |
| Zap | 2 | - | 192 |
| Poison | 4 | - | 368 |
| Graveyard | 5 | Skeleton x5 | 0 |
| Log | 2 | - | 268 |
| Tornado | 3 | - | 84 |
| Clone | 3 | - | 0 |
| Earthquake | 3 | - | 243 |
| BarbLog | 2 | Barbarian x1 | 215 |
| Heal | 1 | Heal x1 | 0 |
| Snowball | 2 | - | 179 |
| RoyalDelivery | 3 | DeliveryRecruit x1 | 384 |
| GlobalClone | 3 | - | 0 |
| GoblinPartyRocket | 5 | - | 1766 |
| WarmSpell | 1 | - | 0 |
| GlobalLightning | 1 | - | 0 |
| DarkMagic | 5 | - | 1766 |
| GoblinCurse | 2 | - | 140 |
| MergeMaiden | 6 | MergeMaiden_Mounted x1 | 0 |
| King_PrincessTowers | 99 | NOT PLAYED (99 sentinel) | - |
| King_CannonTowers | 99 | NOT PLAYED (99 sentinel) | - |
| King_KnifeTowers | 99 | NOT PLAYED (99 sentinel) | - |
| King_ChefTowers | 99 | NOT PLAYED (99 sentinel) | - |

Pinned "still broken" findings
------------------------------
* Goblinstein -- spawns both `Goblinstein` and `Goblinstein_doctor` today, so
  no catalogue play path raises. `EXPECTED_KEYERROR` is pinned empty; the
  harness still records a play exception if one appears.
* RamRider -- resolves to the `Ram` row, whose `spawn_character` is
  `RamRider`; every child is named `RamRider`, resolves back to `Ram`, and
  spawns another child, so one body appears per tick. Since the spawner timer
  was ported to crforge (bbed548/0550411: it starts at SpawnStartTime on the
  visit that ends the deploy) the chain starts after the deploy: 82 bodies in
  100 ticks (was 100). Pinned as the measured runaway, not fixed.
  Re-pinned 2026-12-01 (real-mech): since 70c0402 (the spawner due gate) the
  rider is no longer spawned as a free child (crforge attaches it), so one play
  makes one body, as in the real game: `RamRider x1`. The same gate stops
  GoblinGiant's two SpearGoblinGiant riders appearing as free bodies
  (`GoblinGiant x1`; attached riders are not modelled yet).
  Re-pinned 2026-12-01 (riders): attached riders are now modelled
  (src/crsim/riders.py). The Ram's rider is a second, untargetable body whose
  row is also named `RamRider` (`RamRider x2`: the Ram body and its rider), and
  the Goblin Giant carries its two Spear Goblins (`GoblinGiant x1,
  SpearGoblinGiant x2`). Real game: both riders exist and attack (Fandom wiki
  Goblin_Giant / Ram_Rider); a consumer counting bodies per play skips
  `unit.entity.attached` (bridge/vision mark them `attached`).
* Spawners inside the 5 s window (re-pinned 2026-11-30 for the same timer
  port; test_spawner_cadence.ARRIVALS_10S is the authority): Witch and
  SuperWitch fire their 4 Skeletons at visit 39, DarkWitch its 2 Bats at 39,
  FirespiritHut its FireSpirits at 20 and SuperMiniPekka its second
  Pancakes token at 99 (39, 99, 159), so those rows now list children.
* 2026-12 (real game > crforge): the spell rows, the reworked cards (Three
  Musketeers, Heal Spirit, Graveyard), Spirit Empress / Wizard Trio and Void's
  5 elixir come from the shipped tables and Supercell notes (test_real_data_rows).
* Unplayable catalogue rows -- `SuperKnight`,
  `SkeletonWarriors_SpookyChess` and `GoblinRocketSilo` resolve to rows absent
  from every generated table, so `play_card` returns False without spending;
  the four `King_*Towers` tower-loadout rows cost the 99 sentinel so `can_play`
  refuses them. All seven are pinned.
* Playable but produces nothing -- `Clone`, `GlobalClone` and `GlobalLightning` spend and
  cycle the hand but create no body, projectile or zone and deal no damage.
  `GoblinPartyRocket` left that set 2026-12-01 (data-shipped): its projectile
  lands the chained 9999 GoblinMorphAOEDamage blast in 4 tiles (the goblin
  morph itself is not modelled).
  `RoyalDelivery` makes the `DeliveryRecruit` its projectile row names at
  the impact point, and `GoblinBarrel` now makes the three `Goblin` bodies its
  `GoblinBarrelSpell` row names (`BarrelGoblin` is the row's EXT of
  `CHARACTER.Goblin`). `BarbLog`'s rolling projectile names `Barbarian`, but a
  rolling impact is not an `impactSpawn`, so it creates no body. `Heal` now
  leaves a zone, so it is not on this list.
* Zero-HP contact tokens -- `SuperHogRider` emits `SantaPresent` and
  `SuperMiniPekka` emits `SuperMiniPekkaPancakes`; both rows carry 0 HP and no
  death payload. `Bridge.inject(0, "Rage", ...)` creates a `RageBottle` body
  with 0 HP. They are pinned as documented token rows rather than failures.
* GoldenKnight dash chain -- fixed 2026-12-01 (real-mech). The port gave every
  dash row a dasher, so the Golden Knight dashed (793 at level 11) on every
  attack and, with `dash_count` (10) never read, re-dashed the same stunned
  dummy every 5 ticks. crforge gives a dasher only to a DashCooldown row
  (CharacterEntity.java:790-791); the Golden Knight's dash is its Dashing Dash
  ability, whose chain (movement.start_dashing_attack_chain / chain_dash) counts
  each dash, refuses every target it has hit and ends at DashCount. Real game:
  its ordinary attack is a plain hit. With the sweep's attack timers held the
  row measures `dmg 0`, the EXPECTED_PLAY pin.

The pinned dictionaries below are the expected set: a future fix must update
them deliberately, not silently change a count or a damage number.
"""

import collections
import json
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim.card_data_all import CARDS, resolve

# The tile every card is played on. Rows 2..29 are the side-0 deploy area and
# this centre tile is open ground away from every tower.
TILE_X = 9000
TILE_Y = 14000
TICKS = 100
# One fixed seed per card, so every pinned body count and damage number is
# reproducible. The seed also feeds Graveyard's ring points.
SEED_BASE = 0x5EED

# Rows that must be skipped by any spawn/inject sweep because no generated
# table carries them. Their measured failure is a KeyError naming the row.
UNINJECTABLE_ROWS = frozenset((
    # TriWizards left 2026-12: Wizard Trio deploys CHARACTER.TriWizard
    # (generate_card_data.py NEW_TROOP_CARDS).
    "SuperKnight", "SkeletonWarriors_SpookyChess", "GoblinRocketSilo",
    "King_PrincessTowers", "King_CannonTowers", "King_KnifeTowers", "King_ChefTowers",
))

# Zero-HP bodies that the sweep or the inject path can create and whose row has
# no death payload at all. They are visual/support tokens, not broken bodies;
# every other zero-HP body must justify itself with a death payload.
ZERO_HP_TOKEN_ROWS = frozenset((
    "SantaPresent", "SuperMiniPekkaPancakes", "RageBottle",
))

# Cards that spend and cycle but produce no body, projectile, zone or damage.
# MergeMaiden left 2026-12: Spirit Empress deploys CHARACTER.MergeMaiden_Normal.
# Re-pinned 2026-12 (new-cards hooks in battle.py): DarkMagic and GoblinCurse
# now deal damage (card_effects), WarmSpell is an event card the ladder refuses.
NO_EFFECT_CARDS = ('Clone', 'GlobalClone', 'GlobalLightning')

# Cards whose only observable effect is a projectile that carries no damage and
# spawns no body. GoblinBarrel left this set when its impact grew the three
# Goblins its GoblinBarrelSpell row publishes.
PROJECTILE_ONLY_CARDS = ()  # GoblinPartyRocket damages since 2026-12-01 (data-shipped)

# name -> (cost, body signature, damage to the stunned dummy)
EXPECTED_PLAY = {
    'Knight': (3, 'Knight x1', 0),
    'Archer': (3, 'Archer x2', 0),
    'Goblins': (2, 'Goblin x4', 0),
    'Giant': (5, 'Giant x1', 0),
    'Pekka': (7, 'Pekka x1', 0),
    'Minions': (3, 'Minion x3', 0),
    'Balloon': (5, 'Balloon x1', 0),
    'Witch': (5, 'Skeleton x4, Witch x1', 0),
    'Barbarians': (5, 'Barbarian x5', 0),
    'Golem': (8, 'Golem x1', 0),
    'Skeletons': (1, 'Skeleton x3', 0),
    'Valkyrie': (4, 'Valkyrie x1', 0),
    'SkeletonArmy': (3, 'Skeleton x15', 0),
    'Bomber': (2, 'Bomber x1', 0),
    'Musketeer': (4, 'Musketeer x1', 0),
    'BabyDragon': (4, 'BabyDragon x1', 0),
    'Prince': (5, 'Prince x1', 0),
    'Wizard': (5, 'Wizard x1', 0),
    'MiniPekka': (4, 'MiniPekka x1', 0),
    'SpearGoblins': (2, 'SpearGoblin x3', 0),
    'GiantSkeleton': (6, 'GiantSkeleton x1', 0),
    'HogRider': (4, 'HogRider x1', 0),
    'MinionHorde': (5, 'Minion x6', 0),
    # Re-pinned 2026-12-01 (projectile-mech): the IceWizardCold spawn damage
    # (83 at level 11; real 84) lands a tick after the play.
    # 83 -> 84 (data-shipped 2026-12): the shipped Common IceWizardCold 33 at
    # the body's level 11 is the wiki's 84 (was the legacy 69 at level 3).
    'IceWizard': (3, 'IceWizard x1', 84),
    'RoyalGiant': (6, 'RoyalGiant x1', 0),
    'SkeletonWarriors': (3, 'SkeletonWarrior x3', 0),
    'Princess': (3, 'Princess x1', 0),
    'DarkPrince': (4, 'DarkPrince x1', 0),
    'ThreeMusketeers': (9, 'ThreeMusketeer_Rework x3', 0),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'LavaHound': (7, 'LavaHound x1', 0),
    'IceSpirits': (1, 'IceSpirits x1', 0),
    'FireSpirits': (1, 'FireSpirits x1', 0),
    'Miner': (3, 'Miner x1', 0),
    'ZapMachine': (6, 'ZapMachine x1', 0),
    'Bowler': (5, 'Bowler x1', 0),
    'RageBarbarian': (4, 'RageBarbarian x1', 0),
    'BattleRam': (4, 'BattleRam x1', 0),
    'InfernoDragon': (4, 'InfernoDragon x1', 0),
    'IceGolemite': (2, 'IceGolemite x1', 0),
    'MegaMinion': (3, 'MegaMinion x1', 0),
    'BlowdartGoblin': (3, 'BlowdartGoblin x1', 0),
    'GoblinGang': (3, 'Goblin x3, SpearGoblin x3', 0),
    # Re-pinned 2026-12-01 (projectile-mech): the ElectroWizardZap spawn zap
    # (192 at level 11, real 192) lands a tick after the play.
    'ElectroWizard': (4, 'ElectroWizard x1', 192),
    'AngryBarbarians': (6, 'AngryBarbarian x2', 0),
    'Hunter': (4, 'Hunter x1', 0),
    'AxeMan': (5, 'AxeMan x1', 0),
    'Assassin': (3, 'Assassin x1', 0),
    'RoyalRecruits': (7, 'Recruit x6', 0),
    'DarkWitch': (4, 'Bat x2, DarkWitch x1', 0),
    'Bats': (2, 'Bat x5', 0),
    'Ghost': (3, 'Ghost x1', 0),
    # Re-pinned 2026-12-01 (riders) from 'RamRider x1': the attached rider is a
    # second (untargetable) body with the card name RamRider; see the docstring.
    'RamRider': (5, 'RamRider x2', 0),
    'MiniSparkys': (4, 'MiniZapMachine x3', 0),
    'Rascals': (5, 'RascalBoy x1, RascalGirl x2', 0),
    'MovingCannon': (5, 'MovingCannon x1', 0),
    'MegaKnight': (7, 'MegaKnight x1', 430),  # was 268: see the docstring
    'SkeletonBalloon': (3, 'SkeletonBalloon x1', 0),
    'DartBarrell': (4, 'DartBarrell x1', 0),
    'Wallbreakers': (2, 'Wallbreaker x2', 0),
    'RoyalHogs': (5, 'RoyalHog x4', 0),
    # Re-pinned 2026-12-01 (real-mech) from 'GoblinGiant x1, SpearGoblinGiant x2':
    # since 70c0402 (the spawner due gate) the riders are SpawnAttach children
    # (crforge attaches them; attached riders are not modelled), so no free
    # SpearGoblinGiant bodies appear. Real-game gap: the riders exist and shoot.
    # Re-pinned 2026-12-01 (riders) from 'GoblinGiant x1': the two Spear
    # Goblins now ride as attached riders (riders.py). Real game: they ride and
    # throw their own spears (Fandom wiki Goblin_Giant).
    'GoblinGiant': (6, 'GoblinGiant x1, SpearGoblinGiant x2', 0),
    'Fisherman': (3, 'Fisherman x1', 0),
    'EliteArcher': (4, 'EliteArcher x1', 0),
    'ElectroDragon': (5, 'ElectroDragon x1', 0),
    'Firecracker': (3, 'Firecracker x1', 0),
    'MightyMiner': (4, 'MightyMiner x1', 0),
    'SuperWitch': (6, 'Skeleton x4, SuperWitch x1', 0),
    'ElixirGolem': (3, 'ElixirGolem1 x1', 0),
    'BattleHealer': (4, 'BattleHealer x1', 0),
    'SkeletonKing': (4, 'SkeletonKing x1', 0),
    'SuperLavaHound': (8, 'SuperLavaHound x1', 0),
    'SuperEliteArcher': (5, 'SuperEliteArcher x1', 0),
    'ArcherQueen': (5, 'ArcherQueen x1', 0),
    'SuperHogRider': (5, 'SantaPresent x1, SuperHogRider x1', 0),
    'GoldenKnight': (4, 'GoldenKnight x1', 0),
    'SuperIceGolemite': (4, 'SuperIceGolemite x1', 0),
    'Monk': (5, 'Monk x1', 0),
    'SuperArcher': (3, 'SuperArcher x2', 0),
    'RoyalRecruits_Chess': (7, 'Recruit_Chess x8', 0),
    'SkeletonDragons': (4, 'SkeletonDragon x2', 0),
    'SuperHogRiderTerry': (4, 'SuperHogRider_Terry x1', 0),
    'SuperMiniPekka': (5, 'SuperMiniPekka x1, SuperMiniPekkaPancakes x2', 0),
    'WitchMother': (4, 'WitchMother x1', 0),
    'ElectroSpirit': (1, 'ElectroSpirit x1', 0),
    'ElectroGiant': (7, 'ElectroGiant x1', 0),
    'PrinceBuff': (5, 'PrinceBuff x1', 0),
    'Phoenix': (4, 'Phoenix x1', 0),
    'LittlePrince': (3, 'LittlePrince x1', 0),
    'GoblinDemolisher': (4, 'GoblinDemolisher x1', 0),
    'GoblinMachine': (5, 'GoblinMachine x1', 0),
    'SuspiciousBush': (2, 'SuspiciousBush x1', 0),
    'Goblinstein': (5, 'Goblinstein x1, Goblinstein_doctor x1', 0),
    'GiantBuffer': (4, 'GiantBuffer x1', 0),
    'Berserker': (2, 'Berserker x1', 0),
    'BossBandit': (6, 'BossBandit x1', 0),
    'MergeMaiden_Normal': (3, 'MergeMaiden_Normal x1', 0),
    'MergeMaiden_Mounted': (6, 'MergeMaiden_Mounted x1', 0),
    'Cannon': (3, 'Cannon x1', 0),
    # Was 'GoblinHut x1': the reworked hut now releases a Spear Goblin every 2.2 s
    # while an enemy is within 6 tiles (GoblinHutLifeState port).
    'GoblinHut': (4, 'GoblinHut x1, SpearGoblin x2', 0),
    'Mortar': (4, 'Mortar x1', 0),
    'InfernoTower': (5, 'InfernoTower x1', 0),
    'BombTower': (4, 'BombTower x1', 0),
    'BarbarianHut': (6, 'Barbarian x3, BarbarianHut x1', 0),
    'Tesla': (4, 'Tesla x1', 0),
    'Elixir Collector': (6, 'Elixir Collector x1', 0),
    'Xbow': (6, 'Xbow x1', 0),
    'Tombstone': (3, 'Skeleton x3, Tombstone x1', 0),
    'FirespiritHut': (4, 'FireSpirits x1, FirespiritHut x1', 0),
    'BarbarianLauncher': (5, 'BarbarianLauncher x1', 0),
    'GoblinCage': (4, 'GoblinCage x1', 0),
    # Was 'GoblinDrill x1', 0: the card's dig now tunnels, morphs into the
    # GoblinDrill building (2 bodies of the card), hits 84 on surfacing
    # (AEO GoblinDrillDamageArea 33 at level 11) and releases a Goblin.
    'GoblinDrill': (4, 'Goblin x1, GoblinDrill x2', 84),
    'GoblinPartyHut': (5, 'GoblinPartyHut x1', 0),
    'Fireball': (4, '-', 688),
    'Arrows': (3, '-', 366),
    'Rage': (2, '-', 179),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Rocket': (6, '-', 1484),
    'GoblinBarrel': (3, 'Goblin x3', 0),
    'Freeze': (4, '-', 148),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Lightning': (6, '-', 1057),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Zap': (2, '-', 192),
    'Poison': (4, '-', 368),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Graveyard': (5, 'Skeleton x5', 0),  # Graveyard_rework: first at 2.2 s, 567 ms
    'Log': (2, '-', 268),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Tornado': (3, '-', 84),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'Clone': (3, '-', 0),
    'Earthquake': (3, '-', 243),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    # 386 -> 215 (shipped tables, see test_real_data_rows); the roll's end
    # still spawns the row's Barbarian (impact spawn).
    'BarbLog': (2, 'Barbarian x1', 215),
    # was (1, '-', 0), the retired Heal spell; since 2026-12-01 (heal-spirit) the
    # card key plays the Heal Spirit troop (card 28000016).
    'Heal': (1, 'HealSpirit x1', 0),
    'Snowball': (2, '-', 179),
    'RoyalDelivery': (3, 'DeliveryRecruit x1', 384),  # real game > crforge (2026-12, shipped tables; see test_real_data_rows)
    'GlobalClone': (3, '-', 0),
    'GoblinPartyRocket': (5, '-', 1766),  # 9999 chained blast kills the dummy (data-shipped)
    'WarmSpell': (1, '-', 0),
    'GlobalLightning': (1, '-', 0),
    # Void reworked to 5 elixir (Supercell 2026-08-04). Re-pinned 2026-12
    # (new-cards hooks): its strikes now land on the dummy (was 0).
    'DarkMagic': (5, '-', 1766),
    'GoblinCurse': (2, '-', 140),  # its curse damage lands (hooks; was 0)
    # Spirit Empress (2026-12); at the sweep's elixir the variant plays
    # its 6-elixir air option (hooks; was the ground row 'MergeMaiden x1').
    'MergeMaiden': (6, 'MergeMaiden_Mounted x1', 0),
    # Wizard Trio (2026-12): its Electro Wizard's deploy zap (192) and Ice
    # Wizard's deploy cold (84) land on the dummy, as the solo cards' do.
    'TriWizards': (7, 'ElectroWizard x1, IceWizard x1, TriWizard x1', 276),
}

# name -> (resolved row, cost, can_play, reason)
EXPECTED_NOT_PLAYED = {
    # Played first in the sweep, so it has no last card to repeat. The Mirror
    # is payable in hand but refused with nothing spent and no cycle.
    'Mirror': ('Mirror', 1, True, 'no-last-card'),
    'SuperKnight': ('SuperKnight', 4, True, 'no-generated-row'),
    'SkeletonWarriors_SpookyChess': ('SkeletonWarriors_SpookyChess', 7, True, 'no-generated-row'),
    'GoblinRocketSilo': ('GoblinRocketSilo', 7, True, 'no-generated-row'),
    # NotVisible event cards, refused on the ladder before anything is spent
    # (new-cards hooks, card_effects.EVENT_ONLY_ROWS; 2026-12).
    'TriWizards': ('TriWizard', 7, True, 'event-only'),
    'GoblinPartyRocket': ('GoblinPartyRocket', 5, True, 'event-only'),
    'WarmSpell': ('WarmSpell', 1, True, 'event-only'),
    'King_PrincessTowers': ('King_PrincessTowers', 99, False, 'cost-99-sentinel'),
    'King_CannonTowers': ('King_CannonTowers', 99, False, 'cost-99-sentinel'),
    'King_KnifeTowers': ('King_KnifeTowers', 99, False, 'cost-99-sentinel'),
    'King_ChefTowers': ('King_ChefTowers', 99, False, 'cost-99-sentinel'),
}

# Every play path that still raises, pinned by its measured exception text.
# Empty on the current engine: no catalogue card raises on play.
EXPECTED_KEYERROR = {

}

# Engine bugs pinned at their measured value so the table still detects any
# change; each has an expected-failure test holding the correct behaviour.
# Empty since the GoldenKnight dash chain fix (GoldenKnightDashChainTest).
KNOWN_ENGINE_BUGS = {
}

# Cards measured to emit zero-HP token bodies, and how many in the 5 s window.
EXPECTED_TOKENS = {
    'SuperHogRider': {'SantaPresent': 1},
    'SuperMiniPekka': {'SuperMiniPekkaPancakes': 2},
}


def shipped_cards():
    """Every playable catalogue entry: `items.spells` with an id, in file order."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "crsim", "data", "legacy", "gamedata.json")
    with open(path, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    return [card for card in gamedata["items"]["spells"] if card.get("id") is not None]


def reachable_rows(cards):
    """Every row `resolve()` answers for a catalogue card."""
    return sorted({resolve(card["name"]) for card in cards})


def body_signature(bodies):
    """A deterministic compact view of the units a play created."""
    counts = collections.Counter(card for card, _hp in bodies)
    if not counts:
        return "-"
    return ", ".join("%s x%d" % (name, counts[name]) for name in sorted(counts))


def documented_token(card):
    """Whether a zero-HP body is a token the data itself accounts for."""
    row = resolve(card)
    data = CARDS.get(row, {})
    return (row in ZERO_HP_TOKEN_ROWS
            or bool(data.get("death_damage") or data.get("death_spawn_character")
                    or data.get("death_spawn_count")))


def _position_ok(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value) and value >= 0


def measure_card(name, index):
    """Play one card for 100 ticks and return the measured observables."""
    # The sweep plays on tick 0: opt out of the battle-start lock (MATCH_RULES M8).
    bridge = B.Bridge(decks=((name,) * 8, ("Knight",) * 8), seed=SEED_BASE + index,
                      start_cooldown=False)
    battle = bridge.battle
    battle.attack_timers_held = True
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots = [0, 1, 2, 3]
    battle.sides[0].hand.queue = [4, 5, 6, 7]
    battle.sides[0].hand.cooldown_ms = 0
    result = {
        "row": resolve(name),
        "cost": battle._cost(name),
        "can_play": battle.can_play(0, name),
    }
    dummy_id = bridge.inject(1, "Knight", TILE_X, TILE_Y)
    dummy = next(unit for unit in battle.units if unit.id == dummy_id)
    dummy.stun_until_ms = 10 ** 9
    bridge.step(1)
    dummy_hp_before = dummy.hp.hit_points if dummy.hp else 0
    elixir_before = battle.sides[0].whole_elixir()
    hand_before = tuple(battle.sides[0].hand.slots)
    played = battle.play_card(0, name, TILE_X, TILE_Y)
    result["played"] = played
    result["elixir_delta"] = elixir_before - battle.sides[0].whole_elixir()
    result["hand_changed"] = tuple(battle.sides[0].hand.slots) != hand_before
    result["cycled"] = battle.sides[0].hand.slot_of(0) == -1
    result["queued_spells"] = len(battle.pending_spells)
    result["queued_spawns"] = len(battle.pending_spawns)
    result["bodies"] = []
    result["projectiles"] = []
    result["zones"] = 0
    result["events"] = 0
    result["dummy_damage"] = 0
    result["bad_positions"] = []
    result["bad_tokens"] = []
    result["error"] = None
    if not played:
        return result

    base_ids = {unit.id for unit in battle.units}
    seen = {}
    projectiles = set()
    zones = 0
    bad_positions = []
    bad_tokens = []
    try:
        for _ in range(TICKS):
            bridge.step()
            for unit in battle.units:
                if unit.id not in base_ids and unit.id not in seen:
                    seen[unit.id] = (unit.card, unit.hp.hit_points if unit.hp else None)
                if not (_position_ok(unit.entity.x) and _position_ok(unit.entity.y)):
                    bad_positions.append((unit.card, unit.entity.x, unit.entity.y))
            for projectile in battle.projectiles:
                if not (_position_ok(projectile.x) and _position_ok(projectile.y)):
                    bad_positions.append(
                        ("projectile:" + projectile.name, projectile.x, projectile.y))
                projectiles.add(projectile.name)
            for zone in battle.zones:
                if not (_position_ok(zone.x) and _position_ok(zone.y)):
                    bad_positions.append(("zone:" + zone.card, zone.x, zone.y))
            zones = max(zones, len(battle.zones))
    except Exception as caught:  # noqa: BLE001 - pinned below, not swallowed
        result["error"] = "%s: %s" % (type(caught).__name__, caught)

    result["bodies"] = list(seen.values())
    for card, hp in result["bodies"]:
        if hp is not None and hp <= 0:
            bad_tokens.append((card, hp))
        if hp is None and not documented_token(card):
            bad_tokens.append((card, "zero-hp body with no documented token row"))
    result["projectiles"] = sorted(projectiles)
    result["zones"] = zones
    result["events"] = len(bridge.events)
    result["bad_positions"] = bad_positions
    result["bad_tokens"] = bad_tokens
    dummy_hp_after = 0 if dummy.dead else (dummy.hp.hit_points if dummy.hp else 0)
    result["dummy_damage"] = dummy_hp_before - dummy_hp_after
    return result


class PlaySweepTest(unittest.TestCase):
    """Every catalogue card, played once, compared with the pinned table."""

    @classmethod
    def setUpClass(cls):
        cls.cards = shipped_cards()
        cls.results = {}
        cls.measure_problems = []
        for index, card in enumerate(cls.cards):
            name = card["name"]
            try:
                cls.results[name] = measure_card(name, index)
            except Exception as caught:  # noqa: BLE001
                cls.measure_problems.append(
                    "%s: measurement raised %s: %s"
                    % (name, type(caught).__name__, caught))
        cls.names = [card["name"] for card in cls.cards]

    def test_every_catalogue_card_matches_the_pinned_play_result(self):
        problems = list(self.measure_problems)
        for name in self.names:
            result = self.results.get(name)
            if result is None:
                problems.append("%s: no measurement recorded" % name)
                continue
            if name in EXPECTED_KEYERROR:
                if result["error"] != EXPECTED_KEYERROR[name]:
                    problems.append(
                        "%s: expected %r, measured %r"
                        % (name, EXPECTED_KEYERROR[name], result["error"]))
                continue
            if name in EXPECTED_NOT_PLAYED:
                row, cost, can_play, reason = EXPECTED_NOT_PLAYED[name]
                measured = (result["row"], result["cost"], result["can_play"],
                            result["played"], result["elixir_delta"], result["cycled"])
                expected = (row, cost, can_play, False, 0, False)
                if measured != expected:
                    problems.append(
                        "%s: unplayable card changed; expected %r measured %r (%s)"
                        % (name, expected, measured, reason))
                continue
            if name not in EXPECTED_PLAY:
                problems.append("%s: not in the pinned table" % name)
                continue
            expected = KNOWN_ENGINE_BUGS.get(name, EXPECTED_PLAY[name])
            measured = (result["cost"], body_signature(result["bodies"]),
                        result["dummy_damage"])
            if measured != expected:
                problems.append(
                    "%s: expected (cost, bodies, dmg) %r, measured %r"
                    % (name, expected, measured))
            if result["error"]:
                problems.append("%s: unexpected exception %s" % (name, result["error"]))
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    def test_every_played_card_spends_cycles_and_keeps_the_log_finite(self):
        problems = []
        for name in self.names:
            result = self.results.get(name)
            if result is None or not result["played"]:
                continue
            if result["elixir_delta"] != result["cost"]:
                problems.append("%s: spent %d, expected cost %d"
                                % (name, result["elixir_delta"], result["cost"]))
            if not result["hand_changed"]:
                problems.append("%s: the hand did not change" % name)
            if not result["cycled"]:
                problems.append("%s: the played deck index is still in hand" % name)
            if not isinstance(result["events"], int) or result["events"] > 10000:
                problems.append("%s: event count is not finite: %r"
                                % (name, result["events"]))
            if result["bad_positions"]:
                problems.append("%s: invalid position(s) %r"
                                % (name, result["bad_positions"][:3]))
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    def test_every_created_body_has_hp_or_is_a_documented_token(self):
        problems = []
        for name in self.names:
            result = self.results.get(name)
            if result is None or not result["played"]:
                continue
            if result["bad_tokens"]:
                problems.append("%s: %r" % (name, result["bad_tokens"][:3]))
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    def test_the_no_effect_and_projectile_only_sets_are_pinned(self):
        """A play that produces nothing is a pinned set, not a silent pass."""
        no_effect = set()
        projectile_only = set()
        for name in self.names:
            result = self.results.get(name)
            if result is None or not result["played"] or name in EXPECTED_KEYERROR:
                continue
            if result["bodies"] or result["zones"] or result["dummy_damage"]:
                continue
            if result["projectiles"]:
                projectile_only.add(name)
            else:
                no_effect.add(name)
        self.assertEqual(no_effect, set(NO_EFFECT_CARDS))
        self.assertEqual(projectile_only, set(PROJECTILE_ONLY_CARDS))

    def test_the_zero_hp_token_emitters_are_pinned(self):
        observed = {}
        for name in self.names:
            result = self.results.get(name)
            if result is None or not result["played"]:
                continue
            tokens = [card for card, hp in result["bodies"] if hp is None]
            if tokens:
                observed[name] = dict(collections.Counter(tokens))
        self.assertEqual(observed, EXPECTED_TOKENS)


class GoldenKnightDashChainTest(unittest.TestCase):
    """The GoldenKnight's dash chain is bounded by its row's DashCount.

    crforge CharacterEntity.chainDash (CharacterEntity.java:4376-4386 @
    1f4243c4aec474199ba83edc329b651686c350c6) ends the chain once
    ``count >= data.dashCount()`` and its validator refuses every target the
    chain has already hit (hitTargetIds, :4324-4327), so one chain never lands
    more than DashCount (10) times. The port lands 793 on the same stunned
    dummy every 5 ticks for as long as the battle runs (236 landings in 1200
    ticks). Fixed 2026-12-01 (real-mech): only a DashCooldown row has a
    dasher, so the ordinary attack no longer dashes, and the chain itself
    counts its dashes and keeps a hit list (movement.chain_dash).
    """

    def test_one_chain_lands_at_most_dash_count_times(self):
        from crsim.battle import Battle
        self.assertEqual(CARDS["GoldenKnight"]["dash_count"], 10)
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
        battle.attack_timers_held = True
        battle._spawn(1, "Knight", TILE_X, TILE_Y)
        dummy = [u for u in battle.units if u.card == "Knight" and u.side == 1][-1]
        dummy.hp.hit_points = 10 ** 7
        dummy.stun_until_ms = 10 ** 9
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots = [0, 1, 2, 3]
        self.assertTrue(battle.play_card(0, "GoldenKnight", TILE_X, TILE_Y - 1000))
        from crsim.movement import start_dashing_attack_chain
        landings = []
        previous = dummy.hp.hit_points
        started = False
        for _ in range(400):
            battle.step()
            knight = [u for u in battle.units if u.card == "GoldenKnight"]
            if not started and knight and knight[0].deploy_countdown == 0:
                # Re-pinned 2026-12-01 (real-mech): the ordinary attack no longer
                # dashes, so the chain is started as the ability starts it.
                started = start_dashing_attack_chain(knight[0])
            if dummy.hp.hit_points != previous:
                landings.append(battle.tick)
                previous = dummy.hp.hit_points
        self.assertTrue(started)
        self.assertTrue(landings)
        # The longest run of landings 5 ticks apart (one chain) is at most 10.
        longest = run = 1
        for a, b in zip(landings, landings[1:]):
            run = run + 1 if b - a == 5 else 1
            longest = max(longest, run)
        self.assertLessEqual(longest, 10)

    def test_the_ordinary_attack_is_a_plain_hit(self):
        """Real game: the Golden Knight's ordinary attack does not dash."""
        from crsim.battle import Battle
        from crsim import state as S
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
        battle._spawn(1, "Knight", TILE_X, TILE_Y, wait_ms=10 ** 6)
        dummy = battle.units[-1]
        dummy.hp.hit_points = 10 ** 6
        battle._spawn(0, "GoldenKnight", TILE_X, TILE_Y - 1500, deploy_ms=0)
        knight = battle.units[-1]
        drops = []
        previous = dummy.hp.hit_points
        for _ in range(120):
            battle.step()
            self.assertNotEqual(knight.entity.state, S.DASHING)
            if dummy.hp.hit_points != previous:
                drops.append(previous - dummy.hp.hit_points)
                previous = dummy.hp.hit_points
        self.assertTrue(drops)
        self.assertEqual(set(drops), {knight.damage})

    def _chain(self, count=12):
        from crsim.battle import Battle
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
        battle.attack_timers_held = True
        battle._spawn(0, "GoldenKnight", 1500, 12500, deploy_ms=0)
        knight = battle.units[-1]
        dummies = []
        for i in range(count):
            battle._spawn(1, "Knight", 1500 + 1300 * i, 14000, wait_ms=10 ** 6)
            dummies.append(battle.units[-1])
            dummies[-1].hp.hit_points = 10 ** 6
        battle.step()
        return battle, knight, dummies

    def test_a_dashing_dash_chain_hits_each_target_once_and_stops_at_dash_count(self):
        """crforge chainedDashStart / chainDash (CharacterEntity.java:4315-4434)."""
        from crsim.movement import start_dashing_attack_chain
        battle, knight, dummies = self._chain()
        self.assertTrue(start_dashing_attack_chain(knight))
        hits = collections.Counter()
        previous = {d.id: d.hp.hit_points for d in dummies}
        for _ in range(200):
            battle.step()
            for d in dummies:
                if d.hp.hit_points != previous[d.id]:
                    hits[d.id] += 1
                    previous[d.id] = d.hp.hit_points
        self.assertEqual(sum(hits.values()), CARDS["GoldenKnight"]["dash_count"])
        self.assertEqual(set(hits.values()), {1})
        # The chain is over: count, first vector and hit list reset, reference dropped.
        self.assertEqual(knight.target.dash_chain_count, 0)
        self.assertEqual(knight.target.hit_target_ids, [])

    def test_a_chain_refuses_a_target_it_has_hit(self):
        from crsim.movement import start_dashing_attack_chain
        battle, knight, dummies = self._chain(count=2)
        self.assertTrue(start_dashing_attack_chain(knight))
        hits = collections.Counter()
        previous = {d.id: d.hp.hit_points for d in dummies}
        for _ in range(100):
            battle.step()
            for d in dummies:
                if d.hp.hit_points != previous[d.id]:
                    hits[d.id] += 1
                    previous[d.id] = d.hp.hit_points
        # Two targets, two dashes: the chain ends rather than dash back.
        self.assertEqual(sorted(hits.values()), [1, 1])


class InjectSweepTest(unittest.TestCase):
    """Bridge.inject must take every name and row, or fail on the pinned set."""

    def test_every_catalogue_name_and_reachable_row_injects_or_is_documented(self):
        cards = shipped_cards()
        corpus = sorted({card["name"] for card in cards} | set(reachable_rows(cards)))
        self.assertEqual(set(corpus) & set(UNINJECTABLE_ROWS), set(UNINJECTABLE_ROWS))
        problems = []
        for index, name in enumerate(corpus):
            bridge = B.Bridge(decks=(("Knight",) * 8, ("Knight",) * 8), seed=0x1AEC7 + index)
            try:
                unit_id = bridge.inject(0, name, TILE_X, TILE_Y)
            except KeyError as caught:
                if name in UNINJECTABLE_ROWS:
                    expected = "no shipped stats for card %r (row %r)" % (
                        name, resolve(name))
                    if caught.args[0] != expected:
                        problems.append("%s: KeyError changed: %s" % (name, caught))
                else:
                    problems.append("%s: unexpected KeyError: %s" % (name, caught))
                continue
            except Exception as caught:  # noqa: BLE001
                problems.append("%s: inject raised %s: %s"
                                % (name, type(caught).__name__, caught))
                continue
            if name in UNINJECTABLE_ROWS:
                problems.append("%s: expected a KeyError, inject returned %r"
                                % (name, unit_id))
                continue
            if unit_id is None:
                queues = list(bridge.battle.pending_spells) + list(
                    bridge.battle.pending_spawns)
                landed = any(int(entry[3]) == TILE_X and int(entry[4]) == TILE_Y
                             for entry in queues)
                if not landed:
                    problems.append("%s: spell did not queue at the tile" % name)
                continue
            unit = next((candidate for candidate in bridge.battle.units
                         if candidate.id == unit_id), None)
            if unit is None:
                problems.append("%s: inject returned a missing unit id" % name)
                continue
            if (unit.entity.x, unit.entity.y) != (TILE_X, TILE_Y):
                problems.append("%s: body landed at (%r, %r), not the tile"
                                % (name, unit.entity.x, unit.entity.y))
            if unit.hp is not None and unit.hp.hit_points <= 0:
                problems.append("%s: injected body has no HP" % name)
            if unit.hp is None and not documented_token(unit.card):
                problems.append("%s: injected zero-HP body is not a documented token"
                                % name)
            # An attached rider (riders.py: Goblin Giant's two Spear Goblins,
            # the Ram's rider) rides the injected body and is not a body of its
            # own (bridge publishes it with attached=True), so it is not counted.
            created = [candidate for candidate in bridge.battle.units
                       if candidate.side == 0
                       and candidate.kind not in ("king", "princess")
                       and not candidate.entity.attached]
            if len(created) != 1:
                problems.append("%s: inject created %d bodies, not one"
                                % (name, len(created)))
        self.assertEqual(problems, [], "\n".join(problems[:20]))


class EventFoldTest(unittest.TestCase):
    """The small-subset fold: an event log lands the play on its tile."""

    FOLD_CARDS = ("Knight", "Fireball", "Zap", "Graveyard", "GoblinDrill", "Goblinstein")

    def _landed(self, bridge, name):
        if name in ("Fireball", "Zap", "Graveyard"):
            queues = list(bridge.battle.pending_spells) + list(
                bridge.battle.pending_spawns)
            return any(int(entry[3]) == TILE_X and int(entry[4]) == TILE_Y
                       for entry in queues)
        return any((unit.entity.x, unit.entity.y) == (TILE_X, TILE_Y)
                   and unit.side == 0 and unit.kind not in ("king", "princess")
                   for unit in bridge.battle.units)

    def test_a_small_subset_folds_through_the_event_log(self):
        problems = []
        for index, name in enumerate(self.FOLD_CARDS):
            event = {"tick": 0, "team": 0, "card_id": B.card_id(name),
                     "tile": (TILE_X, TILE_Y)}
            try:
                first = B.replay_from_seed(
                    [event], decks=(("Knight",) * 8, ("Knight",) * 8),
                    seed=0xF01D + index)
                second = B.replay_from_seed(
                    [event], decks=(("Knight",) * 8, ("Knight",) * 8),
                    seed=0xF01D + index)
            except Exception as caught:  # noqa: BLE001
                problems.append("%s: fold raised %s: %s"
                                % (name, type(caught).__name__, caught))
                continue
            if not self._landed(first, name):
                problems.append("%s: folded play did not land on the tile" % name)
            if first.snapshot() != second.snapshot():
                problems.append("%s: folding the same log twice diverged" % name)
        self.assertEqual(problems, [], "\n".join(problems[:20]))

    def test_a_spell_kind_line_folds_like_a_play(self):
        event = {"tick": 0, "team": 0, "kind": "spell", "card": "Zap",
                 "tile": (TILE_X, TILE_Y)}
        bridge = B.replay_from_seed(
            [event], decks=(("Knight",) * 8, ("Knight",) * 8), seed=0xF01D)
        queues = list(bridge.battle.pending_spells) + list(bridge.battle.pending_spawns)
        self.assertTrue(any(int(entry[3]) == TILE_X and int(entry[4]) == TILE_Y
                            for entry in queues))


if __name__ == "__main__":
    unittest.main()
