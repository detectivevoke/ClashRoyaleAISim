"""Measure one card interaction: does Fireball kill Musketeer, at which levels?

    python examples/fireball_vs_musketeer.py
    python examples/fireball_vs_musketeer.py --levels 11 14

For each (Fireball level, Musketeer level) pair a fresh Bridge has blue cast a
Fireball, places a red Musketeer (still deploying, so standing still) under
it, and reads the hit off the output bus (``drain_events``). Per-card levels go through
``card_levels`` (one dict per team); the side default is ``levels``.
"""

import argparse

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.bridge import Bridge

SPOT = (9000, 22000)  # red's half, out of every tower's range


def cast(fireball_level, musketeer_level, max_ticks=80):
    bridge = Bridge(seed=1, card_levels=({"Fireball": fireball_level},
                                         {"Musketeer": musketeer_level}))
    # Cast first: the Fireball flies from blue's King for ~1.5 s. A spell
    # returns None and creates no body.
    cast_tick = bridge.snapshot()["tick"]
    bridge.inject(0, "Fireball", *SPOT)
    bridge.step(15)
    # Then place the Musketeer under it. deploy_ticks=0 gives it the full
    # 1000 ms (20 tick) deploy, during which it stands still, so the Fireball
    # lands on it rather than behind it.
    musketeer = bridge.inject(1, "Musketeer", *SPOT, deploy_ticks=0)
    start_hp = next(u["hp"] for u in bridge.snapshot()["units"] if u["unit_id"] == musketeer)
    bridge.drain_events()
    for _ in range(max_ticks):
        bridge.step()
        for record in bridge.drain_events():
            if record.get("unit_id") != musketeer:
                continue
            # The bus diffs HP between steps: a hit that leaves the unit alive
            # is a `damage` record; a lethal hit is reported as `killed` only.
            if record["kind"] == "damage":
                return {"start_hp": start_hp, "damage": record["amount"], "hp_left": record["hp"],
                        "flight_ticks": record["tick"] - cast_tick}
            if record["kind"] == "killed":
                return {"start_hp": start_hp, "damage": start_hp, "hp_left": 0,
                        "flight_ticks": record["tick"] - cast_tick}
    raise RuntimeError("the Fireball never hit the Musketeer")


def run(levels=(9, 11, 13, 15), verbose=True):
    table = {}
    for fb in levels:
        for mk in levels:
            table[(fb, mk)] = cast(fb, mk)
    if verbose:
        sample = table[(levels[0], levels[0])]
        print("Fireball cast to hit: %d ticks (%d ms)" % (sample["flight_ticks"], sample["flight_ticks"] * 50))
        print("rows: Fireball level, columns: Musketeer level; cell = Musketeer hp left (KILL = dead)")
        print("        " + "".join("%8d" % mk for mk in levels))
        for fb in levels:
            cells = []
            for mk in levels:
                left = table[(fb, mk)]["hp_left"]
                cells.append("%8s" % ("KILL" if left <= 0 else left))
            print("FB %3d  %s" % (fb, "".join(cells)))
        same = table[(11, 11)] if (11, 11) in table else sample
        print("level 11 vs 11: Musketeer %d hp, Fireball deals %d -> %d left"
              % (same["start_hp"], same["damage"], same["hp_left"]))
    return table


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--levels", type=int, nargs="+", default=[9, 11, 13, 15])
    args = parser.parse_args(argv)
    run(tuple(args.levels))


if __name__ == "__main__":
    main()
