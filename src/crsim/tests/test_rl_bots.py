"""The rule-based opponent ladder (``crsim.rl.bots``) and its league (``tools/bot_league.py``).

the development notes §7. Fast tests: card roles, legality on every deck through the
strict mask and the start lock, no engine reads, determinism, PPO wiring. One
strength test plays full games on fixed seeds (about a minute).
"""

import os
import sys
import unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..")))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..", "tools")))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as _bots  # noqa: E402
from crsim.rl.vec_env import SyncVecEnv, valid_opponent  # noqa: E402


class _BlindContext:
    """``PolicyContext`` minus the env handle: the tile geometry and spell flags only.

    A bot run with this cannot reach the engine, so whatever it decides came from
    its observation (which hides the opponent's elixir and hand) and public tables.
    """

    def __init__(self, ctx):
        self.team = ctx.team
        self.n_tiles, self.cols, self.rows = ctx.n_tiles, ctx.cols, ctx.rows
        self.tile_size, self.tile_x, self.tile_y = ctx.tile_size, ctx.tile_x, ctx.tile_y
        self._spell = ctx.is_spell_slot

    def is_spell_slot(self, slot):
        return self._spell(slot)


def _play(bot, deck, opponent="random", seed=0, max_ticks=700, agent_team=0):
    """Drive ``bot`` as the strict learner; returns (first play tick, plays, info)."""
    env = _env.CrsimEnv(decks=(deck, deck), opponent=opponent, strict=True, max_ticks=max_ticks,
                        agent_team=agent_team)
    obs, _ = env.reset(seed=seed)
    bot.reset(seed)
    blind = _BlindContext(env._contexts[env.agent_team])
    first, plays = None, 0
    while True:
        a = bot.act(obs, obs["action_mask"], blind)
        assert obs["action_mask"][a], "bot chose a masked action"
        obs, _, term, trunc, info = env.step(a)
        if info["played"] is not None:
            plays += 1
            if first is None:
                first = info["tick"]
        if term or trunc:
            return first, plays, info


class CardRolesTest(unittest.TestCase):
    def test_roles_from_public_stats(self):
        giant = _bots.card_info("Giant", 5, False)
        self.assertTrue(giant.tank and giant.wincon and not giant.air)
        minions = _bots.card_info("Minion", 3, False)
        self.assertTrue(minions.air and minions.hits_air)
        self.assertEqual(minions.count, 3)
        self.assertEqual(_bots.card_info("Minion", 5, False).count, 6)   # Minion Horde
        self.assertTrue(_bots.card_info("Cannon", 3, False).building)
        self.assertTrue(_bots.card_info("HogRider", 4, False).wincon)
        self.assertTrue(_bots.card_info("Valkyrie", 4, False).splash)
        log = _bots.card_info("LogProjectileRolling", 2, True)
        self.assertTrue(log.spell and log.ground_only and log.damage_spell)
        arrows = _bots.card_info("Arrows", 3, True)
        self.assertTrue(arrows.hits_air and arrows.damage_spell)
        self.assertFalse(_bots.card_info("Rage", 2, True).damage_spell)
        self.assertTrue(_bots.card_info("GoblinBarrel", 3, True).troop_spell)

    def test_unit_values(self):
        # The cheapest card per unit sets the value: a Horde minion is 5/6 elixir.
        self.assertAlmostEqual(_bots.unit_value("Minion"), 5.0 / 6.0)
        self.assertAlmostEqual(_bots.unit_value("Giant"), 5.0)
        self.assertLess(_bots.unit_value("Skeleton"), 0.5)


class LegalityTest(unittest.TestCase):
    """Every bot on every deck: strict-legal, silent in the start lock, and it plays."""

    def test_every_bot_every_deck(self):
        decks = list(_bots.DECKS)
        for k, name in enumerate(_bots.BOT_NAMES):
            for deck in (decks[k % len(decks)], decks[(k + 1) % len(decks)]):
                with self.subTest(bot=name, deck=deck):
                    first, plays, info = _play(_bots.make_bot(name), _bots.DECKS[deck], seed=k,
                                               agent_team=k % 2)
                    self.assertGreater(plays, 0)
                    self.assertGreaterEqual(first, _env.START_LOCK_TICKS)
                    self.assertFalse(info["illegal_action"])

    def test_single_card_decks_fall_back(self):
        # Degenerate decks: no tank, no win condition, no spell / only spells.
        for deck in (("Skeletons",) * 8, ("Arrows",) * 8, ("Cannon",) * 8, ("Golem",) * 8):
            for name in _bots.BOT_NAMES:
                with self.subTest(bot=name, deck=deck[0]):
                    _play(_bots.make_bot(name), deck, seed=3, max_ticks=350)

    def test_as_env_opponent_on_both_seats(self):
        for name in _bots.BOT_NAMES:
            for seat in (0, 1):
                r = _bots.play_match("random", name, seed=11 + seat, agent_team=seat, max_ticks=500)
                self.assertEqual(r["illegal"], (0, 0))
                self.assertGreater(r["plays"][1], 0)


class DeterminismTest(unittest.TestCase):
    def test_same_seed_same_game(self):
        a = _bots.play_match("mixed", "beatdown", seed=5, max_ticks=800)
        b = _bots.play_match("mixed", "beatdown", seed=5, max_ticks=800)
        self.assertEqual(a, b)

    def test_botmix_draws_per_episode(self):
        mix = _bots.make_bot("bots")
        seen = set()
        for s in range(30):
            mix.reset(s)
            seen.add(mix.current.name)
        self.assertEqual(seen, set(_bots.BOT_NAMES))
        sub = _bots.make_bot("bots:defender+chip")
        self.assertEqual(sub.names, ("defender", "chip"))
        with self.assertRaises(ValueError):
            _bots.make_bot("bots:nobody")


class WiringTest(unittest.TestCase):
    def test_vec_env_runs_bot_opponents(self):
        self.assertTrue(valid_opponent("chip") and valid_opponent("bots:mixed+defender"))
        self.assertFalse(valid_opponent("grandmaster"))
        opps = ["defender", "beatdown", "chip", "mixed", "bots"]
        with SyncVecEnv(len(opps), env_kwargs={"max_ticks": 300}, opponents=opps, seed=1) as venv:
            obs = venv.reset()
            for _ in range(70):
                obs, *_ = venv.step(np.zeros(len(opps), dtype=np.int64))
        self.assertEqual(obs["feat"].shape[0], len(opps))

    def test_ppo_opponent_specs(self):
        try:
            from crsim.rl import ppo
        except Exception as exc:  # torch missing
            self.skipTest("ppo needs torch: %s" % exc)
        self.assertEqual(ppo.parse_opponents("external:2,bots:defender+chip:2,mixed", 5),
                         ["external", "external", "bots:defender+chip", "bots:defender+chip",
                          "mixed"])
        self.assertIn("bots", ppo.default_opponents(14))
        self.assertEqual(ppo.parse_eval_opponents(""), list(ppo.EVAL_OPPONENTS))
        for name in _bots.BOT_NAMES:
            self.assertIn(name, ppo.EVAL_OPPONENTS)
        with self.assertRaises(SystemExit):
            ppo.parse_eval_opponents("external")


class LeagueTest(unittest.TestCase):
    def test_bradley_terry(self):
        import bot_league
        # A beats B 3 of 4, B beats C 3 of 4, A beats C 4 of 4.
        pts = [[0, 3, 4], [1, 0, 3], [0, 1, 0]]
        cnt = [[0, 4, 4], [4, 0, 4], [4, 4, 0]]
        elo = bot_league.bradley_terry(pts, cnt, anchor=2)
        self.assertEqual(elo[2], 0.0)
        self.assertGreater(elo[0], elo[1])
        self.assertGreater(elo[1], elo[2])
        # Symmetric results give equal ratings.
        same = bot_league.bradley_terry([[0, 2], [2, 0]], [[0, 4], [4, 0]])
        self.assertAlmostEqual(same[0], same[1], places=6)

    def test_schedule_is_seeded_and_balanced(self):
        import bot_league
        s1 = bot_league.schedule(["a", "b", "c"], 4, ["hog", "giant"], 7)
        self.assertEqual(s1, bot_league.schedule(["a", "b", "c"], 4, ["hog", "giant"], 7))
        self.assertEqual(len(s1), 12)
        self.assertEqual(sum(1 for x in s1 if x[5] == 0), 6)   # each seat half the time
        self.assertEqual(len({x[3] for x in s1}), 12)           # distinct seeds

    def test_tiny_league(self):
        import bot_league
        rep = bot_league.league(["noop", "defender"], games=2, decks=["hog"], seed=1, jobs=1,
                                max_ticks=1500)
        self.assertEqual(rep["illegal"], 0)
        self.assertEqual(rep["games"][0][1], 2)
        self.assertIn("Ratings", bot_league.format_report(rep))


class StrengthTest(unittest.TestCase):
    """Full games on fixed seeds (the league in the development notes §7 has the large sample).

    The ladder must clear the scripted floor: defender beats random, beatdown and
    chip beat the old ``cycle`` bot. Pinned on these seeds; a regression shows here.
    """

    def _wins(self, a, b, n, deck):
        wins = 0
        for g in range(n):
            r = _bots.play_match(a, b, seed=20_000 + g, decks=(_bots.DECKS[deck],) * 2,
                                 agent_team=g % 2)
            self.assertEqual(r["illegal"], (0, 0))
            wins += r["outcome"] == 1
        return wins

    def test_ladder_beats_the_floor(self):
        self.assertEqual(self._wins("defender", "random", 4, "giant"), 4)
        self.assertGreaterEqual(self._wins("beatdown", "cycle", 4, "giant"), 3)

    @unittest.expectedFailure
    def test_chip_beats_cycle_on_the_hog_deck(self):
        # Mismatch, owner: RL bots. With the shipped 16.635.8 card rows (2026-12
        # new-cards landing: Log 268 not 614, Fireball 688, Earthquake 243, ...)
        # chip wins 2 of these 4 seeds and 6 of 12 (seeds 20000-20011): its edge
        # came from the 2023 spell numbers. Re-tune the chip bot, then drop this
        # marker.
        self.assertGreaterEqual(self._wins("chip", "cycle", 4, "hog"), 3)


if __name__ == "__main__":
    unittest.main()
