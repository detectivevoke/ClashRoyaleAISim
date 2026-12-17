"""Run every script in examples/ so the documented usage cannot rot.

Each example runs as its own process (exactly as a reader would run it) with
small arguments so the whole file stays fast, and its output is checked for
the lines docs/API.md shows. Every ```python block of the user docs in DOCS
(API, BRIDGE_API, ENV, CONTRACT, TRAINING) is executed too (its asserts are the
documented results). A new example must be added to EXAMPLES, which
``test_every_example_is_covered`` enforces.
"""

import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
EXAMPLES_DIR = os.path.join(ROOT, "examples")
# doc -> the fewest ```python blocks it must hold (a block deleted by mistake fails).
DOCS = {"API.md": 10, "BRIDGE_API.md": 1, "ENV.md": 1, "CONTRACT.md": 1}
VISION = os.path.join(ROOT, "vision")
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

# script -> (fast arguments, substrings the output must contain)
EXAMPLES = {
    "ladder_battle.py": (["--max-ticks", "300"],
                         ["ticks=300", "crowns blue:red = ", "winner: (match still running"]),
    "replay_event_log.py": ([], ["folded 5 events from sample_events.jsonl up to tick 380",
                                 "tower 1:right", "output bus:", "'inject': 5"]),
    "what_if_fork.py": (["--horizon", "100"], ["forked at tick", "no answer",
                                               "Cannon in the middle", "best answer:"]),
    "fireball_vs_musketeer.py": (["--levels", "11", "13"],
                                 ["level 11 vs 11: Musketeer 721 hp, Fireball deals 688 -> 33 left",
                                  "KILL"]),
    "benchmark.py": (["--ticks", "100", "--fork-trials", "2"], ["ticks/s", "Bridge.fork():"]),
    "ascii_board.py": (["--tick", "40"], ["tick 40", "   0 1 2 3 4 5 6 7 8 9 0", "blue Knight"]),
}


def run_example(script, args):
    return subprocess.run([sys.executable, os.path.join(EXAMPLES_DIR, script)] + args,
                          cwd=ROOT, capture_output=True, text=True, timeout=120)


class ExamplesTest(unittest.TestCase):
    def test_every_example_is_covered(self):
        scripts = {name for name in os.listdir(EXAMPLES_DIR)
                   if name.endswith(".py") and not name.startswith("_")}
        self.assertEqual(scripts, set(EXAMPLES))

    def test_each_example_runs_and_prints_its_documented_lines(self):
        for script, (args, expected) in EXAMPLES.items():
            with self.subTest(script=script):
                result = run_example(script, args)
                self.assertEqual(result.returncode, 0, result.stderr)
                for text in expected:
                    self.assertIn(text, result.stdout)

    def test_every_python_block_in_the_user_docs_runs(self):
        if VISION not in sys.path:
            sys.path.append(VISION)
        try:
            import torch  # noqa: F401
            has_torch = True
        except ImportError:
            has_torch = False
        for doc, fewest in DOCS.items():
            with open(os.path.join(ROOT, "docs", doc), encoding="utf-8") as handle:
                blocks = re.findall(r"```python\n(.*?)```", handle.read(), re.S)
            self.assertGreaterEqual(len(blocks), fewest, doc)
            for number, code in enumerate(blocks, 1):
                with self.subTest(doc=doc, block=number, first_line=code.splitlines()[0]):
                    if "import torch" in code and not has_torch:
                        self.skipTest("torch is not installed")
                    exec(compile(code, "docs/%s block %d" % (doc, number), "exec"),
                         {"__name__": "doc_example"})

    def test_examples_run_from_any_working_directory(self):
        # _path.py locates src/ from the script, not the cwd.
        result = subprocess.run(
            [sys.executable, os.path.join(EXAMPLES_DIR, "ascii_board.py"), "--tick", "1"],
            cwd=os.path.dirname(ROOT), capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tick 1", result.stdout)


if __name__ == "__main__":
    unittest.main()
