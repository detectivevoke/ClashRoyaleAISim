#!/usr/bin/env python3
"""How far is the simulator from the checked-in recordings?

This is a reporting tool, not a test: it prints the first divergent tick per
metric, the first divergent body with both sides' x/y/hp/state, the divergent
tick totals, the replay's play fidelity, and (when cheap) the event-fold versus
play_card comparison.  The output is deterministic and pasted into reports.

The replay itself is ``crsim.tests.test_harness``'s: this tool imports its
``replay_battle`` / ``plays_from_scenario`` / ``recorded_crowns`` helpers rather
than rebuilding decks, hands or command parsing.

Usage:
    python tools/divergence.py [--stream real_ladder|scripted_ladder|all]
                               [--level N] [--limit N] [--no-fold]
                               [--fold] [--fail-on REGRESSION]

Exit status is 0: a reporting tool must not fail the shell.  ``--fail-on
REGRESSION`` is the opt-in exception; it returns 1 when a divergent-tick count
exceeds the pinned ``test_harness.MEASURED_DIVERGENCE`` ceiling.
"""

import argparse
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
_SRC = os.path.join(_ROOT, "src")
_TESTS = os.path.join(_SRC, "crsim", "tests")
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import test_harness as H  # noqa: E402  (the replay helpers live here)
from crsim import bridge as B  # noqa: E402

# Sorted output is the contract.  `unit_position` keeps the harness semantics
# (an id present on only one board also counts), while `unit_existence` reports
# the missing-id ticks separately; on the play_card path both can be true.
METRICS = ("crowns", "elixir", "king_hp", "princess_hp",
           "unit_existence", "unit_position")
FOLD_METRICS = ("crowns", "king_hp", "princess_hp",
                "unit_existence", "unit_position")

# The levels the pinned measurements were taken at.  `--level` overrides them.
PINNED_LEVEL = {"real_ladder": 16, "scripted_ladder": 11}
STREAMS = ("real_ladder", "scripted_ladder")

# A full-stream event fold takes ~30 s on this machine; the fold comparison is
# therefore automatic only for short limited runs.  `--fold` forces it.
AUTO_FOLD_MAX_TICKS = 600

TOWER_ROWS = ("KingTower", "PrincessTower")


# ---------------------------------------------------------------------------
# comparison helpers
# ---------------------------------------------------------------------------

def _recorded_units(frame):
    """Recorded non-tower bodies, keyed by their stable entity id."""
    return {e["id"]: e for e in frame["entities"]
            if e.get("row") not in (None,) + TOWER_ROWS}


def _our_units(battle):
    """Live non-tower bodies, keyed by the same id scheme as the recording."""
    return {u.id: u for u in battle.units
            if u.kind not in ("king", "princess") and not u.dead}


def _unit_value(record):
    return {
        "x": record["x"],
        "y": record["y"],
        "hp": record.get("hp"),
        "state": record.get("state"),
    }


def _ours_value(unit):
    return {
        "x": unit.entity.x,
        "y": unit.entity.y,
        "hp": unit.hp.hit_points if unit.hp is not None else 0,
        "state": unit.entity.state,
    }


def _first_entity(recorded, ours):
    """First differing body by ascending id: (id, row, side, recorded, ours)."""
    for entity_id in sorted(set(recorded) | set(ours)):
        record = recorded.get(entity_id)
        unit = ours.get(entity_id)
        if record is None:
            return entity_id, unit.row, unit.side, None, _ours_value(unit)
        if unit is None:
            return entity_id, record.get("row"), record.get("side"), \
                _unit_value(record), None
        before = _unit_value(record)
        after = _ours_value(unit)
        if before != after:
            return entity_id, record.get("row") or unit.row, \
                record.get("side"), before, after
    return None


def _value_text(value):
    if value is None:
        return "none"
    return "(x=%s y=%s hp=%s state=%s)" % (
        value["x"], value["y"], value["hp"], value["state"])


def _king_hp_ours(battle):
    result = {}
    for side in (0, 1):
        king = battle.find_king(side)
        result[side] = (king.hp.hit_points
                        if king is not None and king.hp is not None else 0)
    return result


def _princess_hp_ours(battle, side):
    return sorted(unit.hp.hit_points for unit in battle.units
                  if unit.kind == "princess" and unit.side == side
                  and unit.hp and not unit.dead)


def _tick_flags(frame, battle):
    """Divergence booleans for one tick, keyed by metric."""
    recorded_king = {e["side"]: e["hp"] for e in frame["entities"]
                     if e.get("row") == "KingTower"}
    ours_king = _king_hp_ours(battle)

    princess_bad = False
    for side in (0, 1):
        recorded = sorted(e["hp"] for e in frame["entities"]
                          if e.get("row") == "PrincessTower"
                          and e["side"] == side)
        if recorded != _princess_hp_ours(battle, side):
            princess_bad = True
            break

    recorded_units = _recorded_units(frame)
    our_units = _our_units(battle)
    recorded_pos = {entity_id: (e["x"], e["y"])
                    for entity_id, e in recorded_units.items()}
    our_pos = {entity_id: (u.entity.x, u.entity.y)
               for entity_id, u in our_units.items()}

    return {
        "crowns": any(battle.crowns(side) != H.recorded_crowns(frame, side)
                      for side in (0, 1)),
        "elixir": any(battle.sides[side].elixir != frame["sides"][side]["elixir"]
                      for side in (0, 1)),
        "king_hp": any(recorded_king.get(side) != ours_king[side]
                       for side in (0, 1)),
        "princess_hp": princess_bad,
        "unit_existence": set(recorded_pos) != set(our_pos),
        "unit_position": any(recorded_pos.get(entity_id) != our_pos.get(entity_id)
                             for entity_id in set(recorded_pos) | set(our_pos)),
    }


# ---------------------------------------------------------------------------
# play_card replay
# ---------------------------------------------------------------------------

def play_card_report(name, level, limit):
    """Replay the recording through Battle.play_card and collect the report."""
    battle, frames, scenario, id_to_name = H.replay_battle(name, level)
    plays, abilities = H.plays_from_scenario(frames, scenario, id_to_name)
    replayed = len(frames) if limit is None else min(limit, len(frames))

    counts = {metric: 0 for metric in METRICS}
    first_tick = {metric: None for metric in METRICS}
    first_entity = None
    attempted = applied = 0

    for tick in range(replayed):
        for side, card, x, y in plays.get(tick, []):
            attempted += 1
            battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
            applied += bool(battle.play_card(side, card, x, y))
        for unit_id in abilities.get(tick, []):
            battle.activate_ability(unit_id)
        if tick:
            # The recordings keep running after a king falls.
            battle.step(continue_after_end=True)

        frame = frames[tick]
        flags = _tick_flags(frame, battle)
        for metric in METRICS:
            if flags[metric]:
                counts[metric] += 1
                if first_tick[metric] is None:
                    first_tick[metric] = tick

        if first_entity is None:
            found = _first_entity(_recorded_units(frame), _our_units(battle))
            if found is not None:
                entity_id, row, side, before, after = found
                first_entity = {
                    "tick": tick,
                    "id": entity_id,
                    "row": row,
                    "side": side,
                    "recorded": before,
                    "ours": after,
                }

    return {
        "stream": name,
        "level": level,
        "recording_ticks": len(frames),
        "replayed_ticks": replayed,
        "limit": limit,
        "counts": counts,
        "first_tick": first_tick,
        "first_entity": first_entity,
        "plays_attempted": attempted,
        "plays_applied": applied,
    }


# ---------------------------------------------------------------------------
# event-fold comparison (test_e2e_event_fold owns the fold mechanics)
# ---------------------------------------------------------------------------

def fold_report(name, level, limit):
    """Fold the recording's event log to the same horizon and count divergence."""
    import test_e2e_event_fold as E  # local: only needed when the fold is cheap

    data = E.build_event_log(name)
    frames = data["frames"]
    stop_tick = (len(frames) if limit is None else min(limit, len(frames))) - 1
    bridge = E.fold_with_snapshots(data["events"], data["decks"], level, stop_tick)
    snapshots = bridge.snapshots
    horizon = min(bridge.battle.tick, stop_tick)

    counts = {metric: 0 for metric in FOLD_METRICS}
    first_tick = {metric: None for metric in FOLD_METRICS}
    for tick in range(horizon + 1):
        snapshot = snapshots[tick]
        frame = frames[tick]

        recorded_king = {e["side"]: e["hp"] for e in frame["entities"]
                         if e.get("row") == "KingTower"}
        folded_king = {
            side: (snapshot["towers"][(side, "king")]["hp"]
                   if snapshot["towers"][(side, "king")] else 0)
            for side in (0, 1)
        }
        princess_bad = False
        for side in (0, 1):
            recorded = sorted(e["hp"] for e in frame["entities"]
                              if e.get("row") == "PrincessTower"
                              and e["side"] == side)
            folded = sorted(snapshot["towers"][(side, slot)]["hp"]
                            for slot in ("left", "right")
                            if snapshot["towers"][(side, slot)])
            if recorded != folded:
                princess_bad = True
                break

        pairs, unmatched_recorded, unmatched_folded = E._match_units(
            E._unit_rows(frame), snapshot["units"])
        flags = {
            "crowns": any(snapshot["crowns"][side] != H.recorded_crowns(frame, side)
                          for side in (0, 1)),
            "king_hp": any(recorded_king.get(side) != folded_king[side]
                           for side in (0, 1)),
            "princess_hp": princess_bad,
            "unit_existence": bool(unmatched_recorded or unmatched_folded),
            "unit_position": any(
                round(rx / B.TILE) != round(fx / B.TILE)
                or round(ry / B.TILE) != round(fy / B.TILE)
                for (rx, ry), (fx, fy) in pairs),
        }
        for metric in FOLD_METRICS:
            if flags[metric]:
                counts[metric] += 1
                if first_tick[metric] is None:
                    first_tick[metric] = tick

    fold_plays = sum(1 for event in data["events"]
                     if event.get("kind") is None and event["tick"] <= stop_tick)
    return {
        "counts": counts,
        "first_tick": first_tick,
        "horizon": horizon,
        "plays": fold_plays,
        "recording_ticks": len(frames),
    }


# ---------------------------------------------------------------------------
# printing
# ---------------------------------------------------------------------------

def print_report(report):
    name = report["stream"]
    print("=== STREAM %s ===" % name)
    print("stream: %s" % name)
    print("level: %d" % report["level"])
    print("recording_ticks: %d" % report["recording_ticks"])
    print("replayed_ticks: %d" % report["replayed_ticks"])
    print("limit: %s" % ("none" if report["limit"] is None else report["limit"]))
    print("plays_attempted: %d" % report["plays_attempted"])
    print("plays_applied: %d" % report["plays_applied"])

    for metric in sorted(METRICS):
        first = report["first_tick"][metric]
        print("metric %s: first_divergent_tick=%s divergent_ticks=%d of %d"
              % (metric, "none" if first is None else first,
                 report["counts"][metric], report["replayed_ticks"]))

    entity = report["first_entity"]
    if entity is None:
        print("first divergent entity: none (no x/y/hp/state difference)")
    else:
        print("first divergent entity: tick=%d id=%d row=%r side=%d "
              "recorded=%s ours=%s"
              % (entity["tick"], entity["id"], entity["row"], entity["side"],
                 _value_text(entity["recorded"]), _value_text(entity["ours"])))
    print("")


def print_fold(report, fold):
    if fold is None:
        print("fold-vs-play_card: skipped (full-stream fold is not cheap; "
              "use --limit N or --fold)")
        print("")
        return
    print("fold-vs-play_card: horizon=%d fold_horizon=%d fold_plays=%d"
          % (report["replayed_ticks"] - 1, fold["horizon"], fold["plays"]))
    for metric in sorted(FOLD_METRICS):
        folded = fold["counts"][metric]
        played = report["counts"][metric]
        print("  metric %s: fold=%d play_card=%d delta=%d"
              % (metric, folded, played, folded - played))
    print("")


def _sanitize(text):
    """Keep tracebacks address-free so pasted output is stable."""
    return re.sub(r"0x[0-9a-fA-F]+", "<addr>", text)


def _regressions(name, level, report):
    if level != PINNED_LEVEL[name]:
        return None
    measured = H.MEASURED_DIVERGENCE[name]
    return [
        (metric, report["counts"][metric], measured[metric])
        for metric in H.DIVERGENCE_METRICS
        if report["counts"][metric] > measured[metric]
    ]


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report simulator-vs-recording divergence (exit 0).")
    parser.add_argument("--stream", choices=STREAMS + ("all",), default="all",
                        help="recording to replay (default: all)")
    parser.add_argument("--level", type=int, default=None,
                        help="card level override (default: the stream's pinned "
                             "level, real=16 scripted=11)")
    parser.add_argument("--limit", type=int, default=None,
                        help="replay only the first N ticks")
    fold_group = parser.add_mutually_exclusive_group()
    fold_group.add_argument("--fold", action="store_true",
                            help="compute the event-fold comparison even when "
                                 "the run is long")
    fold_group.add_argument("--no-fold", action="store_true",
                            help="skip the event-fold comparison")
    parser.add_argument("--fail-on", type=lambda value: value.upper(),
                        choices=("NONE", "REGRESSION"), default="NONE",
                        help="exit 1 when a pinned divergence ceiling is exceeded "
                             "(default: NONE, always exit 0)")

    args = parser.parse_args(argv)
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive")

    streams = STREAMS if args.stream == "all" else (args.stream,)
    regression_rows = []
    for name in streams:
        level = args.level if args.level is not None else PINNED_LEVEL[name]
        try:
            report = play_card_report(name, level, args.limit)
        except Exception as error:  # a reporting tool keeps going
            print("=== STREAM %s ===" % name)
            print("error: %s: %s" % (type(error).__name__, _sanitize(str(error))))
            print("")
            continue

        print_report(report)

        want_fold = not args.no_fold and (
            args.fold
            or (args.limit is not None and args.limit <= AUTO_FOLD_MAX_TICKS))
        fold = None
        if want_fold:
            try:
                fold = fold_report(name, level, args.limit)
            except Exception as error:  # the fold is extra evidence, not the report
                print("fold-vs-play_card: failed: %s: %s"
                      % (type(error).__name__, _sanitize(str(error))))
                print("")
        print_fold(report, fold)

        if args.fail_on == "REGRESSION":
            rows = _regressions(name, level, report)
            if rows is None:
                print("regression_check: skipped (level %d is not the pinned level %d)"
                      % (level, PINNED_LEVEL[name]))
                print("")
            elif rows:
                for metric, count, ceiling in sorted(rows):
                    print("REGRESSION %s %s count=%d ceiling=%d"
                          % (name, metric, count, ceiling))
                print("")
                regression_rows.extend((name,) + row for row in rows)
            else:
                print("regression_check: PASS (counts <= pinned ceilings)")
                print("")

    if args.fail_on == "REGRESSION" and regression_rows:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
