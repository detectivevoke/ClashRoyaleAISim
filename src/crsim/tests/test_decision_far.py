"""An opponent that punishes (opponent_sharp), both sides playing on (decision_far), bots that punish (sharp=1)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from crsim import env as E  # noqa: E402
from crsim.rl import decision as D  # noqa: E402
from crsim.rl import decision_far as F  # noqa: E402
from crsim.rl import opponent_sharp as OS  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hard as HB  # noqa: E402
from crsim.seeding import rng  # noqa: E402

HOG = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log")
BAIT = ("GoblinBarrel", "Princess", "GoblinGang", "Knight", "InfernoTower", "IceSpirits", "Rocket", "Log")


class _Idle(E.Policy):
    name = "idle"

    def act(self, obs, mask, ctx):
        return 0


class FarTest(unittest.TestCase):
    def setUp(self):
        self.env = E.CrsimEnv(decks=(HOG, BAIT), opponent=None, agent_team=0, max_ticks=7200)
        self.env.reset(seed=3)
        S._advance(self.env.bridge, None, 120)             # nobody has played
        self.fork = self.env.bridge.fork()
        self.battle = self.fork.battle

    def foe(self, hand, elixir):
        model = S.determinise(self.fork, 0, None, rng(1), S.SearchConfig(opponent="sharp"))
        model.hand, model.elixir, model.greed = list(hand), elixir, 0.8
        return model

    def test_it_rockets_a_musketeer_beside_her_tower(self):
        self.battle._spawn(0, "Musketeer", 3500, 8500, level=11)
        found = OS.snipe(self.battle, 0, ["Rocket", "Log", "Knight"])
        self.assertEqual(found[1], "Rocket")
        self.assertGreater(found[0], 0.8)
        S._advance(self.fork, self.foe(("Rocket", "Log", "InfernoTower", "IceSpirits"), 7.0), 60)
        self.assertIn("Rocket", [p[2] for p in self.battle.plays if p[1] == 1])

    def test_not_one_in_the_open_alone(self):
        self.battle._spawn(0, "Skeletons", 9000, 12500, level=11)
        self.assertLess(OS.snipe(self.battle, 0, ["Rocket"])[0], 0.5)

    def test_it_attacks_when_we_are_broke(self):
        for ours, attacks in ((1.0, True), (8.0, False)):
            fork = self.env.bridge.fork()
            fork.battle.sides[0].elixir = int(ours * 10000)
            model = self.foe(("GoblinBarrel", "Log", "InfernoTower", "IceSpirits"), 6.0)
            model.last_tick = fork.battle.tick
            model.fuses = [99.0] * 8                       # it would spend nothing of its own accord
            S._advance(fork, model, 10)
            self.assertEqual("GoblinBarrel" in [p[2] for p in fork.battle.plays if p[1] == 1], attacks)

    def test_the_calm_one_only_snipes_and_punishes(self):
        def after(purse, *troops):
            fork = self.env.bridge.fork()
            fork.battle.sides[0].elixir = int(purse * 10000)
            for x, y in troops:
                fork.battle._spawn(0, "Musketeer", x, y, level=11)
            model = S.determinise(fork, 0, None, rng(1), S.SearchConfig(opponent="snipe"))
            model.hand, model.elixir = ["GoblinBarrel", "Rocket", "InfernoTower", "Log"], 6.5
            S._advance(fork, model, 25)
            return [p[2] for p in fork.battle.plays if p[1] == 1]
        self.assertEqual(after(8.0), [])
        self.assertEqual(after(1.0), ["GoblinBarrel"])
        self.assertEqual(after(8.0, (3500, 8500)), ["Rocket"])

    def test_a_bot_with_a_lead_has_the_higher_levels(self):
        from crsim.rl import az_loop as L
        bot = HB.make("hard_bait:sharp=1+lead=2+horizon=60+guesses=1")
        for team in (0, 1):
            decks = (HOG, HB.BAIT) if team == 0 else (HB.BAIT, HOG)
            _, _, env = L.play_game(_Idle(), bot, 4, team, decks, max_ticks=400)
            self.assertEqual({u.level for u in env.bridge.battle.units if u.side != team and u.kind == "troop"} - {13}, set())

    def test_our_side_sends_the_hog_when_it_can_pay(self):
        for purse, sent in ((8.0, True), (4.5, False)):
            fork = self.env.bridge.fork()
            side = fork.battle.sides[0]
            names = [c.name for c in side.deck]
            hand = [names.index(n) for n in ("HogRider", "Knight", "Cannon", "Log")]
            side.hand.slots[:] = hand
            side.hand.queue[:] = [k for k in range(8) if k not in hand]
            side.elixir = int(purse * 10000)
            model = self.foe(("Log",), 6.0)
            S._advance(fork, F.both(model, 0), 10)
            hogs = [u for u in fork.battle.units if u.side == 0 and u.card == "HogRider"]
            self.assertEqual(bool(hogs), sent)

    def test_the_mix(self):
        self.assertAlmostEqual(F.mixed(0.3, [0.3, 0.3], 0.5), 0.3)
        self.assertLess(F.mixed(0.3, [-0.5], 0.5), 0.3)
        rows = [(i, i == 5, i == 4, 1.0 - i / 10, 0.0) for i in range(6)]
        self.assertEqual(F.chosen(rows, 2), [0, 1, 5, 4])
        with self.assertRaises(ValueError):
            D.config_from_spec("horizon=60,far=40")

    def test_the_bot_punishes(self):
        bot = HB.make("hard_bait:sharp=1+horizon=60+guesses=1")
        self.assertEqual(bot.sharp, 1)
        env = E.CrsimEnv(decks=(HOG, HB.BAIT), opponent=bot, agent_team=0)
        env.reset(seed=4)
        for _ in range(200):
            env.step(0)
        self.assertTrue([p for p in env.bridge.battle.plays if p[1] == 1])


if __name__ == "__main__":
    unittest.main()
