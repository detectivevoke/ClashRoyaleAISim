# crsim API

How to drive the `src/crsim` battle engine from your own code: run matches,
fold event logs, fork boards for what-ifs, and read state. Every signature below
was checked against the code. Every `python` block in this file is run by
`src/crsim/tests/test_examples.py`, as are the scripts in [`examples/`](../examples),
so a change that breaks the documented usage fails the suite.

- [Setup](#setup)
- [Coordinates and time](#coordinates-and-time)
- [`Battle`: the engine](#battle-the-engine)
- [`Bridge`: inject, fold, fork, snapshot](#bridge-inject-fold-fork-snapshot)
- [Event log schema at a glance](#event-log-schema-at-a-glance)
- [Tools](#tools)
- [Examples](#examples)
- [Gotchas](#gotchas)

The per-method contract of the Bridge (preconditions, failure modes and the
test that pins each one) is [`docs/BRIDGE_API.md`](BRIDGE_API.md). Geometry is
[`docs/COORDINATES.md`](COORDINATES.md). The vision/engine wire contract is
[`docs/CONTRACT.md`](CONTRACT.md).

## Setup

Pure Python (3.10+; the suite runs on 3.14). The engine itself needs nothing
outside the standard library. Put `src` on the path:

```bash
# from the repository root
PYTHONPATH=src python -c "from crsim.battle import Battle; print(Battle().tick)"
python examples/ladder_battle.py          # examples find src/ themselves
```

On Windows PowerShell use `$env:PYTHONPATH = "src"` instead.

## Coordinates and time

| quantity | unit |
|---|---|
| position | integer **game units**. The arena is 18000 x 32000. A tile is 1000 units (18 x 32 tiles), a routing cell is 500 |
| `y` | `y = 0` is team 0's (blue's) back row. The river is at y = 15000..17000. Team 1's King is at y = 29000 |
| bridges | x = 3500 (left) and x = 14500 (right) |
| towers | `battle.TOWER_POSITIONS[team][slot]`: King (9000, 3000/29000), princesses at x 3500/14500, y 6500/25500 |
| time | one tick = `TICK_MS` = 50 ms. A regulation match is 3600 ticks (180 s), then overtime |
| team | `0` = blue (bottom), `1` = red (top). The engine calls it `side`, the Bridge calls it `team` |

## `Battle`: the engine

```python
from crsim.battle import Battle, HOG_CYCLE_2_8, TICK_MS, TOWER_POSITIONS
```

### Construction

```text
Battle(decks=None, levels=None, seed=0x12345678, king_levels=(11, 11),
       heroes=None, id_base=0, card_levels=None, player_words=None,
       start_cooldown=False, tower_troops=None, tower_levels=None,
       slot_flags=None)
```

| argument | meaning |
|---|---|
| `decks` | `(deck0, deck1)`, each a sequence of 8 card names. Default: both sides play `HOG_CYCLE_2_8` |
| `levels` | `(level0, level1)`: each side's default card level. Default `(11, 11)`. A card never plays below its rarity's first level (Epic 6, Legendary 9, Champion 11) |
| `king_levels` | the King Towers' levels per side |
| `card_levels` | `({card: level}, {card: level})`: per-card overrides. A card is looked up by your spelling, then its row, then any alias of that row; otherwise the side's `levels` entry applies |
| `heroes` | card names whose plays spawn the card's **hero form** (for example `"MegaMinion"` spawns `MegaMinionHero`, which carries an ability charge) |
| `seed` | the battle RNG. Same seed + same plays = bit-identical match. It also deals the opening hands |
| `start_cooldown` | the real game's battle-start lock: with `True`, every play (and `can_play`) is refused for the first 4.5 s (`START_COOLDOWN_MS`, 90 ticks). Off by default on `Battle`, **on by default on `Bridge`** |
| `tower_troops` | `(sel0, sel1)`: each side's tower troop on both princess slots. A support-card name (`crsim.tower_troops.PRINCESS`, `CANNONEER`, `DAGGER_DUCHESS`, `ROYAL_CHEF`) or a plain name: `"Tower Princess"`, `"Cannoneer"`, `"Dagger Duchess"`, `"Royal Chef"`, the vision classes (`"cannoneer-tower"`, `"dagger-duchess-tower"`, `"royal-chef"`), any case, spaces/hyphens/underscores ignored. `None` (or a `None` entry) is the Tower Princess. An unknown name raises `ValueError` |
| `tower_levels` | `(level0, level1)` for the tower troops; default the `king_levels`. A level outside the troop's rarity range raises `ValueError` (Princess 1..16, Cannoneer 6..16, Dagger Duchess and Royal Chef 9..16) |
| `slot_flags` | `(flags0, flags1)`, one int per deck card: `crsim.evolution.EVOLUTION_SLOT` (1), `HERO_SLOT` (2, counting only), both, or 0. At most two evolution slots per deck. See [Evolutions](#evolutions-slot_flags) |
| `player_words` | reproduces the reference engine's hand deal for a recorded match. Leave it `None` |
| `id_base` | the first unit id minus one. Leave it at 0 |

A card can be named by its **row name** (`"Knight"`, `"FireballSpell"`), a
**client display name** (`"The Log"`, `"Mini P.E.K.K.A"`), a **vision key**
(`"hog-rider"`, `"the-log"`, `"skeleton-army"`), or a **numeric id**
(`26000000`). Every spelling of a card resolves to the same card
(`crsim.card_aliases.play_row`): `"the-log"`, `"The Log"` and `"thelog"` all
play `LogProjectileRolling`. `play_card` matches the deck slot through the same
resolution, so `play_card(0, "fireball", ...)` plays a `FireballSpell` slot.
`crsim.bridge.card_name(card)` and `card_id(card)` convert between them. An
unknown name raises `KeyError`.

```python
from crsim.battle import Battle
from crsim.bridge import Bridge
from crsim.tower_troops import DAGGER_DUCHESS

# Tower troops, by plain name or vision class; the King Tower keeps its own row.
battle = Battle(tower_troops=("Dagger Duchess", "cannoneer-tower"), seed=1)
towers = {(u.side, u.slot): (u.card, u.level, u.hp.maximum)
          for u in battle.units if u.kind in ("king", "princess")}
assert towers[(0, "left")] == ("DaggerDuchess", 11, 2768)
assert towers[(1, "right")] == ("Cannoneer", 11, 2616)
assert towers[(1, "king")] == ("KingTower", 11, 4824)
assert battle.tower_troops[0][0].name == DAGGER_DUCHESS
try:
    Battle(tower_troops=("Royal Chef", None), tower_levels=(5, 11))
except ValueError as error:
    assert "9..16" in str(error)          # a Legendary tower troop starts at level 9

# The battle-start lock: nothing is playable for the first 90 ticks (4.5 s).
locked = Battle(start_cooldown=True, seed=7)
assert locked.play_card(0, "Knight", 9000, 9000) is False
assert locked.can_play(0, "Knight") is False
for _ in range(90):
    locked.step()
assert locked.play_card(0, "knight", 9000, 9000) is True   # a vision key plays the slot
assert Bridge().battle.start_cooldown is True               # the Bridge's default
```

### Playing and stepping

| call | returns | notes |
|---|---|---|
| `play_card(side, card, x, y, delay_ms=0)` | `bool` | Pays elixir, cycles the hand and queues the units or spell. `False` (and nothing changes) if the start lock holds, the card is not in the hand, elixir is short, or the card cannot be placed. A troop aimed at an illegal tile is moved to the nearest legal one (the card's deploy mask); spells may target anywhere. A card in an evolution slot whose count has reached its cost is played evolved |
| `can_play(side, card)` | `bool` | In hand and affordable at the card's own cost |
| `play_cost(side, card)` | `int` or `None` | What a play would charge now (differs from cost only for Mirror; `None` = Mirror with nothing to repeat) |
| `can_place_troop(side, x, y)` | `bool` | The deployment-area rule: inside the arena, own half, not water, not within a live tower's or building's collision radius + 500 units |
| `step(dt=1/20, continue_after_end=False)` | `None` | Advance exactly **one** 50 ms tick. `dt` is accepted for compatibility and ignored. After `game_over` it does nothing unless `continue_after_end=True` |
| `activate_ability(unit_id)` | `bool` | Start a champion's or hero body's ability, paying its elixir cost. `False` (nothing paid) if it is refused; `battle.abilities.last_refusal` then names why for a champion or a registered hero (see [Champion and hero abilities](#champion-and-hero-abilities)) |

```python
from crsim.battle import Battle

battle = Battle(seed=7)
hand = [battle.sides[0].deck[i].name for i in battle.sides[0].hand.slots]
assert hand == ["Cannon", "Musketeer", "Knight", "LogProjectileRolling"]
# Enemy half with its towers standing: the deploy mask (real-game rule) moves
# the drop back to the nearest legal tile of your own half, (8500, 14500).
assert battle.play_card(0, "Knight", 9000, 20000) is True
assert battle.play_card(0, "The Log", 9000, 20000) is True   # display name, spell
assert battle.whole_elixir(0) == 1                            # 6 - 3 - 2
assert battle.play_card(0, "Knight", 9000, 9000) is False     # can't afford 3
for _ in range(100):
    battle.step()
assert battle.tick == 100
```

### Reading state

| what | how |
|---|---|
| clock | `battle.tick`, `battle.time_ms` |
| result | `battle.game_over`, `battle.winner` (0, 1, or `None` for a draw or a match still running), `battle.crowns(side)` (crowns *taken* by `side`), `battle.tiebreaker` |
| elixir | `battle.whole_elixir(side)` (whole elixir, what plays are checked against). The raw value is `battle.sides[side].elixir` in 1/10000 elixir; `.spent` is the running total spent |
| hand | `battle.sides[side].hand.slots` (4 deck indices, `-1` for a just-emptied slot) and `.hand.queue` (deck indices); `battle.sides[side].deck[i].name` / `.cost` |
| units | `battle.units`: every live entity, towers included. Each `Unit` has `id`, `side`, `kind` (`"king"`, `"princess"`, `"troop"`, `"building"`), `card`, `row` (the stats row; for a hero `row != card`), `hero_form`, `level`, `hp` (`HitPoints` with `.hit_points` / `.maximum`, or `None` for an HP-less entity), `dead`, `removed`, `entity.x`, `entity.y`, `entity.state` and `to_dict()` |
| towers | the units with `kind in ("king", "princess")`. Their `slot` is `"left"`, `"right"` or `"king"` |
| projectiles, spell zones | `battle.projectiles`, `battle.zones` |

`entity.state` values (`crsim/state.py`): 0 standing, 1 moving, 2 attacking,
3 dashing, 4 deploying, 5 jumping, 6/7 pathfinding, 8 clone setup.

```python
from crsim.battle import Battle

battle = Battle(seed=1)
towers = {(u.side, u.slot): u.hp.hit_points for u in battle.units if u.kind in ("king", "princess")}
assert towers[(0, "king")] == 4824 and towers[(1, "left")] == 3052   # level 11
assert (battle.crowns(0), battle.crowns(1), battle.winner) == (0, 0, None)
```

A full match loop is [`examples/ladder_battle.py`](../examples/ladder_battle.py).

### Evolutions (`slot_flags`)

A deck card in an evolution slot keeps a per-match count. A play while the count
is below the evolved row's `dark_elixir_cost` is plain and adds one; the play
that finds the count at its cost is the evolved row, and the count restarts.
With a cost of 2 (the Knight) every third play is evolved. The evolved body keeps
the base card as `unit.card` (so `card_id` and the vision class are unchanged),
has the `*_EV1` row as `unit.row` and `unit.evolved is True`. Each evolved play
is recorded in `battle.evolution.plays`. A deck without an evolution flag runs
none of this.

```python
from crsim.battle import Battle, HOG_CYCLE_2_8
from crsim.evolution import EVOLUTION_SLOT, evolved_spell

assert evolved_spell("Knight").dark_elixir_cost == 2
flags = [EVOLUTION_SLOT if card == "Knight" else 0 for card in HOG_CYCLE_2_8]
battle = Battle(slot_flags=(flags, [0] * 8), seed=7)
knights = 0
while knights < 3:
    side = battle.sides[0]
    if battle.play_card(0, "Knight", 9000, 9000):
        knights += 1
    else:                                   # cycle the hand with the other cards
        for i in side.hand.slots:
            if (i >= 0 and side.deck[i].name != "Knight"
                    and battle.play_card(0, side.deck[i].name, 9000, 9000)):
                break
    battle.step()
assert [(p.card, p.spell, p.evolved) for p in battle.evolution.plays] == [("Knight", "Knight_EV1", True)]
evo = next(u for u in battle.units if u.card == "Knight" and u.evolved)
assert evo.row == "Knight_EV1"
```

### Champion and hero abilities

`Battle.activate_ability(unit_id)` (or `Bridge.activate_ability`) runs an
ability through `crsim.abilities.AbilitySystem`, from the shipped
`[ABILITY.*]` rows (`crsim.abilities.ability_of_row(unit.row)` gives the row:
`mana_cost`, `cast_ms`, `trigger_ms`, `cooldown_ms`, `max_charges`):

- The cost is the row's `ManaCost` in whole elixir, taken when the command runs.
- Every champion and hero ability is **single-use per deployment** (`max_charges == 1`)
  except Boss Bandit's (2 charges, 3000 ms cooldown).
- A refused command pays nothing and returns `False`; `battle.abilities.last_refusal`
  is one of `"king_gone"`, `"no_unit"`, `"not_followed"` (an older copy of a
  re-deployed champion), `"deploying"`, `"casting"`, `"pending"`, `"cooldown"`,
  `"no_charges"`, `"clone"`, `"disabled"`, `"elixir"`, `"no_target"`.
- An ability cancelled before it delivers may be refunded (`RefundUntilDelivered`
  / `RefundWindow`, see the `crsim/abilities.py` docstring).
- A champion is a normal deck card (at most one per deck); a hero needs its
  card in `heroes=` so its play spawns the hero row. (A `HERO_SLOT` slot flag
  only feeds the evolution count: a card flagged both evolution and hero is
  played as its hero form and never evolves. It does not spawn the hero row.)

```python
from crsim.abilities import ability_of_row
from crsim.bridge import Bridge

deck = ("GoldenKnight", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon", "Fireball", "Log")
bridge = Bridge(decks=(deck, deck), seed=2)
assert bridge.set_hand(0, ["GoldenKnight", "Knight", "Musketeer", "Cannon"])
bridge.step(90)                                   # the Bridge's 4.5 s start lock
battle = bridge.battle
assert battle.play_card(0, "GoldenKnight", 9000, 10000)
bridge.step(30)                                   # past the deploy: a deploying champion is refused
knight = next(u for u in battle.units if u.card == "GoldenKnight")
row = ability_of_row(knight.row)
assert (row.name, row.mana_cost, row.max_charges) == ("GoldenKnightChain", 1, 1)
before = battle.whole_elixir(0)
assert battle.activate_ability(knight.id) is True
assert battle.whole_elixir(0) == before - 1       # the cost is paid on the command
assert battle.activate_ability(knight.id) is False
assert battle.abilities.last_refusal == "no_charges"   # single-use
```

A hero form:

```python
from crsim.battle import Battle

deck = ("MegaMinion", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon", "Fireball", "Log")
battle = Battle(decks=(deck, deck), heroes=("MegaMinion",), seed=2)
while not battle.can_play(0, "MegaMinion"):        # cycle the hand until it comes up
    for i in battle.sides[0].hand.slots:
        if i >= 0 and battle.play_card(0, battle.sides[0].deck[i].name, 9000, 9000):
            break
    battle.step()
battle.play_card(0, "MegaMinion", 9000, 10000)
for _ in range(30):
    battle.step()
hero = next(u for u in battle.units if u.card == "MegaMinion")
assert hero.row == "MegaMinionHero" and hero.hero_form
```

The eight champion abilities are ported (`crsim/champion_abilities.py`);
hero effects are in `crsim/hero_abilities.py` and `hero_abilities_more.py`. A
hero row with no registered effect falls back to `Battle.activate_ability`'s
legacy path (see its docstring and `docs/REAL_ABILITIES.md`).

### Projectiles, riders and pancakes in view

| what | how to read it |
|---|---|
| ordinary projectiles and spell zones | `battle.projectiles`, `battle.zones` |
| Hunter bullets, Fisherman hooks, Phoenix fireballs | `crsim.special_attacks.live_projectiles(battle)`: each has `id`, `name`, `owner`, `side`, `x`, `y`, `to_dict()` (`{id, kind: "projectile", card, player, x, y}`). They are **not** in `battle.projectiles` |
| Royal Chef pancakes in flight | `crsim.tower_troops.projectiles_in_view(battle)`: `battle.projectiles` plus the pancakes (it is `battle.projectiles` itself when no Chef is cooking) |
| attached riders (Goblin Giant's two `SpearGoblinGiant`, the Ram's `RamRider`) | units with `unit.entity.attached` true; in `Bridge.snapshot()` the row's `attached: True`. They ride the parent, are untargetable, and are not bodies of their own: skip them when counting bodies per play |

`crsim.battle_state.BattleState` (the old tile/seconds API) already merges all
three projectile sources into its `entities`.

```python
from crsim.bridge import Bridge, card_id
from crsim.special_attacks import live_projectiles
from crsim.tower_troops import projectiles_in_view

bridge = Bridge(seed=1)
bridge.inject(1, "Goblin Giant", 9000, 22000)
rows = bridge.snapshot()["units"]
assert [(u["card"], u["attached"]) for u in rows] == [
    ("GoblinGiant", False), ("SpearGoblinGiant", True), ("SpearGoblinGiant", True)]
assert [u["card_id"] for u in rows if not u["attached"]] == [card_id("Goblin Giant")]

hunter = Bridge(seed=1)
hunter.inject(0, "Hunter", 9000, 12000)
hunter.inject(1, "Knight", 9000, 15500)
for _ in range(80):
    hunter.step()
    if live_projectiles(hunter.battle):
        break
bullets = [p.to_dict() for p in live_projectiles(hunter.battle)]
assert len(bullets) == 10 and bullets[0]["card"] == "HunterProjectile"   # one volley
assert projectiles_in_view(hunter.battle) is hunter.battle.projectiles  # no Royal Chef
```

A Royal Chef throw is pinned by
`src/crsim/tests/test_tower_troops.py::RoyalChefBattleTest.test_pancakes_level_up_friendly_troops`
(idle towers throw on tick 606; the troop goes up one level).

## `Bridge`: inject, fold, fork, snapshot

```python
from crsim.bridge import Bridge, replay_from_seed, counterfactual, card_name, card_id
```

`Bridge` wraps one `Battle` (`bridge.battle`) and adds the operations a
perception system, a search or a trainer needs. It runs **no built-in
opponent**: nothing happens unless you inject or play.

```text
Bridge(decks=None, levels=None, king_levels=(11, 11), seed=0x12345678,
       heroes=None, card_levels=None, player_words=None,
       tower_troops=None, tower_levels=None, start_cooldown=True,
       slot_flags=None)
```

The arguments are `Battle`'s (see [Construction](#construction)), with one
difference: **`start_cooldown` defaults to `True`**, so a policy that plays
through `bridge.battle.play_card` meets the real 4.5 s lock. Observed plays go
through `inject*`, which the lock never touches. Pass `start_cooldown=False` for
a tick-0 play (as `CrsimEnv` does).

| call | returns | what it does |
|---|---|---|
| `inject(team, card, x, y, deploy_ticks=0)` | unit id, or `None` for a spell | Place what the camera saw. **Bypasses deck, elixir and placement rules.** `deploy_ticks` = how much of the deploy has already elapsed. Re-injecting the same card within one tile updates the existing unit instead of duplicating it |
| `inject_play(team, card, x, y, deploy_ticks=0)` | list of unit ids (`[]` for a spell) | One card **play**: every body of the card's formation (Skeleton Army's 15, Goblin Gang's 6), as `Battle.play_card` would place them, without the deck/elixir/deploy rules. A card spelling of a card the team's deck holds plays the deck's own row (`"fireball"` -> `FireballSpell`). The fold uses this |
| `inject_hero(team, card, x, y, deploy_ticks=0)` | unit id | As `inject`, but builds the hero form |
| `inject_evolved(team, card, x, y, deploy_ticks=0)` | unit id, or `None` | As `inject`, but builds the evolved row (`Knight_EV1`; `unit.card` stays `Knight`). A card with no live evolution, or whose evolution summons no body (an evolved spell), is injected plain |
| `step(count=1)` | `None` | Advance `count` ticks |
| `activate_ability(team, unit_id=None, slot=None, card=None)` | `bool` | Address a hero body by exact id, or by `card` + 0-based `slot`. Champions and heroes as `Battle.activate_ability` (elixir cost, single use). `False` = refused (spent, cooldown, elixir, ...); a body with no hero form raises `ValueError` |
| `set_hand(team, cards)` / `get_hand(team)` / `get_queue(team)` | `bool` / names | Force or read the four slots; the queue is the rest of the deck |
| `note_played_card(team, card)` | `bool` | Cycle the hand and spend elixir without placing a body. `False` if the card is not in a slot; `KeyError` if it is not in the deck. Counts evolutions like a play |
| `set_tower_hp(team, side, fraction)` / `destroy_tower(team, side)` | `True` / `bool` | `side` is `"left"`, `"right"` or `"king"`. `destroy_tower` runs the real death path (crown, King wake, retarget) |
| `snapshot()` / `observation()` | `dict` | JSON-safe board: `tick, towers, units, hands, queue, elixir, phase, crowns, game_over, winner` |
| `fork()` | `Bridge` | A fully independent deep copy. Stepping it never touches the original |
| `drain_events()` | `list` | Output bus since the last drain: `damage`, `killed`, `removed`, `tower_damage`, `tower_destroyed`, `match_end`, `inject` |
| `seed(value)` | | Re-seed. Refused (`RuntimeError`) after the first step |
| `set_clock(ticks)`, `phase()`, `set_phase(p)`, `enter_overtime()` | | Clock control. The clock never rewinds |

`snapshot()["towers"]` is keyed `"team:side"` (`"0:left"`); a destroyed tower is
`None`. Each `units` row has `unit_id, card_id, card, row, team, side, x, y,
position, hp, max, fraction, state, level, attached` (towers are excluded).
`card_id` is the card the body was **played** from: all 15 bodies of a Skeleton
Army carry 26000012, not the Skeleton's id. `card` is the body's base card, so an
evolved Knight reads `"Knight"` (the evolved row is `unit.row` on the engine
side). `attached` marks a rider (see
[Projectiles, riders and pancakes](#projectiles-riders-and-pancakes-in-view));
a rider row's `card_id` may be `None`.

```python
import json
from crsim.bridge import Bridge, card_id, card_name

bridge = Bridge(seed=1)
musketeer = bridge.inject(1, "Musketeer", 9000, 22000)
assert bridge.inject(0, "Fireball", 9000, 22000) is None      # spell: no body
bridge.step(40)
hits = [e for e in bridge.drain_events() if e["kind"] == "damage" and e["unit_id"] == musketeer]
assert hits[0]["amount"] == 688 and hits[0]["hp"] == 33         # level 11 vs level 11

snap = bridge.snapshot()
json.dumps(snap)                                                 # plain data
assert snap["towers"]["0:left"]["hp"] == 3052
assert card_id("Musketeer") == 26000014 and card_name(26000014) == "Musketeer"

what_if = bridge.fork()
what_if.step(100)
assert bridge.snapshot()["tick"] == 40 and what_if.snapshot()["tick"] == 140
```

### Folding an event log: `replay_from_seed`

```text
replay_from_seed(events, decks=None, levels=None, king_levels=(11, 11),
                 seed=0x12345678, stop_tick=None, *, tower_troops=None,
                 tower_levels=None) -> EventBridge
```

State is never accumulated across calls: you keep an append-only log and fold
it from the seed whenever you need the board. Events are sorted by `tick` (then
an optional `order`). A play at `tick` is injected after the battle reaches that
tick. `stop_tick` stops the fold there (an event exactly at `stop_tick` still
applies); without it the fold stops at the last event's tick. Folding the same
log twice is bit-identical. Unknown line kinds raise `ValueError`.

```python
from crsim.bridge import replay_from_seed

log = [
    {"t": "play", "tick": 20, "team": 0, "card": "Knight", "tile": [3500, 12000]},   # game units!
    {"t": "play", "tick": 200, "team": 1, "card": "Hog Rider", "tile": [14500, 20000]},
    {"kind": "tower_destroyed", "tick": 300, "team": 1, "side": "left"},
]
bridge = replay_from_seed(log, stop_tick=400)
snap = bridge.snapshot()
assert snap["tick"] == 400 and snap["crowns"] == {0: 1, 1: 0}
assert snap["towers"]["1:left"] is None
```

The fold places each play with `inject_play` (the card's whole formation), an
`evolved: true` play with `inject_evolved`, and a play of a card an `ability`
line declares with `inject_hero`. A `tower_hp` line writes a screen reading
(`set_tower_hp`) at its tick, so a re-fold or a checkpoint restore keeps it.
`tower_troops` / `tower_levels` are match setup, so they are keyword arguments,
not log lines (`counterfactual` takes them too):

```python
from crsim.bridge import card_id, replay_from_seed

log = [
    {"t": "play", "tick": 20, "team": 0, "card": "knight", "tile": [9000, 8000], "evolved": True},
    {"t": "play", "tick": 20, "team": 1, "card": "skeleton-army", "tile": [9000, 24000]},
    {"kind": "tower_hp", "tick": 100, "team": 1, "side": "left", "fraction": 0.5},
    {"kind": "tower_destroyed", "tick": 150, "team": 1, "side": "right"},
]
bridge = replay_from_seed(log, stop_tick=200, tower_troops=("Dagger Duchess", "Cannoneer"))
snap = bridge.snapshot()
knight = next(u for u in bridge.battle.units if u.card == "Knight")
assert (knight.row, knight.evolved) == ("Knight_EV1", True)    # the snapshot row reads "Knight"
army = [u for u in snap["units"] if u["team"] == 1]
assert {u["card_id"] for u in army} == {card_id("Skeleton Army")}  # the survivors of the swarm
assert snap["towers"]["1:left"]["hp"] == 1308                   # half of a level-11 Cannoneer's 2616
assert snap["towers"]["1:right"] is None and snap["crowns"] == {0: 1, 1: 0}

what_if = bridge.fork()                                         # the fork carries the evolved body
what_if.step(10)
assert (bridge.snapshot()["tick"], what_if.snapshot()["tick"]) == (200, 210)
assert any(u.evolved for u in what_if.battle.units)
```

### Repair search: `counterfactual`

```text
counterfactual(observed, events, alternatives, decks=None, levels=None,
               king_levels=(11, 11), seed=0x12345678, *, tower_troops=None,
               tower_levels=None) -> (best, distance, results)
```

`alternatives` is a list of `(event_index, replacement_or_None)`; `None` deletes
that event. Each candidate is folded to `observed["tick"]` and compared with the
observed snapshot. It returns the closest candidate, its distance, and every
`(index, replacement, distance)`.

```python
from crsim.bridge import replay_from_seed, counterfactual

knight = {"tick": 20, "team": 0, "card": "Knight", "tile": [3500, 12000]}
observed = replay_from_seed([knight], stop_tick=200).snapshot()   # what the camera saw
mislabelled = [dict(knight, card="Valkyrie")]                     # what the detector logged
best, distance, results = counterfactual(observed, mislabelled, [(0, None), (0, knight)])
assert best == (0, knight) and distance == 0.0
```

`examples/replay_event_log.py` folds a JSONL file, and
`examples/what_if_fork.py` compares answers with `fork()`.

## Event log schema at a glance

The wire format is pinned by `docs/CONTRACT.md` and `src/crsim/tests/test_vision_contract.py` (one JSON object
per line, `t` is the line type) and folded by `replay_from_seed`:

| line | fields | fold effect |
|---|---|---|
| play | `t: "play"` (or no `t`), `tick, team, card, tile: [x, y]`, optional `conf, source, deploy_ticks, order, evolved` | `inject_play` (the formation) at that tick. `card_id` may replace `card`. `evolved: true` injects the evolved row (`inject_evolved`); `card` stays the base card |
| spell | `t: "spell"`, same fields | queues the spell. A duplicate at the same tick and tile is dropped |
| match | `kind: "tower_destroyed"`, `tick, team, side` | death path, crown. A second line for the same tower is a no-op |
| match | `kind: "match_end"`, `tick` | clock only. The engine decides the result |
| match | `kind: "overtime"`, `tick` | moves the timeline into its overtime section (see [Gotchas](#gotchas)) |
| ability | `kind: "ability"`, `tick, team, card`, and `unit_id` or `slot` | declares `card` a hero form for every play of it, then activates the body |
| hand_change | `kind: "hand_change"`, `tick, team, cards: [4 names]` | `set_hand` |
| tower_hp | `kind: "tower_hp"`, `tick, team, side, fraction` (in (0, 1]) | `set_tower_hp` at that tick; a fallen tower stays down. Written by `crsim.rl.live.LiveObserver` from the HUD |
| repair | `t: "repair"`, `tick, edit: "re-label", from, to, why, accepted` | re-labels the earlier play it names. Append-only: a correction is a new line |
| desync | `t: "desync"`, `tick, predicted, observed, unmatched` | annotation only |

The output bus (`drain_events()`) is not a log line kind: feeding a bus
record back to the fold raises `ValueError`.

## Tools

All run from the repository root with plain `python`.

| tool | what it answers | run it |
|---|---|---|
| `tools/bench_engine.py` | Engine speed (fresh matches, recording replays, folds, forks, construction, memory) plus a SHA-256 determinism digest per scenario, so an optimisation can be proven bit-identical | `python tools/bench_engine.py --runs 3 --only fresh,replay`; `--hash-only`; `--json out.json`; `--profile fresh:busy_mirror_s3` |
| `tools/divergence.py` | First divergent tick per metric (crowns, elixir, tower HP, unit existence/position) against the checked-in streams. Those streams are crforge outputs, not real-game recordings | `python tools/divergence.py --stream real_ladder --limit 300 --no-fold`; `--stream all`; `--fail-on REGRESSION` |
| `tools/crforge_oracle.py` | Runs one scenario in crforge (Java) and crsim side by side and reports the first differing tick/entity/field. Needs a JDK and the crforge jars; see the development notes | `python tools/crforge_oracle.py --recording knight`; `--spec my.json`; `--self-check` |
| `tools/real_stats_check.py` | Every card stat where the engine disagrees with the real game (wiki/RoyaleAPI snapshot), with the likely cause | `python tools/real_stats_check.py --summary`; `python tools/real_stats_check.py Musketeer Fireball`; `--markdown`, `--json out.json` |
| `tools/verify.py` | One-command evidence dashboard: suite, replay test, divergence, optional stress, git state | `python tools/verify.py --quick`; full run without flags; `--stress` |

For example, `python tools/real_stats_check.py Musketeer Fireball` prints (at `8fbaa77`):

```text
== Fireball
  rarity           engine=Common       real=Rare         rarity_label   [wiki card page] row scaled with the Common table

== Musketeer
  first_hit_ms     engine=800          real=700          stale_2023     [wiki card page]
```

## Examples

Each script in [`examples/`](../examples) runs on its own (`python examples/<name>.py`,
`--help` for options) and is executed by `src/crsim/tests/test_examples.py`.

| script | shows | sample output |
|---|---|---|
| `ladder_battle.py` | a full bot-vs-bot match with `Battle`: decks, `play_card`, `step`, crowns, winner | `ticks=3601 (180.1 s of game time) game_over=True` / `crowns blue:red = 1:0` / `winner: blue (team 0)` |
| `replay_event_log.py` | folding a JSONL event log (`examples/data/sample_events.jsonl`) with `replay_from_seed`, converting vision tiles to game units | the board at tick 380 and the output-bus counts |
| `what_if_fork.py` | `fork()` a board once a Hog Rider crosses the bridge and score four answers | `no answer ... lost 2226 hp`, `Cannon in the middle ... lost 0 hp` |
| `fireball_vs_musketeer.py` | measuring a card interaction across levels with `card_levels` and `drain_events` | `level 11 vs 11: Musketeer 721 hp, Fireball deals 688 -> 33 left` |
| `benchmark.py` | ticks/second on a busy board and the cost of `fork()` | about 260 ticks/s (13x real time) and 8 ms per fork on the dev PC; a 2-bot Hog Cycle match runs about 560 ticks/s |
| `ascii_board.py` | rendering `snapshot()` as an 18 x 32 ASCII arena | the arena grid with towers and unit letters |

## Gotchas

- **Tile units (CONTRACT.md D8).** Vision event lines write `tile` in *tiles*
  (0..18, 0..32). `replay_from_seed` and `inject` read *game units* (0..18000,
  0..32000). Multiply vision tiles by 1000 before folding, as
  `vision/harness/sim_bridge.py` and `examples/replay_event_log.py` do. Otherwise
  every play lands near the corner, and nothing raises.
- **A lethal hit has no `damage` record.** The bus diffs HP between steps, so a
  hit that kills is reported only as `killed` (then `removed`). Read both, as
  `examples/fireball_vs_musketeer.py` does.
- **`inject` is not `play_card`.** Injection ignores elixir, the hand and the
  deploy area, so a folded board's elixir only reflects regeneration. Use
  `Battle.play_card` (or `Bridge.note_played_card`) when the economy matters.
- **Overtime does not change `phase()`.** `enter_overtime()` and an `overtime`
  line move the timeline's *section* only; the elixir rate keeps its own clock
  (2x from 120 s, 3x from 240 s), so `phase()` stays 1 when you force overtime
  early (`test_bridge_schema.py` pins phase 1). The whole match clock
  (regulation, overtime, elixir rates, tiebreaker) is tabled in
  `docs/BRIDGE_API.md` §2.9.
- **`Battle.step` is one tick.** `dt` is ignored; call it 20 times per second
  of game time, or use `Bridge.step(count)`.
- **Moving targets.** A deployed troop starts walking at once. When you measure
  an interaction, aim at a still-deploying body, or follow the unit, or the
  spell lands behind it.
- **Crowns are crowns taken.** `battle.crowns(0)` counts red towers blue has
  destroyed. Internally `crowns_lost[side]` is the reverse.
