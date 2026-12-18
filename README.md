<div align="center">

# ClashRoyaleAISim

**A fast, deterministic Clash Royale battle simulator — and a Hog Cycle AI that plays like a chess engine.**

No neural network. No training run. No GPU. It copies the battle, plays every sensible move
forward, and picks the best — about 50 ms after you play.

[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Tests](https://img.shields.io/badge/tests-238%20modules-brightgreen.svg)
![Cards](https://img.shields.io/badge/cards-145%20%2B%2034%20evos%20%2B%2018%20heroes-orange.svg)
[![GitHub stars](https://img.shields.io/github/stars/detectivevoke/ClashRoyaleAISim?style=social)](https://github.com/detectivevoke/ClashRoyaleAISim/stargazers)

<img src="docs/assets/play.jpg" alt="Playing against the Hog AI in the browser: the arena, both hands, and the options the AI is weighing drawn on the board" width="800">

<sub>Play against the Hog AI in your browser — it draws the options it is weighing on the arena.</sub>

[Quick start](#quick-start) · [The Hog AI](#the-hog-ai) · [The simulator](#the-simulator) · [Docs](#documentation) · [Contributing](#contributing)

</div>

---

## What's in the box

| | |
|---|---|
| **The simulator** (`src/crsim`) | The whole battle in fixed 50 ms ticks: pathfinding, targeting, projectiles, spells, buildings, elixir, the 8-card cycle, overtime and the tie-breaker. 145 cards, 34 evolutions, 18 hero forms, champions and tower troops, all on the game's own stat tables. Deterministic: same seed, same plays, same battle, bit for bit. |
| **The Hog AI** (`src/crsim/rl/decision*.py`) | A lookahead player for 2.8 and 2.6 Hog Cycle. Search plus hand-written judgement, tuned on thousands of paired games against bots playing 191 strong-ladder decks. |
| **A play page** (`tools/live_viewer.py`) | Play against the AI in your browser, with its thinking drawn on the arena. Or watch any two bots play. |
| **A research toolkit** | Exact battle forks for what-if questions, a replay bridge, a Gymnasium environment, PPO and AlphaZero-style training loops, a fuzzer, benchmarks and a 238-module test suite. |

| 145 cards | 34 evolutions | 18 hero forms | 238 test modules | ~400× real time |
|:---:|:---:|:---:|:---:|:---:|
| incl. champions & tower troops | each tested in a real battle | each tested in a real battle | all in the suite | with the optional C speedups |

## Quick start

```bash
git clone https://github.com/detectivevoke/ClashRoyaleAISim.git
cd ClashRoyaleAISim
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e .
python tools/build_cext.py        # optional: C speedups, up to 10x faster (needs a C compiler)
```

> Python 3.10+ and NumPy are all you need. No GPU, no model download.

**Play against the AI:**

```bash
python tools/live_viewer.py
```

Open **<http://localhost:8765/play>**, pick *Hog AI 2* and a deck, and click a card then a tile to play.
The page is served on `127.0.0.1` only.

**Run a battle from code:**

```python
from crsim.battle import Battle, HOG_CYCLE_2_8

battle = Battle(decks=(HOG_CYCLE_2_8, HOG_CYCLE_2_8), seed=7)

def hand(side):
    deck = battle.sides[side].deck
    return [deck[i].name for i in battle.sides[side].hand.slots if i >= 0]

while not battle.game_over:
    for card in hand(0):                                   # blue: Hog whenever it can,
        if card == "HogRider":                             # cycle a card when elixir is full
            battle.play_card(0, card, 14500, 14000)        # (play_card returns False if it can't)
        elif battle.whole_elixir(0) == 10:
            battle.play_card(0, card, 9000, 9000)
    battle.step()                                          # one tick = 50 ms of game time

print(battle.tick // 20, "s, winner", battle.winner, "crowns", battle.crowns(0), battle.crowns(1))
```

**Ask a what-if question:**

```bash
python examples/what_if_fork.py   # fork one board, try every answer to a Hog Rider, compare
```

## The Hog AI

The AI plays the 2.8 Hog Cycle (Hog Rider, Musketeer, Knight, Cannon, Ice Spirit, Skeletons,
Fireball, The Log) and the 2.6 (Ice Golem for the Knight). It plays one decision like this:

1. **List the options** a good Hog player would consider: the Hog at the bridge, a Cannon in
   the 4-3 spot, a kite, a predictive Log, an answer to a Goblin Barrel already in the air, or wait.
2. **Guess the opponent's hand** from the cards they have shown and the 8-card cycle.
3. **Play each option forward** 3 seconds on an exact copy of the battle, against the same sampled
   opponents, so every option is judged on the same futures.
4. **Score the boards** by towers, elixir and what is standing.
5. **Correct what a 3 s look can't see:** keep the Log while their Goblin Barrel is still in the
   cycle, don't stand troops in a Rocket's circle, don't wake the king tower, keep elixir for a Hog,
   and in the last seconds of overtime play for the tie-breaker.
6. **Check the best few against later moments:** what can we still answer with if we play this now?

The live version thinks all the time in worker processes. It prepares answers to the likely next
plays before they happen, so a reply is usually ready when you play.

| On the play page | What it adds |
|---|---|
| **Hog AI 2** | The base: counter-attacks, times its Hogs, plays around X-Bows. Strongest in tests. |
| **Hog AI 3** | Keeps troops out of Rockets, lets the king tower sleep, attacks more. |
| **Hog AI 4** | Hog AI 3, and it saves its elixir for a Hog. |
| Hog AI 1 | The first version: one 3 s look, no live thinking. |

**How good is it?** Every change was tested on paired games: two versions play the same seeds,
decks and opponents from both sides, and a sign test reads the boards where only one won.

| Test | Result |
|---|---|
| With its corrections vs plain lookahead, 2.8 Hog, 600 paired boards | **520 vs 416 wins**, p < 0.001 |
| The same with 2.6 Hog, 297 boards | **225 vs 166 wins**, p < 0.001 |
| Hog AI 2 ("play later") vs without, 417 boards | **389 vs 358 wins**, p = 0.0003, ~850 less tower damage against the toughest bots |

It wins over 90% of games against bots. Against people it wins some and loses some, and people
find its weaknesses first: it can be passive, and it can spend into a Rocket. Every correction
above came from a game against a human tester. The full write-up, with every setting, is in
**[docs/AI.md](docs/AI.md)**.

## The simulator

The engine started as a port of [crforge](https://github.com/voonhous/crforge)'s battle core, a
tick-exact Java simulator held to battles recorded in the game. Since then it has grown cards,
evolutions, heroes and champions, an exact fork, and a C fast path.

- **The real game is the benchmark.** Card numbers come from the game's tables
  (`src/crsim/data/tables`). Mechanics are checked against recorded battles, crforge's
  reference engine (`tools/crforge_oracle.py`) and measured in-game numbers
  (`docs/REAL_*.md`). Where crsim and the game still differ, the tests list it as a known gap.
- **Deterministic and forkable.** `Bridge.fork()` is one deep copy. A fork stepped N ticks equals
  its source stepped N ticks, which is what makes lookahead search fair.
- **Fast.** With the C speedups a busy board steps about 8,000 ticks a second on one core,
  about 400x real time, and a whole 3-minute bot match takes under a second. Pure Python is
  about 10x slower on the same board, with identical results. `python examples/benchmark.py`
  measures your machine.
- **Every card.** 145 cards (ladder, champions, event cards, tower troops), 34 evolutions and 18
  hero forms are each driven through a real battle by `test_card_completeness.py`; the
  matrix is in [docs/CARD_COMPLETENESS.md](docs/CARD_COMPLETENESS.md).

```bash
python examples/ladder_battle.py           # a full bot-vs-bot match, prints crowns and winner
python examples/fireball_vs_musketeer.py   # measure a card interaction across levels
python examples/replay_event_log.py        # fold a recorded play log through the Bridge
python examples/ascii_board.py             # draw a board as ASCII
python examples/benchmark.py               # ticks per second and fork cost
```

### For machine learning

```python
from crsim import env as E

env = E.CrsimEnv(opponent="cycle", frame_skip=10)
obs, info = env.reset(seed=0)
```

`crsim.env` is a Gymnasium-style environment: a dict observation (units, towers, hand, elixir)
with a card-aware action mask ([docs/ENV.md](docs/ENV.md)). `crsim.rl` holds PPO, behaviour cloning and an
AlphaZero-style loop (`pip install -e ".[rl]"` for torch and gymnasium), plus rule bots and the
lookahead players to train against.

## Repository layout

```
src/crsim/            the engine: battle, targeting, movement, combat, spells, cards
src/crsim/bridge.py   fork, snapshot, inject and replay
src/crsim/env.py      the Gymnasium-style environment
src/crsim/rl/         bots, search, the Hog AI (decision*.py), training loops
src/crsim/data/       the game's card tables, hero forms and measured real-game numbers
src/crsim/tests/      238 test modules
tools/                play page, benchmarks, fuzzer, tuning and evaluation scripts
examples/             small scripts that run with no setup
docs/                 API, AI, environment, coordinates, mechanics and research notes
```

## Documentation

| | |
|---|---|
| [docs/API.md](docs/API.md) | Driving the engine and the Bridge from code, the event log, the gotchas |
| [docs/AI.md](docs/AI.md) | How the Hog AI decides, its settings, how it was tuned |
| [docs/ENV.md](docs/ENV.md) | The RL environment: observation, actions, masks, rewards |
| [docs/COORDINATES.md](docs/COORDINATES.md) | Game units, tiles, sides and time |
| [docs/MATCH_RULES.md](docs/MATCH_RULES.md) | Elixir, overtime, the tie-breaker |
| [docs/HOG28_PLAYBOOK.md](docs/HOG28_PLAYBOOK.md) | The 2.8 Hog mechanisms the AI knows, checked in the sim |
| `docs/REAL_*.md` | Real-game numbers and where each came from |

## Tests

```bash
python tools/run_suite.py --quick    # every module in parallel, without the slow tier
python tools/run_suite.py            # everything (a few minutes on 6 cores)
```

The runner exits non-zero only for a failure not listed in `tools/known_red.txt`. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the perf guard and the rules for card changes.

## Status and limits

- **Not every interaction is exact yet.** The card matrix and the known-gap tests say where
  crsim and the game still differ. Reports with a seed and a play log are very welcome.
- **The AI plays Hog Cycle only.** The search and the corrections are general, but the
  candidate moves and the tuning are for Hog.
- **Card data is for one game version** (data 16.635.8). Balance changes since then are not in.
- **This is a simulator, not a bot for the live game.** It never connects to Supercell's
  servers, and using automation in the real game breaks Supercell's terms of service.

## Contributing

Issues and pull requests are welcome; start with [CONTRIBUTING.md](CONTRIBUTING.md). The most
useful thing you can send is a battle where crsim and the real game disagree, with a seed and the plays.

If you find this useful or fun, a star helps other Clash Royale and game-AI people find it.

## License

Apache 2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE). The card statistics are Supercell's
game data and are not covered by this licence; see the disclaimer below.

## Credits

This project stands on other people's work.

- **[Jason-XII/clash-royale-simulator](https://github.com/Jason-XII/clash-royale-simulator)** by
  Jason-XII. The original Clash Royale simulator this project started from, with its battle logic,
  pathfinding, pygame visualizer and RL environment. The card catalogue in `src/crsim/data/legacy`
  comes from it. Project video: <https://www.bilibili.com/video/BV1n3uZ6WE5P/>.
- **[crforge](https://github.com/voonhous/crforge)** by voonhous (Apache 2.0). A tick-exact Java
  Clash Royale simulator. `src/crsim`'s battle core is a port of it (commit `1f4243c`), the
  recorded battles in the tests come from its examples, and `tools/crforge_oracle.py` checks
  crsim against it.
- **[A1A2CV3/IL_Replay_1115](https://huggingface.co/datasets/A1A2CV3/IL_Replay_1115)** on Hugging Face.
  The public dataset of top-ladder replays behind the AI's "what strong players do" counts.
  Only aggregate counts are included, no replays.
- *Learning to Play Imperfect-Information Games by Imitating an Oracle Planner*
  ([arXiv:2012.12186](https://arxiv.org/abs/2012.12186)), the background for why a fast simulator matters.
- The Clash Royale community. Card numbers were cross-checked against the
  [Clash Royale Wiki](https://clashroyale.fandom.com/) (CC BY-SA), and the Hog AI's playbook draws on
  public 2.6 and 2.8 Hog guides.

**Disclaimer.** Clash Royale is a game created and published by Supercell Oy. "Clash Royale",
"Supercell" and related names, characters and imagery are trademarks of Supercell Oy. crsim is an
independent fan-made simulator for education and research. It is not affiliated with, endorsed,
sponsored or specifically approved by Supercell, and Supercell is not responsible for it. Game data
is used under [Supercell's Fan Content Policy](https://supercell.com/en/fan-content-policy/).
