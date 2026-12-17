"""The /play page's AI (tools/live_viewer.AsyncAI) around a decision player: it thinks on a
copy, off the game's thread, and learns nothing a player cannot see.

Run from src/crsim/tests: ``python -m unittest test_play_decision``.
"""

import json
import os
import sys
import threading
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path[:0] = [os.path.join(ROOT, "src"), os.path.join(ROOT, "tools")]

import live_viewer as V  # noqa: E402
from crsim.rl import decision as D  # noqa: E402

from test_search import _position  # noqa: E402


class _Asker(D.RandomSelector):
    """Picks the first real play; optionally holds its answer, or fails."""

    def __init__(self, error=None):
        self.error, self.seen, self.hold = error, [], threading.Event()
        self.hold.set()

    def choose(self, state, instructions, criteria, options, rng):
        self.seen.append((state, instructions, criteria))
        self.hold.wait(30)
        if self.error:
            raise D.DecisionError(self.error)
        pick = next(k for k, o in options.items() if o.action)
        return pick, {k: float(k == pick) for k in options}


class PlayDecisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The AI is red (team 1), as on the page; the opponent plays the human.
        cls.env, _, _ = _position(team=1)

    def _ask(self, sel, wait=True):
        env, ctx = self.env, self.env._contexts[1]
        env._last_masks = {}
        obs = env._encode(env.bridge.snapshot(), 1)      # afresh: the hidden state may differ
        ai = V.AsyncAI(D.DecisionPlayer(sel, D.DecisionConfig(horizon=10)))
        ai.reset(0)
        ai.step = ai.decide_every
        self.assertEqual(ai.act(obs, obs["action_mask"], ctx), 0)
        thread = ai.thread
        if wait and thread is not None:                  # None: it has finished already
            thread.join(60)
        return ai, obs, ctx, thread

    def test_the_humans_hand_and_elixir_change_nothing(self):
        side = self.env.bridge.battle.sides[0]
        elixir, slots = side.elixir, list(side.hand.slots)

        def sent():
            sel = _Asker()
            ai, obs, ctx, _ = self._ask(sel)
            ai.act(obs, obs["action_mask"], ctx)
            rec = {k: v for k, v in ai.decisions[0].items() if not k.endswith("ms")}
            return json.dumps([sel.seen, rec], sort_keys=True)
        base = sent()
        self.assertIn("simulated", base)
        try:
            for new_elixir, new_slots in ((0, slots[::-1]), (100000, [slots[0]] * len(slots)),
                                          (50000, [i for i in range(8) if i not in slots][:4])):
                side.elixir, side.hand.slots[:] = new_elixir, new_slots
                self.assertEqual(base, sent())
        finally:
            side.elixir, side.hand.slots[:] = elixir, slots

    def test_the_game_runs_on_while_it_thinks_then_the_play_lands_at_once(self):
        sel = _Asker()
        sel.hold.clear()
        battle = self.env.bridge.battle
        before = (battle.tick, len(battle.plays), battle.sides[1].elixir)
        ai, obs, ctx, thread = self._ask(sel, wait=False)
        mask = obs["action_mask"]
        self.assertEqual([ai.act(obs, mask, ctx) for _ in range(30)], [0] * 30)
        self.assertTrue(thread.is_alive())
        sel.hold.set()
        thread.join(60)
        self.assertEqual(before, (battle.tick, len(battle.plays), battle.sides[1].elixir))
        action = ai.act(obs, mask, ctx)                  # the next step: no delay_steps on top
        self.assertTrue(action and mask[action])
        rec = ai.decisions[0]
        json.dumps(rec)
        self.assertEqual((rec["status"], sum(o["picked"] for o in rec["options"])), ("played", 1))
        self.assertEqual(ai.lag, 31)

    def test_a_play_that_became_illegal_is_not_made(self):
        ai, obs, ctx, _ = self._ask(_Asker())
        self.assertEqual(ai.act(obs, obs["action_mask"] * 0, ctx), 0)
        self.assertEqual(ai.decisions[0]["status"], "no longer legal")

    def test_a_failed_request_is_shown_and_waits(self):
        ai, obs, ctx, _ = self._ask(_Asker("HTTP 503: busy"))
        self.assertEqual(ai.act(obs, obs["action_mask"], ctx), 0)
        rec = ai.decisions[0]
        self.assertEqual((rec["status"], rec["error"]), ("failed", "HTTP 503: busy"))
        self.assertFalse(any(o["picked"] for o in rec["options"]))
        self.assertGreater(len(rec["options"]), 1)

    def test_both_cards_of_a_two_card_play_are_played(self):
        env, ctx = self.env, self.env._contexts[1]
        obs = env._encode(env.bridge.snapshot(), 1)
        legal = [int(a) for a in obs["action_mask"].nonzero()[0] if a]
        first, second = legal[0], legal[-1]

        class Pair(D.DecisionPlayer):
            def decide(self, obs, ctx):
                self.selector.options = {"a": None}
                self.then = second
                return first

        V_record, V.Witness.record = V.Witness.record, lambda self: []
        try:
            ai = V.AsyncAI(Pair(D.RandomSelector(), D.DecisionConfig(horizon=10)))
            ai.step = ai.decide_every
            self.assertEqual(ai.act(obs, obs["action_mask"], ctx), 0)
            thinking = ai.thread
            if thinking is not None:             # it may be done already
                thinking.join(30)
            ai.asked = ai.step + 100
            self.assertEqual([ai.act(obs, obs["action_mask"], ctx) for _ in range(3)], [first, second, 0])
        finally:
            V.Witness.record = V_record

    def test_a_tough_bot_thinks_off_the_game_thread(self):
        job = V.PlayJob("hard_bait:horizon=20+first=20+guesses=1", "Hog 2.8 Cycle", "Hog 2.8 Cycle", 3, False, 2)
        t = threading.Thread(target=job.run, daemon=True)
        t.start()
        t.join(20)
        job.stop = True
        t.join(20)
        os.remove(os.path.join(V.ROOT, "recordings", job.saved))
        self.assertIsNone(job.error)
        self.assertEqual(tuple(job.meta["decks"][1]), V.hard.BAIT)
        self.assertTrue([p for p in job.plays if p[1] == 1], "it never played")
        self.assertGreater(job.frames[-1]["t"], 400)           # 20 s at double speed, not held up
        self.assertTrue(job.meta["thinks"])
        self.assertTrue([c for c in job.casts if c[1] == 1 and c[2] in V.hard.BAIT])
        self._check_records(job)
        self.assertTrue(any("s" in f for f in job.frames), "no shot was ever in flight")

    def _check_records(self, job):
        """What the page reads from every kind of thinking AI."""
        self.assertTrue(job.decisions, "no thinking reached the page")
        for d in json.loads(json.dumps(job.decisions)):
            self.assertIn(d["status"], ("played", "waited", "no longer legal"))
            self.assertTrue(d["ahead_s"] and d["read"] and d["done"] >= d["tick"] and d["ms"] >= 0, d)
            self.assertEqual(sum(o["picked"] for o in d["options"]), 1, d)
            for o in d["options"]:
                self.assertEqual(bool(o["card"]), "xy" in o)
                if o["card"]:
                    self.assertIn(o["card"], job.meta["decks"][1])
        for d in [d for d in job.decisions if d["status"] == "played"]:
            pick = next(o for o in d["options"] if o["picked"])
            near = [c for c in job.casts if c[1] == 1 and c[2] == pick["card"] and 0 <= c[0] - d["done"] <= 2]
            self.assertTrue(near, "said it played %s at %d" % (pick["card"], d["done"]))
            near[0][1] = None                                  # accounted for
            for c in job.casts:                                # and the second card of a pair
                if pick.get("then") == c[2] and 0 <= c[0] - d["done"] <= 3:
                    c[1] = None
            self.assertLess(max(abs(near[0][3] - pick["xy"][0]), abs(near[0][4] - pick["xy"][1])), 1001)
        unexplained = [c for c in job.casts if c[1] == 1]
        self.assertFalse(unexplained, "played without showing its thinking")

    def test_the_live_player_shows_its_thinking(self):
        job = V.PlayJob("decision:live:workers=2", "Log Bait", "Hog 2.8 Cycle", 3, False, 1)
        t = threading.Thread(target=job.run, daemon=True)
        t.start()
        t.join(25)
        job.stop = True
        t.join(20)
        os.remove(os.path.join(V.ROOT, "recordings", job.saved))
        self.assertIsNone(job.error)
        self._check_records(job)

    def test_a_queued_card_can_be_taken_back_and_a_changed_hand_is_not_played(self):
        job = V.PlayJob("noop", "Hog 2.8 Cycle", "Hog 2.8 Cycle", 3, False, 4)
        t = threading.Thread(target=job.run, daemon=True)
        t.start()
        wait = lambda ok: next((True for _ in range(400) if ok() or V.time.sleep(0.01)), False)
        self.assertTrue(wait(lambda: len(job.frames) > 2))
        hand = job.frames[-1]["hand"]
        job.act(0, 9000, 8000, "NotThisCard")
        V.time.sleep(0.1)
        self.assertFalse(any("wait" in f for f in job.frames))
        for slot in range(4):                                  # more than the starting elixir pays for
            job.act(slot, 9000, 8000, hand[slot])
            V.time.sleep(0.03)
        self.assertTrue(wait(lambda: "wait" in job.frames[-1]))
        job.cancel()
        self.assertTrue(wait(lambda: "wait" not in job.frames[-1]))
        played = len(job.casts)
        V.time.sleep(0.6)                                      # 2.4 s of game: past the 2 s it would wait
        job.stop = True
        t.join(20)
        os.remove(os.path.join(V.ROOT, "recordings", job.saved))
        self.assertIsNone(job.error)
        self.assertEqual(len(job.casts), played)
        self.assertFalse(job.meta["thinks"])


if __name__ == "__main__":
    unittest.main()
