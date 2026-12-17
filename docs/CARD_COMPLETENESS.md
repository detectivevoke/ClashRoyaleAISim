# Card completeness matrix

Every real-game card in `src/crsim/data/real_game/real_game_stats.json` (145: ladder
cards, champions, the event "Super" cards and the five tower troops), plus the 34 shipped
evolutions and 18 shipped hero forms, driven through a plain running `Battle` (measured 2026-12-02). Produced by `src/crsim/tests/test_card_completeness.py`
(`python test_card_completeness.py --matrix` from `src/crsim/tests`). Every ✗ below is
an entry of that file's `KNOWN_FAIL`: the suite stays green, a full fix of a check flips
its `expectedFailure` to an unexpected success, and a partial fix fails
`test_<check>_known_failures_still_fail` until the card is removed from the list.

The real game is the benchmark. Expected values come from the
real-game snapshot (Fandom card pages / Cards table, retrieved 2026-11-30); ids from the
shipped `crsim/data/legacy/gamedata.json` (englishName -> id); vision classes from
`vision/harness/dataset_classes.py` and `vision/harness/events.MULTI_UNIT_CARDS`.
Towers are silenced in every scenario so only the card under test acts.

## Checks

| check | passes when | owner of a ✗ |
|---|---|---|
| name | `play_card` by the display name is accepted | real-data |
| id | `bridge.card_id(display)` is the shipped id; a deck of `card_name(id)` plays with an effect and (troops) the real body count | bridge-tools |
| elixir | the play charges the real cost (Mirror after Knight: 4) | real-data |
| effect | something happens within 5 s: body, zone, projectile, HP change, status or displacement (no accepted-but-nothing play) | engine-battle |
| count | a troop's queued formation has the real body count (wiki Count; Goblin Gang 6, Rascals 3, Goblinstein 2) | real-data |
| damage | a stunned enemy Knight or a crown tower loses HP within 30 s (N/A: Clone, Elixir Collector, Heal, Mirror, Warmth) | engine-battle |
| dies | troop bodies die to lethal area damage; a building is gone by its real lifetime + 5 s; a spell's zones/projectiles end within 15 s | engine-battle |
| death | the real death effect (spawn / blast / rage zone / elixir) is observed after the kill (24 cards) | engine-battle |
| evo | the evolved form plays when slotted | evolutions |
| ability | a hero / champion ability is accepted and changes something vs. a no-ability twin within 3 s | hero-abilities |
| bridge | a play shows a body with the card's own id in `Bridge.snapshot()` (N/A for spells) | bridge-tools |
| vision | the detector class list has the card's sprite class | vision-train |
| multi | `MULTI_UNIT_CARDS` membership equals real body count > 1 | vision-runtime |
| tower | the tower troop can be selected for a Battle | tower-troops |

`pending` = the integration does not exist yet: `Battle` has no evolution slot
(all 34 evolutions), and neither the shared ability system (`crsim/abilities.py`
registry) nor `Battle.activate_ability`'s legacy table has an effect for Goblinstein or
Terry. A ✗ on `ability` means the card's hero/champion body was not spawned, the
activation was refused, or it was accepted and nothing observable (spawn, shot, zone,
damage, heal, form change, dash, warp, invisibility, damage reduction) differs from a
twin run without it within 3 s; heroes without a registered effect still fall back to
the legacy path, which only starts the cast.

Root causes worth knowing when reading the ✗ list:

- **Display names and formations (fixed).** Elite Barbarians, Guards, Royal Hogs, Skeleton Dragons, Spear
  Goblins, Three Musketeers, Wall Breakers, Zappies, Minion Horde, Goblin Gang,
  Skeleton Army and Royal Recruits now deploy their real body counts by display name,
  and `card_id` gives the shipped id for Goblin Gang, Minion Horde, Skeleton Army,
  Royal Recruits and The Log.
- **Bowler's hero ability** is accepted but changes nothing observable against the
  no-ability twin.
- **Bridge start lock.** `Bridge` now opens with the real 4.5 s start lock
  (`start_cooldown=True`); the matrix scenarios play on tick 0, so they build it with
  the lock off.
- **Attack lands nothing (fixed 2026-12-01/02).** Princess fired its decoy row
  (CustomFirstProjectile was dropped) and Firecracker's shell never spawned its sparks
  (both landed on main by projectile-mech, 4498c18); Berserker's damage lived only in
  its AttackSequenceList and Super Archers' arrow never carried its
  SuperArcherChargePull area (zero-damage); the Miner kept its explicit destination
  after surfacing (crforge clears it; landed by troop-mech-b, the arrival facing by
  zero-damage), shuttling back to the played point. Mortar was
  never broken: the matrix Knight sat inside its 3.5-tile blind spot, so the scenario
  now plays it 6.5 tiles back. Party Hut lasts the real 20 s; Goblinstein's two
  bodies (Monster + Doctor) are in `MULTI_UNIT_CARDS`.
- **Inert spells.** Spirit Empress (accepted, nothing in 5 s), Void, Goblin Curse,
  Party Rocket deal no damage. Void also charges 3 instead of 5.
- **Missing cards.** Minion Giant, Ronin and Vines have no row and no shipped id; Rocket
  Silo, Super Knight and Wizard Trio have an id but no playable row.

## Counts

| check | ✓ | ✗ | pending | n/a |
|---|---|---|---|---|
| name | 134 | 6 | 0 | 5 |
| id | 131 | 9 | 0 | 5 |
| elixir | 133 | 7 | 0 | 5 |
| effect | 133 | 7 | 0 | 5 |
| count | 96 | 5 | 0 | 44 |
| damage | 124 | 11 | 0 | 10 |
| dies | 132 | 8 | 0 | 5 |
| death | 24 | 0 | 0 | 121 |
| evo | 0 | 0 | 34 | 111 |
| ability | 19 | 6 | 2 | 118 |
| bridge | 110 | 6 | 0 | 29 |
| vision | 133 | 11 | 0 | 1 |
| multi | 116 | 0 | 0 | 29 |
| tower | 5 | 0 | 0 | 140 |

## ✗ by owner

### real-data (18)

| check | card | measured |
|---|---|---|
| name | Minion Giant | play_card('Minion Giant') refused (row 'Minion Giant') |
| name | Rocket Silo | play_card('Rocket Silo') refused (row 'GoblinRocketSilo') |
| name | Ronin | play_card('Ronin') refused (row 'Ronin') |
| name | Super Knight | play_card('Super Knight') refused (row 'SuperKnight') |
| name | Vines | play_card('Vines') refused (row 'Vines') |
| name | Wizard Trio | play_card('Wizard Trio') refused (row 'TriWizards') |
| elixir | Minion Giant | not playable; engine cost 99, real 4 |
| elixir | Rocket Silo | not playable; engine cost 7, real 7 |
| elixir | Ronin | not playable; engine cost 99, real 5 |
| elixir | Super Knight | not playable; engine cost 4, real 4 |
| elixir | Vines | not playable; engine cost 99, real 3 |
| elixir | Void | charged 3, real 5 |
| elixir | Wizard Trio | not playable; engine cost 7, real 7 |
| count | Minion Giant | not playable |
| count | Ronin | not playable |
| count | Spirit Empress | deploys 0 bodies, real 1 |
| count | Super Knight | not playable |
| count | Wizard Trio | not playable |

### bridge-tools (15)

| check | card | measured |
|---|---|---|
| id | Heal | no shipped card id for 'Heal' |
| id | Heal Spirit | id 28000016 deploys 0 bodies, real 1 |
| id | Minion Giant | no shipped card id for 'Minion Giant' |
| id | Rocket Silo | deck card 'GoblinRocketSilo' (id 27000017) not playable / no effect |
| id | Ronin | no shipped card id for 'Ronin' |
| id | Spirit Empress | deck card 'MergeMaiden' (id 28000025) not playable / no effect |
| id | Super Knight | deck card 'SuperKnight' (id 26000098) not playable / no effect |
| id | Vines | no shipped card id for 'Vines' |
| id | Wizard Trio | deck card 'TriWizards' (id 26000094) not playable / no effect |
| bridge | Minion Giant | no shipped card id |
| bridge | Rocket Silo | snapshot ids [], want 27000017 |
| bridge | Ronin | no shipped card id |
| bridge | Spirit Empress | snapshot ids [], want 28000025 |
| bridge | Super Knight | snapshot ids [], want 26000098 |
| bridge | Wizard Trio | snapshot ids [], want 26000094 |

### engine-battle (26)

| check | card | measured |
|---|---|---|
| effect | Minion Giant | not playable |
| effect | Rocket Silo | not playable |
| effect | Ronin | not playable |
| effect | Spirit Empress | accepted but nothing happened in 5 s |
| effect | Super Knight | not playable |
| effect | Vines | not playable |
| effect | Wizard Trio | not playable |
| damage | Barbarian Launcher | no enemy damage in 30 s |
| damage | Goblin Curse | no enemy damage in 30 s |
| damage | Minion Giant | not playable |
| damage | Party Rocket | no enemy damage in 30 s |
| damage | Rocket Silo | not playable |
| damage | Ronin | not playable |
| damage | Spirit Empress | no enemy damage in 30 s |
| damage | Super Knight | not playable |
| damage | Vines | not playable |
| damage | Void | no enemy damage in 30 s |
| damage | Wizard Trio | not playable |
| dies | Goblin Drill | no building body |
| dies | Minion Giant | not playable |
| dies | Rocket Silo | not playable |
| dies | Ronin | not playable |
| dies | Spirit Empress | no body to kill |
| dies | Super Knight | not playable |
| dies | Vines | not playable |
| dies | Wizard Trio | not playable |

### hero-abilities (4)

| check | card | measured |
|---|---|---|
| ability | Bowler | accepted; no spawn, shot, zone, damage, heal, form change, dash, warp, invisibility or damage reduction vs a no-ability twin in 3 s |
| ability | Goblins | activate_ability refused |
| ability | Knight | accepted; no spawn, shot, zone, damage, heal, form change, dash, warp, invisibility or damage reduction vs a no-ability twin in 3 s |
| ability | Tombstone | accepted; no spawn, shot, zone, damage, heal, form change, dash, warp, invisibility or damage reduction vs a no-ability twin in 3 s |

### vision-train (11)

| check | card | measured |
|---|---|---|
| vision | Heal | no detector class 'heal' |
| vision | Santa Hog Rider | no detector class 'santa-hog-rider' |
| vision | Super Archers | no detector class 'super-archers' |
| vision | Super Ice Golem | no detector class 'super-ice-golem' |
| vision | Super Knight | no detector class 'super-knight' |
| vision | Super Lava Hound | no detector class 'super-lava-hound' |
| vision | Super Magic Archer | no detector class 'super-magic-archer' |
| vision | Super Mini P.E.K.K.A. | no detector class 'super-mini-pekka' |
| vision | Super Witch | no detector class 'super-witch' |
| vision | Warmth | no detector class 'warmth' |
| vision | Wizard Trio | no detector class 'wizard-trio' |

## Matrix

✓ pass, ✗ fail (owner per column above), pending (not integrated), - not applicable.

| card | name | id | elixir | effect | count | damage | dies | death | evo | ability | bridge | vision | multi | tower |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Archer Queen | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Archers | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Arrows | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Baby Dragon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Baby Goblins | - | - | - | - | - | - | - | - | - | - | - | ✓ | - | ✓ |
| Balloon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | ✓ | - |
| Bandit | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Barbarian Barrel | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | ✗ | - | ✓ | - | - |
| Barbarian Hut | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Barbarian Launcher | ✓ | ✓ | ✓ | ✓ | - | ✗ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Barbarians | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Bats | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Battle Healer | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Battle Ram | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | pending | - | ✓ | ✓ | ✓ | - |
| Berserker | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Bomb Tower | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Bomber | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Boss Bandit | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Bowler | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✗ | ✓ | ✓ | ✓ | - |
| Cannon | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Cannon Cart | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Cannoneer | - | - | - | - | - | - | - | - | - | - | - | ✓ | - | ✓ |
| Clone | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | - | - | - | - | ✓ | - | - |
| Dagger Duchess | - | - | - | - | - | - | - | - | - | - | - | ✓ | - | ✓ |
| Dark Prince | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Dart Goblin | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Earthquake | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Electro Dragon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Electro Giant | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Electro Spirit | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Electro Wizard | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Elite Barbarians | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Elixir Collector | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Elixir Golem | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Executioner | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Fire Spirit | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Fireball | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Firecracker | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Fisherman | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Flying Machine | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Freeze | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Furnace | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Giant | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Giant Skeleton | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Giant Snowball | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | - | ✓ | - | - |
| Goblin Barrel | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | - | ✓ | - | - |
| Goblin Cage | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | pending | - | ✓ | ✓ | ✓ | - |
| Goblin Curse | ✓ | ✓ | ✓ | ✓ | - | ✗ | ✓ | - | - | - | - | ✓ | - | - |
| Goblin Demolisher | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Goblin Drill | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✗ | ✓ | pending | - | ✓ | ✓ | ✓ | - |
| Goblin Gang | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Goblin Giant | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Goblin Hut | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Goblin Machine | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Goblins | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✗ | ✓ | ✓ | ✓ | - |
| Goblinstein | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | pending | ✓ | ✓ | ✓ | - |
| Golden Knight | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✗ | ✓ | ✓ | ✓ | - |
| Golem | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Graveyard | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Guards | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Heal | ✓ | ✗ | ✓ | ✓ | - | - | ✓ | - | - | - | - | ✗ | - | - |
| Heal Spirit | ✓ | ✗ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Hog Rider | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Hunter | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Ice Golem | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | ✓ | - |
| Ice Spirit | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Ice Wizard | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Inferno Dragon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Inferno Tower | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Knight | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | ✗ | ✓ | ✓ | ✓ | - |
| Lava Hound | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Lightning | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Little Prince | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Lumberjack | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | pending | - | ✓ | ✓ | ✓ | - |
| Magic Archer | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Mega Knight | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Mega Minion | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Mighty Miner | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Miner | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Mini P.E.K.K.A. | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Minion Giant | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | - | - | - | ✗ | ✓ | ✓ | - |
| Minion Horde | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Minions | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Mirror | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | - | - | - | - | - | - | - |
| Monk | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Mortar | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Mother Witch | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Musketeer | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | ✓ | ✓ | ✓ | ✓ | - |
| Night Witch | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| P.E.K.K.A. | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Party Hut | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Party Rocket | ✓ | ✓ | ✓ | ✓ | - | ✗ | ✓ | - | - | - | - | ✓ | - | - |
| Phoenix | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Poison | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Prince | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Princess | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Rage | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Raging Prince | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Ram Rider | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Rascals | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Rocket | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Rocket Silo | ✗ | ✗ | ✗ | ✗ | - | ✗ | ✗ | - | - | - | ✗ | ✓ | ✓ | - |
| Ronin | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | - | - | - | ✗ | ✓ | ✓ | - |
| Royal Chef | - | - | - | - | - | - | - | - | - | - | - | ✓ | - | ✓ |
| Royal Delivery | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Royal Ghost | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Royal Giant | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Royal Hogs | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Royal Recruits | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Rune Giant | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Santa Hog Rider | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✗ | ✓ | - |
| Skeleton Army | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Skeleton Barrel | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | pending | - | ✓ | ✓ | ✓ | - |
| Skeleton Dragons | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Skeleton King | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | ✓ | - |
| Skeletons | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Sparky | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Spear Goblins | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Spirit Empress | ✓ | ✗ | ✓ | ✗ | ✗ | ✗ | ✗ | - | - | - | ✗ | ✓ | ✓ | - |
| Super Archers | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✗ | ✓ | - |
| Super Ice Golem | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✗ | ✓ | - |
| Super Knight | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | - | - | - | ✗ | ✗ | ✓ | - |
| Super Lava Hound | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✗ | ✓ | - |
| Super Magic Archer | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✗ | ✓ | - |
| Super Mini P.E.K.K.A. | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✗ | ✓ | - |
| Super Witch | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✗ | ✓ | - |
| Suspicious Bush | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | ✓ | ✓ | - |
| Terry | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | pending | ✓ | ✓ | ✓ | - |
| Tesla | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| The Log | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Three Musketeers | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Tombstone | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | ✓ | - | ✗ | ✓ | ✓ | ✓ | - |
| Tornado | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | - | ✓ | - | - |
| Tower Princess | - | - | - | - | - | - | - | - | - | - | - | ✓ | - | ✓ |
| Valkyrie | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | ✓ | ✓ | ✓ | ✓ | - |
| Vines | ✗ | ✗ | ✗ | ✗ | - | ✗ | ✗ | - | - | - | - | ✓ | - | - |
| Void | ✓ | ✓ | ✗ | ✓ | - | ✗ | ✓ | - | - | - | - | ✓ | - | - |
| Wall Breakers | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Warmth | ✓ | ✓ | ✓ | ✓ | - | - | ✓ | - | - | - | - | ✗ | - | - |
| Witch | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | - | ✓ | ✓ | ✓ | - |
| Wizard | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | pending | ✓ | ✓ | ✓ | ✓ | - |
| Wizard Trio | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | - | - | - | ✗ | ✗ | ✓ | - |
| X-Bow | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
| Zap | ✓ | ✓ | ✓ | ✓ | - | ✓ | ✓ | - | pending | - | - | ✓ | - | - |
| Zappies | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | - | - | - | ✓ | ✓ | ✓ | - |
