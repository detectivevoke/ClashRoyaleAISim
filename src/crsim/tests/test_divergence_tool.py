# The one-command divergence report used as evidence in every report.
#
# The tool is a subprocess because that is how it is run and pasted: this test
# pins its exit status, the metric vocabulary and the first-entity line.  A tiny
# --limit keeps the test under the 30 s budget (measured ~3 s).
"""Subprocess smoke test for ``tools/divergence.py``."""

import os
import re
import subprocess
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
_TOOL = os.path.join(_ROOT, "tools", "divergence.py")

METRICS = ("crowns", "elixir", "king_hp", "princess_hp",
           "unit_existence", "unit_position")


class DivergenceToolTest(unittest.TestCase):
    def test_reports_metric_names_and_first_divergent_entity(self):
        completed = subprocess.run(
            [sys.executable, _TOOL, "--stream", "scripted_ladder",
             "--level", "11", "--limit", "220"],
            cwd=_ROOT, capture_output=True, text=True, timeout=25)
        output = completed.stdout + completed.stderr

        self.assertEqual(completed.returncode, 0, output)
        for metric in METRICS:
            self.assertIn("metric %s:" % metric, output)

        # The metric block is deterministic and sorted.
        metric_order = [line.split(":")[0].split()[-1]
                        for line in output.splitlines()
                        if line.startswith("metric ")]
        self.assertEqual(metric_order, sorted(METRICS))

        # The first divergent body is reached before tick 220 on this recording
        # (measured at 193), so the line carries values, not `none`.
        entity_lines = [line for line in output.splitlines()
                        if line.startswith("first divergent entity:")]
        self.assertEqual(len(entity_lines), 1, output)
        entity_line = entity_lines[0]
        self.assertIn("tick=", entity_line)
        self.assertIn("id=", entity_line)
        self.assertIn("recorded=", entity_line)
        self.assertIn("ours=", entity_line)
        self.assertNotIn("none", entity_line)

        # No object addresses: the output is meant to be pasted into a report.
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{6,}", output), output)


if __name__ == "__main__":
    unittest.main()
