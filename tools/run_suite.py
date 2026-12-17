"""Run the whole test suite in parallel worker processes and gate on NEW reds only.

Every ``src/crsim/tests/test_*.py`` module runs on its own (``python -m unittest -v
<module>`` from ``src/crsim/tests``), several at once, longest first. The vision tests
(``vision/tests/test_*.py``) run as scripts under the vision venv when that venv is
found; they are skipped otherwise.

Usage (from the repo root, or anywhere):

    python tools/run_suite.py --quick          # the push gate: everything but the slow tier
    python tools/run_suite.py                  # full suite
    python tools/run_suite.py --jobs 8         # more workers (default 4: the CPU is shared)
    python tools/run_suite.py test_battle test_bridge   # only these modules
    python tools/run_suite.py --list --quick   # what would run, in schedule order
    python tools/run_suite.py --record         # also rewrite tools/suite_durations.json

Exit code: 0 when every red is covered by ``tools/known_red.txt``, 1 when there is a NEW
red (a failing/erroring test, an unexpected success, a crashed or timed-out module that
the allowlist does not cover), 2 on a usage error.

known_red.txt: one entry per line, ``# reason`` after it.
    test_replay::*                                    the whole module may be red
    test_harness::HarnessTest.test_x                  one test (``Class.method``)
    vision:test_live_loop::*                          a vision script
Allowlisted entries that are now green are listed as "stale" so they can be deleted
(except entries whose reason starts with "flaky", which are expected to pass sometimes).

Durations: tools/suite_durations.json holds seconds per module. It is read for
longest-first scheduling (unknown modules go first) and is only written with --record,
so ordinary gate runs do not dirty the tree.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRSIM_TESTS = os.path.join(REPO, "src", "crsim", "tests")
VISION_DIR = os.path.join(REPO, "vision")
VISION_TESTS = os.path.join(VISION_DIR, "tests")
DURATIONS_PATH = os.path.join(REPO, "tools", "suite_durations.json")
KNOWN_RED_PATH = os.path.join(REPO, "tools", "known_red.txt")

# The slow tier: skipped by --quick. Recording replays, the long fold/perf/stress
# measurements, and anything named like a fuzzer. Keep this list short: everything
# else belongs in the gate (see tools/suite_durations.json for what is slow).
SLOW_PATTERNS = (
    "test_replay",
    "test_harness",
    "test_hero_split_recording",
    "test_e2e_event_fold",
    "test_perf_budget",
    "test_stress_matrix",
    "test_multiplayer_e2e",
    "*fuzz*",
)

DEFAULT_TIMEOUT = 1200        # seconds per module
UNKNOWN_DURATION = 1.0e9      # schedule never-measured modules first

SUMMARY_RE = re.compile(r"^(OK|FAILED)(?: \((.*)\))?\s*$")
RAN_RE = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s")
HEADER_RE = re.compile(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): (\S+) \(([^)]+)\)")
VERBOSE_RE = re.compile(r"^(\S+) \(([^)]+)\)(?:\s.*)? \.\.\. (.*)$")


class Job:
    def __init__(self, kind, name, path):
        self.kind = kind          # "crsim" or "vision"
        self.name = name          # module name, e.g. test_battle
        self.path = path

    @property
    def key(self):
        return self.name if self.kind == "crsim" else "vision:" + self.name


class Result:
    def __init__(self, job):
        self.job = job
        self.status = "?"         # OK / FAILED / TIMEOUT / CRASH / SKIPPED
        self.ran = 0
        self.failures = 0
        self.errors = 0
        self.skipped = 0
        self.xfail = 0
        self.xpass = 0
        self.red_ids = []         # (kind, "Class.method") for FAIL / ERROR / UNEXPECTED SUCCESS
        self.seconds = 0.0
        self.exit_code = None
        self.log = None
        self.new_red = []
        self.covered_red = []

    @property
    def red(self):
        return self.status not in ("OK", "SKIPPED")


# ------------------------------------------------------------------------ discovery
def discover(include_vision, vision_python):
    jobs = []
    for fname in sorted(os.listdir(CRSIM_TESTS)):
        if fname.startswith("test_") and fname.endswith(".py"):
            jobs.append(Job("crsim", fname[:-3], os.path.join(CRSIM_TESTS, fname)))
    if include_vision and vision_python and os.path.isdir(VISION_TESTS):
        for fname in sorted(os.listdir(VISION_TESTS)):
            if fname.startswith("test_") and fname.endswith(".py"):
                jobs.append(Job("vision", fname[:-3], os.path.join(VISION_TESTS, fname)))
    return jobs


def find_vision_python(explicit):
    if explicit:
        return explicit if os.path.isfile(explicit) else None
    if os.environ.get("CRSIM_VISION_PYTHON"):
        candidate = os.environ["CRSIM_VISION_PYTHON"]
        return candidate if os.path.isfile(candidate) else None
    rel = os.path.join("vision", ".venv", "Scripts", "python.exe") if os.name == "nt" \
        else os.path.join("vision", ".venv", "bin", "python")
    local = os.path.join(REPO, rel)
    if os.path.isfile(local):
        return local
    # A git worktree has no venv of its own: use the main checkout's.
    root = main_checkout()
    if root:
        candidate = os.path.join(root, rel)
        return candidate if os.path.isfile(candidate) else None
    return None


def main_checkout():
    """The main checkout's root (first `git worktree list` entry), or None."""
    try:
        out = subprocess.run(["git", "-C", REPO, "worktree", "list", "--porcelain"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if line.startswith("worktree "):
            return os.path.normpath(line[len("worktree "):].strip())
    return None


VENDOR_REL = os.path.join("vision", "vendor", "clashroyaleai", "perception")


def vision_extra_path():
    """vision/vendor is git-ignored, so a worktree lacks the vendored CRBAB perception
    tree (``clashroyalebuildabot``). Borrow the main checkout's, read-only."""
    if os.path.isdir(os.path.join(REPO, VENDOR_REL)):
        return None
    root = main_checkout()
    if root and os.path.isdir(os.path.join(root, VENDOR_REL)):
        return os.path.join(root, VENDOR_REL)
    return None


def is_slow(job):
    return any(fnmatch.fnmatch(job.name, pattern) for pattern in SLOW_PATTERNS)


# ------------------------------------------------------------------------ allowlist
def load_known_red(path):
    """Return {(key, test_pattern): reason}. test_pattern '*' covers the whole module."""
    entries = {}
    if not os.path.isfile(path):
        return entries
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            spec, _, reason = line.partition("#")
            spec = spec.strip()
            module, sep, test = spec.partition("::")
            entries[(module.strip(), test.strip() if sep else "*")] = reason.strip()
    return entries


def covered(known, key, test_id):
    for (module, pattern) in known:
        if module == key and (pattern == "*" or fnmatch.fnmatch(test_id, pattern)):
            return True
    return False


# ------------------------------------------------------------------------ running
def kill_tree(proc):
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True)
    else:
        proc.kill()


def run_job(job, timeout, log_dir, vision_python):
    result = Result(job)
    log_path = os.path.join(log_dir, job.key.replace(":", "_") + ".log")
    result.log = log_path
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    if job.kind == "crsim":
        cmd = [sys.executable, "-m", "unittest", "-v", job.name]
        cwd = CRSIM_TESTS
    else:
        cmd = [vision_python, job.path]
        cwd = VISION_DIR
        extra = vision_extra_path()
        if extra:
            env["PYTHONPATH"] = os.pathsep.join(
                p for p in (extra, env.get("PYTHONPATH")) if p)
    start = time.monotonic()
    # Output goes to a file, not a pipe: a grandchild that outlives a killed module
    # cannot then hang the runner on an open pipe.
    with open(log_path, "w", encoding="utf-8", errors="replace") as log:
        log.write("$ %s   (cwd %s)\n" % (" ".join(cmd), cwd))
        log.flush()
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            result.exit_code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            proc.wait()
            result.status = "TIMEOUT"
    result.seconds = time.monotonic() - start
    with open(log_path, encoding="utf-8", errors="replace") as log:
        text = log.read()
    parse_output(result, text)
    return result


def parse_output(result, text):
    summary = None
    seen = set()
    for line in text.splitlines():
        line = line.rstrip()
        match = RAN_RE.match(line)
        if match:
            result.ran += int(match.group(1))
            continue
        match = SUMMARY_RE.match(line)
        if match:
            summary = match
            for part in (match.group(2) or "").split(","):
                name, _, value = part.strip().partition("=")
                if not value.isdigit():
                    continue
                value = int(value)
                if name == "failures":
                    result.failures += value
                elif name == "errors":
                    result.errors += value
                elif name == "skipped":
                    result.skipped += value
                elif name == "expected failures":
                    result.xfail += value
                elif name == "unexpected successes":
                    result.xpass += value
            continue
        match = HEADER_RE.match(line)
        if match:
            kind, method, where = match.groups()
            add_red(result, seen, kind, method, where)
            continue
        match = VERBOSE_RE.match(line)
        if match and match.group(3).startswith("unexpected success"):
            add_red(result, seen, "UNEXPECTED SUCCESS", match.group(1), match.group(2))
    if result.status == "TIMEOUT":
        return
    if summary is None:
        if result.job.kind == "vision" and result.exit_code == 0:
            result.status = "OK"      # plain-function script with its own pass line
        else:
            result.status = "CRASH"
        return
    if result.exit_code not in (0, None) and summary.group(1) == "OK":
        result.status = "CRASH"       # unittest said OK but the process failed
    else:
        result.status = summary.group(1)
    if result.status == "OK" and result.xpass:
        result.status = "FAILED"      # unittest <3.12 reports xpass under OK


def add_red(result, seen, kind, method, where):
    # where is "module.Class.method" (3.11+) or "module.Class" (older).
    parts = where.split(".")
    if parts and parts[0] in (result.job.name, "__main__"):
        parts = parts[1:]
    if parts and parts[-1] == method:
        parts = parts[:-1]
    test_id = ".".join(parts + [method])
    if (kind, test_id) not in seen:
        seen.add((kind, test_id))
        result.red_ids.append((kind, test_id))


def classify(result, known):
    key = result.job.key
    if result.status in ("TIMEOUT", "CRASH") or (result.red and not result.red_ids):
        tag = "<%s>" % result.status.lower()
        (result.covered_red if covered(known, key, tag) else result.new_red).append(
            (result.status, tag))
    for kind, test_id in result.red_ids:
        (result.covered_red if covered(known, key, test_id) else result.new_red).append(
            (kind, test_id))


# ------------------------------------------------------------------------ reporting
def fmt_seconds(seconds):
    return "%5.0fs" % seconds if seconds >= 10 else "%5.1fs" % seconds


def report(results, known, wall, ran_keys, log_dir, verbose):
    results = sorted(results, key=lambda r: r.job.key)
    print()
    print("%-38s %-8s %6s %5s %5s %5s %5s %5s %7s" % (
        "module", "status", "ran", "fail", "err", "skip", "xfail", "xpass", "time"))
    for r in results:
        if r.red or verbose:
            flag = "" if not r.red else ("  NEW RED" if r.new_red else "  known")
            print("%-38s %-8s %6d %5d %5d %5d %5d %5d %7s%s" % (
                r.job.key, r.status, r.ran, r.failures, r.errors, r.skipped,
                r.xfail, r.xpass, fmt_seconds(r.seconds), flag))
    green = [r for r in results if not r.red]
    if not verbose:
        print("(%d green modules not listed; -v lists all)" % len(green))

    new = [r for r in results if r.new_red]
    if new:
        print("\nNEW REDS (not in tools/known_red.txt):")
        for r in new:
            for kind, test_id in r.new_red:
                print("  %s::%s  [%s]" % (r.job.key, test_id, kind))
            print("    log: %s" % r.log)

    # Stale allowlist entries: the module ran and the entry matched nothing red.
    stale = []
    by_key = {r.job.key: r for r in results}
    for (module, pattern), reason in sorted(known.items()):
        if module not in ran_keys or reason.lower().startswith("flaky"):
            continue
        r = by_key[module]
        ids = [t for _, t in r.red_ids] + ["<%s>" % r.status.lower()]
        if r.status == "OK" or not any(
                pattern == "*" or fnmatch.fnmatch(t, pattern) for t in ids):
            stale.append("%s::%s" % (module, pattern))
    if stale:
        print("\nSTALE known_red entries (now green; delete them):")
        for entry in stale:
            print("  " + entry)

    totals = {k: sum(getattr(r, k) for r in results)
              for k in ("ran", "failures", "errors", "skipped", "xfail", "xpass")}
    cpu = sum(r.seconds for r in results)
    print("\n%d modules: %d green, %d red (%d with new reds). tests %d, fail %d, error %d, "
          "skip %d, xfail %d, xpass %d. wall %.0fs, sum of module time %.0fs."
          % (len(results), len(green), len(results) - len(green), len(new),
             totals["ran"], totals["failures"], totals["errors"], totals["skipped"],
             totals["xfail"], totals["xpass"], wall, cpu))
    print("logs: %s" % log_dir)
    print("RESULT: %s" % ("NEW RED" if new else "OK (no new reds)"))
    return 1 if new else 0


def write_json(path, results, wall):
    payload = {"wall_seconds": round(wall, 1), "modules": [{
        "module": r.job.key, "status": r.status, "ran": r.ran, "failures": r.failures,
        "errors": r.errors, "skipped": r.skipped, "expected_failures": r.xfail,
        "unexpected_successes": r.xpass, "seconds": round(r.seconds, 1),
        "red": ["%s %s" % pair for pair in r.red_ids],
        "new_red": ["%s %s" % pair for pair in r.new_red], "log": r.log,
    } for r in sorted(results, key=lambda r: r.job.key)]}
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=1)


def load_durations():
    try:
        with open(DURATIONS_PATH, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def save_durations(durations, results):
    for r in results:
        if r.status != "TIMEOUT":
            durations[r.job.key] = round(r.seconds, 1)
    with open(DURATIONS_PATH, "w", encoding="utf-8") as handle:
        json.dump(dict(sorted(durations.items())), handle, indent=1)
        handle.write("\n")


# ------------------------------------------------------------------------ main
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("modules", nargs="*",
                        help="run only these modules (names or globs, e.g. test_battle "
                             "'test_card_audit_*' vision:test_wave2)")
    parser.add_argument("--quick", action="store_true",
                        help="skip the slow tier (%s)" % ", ".join(SLOW_PATTERNS))
    parser.add_argument("--jobs", "-j", type=int, default=4,
                        help="parallel worker processes (default 4)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                        help="per-module timeout in seconds (default %d)" % DEFAULT_TIMEOUT)
    parser.add_argument("--no-vision", action="store_true", help="skip the vision tests")
    parser.add_argument("--vision-python", help="vision venv interpreter (default: "
                        "vision/.venv, or the main checkout's)")
    parser.add_argument("--known-red", default=KNOWN_RED_PATH, help="allowlist file")
    parser.add_argument("--record", action="store_true",
                        help="write measured durations to tools/suite_durations.json")
    parser.add_argument("--json", help="also write the results as JSON to this path")
    parser.add_argument("--log-dir", help="where per-module logs go (default: a temp dir)")
    parser.add_argument("--list", action="store_true", help="print the schedule and exit")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="list green modules too")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be >= 1")

    vision_python = None if args.no_vision else find_vision_python(args.vision_python)
    jobs = discover(not args.no_vision, vision_python)
    if args.modules:
        jobs = [j for j in jobs if any(fnmatch.fnmatch(j.key, p) or fnmatch.fnmatch(j.name, p)
                                       for p in args.modules)]
        if not jobs:
            parser.error("no module matches %s" % args.modules)
    elif args.quick:
        jobs = [j for j in jobs if not is_slow(j)]

    durations = load_durations()
    jobs.sort(key=lambda j: (-durations.get(j.key, UNKNOWN_DURATION), j.key))

    if args.list:
        for j in jobs:
            d = durations.get(j.key)
            print("%-40s %s%s" % (j.key, "%.1fs" % d if d is not None else "unmeasured",
                                  "  [slow]" if is_slow(j) else ""))
        print("%d modules; vision python: %s" % (len(jobs), vision_python or "not found"))
        return 0

    if not args.no_vision and not vision_python:
        print("vision venv not found: vision tests skipped (--vision-python to point at it)")
    log_dir = args.log_dir or tempfile.mkdtemp(prefix="crsim_suite_")
    os.makedirs(log_dir, exist_ok=True)
    known = load_known_red(args.known_red)
    print("running %d modules with %d workers, timeout %.0fs each%s"
          % (len(jobs), args.jobs, args.timeout, " (quick tier)" if args.quick else ""))

    lock = threading.Lock()
    results = []
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(run_job, j, args.timeout, log_dir, vision_python)
                   for j in jobs]
        for future in concurrent.futures.as_completed(futures):
            r = future.result()
            classify(r, known)
            with lock:
                results.append(r)
                mark = "ok " if not r.red else ("NEW" if r.new_red else "red")
                print("[%3d/%d] %s %-38s %-8s %s" % (
                    len(results), len(jobs), mark, r.job.key, r.status,
                    fmt_seconds(r.seconds)), flush=True)
    wall = time.monotonic() - start

    if args.record:
        save_durations(durations, results)
    if args.json:
        write_json(args.json, results, wall)
    return report(results, known, wall, {r.job.key for r in results}, log_dir, args.verbose)


if __name__ == "__main__":
    sys.exit(main())
