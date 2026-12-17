"""``hard_any`` (crsim.rl.experts.hard_any): every deck. From src/crsim/tests: python -m unittest test_hard_any"""

import json
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl import search as S  # noqa: E402
from crsim.rl.experts import hard as HB  # noqa: E402
from crsim.rl.experts import hard_any as HA  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402

GOLEM = ("Golem", "DarkWitch", "BabyDragon", "Tornado", "Lightning", "MegaMinion", "BarbLog", "Elixir Collector")


def decks():
    out = []
    for name in ("pro_decks", "ladder_decks"):
        with open(os.path.join(os.path.dirname(S.__file__), "data", name + ".json"), encoding="utf8") as f:
            out += [tuple(d["cards"]) for d in json.load(f)["decks"]]
    return sorted(set(out))


def board(deck, hand, elixir=10, steps=24):
    """hard_any (side 1) holding the cards ``hand`` of its deck; nobody has played."""
    bot = HB.make("hard_any", deck=deck)
    env = _env.CrsimEnv(decks=(H.HOG_DECK, deck), agent_team=0, strict=True)
    env.reset(seed=3)
    for _ in range(steps):
        env.step(0)
    side = env.bridge.battle.sides[1]
    side.hand.slots[:] = hand
    side.hand.queue[:] = [k for k in range(8) if k not in hand]
    side.elixir = elixir * 10000
    env._last_masks.clear()
    ctx = env._contexts[1]
    obs = env._encode(env.bridge.snapshot(), 1)
    bot.watch(ctx)
    return bot, env, ctx, obs


class HardAnyTest(unittest.TestCase):
    def test_roles_come_from_the_card_data(self):
        for want, cards in {"tank": ("Golem", "Giant", "LavaHound", "ElectroGiant", "RoyalGiant"),
                            "runner": ("HogRider", "RoyalHogs", "BattleRam", "RamRider", "Balloon", "Wallbreakers"),
                            "burrow": ("Miner", "GoblinDrill"), "summon": ("Graveyard", "GoblinBarrel"),
                            "siege": ("Xbow", "Mortar"), "wall": ("Cannon", "Tesla", "InfernoTower", "Tombstone"),
                            "pump": ("Elixir Collector",), "boost": ("Rage", "Clone"), "stop": ("Freeze", "Tornado"),
                            "mirror": ("Mirror",), "spell": ("Log", "Poison", "Rocket"),
                            "troop": ("Knight", "Witch", "IceGolemite", "MegaKnight", "Heal")}.items():
            for card in cards:
                self.assertEqual(HA.role(card), want, card)

    def test_every_deck_has_legal_options_for_its_attack(self):
        for deck in decks():
            for hand in ((0, 1, 2, 3), (4, 5, 6, 7)):
                bot, _, ctx, obs = board(deck, hand)
                view = B.View(obs, obs["action_mask"], ctx)
                bot._fit = {}
                got = bot.options(view, "full")
                self.assertTrue(all(obs["action_mask"][o.action] for o in got), deck)
                offered = {o.card for o in got}
                for s in view.playable:
                    key = H.card_key(s.info.row)
                    if HA.role(key) in ("tank", "runner", "burrow", "summon", "siege", "pump", "troop"):
                        self.assertIn(key, offered, deck)

    def test_no_hidden_information(self):
        bot, env, ctx, obs = board(GOLEM, (0, 1, 2, 3))

        def choice():
            bot.rng = HB._seeded_rng(9)
            best = bot.decide(obs, obs["action_mask"], ctx)
            return [(o.action, o.wait, o.then, o.value) for o in [best] + bot.log[-1][2]]
        base = choice()
        them = env.bridge.battle.sides[0]
        them.elixir = 0
        them.hand.slots[:], them.hand.queue[:4] = list(them.hand.queue[:4]), list(them.hand.slots)
        self.assertEqual(base, choice())

    def test_full_elixir_is_spent(self):
        for deck in decks()[::25]:
            bot, _, ctx, obs = board(deck, (0, 1, 2, 3))
            bot.rng = HB._seeded_rng(9)
            if bot.options_for(obs, ctx):
                self.assertTrue(bot.decide(obs, obs["action_mask"], ctx).action, deck)

    def test_names(self):
        bot = HB.make("hard_any:horizon=80+bonus=0.5", deck=GOLEM)
        self.assertEqual((bot.deck, bot.horizon, bot.first, bot.guesses, bot.bonus), (GOLEM, 80, 50, 1, 0.5))
        with self.assertRaises(ValueError):
            HB.make("hard_any")
        for name in HB.BOTS:                            # the tuned two are still plain HardBots
            self.assertIs(type(HB.make(name)), HB.HardBot)


if __name__ == "__main__":
    unittest.main()
