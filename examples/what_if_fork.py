"""Fork a battle and compare two answers to the same push (a what-if).

    python examples/what_if_fork.py
    python examples/what_if_fork.py --horizon 200

Red sends a Hog Rider at blue's right tower. We fork the board the moment it
crosses the bridge and try each blue answer in its own fork; the original board
is never touched. ``Bridge.fork()`` is a deep, fully independent copy, so this
is the primitive for search, repair hypotheses and counterfactual training data.
"""

import argparse

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.bridge import Bridge

ANSWERS = {
    "no answer": None,
    "Cannon in the middle": ("Cannon", 9000, 9000),
    "Knight at the tower": ("Knight", 13500, 7500),
    "Skeletons on the hog": ("Skeletons", 14500, 10500),
}


def tower(snapshot, key):
    row = snapshot["towers"][key]
    return 0 if row is None else row["hp"]


def run(horizon=300, verbose=True):
    base = Bridge(seed=7)
    hog = base.inject(1, "HogRider", 14500, 18000)
    # Step until the hog has crossed the river (y < 16000 is blue's half).
    while True:
        base.step()
        row = next(u for u in base.snapshot()["units"] if u["unit_id"] == hog)
        if row["y"] < 15000:
            break
    fork_tick = base.snapshot()["tick"]
    start_hp = tower(base.snapshot(), "0:right")

    results = {}
    for label, answer in ANSWERS.items():
        world = base.fork()
        if answer is not None:
            world.inject(0, *answer)   # what the camera would have seen blue play
        world.step(horizon)
        end = world.snapshot()
        hog_alive = any(u["unit_id"] == hog for u in end["units"])
        results[label] = (start_hp - tower(end, "0:right"), hog_alive)

    # The source board did not move while the forks ran.
    assert base.snapshot()["tick"] == fork_tick
    if verbose:
        print("forked at tick %d (hog at the bridge), each fork stepped %d ticks" % (fork_tick, horizon))
        for label, (lost, alive) in results.items():
            print("  %-22s blue right tower lost %4d hp   hog alive: %s" % (label, lost, alive))
        best = min(results, key=lambda k: results[k][0])
        print("best answer:", best)
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--horizon", type=int, default=300, help="ticks to simulate per fork")
    args = parser.parse_args(argv)
    run(args.horizon)


if __name__ == "__main__":
    main()
