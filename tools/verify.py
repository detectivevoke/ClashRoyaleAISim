#!/usr/bin/env python3
"""One-command evidence dashboard for the crsim simulator.

Prints five compact sections in a fixed order so a run can be pasted into a
report unchanged:

    == SUITE ==        full unittest discover ("Ran N" / OK|FAILED + failing names)
    == REPLAY ==       src/crsim/tests/test_replay.py
    == DIVERGENCE ==   tools/divergence.py --stream all --no-fold (first-divergence lines)
    == STRESS ==       stress_battle.py 50, only with --stress
    == GIT ==          HEAD hash, subject and dirty/clean status

Every heavy section is opt-out: --quick skips suite, replay and divergence, and
the individual --no-suite / --no-replay / --no-divergence flags skip one
section.  A skipped section still prints its header and a `skipped (...)` line,
so the dashboard shape never changes between runs.

Exit status is 0 only when every *selected* check passes.  The git section is
informational (a dirty tree never fails), and stress is selected only by
--stress.  A divergence run that exits 0 is a PASS: this dashboard records how
close the simulation is, it does not gate on the size of the gap.

Usage:
    python tools/verify.py [--quick] [--no-suite] [--no-replay]
                           [--no-divergence] [--stress]
"""

import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join("src", "crsim", "tests")
DIVERGENCE = os.path.join("tools", "divergence.py")
STRESS = os.path.join(TESTS, "stress_battle.py")
SUITE_PATTERN = "test_*.py"

HEADERS = {
    "suite": "== SUITE ==",
    "replay": "== REPLAY ==",
    "divergence": "== DIVERGENCE ==",
    "stress": "== STRESS ==",
    "git": "== GIT ==",
    "summary": "== SUMMARY ==",
}


def run_capture(command, cwd=None):
    """Run a command from the repo root and capture decoded text."""
    return subprocess.run(
        command,
        cwd=cwd or ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _clean(text):
    """Keep pasted output stable: no object addresses."""
    return re.sub(r"0x[0-9a-fA-F]+", "<addr>", text)


def _display(path):
    return path.replace(os.sep, "/")


def parse_unittest(stdout, stderr):
    """Return (ran, status, [failing names]) from unittest output."""
    ran = None
    status = None
    failures = []
    for line in _clean(stderr + "\n" + stdout).splitlines():
        line = line.rstrip()
        match = re.match(r"^Ran (\d+) tests?(?: in [0-9.]+s)?$", line)
        if match:
            ran = int(match.group(1))
            continue
        if line == "OK" or line.startswith("OK ("):
            status = line
            continue
        if line.startswith("FAILED"):
            status = line
            continue
        match = re.match(r"^(FAIL|ERROR):\s+(.+?)\s*$", line)
        if match:
            failures.append("%s %s" % (match.group(1), match.group(2)))
    return ran, status, failures


def _result(name, selected, ok, detail):
    return {"name": name, "selected": selected, "ok": ok, "detail": detail}


def section_suite(selected):
    print(HEADERS["suite"])
    if not selected:
        print("skipped (--quick or --no-suite)")
        print("")
        return _result("suite", False, True, "skipped")

    command = [sys.executable, "-m", "unittest", "discover",
               "-s", TESTS, "-p", SUITE_PATTERN]
    print('command: python -m unittest discover -s %s -p "%s"'
          % (_display(TESTS), SUITE_PATTERN))
    completed = run_capture(command)
    ran, status, failures = parse_unittest(completed.stdout, completed.stderr)

    ran_text = "?" if ran is None else str(ran)
    status_text = status or "no summary"
    print("Ran %s tests / %s" % (ran_text, status_text))
    for failure in failures:
        print(failure)

    ok = (completed.returncode == 0 and status is not None
          and status.startswith("OK"))
    if not ok and not failures:
        print("failure_names: none parsed")
    print("")
    detail = "Ran %s / %s" % (ran_text, status_text)
    return _result("suite", True, ok, detail)


def section_replay(selected):
    print(HEADERS["replay"])
    if not selected:
        print("skipped (--quick or --no-replay)")
        print("")
        return _result("replay", False, True, "skipped")

    command = [sys.executable, "-m", "unittest", "discover",
               "-s", TESTS, "-p", "test_replay.py"]
    print('command: python -m unittest discover -s %s -p "test_replay.py"'
          % _display(TESTS))
    completed = run_capture(command)
    ran, status, failures = parse_unittest(completed.stdout, completed.stderr)

    ran_text = "?" if ran is None else str(ran)
    status_text = status or "no summary"
    print("Ran %s tests / %s" % (ran_text, status_text))
    for failure in failures:
        print(failure)

    ok = (completed.returncode == 0 and status is not None
          and status.startswith("OK"))
    if not ok and not failures:
        print("failure_names: none parsed")
    print("")
    detail = "Ran %s / %s" % (ran_text, status_text)
    return _result("replay", True, ok, detail)


def divergence_lines(stdout):
    """Only the first-divergence evidence, not the full per-stream report."""
    keep = []
    for line in _clean(stdout).splitlines():
        if (line.startswith("=== STREAM")
                or "first_divergent_tick=" in line
                or line.startswith("first divergent entity:")
                or line.startswith("error:")):
            keep.append(line)
    return keep


def section_divergence(selected):
    print(HEADERS["divergence"])
    if not selected:
        print("skipped (--quick or --no-divergence)")
        print("")
        return _result("divergence", False, True, "skipped")

    command = [sys.executable, DIVERGENCE, "--stream", "all", "--no-fold"]
    print("command: python tools/divergence.py --stream all --no-fold")
    completed = run_capture(command)
    lines = divergence_lines(completed.stdout)

    for line in lines:
        print(line)
    if not lines:
        print("no first-divergence lines parsed")

    streams = sum(1 for line in lines if line.startswith("=== STREAM"))
    errors = [line for line in lines if line.startswith("error:")]
    if completed.returncode != 0 and completed.stderr.strip():
        print("stderr: %s" % _clean(completed.stderr.strip().splitlines()[-1]))

    ok = completed.returncode == 0 and streams > 0 and not errors
    print("")
    detail = "%d stream(s)" % streams if ok else "no complete report"
    return _result("divergence", True, ok, detail)


def section_stress(selected):
    print(HEADERS["stress"])
    if not selected:
        print("skipped (optional; pass --stress)")
        print("")
        return _result("stress", False, True, "skipped")

    command = [sys.executable, STRESS, "50"]
    print("command: python src/crsim/tests/stress_battle.py 50")
    completed = run_capture(command)
    text = _clean(completed.stdout + "\n" + completed.stderr)
    if completed.returncode != 0:
        print("exit: %d" % completed.returncode)

    bad = None
    printed = 0
    for line in text.splitlines():
        if line.startswith("games="):
            # Drop the elapsed time so consecutive runs paste identically.
            print(re.sub(r" elapsed=[0-9.]+s", "", line))
            match = re.search(r"bad=(\d+)", line)
            if match:
                bad = int(match.group(1))
        elif line.startswith("seed=") and printed < 10:
            print(line)
            printed += 1
        elif line.strip().startswith("(") and printed < 10:
            print(line)
            printed += 1
    if bad is None:
        print("no games= summary parsed")

    ok = completed.returncode == 0 and bad == 0
    print("")
    detail = "games=50 bad=%s" % ("?" if bad is None else bad)
    return _result("stress", True, ok, detail)


def section_git():
    print(HEADERS["git"])
    head = run_capture(["git", "rev-parse", "HEAD"])
    subject = run_capture(["git", "log", "-1", "--pretty=%s"])
    status = run_capture(["git", "status", "--porcelain"])

    head_text = head.stdout.strip() if head.returncode == 0 else "unknown"
    subject_text = subject.stdout.strip() if subject.returncode == 0 else "unknown"
    print("head: %s" % (head_text or "unknown"))
    print("subject: %s" % (subject_text or "unknown"))

    paths = [line for line in status.stdout.splitlines() if line.strip()]
    tracked = len([line for line in paths if not line.startswith("??")])
    untracked = len([line for line in paths if line.startswith("??")])
    if paths:
        dirty = "dirty (modified=%d untracked=%d)" % (tracked, untracked)
    else:
        dirty = "clean"
    print("status: %s" % dirty)
    print("")
    return _result("git", False, True, dirty)


def _summary_line(result):
    if result["name"] == "git":
        state = "INFO"
    elif not result["selected"]:
        state = "SKIP"
    else:
        state = "PASS" if result["ok"] else "FAIL"
    return "%s: %s (%s)" % (result["name"], state, result["detail"])


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Print the crsim evidence dashboard (exit 0 only when every "
                    "selected check passes).")
    parser.add_argument("--quick", action="store_true",
                        help="skip suite, replay and divergence (git only)")
    parser.add_argument("--no-suite", action="store_true",
                        help="skip the full unittest discover")
    parser.add_argument("--no-replay", action="store_true",
                        help="skip src/crsim/tests/test_replay.py")
    parser.add_argument("--no-divergence", action="store_true",
                        help="skip tools/divergence.py")
    parser.add_argument("--stress", action="store_true",
                        help="also run stress_battle.py 50 (off by default)")
    args = parser.parse_args(argv)

    results = [
        section_suite(not (args.quick or args.no_suite)),
        section_replay(not (args.quick or args.no_replay)),
        section_divergence(not (args.quick or args.no_divergence)),
        section_stress(args.stress),
    ]
    results.append(section_git())

    print(HEADERS["summary"])
    for result in results:
        print(_summary_line(result))
    ok = all(result["ok"] for result in results)
    print("result: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
