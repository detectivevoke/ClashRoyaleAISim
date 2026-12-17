"""The simulated opponent ``opponent=habits`` (crsim.rl.opponent), and the diagnosis oracle.

Run from src/crsim/tests: ``python -m unittest test_opponent_model``.
"""

import copy
import json
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import opponent as O  # noqa: E402
from crsim.rl import pro_prior as P  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

from test_decision import _Recorder  # noqa: E402

PLAIN = dict(opponent="habits", horizon=60, guesses=2)
DEEP = dict(opponent="habits", horizon=40, follow="rules", deep=80, top=2, score="strategic")

CASES = [dict(cfg, opponent=who) for cfg in (PLAIN, DEEP) for who in ("habits", "pro")]


def _game(steps=260, team=0, bot="cb_minipekka"):
    """A game under way, and what each tracker saw of it."""
    opp = B.make_bot(bot)
    decks = (H.HOG_DECK, opp.deck) if team == 0 else (opp.deck, H.HOG_DECK)
    env = _env.CrsimEnv(decks=decks, opponent=opp, agent_team=team, strict=True)
    obs, _ = env.reset(seed=3)
    ex = H.Hog28Expert()
    ex.reset(0)
    ex.tracker = O.WatchingTracker(team)
    plain = H.OpponentTracker(team)
    for i in range(steps + 200):
        plain.update(env.bridge.battle)
        a = ex.act(obs, obs["action_mask"], env._contexts[team])
        if i > steps and obs["scalars"][0] * 10 >= 5 and obs["action_mask"][1:].any():
            break
        obs = env.step(a)[0]
    return env, ex, obs, plain


class HabitsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env, cls.ex, cls.obs, cls.plain = _game()

    def _sent(self, cfg):
        """What the selector is shown for this board, and the outcomes."""
        sel = _Recorder()
        p = D.DecisionPlayer(sel, D.DecisionConfig(**cfg))
        p.reset(0)
        p.expert.tracker = copy.deepcopy(self.ex.tracker)
        p.expert.tracker.battle_id = id(self.env.bridge.battle)
        p.decide(self.obs, self.env._contexts[0])
        return json.dumps([sel.seen[0][:3], {o.action: o.outcome for o in sel.seen[0][3].values()}],
                          sort_keys=True)

    def _model(self, seed=0, tracker=None):
        fork = self.env.bridge.fork()
        return fork, S.determinise(fork, 0, tracker or self.ex.tracker, D._seeded_rng(seed),
                                   S.SearchConfig(opponent="habits"))

    def test_no_hidden_information(self):
        """Another true elixir, hand, queue and bot change nothing: not the notes, not a decision."""
        side = self.env.bridge.battle.sides[1]
        elixir, slots, queue, bot = side.elixir, list(side.hand.slots), list(side.hand.queue), self.env.opponent
        base = [self._sent(cfg) for cfg in CASES]
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:], side.hand.queue[:] = queue[:4], slots + queue[4:]
            self.assertNotEqual(slots, side.hand.slots)
            self.env.opponent = None
            self.assertEqual(base, [self._sent(cfg) for cfg in CASES])
            notes = copy.deepcopy(vars(self.ex.tracker))
            fresh = []
            for hidden in (elixir, side.elixir):
                side.elixir = hidden
                t = O.WatchingTracker(0)
                t.update(self.env.bridge.battle)
                fresh.append({k: v for k, v in vars(t).items() if k != "before"})
            self.assertEqual(*fresh)
            self.assertEqual(notes["spent"], self.ex.tracker.spent)
        finally:
            side.elixir, self.env.opponent = elixir, bot
            side.hand.slots[:], side.hand.queue[:] = slots, queue

    def test_it_is_one_opponent_within_a_sample(self):
        """Same sample, same plays; the live tracker and battle are untouched."""
        before = (len(self.env.bridge.battle.plays), repr(sorted(self.ex.tracker.quiet.items())))
        runs = []
        for _ in range(2):
            fork, model = self._model(5)
            n = len(fork.battle.plays)
            S._advance(fork, copy.deepcopy(model), 200)
            runs.append(fork.battle.plays[n:])
        self.assertEqual(*runs)
        self.assertEqual(before, (len(self.env.bridge.battle.plays), repr(sorted(self.ex.tracker.quiet.items()))))

    def test_deck_is_whole_and_starts_from_what_was_seen(self):
        seen = self.ex.tracker.seen()
        recent = [k for _, k, _, _ in self.ex.tracker.history[-4:]]
        for seed in range(20):
            m = self._model(seed)[1]
            self.assertEqual((len(m.hand), len(m.queue)), (4, 4))
            self.assertEqual(len(set(m.hand + m.queue)), 8)
            self.assertLessEqual(set(seen), set(m.hand + m.queue))
            self.assertEqual(m.queue[-len(recent):], recent)
        # Nothing known at all still gives a full opponent.
        m = self._model(0, H.OpponentTracker(0))[1]
        self.assertEqual(len(set(m.hand + m.queue)), 8)

    def test_it_plays_and_pays(self):
        played = 0
        for seed in range(8):
            fork, m = self._model(seed)
            n = len(fork.battle.plays)
            start = m.elixir
            S._advance(fork, m, 240)
            theirs = [p for p in fork.battle.plays[n:] if p[1] == 1]
            played += len(theirs)
            self.assertGreaterEqual(m.elixir, -1e-6)
            regen = 240 / B.TICKS_PER_S / 2.8 * 3
            self.assertLessEqual(sum(S._cost(p[2]) for p in theirs), start + regen + 1e-6)
        self.assertGreater(played, 3)

    def test_every_known_card_can_be_played(self):
        S._meta_pool()
        for k in sorted({c for _, keys in S._known_decks() for c in keys} - {"Mirror"}):
            fork, m = self._model(0)
            at = (9000, 10000) if O.card(k).spell else (3500, 25500)
            self.assertTrue(m.play(fork.battle, k, *at), k)

    def test_the_tracker_is_the_plain_one_plus_notes(self):
        self.assertEqual({k: v for k, v in vars(self.plain).items()},
                         {k: getattr(self.ex.tracker, k) for k in vars(self.plain)})
        self.assertGreater(sum(self.ex.tracker.waited), 1.0)
        self.assertIs(type(copy.copy(self.ex.tracker)), H.OpponentTracker)

    def test_habits_shape_the_sample(self):
        """An opponent that always waits for 10 elixir is simulated as one that does."""
        t = copy.deepcopy(self.ex.tracker)
        t.waited, t.spent = [40.0] * 5, [0, 0, 0, 0, 40]
        patient = t.rates()
        t.waited, t.spent = [40.0] * 5, [20, 20, 5, 0, 0]
        eager = t.rates()
        self.assertGreater(eager[1], 10 * patient[1])
        self.assertGreater(patient[4], 5 * patient[3])


class ProTest(HabitsTest):
    """The same promises with priors from pro games."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        S._DECKS = None

    def _model(self, seed=0, tracker=None):
        fork = self.env.bridge.fork()
        return fork, S.determinise(fork, 0, tracker or self.ex.tracker, D._seeded_rng(seed),
                                   S.SearchConfig(opponent="pro"))

    def test_deck_prior(self):
        """Three cards of a common deck name the rest; a deck an evaluation hides stays hidden."""
        deck = ["HogRider", "Musketeer", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log", "IceGolemite"]
        seen = ["HogRider", "Musketeer", "Cannon"]
        odds = P.unseen(seen)
        self.assertGreater(odds["Fireball"], 0.5)
        try:
            S.forget_deck(deck)
            self.assertLess(P.unseen(seen).get("IceGolemite", 0.0), 0.5 * odds["IceGolemite"])
        finally:
            S._DECKS = None
        self.assertEqual(P.unseen(seen), odds)
        # Eight unrelated cards are taken as they are.
        mix = ["Golem", "HogRider", "XBow", "Princess", "Zap", "Log", "Giant", "Cannon"]
        self.assertEqual(P.sample_deck(mix, D._seeded_rng(0)), mix)

    def test_answers_follow_the_counts(self):
        self.assertGreater(P.answer_rate("HogRider", "Cannon"), 2 * P.answer_rate("HogRider", "Musketeer"))


class SettingTest(unittest.TestCase):
    def test_default_is_the_script(self):
        self.assertEqual(D.DecisionConfig().opponent, "script")
        self.assertEqual(S.SearchConfig().opponent, "script")
        env, ex, _, _ = _game(60)
        self.assertIs(type(S.determinise(env.bridge.fork(), 0, ex.tracker, D._seeded_rng(0),
                                         S.SearchConfig())), S.OpponentModel)

    def test_the_oracle_cannot_be_selected(self):
        """The cheating opponent of tools/oracle_diag.py is out of reach of every player spec."""
        self.assertEqual(set(S.OPPONENTS), {"script", "habits", "pro", "sharp", "snipe"})
        for who in ("real", "hand", "oracle"):
            for spec in ("lookahead:opponent=" + who, who + "/lookahead", who + "/lookahead:horizon=60"):
                with self.assertRaises(ValueError):
                    D.make_player(spec)
            with self.assertRaises(ValueError):
                env = _game(20)[0]
                S.determinise(env.bridge.fork(), 0, None, D._seeded_rng(0), S.SearchConfig(opponent=who))
        for name in ("decision_eval.py", "decision_bank.py", "live_viewer.py"):
            path = os.path.join(ROOT, "tools", name)
            with open(path, encoding="utf8") as f:
                self.assertNotIn("oracle_diag", f.read())

    def test_the_oracle_is_the_real_opponent(self):
        """While we wait, a fork under the oracle goes exactly as the game does."""
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import oracle_diag
        env = _game()[0]
        fork = env.bridge.fork()
        S._advance(fork, oracle_diag.RealOpponent(env, fork, 0), 200)
        for _ in range(40):
            env.step(0)

        def state(b):
            return (b.tick, [tuple(p[:5]) for p in b.plays], [s.elixir for s in b.sides],
                    [(u.card, u.entity.x, u.entity.y, u.hp and u.hp.hit_points) for u in b.units])
        self.assertEqual(state(fork.battle), state(env.bridge.battle))


if __name__ == "__main__":
    unittest.main()
