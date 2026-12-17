"""The slow loop of the decision player (crsim.rl.decision_plan): plan, filter, next play.

Run from src/crsim/tests: ``python -m unittest test_decision_plan``.
"""

import io
import json
import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_plan as P  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

from test_search import _position  # noqa: E402

LEFT, RIGHT = B.LANE_X
ALL_PLANS = [P.Plan(n, 1, lane, "Cannon") for n in P.PLANS for lane in (0, 1)]


class _Recorder(D.PriorSelector):
    def __init__(self):
        self.sent = []

    def choose(self, state, instructions, criteria, options, rng):
        self.sent.append(json.dumps([state, instructions, criteria], sort_keys=True))
        return super().choose(state, instructions, criteria, options, rng)


class _Fails(D.RandomSelector):
    def choose(self, *a):
        raise D.DecisionError("down")


class _Says(D.RandomSelector):
    name = "http"

    def choose(self, state, instructions, criteria, options, rng):
        keys = list(criteria)
        return keys[0], {k: 0.7 if k == keys[0] else 0.3 / (len(keys) - 1) for k in keys}


def _view(elixir=6.0, enemy=(), own=()):
    return NS(elixir=elixir, tick=1000.0, enemy=list(enemy), own=list(own), playable=[],
              slots=[NS(cost=4.0, info=NS(wincon=True))])


def _unit(x, y, value=4.0, building=False):
    return {"row": "Knight", "x": x, "y": y, "value": value, "building": building, "frac": 1.0, "wincon": False}


def _tracker(*cards, elixir=5.0):
    t = H.OpponentTracker(0)
    t.elixir = elixir
    t.history = [(10 * i, c, LEFT, 25000.0) for i, c in enumerate(cards)]
    return t


OPTS = [D.Option(0), D.Option(1, "HogRider", 4, LEFT, 14500, "attack"),
        D.Option(2, "HogRider", 4, RIGHT, 14500, "attack"), D.Option(3, "Knight", 3, LEFT, 9500, "cycle"),
        D.Option(4, "Cannon", 3, 9000, 10500, "cycle"), D.Option(5, "Fireball", 4, 9000, 20000, "spell"),
        D.Option(6, "Musketeer", 4, RIGHT, 1500, "cycle")]


def _acts(options):
    return {o.action for o in options}


class FilterTest(unittest.TestCase):
    def test_wait_is_never_removed_and_nothing_is_added(self):
        for plan in ALL_PLANS:
            for elixir in (1.0, 6.0, 10.0):
                for enemy in ((), (_unit(LEFT, 12000),)):
                    kept = _acts(P.constrain(plan, OPTS, _view(elixir, enemy), _tracker()))
                    self.assertIn(0, kept)
                    self.assertLessEqual(kept, _acts(OPTS))

    def test_every_answer_to_a_threat_stays(self):
        for plan in ALL_PLANS:
            for y in (8000, 19000):                        # on our half, and about to cross
                kept = _acts(P.constrain(plan, OPTS, _view(6.0, [_unit(LEFT, y)]), _tracker()))
                self.assertLessEqual({3, 4, 5}, kept, plan.name)
        t = _tracker("GoblinBarrel")                       # in the air: only the play log shows it
        t.history = [(980, "GoblinBarrel", RIGHT, 6500.0)]
        log = D.Option(7, "Log", 2, RIGHT, 5000, "spell")
        for plan in ALL_PLANS:
            self.assertIn(7, _acts(P.constrain(plan, [OPTS[0], OPTS[1], log], _view(), t)), plan.name)

    def test_nothing_goes_when_no_option_is_a_known_answer(self):
        for plan in ALL_PLANS:
            offered = [OPTS[0], OPTS[1], OPTS[6]]          # a Hog and a troop in the other lane
            self.assertEqual(P.constrain(plan, offered, _view(5.0, [_unit(LEFT, 9000)]), _tracker()), offered)

    def test_never_forces_a_leak(self):
        for plan in ALL_PLANS:
            for o in OPTS[1:]:
                self.assertEqual(len(P.constrain(plan, [OPTS[0], o], _view(9.5), _tracker())), 2)

    def test_plans_do_what_they_say(self):
        def kept(name, lane=0, elixir=6.0, **kw):
            return _acts(P.constrain(P.Plan(name, 1, lane, "Cannon"), OPTS, _view(elixir, **kw), _tracker()))
        self.assertFalse({1, 2} & kept("bait"))
        self.assertTrue({1, 2} <= kept("bait", elixir=9.5))
        self.assertEqual({1, 2} & kept("pressure", 1), {2})
        self.assertEqual(kept("punish", 0), {0, 1})        # saves for the Hog
        self.assertFalse({1, 2} & kept("protect"))
        self.assertFalse({1, 2} & kept("defend"))
        self.assertTrue({1, 2} <= kept("defend", own=[_unit(LEFT, 15000)]))
        self.assertNotIn(5, kept("spell_cycle"))           # not aimed at the tower


class NextPlayTest(unittest.TestCase):
    def test_hand_odds_follow_the_cycle(self):
        deck = ["Giant", "MiniPekka", "Musketeer", "Valkyrie", "Minions", "Arrows", "Fireball", "Skeletons"]
        self.assertEqual(P.hand_odds(_tracker(*deck)), {k: 1.0 for k in deck[:4]})
        odds = P.hand_odds(_tracker(*deck[:5]))
        self.assertEqual(odds["Giant"], 1.0)
        self.assertFalse(set(deck[1:5]) & set(odds))
        for n in (0, 1, 5):
            odds = P.hand_odds(_tracker(*deck[:n]))
            self.assertLessEqual(max(odds.values()), 1.0)
            self.assertLessEqual(sum(odds.values()), 4.0 + 1e-6)

    def test_ask_aligns_probabilities_with_options(self):
        plans = [P.Plan("defend", 1), P.Plan("pressure", 3), P.Plan("protect", 0)]
        rng = D._seeded_rng(0)
        for _ in range(5):
            i, p, _ = P.ask(D.PriorSelector(), {}, "", plans, rng)
            self.assertEqual((i, list(p)), (1, [0.25, 0.75, 0.0]))
            i, p, _ = P.ask(_Says(), {}, "", plans, rng)
            self.assertAlmostEqual(p[i], 0.7)
            self.assertAlmostEqual(P.ask(D.RandomSelector(), {}, "", plans, rng)[1][0], 1 / 3)

    def test_hand_weight(self):
        probs = {"Cannon": 0.6, "Knight": 0.4}
        self.assertGreater(P.hand_weight(["Cannon", "Giant"], probs), P.hand_weight(["Knight", "Giant"], probs))
        self.assertGreater(P.hand_weight(["Giant"], probs), 0)
        self.assertEqual(P.hand_weight(["Giant"], None), 1.0)


class LoopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env, _, cls.obs = _position()

    def _player(self, selector=None, planner=None, guesser=None, **cfg):
        cfg.setdefault("horizon", 0)
        p = D.DecisionPlayer(selector or D.PriorSelector(), D.DecisionConfig(**cfg))
        if planner:
            p.slow.planner = planner
        if guesser:
            p.slow.guesser = guesser
        p.reset(0)
        self.ctx = self.env._contexts[0]
        p.expert._track(self.ctx)
        return p

    def _decide(self, p, times=2):
        out = []
        for _ in range(times):
            p.step += p.cfg.ask_every
            out.append(p.decide(self.obs, self.ctx))
        return out

    def test_defaults_have_no_slow_loop(self):
        sel = _Recorder()
        p = self._player(sel)
        self._decide(p)
        self.assertIsNone(p.slow)
        for word in ("current_plan", "next_play_guess", "fits_plan"):
            self.assertNotIn(word, sel.sent[0])

    def test_advise_and_next_play_change_the_text_not_the_play(self):
        def run(selector, **cfg):
            return self._decide(self._player(selector, **cfg), 4)
        for make in (D.PriorSelector, D.RandomSelector):
            self.assertEqual(run(make()), run(make(), plan="advise", next_play="prior"))
        sel = _Recorder()
        run(sel, plan="advise", next_play="prior")
        for word in ("current_plan", "next_play_guess", "fits_plan"):
            self.assertNotIn(word, sel.sent[0])            # the answers land after their delay
            self.assertIn(word, sel.sent[1])

    def test_nothing_hidden_is_read(self):
        def sent():
            sel = _Recorder()
            self._decide(self._player(sel, sel, sel, plan="constrain", next_play="prior"))
            return sel.sent
        side = self.env.bridge.battle.sides[1]
        base, elixir, slots = sent(), side.elixir, list(side.hand.slots)
        self.assertGreaterEqual(len(base), 4)
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:] = slots[::-1]
            self.assertEqual(base, sent())
        finally:
            side.elixir = elixir
            side.hand.slots[:] = slots

    def test_asked_again_on_time_and_on_events(self):
        p = self._player(plan="advise")
        view = B.View(self.obs, self.obs["action_mask"], self.ctx)
        start = view.tick

        def asked(seconds):
            view.tick = start + seconds * B.TICKS_PER_S
            p.step += 4
            p.slow.update(p, view)
            return p.slow.asked
        self.assertEqual([asked(0), asked(5), asked(14), asked(15), asked(16)], [1, 1, 1, 2, 2])
        p.expert.tracker.history.append((int(view.tick), "Cannon", LEFT, 22000.0))
        self.assertEqual([asked(17), asked(18)], [2, 3])   # an event, after the least gap
        view.own_towers[0] = (False, 0.0)
        self.assertEqual(asked(22), 4)

    def test_a_guess_is_dropped_once_they_play(self):
        p = self._player(next_play="prior")
        self._decide(p)
        self.assertAlmostEqual(sum(p.slow.card_probs().values()), 1.0)
        p.expert.tracker.history.append((10 ** 6, "Knight", LEFT, 22000.0))
        p.slow._land(p.step, len(p.expert.tracker.history))
        self.assertIsNone(p.slow.card_probs())

    def test_failures_are_counted_and_play_goes_on(self):
        p = self._player(planner=_Fails(), guesser=_Fails(), plan="constrain", next_play="prior")
        plain = self._decide(self._player())
        self.assertEqual(self._decide(p), plain)
        self.assertEqual((p.errors, p.last_error), (3, "down"))     # the plan once, the guess twice

    def test_log_is_json_lines(self):
        p = self._player(plan="constrain", next_play="prior")
        p.log = io.StringIO()
        self._decide(p)
        rows = [json.loads(x) for x in p.log.getvalue().splitlines()]
        self.assertEqual({r.get("question") for r in rows}, {"plan", "next_play", None})

    def test_plays_through_the_environment(self):
        for spec in ("prior:horizon=0,plan=constrain,next_play=prior",
                     "random:horizon=0,source=broad,plan=constrain,planner=random,next_play=random"):
            env, _, obs = _position(steps=40)
            p, ctx = D.make_player(spec), env._contexts[0]
            p.reset(1)
            for _ in range(240):                           # 60 s
                obs, _, term, trunc, _ = env.step(p.act(obs, obs["action_mask"], ctx))
                if term or trunc:
                    break
            self.assertGreater(p.slow.asked, 10)
            self.assertGreater(len(p.slow.history), 2)
            self.assertEqual(p.errors, 0)

    def test_specs(self):
        for bad in ("random:plan=both", "random:plan=advise,planner=lookahead", "random:next_play=nope"):
            with self.assertRaises(ValueError):
                D.make_player(bad)


if __name__ == "__main__":
    unittest.main()
