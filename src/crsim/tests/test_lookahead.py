"""decision.add_lookahead gives exactly what the plain version gives.

``_plain`` is add_lookahead as first written: every option and guess on its own deep copy
of the battle, delay ticks included. The fast one (battle_snapshot forks, shared delay
ticks, optionally over processes) must match it on every outcome, to the last bit of the
score, and on the board each rollout ends on.

Run from src/crsim/tests: ``python -m unittest test_lookahead``.
"""

import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tools"))

import numpy as np  # noqa: E402

from bench_engine import BoardHasher  # noqa: E402
from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402
from crsim.rl.lookahead_pool import LookaheadPool  # noqa: E402
from crsim.seeding import rng as _rng  # noqa: E402

OPPONENTS = ("cb_building", "cb_minipekka", "cb_swarm", "cb_splash", "cb_beatdown", "cb_bait")


def _hash(battle):
    hasher = BoardHasher()
    hasher(battle)
    return hasher.digest.hexdigest()


def _plain(env, team, expert, options, horizon, seed, guesses, delay_ticks):
    """(outcomes, boards[option][guess])."""
    cfg = S.SearchConfig()
    root = env.bridge.battle
    base = S.score_state(root, team)
    mine, theirs = D._tower_hp(root, team), D._tower_hp(root, 1 - team)
    outcomes, boards = [], []
    for o in options:
        runs, ends = [], []
        for g in range(guesses):
            fork = env.bridge._fork_by_deepcopy()
            model = S.determinise(fork, team, expert.tracker, _rng([seed, g]), cfg, expert.level)
            S._advance(fork, model, delay_ticks)
            S._apply(env, fork, team, o.action)
            S._advance(fork, model, horizon)
            b = fork.battle
            ends.append(_hash(b))
            runs.append((max(mine - D._tower_hp(b, team), 0), max(theirs - D._tower_hp(b, 1 - team), 0),
                         S.leaf_value(b, team, base, cfg)))
        ours, enemy, value = np.array(runs, dtype=float).T
        outcome = {"our_tower_damage": int(ours.mean()), "enemy_tower_damage": int(enemy.mean()),
                   "balance": round(float(value.mean()), 2), "score": float(value.mean())}
        if guesses > 1:
            outcome["worst_balance"] = round(float(value.min()), 2)
        outcomes.append(outcome)
        boards.append(ends)
    return outcomes, boards


def _positions(opponent, team, seed, count, every=30):
    """(env, expert, options) at ``count`` moments of one game, the game played on between."""
    opp = B.make_bot(opponent)
    decks = [None, None]
    decks[team], decks[1 - team] = H.HOG_DECK, opp.deck
    env = _env.CrsimEnv(decks=tuple(decks), opponent=opp, agent_team=team, strict=True)
    obs, _ = env.reset(seed=seed)
    expert = H.Hog28Expert()
    expert.reset(0)
    last = 0
    for step in range(900):
        ctx = env._contexts[team]
        action = expert.act(obs, obs["action_mask"], ctx)
        if step - last >= every and obs["action_mask"][1:].any():
            options = D.build_options(expert, obs, ctx, B.View(obs, obs["action_mask"], ctx),
                                      D.DecisionConfig())
            if len(options) > 1:
                last = step
                yield env, expert, options
                count -= 1
                if not count:
                    return
        obs, _, term, trunc, _ = env.step(action)
        if term or trunc:
            return


class LookaheadTest(unittest.TestCase):

    def test_same_as_the_plain_version(self):
        checked, plays = 0, 0
        leaf_value = S.leaf_value
        ends = []

        def recording(battle, *args, **kwargs):
            ends.append(_hash(battle))
            return leaf_value(battle, *args, **kwargs)

        for number, opponent in enumerate(OPPONENTS):
            team = number % 2
            for env, expert, options in _positions(opponent, team, 40 + number, 9):
                guesses, delay = 1 + checked % 2, 5 * (checked % 3 > 0)
                case = (opponent, env.bridge.battle.tick, guesses, delay)
                before = _hash(env.bridge.battle)
                outcomes, boards = _plain(env, team, expert, options, 60, checked, guesses, delay)
                del ends[:]
                S.leaf_value = recording
                try:
                    D.add_lookahead(env, team, expert, options, 60, checked, guesses, delay)
                finally:
                    S.leaf_value = leaf_value
                self.assertEqual([o.outcome for o in options], outcomes, case)
                n = len(options)
                self.assertEqual([ends[i::n] for i in range(n)], boards, case)
                self.assertEqual(_hash(env.bridge.battle), before, case)
                checked += 1
                plays += len({tuple(b) for b in boards}) > 1
        self.assertGreaterEqual(checked, 50)
        self.assertGreater(plays, 40)     # the options do lead to different boards

    def test_pool_gives_the_same_and_survives_a_dead_worker(self):
        pool = LookaheadPool(3)
        self.addCleanup(pool.close)
        for number, (env, expert, options) in enumerate(_positions("cb_swarm", 1, 7, 6)):
            D.add_lookahead(env, 1, expert, options, 40, number, 3, 5)
            serial = [o.outcome for o in options]
            if number == 5:
                self.assertEqual(pool.fallbacks, 0, pool.last_error)
                pool.procs[0].terminate()
                pool.procs[0].join()
            D.add_lookahead(env, 1, expert, options, 40, number, 3, 5, pool=pool)
            self.assertEqual([o.outcome for o in options], serial)
        self.assertEqual(number, 5)
        self.assertGreater(pool.fallbacks, 0)


if __name__ == "__main__":
    unittest.main()
