"""The decision-model player (crsim.rl.decision): options, hidden info, requests, failures.

Run from src/crsim/tests: ``python -m unittest test_decision``.
"""

import io
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

import numpy as np  # noqa: E402

from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_prompts as P  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

from test_search import _position  # noqa: E402


class _Recorder(D.RandomSelector):
    """Answers a fixed position in the list and keeps what it was shown."""

    def __init__(self, pick=0):
        self.pick, self.seen = pick, []

    def choose(self, state, instructions, criteria, options, rng):
        self.seen.append((state, instructions, criteria, options))
        return list(criteria)[self.pick % len(criteria)], None


def _player(selector, env, obs, **cfg):
    p = D.DecisionPlayer(selector, D.DecisionConfig(**cfg))
    p.reset(0)
    ctx = env._contexts[0]
    p.expert._track(ctx)
    return p, ctx


class DecisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env, cls.ex, cls.obs = _position()

    def _options(self, **cfg):
        ctx = self.env._contexts[0]
        ex = H.Hog28Expert()
        ex.reset(0)
        ex._track(ctx)
        view = B.View(self.obs, self.obs["action_mask"], ctx)
        return D.build_options(ex, self.obs, ctx, view, D.DecisionConfig(**cfg))

    def test_options_are_legal_distinct_and_include_wait(self):
        for source in ("candidates", "broad"):
            opts = self._options(source=source)
            acts = [o.action for o in opts]
            self.assertEqual(acts[0], 0)
            self.assertGreater(len(acts), 2, source)
            self.assertEqual(len(acts), len(set(acts)))
            self.assertTrue(all(self.obs["action_mask"][a] for a in acts))
        self.assertLessEqual(len(self._options(source="broad", max_options=6)), 6)

    def test_lookahead_leaves_the_battle_alone_and_is_repeatable(self):
        battle = self.env.bridge.battle
        before = (battle.tick, len(battle.plays), battle.sides[0].elixir, battle.sides[1].elixir)
        got = []
        for _ in range(2):
            sel = _Recorder()
            p, ctx = _player(sel, self.env, self.obs, horizon=20)
            p.decide(self.obs, ctx)
            got.append(sel.seen[0][2])
        self.assertEqual(got[0], got[1])
        self.assertTrue(all("simulated" in json.loads(c) for c in got[0].values()))
        self.assertEqual(before, (battle.tick, len(battle.plays), battle.sides[0].elixir,
                                  battle.sides[1].elixir))

    def test_no_hidden_information(self):
        """The true opponent elixir and hand order change nothing the model is sent."""
        def sent():
            out = []
            for prompt in P.PROMPTS:
                sel = _Recorder()
                p, ctx = _player(sel, self.env, self.obs, horizon=20, prompt=prompt)
                p.decide(self.obs, ctx)
                out.append(json.dumps(sel.seen[0][:3], sort_keys=True))
            return out
        side = self.env.bridge.battle.sides[1]
        base, elixir, slots = sent(), side.elixir, list(side.hand.slots)
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:] = slots[::-1]
            self.assertEqual(base, sent())
        finally:
            side.elixir = elixir
            side.hand.slots[:] = slots

    def test_request_is_plain_json_and_does_not_leak_the_rules_order(self):
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, horizon=0)
        p.decide(self.obs, ctx)
        state, _, criteria, options = sel.seen[0]
        json.dumps([state, criteria])                       # no numpy types
        self.assertNotIn("prior", json.dumps([state, criteria]))
        self.assertNotIn("simulated", json.dumps(criteria))
        self.assertEqual(set(criteria), set(options))
        orders = set()
        for seed in range(6):
            p.rng = np.random.default_rng(seed)
            p.decide(self.obs, ctx)
            orders.add(tuple(sel.seen[-1][2].values()))
        self.assertGreater(len(orders), 1)

    def test_staged_offers_only_the_chosen_intent(self):
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, horizon=0, staged=True)
        p.decide(self.obs, ctx)
        groups = sel.seen[0][3]
        self.assertTrue(all(isinstance(g, list) for g in groups.values()))
        chosen = groups["option_1"]
        if len(chosen) > 1:
            self.assertEqual({o.action for o in sel.seen[1][3].values()}, {o.action for o in chosen})

    def test_margin_offers_only_near_best_options(self):
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, horizon=20)
        p.decide(self.obs, ctx)
        scores = [o.outcome["score"] for o in sel.seen[0][3].values()]
        sel2 = _Recorder()
        p, ctx = _player(sel2, self.env, self.obs, horizon=20, margin=0.0)
        p.decide(self.obs, ctx)
        kept = [o.outcome["score"] for o in sel2.seen[0][3].values()] if sel2.seen else [max(scores)]
        self.assertEqual(set(kept), {max(scores)})
        with self.assertRaises(ValueError):
            D.make_player("random:margin=0.1,horizon=0")

    def test_weight_blends_the_simulation_with_the_model(self):
        class Fixed(_Recorder):
            def choose(self, state, instructions, criteria, options, rng):
                super().choose(state, instructions, criteria, options, rng)
                worst = min(options, key=lambda a: options[a].outcome["score"])
                return worst, {a: 0.9 if a == worst else 0.1 / (len(options) - 1) for a in options}
        for weight in (1e-9, 1e3):
            sel = Fixed()
            p, ctx = _player(sel, self.env, self.obs, horizon=60, weight=weight)
            pick = p.decide(self.obs, ctx)
            scores = {o.action: o.outcome["score"] for o in sel.seen[0][3].values()}
            self.assertEqual(scores[pick], (max if weight < 1 else min)(scores.values()))
        with self.assertRaises(ValueError):
            D.make_player("random:weight=0.1,horizon=0")

    def test_a_tie_goes_to_a_play(self):
        score = D.ActiveLookaheadSelector().score
        class O:
            def __init__(self, action, prior, value):
                self.action, self.prior, self.outcome = action, prior, {"score": value}
        self.assertGreater(score(O(5, 0.1, 0.2)), score(O(0, 0.9, 0.2)))
        self.assertGreater(score(O(0, 0.1, 0.3)), score(O(5, 0.9, 0.2)))

    def test_play_lands_after_the_delay(self):
        sel = _Recorder()
        p, ctx = _player(sel, self.env, self.obs, horizon=0, delay_steps=2, ask_every=1)
        mask = self.obs["action_mask"]
        play = next(int(o.action) for o in self._options()[1:])
        p.decide = lambda obs, c: play
        self.assertEqual([p.act(self.obs, mask, ctx) for _ in range(3)], [0, 0, play])

    def test_lookahead_selector_takes_the_best_outcome(self):
        a, b = D.Option(1, "Knight"), D.Option(2, "Cannon")
        a.outcome, b.outcome = {"score": -0.2}, {"score": 0.4}
        pick, _ = D.LookaheadSelector().choose({}, "", {"x": "", "y": ""}, {"x": a, "y": b}, None)
        self.assertEqual(pick, "y")

    def test_forget_deck_hides_it_from_the_guesser(self):
        from crsim.rl import search as S
        from crsim.rl.experts import counters
        deck = [H.card_key(c) for c in counters.COUNTER_DECKS["cb_bait"][0]] \
            if "cb_bait" in counters.COUNTER_DECKS else \
            [H.card_key(c) for c in next(iter(counters.COUNTER_DECKS.values()))[0]]
        try:
            S._DECKS = None
            self.assertEqual(S.infer_decks(deck)[0][2], frozenset(deck))
            S.forget_deck(deck)
            self.assertTrue(all(len(k & set(deck)) < 6 for _, _, k in S.infer_decks(deck)))
        finally:
            S._DECKS = None

    def test_specs(self):
        p = D.make_player("random:source=broad,staged=1,horizon=0")
        self.assertEqual((p.cfg.source, p.cfg.staged, p.cfg.horizon), ("broad", True, 0))
        for bad in ("nope", "random:typo=1", "random:source=all", "lookahead:horizon=0"):
            with self.assertRaises(ValueError):
                D.make_player(bad)


def _request():
    """A default request with hurt, flying and unknown things in it, built by hand."""
    def unit(name, x, y, **kw):
        return {"unit": name, "at": [x, y], "lane": "left" if x < 9 else "right", "side": "ours" if y < 16 else "theirs",
                "health": 1.0, "flies": False, "building": False, **kw}
    state = {
        "briefing": D.BRIEFING, "time_s": 41, "phase": "single elixir",
        "mine": {"elixir": 3.5, "hand": [{"card": "Log", "cost": 2, "affordable": True},
                                         {"card": "Fireball", "cost": 4, "affordable": False}],
                 "towers": {"left": 0, "right": 0.61, "king": 1.0}, "units": [unit("Cannon", 8.5, 10.5, building=True)]},
        "enemy": {"towers": {"left": 1.0, "right": 1.0, "king": 1.0},
                  "units": [unit("Minions", 4.1, 12.3, flies=True), unit("Minions", 5.2, 12.4, flies=True, health=0.37)],
                  "elixir_estimate": 6.2, "cards_seen": ["Minions", "Giant"], "hog_counters_maybe_in_hand": ["Tesla"],
                  "last_plays": ["Minions"], "new_enemy_fact": 77},
        "game_plan": "bait the Tesla"}
    a, b = D.Option(5, "Log", 2, 4500, 11500), D.Option(0)
    a.outcome = {"our_tower_damage": 31, "enemy_tower_damage": 0, "balance": -0.04, "worst_balance": -0.2, "new_fact": 9}
    b.outcome = {"our_tower_damage": 81, "enemy_tower_damage": 0, "balance": -0.11, "worst_balance": -0.2, "new_fact": 9}
    return {"state": state, "questions": {D.QUESTION: {
        "type": "choice", "instructions": D.INSTRUCTIONS + D.LOOKAHEAD_INSTRUCTIONS % 3.0 + " Extra words.",
        "criteria": {"option_1": a.describe(), "option_2": b.describe(), "option_3": "Plain text."}}}}


class PromptTest(unittest.TestCase):
    def test_default_request_is_unchanged(self):
        self.assertEqual(D.DecisionConfig().prompt, "full")
        body = _request()
        q = body["questions"][D.QUESTION]
        got = P.render("full", body["state"], q["instructions"], q["criteria"])
        self.assertTrue(all(g is w for g, w in zip(got, (body["state"], q["instructions"], q["criteria"]))))
        self.assertEqual(list(body["state"]["briefing"]), ["game", "arena", "elixir", "our_deck", "plan"])
        self.assertEqual(q["criteria"]["option_1"], '{"play":"Log","cost":2,"at":[4.5,11.5],"where":"near in front of '
                         'our left tower","simulated":{"our_tower_damage":31,"enemy_tower_damage":0,"balance":-0.04,'
                         '"worst_balance":-0.2,"new_fact":9}}')

    def test_variants_keep_every_option_and_fact(self):
        body = _request()
        before = json.dumps(body)
        starts = set()
        for name in P.VARIANTS:
            new = json.loads(json.dumps(P.rewrite(body, name), allow_nan=False))
            q = new["questions"][D.QUESTION]
            opts, state = q["criteria"], json.dumps(new["state"])
            self.assertEqual(list(opts), ["option_1", "option_2", "option_3"])
            self.assertTrue("Log" in opts["option_1"] and "4.5,11.5" in opts["option_1"], name)
            self.assertIn("nothing", opts["option_2"])
            self.assertIn("81", opts["option_2"])
            self.assertEqual(opts["option_3"], "Plain text.")
            self.assertIn("9" if name != "versus" else "+7", opts["option_1"])
            self.assertEqual(q["instructions"], P.QUESTION + " Extra words.")       # the long text moved to the front
            self.assertEqual(list(new["state"])[0], "game")
            self.assertIn("3.0 s ahead", new["state"]["game"])
            self.assertIn("bait the Tesla", state)
            facts = ("41 s", "single elixir", "3.5 elixir", "Log 2", "Fireball 4 (not yet)", "left destroyed",
                     "right 61%", "Cannon (building) left, our side 8.5,10.5", "2 Minions (flying) left, our side",
                     "4.1,12.3", "5.2,12.4 37%", "6.2 elixir", "Minions, Giant", "in hand: Tesla", "77")
            for fact in facts:
                self.assertEqual(fact in state, name != "minimal", (name, fact))
            # Nothing that changes may come before the constant text.
            other = P.rewrite({**body, "state": {**body["state"], "time_s": 99}}, name)
            self.assertEqual(other["state"]["game"], new["state"]["game"])
            starts.add(new["state"]["game"])
        self.assertEqual(json.dumps(body), before)
        self.assertEqual(len(starts), 4)        # compact = words = near; facts, minimal and versus have their own
        near = P.rewrite(body, "near")
        self.assertIn("Minions, 0.9 tiles", near["questions"][D.QUESTION]["criteria"]["option_1"])
        self.assertIn("from our king tower", near["state"]["enemy"])                # the left one has fallen

    def test_card_facts_come_from_the_engine(self):
        from crsim.rl.experts import calc
        self.assertIn("%d damage, %d to a tower" % (calc.engine_spell_hit("Fireball"),
                                                    calc.engine_spell_hit("Fireball", tower=True)), P.card_facts("Fireball"))
        for card, words in (("HogRider", ("buildings only", "high health")), ("Musketeer", ("ground and air", "medium health")),
                            ("Minions", ("flying", "3 units", "very low health")), ("Cannon", ("ground only", "building")),
                            ("Giant", ("buildings only", "very high health")), ("Log", ("spell", "ground only"))):
            for word in words:
                self.assertIn(word, P.card_facts(card))
        self.assertIsNone(P.card_facts("no such card"))
        cards = P.rewrite(_request(), "facts")["state"]["cards"]
        self.assertEqual([c.split(":")[0] for c in cards.split("; ")], ["Log", "Fireball", "Cannon", "Minions"])

    def test_staged_question_and_bad_name(self):
        env, _, obs = _position()
        sel = _Recorder()
        p, ctx = _player(sel, env, obs, horizon=0, staged=True, prompt="words")
        p.decide(obs, ctx)
        self.assertIn("the exact play is next", sel.seen[0][1])
        self.assertTrue(set(sel.seen[0][2].values()) <= set(D.INTENTS.values()))
        self.assertEqual(D.make_player("http:prompt=near").cfg.prompt, "near")
        with self.assertRaises(ValueError):
            D.make_player("random:prompt=nope")


class HTTPTest(unittest.TestCase):
    """Against a local stub that speaks /v1/systemone."""

    def setUp(self):
        test = self
        self.got, self.reply = [], None

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.got.append((dict(self.headers), body))
                code, data = test.reply(body)
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        url = "http://127.0.0.1:%d/v1/systemone" % self.server.server_port
        self.sel = D.HTTPSelector(url, "m", "k", timeout=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_round_trip(self):
        self.reply = lambda body: (200, {"answers": {D.QUESTION: {
            "type": "choice", "choice": "b", "confidence": 1.0, "probabilities": {"a": 0.1, "b": 0.9}}}})
        pick, probs = self.sel.choose({"s": 1}, "i", {"a": "A", "b": "B"}, {}, None)
        self.assertEqual((pick, probs["b"]), ("b", 0.9))
        headers, body = self.got[0]
        self.assertEqual(headers["Authorization"], "Bearer k")
        self.assertEqual(body["questions"][D.QUESTION]["criteria"], {"a": "A", "b": "B"})

    def test_failures_wait_and_are_counted(self):
        env, _, obs = _position()
        for reply in ((500, {}), (200, {}), (200, {"answers": {D.QUESTION: {"choice": "zzz"}}})):
            self.reply = lambda body, r=reply: r
            p, ctx = _player(self.sel, env, obs, horizon=0, ask_every=1)
            p.log = io.StringIO()
            self.assertEqual(p.act(obs, obs["action_mask"], ctx), 0)
            self.assertEqual((p.errors, p.asked), (1, 1))
            self.assertIsNone(p.pending)


if __name__ == "__main__":
    unittest.main()
