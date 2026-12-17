"""Replay a recorded event log through the Bridge and print the board it implies.

    python examples/replay_event_log.py                       # the bundled sample log
    python examples/replay_event_log.py my_log.jsonl --stop-tick 600

The log is the vision wire format (``vision/harness/events.py``): one JSON object
per line, ``t`` is ``play``/``spell``/``match``/``ability``/``hand_change``/...
The engine holds no state of its own between calls: ``replay_from_seed`` folds
the whole append-only log from a seed, so the same log always gives the same board.

Unit gotcha (docs/CONTRACT.md D8): vision writes ``tile`` in **tiles** (18 x 32),
the fold reads ``tile`` in **game units** (18000 x 32000). Multiply by 1000 first,
as ``vision/harness/sim_bridge.py`` does, or every play lands in the corner.
"""

import argparse
import json
import os

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.bridge import replay_from_seed

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLE = os.path.join(HERE, "data", "sample_events.jsonl")


def read_log(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def vision_tiles_to_units(events):
    """Return copies of the play lines with ``tile`` scaled from tiles to game units."""
    out = []
    for event in events:
        event = dict(event)
        if event.get("t") in ("play", "spell") and "tile" in event:
            event["tile"] = [event["tile"][0] * 1000, event["tile"][1] * 1000]
        out.append(event)
    return out


def describe(snapshot):
    lines = ["tick %d  phase %d  elixir %s  crowns %s  game_over=%s"
             % (snapshot["tick"], snapshot["phase"], snapshot["elixir"],
                snapshot["crowns"], snapshot["game_over"])]
    for key, tower in snapshot["towers"].items():
        lines.append("  tower %-8s %s" % (key, "destroyed" if tower is None
                                          else "%d/%d" % (tower["hp"], tower["max"])))
    for unit in snapshot["units"]:
        lines.append("  unit #%-3d team %d %-14s at (%5d, %5d) hp %d/%d state %d"
                     % (unit["unit_id"], unit["team"], unit["card"], unit["x"], unit["y"],
                        unit["hp"], unit["max"], unit["state"]))
    return "\n".join(lines)


def run(path=SAMPLE, stop_tick=None, seed=0x12345678, verbose=True):
    events = vision_tiles_to_units(read_log(path))
    last_tick = max(event["tick"] for event in events)
    stop = stop_tick if stop_tick is not None else last_tick + 60
    bridge = replay_from_seed(events, seed=seed, stop_tick=stop)
    snapshot = bridge.snapshot()
    if verbose:
        print("folded %d events from %s up to tick %d" % (len(events), os.path.basename(path), stop))
        print(describe(snapshot))
        # The output bus: what the engine says happened while folding.
        kinds = {}
        for record in bridge.drain_events():
            kinds[record["kind"]] = kinds.get(record["kind"], 0) + 1
        print("output bus:", dict(sorted(kinds.items())))
    # Determinism: folding the same log again gives the identical board.
    again = replay_from_seed(events, seed=seed, stop_tick=stop).snapshot()
    assert json.dumps(again, sort_keys=True) == json.dumps(snapshot, sort_keys=True)
    return snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("log", nargs="?", default=SAMPLE)
    parser.add_argument("--stop-tick", type=int, default=None)
    parser.add_argument("--seed", type=lambda s: int(s, 0), default=0x12345678)
    args = parser.parse_args(argv)
    run(args.log, args.stop_tick, args.seed)


if __name__ == "__main__":
    main()
