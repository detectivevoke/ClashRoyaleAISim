"""The budgeted player (crsim.rl.decision_think) and its process version.

Run from src/crsim/tests: ``python -m unittest test_decision_think``.
"""

import copy
import json
import os
import sys
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as E  # noqa: E402
from crsim.rl import az_loop as L  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_hold as DH  # noqa: E402
from crsim.rl import decision_noise as DN  # noqa: E402
from crsim.rl import decision_think as T  # noqa: E402
from crsim.rl import decision_think_live as TL  # noqa: E402
from crsim.rl import decks  # noqa: E402
from crsim.rl import leaf_values  # noqa: E402

from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

from test_decision_quiet import board  # noqa: E402
from test_search import _position  # noqa: E402

#: Every part switched on, kept short.
FULL = ("horizon=20,stages=20x1.3:20x2.2:f40x1.2:r20x1,deep=40,attack=0.3,read=1,overrule=1,react=2,"
        "ponder=20,cases=2,places=2,ponder_guesses=2,follow_top=2,ties=1,spots=1,incoming=1,hold=1")
#: What the /play page's default player runs with.
PLAY = "ties=1,spots=1,incoming=1,hold=1"


def _player(spec, env, obs, team=0):
    p = T.make_player(spec)
    p.reset(5)
    ctx = env._contexts[team]
    p.expert._track(ctx)
    return p, ctx


def _options():
    return [D.Option(0, prior=0.2), D.Option(7, "Knight", prior=0.5), D.Option(9, "Knight", prior=0.3)]


class ThinkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.env, _, cls.obs = _position()

    def test_one_round_is_the_plain_lookahead(self):
        a, ctx = _player("horizon=60,budget=1", self.env, self.obs)
        move = a.decide(self.obs, ctx)
        b = D.make_player("lookahead:horizon=60")
        b.reset(5)
        b.expert._track(ctx)
        self.assertEqual(move, b.decide(self.obs, ctx))
        view = B.View(self.obs, self.obs["action_mask"], ctx)
        options = D.build_options(b.expert, self.obs, ctx, view, b.cfg)
        seed = int(T._seeded_rng(5).integers(2 ** 31))
        D.add_lookahead(self.env, 0, b.expert, options, 60, seed, 1, 5)
        self.assertEqual({o.action: o.outcome for o in options},
                         {a_: o.outcome for a_, o in a.search.options.items()})

    def test_one_round_is_the_players_choice_with_its_settings(self):
        """On many boards, a Goblin Barrel in the air among them: the same options, the same
        corrected outcomes, the same choice and second card as the /play player."""
        boards = barrels = pairs = waits = 0
        for settings, bot, seed, clock in ((PLAY, "cb_bait", 21, 5), (PLAY, "cb_minipekka", 22, 1),
                                           (PLAY + ",quiet=200,tail=0.5", "cb_bait", 24, 5),
                                           (PLAY + ",send=0.7,reserve=0.5,guard=0.3", "cb_building", 25, 5),
                                           (PLAY + ",pull=1", "cb_building", 26, 5),
                                           (PLAY + ",crossing=110,edge=0.5", "cb_minipekka", 30, 5),
                                           (PLAY + ",score=cost", "cb_bait", 27, 5),
                                           (PLAY + ",score=pro", "cb_building", 28, 5),
                                           (PLAY + ",hog=1,edge=0.5,units=0.8,opponent=habits", "cb_bait", 23, 5)):
            opp = dict(L.counter_bots())[bot]()
            env = E.CrsimEnv(decks=(L.HOG_2_8, opp.deck), opponent=opp, frame_skip=clock,
                             opponent_every=5 // clock)
            obs, _ = env.reset(seed=seed)
            ctx = env._contexts[0]
            look = D.make_player("lookahead:horizon=30," + settings)
            look.cfg.delay_steps, look.cfg.ask_every = 5 // clock, 20 // clock
            think = T.make_player("horizon=30,stages=30x1," + settings)
            seen, before = [], None
            choose = look.selector.choose
            look.selector.choose = lambda *a: seen.append(a[3]) or choose(*a)
            look.reset(seed)
            think.reset(seed)
            for _ in range(1700 // clock if clock > 1 else 700):
                T.watch(think.expert, 0, think.cfg)
                think.expert._track(ctx)
                asked = look.asked
                action = look.act(obs, obs["action_mask"], ctx)
                if look.asked > asked:
                    think.rng = copy.deepcopy(look.rng)      # as it was before the question
                    think.rng.bit_generator.state = before
                    boards += 1
                    chosen = look.pending[1:] if look.pending else (0, None)
                    self.assertEqual((think.decide(obs, ctx), think.then), chosen)
                    theirs = {o.key: o.outcome for o in seen[-1].values()}
                    self.assertEqual(theirs, {o.key: o.outcome for o in think.search.options.values()})
                    barrels += any(k.startswith("GoblinBarrel") for k, *_ in
                                   DH.in_flight(B.View(obs, obs["action_mask"], ctx), think.expert.tracker))
                    pairs += any(o.then for o in think.search.options.values())
                    waits += not chosen[0]
                before = copy.deepcopy(look.rng.bit_generator.state)
                obs, _, over, _, _ = env.step(action)
                if over:
                    break
        self.assertGreater(boards, 60)
        self.assertGreater(barrels, 0)
        self.assertGreater(pairs, 0)
        self.assertTrue(0 < waits < boards)

    def test_the_pro_guess_keeps_to_its_budget_and_repeats(self):
        p, ctx = _player("horizon=30,react=2,ponder=20,cases=3,places=2,pro=0.5", self.env, self.obs)
        pos = p._position(self.env, 0, 0, 0, seed=3)
        found = [T.Simulator(self.env, self.env.bridge.snapshot_state(), pos, p.cfg).likely()[0] for _ in range(2)]
        self.assertEqual(*found)
        self.assertTrue(0 < len(found[0]) <= 6)
        for c in found[0]:
            self.assertTrue(0 <= c.x <= B.W and 0 <= c.y <= B.H, c)

    def test_later_answers_are_the_players(self):
        """``decision_vision.widen`` split into jobs: the same choice and the same scores."""
        self._later_answers((("cb_minipekka", 22, ""), ("cb_building", 25, ",distinct=1,contact=80,exposed=0.7,king=2,runner=1,paid=0.5,bank=1")))

    @unittest.expectedFailure
    def test_later_answers_with_sharp_far(self):
        """Known issue: with ``opponent=sharp`` and ``far`` together (experimental Hog AI 5), the live
        player's far look scores differently from the plain one. Each setting alone matches."""
        self._later_answers((("cb_building", 25, ",opponent=sharp,far=200,far_top=2,far_foes=2,paid=1"),))

    def _later_answers(self, cases):
        wide = 0
        for bot, seed, more in cases:
            opp = dict(L.counter_bots())[bot]()
            env = E.CrsimEnv(decks=(L.HOG_2_8, opp.deck), opponent=opp, frame_skip=5)
            obs, _ = env.reset(seed=seed)
            ctx = env._contexts[0]
            settings = PLAY + ",edge=0.5,send=0.5,crossing=110,siege=160,bell=1,clock=240,breadth=3,answers=3,foes=2" + more
            look = D.make_player("lookahead:horizon=30," + settings)
            think = T.make_player("horizon=30,stages=30x1," + settings)
            look.cfg.delay_steps, look.cfg.ask_every = 1, 4
            seen, before = [], None
            choose = look.selector.choose
            look.selector.choose = lambda *a: seen.append(a[3]) or choose(*a)
            look.reset(seed)
            think.reset(seed)
            for _ in range(260):
                T.watch(think.expert, 0, think.cfg)
                think.expert._track(ctx)
                asked = look.asked
                action = look.act(obs, obs["action_mask"], ctx)
                if look.asked > asked:
                    think.rng = copy.deepcopy(look.rng)
                    think.rng.bit_generator.state = before
                    chosen = look.pending[1:] if look.pending else (0, None)
                    self.assertEqual((think.decide(obs, ctx), think.then), chosen)
                    for o in seen[-1].values():
                        mine = next(m for m in think.search.options.values() if m.key == o.key)
                        self.assertAlmostEqual(o.outcome["score"], mine.outcome["score"], places=7)
                    wide += bool(think.search.wide)
                before = copy.deepcopy(look.rng.bit_generator.state)
                obs, _, over, _, _ = env.step(action)
                if over:
                    break
        self.assertGreater(wide, 5)

    def test_a_siege_building_is_seen_as_far_as_the_player_sees_it(self):
        import test_decision_siege as TS
        for card in ("Xbow", "Mortar"):
            obs, ctx, _ = TS.board(card)
            settings = PLAY + ",edge=0.5,send=0.5,siege=160,bell=1"
            think, look = T.make_player("stages=60x1," + settings), D.make_player("lookahead:horizon=60," + settings)
            for p in (think, look):
                p.reset(5)
                p.expert._track(ctx)
            found = []
            choose = look.selector.choose
            look.selector.choose = lambda *a: found.append(a[3]) or choose(*a)
            self.assertEqual(think.decide(obs, ctx), look.decide(obs, ctx))
            self.assertEqual(think.search.look, 160)
            self.assertEqual({o.key: o.outcome for o in found[-1].values()},
                             {o.key: o.outcome for o in think.search.options.values()})

    def test_more_guesses_are_the_plain_ones_and_running_on_changes_nothing(self):
        p, ctx = _player("stages=20x3.45x3", self.env, self.obs)
        p.decide(self.obs, ctx)
        view = B.View(self.obs, self.obs["action_mask"], ctx)
        options = D.build_options(p.expert, self.obs, ctx, view, D.DecisionConfig())
        D.add_lookahead(self.env, 0, p.expert, options, 45, int(T._seeded_rng(5).integers(2 ** 31)), 3, 5)
        for o in options:
            self.assertAlmostEqual(o.outcome["score"], p.search.scores[o.action], places=12)

    def test_the_budget_bounds_the_work_and_a_move_is_always_ready(self):
        spent = []
        for budget in (1, 12, 40):
            p, ctx = _player("horizon=20,budget=%d" % budget, self.env, self.obs)
            self.assertIn(p.decide(self.obs, ctx), p.search.prior)
            first = len(p.search.prior) * 20 / 60
            self.assertLessEqual(p.spent[0], max(budget, first) + 1e-9)
            spent.append(p.spent[0])
        self.assertEqual(spent, sorted(spent))
        self.assertLess(spent[0], spent[-1])
        s = T.Search(_options(), T.ThinkConfig())
        self.assertEqual(s.ranking, [7, 9, 0])                     # before any simulation

    def _trace(self):
        """Everything a full decision, a preparation and a reaction compute."""
        p, ctx = _player(FULL, self.env, self.obs)
        move = p.decide(self.obs, ctx)
        p._prepare(self.env, 0)
        ready = [(c, p.prepared.ranking(c)) for c in p.prepared.cases]
        return json.dumps([move, sorted(map(repr, p.search.done.items())), p.search.scores,
                           repr(ready), repr(p.prepared.seen)])

    def _slow(self, spec, late, follow=None):
        """A Search over waiting, a Knight in each lane and a Hog that all look alike after
        3 s; ``late``: {option: ("d" result)}, ``follow``: {option: loss once we answer}."""
        cfg = T.config_from_spec("horizon=20,stages=20x1,deep=40,deep_guesses=1," + spec)
        options = [D.Option(0, prior=0.4), D.Option(7, "Knight", 4, 3500.0, 9500.0, "defend", 0.3),
                   D.Option(9, "HogRider", 4, 3500.0, 14500.0, "attack", 0.2),
                   D.Option(8, "Knight", 4, 4500.0, 9500.0, "defend", 0.1)]
        s, asked = T.Search(options, cfg), set()
        for batch in s.rounds():
            for j in batch:
                if j.kind == "f":
                    s.done[j] = [5]
                elif j.kind == "d":
                    asked.add(j.action)
                    s.done[j] = late[j.action] if not j.follow else (
                        (follow or {}).get(j.action, late[j.action][0]), 0.0, 0.0)
                else:
                    s.done[j] = 0, 0, 0.1
        self.assertEqual(asked, {0, 7, 9})                 # one Knight a lane is enough
        return s.ranking[0]

    def test_slow_look(self):
        late = {0: (5.0, 0.0, 0.0), 7: (0.0, 0.0, 0.0), 9: (5.0, 0.0, 6.0)}
        self.assertEqual(self._slow("overrule=0", late), 0)
        self.assertEqual(self._slow("overrule=1", late), 7)                       # a danger
        self.assertEqual(self._slow("overrule=1", late, {0: 0.0}), 0)             # no hurry
        # No gain outweighs a danger that cannot be answered any more; one that can be, may.
        self.assertEqual(self._slow("overrule=1,attack=1", late), 7)
        self.assertEqual(self._slow("overrule=1,attack=1", late, {9: 0.0}), 9)
        calm = {0: (0.0, 0.0, 0.0), 7: (0.0, 0.0, 0.0), 9: (0.0, 0.0, 6.0)}
        self.assertEqual(self._slow("overrule=1", calm), 0)
        self.assertEqual(self._slow("overrule=1,attack=0.3", calm), 9)

    def test_slow_look_prices_troops_as_the_score_does(self):
        """Our troops across the river, and which of them a spell is expected on."""
        env = board("Knight", 14500, 18500, "Knight")
        unit = lambda card, x: types.SimpleNamespace(
            side=0, dead=False, kind="troop", card=card, row=card, is_clone=False,
            hp=types.SimpleNamespace(hit_points=50, maximum=100), entity=types.SimpleNamespace(x=x, y=20000))
        wizard, rider = unit("IceWizard", 3500), unit("HogRider", 14500)
        self.assertGreater(B.unit_value("IceWizard"), B.unit_value("HogRider"))    # the old price, too high
        for score, first in (("basic", wizard), ("cost", rider), ("pro", rider)):
            cfg = T.config_from_spec("score=" + score)
            sim = T.Simulator(env, env.bridge.snapshot_state(), T.Position(0, 9, 4, 1, None, 11), cfg)
            with mock.patch.object(S, "score_state", return_value=sim.base):
                across = sim._parts(types.SimpleNamespace(units=[wizard, rider]))[2]
            self.assertAlmostEqual(across, sum(leaf_values.unit_worth(u, score) for u in (wizard, rider)) / 2)
            places = sim.spots("Fireball", types.SimpleNamespace(units=[wizard, rider]))
            self.assertEqual(places[0][0], first.entity.x, score)

    def test_chance_unanswered(self):
        tracker = H.OpponentTracker(0)
        tracker.history = [(10 * i, c, 9000.0, 22000.0) for i, c in
                           enumerate(("Valkyrie", "Archers", "Zap", "Skeletons", "InfernoTower"))]
        tracker.elixir = 1.5
        self.assertEqual(T.chance_unanswered(tracker), 1.0)
        tracker.history = tracker.history[4:] + tracker.history[:4]
        self.assertGreater(T.chance_unanswered(tracker), 0.5)                     # cannot pay for it
        tracker.elixir = 8.5
        self.assertEqual(T.chance_unanswered(tracker), 0.0)

    def test_slow_dangers_are_survived(self):
        """One attacker, played forward with the slow look on: no tower damage, and never an
        answer so early that it fails."""
        for card in ("Prince", "Xbow", "Pekka"):
            env = board(card, 14500, 18500, "Knight")
            p = T.make_player("horizon=60,stages=60x1,deep=260,overrule=1,deep_guesses=1,follow_at=40," + PLAY)
            p.reset(3)
            battle = env.bridge.battle
            before = D._tower_hp(battle, 0)
            for _ in range(60):
                obs, ctx = S.encode(env, env.bridge, 0)
                action = p.act(obs, obs["action_mask"], ctx)
                if action:
                    S._apply(env, env.bridge, 0, action)
                for _ in range(5):
                    battle.step()
            self.assertEqual(before, D._tower_hp(battle, 0), card)

    def test_no_hidden_information(self):
        side = self.env.bridge.battle.sides[1]
        elixir, slots, queue = side.elixir, list(side.hand.slots), list(side.hand.queue)
        base = self._trace()
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:], side.hand.queue[:] = queue[:4], slots + queue[4:]
            self.assertNotEqual(slots, side.hand.slots)
            self.assertEqual(base, self._trace())
        finally:
            side.elixir = elixir
            side.hand.slots[:], side.hand.queue[:] = slots, queue

    def test_live_battle_and_trackers_are_untouched(self):
        battle, tracker = self.env.bridge.battle, self.env._trackers[0]

        def state():
            return (battle.tick, list(battle.plays), [s.elixir for s in battle.sides],
                    [(list(s.hand.slots), list(s.hand.queue)) for s in battle.sides],
                    T.board(battle), tracker.battle is battle, tracker.estimate, tracker.n_plays)
        before = state()
        self._trace()
        self.assertEqual(before, state())

    def test_a_prepared_reply_answers_the_play_it_was_made_for(self):
        p, ctx = _player(FULL, self.env, self.obs)
        p._prepare(self.env, 0)
        ready, battle = p.prepared, self.env.bridge.fork().battle
        case = ready.cases[0]
        self.assertEqual(ready.match(T.Case(case.card, case.x + 400, case.y), battle), (case, ""))
        self.assertEqual(ready.match(T.Case("NoSuchCard", case.x, case.y), battle)[1], "card")
        self.assertEqual(ready.match(T.Case(case.card, case.x, case.y - 9000), battle)[1]
                         if len([c for c in ready.cases if c.card == case.card]) == 1 else "place", "place")
        for u in battle.units:
            if u.kind not in ("princess", "king"):
                u.dead = True
        if len(ready.seen) > 1:
            self.assertEqual(ready.match(case, battle)[1], "board")
        ready.done.clear()
        self.assertEqual(ready.match(case, self.env.bridge.battle)[1], "not ready")

    def test_games_repeat_and_the_fine_clock_leaves_the_opponent_alone(self):
        def game(spec, fine):
            me, opp = D.make_player(spec), B.make_bot("cb_minipekka")
            _, _, env = L.play_game(me, opp, 11, 0, (L.HOG_2_8, opp.deck), max_ticks=700, fine=fine)
            return list(env.bridge.battle.plays), me
        coarse, _ = game("lookahead:horizon=20", False)
        self.assertTrue({p[1] for p in coarse} == {0, 1})
        self.assertEqual(coarse, game("think:horizon=20,stages=20x1", False)[0])
        self.assertEqual(coarse, game("think:horizon=20,stages=20x1", True)[0])
        spec = "think:horizon=20,budget=8,react=2,ponder=20,cases=3,places=2,ponder_guesses=1"
        first, me = game(spec, True)
        self.assertEqual(first, game(spec, True)[0])
        self.assertTrue(me.reactions)

    def test_extra_delay(self):
        p = DN.harden(T.make_player("react=2"), None, 500)
        self.assertEqual((p.cfg.delay, p.cfg.react, p.cfg.hit_delay), (15, 12, 11))

    def test_specs(self):
        # A new lookahead setting must not be taken for one of ours with the same name.
        shared = set(vars(D.DecisionConfig())) & set(vars(T.ThinkConfig()))
        self.assertEqual(shared, {"horizon", "deep", "deep_guesses"})
        cfg = T.config_from_spec("horizon=40,spots=1,hold=0.5,opponent=pro").shared
        self.assertEqual((cfg.horizon, cfg.spots, cfg.hold, cfg.opponent), (40, True, 0.5, "pro"))
        self.assertEqual(T.parse_stages("60x1.5:60x4.3:f80x2.r60"),
                         [T.Stage(0, "v", 60, 1), T.Stage(5, "v", 60, 4), T.Stage(3, "f", 80, 2),
                          T.Stage(0, "r", 60, 1)])
        for bad in ("send=1,deep=90,attack=0.3", "flight=20", "horizn=1", "deep=40", "ponder=60",
                    "horizon=0", "opponent=nobody", "margin=0.1", "staged=1"):
            with self.assertRaises((ValueError, AttributeError)):
                T.config_from_spec(bad)


class LiveTest(unittest.TestCase):
    """The process version, two workers. Nothing here depends on how fast they are."""

    @classmethod
    def setUpClass(cls):
        cls.env, _, cls.obs = _position()
        cls.thinker = TL.Thinker(2)

    @classmethod
    def tearDownClass(cls):
        cls.thinker.close()

    def _wait(self, true, seconds=60):
        end = time.time() + seconds
        while not true():
            self.assertLess(time.time(), end, self.thinker.last_error)
            time.sleep(0.01)

    def _both(self, position, make, slot=TL.NEXT):
        """What the workers find, and the same work done here."""
        cfg = T.config_from_spec(FULL)
        task = self.thinker.submit(slot, self.env, position, cfg, make(cfg))
        self._wait(lambda: task.over)
        self.assertEqual(self.thinker.errors, 0, self.thinker.last_error)
        sim = T.Simulator(self.env, self.env.bridge.snapshot_state(), position, cfg)
        work = make(cfg)
        for batch in work.rounds(self.thinker.workers):
            for job in batch:
                work.done[job] = sim.run(job)
        return task.work, work

    def test_workers_find_what_one_process_finds(self):
        for spec in (FULL, FULL + ",score=cost", FULL + ",score=pro"):
            p, ctx = _player(spec, self.env, self.obs)
            cfg = T.config_from_spec(spec)

            def search(_):
                return T.start(p.expert, self.obs, ctx, cfg, T._seeded_rng(5))[0]
            position = T.Position(0, 9, 4, 1, p.expert.tracker, p.expert.level)
            theirs, ours = self._both(position, search, TL.NOW)
            self.assertEqual(theirs.done, ours.done)
            self.assertEqual((theirs.ranking, theirs.scores), (ours.ranking, ours.scores))
            theirs, ours = self._both(position, lambda cfg: T.Prepared(0, cfg))
            self.assertEqual((theirs.done, theirs.cases), (ours.done, ours.cases))
            self.assertTrue(theirs.cases)

    def test_evolved_cards_travel(self):
        """Evolutions are on by default on /play. Their objects, and the rows some add to the
        card tables as they are played, must reach the workers."""
        for card in ("Knight", "RageBarbarian"):
            deck = next(d for d in decks.META_DECKS if card in d.evolutions)
            me, opp = B.make_bot("mixed"), B.make_bot("mixed")
            env = E.CrsimEnv(decks=(deck.cards, deck.cards), opponent=opp,
                             slot_flags=(decks.slot_flags(deck.cards, deck.evolutions),) * 2)
            obs, _ = env.reset(seed=3)
            me.reset(1)
            for _ in range(700):
                obs, *_ = env.step(me.act(obs, obs["action_mask"], env._contexts[0]))
                if any(u.card == card and u.evolved for u in env.bridge.battle.units):
                    break
            else:
                self.fail("no evolved %s was played" % card)
            cfg = T.config_from_spec("horizon=30,stages=30x2")
            position = T.Position(0, 9, 4, 1, None, 11)
            task = self.thinker.submit(TL.NOW, env, position, cfg, T.Search([D.Option(0)], cfg))
            self._wait(lambda: task.over)
            self.assertEqual(self.thinker.errors, 0, self.thinker.last_error)
            sim = T.Simulator(env, env.bridge.snapshot_state(), position, cfg)
            self.assertEqual(task.work.done, {j: sim.run(j) for j in task.work.done})
            self.assertTrue(task.work.done)

    def test_live_chooses_what_think_chooses(self):
        """A game on both, live given the time it needs: at every decision the same options,
        scores and order as one process finds on that board, and that move is played."""
        hog = next(d for d in decks.META_DECKS if d.name == "Hog 2.8 Cycle")
        for extra in ("deep=40,deep_guesses=1,overrule=1,attack=0.3", "deep=0,send=0.7"):
            cfg = TL.config_from_spec("horizon=20,stages=20x1.4:20x2,ponder=0,react=2," + extra)
            me, opp = TL.LivePlayer(cfg, self.thinker), B.make_bot("cb_building")
            env = E.CrsimEnv(decks=(hog.cards, opp.deck), opponent=opp, frame_skip=1, opponent_every=5,
                             slot_flags=(decks.slot_flags(hog.cards, hog.evolutions), (0,) * 8))
            obs, _ = env.reset(seed=12)
            me.reset(1)
            submit, expected, played, sent = self.thinker.submit, {}, 0, 0

            def both(slot, env, position, cfg, work, *rest):
                mine = T.Search([copy.copy(o) for o in work.options.values()], cfg, work.correct)
                sim = T.Simulator(env, env.bridge.snapshot_state(), position, cfg)
                for batch in mine.rounds():
                    for job in batch:
                        mine.done[job] = sim.run(job)
                task = submit(slot, env, position, cfg, work, *rest)
                expected[id(task)] = mine
                return task
            self.thinker.submit = both
            try:
                for _ in range(700):
                    if me.task is not None:
                        self._wait(lambda: me.task.over)
                    task, before = me.task, len(me.reports)
                    action = me.act(obs, obs["action_mask"], env._contexts[0])
                    if len(me.reports) > before:
                        mine = expected[id(task)]
                        self.assertEqual((task.work.scores, task.work.ranking), (mine.scores, mine.ranking))
                        choice = mine.options[mine.ranking[0]].action
                        self.assertEqual(action, choice if obs["action_mask"][choice] else 0)
                        played += bool(action)
                        sent += bool(mine.prepared)
                    obs, *_ = env.step(action)
            finally:
                del self.thinker.submit
            self.assertEqual(me.errors, 0, me.last_error)
            self.assertGreater(played, 3)
            self.assertEqual(sent > 0, "send" in extra)

    def test_no_hidden_information(self):
        """The workers get the whole battle; what they find must not depend on the hidden part."""
        p, _ = _player(FULL, self.env, self.obs)
        position = T.Position(0, 9, 4, 1, p.expert.tracker, p.expert.level)
        side = self.env.bridge.battle.sides[1]
        elixir, slots, queue = side.elixir, list(side.hand.slots), list(side.hand.queue)
        base = self._both(position, lambda cfg: T.Prepared(0, cfg))[0].done
        try:
            side.elixir = 0 if elixir > 50000 else 100000
            side.hand.slots[:], side.hand.queue[:] = queue[:4], slots + queue[4:]
            self.assertEqual(base, self._both(position, lambda cfg: T.Prepared(0, cfg))[0].done)
        finally:
            side.elixir = elixir
            side.hand.slots[:], side.hand.queue[:] = slots, queue

    def test_a_game_on_the_clock(self):
        cfg = TL.config_from_spec("horizon=20,stages=20x1.20x2,deep=40,ponder=20,ponder_guesses=1,share=0.5")
        me, opp = TL.LivePlayer(cfg, self.thinker), B.make_bot("cb_minipekka")
        shown = []
        me.on_report = lambda report, options: shown.append((report, len(options)))
        env = E.CrsimEnv(decks=(L.HOG_2_8, opp.deck), opponent=opp, frame_skip=1, opponent_every=5,
                         strict=True)
        obs, _ = env.reset(seed=11)
        me.reset(1)
        for _ in range(500):
            due = time.time() + 0.05
            obs, *_ = env.step(me.act(obs, obs["action_mask"], env._contexts[0]))
            time.sleep(max(due - time.time(), 0))
        self.assertEqual(me.errors, 0, me.last_error)
        self.assertTrue([p for p in env.bridge.battle.plays if p[1] == 0])
        self.assertTrue(me.reactions)
        self.assertEqual(len(shown), len(me.reports))
        self.assertTrue(all(n for _, n in shown))
        me.reset(1)
        self.assertEqual((me.reports, me.task), ([], None))

    def test_z_a_dead_worker_is_survived(self):
        self.thinker.procs[0].terminate()
        self.thinker.procs[0].join()
        position = T.Position(0, 9, 4, 1, None, 11)
        task = self.thinker.submit(TL.NEXT, self.env, position, T.config_from_spec(FULL),
                                   T.Prepared(0, T.config_from_spec(FULL)))
        self._wait(lambda: task.over)
        self.assertTrue(task.work.ranking(task.work.cases[0]))
        self.assertEqual(self.thinker.workers, 1)


if __name__ == "__main__":
    unittest.main()
