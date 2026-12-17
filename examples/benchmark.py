"""Measure engine speed in ticks per second (one tick = 50 ms of game time).

    python examples/benchmark.py                 # 2000 ticks of a busy bot match
    python examples/benchmark.py --ticks 200 --fork-trials 5

Reports raw ``Battle.step`` throughput on a board with plenty of units, the
speed-up over real time, and the cost of one ``Bridge.fork()``. For the full,
hashed benchmark suite use ``python tools/bench_engine.py``.
"""

import argparse
import random
import time

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.battle import Battle, TICK_MS
from crsim.bridge import Bridge

BUSY = ("Knight", "Musketeer", "Valkyrie", "Minions",
        "SkeletonArmy", "Witch", "Archers", "Bomber")


def busy_battle(seed=3):
    return Battle(decks=(BUSY, BUSY), seed=seed)


def drive(battle, ticks, rng):
    """Step `ticks` times, letting both sides dump cards at the bridges."""
    for _ in range(ticks):
        if battle.tick % 30 == 0:
            for side in (0, 1):
                deck = battle.sides[side].deck
                for index in battle.sides[side].hand.slots:
                    if index >= 0 and battle.play_card(
                            side, deck[index].name, rng.choice((3500, 14500)),
                            13000 if side == 0 else 19000):
                        break
        battle.step(continue_after_end=True)


def run(ticks=2000, fork_trials=20, verbose=True):
    battle = busy_battle()
    rng = random.Random(0)
    drive(battle, 200, rng)  # warm up and fill the board
    units = sum(1 for unit in battle.units if unit.kind not in ("king", "princess"))

    started = time.perf_counter()
    drive(battle, ticks, rng)
    elapsed = time.perf_counter() - started
    ticks_per_second = ticks / elapsed

    bridge = Bridge(decks=(BUSY, BUSY), seed=3)
    bridge.battle = battle  # wrap the busy board so we fork a realistic state
    started = time.perf_counter()
    for _ in range(fork_trials):
        bridge.fork()
    fork_ms = (time.perf_counter() - started) * 1000 / fork_trials

    result = {"ticks": ticks, "seconds": elapsed, "ticks_per_second": ticks_per_second,
              "realtime_x": ticks_per_second * TICK_MS / 1000, "fork_ms": fork_ms,
              "units_at_start": units}
    if verbose:
        print("stepped %d ticks in %.2f s (%d non-tower units on the board at the start)"
              % (ticks, elapsed, units))
        print("%.0f ticks/s = %.0fx real time" % (ticks_per_second, result["realtime_x"]))
        print("Bridge.fork(): %.2f ms each (%d trials)" % (fork_ms, fork_trials))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ticks", type=int, default=2000)
    parser.add_argument("--fork-trials", type=int, default=20)
    args = parser.parse_args(argv)
    run(args.ticks, args.fork_trials)


if __name__ == "__main__":
    main()
