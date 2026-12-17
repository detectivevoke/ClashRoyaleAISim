"""tools/tune_race.py: paired games, seeds of their own per round, and the ranking."""

import json
import os
import sys
import tempfile
import unittest
from collections import Counter

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")]

import tune_race as T  # noqa: E402


def row(player, seed, score, crowns=1, lost=0):
    return {"player": player, "bot": "hard_bait:x=1", "seed": seed, "team": 0, "hog": "28", "score": score,
            "crowns": crowns, "crowns_lost": lost, "tower_damage": 0, "hog_damage": 0}


class RaceTest(unittest.TestCase):
    def test_every_player_meets_the_same_games(self):
        js = T.jobs("1", 0, 8, ["look", "deep_a0"], "28")
        games = {n: [(j[2], j[3], j[4], j[6]) for j in js if j[0] == n] for n in ("look", "deep_a0")}
        self.assertEqual(games["look"], games["deep_a0"])
        self.assertEqual(len(set(games["look"])), 32)
        self.assertEqual(set(Counter((g[0], g[2]) for g in games["look"]).values()), {4, 2})   # sides even

    def test_later_rounds_go_through_every_deck_on_both_sides(self):
        n = len(T.V.every_deck())
        js = T.jobs("2", 0, 2 * n, ["look"], "28")
        self.assertEqual(len({(j[2], j[3], j[4]) for j in js}), len(js), "two games share a key")
        seen = Counter(j[12] for j in js if j[6] == "all")
        self.assertEqual((len(seen), min(seen.values()), max(seen.values())), (n, 6, 6))
        for bot in {j[2] for j in js}:
            sides = Counter(j[4] for j in js if j[2] == bot)
            self.assertLess(abs(sides[0] - sides[1]), 0.1 * sum(sides.values()), bot)
        self.assertEqual(len({c for d, _ in T.V.every_deck() for c in d}), 119)

    def test_fit_finds_the_weight_that_matters(self):
        table = {}
        for name, v in T.mixes().items():
            table[name] = {("b", s, 0, "28"): row(name, s, 0.3 + 0.2 * v["edge"] + 0.1 * (s % 3), 0, 0)
                           for s in range(12)}
        slope = T.fit(table)
        self.assertAlmostEqual(slope["edge"], 0.3, places=6)
        self.assertLess(max(abs(v) for w, v in slope.items() if w != "edge"), 1e-6)

    def test_every_mix_is_a_player(self):
        for n in T.mixes():
            T.D.make_player(T.settings(later=True)[n])

    def test_late_entries_play_only_when_named(self):
        self.assertFalse(set(T.LATE) & set(T.settings()))
        for name, spec in T.LATE.items():
            T.D.make_player(spec)
            self.assertEqual(len(T.jobs("2", 0, 1, [name], "28")), 4)

    def test_rounds_and_the_final_share_no_game(self):
        seeds = [{j[3] for j in T.jobs(r, 0, 200, ["look"], "28")} for r in ("1", "2", "3", "weights", "final")]
        for i, a in enumerate(seeds):
            self.assertGreaterEqual(len(a), 200)
            for b in seeds[:i]:
                self.assertFalse(a & b)

    def test_ranking_is_paired_and_survives_a_half_written_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.jsonl")
            with open(p, "w") as f:
                for s in range(6):
                    f.write(json.dumps(row("look", s, float(s % 2))) + "\n")
                    f.write(json.dumps(row("good", s, 1.0)) + "\n")
                f.write(json.dumps(row("good", 99, 0.0)) + "\n")     # no partner: not counted
                f.write('{"player": "goo')
            (best, *_rest) = T.rank(T.read([p]))
        self.assertEqual(best[1:7], ("good", 6, 6.0, 3.0, 3, 0))


if __name__ == "__main__":
    unittest.main()
