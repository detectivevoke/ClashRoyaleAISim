# The Hog AI

A 2.8 Hog Cycle player built from search and hand-written judgement, with **no neural network
and no trained model**. It plays like a chess engine: on every decision it copies the battle,
plays each candidate move forward against a simulated opponent, scores the boards that come
out, and picks the best. It answers a new threat in about 50 ms and keeps thinking while the
game runs.

Deck: 2.8 Hog Cycle (Hog Rider, Musketeer, Knight, Cannon, Ice Spirit, Skeletons, Fireball,
The Log). The 2.6 Hog Cycle (Ice Golem in place of the Knight) plays with the same settings.

## Play against it

```bash
python tools/live_viewer.py
```

Open <http://localhost:8765/play>, pick an AI, pick your deck and play. The page draws the
options it is weighing on the arena while it thinks.

| Menu name | Settings on top of the base | What changes |
|---|---|---|
| **Hog AI 2** | (the base) | counter-attacks, times its Hogs, plays around X-Bows, weighs what it can still play later |
| **Hog AI 3** | `exposed=1,king=2,runner=1,paid=1` | keeps troops out of a spell's circle, lets the king tower sleep, always gives the Hog a wide look |
| **Hog AI 4** | Hog AI 3 + `bank=0.5` | prices spending from a small purse, so it keeps elixir for a Hog |
| Hog AI 5 | Hog AI 4 + `opponent=sharp,far=300` | expects to be punished and plays the best lines on to 15 s (experimental, weaker in tests) |
| Hog AI 1 | `decision:lookahead` | the first version: one 3 s look, no live thinking |

## How one decision is made

```
         the battle now
               │
   ┌───────────┴────────────┐
   │ 1. options             │  every card at the spots that matter, plus "wait"
   │ 2. opponents           │  hands they might hold, sampled from what they have shown
   │ 3. look ahead          │  each option on an exact copy of the battle, 3 s forward
   │ 4. score               │  towers, elixir, troops on the board, what is coming
   │ 5. corrections         │  hand-written judgement the score cannot see in 3 s
   │ 6. play later          │  for the best few: what we can still answer with afterwards
   └───────────┬────────────┘
               │
           best option
```

1. **Options** (`crsim.rl.search.candidates`, `crsim.rl.experts.hog28`). The 2.8 Hog rules
   name the plays a good player considers: the Hog at the bridge, a Cannon in the 4-3 spot,
   a kite, a predictive Log, an answer to a Goblin Barrel in the air. Waiting is always an option.
2. **Opponents** (`search.determinise`). We cannot see their hand or elixir, so each look is
   played against a few sampled hands that fit the cards they have shown and the 8-card cycle.
   Who plays their side is a setting: `script` (default), `habits` and `pro` (from strong
   players' games), `sharp` and `snipe` (spell our troops and punish an empty purse).
3. **Look ahead** (`crsim.bridge.Bridge.fork`). The engine is deterministic and a fork is
   one deep copy, so every option meets exactly the same futures. 60 ticks (3 s) is the default.
4. **Score** (`search.leaf_value`). Crown-tower health, elixir, and the elixir worth of what
   stands on each side.
5. **Corrections** (`decision_hold`, `decision_exposed`, `decision_siege`, `decision_bell`,
   `decision_afford`). Things a 3 s look misses: keep the Log while a Goblin Barrel is still
   in their cycle, a play must beat waiting by `edge` elixir, a troop beside a tower is worth
   less while they hold a Rocket, waking the king tower costs a lot, the last seconds of
   overtime are decided by the weakest tower.
6. **Play later** (`decision_vision.widen`). For the best few options: play on and check
   what we can still answer with at later moments. Holding back the Musketeer now is worth
   more if their next push needs it.

The always-thinking player (`decision_think`, `decision:live`) runs these looks in worker
processes, starts on the likely replies to what the opponent may play next, and keeps a
prepared answer for each. When the opponent plays, the prepared answer is usually ready.

## Settings

Every setting is a field of `crsim.rl.decision.DecisionConfig`, written as `key=value` after
the player's kind:

```python
from crsim.rl.decision import make_player

player = make_player("lookahead:horizon=60,ties=1,spots=1,incoming=1,hold=1")
```

The base of Hog AI 2 is:

```
decision:live:stages=60x1,ask=20,delay=5,react=5,horizon=60,hold=1,ties=1,spots=1,
incoming=1,edge=0.5,send=0.5,siege=160,bell=1,crossing=110,clock=240,breadth=5,pro=0.5
```

| Setting | Meaning |
|---|---|
| `horizon` | ticks each option is played forward (20 = 1 s) |
| `hold` | weight of keeping a spell or building for a card they have shown |
| `edge` | a play must beat waiting by this much elixir |
| `send` | Hog: weight of what it should still do after the look, given their likely answers |
| `siege` | look this far ahead while an X-Bow reaches our tower |
| `crossing` | look this far ahead while a troop crosses the river |
| `bell` | near the end of overtime, score by the tie-breaker |
| `breadth` | judge this many of the best options with "play later" |
| `pro` | weight of what strong players do in the same spot |
| `exposed`, `king`, `paid`, `bank` | the Hog AI 3 and 4 corrections above |
| `opponent` | who plays the simulated opponent |
| `workers` | processes for `decision:live` (0: every core but one) |

## How it was tuned

Each change was a single setting, written down with its pass rule *before* any games were
played. Two players then met the **same** boards: the same seeds, decks and bot opponents,
from both sides. The rule counts boards where one won and the other did not, and uses a
sign test. Opponents are rule and lookahead bots playing 191 strong-ladder decks (119 cards,
evolutions on) and the 2.8 and 2.6 Hog mirrors.

| Round | Result |
|---|---|
| Lookahead with corrections v plain lookahead, 2.8, 600 paired boards | **520 v 416 wins**, p < 0.001, 478 less tower damage a game |
| The same, 2.6, 297 boards | **225 v 166**, p < 0.001 |
| Hog AI 2's "play later" v without it, 417 boards | **389 v 358**, p = 0.0003, about 850 less tower damage against the tough bots |
| Hog AI 3 v Hog AI 2, 146 boards | 134 v 134: level against bots; human testers found 2 easier to punish |
| Hog AI 5's two halves v Hog AI 4, 36 boards each | 27 v 34 and 31 v 34: worse, so it is off by default |

Bots are much weaker than people: the AI wins over 90 % of games against them. In games
against human testers it wins some and loses some, and its weaknesses show there first:
too passive, spending into a Rocket, waking the king tower. Hog AI 3 and 4 came from
those games. People are still the benchmark that matters.

`tools/tune_race.py` runs these rounds. `tools/decision_eval.py` runs fixed suites
(`pro-blind`, `bait`) and reports wins, tower damage and Hog damage per game.

## Speed

On a 6-core desktop the live player has a first answer to a new threat in about 50-60 ms
(median) and settles its full answer in about 300 ms. Build the C speedups first
(`python tools/build_cext.py`): a busy board steps about 10x faster with them.

## Known issues

- With `opponent=sharp` and `far` together (Hog AI 5), the live player's far look scores
  options differently from the plain lookahead player. Each setting alone matches
  (`test_decision_think.test_later_answers_with_sharp_far` is marked as an expected failure).

## Where to go next

- A stronger simulated opponent that punishes without making the AI timid
  (`opponent=sharp` and `snipe` are a start; neither is better yet).
- Looks of 10-15 s with our own side playing well in them (`decision_far`), which today
  lose to the 3 s look.
- More human games: every correction above came from one.
