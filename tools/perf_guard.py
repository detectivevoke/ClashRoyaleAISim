#!/usr/bin/env python3
"""Engine performance regression guard (CPU ms/tick against a committed baseline).

Every millisecond of ``Battle.step`` is paid millions of times in RL training, and
many hooks land in battle.py with the claim "zero cost when the content is
absent". This guard checks the claim with numbers:

  * the ``tools/bench_engine.py`` fresh battles (4 decks/seeds, run to the end)
    and the two recording replays;
  * ``content_heavy``: one battle with every kind of special content in play at
    once: champions (Golden Knight, Monk, both activated), heroes (Knight,
    Musketeer, Valkyrie, Mega Minion, Ice Wizard), tower troops (Dagger Duchess
    vs Royal Chef), riders (Ram Rider, Goblin Giant), newer cards (Berserker,
    Goblin Demolisher, Suspicious Bush, Phoenix, Rune Giant, Battle Healer) and
    evolutions (Goblin Giant, Knight, Valkyrie, Wizard evolution slots through
    ``Battle(slot_flags=...)``, crsim.evolution);
  * ``bridge_step`` / ``bridge_step_obs``: ``Bridge.step`` alone and with
    ``Bridge.observation()`` after every tick;
  * ``env_step``: ``CrsimEnv.step`` (frame_skip 5, random opponent, random
    legal learner), reported per engine tick.

The measure is process CPU time (``time.process_time``), never wall time (the
machine is shared and heavily loaded), and the reported figure is the MIN over
``--runs`` interleaved repetitions (run 1 of every scenario, then run 2, ...),
which is the least noisy estimate of the true cost under load.

Each scenario also prints a determinism digest (SHA-256 of the board after every
tick, ``bench_engine.BoardHasher``) so a "pure speed" change can be shown to be
bit-identical; a digest change is reported, not failed (behaviour fixes move it).

Usage:
    python tools/perf_guard.py                  # compare against tools/perf_baseline.json
    python tools/perf_guard.py --runs 7 --tolerance 0.10
    python tools/perf_guard.py --only content_heavy,env_step
    python tools/perf_guard.py --quick          # skip the replays, 3 runs
    python tools/perf_guard.py --update         # re-write the baseline (after a
                                                # deliberate, reviewed cost change)
    CRSIM_BENCH_SRC=/copy/src python tools/perf_guard.py ...  # A/B a source copy

Exit status: 0 when every scenario is within tolerance, 1 when one regressed.
The per-hook zero-cost rule (no call into abilities/evolutions/tower_troops/
riders/... during a plain battle's step) is a unit test:
src/crsim/tests/test_zero_cost_hooks.py. See the development notes.
"""

import argparse
import datetime
import gc
import json
import os
import platform
import random
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import bench_engine as BE  # noqa: E402  (sets sys.path for src/ and src/crsim/tests)
from crsim.battle import Battle  # noqa: E402
from crsim.bridge import Bridge  # noqa: E402
from crsim import tower_troops as TT  # noqa: E402
from crsim.match_side import EVOLUTION_SLOT  # noqa: E402

BASELINE = os.path.join(_HERE, "perf_baseline.json")
DEFAULT_TOLERANCE = 0.15

# ---------------------------------------------------------------------------
# scenarios: each returns (ticks, cpu_seconds, digest or None)
# ---------------------------------------------------------------------------


def _fresh(name, hasher=None):
    battle, ticks, cpu, _step = BE.run_fresh(name, on_tick=hasher)
    return ticks, cpu


def _replay(rec, hasher=None):
    _battle, ticks, cpu, _step = BE.run_replay(rec, on_tick=hasher)
    return ticks, cpu


_EVO = EVOLUTION_SLOT
CONTENT_DECKS = (
    ("GoldenKnight", "RamRider", "GoblinGiant", "Knight", "Musketeer", "Berserker",
     "GoblinDemolisher", "SuspiciousBush"),
    ("Monk", "Valkyrie", "MegaMinion", "IceWizard", "BattleHealer", "Wizard",
     "Phoenix", "RuneGiant"),
)
# Evolution slots (crsim.evolution): Goblin Giant + Knight, Valkyrie + Wizard.
CONTENT_SLOT_FLAGS = ((0, 0, _EVO, _EVO, 0, 0, 0, 0), (0, _EVO, 0, 0, 0, _EVO, 0, 0))
CONTENT_HEROES = ("Musketeer", "MegaMinion", "IceWizard")
CONTENT_TOWERS = (TT.DAGGER_DUCHESS, TT.ROYAL_CHEF)
CONTENT_TICKS = 3000
CONTENT_SEED = 7
ABILITY_EVERY_TICKS = 40


def run_content(hasher=None):
    """Champions, heroes, tower troops, riders, new cards and evolutions at once."""
    cpu_started = time.process_time()
    battle = Battle(decks=CONTENT_DECKS, seed=CONTENT_SEED, heroes=CONTENT_HEROES,
                    tower_troops=CONTENT_TOWERS, slot_flags=CONTENT_SLOT_FLAGS)
    driver = random.Random(CONTENT_SEED * 7919)
    for tick in range(CONTENT_TICKS):
        if battle.game_over:
            break
        if tick % BE.PLAY_EVERY_TICKS == 0:
            for side in (0, 1):
                BE._try_play(battle, side, driver)
        if tick % ABILITY_EVERY_TICKS == 0:
            for unit in list(battle.units):
                if (getattr(unit, "ability_charges", 0) and not unit.dead
                        and not unit.removed):
                    battle.activate_ability(unit.id)
        battle.step()
        if hasher is not None:
            hasher(battle)
    return battle.tick, time.process_time() - cpu_started


BRIDGE_SEED = 11
BRIDGE_TICKS = 2000


def run_bridge(observe, hasher=None):
    """``Bridge.step`` (and ``observation()`` each tick when ``observe``)."""
    cpu_started = time.process_time()
    bridge = Bridge(decks=(BE.HOG, BE.BEATDOWN), seed=BRIDGE_SEED)
    driver = random.Random(BRIDGE_SEED)
    for tick in range(BRIDGE_TICKS):
        if bridge.battle.game_over:
            break
        if tick % BE.PLAY_EVERY_TICKS == 0:
            for side in (0, 1):
                BE._try_play(bridge.battle, side, driver)
        bridge.step()
        if observe:
            bridge.observation()
        if hasher is not None:
            hasher(bridge.battle)
    return bridge.battle.tick, time.process_time() - cpu_started


ENV_SEED = 5
ENV_STEPS = 500


def run_env(hasher=None):
    """``CrsimEnv.step`` with a seeded random legal learner; cost per engine tick."""
    import numpy as np
    from crsim.env import CrsimEnv
    cpu_started = time.process_time()
    env = CrsimEnv(decks=(BE.HOG, BE.BUSY), opponent="random", frame_skip=5)
    env.reset(seed=ENV_SEED)
    rng = np.random.default_rng(ENV_SEED)
    for _ in range(ENV_STEPS):
        mask = env.action_masks()
        legal = np.flatnonzero(mask)
        action = int(legal[rng.integers(len(legal))]) if rng.random() < 0.2 else 0
        _obs, _reward, terminated, truncated, _info = env.step(action)
        if hasher is not None:
            hasher(env.bridge.battle)
        if terminated or truncated:
            break
    return env.bridge.battle.tick, time.process_time() - cpu_started


def scenarios(quick=False):
    """name -> callable(hasher=None) -> (ticks, cpu_seconds). Recordings load once."""
    table = {}
    for name in BE.FRESH:
        table["fresh:" + name] = (lambda n: lambda hasher=None: _fresh(n, hasher))(name)
    if not quick:
        for name in BE.RECORDINGS:
            rec = BE.load_recording(name)
            table["replay:" + name] = (lambda r: lambda hasher=None: _replay(r, hasher))(rec)
    table["content_heavy"] = run_content
    table["bridge_step"] = lambda hasher=None: run_bridge(False, hasher)
    table["bridge_step_obs"] = lambda hasher=None: run_bridge(True, hasher)
    table["env_step"] = run_env
    return table


# ---------------------------------------------------------------------------
# measurement
# ---------------------------------------------------------------------------


def measure(table, runs):
    """Interleaved runs; per scenario the ticks and the MIN cpu ms/tick."""
    samples = {name: [] for name in table}
    ticks = {}
    for run in range(runs):
        for name, fn in table.items():
            gc.collect()
            n, cpu = fn()
            ticks[name] = n
            samples[name].append(cpu)
        print("  run %d/%d done" % (run + 1, runs), file=sys.stderr)
    return {name: {"ticks": ticks[name],
                   "ms_per_tick": min(samples[name]) / max(1, ticks[name]) * 1000.0,
                   "spread": (max(samples[name]) - min(samples[name])) / min(samples[name])
                   if min(samples[name]) > 0 else 0.0}
            for name in table}


def digests(table):
    out = {}
    for name, fn in table.items():
        hasher = BE.BoardHasher()
        fn(hasher)
        out[name] = hasher.hexdigest()
    return out


def load_baseline(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def compare(results, baseline, tolerance):
    """Prints the table; returns the regressed scenario names."""
    base = (baseline or {}).get("scenarios", {})
    regressed = []
    print("\n  %-30s %6s %10s %10s %8s  %s"
          % ("scenario", "ticks", "base ms/t", "now ms/t", "ratio", "status"))
    for name, row in results.items():
        ref = base.get(name)
        if ref is None:
            print("  %-30s %6d %10s %10.4f %8s  NEW (no baseline)"
                  % (name, row["ticks"], "-", row["ms_per_tick"], "-"))
            continue
        ratio = row["ms_per_tick"] / ref["ms_per_tick"] if ref["ms_per_tick"] else 1.0
        status = "ok"
        if ratio > 1.0 + tolerance:
            status = "REGRESSED (> +%d%%)" % round(tolerance * 100)
            regressed.append(name)
        elif ratio < 1.0 - tolerance:
            status = "faster (consider --update)"
        notes = []
        if row["ticks"] != ref.get("ticks"):
            notes.append("ticks %s->%d" % (ref.get("ticks"), row["ticks"]))
        if "digest" in row and ref.get("digest") and row["digest"] != ref["digest"]:
            notes.append("digest changed")
        print("  %-30s %6d %10.4f %10.4f %8.3f  %s%s"
              % (name, row["ticks"], ref["ms_per_tick"], row["ms_per_tick"], ratio, status,
                 ("  [" + ", ".join(notes) + "]") if notes else ""))
    return regressed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--tolerance", type=float, default=None,
                        help="allowed slowdown fraction (default: the baseline's, else %.2f)"
                        % DEFAULT_TOLERANCE)
    parser.add_argument("--only", default=None, help="comma list of scenario names/prefixes")
    parser.add_argument("--quick", action="store_true", help="skip the replays; 3 runs")
    parser.add_argument("--no-digest", action="store_true", help="skip the digest pass")
    parser.add_argument("--baseline", default=BASELINE)
    parser.add_argument("--update", action="store_true",
                        help="write the measured numbers as the new baseline")
    parser.add_argument("--json", default=None, help="also write the results here")
    args = parser.parse_args(argv)

    runs = 3 if args.quick and args.runs == 5 else args.runs
    table = scenarios(quick=args.quick)
    if args.only:
        wanted = [w for w in args.only.split(",") if w]
        table = {k: v for k, v in table.items()
                 if any(k == w or k.startswith(w) for w in wanted)}
        if not table:
            raise SystemExit("no scenario matches --only %s" % args.only)
    baseline = load_baseline(args.baseline)
    tolerance = args.tolerance
    if tolerance is None:
        tolerance = (baseline or {}).get("tolerance", DEFAULT_TOLERANCE)

    print("perf_guard: python %s  %s  runs=%d (min of interleaved cpu)  tolerance=%.0f%%"
          % (sys.version.split()[0], platform.platform(), runs, tolerance * 100))
    results = measure(table, runs)
    if not args.no_digest:
        for name, digest in digests(table).items():
            results[name]["digest"] = digest
    regressed = compare(results, baseline, tolerance)
    if not args.no_digest:
        print("\n  determinism digests")
        for name, row in results.items():
            print("  %-30s %s" % (name, row["digest"]))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as stream:
            json.dump(results, stream, indent=2, sort_keys=True)
    if args.update:
        merged = dict((baseline or {}).get("scenarios", {}))
        for name, row in results.items():
            merged[name] = {k: (round(v, 5) if isinstance(v, float) else v)
                            for k, v in row.items() if k != "spread"}
        data = {"tolerance": tolerance if args.tolerance is not None
                else (baseline or {}).get("tolerance", DEFAULT_TOLERANCE),
                "measured": {"date": datetime.date.today().isoformat(),
                             "python": sys.version.split()[0],
                             "platform": platform.platform(), "runs": runs,
                             "measure": "min process_time over interleaved runs"},
                "scenarios": dict(sorted(merged.items()))}
        with open(args.baseline, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2)
            stream.write("\n")
        print("\nbaseline written: %s" % args.baseline)
        return 0
    if regressed:
        print("\nREGRESSED: %s (re-run to rule out noise; profile with "
              "python tools/bench_engine.py --profile ...)" % ", ".join(regressed))
        return 1
    print("\nperf_guard: all scenarios within %.0f%%" % (tolerance * 100))
    return 0


if __name__ == "__main__":
    sys.exit(main())
