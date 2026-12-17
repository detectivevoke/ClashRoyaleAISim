"""Run the crsim tests in ONE process (as ``python -m unittest discover`` does) and
guard the shared card tables per module.

tools/run_suite.py runs every module in its own process, so state one module leaves
behind never reaches another. This runner is the opposite check: all modules in
discover order in a single interpreter, with a snapshot of the shared tables
(crsim/shared_tables.py) before and after each module. It reports

* LEAK: a module that left a shared table changed, with the rows (the order-dependence
  source test_zz_shared_tables can only see in aggregate);
* reds, split into those covered by tools/known_red.txt and NEW ones. A red here that
  passes under run_suite (module alone) is order-dependent: fix the leak, do not
  allowlist it. A red that comes and goes on reruns under load is timing-flaky: list it
  in known_red.txt with a reason starting "flaky".

Usage (repo root):

    python tools/single_process_suite.py --quick        # everything but the slow tier
    python tools/single_process_suite.py                # all modules
    python tools/single_process_suite.py test_evo_*     # only these (globs)

Exit code 1 on any leak or new red, else 0.
"""

from __future__ import annotations

import argparse
import fnmatch
import io
import os
import sys
import time
import unittest

TOOLS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, TOOLS)
import run_suite  # noqa: E402

SRC = os.path.join(run_suite.REPO, "src")


def module_names(patterns, quick):
    names = []
    for job in run_suite.discover(False, None):
        if quick and run_suite.is_slow(job):
            continue
        if patterns and not any(fnmatch.fnmatch(job.name, p) for p in patterns):
            continue
        names.append(job.name)
    return names


def test_id(test):
    # "module.Class.method" -> "Class.method"; a load failure is "<crash>".
    parts = test.id().split(".")
    if parts[0].startswith("unittest") or type(test).__name__ == "_FailedTest":
        return "<crash>"
    return ".".join(parts[1:])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("modules", nargs="*", help="module names or globs (default: all)")
    parser.add_argument("--quick", action="store_true", help="skip the slow tier")
    parser.add_argument("--known-red", default=run_suite.KNOWN_RED_PATH)
    parser.add_argument("-v", "--verbose", action="store_true", help="print every module")
    args = parser.parse_args(argv)

    os.chdir(run_suite.CRSIM_TESTS)
    for path in (run_suite.CRSIM_TESTS, SRC):
        if path not in sys.path:
            sys.path.insert(0, path)
    from crsim import shared_tables

    known = run_suite.load_known_red(args.known_red)
    loader = unittest.TestLoader()
    leaks, new_red, covered_red = [], [], []
    start = time.monotonic()
    for name in module_names(args.modules, args.quick):
        before = shared_tables.snapshot()
        stream = io.StringIO()
        result = unittest.TextTestResult(stream, descriptions=False, verbosity=0)
        t0 = time.monotonic()
        try:
            suite = loader.loadTestsFromName(name)
        except Exception as exc:  # import failure
            new_red.append((name, "<crash>", "IMPORT %r" % exc))
            continue
        suite.run(result)
        reds = ([("FAIL", t) for t, _ in result.failures]
                + [("ERROR", t) for t, _ in result.errors]
                + [("UNEXPECTED SUCCESS", t) for t in result.unexpectedSuccesses])
        for kind, test in reds:
            tid = test_id(test)
            entry = (name, tid, kind)
            (covered_red if run_suite.covered(known, name, tid) else new_red).append(entry)
        leaked = shared_tables.changes(before)
        if leaked:
            leaks.append((name, leaked))
            shared_tables.restore(before)   # do not let one leak cascade into later modules
        if args.verbose or reds or leaked:
            print("%-44s ran %4d  red %2d  leak %s  %5.1fs" % (
                name, result.testsRun, len(reds), "YES" if leaked else "no",
                time.monotonic() - t0), flush=True)

    for name, lines in leaks:
        print("\nLEAK %s left the shared tables changed:" % name)
        for line in lines:
            print("  " + line)
    if covered_red:
        print("\nknown reds (tools/known_red.txt):")
        for name, tid, kind in covered_red:
            print("  %s::%s  [%s]" % (name, tid, kind))
    if new_red:
        print("\nNEW REDS in a single process (green alone => order-dependent):")
        for name, tid, kind in new_red:
            print("  %s::%s  [%s]" % (name, tid, kind))
    bad = bool(leaks or new_red)
    print("\n%d leaks, %d new reds, %d known reds; %.0fs. RESULT: %s" % (
        len(leaks), len(new_red), len(covered_red), time.monotonic() - start,
        "RED" if bad else "OK"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
