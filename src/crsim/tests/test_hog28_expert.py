"""The 2.8 Hog expert (crsim.rl.experts): damage calculator, expert policy, counter bots, demos.

Run from src/crsim/tests: ``python -m unittest test_hog28_expert``.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import combat as _combat  # noqa: E402
from crsim.bridge import Bridge  # noqa: E402
from crsim.card_data_all import PROJECTILES  # noqa: E402
from crsim.rl.experts import calc as C  # noqa: E402
import copy  # noqa: E402

import numpy as np  # noqa: E402

from crsim import env as _env  # noqa: E402
from crsim.rl import bots as B  # noqa: E402
from crsim.rl.experts import hog28 as H  # noqa: E402
from crsim.rl.experts.counters import COUNTER_BOT_NAMES, COUNTER_DECKS  # noqa: E402
from crsim.rl.experts.demos import collect_demos  # noqa: E402


def _cast_on(spell, target, level=11, target_level=11):
    """Independent engine measurement: hit-point loss of a fresh ``target`` body."""
    deck = ("HogRider", "Knight", "Musketeer", "Cannon", "Skeletons", "IceSpirits", "Fireball", "Log")
    br = Bridge(decks=(deck, deck), levels=(level, target_level), seed=11, start_cooldown=False)
    b = br.battle
    br.set_hand(0, [spell, "HogRider", "Knight", "Musketeer"])
    card = br.get_hand(0)[0]
    k = len(b.units)
    b._spawn(1, target, 9000, 20000, level=target_level)
    victim = b.units[k]
    hp0 = victim.hp.hit_points
    b.sides[0].elixir = 100000
    y = victim.entity.y - (1500 if spell == "Log" else 0)
    assert b.play_card(0, card, victim.entity.x, y)
    for _ in range(100):
        b.step()
    return hp0, hp0 - max(victim.hp.hit_points, 0)


class CalculatorTest(unittest.TestCase):
    def test_engine_numbers_match_an_independent_cast(self):
        hp, dealt = _cast_on("Fireball", "Witch")
        self.assertEqual(hp, C.ENGINE.unit_hp("Witch"))
        self.assertEqual(dealt, C.ENGINE.spell_damage("Fireball"))
        hp, dealt = _cast_on("Fireball", "Knight", level=13)
        self.assertEqual(dealt, C.ENGINE.spell_damage("Fireball", 13))
        self.assertEqual(C.ENGINE.spell_damage("Fireball", 11), 688)        # the live game's 688
        self.assertEqual(C.ENGINE.spell_damage("Fireball", 13), 831)

    def test_crown_tower_reduction(self):
        dmg = C.ENGINE.spell_damage("Fireball")
        pct = PROJECTILES["FireballSpell"]["crown_tower_damage_percent"]        # -77
        self.assertEqual(C.ENGINE.spell_tower_damage("Fireball"), _combat.crown_tower_damage(pct, dmg))
        self.assertEqual(C.ENGINE.spell_tower_damage("Fireball"), 159)       # live game: 159
        self.assertEqual(C.Calc("real").spell_tower_damage("Log"), 35)
        self.assertEqual(C.ENGINE.tower_hp(11), 3052)
        # Fireballs alone to take a full level-11 princess tower.
        self.assertEqual(C.ENGINE.spell_hits_to_kill("Fireball", tower=True), 20)
        self.assertTrue(C.ENGINE.finishes_tower("Fireball", 150))
        self.assertFalse(C.ENGINE.finishes_tower("Fireball", 160))

    def test_fireball_log_kills_witch_and_wizard_in_both_sources(self):
        for calc in (C.ENGINE, C.Calc("real")):
            for row in ("Witch", "Wizard", "Musketeer"):
                self.assertTrue(calc.kills(("Fireball", "Log"), row), (calc.source, row))
                self.assertEqual(calc.cheapest_kill(calc.unit_hp(row), ("Fireball", "Log")),
                                 (6, ("Fireball", "Log")))
            # Fireball alone leaves a Witch (839) and a Musketeer (720/721) alive.
            self.assertFalse(calc.kills(("Fireball",), "Witch"))
            self.assertFalse(calc.kills(("Fireball",), "Musketeer"))
            # Log alone clears the swarms it is for.
            for row in ("Skeleton", "Goblin", "SpearGoblin", "Princess"):
                self.assertTrue(calc.kills(("Log",), row), (calc.source, row))

    def test_engine_vs_live_game_pins(self):
        real = C.Calc("real")
        for spell, (ed, et, rd, rt) in C.ENGINE_VS_REAL.items():
            self.assertEqual((C.ENGINE.spell_damage(spell), C.ENGINE.spell_tower_damage(spell)),
                             (ed, et), spell)
            self.assertEqual((real.spell_damage(spell), real.spell_tower_damage(spell)), (rd, rt), spell)
        # Since the card-data merge the engine's spells equal the live game's at 11
        # (it was Log 614/123, Arrows tower 93, Zap tower 58 before).
        for spell, pair in C.ENGINE_EQUALS_REAL.items():
            self.assertEqual((C.ENGINE.spell_damage(spell), C.ENGINE.spell_tower_damage(spell)),
                             pair, spell)
            self.assertEqual((real.spell_damage(spell), real.spell_tower_damage(spell)), pair, spell)

    def test_hits_to_kill(self):
        self.assertEqual(C.hits_to_kill(100, 250), 3)
        self.assertEqual(C.hits_to_kill(100, 200), 2)
        self.assertEqual(C.hits_to_kill(0, 1), float("inf"))
        self.assertEqual(C.hits_to_kill(5, 0), 0)
        # Log kills a level-11 Goblin in one hit; Zap does not (202 hp > 192).
        self.assertEqual(C.ENGINE.spell_hits_to_kill("Log", "Goblin"), 1)
        self.assertEqual(C.ENGINE.spell_hits_to_kill("Zap", "Goblin"), 2)

    def test_canonical_names(self):
        self.assertEqual(C.canon("FireballSpell"), "Fireball")
        self.assertEqual(C.canon("LogProjectileRolling"), "Log")
        self.assertEqual(C.ENGINE.spell_damage("FireballSpell"), C.ENGINE.spell_damage("Fireball"))


def _bridge(decks):
    return Bridge(decks=decks, seed=3, start_cooldown=False)


def _play(br, team, card, x, y):
    if card not in br.get_hand(team):
        others = [m.name for m in br.battle.sides[team].deck if m.name != card][:3]
        assert br.set_hand(team, [card] + others), card
    br.battle.sides[team].elixir = 100000
    assert br.battle.play_card(team, card, x, y), card


def _steps(b, n):
    for _ in range(n):
        b.step()


class PlaybookNumbersTest(unittest.TestCase):
    """The mechanics docs/HOG28_PLAYBOOK.md relies on, measured in the sim."""

    def test_ice_spirit_freeze_resets_the_inferno(self):
        dealt = {}
        for freeze in (False, True):
            br = _bridge((H.HOG_DECK, ("InfernoTower", "MiniPekka", "Tesla", "Golem", "MinionHorde",
                                       "GoblinGang", "SkeletonArmy", "Zap")))
            b = br.battle
            _play(br, 1, "InfernoTower", 9000, 21000)
            k = len(b.units)
            b._spawn(0, "Golem", 9000, 18500, level=11)
            golem = b.units[k]
            _steps(b, 80)                       # the Inferno locks on and ramps
            hp = golem.hp.hit_points
            if freeze:                          # the spirits' freeze, next to the Inferno
                b._spawn(0, "IceSpirits", 9500, 20000, level=11)
            _steps(b, 60)
            dealt[freeze] = hp - golem.hp.hit_points
        self.assertEqual(dealt[False], 3602)
        self.assertEqual(dealt[True], 1926)     # paused, then back at the first stage

    def _hog_tower_damage(self, cannon, pig=False):
        br = _bridge((H.HOG_DECK, H.HOG_DECK))
        b = br.battle
        if cannon is not None:
            _play(br, 0, "Cannon", *cannon)
        _steps(b, 20)
        _play(br, 1, "HogRider", 3500, 17500)
        if pig:
            _steps(b, 5)
            _play(br, 1, "Skeletons", 3500, 18700)
        tower = next(u for u in b.units if u.side == 0 and u.kind == "princess" and u.slot == "left")
        hp = tower.hp.hit_points
        _steps(b, 200)
        return hp - tower.hp.hit_points

    def test_cannon_pull_and_pig_push(self):
        self.assertEqual(self._hog_tower_damage(None), 1268)
        self.assertEqual(self._hog_tower_damage((8000, 10500)), 0)          # centre spot
        self.assertEqual(self._hog_tower_damage((6500, 12000)), 0)          # 4-3 tile
        self.assertEqual(self._hog_tower_damage((6500, 12000), pig=True), 641)
        self.assertEqual(self._hog_tower_damage((8000, 10500), pig=True), 0)

    def test_skeletons_and_tower_kill_a_mini_pekka(self):
        out = {}
        for skel in (False, True):
            br = _bridge((("InfernoTower", "MiniPekka", "Tesla", "Golem", "MinionHorde", "GoblinGang",
                           "SkeletonArmy", "Zap"), H.HOG_DECK))
            b = br.battle
            _play(br, 0, "MiniPekka", 3500, 15000)
            tower = next(u for u in b.units if u.side == 1 and u.kind == "princess" and u.slot == "left")
            hp = tower.hp.hit_points
            _steps(b, 40)
            if skel:
                _play(br, 1, "Skeletons", 3500, 20500)
            _steps(b, 300)
            out[skel] = hp - tower.hp.hit_points
        self.assertEqual(out[False], 3052)      # alone it takes the tower
        self.assertEqual(out[True], 755)        # three Skeletons in front: one hit, then it dies


class ExpertTest(unittest.TestCase):
    def test_registered_and_deterministic(self):
        for name in ("hog28", "hog28_strong") + COUNTER_BOT_NAMES:
            self.assertTrue(B.is_bot_spec(name))
            self.assertIsInstance(B.make_bot(name), _env.Policy)
        runs = []
        for _ in range(2):
            p = B.make_bot("hog28")
            r = B.play_match(p, "mixed", seed=4, max_ticks=1600)
            runs.append((r, [e[:3] for e in p.events]))
        self.assertEqual(runs[0], runs[1])
        self.assertGreater(len(runs[0][1]), 5)

    def test_strong_mode_is_deterministic_and_legal(self):
        runs = []
        for _ in range(2):
            p = H.Hog28Expert(mode="strong", horizon=40)
            r = B.play_match(p, "cb_minipekka", seed=2, max_ticks=1000)
            runs.append((r, [e[:3] for e in p.events]))
            self.assertGreater(len(p.search_ms), 0)
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0][0]["illegal"], (0, 0))

    def test_legal_full_game_smoke(self):
        # strict=True inside play_match raises on any masked-out action.
        p = B.make_bot("hog28")
        r = B.play_match(p, "cb_bait", seed=1)
        self.assertEqual(r["illegal"], (0, 0))
        self.assertIn(r["outcome"], (-1, 0, 1))
        self.assertGreater(r["plays"][0], 20)
        tags = {e[1] for e in p.events}
        self.assertTrue(any(t.startswith("hog_") for t in tags), tags)
        # The tracker saw the bait deck through the public play log only.
        self.assertTrue(set(p.tracker.seen()) <= {H.card_key(c) for c in COUNTER_DECKS["cb_bait"][0]})

    def test_log_is_played_on_our_own_half(self):
        """The Log deploys on its own half (real game; deploy_mask.SPELL_OWN_SIDE) and
        rolls into theirs: hog28 never aims one into the enemy half."""
        logs = 0
        for seed, opp in ((1, "cb_bait"), (2, "cb_swarm")):
            env = _env.CrsimEnv(decks=(H.HOG_DECK, B.make_bot(opp).deck), opponent=B.make_bot(opp),
                                strict=True, agent_team=1)
            obs, _ = env.reset(seed=seed)
            ex = H.Hog28Expert()
            ex.reset(0)
            for _ in range(1400):
                obs, _, term, trunc, _ = env.step(ex.act(obs, obs["action_mask"], env._contexts[1]))
                if term or trunc:
                    break
            for _, side, card, x, y in [p[:5] for p in env.bridge.battle.plays]:
                if side == 1 and H.card_key(card) == "Log":
                    logs += 1
                    self.assertGreaterEqual(y, 16000, "team 1's own half is y >= 16000")
        self.assertGreater(logs, 3)

    def test_no_hidden_information(self):
        """Changing the opponent's hidden hand and elixir changes no decision.

        At each checked step the expert decides twice on forks of the same board,
        one with the opponent's elixir flipped (0 <-> 10) and its hand swapped for
        the four cards it does not hold. Every check is done with the Hog (the
        elixir-sensitive card) in a playable hand. A variant that reads the true
        opponent elixir fails this test (checked by hand while writing it).
        """
        for mode, every in (("cheap", 1), ("strong", 4)):
            expert = H.Hog28Expert(mode=mode, horizon=30)
            env = _env.CrsimEnv(opponent=B.make_bot("cb_splash"), strict=True, agent_team=0)
            obs, _ = env.reset(seed=9)
            expert.reset(1)
            ctx = env._contexts[0]
            compared = differs = 0
            for step in range(700):
                hog_ready = any(H.card_key(_env.CARD_VOCAB[int(c)]) == "HogRider"
                                for c in obs["hand"][:4]) and obs["action_mask"][1:].any()
                if hog_ready and step % every == 0:
                    acts = []
                    for perturb in (False, True):
                        fake = copy.copy(env)
                        fake.bridge = env.bridge.fork()
                        if perturb:
                            side = fake.bridge.battle.sides[1]
                            side.elixir = 0 if side.elixir > 50000 else 100000
                            deck = [m.name for m in side.deck]
                            hand = [c for c in deck if c not in fake.bridge.get_hand(1)][:4]
                            self.assertTrue(fake.bridge.set_hand(1, hand))
                        fctx = copy.copy(ctx)
                        fctx._env = fake
                        e = copy.deepcopy(expert)
                        e.tracker = None
                        acts.append(e.act(obs, obs["action_mask"], fctx))
                    compared += 1
                    differs += acts[0] != acts[1]
                a = expert.act(obs, obs["action_mask"], ctx)
                obs, _, term, trunc, _ = env.step(a)
                if term or trunc:
                    break
            self.assertEqual(differs, 0, mode)
            self.assertGreater(compared, 10, mode)

    def test_counter_bots_react_late_like_a_player(self):
        """cb_* see the board 0.7 s (3 env steps) late but act on the current mask."""
        from crsim.rl.experts.counters import ReactionDelay

        class Rec(_env.Policy):
            def __init__(self):
                self.seen = []

            def act(self, obs, mask, ctx):
                self.seen.append((obs["units"].copy(), obs["scalars"].copy(), mask is not None))
                return 0

        rec = Rec()
        p = ReactionDelay(rec, 0.7)
        self.assertEqual(p.steps, 3)
        env = _env.CrsimEnv(opponent="random", agent_team=0)
        obs, _ = env.reset(seed=1)
        boards, scalars = [], []
        for _ in range(12):
            p.act(obs, obs["action_mask"], env._contexts[0])
            boards.append(obs["units"].copy())
            scalars.append(obs["scalars"].copy())
            obs, *_ = env.step(0)
        for i in range(3, 12):
            self.assertTrue(np.array_equal(rec.seen[i][0], boards[i - 3]))    # the old board
            self.assertTrue(np.array_equal(rec.seen[i][1], scalars[i]))       # current elixir/clock
        self.assertEqual(B.make_bot("cb_splash").steps, 3)
        self.assertNotIsInstance(B.make_bot("cb_splash@0"), ReactionDelay)

    def test_counter_bots_play_their_counters(self):
        for name in ("cb_building", "cb_minipekka"):
            bot = B.make_bot(name)
            env = _env.CrsimEnv(decks=(H.HOG_DECK, bot.deck), opponent=bot, strict=True, agent_team=0)
            env.reset(seed=3)
            hog = H.Hog28Expert()
            hog.reset(0)
            obs = env._encode(env.bridge.snapshot(), 0)
            for _ in range(500):
                obs, _, term, trunc, _ = env.step(hog.act(obs, obs["action_mask"], env._contexts[0]))
                if term or trunc:
                    break
            played = {c for _, side, c, _, _ in env.bridge.battle.plays if side == 1}
            self.assertTrue(played & set(COUNTER_DECKS[name][1]), (name, played))
            self.assertTrue(played <= set(bot.deck), (name, played))


class DemoTest(unittest.TestCase):
    def test_demo_arrays_line_up_with_the_env(self):
        d = collect_demos(2, seed=5, opponents=("mixed", "cb_swarm"),
                          env_kwargs={"max_ticks": 900})
        n = len(d["action"])
        self.assertGreater(n, 100)
        for k in ("feat", "cards", "mask", "slot", "tile", "slot_mask", "game", "tick"):
            self.assertEqual(len(d[k]), n, k)
        n_tiles = (d["mask"].shape[1] - 1) // _env.SLOTS
        played = d["action"] > 0
        self.assertGreater(played.sum(), 5)
        self.assertTrue(np.all(d["mask"][np.arange(n), d["action"]] == 1))
        self.assertTrue(np.all(d["action"][played] == 1 + d["slot"][played] * n_tiles + d["tile"][played]))
        self.assertTrue(np.all(d["slot"][~played] == -1))
        self.assertTrue(np.all(d["slot_mask"][played, d["slot"][played]] == 1))
        self.assertEqual(list(d["game_opponent"]), ["mixed", "cb_swarm"])
        again = collect_demos(1, seed=5, opponents=("mixed",), env_kwargs={"max_ticks": 900})
        m = len(again["action"])
        self.assertTrue(np.array_equal(again["action"], d["action"][:m]))


if __name__ == "__main__":
    unittest.main()
