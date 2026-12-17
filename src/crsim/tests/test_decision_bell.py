"""The end of overtime as the tie-breaker decides it (crsim.rl.decision_bell)."""

import os
import sys
import unittest
from types import SimpleNamespace as N

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from crsim.rl import decision_bell as DB


def battle(tick, ours, theirs, crowns=(0, 0)):
    hp = lambda v: N(hit_points=v, maximum=3052)
    units = [N(side=s, kind="princess", hp=hp(v), dead=False) for s, vs in ((0, ours), (1, theirs)) for v in vs]
    return N(tick=tick, units=units, crowns=lambda side: crowns[side])


class BellTest(unittest.TestCase):
    def test_usual_score_before(self):
        self.assertEqual(DB.blend(battle(DB.END - DB.FADE, (1000, 900), (200, 900)), 0, 0.3), 0.3)

    def test_usual_score_with_a_crown_ahead(self):
        self.assertEqual(DB.blend(battle(DB.END, (1000, 900), (200, 900), (1, 0)), 0, 0.3), 0.3)

    def test_weakest_tower_decides_at_the_end(self):
        b = battle(DB.END, (1021, 1116), (2136, 846))
        self.assertGreater(DB.blend(b, 0, -0.9), 0.5)
        self.assertLess(DB.blend(b, 1, 0.9), -0.5)
        self.assertLess(abs(DB.blend(b, 0, 1.0)), 1.0)


if __name__ == "__main__":
    unittest.main()
