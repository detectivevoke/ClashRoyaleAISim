"""tools/decision_eval.py: --fresh and --seed must both change the games."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))


def seeds(*args):
    import decision_eval as E
    jobs = []

    class Pool:
        def __init__(self, *_): pass
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def imap_unordered(self, fn, js):
            jobs.extend(js)
            return [{"player": j[0], "bot": j[2], "seed": j[3], "team": j[4], "score": 0.5, "asked": 0,
                     "errors": 0, "last_error": None, "model_ms": 0.0} for j in js]

    with tempfile.TemporaryDirectory() as d, mock.patch("builtins.print"), \
            mock.patch.object(E.mp, "get_context", lambda *_: mock.Mock(Pool=Pool)), \
            mock.patch.object(sys, "argv", ["x", "a=rules", "--per", "3", "--out", os.path.join(d, "o"), *args]):
        E.main()
    return {j[3] for j in jobs}


class SeedsTest(unittest.TestCase):
    def test_fresh_and_seed_give_other_games(self):
        sets = [seeds(), seeds("--fresh", "1"), seeds("--fresh", "2"), seeds("--seed", "12")]
        for i, a in enumerate(sets):
            for b in sets[:i]:
                self.assertFalse(a & b)
        self.assertEqual(sets[1], seeds("--fresh", "1"))


if __name__ == "__main__":
    unittest.main()
