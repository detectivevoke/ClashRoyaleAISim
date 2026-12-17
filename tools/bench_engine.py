#!/usr/bin/env python3
"""Engine speed benchmark with a determinism hash.

Measures, on the checked-in engine:

  (a) fresh battles run to completion (game over, or the tick cap) under a
      seeded random-play driver, for several decks and seeds, including a busy
      deck (Graveyard, SkeletonArmy, Witch, Tombstone, LavaHound, ...);
  (b) the full replay of both recordings, driven exactly as
      ``crsim.tests.test_harness.divergence_report`` drives them (plays,
      abilities, ``step(continue_after_end=True)``);
  (c) ``Battle`` construction;
  (d) ``bridge.replay_from_seed`` of each recording's play log (the same event
      list ``test_perf_budget`` folds);
  (e) peak traced memory (tracemalloc) of one run of each scenario;
  (f) ``Bridge.fork`` of a mid-game board (each recording folded to FORK_TICK),
      plus a proof that two forks and the original, stepped FORK_STEPS ticks,
      hash the same (the fork shares no state with its source).

Every timed scenario reports the median (and min) of ``--runs`` repetitions.
Timing runs never hash; a separate pass computes a SHA-256 over the full board
after every tick (each live unit's id, row, side, x, y, state, hp, dead and
removed flags; each projectile's id/x/y; each zone; both sides' elixir, spend
and hand; crowns and the result), so an optimisation can be proven bit-identical
by comparing the printed digests before and after.

Usage:
    python tools/bench_engine.py                 # everything, 5 runs
    python tools/bench_engine.py --runs 3 --only fresh,replay
    python tools/bench_engine.py --hash-only     # just the determinism digests
    python tools/bench_engine.py --json out.json # also write machine-readable results
    python tools/bench_engine.py --no-fold       # skip (d) (scripted fold is slow)
    python tools/bench_engine.py --profile fresh:busy_mirror_s3  # cProfile top 30
    CRSIM_BENCH_SRC=/path/to/copy/src python tools/bench_engine.py ...  # A/B a copy
"""

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import statistics
import sys
import time
import tracemalloc

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# CRSIM_BENCH_SRC points the benchmark at another copy of the source tree (a
# directory holding crsim/ and crsim/data/legacy/gamedata.json), for A/B runs of a
# patched copy against a pristine one.
_SRC = os.environ.get("CRSIM_BENCH_SRC") or os.path.join(_ROOT, "src")
_TESTS = os.path.join(_SRC, "crsim", "tests")
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import test_harness as H  # noqa: E402  (the recordings' replay helpers)
from crsim import bridge as B  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import SPELLS as ALL_SPELLS  # noqa: E402
from crsim.replay_commands import plays_from_scenario  # noqa: E402

# ---------------------------------------------------------------------------
# scenarios
# ---------------------------------------------------------------------------

HOG = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
       "FireballSpell", "LogProjectileRolling")
BUSY = ("Graveyard", "SkeletonArmy", "Witch", "Tombstone", "LavaHound", "Poison",
        "Valkyrie", "BabyDragon")
BEATDOWN = ("Giant", "Witch", "BabyDragon", "MiniPekka", "Musketeer", "Valkyrie",
            "Knight", "Tombstone")

# name -> (deck side 0, deck side 1, seed)
FRESH = {
    "hog_mirror_s1": (HOG, HOG, 1),
    "hog_vs_beatdown_s2": (HOG, BEATDOWN, 2),
    "busy_mirror_s3": (BUSY, BUSY, 3),
    "busy_vs_beatdown_s4": (BUSY, BEATDOWN, 4),
}
FRESH_TICK_CAP = 10000          # past regulation + overtime; every run ends first
PLAY_EVERY_TICKS = 8
PLACEMENT_ATTEMPTS = 24
SPELL_LIKE = set(ALL_SPELLS) | {"FireballSpell", "LogProjectileRolling"}

RECORDINGS = {"real_ladder": 16, "scripted_ladder": 11}
# recording -> (tick, exception name) of an engine crash that ended its replay
REPLAY_CRASHES = {}
FORK_TICK = 1500
FORK_STEPS = 200


def _random_point(battle, side, card, driver):
    spell_like = card in SPELL_LIKE
    for _ in range(PLACEMENT_ATTEMPTS):
        row = driver.randrange(2, 30) if side == 0 else driver.randrange(34, 62)
        col = driver.randrange(0, 36)
        x, y = col * 500 + 250, row * 500 + 250
        if spell_like:
            # Aim spells at the enemy half so they hit something.
            y = 32000 - y
            return x, y
        if battle.can_place_troop(side, x, y):
            return x, y
    return None


def _try_play(battle, side, driver):
    playable = []
    for slot in battle.sides[side].hand.slots:
        if slot < 0:
            continue
        card = battle.sides[side].deck[slot].name
        if battle.can_play(side, card):
            playable.append(card)
    if not playable:
        return
    driver.shuffle(playable)
    for card in playable[:3]:
        point = _random_point(battle, side, card, driver)
        if point is not None and battle.play_card(side, card, point[0], point[1]):
            return


def run_fresh(name, on_tick=None):
    """One fresh battle to completion.

    Returns (battle, ticks, cpu_seconds, step_seconds): the process CPU time of the
    whole run (driver included, robust on a shared machine) and the wall time
    spent inside ``Battle.step`` only.
    """
    cpu_started = time.process_time()
    deck0, deck1, seed = FRESH[name]
    battle = Battle(decks=(deck0, deck1), seed=seed)
    driver = random.Random((seed * 0x9E3779B1) & 0xFFFFFFFF)
    step_time = 0.0
    clock = time.perf_counter
    for tick in range(FRESH_TICK_CAP):
        if battle.game_over:
            break
        if tick % PLAY_EVERY_TICKS == 0:
            for side in (0, 1):
                _try_play(battle, side, driver)
        started = clock()
        battle.step()
        step_time += clock() - started
        if on_tick is not None:
            on_tick(battle)
    return battle, battle.tick, time.process_time() - cpu_started, step_time


def load_recording(name):
    """Everything the replay needs, loaded once (file IO is outside the timer)."""
    level = RECORDINGS[name]
    frames = H._load_frames(name)
    scenario, _gamedata, id_to_name = H._scenario_and_names(name)
    plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
    return {"name": name, "level": level, "frames": frames, "scenario": scenario,
            "id_to_name": id_to_name, "plays": plays, "abilities": abilities}


def run_replay(rec, on_tick=None):
    """The harness replay of a recording, timed as :func:`run_fresh` is."""
    cpu_started = time.process_time()
    battle, frames, _scenario, _ids = H.replay_battle(rec["name"], rec["level"])
    plays, abilities = rec["plays"], rec["abilities"]
    step_time = 0.0
    clock = time.perf_counter
    for tick in range(len(frames)):
        for side, card, x, y in plays.get(tick, []):
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            battle.play_card(side, card, x, y)
        for unit_id in abilities.get(tick, []):
            battle.activate_ability(unit_id)
        if tick:
            started = clock()
            try:
                battle.step(continue_after_end=True)
            except Exception as error:  # pylint: disable=broad-except
                # A known engine crash (test_harness's expectedFailure on
                # scripted_ladder: Arrows owned by a fallen King at tick 2345)
                # ends the stream here, identically before and after a patch.
                REPLAY_CRASHES[rec["name"]] = (tick, type(error).__name__)
                return battle, tick - 1, time.process_time() - cpu_started, step_time
            step_time += clock() - started
            if on_tick is not None:
                on_tick(battle)
    return battle, len(frames) - 1, time.process_time() - cpu_started, step_time


def fold_events(rec):
    return [{"tick": tick, "team": side, "card_id": card, "tile": (x, y)}
            for tick, tick_plays in sorted(rec["plays"].items())
            for side, card, x, y in tick_plays]


def run_fold(rec, events, on_tick=None):
    decks = tuple(tuple(rec["id_to_name"][e["d"]]
                        for e in rec["scenario"]["battle"]["deck%d" % side]["sp"])
                  for side in (0, 1))
    level = rec["level"]
    bridge = B.replay_from_seed(events, decks=decks, levels=(level, level),
                                king_levels=(level, level),
                                stop_tick=len(rec["frames"]) - 1)
    return bridge


def fold_to(rec, stop_tick):
    decks = tuple(tuple(rec["id_to_name"][e["d"]]
                        for e in rec["scenario"]["battle"]["deck%d" % side]["sp"])
                  for side in (0, 1))
    level = rec["level"]
    return B.replay_from_seed(fold_events(rec), decks=decks, levels=(level, level),
                              king_levels=(level, level), stop_tick=stop_tick)


def fork_proof(bridge):
    """Digest of FORK_STEPS more ticks of two forks and of the original (in that
    order, so a fork that leaked into its source would change the third)."""
    digests = []
    clones = [bridge.fork(), bridge.fork()]
    for board in clones + [bridge]:
        hasher = BoardHasher()
        for _ in range(FORK_STEPS):
            board.step()
            hasher(board.battle)
        digests.append(hasher.hexdigest())
    return digests


# ---------------------------------------------------------------------------
# determinism hash
# ---------------------------------------------------------------------------

class BoardHasher:
    """SHA-256 over the whole board after every tick (exact integer encoding)."""

    def __init__(self):
        self.digest = hashlib.sha256()
        self.ticks = 0

    def __call__(self, battle):
        parts = [battle.tick, battle.time_ms, battle.game_over, battle.winner,
                 battle.crowns(0), battle.crowns(1)]
        for side in battle.sides:
            parts.append((side.elixir, side.spent, tuple(side.hand.slots),
                          tuple(side.hand.queue)))
        for unit in battle.units:
            entity = unit.entity
            reference = unit.target.reference if unit.target is not None else None
            parts.append((unit.id, unit.card, unit.side, entity.x, entity.y, entity.state,
                          unit.hp.hit_points if unit.hp is not None else None,
                          unit.dead, unit.removed,
                          None if reference is None else (reference.x(), reference.y())))
        for projectile in battle.projectiles:
            parts.append(("p", projectile.id, projectile.name, projectile.x, projectile.y))
        for zone in battle.zones:
            parts.append(("z", zone.card, zone.side, zone.x, zone.y))
        parts.append(len(battle.pending_spawns))
        parts.append(len(battle.pending_spells))
        self.digest.update(repr(parts).encode())
        self.ticks += 1

    def hexdigest(self):
        return self.digest.hexdigest()


# ---------------------------------------------------------------------------
# measurement helpers
# ---------------------------------------------------------------------------

def _median_runs(fn, runs):
    """(last result, step wall samples, cpu samples) over ``runs`` repetitions."""
    samples = []
    cpu = []
    result = None
    for _ in range(runs):
        gc.collect()
        result = fn()
        samples.append(result[-1])
        cpu.append(result[-2])
    return result, samples, cpu


def _peak_memory(fn):
    gc.collect()
    tracemalloc.start()
    try:
        fn()
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return peak


HEADER = ("  %-22s  ticks  step med s  step min s  ms/tick  ticks/s"
          "  cpu med s  cpu min s  cpu ms/tick")


def _row(name, ticks, samples, cpu):
    med = statistics.median(samples)
    cpu_med = statistics.median(cpu)
    print("  %-22s %6d %11.3f %11.3f %8.3f %8.0f %10.3f %10.3f %12.3f"
          % (name, ticks, med, min(samples), med / ticks * 1000, ticks / med,
             cpu_med, min(cpu), cpu_med / ticks * 1000))
    return {"ticks": ticks, "median_s": med, "min_s": min(samples),
            "ms_per_tick": med / ticks * 1000, "ticks_per_s": ticks / med,
            "cpu_median_s": cpu_med, "cpu_min_s": min(cpu),
            "cpu_ms_per_tick": cpu_med / ticks * 1000}


def _fmt_ms(seconds):
    return "%.3f" % (seconds * 1000.0)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--only", default="construct,fresh,replay,fold,fork,memory,hash",
                        help="comma list of: construct,fresh,replay,fold,fork,memory,hash")
    parser.add_argument("--profile", default=None,
                        help="cProfile one scenario (fresh:, replay:, fold:<recording> "
                             "or fork:<recording> = 50 forks) "
                             "and print the top 30 by tottime; nothing else runs")
    parser.add_argument("--hash-only", action="store_true")
    parser.add_argument("--no-fold", action="store_true")
    parser.add_argument("--fold-runs", type=int, default=None,
                        help="runs for (d); defaults to --runs")
    parser.add_argument("--fresh", default=",".join(FRESH))
    parser.add_argument("--recordings", default=",".join(RECORDINGS),
                        help="comma list of recordings for (b), (d), (f) and the hash")
    parser.add_argument("--json", default=None)
    args = parser.parse_args(argv)

    if args.profile:
        return profile(args.profile)
    parts = set(args.only.split(","))
    if args.hash_only:
        parts = {"hash"}
    if args.no_fold:
        parts.discard("fold")
    fresh_names = [n for n in args.fresh.split(",") if n]
    results = {"python": sys.version.split()[0], "platform": platform.platform(),
               "runs": args.runs}
    print("python %s  %s  runs=%d" % (results["python"], results["platform"], args.runs))

    recordings = {}
    if parts & {"replay", "fold", "fork", "memory", "hash"}:
        recordings = {name: load_recording(name) for name in args.recordings.split(",")
                      if name}

    if "construct" in parts:
        samples = []
        for _ in range(max(args.runs, 5)):
            for deck in (HOG, BUSY):
                started = time.perf_counter()
                for _ in range(20):
                    Battle(decks=(deck, deck), seed=1)
                samples.append((time.perf_counter() - started) / 20)
        rec = recordings.get("real_ladder") or load_recording("real_ladder")
        replay_samples = []
        for _ in range(max(args.runs, 5)):
            started = time.perf_counter()
            H.replay_battle("real_ladder", rec["level"])
            replay_samples.append(time.perf_counter() - started)
        results["construct"] = {"battle_ms_median": statistics.median(samples) * 1000,
                                "replay_battle_incl_io_ms_median":
                                    statistics.median(replay_samples) * 1000}
        print("\n(c) construction")
        print("  Battle(decks, seed)                 median %s ms" % _fmt_ms(statistics.median(samples)))
        print("  H.replay_battle (incl. gzip+json)   median %s ms"
              % _fmt_ms(statistics.median(replay_samples)))

    if "fresh" in parts:
        print("\n(a) fresh battles to completion (median of %d; step = wall time inside "
              "Battle.step, cpu = process time of the whole run)" % args.runs)
        print(HEADER % ("scenario",))
        results["fresh"] = {}
        for name in fresh_names:
            (battle, ticks, _, _), samples, cpu = _median_runs(lambda: run_fresh(name),
                                                               args.runs)
            results["fresh"][name] = _row(name, ticks, samples, cpu)

    if "replay" in parts:
        print("\n(b) recording replays (median of %d; same columns)" % args.runs)
        print(HEADER % ("recording",))
        results["replay"] = {}
        for name, rec in recordings.items():
            (battle, ticks, _, _), samples, cpu = _median_runs(lambda: run_replay(rec),
                                                               args.runs)
            results["replay"][name] = _row(name, ticks, samples, cpu)
            if name in REPLAY_CRASHES:
                print("    (stopped: engine %s at tick %d, a known crash)"
                      % (REPLAY_CRASHES[name][1], REPLAY_CRASHES[name][0]))

    if "fold" in parts:
        runs = args.fold_runs or args.runs
        print("\n(d) bridge.replay_from_seed of the play log (median of %d)" % runs)
        results["fold"] = {}
        for name, rec in recordings.items():
            events = fold_events(rec)
            samples = []
            bridge = None
            for _ in range(runs):
                gc.collect()
                started = time.perf_counter()
                bridge = run_fold(rec, events)
                samples.append(time.perf_counter() - started)
            med = statistics.median(samples)
            ticks = bridge.battle.tick
            results["fold"][name] = {"events": len(events), "ticks": ticks, "median_s": med,
                                     "min_s": min(samples), "ms_per_tick": med / ticks * 1000}
            print("  %-22s events=%3d ticks=%5d median %.3f s  min %.3f s  %.3f ms/tick"
                  % (name, len(events), ticks, med, min(samples), med / ticks * 1000))

    if "fork" in parts:
        print("\n(f) Bridge.fork at tick %d (median of %d x 5 forks)" % (FORK_TICK, args.runs))
        results["fork"] = {}
        for name, rec in recordings.items():
            bridge = fold_to(rec, FORK_TICK)
            samples = []
            for _ in range(args.runs):
                gc.collect()
                for _ in range(5):
                    started = time.perf_counter()
                    bridge.fork()
                    samples.append(time.perf_counter() - started)
            results["fork"][name] = {"units": len(bridge.battle.units),
                                     "median_ms": statistics.median(samples) * 1000,
                                     "min_ms": min(samples) * 1000}
            print("  %-22s units=%3d median %s ms  min %s ms"
                  % (name, len(bridge.battle.units), _fmt_ms(statistics.median(samples)),
                     _fmt_ms(min(samples))))

    if "memory" in parts:
        print("\n(e) peak traced memory (tracemalloc, one run each)")
        results["memory"] = {}
        for name in fresh_names:
            peak = _peak_memory(lambda: run_fresh(name))
            results["memory"]["fresh:" + name] = peak
            print("  fresh  %-22s %8.2f MiB" % (name, peak / 1048576))
        for name, rec in recordings.items():
            peak = _peak_memory(lambda: run_replay(rec))
            results["memory"]["replay:" + name] = peak
            print("  replay %-22s %8.2f MiB" % (name, peak / 1048576))

    if "hash" in parts:
        print("\ndeterminism digests (SHA-256 of the board after every tick)")
        results["hash"] = {}
        for name in fresh_names:
            hasher = BoardHasher()
            battle, ticks, _, _ = run_fresh(name, on_tick=hasher)
            results["hash"]["fresh:" + name] = hasher.hexdigest()
            print("  fresh  %-22s ticks=%5d winner=%s %s"
                  % (name, ticks, battle.winner, hasher.hexdigest()))
        for name, rec in recordings.items():
            hasher = BoardHasher()
            battle, ticks, _, _ = run_replay(rec, on_tick=hasher)
            results["hash"]["replay:" + name] = hasher.hexdigest()
            print("  replay %-22s ticks=%5d %s%s" % (name, ticks, hasher.hexdigest(),
                  "  (engine crash at %d)" % REPLAY_CRASHES[name][0]
                  if name in REPLAY_CRASHES else ""))
        if not args.no_fold:
            # The event-log fold: one digest of the folded board (its final tick).
            for name, rec in recordings.items():
                hasher = BoardHasher()
                bridge = run_fold(rec, fold_events(rec))
                hasher(bridge.battle)
                results["hash"]["fold:" + name] = hasher.hexdigest()
                print("  fold   %-22s ticks=%5d %s"
                      % (name, bridge.battle.tick, hasher.hexdigest()))

        for name, rec in recordings.items():
            digests = fork_proof(fold_to(rec, FORK_TICK))
            same = len(set(digests)) == 1
            results["hash"]["fork:" + name] = digests[0]
            results["hash"]["fork_independent:" + name] = same
            print("  fork   %-22s +%d ticks independent=%s %s"
                  % (name, FORK_STEPS, same, digests[0]))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as stream:
            json.dump(results, stream, indent=2, sort_keys=True, default=str)
    return 0


def profile(spec):
    import cProfile
    import pstats
    kind, _, name = spec.partition(":")
    if kind == "fresh":
        target = lambda: run_fresh(name)  # noqa: E731
    elif kind == "replay":
        rec = load_recording(name)
        target = lambda: run_replay(rec)  # noqa: E731
    elif kind == "fold":
        rec = load_recording(name)
        events = fold_events(rec)
        target = lambda: run_fold(rec, events)  # noqa: E731
    elif kind == "fork":
        bridge = fold_to(load_recording(name), FORK_TICK)
        target = lambda: [bridge.fork() for _ in range(50)]  # noqa: E731
    else:
        raise SystemExit("--profile takes fresh:, replay:, fold: or fork:<name>")
    profiler = cProfile.Profile()
    profiler.enable()
    target()
    profiler.disable()
    stats = pstats.Stats(profiler, stream=sys.stdout)
    stats.sort_stats("tottime").print_stats(30)
    return 0


if __name__ == "__main__":
    sys.exit(main())
