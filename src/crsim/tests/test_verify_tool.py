"""Subprocess and exit-status tests for ``tools/verify.py``.

The tool is run as a subprocess because that is how its output is pasted into a
report.  ``--quick --no-suite`` keeps this test fast (git only) and, just as
importantly, prevents the full discover from recursively invoking itself: the
suite discovers this file.

Exit semantics are pinned in-process as well: a selected check that fails must
return 1, while skipped sections must not.
"""

import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
_TOOL = os.path.join(_ROOT, "tools", "verify.py")

HEADERS = (
    "== SUITE ==",
    "== REPLAY ==",
    "== DIVERGENCE ==",
    "== STRESS ==",
    "== GIT ==",
    "== SUMMARY ==",
)


def _load_tool():
    spec = importlib.util.spec_from_file_location("crsim_verify_tool", _TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _completed(command, returncode, stdout="", stderr=""):
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


class VerifyToolSubprocessTest(unittest.TestCase):
    def test_quick_no_suite_prints_all_headers_and_exits_zero(self):
        completed = subprocess.run(
            [sys.executable, _TOOL, "--quick", "--no-suite"],
            cwd=_ROOT, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=90)
        output = completed.stdout + completed.stderr

        self.assertEqual(completed.returncode, 0, output)

        # Every section keeps its header when skipped, in the documented order.
        positions = [output.find(header) for header in HEADERS]
        self.assertNotIn(-1, positions, output)
        self.assertEqual(positions, sorted(positions), output)

        # Heavy sections are explicitly skipped; stress stays opt-in.
        self.assertIn("skipped (--quick or --no-suite)", output)
        self.assertIn("skipped (--quick or --no-replay)", output)
        self.assertIn("skipped (--quick or --no-divergence)", output)
        self.assertIn("skipped (optional; pass --stress)", output)

        # HEAD is the real one, and the tree status is printed compactly.
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=_ROOT, capture_output=True,
            text=True, check=True).stdout.strip()
        self.assertIn("head: %s" % head, output)
        self.assertRegex(output, r"(?m)^status: (clean|dirty \(modified=\d+ "
                                 r"untracked=\d+\))$")

        # No wall-clock summaries leak into the pasteable output.
        self.assertIsNone(re.search(r"Ran \d+ tests? in [0-9.]+s", output), output)
        self.assertIn("result: PASS", output)


class VerifyToolExitStatusTest(unittest.TestCase):
    def test_selected_failing_check_exits_nonzero(self):
        module = _load_tool()

        def fake_run(command, cwd=None):
            if "unittest" in command:
                return _completed(
                    command, 1, "",
                    "FAIL: test_boom (tests.test_x.Boom.test_boom)\n\n"
                    "Ran 1 test in 0.01s\n\nFAILED (failures=1)\n")
            if command[:2] == ["git", "status"]:
                return _completed(command, 0, "", "")
            return _completed(command, 0, "deadbeef\n", "")

        with mock.patch.object(module, "run_capture", fake_run):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = module.main(["--no-replay", "--no-divergence"])
        output = stream.getvalue()

        self.assertEqual(code, 1, output)
        self.assertIn("FAIL test_boom", output)
        self.assertIn("suite: FAIL (Ran 1 / FAILED (failures=1))", output)
        self.assertIn("replay: SKIP (skipped)", output)
        self.assertIn("result: FAIL", output)

    def test_selected_passing_check_exits_zero_and_skips_do_not_fail(self):
        module = _load_tool()

        def fake_run(command, cwd=None):
            if "unittest" in command:
                return _completed(command, 0, "", "Ran 1 test in 0.01s\n\nOK\n")
            if command[:2] == ["git", "status"]:
                return _completed(command, 0, "", "")
            return _completed(command, 0, "deadbeef\n", "")

        with mock.patch.object(module, "run_capture", fake_run):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                code = module.main(["--no-replay", "--no-divergence"])
        output = stream.getvalue()

        self.assertEqual(code, 0, output)
        self.assertIn("suite: PASS (Ran 1 / OK)", output)
        self.assertIn("divergence: SKIP (skipped)", output)
        self.assertIn("result: PASS", output)


if __name__ == "__main__":
    unittest.main()
