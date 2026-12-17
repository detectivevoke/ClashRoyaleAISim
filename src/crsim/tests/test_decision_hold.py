"""What the short prediction leaves out (crsim.rl.decision_hold): holding cost, Hog timing,
edge over waiting, and the added options.

Run from src/crsim/tests: ``python -m unittest test_decision_hold``.
"""

import os
import sys
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_hold as DH  # noqa: E402
from crsim.rl.decks import slot_flags  # noqa: E402
from crsim.rl.experts import counters as C  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

HOG26 = tuple("IceGolemite" if c == "Knight" else c for c in H.HOG_DECK)
BARREL_XY = (B.LANE_X[0], 6500.0)


def tracker(*keys, elixir=6.0, tick=1000, xy=BARREL_XY):
    """The last play was made at ``tick``, the others long before."""
    t = H.OpponentTracker(0)
    t.elixir = elixir
    t.history = [(tick - 200 * (len(keys) - 1 - i), k, *xy) for i, k in enumerate(keys)]
    return t


def board(elixir=6.0, enemy=(), hand=("Log", "Cannon", "HogRider", "Fireball"), tick=2000, double=False):
    return NS(elixir=elixir, enemy=list(enemy), tick=tick, double=double,
              slots=[NS(info=NS(row=k)) for k in hand])


def unit(row, x, y, building=False, frac=1.0):
    return {"row": row, "x": x, "y": y, "building": building, "frac": frac}


def option(card, x=B.LANE_X[0], y=5000.0, score=0.1):
    intent = "spell" if card in ("Log", "Fireball") else "attack"
    o = D.Option(1 if card else 0, card, 2.0, x, y, intent if card else D.WAIT)
    o.outcome = {"score": score, "balance": round(score, 2)}
    return o


# Moves of a /play game lost to Log Bait (recording 20261216-005453), as (tick, action): the board at
# any tick up to 3330 comes out exactly as it was.
BAIT_SIDE = (
    (90, 2193), (160, 1396), (240, 139), (326, 148), (351, 1300), (796, 98), (844, 254), (936, 1617),
    (1324, 1162), (1412, 850), (1647, 586), (1956, 190), (2051, 748), (2081, 465), (2088, 843),
    (2460, 1917), (2506, 1919), (2690, 712), (2813, 274), (2861, 1041), (2929, 243), (3067, 1383),
    (3113, 1270), (3180, 269), (3303, 747),
)
OUR_SIDE = (
    (93, 1984), (116, 1804), (138, 1984), (177, 262), (289, 1995), (476, 764), (510, 742), (566, 797),
    (738, 1995), (945, 843), (1334, 177), (1376, 256), (1397, 1995), (1416, 256), (1740, 1662),
    (1841, 1917), (1860, 1995), (2069, 262), (2110, 177), (2195, 764), (2402, 832), (2505, 1995),
    (2564, 1990), (2647, 1995), (2685, 832), (2726, 1329), (2804, 843), (2859, 833), (2890, 843),
    (2917, 724), (3043, 742), (3113, 832), (3166, 836), (3257, 843), (3319, 1419),
)


def recorded(tick):
    """(env, obs, player's context, its tracker) of that game at ``tick``, us on side 1."""
    class Moves(_env.Policy):
        def act(self, obs, mask, ctx):
            return dict(OUR_SIDE).get(ctx._env.bridge.battle.tick, 0)

    decks = C.COUNTER_DECKS["cb_bait"][0], H.HOG_DECK
    flags = slot_flags(decks[0], ("GoblinBarrel", "Knight")), slot_flags(decks[1], ("Knight", "Skeletons"))
    env = _env.CrsimEnv(opponent=Moves(), frame_skip=1, max_ticks=9000, agent_team=0, decks=decks,
                        slot_flags=flags)
    env.reset(seed=1)
    moves, t = dict(BAIT_SIDE), H.OpponentTracker(1)
    while env.bridge.battle.tick < tick:
        env.step(moves.get(env.bridge.battle.tick, 0))
        t.update(env.bridge.battle)
    return env, env._encode(env.bridge.snapshot(), 1), env._contexts[1], t


def choices(tick, spec, seeds=8):
    """What the player does at ``tick`` of the recorded game, for several guesses of the hidden hand."""
    env, obs, ctx, seen = recorded(tick)
    out = []
    for seed in range(seeds):
        p = D.make_player("lookahead:horizon=60,ties=1,spots=1,incoming=1,hold=1,delay_steps=6" + spec)
        p.reset(seed)
        p.expert.tracker = seen
        o = p._decide(obs, ctx)
        out.append((o.card, o.x))
    return out


class WeightTest(unittest.TestCase):
    def cost(self, t, hand=("Log", "Cannon", "HogRider", "Fireball"), **kw):
        v = board(hand=hand, **kw)
        return DH.holding_cost(option("Log"), v, t, hand, DH.in_flight(v, t))

    def test_log_is_held_for_a_barrel_that_is_coming_back(self):
        others = ["Knight", "InfernoTower", "Rocket", "IceSpirits"]
        self.assertEqual(self.cost(tracker(*others)), self.cost(tracker("Knight")))
        ready = self.cost(tracker("GoblinBarrel", *others))
        soon = self.cost(tracker("GoblinBarrel", *others[:2]))
        self.assertGreater(ready, 0.5)
        self.assertGreater(ready, soon)
        self.assertGreater(soon, 0)

    def test_an_unseen_card_costs_nothing(self):
        self.assertEqual(self.cost(tracker("Rocket", "InfernoTower")), 0)

    def test_other_answers_in_hand_make_the_log_cheaper(self):
        t = tracker("GoblinBarrel", "Rocket", "InfernoTower", "Rocket", "InfernoTower")
        self.assertLess(self.cost(t, hand=("Log", "Knight", "Cannon", "HogRider")), self.cost(t))

    def test_answering_such_a_card_is_free(self):
        t = tracker("GoblinBarrel", tick=1995)                 # in the air, and the Log goes there
        self.assertEqual(self.cost(t), 0)
        v = board()
        away = option("Log", x=B.LANE_X[1])
        self.assertGreater(DH.holding_cost(away, v, t, ["Log"], DH.in_flight(v, t)), 0.5)
        t = tracker("GoblinBarrel", "Rocket", "InfernoTower", "Rocket", "InfernoTower")
        self.assertEqual(self.cost(t, enemy=[unit("Goblin", 3500, 6500)]), 0)

    def test_hog_outlook(self):
        out = tracker("InfernoTower", "Knight")
        back = tracker("InfernoTower", "Knight", "Rocket", "Princess", "Log")
        x = B.LANE_X[0]
        self.assertEqual(DH.hog_outlook(board(), tracker("Knight"), x), 0)
        self.assertEqual(DH.hog_outlook(board(), out, x), 1)
        self.assertEqual(DH.hog_outlook(board(), back, x), -1)
        back.elixir = 1.0                                      # it holds the tower and cannot pay
        self.assertEqual(DH.hog_outlook(board(), back, x), 1)
        up = board(enemy=[unit("InfernoTower", 8000, 21500, True)])
        self.assertEqual(DH.hog_outlook(up, out, B.LANE_X[1]), -1)         # central: pulls both lanes
        up = board(enemy=[unit("InfernoTower", 3500, 21500, True)])
        self.assertEqual(DH.hog_outlook(up, out, x), -1)
        self.assertEqual(DH.hog_outlook(up, out, B.LANE_X[1]), -0.5)

    def test_edge_halves_in_double_elixir_and_stops_near_full(self):
        def drop(**kw):
            opts = [option(None), option("Knight")]
            DH.adjust(opts, board(**kw), NS(tracker=tracker("Knight")), D.config_from_spec("edge=0.4"))
            self.assertEqual(opts[0].outcome["score"], 0.1)
            return 0.1 - opts[1].outcome["score"]
        self.assertGreater(drop(), drop(double=True))
        self.assertGreater(drop(double=True), 0)
        self.assertEqual(drop(elixir=9.5), 0)

    def test_rounding_noise_is_a_tie(self):
        for spec, card in (("ties=1", None), ("horizon=60", "Knight")):
            opts = [option(None), option("Knight", score=0.1 + 2e-16)]
            opts[0].prior, opts[1].prior = 0.7, 0.1
            DH.adjust(opts, board(), NS(tracker=tracker("Knight")), D.config_from_spec(spec))
            self.assertEqual(max(opts, key=D.LookaheadSelector().score).card, card)

    def test_cards_and_elixir_are_kept_for_what_they_can_play(self):
        hand = ("Log", "Cannon", "HogRider", "Fireball")
        ready = tracker("GoblinBarrel", "Rocket", "InfernoTower", "Rocket", "InfernoTower")

        def cost(card, price, elixir=6.0, t=ready, hp=0.6, double=False):
            o = option(card)
            o.cost = price
            v = board(elixir=elixir, hand=hand, double=double)
            v.own_towers = [(True, 1.0), (True, hp), (True, 1.0)]
            return DH.reserve_cost(o, v, t, hand)
        self.assertEqual(cost("HogRider", 4.0, elixir=9.0), 0)          # The Log is still paid for
        self.assertGreater(cost("HogRider", 4.0, elixir=5.0), 0.5)      # 1 left: it is not
        self.assertGreater(cost("HogRider", 4.0, elixir=5.0, hp=0.3), cost("HogRider", 4.0, elixir=5.0))
        self.assertEqual(cost("HogRider", 4.0, elixir=5.0, hp=1.0), 0)      # a full tower can take it
        self.assertEqual(cost("HogRider", 4.0, elixir=5.0, double=True), 0)        # it comes back in time
        self.assertEqual(cost("HogRider", 4.0, elixir=5.0, t=tracker("GoblinBarrel")), 0)    # just played
        broke = tracker("GoblinBarrel", "Rocket", "InfernoTower", "Rocket", "InfernoTower", elixir=0.5)
        self.assertEqual(cost("HogRider", 4.0, elixir=5.0, t=broke), 0)

    def test_a_barrel_in_the_air_is_answered_not_ignored(self):
        t, hand = tracker("GoblinBarrel", tick=1990), ("Log", "Cannon", "HogRider", "Fireball")
        v = board(elixir=3.0, hand=hand)
        v.own_towers = [(True, 0.5)] * 3
        away, there = option("Cannon", x=10500.0, y=10500.0), option("Log")
        away.cost = 3.0
        flying = DH.in_flight(v, t)
        self.assertGreater(DH.reserve_cost(away, v, t, hand, flying), 0.5)
        self.assertEqual(DH.reserve_cost(there, v, t, hand, flying), 0)
        self.assertEqual(DH.look_ticks(60, v, t, 0, 5), 60)
        # First stabs come 29 ticks after the landing: in sight now, for a play that lands in 5 ticks.
        self.assertGreater(5 + DH.look_ticks(60, v, t, 60, 5), flying[0][3] + 50)
        self.assertEqual(DH.look_ticks(60, board(tick=3000), t, 60, 5), 60)

    def test_settings_need_a_prediction(self):
        for bad in ("hold=1,horizon=0", "edge=-1", "hog=1,horizon=0"):
            with self.assertRaises(ValueError):
                D.config_from_spec(bad)


class RecordedGameTest(unittest.TestCase):
    """Mistakes of a lost game: the old settings still make them, the new ones do not."""

    def test_no_hog_into_a_standing_inferno_tower(self):
        for tick in (2500, 3313):
            self.assertIn("HogRider", [c for c, _ in choices(tick, "")])
            self.assertNotIn("HogRider", [c for c, _ in choices(tick, ",pull=1")])

    def test_the_log_and_the_elixir_are_kept_for_the_barrel(self):
        self.assertEqual({c for c, _ in choices(2857, "", 4)}, {"Log"})
        self.assertEqual({c for c, _ in choices(2857, ",reserve=1", 4)}, {None})

    def test_only_a_building_in_the_way_costs_the_hog(self):
        env, obs, ctx, _ = recorded(3313)
        view = B.View(obs, obs["action_mask"], ctx)
        hog = next(s for s in view.playable if s.info.wincon)
        opts = [D.Option(view.place(hog, x, B.BRIDGE_Y), "HogRider", 4, x, B.BRIDGE_Y, "attack") for x in B.LANE_X]
        self.assertTrue(all(v < -1 for v in DH.pull_losses(env, 1, opts, 60, 6).values()))
        b = env.bridge.battle
        tower = next(u for u in b.units if u.kind == "building" and u.side == 0)
        tower.hp.hit_points = 20                               # about to expire: the Hog gets through
        self.assertTrue(all(v > -1 for v in DH.pull_losses(env, 1, opts, 60, 6).values()))


class SendTest(unittest.TestCase):
    """What a Hog is still expected to do after the 3 s look (``send``)."""

    def test_their_answers_need_the_card_and_the_elixir(self):
        shown = ("MiniPekka", "Knight", "Rocket", "Archer", "Musketeer")        # the Mini P.E.K.K.A. is back
        rich, poor = tracker(*shown, elixir=8.0), tracker(*shown, elixir=0.5)
        chance = dict(DH.likely_answers(rich))
        self.assertGreater(chance["MiniPekka"], 0.9)
        self.assertNotIn("Rocket", chance)                       # a spell does not stand in the way
        self.assertNotIn("Musketeer", chance)                    # just played
        self.assertNotIn("MiniPekka", dict(DH.likely_answers(poor)))

    def value(self, deck, shown, elixir, x=3500.0):
        env = _env.CrsimEnv(opponent=_env.NoopPolicy(), decks=(deck, deck), agent_team=0)
        obs, _ = env.reset(seed=next(n for n in range(50) if env.reset(seed=n) and "HogRider" in env.bridge.get_hand(0)))
        while env.bridge.battle.tick < 200:
            obs, *_ = env.step(0)
        view = B.View(obs, obs["action_mask"], env._contexts[0])
        slot = next(s for s in view.slots if s.info.wincon)
        opt = D.Option(view.place(slot, x, B.BRIDGE_Y), "HogRider", 4, x, B.BRIDGE_Y, "attack")
        self.assertTrue(opt.action)
        return DH.send_values(env, 0, [opt], 60, 6, tracker(*shown, elixir=elixir))[opt.key]

    def test_a_spent_counter_or_low_elixir_is_worth_a_hog(self):
        ready = ("Cannon", "Arrows", "Rocket", "Fireball", "Zap")
        spent = ("Arrows", "Rocket", "Fireball", "Zap", "Cannon")
        for deck in (H.HOG_DECK, HOG26):
            held = self.value(deck, ready, 9.0)
            self.assertGreater(self.value(deck, spent, 9.0), held + 1.0)
            self.assertGreater(self.value(deck, ready, 0.5), held + 1.0)

    def test_a_standing_building_is_not(self):
        env, obs, ctx, t = recorded(3313)
        view = B.View(obs, obs["action_mask"], ctx)
        slot = next(s for s in view.playable if s.info.wincon)
        opts = [D.Option(view.place(slot, x, B.BRIDGE_Y), "HogRider", 4, x, B.BRIDGE_Y, "attack") for x in B.LANE_X]
        self.assertTrue(all(v < -1 for v in DH.send_values(env, 1, opts, 60, 6, t).values()))


class OptionTest(unittest.TestCase):
    def position(self, ticks):
        """A Goblin Barrel played ``ticks`` ago at our left tower; we hold the whole answer."""
        order = ("Log", "IceSpirits", "Skeletons", "HogRider", "Knight", "Cannon", "Fireball", "Musketeer")
        env = _env.CrsimEnv(decks=(order, C.COUNTER_DECKS["cb_bait"][0]), opponent=_env.NoopPolicy(), agent_team=0)
        for seed in range(200):
            env.reset(seed=seed)
            if {"Log", "IceSpirits", "Skeletons", "HogRider"} == {
                    H.card_key(c) for c in env.bridge.get_hand(0)}:
                break
        else:
            self.fail("no such hand")
        b = env.bridge.battle
        for _ in range(60):
            env.step(0)                                        # to about 10 elixir
        DH._spawn(b, 1, "GoblinBarrel", *BARREL_XY)
        b.plays.append((b.time_ms, 1, "GoblinBarrel", *BARREL_XY))
        obs = env._encode(env.bridge.snapshot(), 0)
        for _ in range(ticks // env.frame_skip):
            obs = env.step(0)[0]
        return env, obs

    def options(self, spec, ticks=40):
        env, obs = self.position(ticks)
        p = D.make_player("lookahead:" + spec)
        p.reset(0)
        ctx = env._contexts[0]
        p.expert._track(ctx)
        view = B.View(obs, obs["action_mask"], ctx)
        opts = D.build_options(p.expert, obs, ctx, view, p.cfg)
        return env, obs, ctx, p, DH.extra_options(opts, view, p.expert, p.cfg)

    def test_a_barrel_in_the_air_is_answered_in_time(self):
        env, obs, ctx, p, opts = self.options("incoming=1")
        self.assertGreaterEqual(sum(o.card == "Log" for o in opts), 3)
        pairs = [o for o in opts if o.then]
        self.assertEqual([{o.card, o.partner} for o in pairs], [{"IceSpirits", "Skeletons"}])
        D.add_lookahead(env, 0, p.expert, opts, 120, 0, delay_ticks=5)
        hurt = {o.key: o.outcome["our_tower_damage"] for o in opts}
        logs = [hurt[o.key] for o in opts if o.card == "Log"]
        self.assertEqual(min(logs), 0)
        self.assertGreater(hurt[(0, None)], 300)
        self.assertLess(hurt[pairs[0].key], hurt[(0, None)])

    def test_both_cards_of_a_pair_are_played(self):
        env, obs, ctx, p, opts = self.options("incoming=1")
        pair = next(o for o in opts if o.then)
        p._decide = lambda obs, ctx: pair
        played = []
        for _ in range(4):
            a = p.act(obs, obs["action_mask"], ctx)
            played.append(a)
            obs = env.step(a)[0]
        self.assertEqual(played, [0, pair.action, pair.then, 0])

    def test_hog_is_offered_in_both_lanes_beside_waiting(self):
        _, _, _, _, opts = self.options("horizon=60", ticks=0)
        self.assertEqual({o.x < B.W / 2 for o in opts if o.card == "HogRider"}, {True, False})
        self.assertEqual(opts[0].action, 0)

    def test_middle_spots_come_before_the_back(self):
        _, _, _, _, opts = self.options("spots=1", ticks=0)
        for card in ("IceSpirits", "Skeletons"):
            mine = sorted((o for o in opts if o.card == card), key=lambda o: -o.prior)
            self.assertGreaterEqual(len(mine), 4)
            self.assertGreater(mine[0].y, 8000)


class LastTest(unittest.TestCase):
    def test_the_last_elixir_is_dearer(self):
        from crsim.rl.decision_hold import last_cost
        self.assertEqual(last_cost(4, 10, 5), 0)                 # we keep more than they have
        self.assertEqual(last_cost(4, 4, 0), 0)                  # they have nothing
        self.assertGreater(last_cost(4, 4, 6), last_cost(4, 6, 6))
        self.assertGreater(last_cost(4, 5, 6), 4 * last_cost(1, 5, 6))
        self.assertGreater(last_cost(4, 5, 6), last_cost(4, 5, 3))


if __name__ == "__main__":
    unittest.main()
