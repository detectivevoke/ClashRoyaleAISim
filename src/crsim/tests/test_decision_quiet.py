"""The quiet tail of the lookahead: dangers that only show after its horizon."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

from crsim.env import CrsimEnv
from crsim.rl import decision as D
from crsim.rl import search as S

HOG = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log")


class Still:
    """An opponent that plays nothing."""

    def act(self, battle):
        pass


def board(card, x, y, ours):
    deck = (card,) + tuple(c for c in HOG if c != card)[:7]
    for seed in range(1, 300):
        env = CrsimEnv(decks=(HOG, deck))
        env.reset(seed=seed)
        if card in env.bridge.get_hand(1) and ours in env.bridge.get_hand(0):
            break
    b = env.bridge.battle
    for _ in range(95):
        b.step()
    b.sides[0].elixir = b.sides[1].elixir = 100000
    assert b.play_card(1, card, x, y)
    for _ in range(20):
        b.step()
    b.sides[0].elixir = 50000                  # at a full bar waiting wastes elixir
    return env


def values(env, ours, spots, quiet, tail=0.5, gain=1.0):
    """The score of waiting, then of ``ours`` on each spot."""
    slot = env.bridge.get_hand(0).index(ours)
    actions = [0] + [a for x, y in spots for a in range(1, env.action_space.n)
                     if env.decode_action(a, 0)[0] == slot and env.decode_action(a, 0)[2:] == (x, y)]
    assert len(actions) == len(spots) + 1, actions
    base = S.score_state(env.bridge.battle, 0)
    base["quiet"] = (quiet, tail, gain)
    out = D._play_out(env, env.bridge.snapshot_state(), 0, Still(), 50000, actions, 0, 60, base)
    return [v for _, _, v in out]


class Quiet(unittest.TestCase):
    def test_off_is_the_old_score(self):
        env = board("Xbow", 14500, 18500, "Cannon")
        self.assertEqual(values(env, "Cannon", [], 0), values(env, "Cannon", [], 0, 1.0))

    def test_xbow_must_be_answered(self):
        env = board("Xbow", 14500, 18500, "Knight")
        wait, knight = values(env, "Knight", [(14500, 14500)], 0)
        wait2, knight2 = values(env, "Knight", [(14500, 14500)], 140)
        self.assertLess(wait2, wait)
        self.assertGreater(knight2 - wait2, knight - wait + 0.1)

    def test_hog_into_an_inferno_tower(self):
        env = board("InfernoTower", 8500, 22500, "HogRider")
        wait, hog = values(env, "HogRider", [(3500, 14500)], 140)
        self.assertGreater(wait, hog)
        wait, hog = values(env, "HogRider", [(3500, 14500)], 200, 0.5, 0.0)
        self.assertGreater(wait, hog)

    def test_the_pool_agrees(self):
        self.assertEqual(D.config_from_spec("horizon=60,quiet=140,tail=0.4").quiet, 140)


if __name__ == "__main__":
    unittest.main()
