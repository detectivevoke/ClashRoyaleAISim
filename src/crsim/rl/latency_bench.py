"""Cost and accuracy of the latency projection (``crsim.rl.live``) on ``real_ladder``.

The live loop decides on a frame that is ``L`` ticks old when its action lands.
``LiveObserver`` steps the fold's engine ``L`` ticks forward before encoding.
This measures, on the checked-in real_ladder recording (a real ladder match's
tick-by-tick state, ``tests/data/replays``):

* **accuracy**: at every decision tick ``s`` (every ``every`` ticks), the board
  the policy would see

  - *stale*: the engine at ``s`` (no compensation), and
  - *projected*: the engine at ``s`` stepped ``L`` ticks with **no** play issued
    after ``s`` (the live loop cannot know them yet),

  is compared with the recording at ``s + L``, unit by unit (the engine's ids
  are the recording's: ``id_base=4999999``). Reported: mean and p90 position
  error in tiles over units in both, units the projection lacks (played inside
  the window), and the absolute tower-HP error as a fraction of the maximum.
  The engine follows the recording's own plays (the replay test's driver), so
  the residual is the engine's divergence from the real match plus the plays
  inside the window, the same for both columns: the gap between them is what
  the projection buys.
* **cost**: the wall time of stepping ``L`` ticks (what ``LiveObserver`` adds to
  a decision; it advances the fold's own cursor, no copy). The fork this
  benchmark needs to keep its reference battle untouched is timed separately
  and is *not* a live cost.

Run from ``src``::

    python -m crsim.rl.latency_bench --latency-ticks 1 2 4 6 --json latency.json
"""

import argparse
import gzip
import json
import math
import os
import time

import numpy as np

from crsim.battle import Battle
from crsim.bridge import Bridge
from crsim.scenario_levels import card_levels, hero_cards

_SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(_SRC, "crsim", "tests", "data", "replays")
GAMEDATA = os.path.join(_SRC, "crsim", "data", "legacy", "gamedata.json")
TOWER_ROWS = ("KingTower", "PrincessTower")


def load_recording(name="real_ladder"):
    with gzip.open(os.path.join(DATA, name + ".jsonl.gz"), "rt", encoding="utf-8") as f:
        frames = [json.loads(line) for line in f]
    with open(os.path.join(DATA, name + "_scenario.json"), encoding="utf-8") as f:
        scenario = json.load(f)
    return frames, scenario


def recorded_bridge(frames, scenario, level=16):
    """A Bridge whose battle is configured as test_replay's ``scenario_battle``."""
    with open(GAMEDATA, encoding="utf-8") as f:
        gamedata = json.load(f)
    id_to_name = {c["id"]: c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    decks = tuple(tuple(id_to_name[e["d"]] for e in scenario["battle"]["deck%d" % s]["sp"])
                  for s in (0, 1))
    battle = Battle(decks=decks, levels=(level, level), king_levels=(level, level),
                    id_base=4999999, card_levels=card_levels(scenario, id_to_name, gamedata),
                    heroes=hero_cards(frames))
    for side in range(2):
        battle.sides[side].hand.slots = list(frames[0]["sides"][side]["hand"])
        battle.sides[side].hand.queue = list(frames[0]["sides"][side]["queue"])
    bridge = Bridge(decks=decks)
    bridge.battle = battle
    commands = {}
    for cmd in scenario["cmd"]:
        c = cmd["c"]
        if "sel" not in c or "os" not in c["sel"]:
            continue
        commands.setdefault((c.get("t2") or c["t"]) + 1, []).append(
            (0 if c["py"] < 16000 else 1, id_to_name[c["sel"]["os"]], c["px"], c["py"]))
    return bridge, commands


def _units(battle):
    return {u.id: (u.entity.x, u.entity.y) for u in battle.units
            if not u.dead and u.kind not in ("king", "princess")}


def _towers(battle):
    return {u.id: u.hp.hit_points / u.hp.maximum for u in battle.units
            if u.kind in ("king", "princess") and not u.dead and u.hp is not None}


def _recorded(frame):
    units, towers = {}, {}
    for e in frame["entities"]:
        if e.get("row") in TOWER_ROWS:
            towers[e["id"]] = e["hp"] / e["max_hp"] if e.get("max_hp") else 0.0
        elif e.get("row") is not None:
            units[e["id"]] = (e["x"], e["y"])
    return units, towers


def _errors(board, recorded):
    units, towers = board
    rec_units, rec_towers = recorded
    dists = [math.hypot(units[i][0] - xy[0], units[i][1] - xy[1]) / 1000.0
             for i, xy in rec_units.items() if i in units]
    missing = sum(1 for i in rec_units if i not in units)
    tower_err = [abs(towers.get(i, 0.0) - f) for i, f in rec_towers.items()]
    return dists, missing, len(rec_units), tower_err


def measure(latencies=(1, 2, 4, 6), every=5, stop=None, start=20, name="real_ladder"):
    frames, scenario = load_recording(name)
    bridge, commands = recorded_bridge(frames, scenario)
    battle = bridge.battle
    last = min(len(frames) - 1, stop or len(frames) - 1)
    horizon = max(latencies)
    acc = {L: {"stale": [[], 0, 0, []], "projected": [[], 0, 0, []],
               "step_ms": [], "decisions": 0} for L in latencies}
    fork_ms = []
    for tick in range(last - horizon + 1):
        for side, card, x, y in commands.get(tick, []):
            battle.sides[side].elixir = 100000
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            battle.play_card(side, card, x, y)
        if tick >= start and tick % every == 0:
            stale = (_units(battle), _towers(battle))
            t0 = time.perf_counter()
            fork = bridge.fork()
            fork_ms.append((time.perf_counter() - t0) * 1e3)
            done = 0
            for L in sorted(latencies):
                t1 = time.perf_counter()
                fork.step(L - done)
                acc[L]["step_ms"].append((time.perf_counter() - t1) * 1e3)
                done = L
                rec = _recorded(frames[tick + L])
                projected = (_units(fork.battle), _towers(fork.battle))
                for key, board in (("stale", stale), ("projected", projected)):
                    d, m, n, t = _errors(board, rec)
                    slot = acc[L][key]
                    slot[0].extend(d)
                    slot[1] += m
                    slot[2] += n
                    slot[3].extend(t)
                acc[L]["decisions"] += 1
        battle.step()
    out = {"recording": name, "every": every, "start": start, "stop": last,
           "fork_ms_p50_not_live": float(np.median(fork_ms)) if fork_ms else 0.0,
           "latencies": {}}
    for L in latencies:
        a = acc[L]
        steps = a["step_ms"]
        # Step cost is cumulative per latency in this loop; report each L's own steps.
        row = {"latency_ms": L * 50, "decisions": a["decisions"]}
        for key in ("stale", "projected"):
            d, m, n, t = a[key]
            row[key] = {"pos_err_mean_tiles": round(float(np.mean(d)), 4) if d else None,
                        "pos_err_p90_tiles": round(float(np.percentile(d, 90)), 4) if d else None,
                        "matched_units": len(d), "missing_units": m, "recorded_units": n,
                        "tower_err_mean": round(float(np.mean(t)), 5) if t else None}
        row["step_ms_p50"] = round(float(np.median(steps)), 3) if steps else None
        row["step_ms_p95"] = round(float(np.percentile(steps, 95)), 3) if steps else None
        out["latencies"][str(L)] = row
    # The incremental cost of the largest L includes the smaller ones' steps:
    # step_ms above is the increment from the previous L. Total cost of L ticks:
    order = sorted(latencies)
    for i, L in enumerate(order):
        total = [sum(acc[k]["step_ms"][j] for k in order[:i + 1])
                 for j in range(len(acc[L]["step_ms"]))]
        out["latencies"][str(L)]["projection_ms_p50"] = round(float(np.median(total)), 3)
        out["latencies"][str(L)]["projection_ms_p95"] = round(float(np.percentile(total, 95)), 3)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--latency-ticks", type=int, nargs="+", default=[1, 2, 4, 6])
    ap.add_argument("--every", type=int, default=5)
    ap.add_argument("--stop", type=int, default=None)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    out = measure(tuple(args.latency_ticks), every=args.every, stop=args.stop)
    text = json.dumps(out, indent=2)
    print(text)
    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()
