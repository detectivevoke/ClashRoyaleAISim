"""Per-episode match setups for training (``crsim.rl.decks``) and the env's evolution
observation (docs/ENV.md "Match setups" and "Evolution readiness").

    cd src\\crsim\\tests && python -m unittest test_rl_decks
"""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from crsim import env as _env  # noqa: E402
from crsim import tower_troops as _tt  # noqa: E402
from crsim.battle import HOG_CYCLE_2_8, Battle  # noqa: E402
from crsim.evolution import EVOLUTION_SLOT, HERO_SLOT, evolved_spell  # noqa: E402
from crsim.rl import decks as D  # noqa: E402
from crsim.rl.obs import BridgeEncoder, hud_evo, pack  # noqa: E402
from crsim.rl.vec_env import SubprocVecEnv, SyncVecEnv, masked_random_actions  # noqa: E402

KNIGHT, SKELETON = HOG_CYCLE_2_8.index("Knight"), HOG_CYCLE_2_8.index("Skeleton")
EVO_FLAGS = tuple(EVOLUTION_SLOT if i in (KNIGHT, SKELETON) else 0
                  for i in range(len(HOG_CYCLE_2_8)))
UF = {name: i for i, name in enumerate(_env.UNIT_FEATURES)}
HF = {name: i for i, name in enumerate(_env.HAND_FEATURES)}
SF = {name: i for i, name in enumerate(_env.SCALAR_FEATURES)}


def _plays(card):
    """Whether ``Battle.play_card`` accepts ``card`` on its first strict landing tile."""
    battle = Battle(decks=((card, "Knight"), HOG_CYCLE_2_8))
    battle.sides[0].elixir = 100000
    if card == "Mirror":   # it repeats the last card: play one first
        battle.play_card(0, "Knight", 9000, 10000)
        battle.step()
        battle.sides[0].elixir = 100000
    placed = "Knight" if card == "Mirror" else card
    tiles = np.flatnonzero(_env.landing_tiles(battle, 0, placed))
    if tiles.size == 0:
        return False
    tile = int(tiles[tiles.size // 2])
    return battle.play_card(0, card, (tile % 18) * 1000 + 500, (tile // 18) * 1000 + 500)


class MetaDeckTest(unittest.TestCase):
    def test_thirty_one_legal_meta_decks_with_source_and_date(self):
        # 30 current-meta decks plus the "Hog 2.8 Cycle" preset the RL agent plays.
        self.assertEqual(len(D.META_DECKS), 31)
        self.assertEqual(len({d.name for d in D.META_DECKS}), 31)
        for deck in D.META_DECKS:
            D.check_deck(deck.cards, deck.evolutions)
            self.assertTrue(deck.source)
            self.assertRegex(deck.date, r"^\d{4}-\d{2}-\d{2}$")
            for card in deck.evolutions:
                self.assertIsNotNone(evolved_spell(card), card)
        self.assertGreaterEqual(sum(1 for d in D.META_DECKS if len(d.evolutions) == 2), 25)

    def test_hog_28_preset_is_the_engine_default_deck(self):
        from crsim.card_aliases import same_card
        from crsim.card_data_all import cost
        deck = D.HOG_28
        self.assertEqual(deck.name, "Hog 2.8 Cycle")
        self.assertEqual(len(deck.cards), 8)
        self.assertAlmostEqual(sum(cost(c) for c in deck.cards) / 8.0, 2.75)
        for row in HOG_CYCLE_2_8:
            self.assertTrue(any(same_card(row, c) for c in deck.cards), row)

    def test_every_pool_card_plays(self):
        cards = sorted(set(D.CATALOGUE) | {c for d in D.META_DECKS for c in d.cards})
        refused = [card for card in cards if not _plays(card)]
        self.assertEqual(refused, [])
        self.assertTrue(set(c for d in D.META_DECKS for c in d.cards) <= set(D.CATALOGUE))

    def test_deck_rules(self):
        deck = D.META_DECKS[0]
        with self.assertRaises(ValueError):
            D.check_deck(deck.cards[:7])
        with self.assertRaises(ValueError):
            D.check_deck(deck.cards, deck.cards[:3])           # three evolutions
        with self.assertRaises(ValueError):
            D.check_deck(deck.cards, ("Fireball",))            # no live evolution
        champs = ("ArcherQueen", "GoldenKnight", "Monk")
        with self.assertRaises(ValueError):
            D.check_deck(champs + deck.cards[3:])              # three champions
        two = ("ArcherQueen", "GoldenKnight") + deck.cards[2:]
        D.check_deck(two, (two[5],))
        with self.assertRaises(ValueError):                    # Evo + Hero + Wild only
            D.check_deck(two, (two[5], two[4]))


class RandomDeckTest(unittest.TestCase):
    def test_random_decks_are_legal_varied_and_seeded(self):
        counts = [0, 0, 0]
        seen = set()
        for seed in range(300):
            cards, evolutions = D.random_deck(np.random.default_rng(seed))
            D.check_deck(cards, evolutions)
            self.assertTrue(set(cards) <= set(D.CATALOGUE))
            counts[len(evolutions)] += 1
            seen.update(cards)
            self.assertEqual((cards, evolutions), D.random_deck(np.random.default_rng(seed)))
        self.assertTrue(all(counts), counts)
        self.assertGreater(len(seen), 0.9 * len(D.CATALOGUE))


class SamplerTest(unittest.TestCase):
    FIXED = ((HOG_CYCLE_2_8, HOG_CYCLE_2_8), None, None, (11, 11), None, None, None)

    def _sample(self, sampler, seed, team=0):
        return sampler.sample(np.random.default_rng(seed), team, self.FIXED)

    def test_seeded_and_independent_sides(self):
        sampler = D.EpisodeSampler(decks="meta")
        a, b = self._sample(sampler, 5), self._sample(sampler, 5)
        self.assertEqual(a, b)
        differ = sum(self._sample(sampler, s).deck_names[0]
                     != self._sample(sampler, s).deck_names[1] for s in range(40))
        self.assertGreater(differ, 30)
        for seed in range(40):
            setup = self._sample(sampler, seed)
            by_name = {d.name: d for d in D.META_DECKS}
            for team in (0, 1):
                deck = by_name[setup.deck_names[team]]
                self.assertEqual(setup.decks[team], deck.cards)
                self.assertEqual(setup.slot_flags[team], D.slot_flags(deck.cards, deck.evolutions))

    def test_opponent_pool_and_no_evolutions(self):
        sampler = D.EpisodeSampler(decks="meta", opponent_decks="random", evolutions=False)
        for seed in range(20):
            setup = self._sample(sampler, seed, team=1)
            self.assertNotEqual(setup.deck_names[1], "random")   # the learner is team 1
            self.assertEqual(setup.deck_names[0], "random")
            self.assertFalse(any(any(f) for f in setup.slot_flags))

    def test_fixed_keeps_the_env_setup(self):
        setup = self._sample(D.EpisodeSampler(decks="fixed", levels="fixed",
                                              tower_troops="fixed"), 1)
        self.assertEqual(setup.decks, (HOG_CYCLE_2_8, HOG_CYCLE_2_8))
        self.assertIsNone(setup.levels)
        self.assertIsNone(setup.tower_troops)
        self.assertEqual(setup.king_levels, (11, 11))

    def test_tournament_levels(self):
        setup = self._sample(D.EpisodeSampler(levels="tournament", tower_troops="random"), 3)
        self.assertEqual(setup.levels, (11, 11))
        self.assertEqual(setup.king_levels, (11, 11))
        self.assertEqual(setup.tower_levels, (11, 11))
        self.assertIsNone(setup.card_levels)

    def test_ladder_levels_and_tower_troops(self):
        sampler = D.EpisodeSampler(levels="ladder", tower_troops="random")
        kings, troops = set(), set()
        for seed in range(200):
            setup = self._sample(sampler, seed)
            k0, k1 = setup.king_levels
            self.assertLessEqual(abs(k0 - k1), 1)
            kings.update(setup.king_levels)
            for team in (0, 1):
                troop = _tt.tower_troop(setup.tower_troops[team])
                troops.add(troop.name)
                self.assertTrue(troop.min_level <= setup.tower_levels[team] <= troop.max_level)
                for level in setup.card_levels[team].values():
                    self.assertTrue(setup.king_levels[team] - 2 <= level
                                    <= setup.king_levels[team])
        self.assertEqual(kings, set(D.LADDER_KING_LEVELS))
        self.assertEqual(troops, set(_tt.TOWER_TROOPS))

    def test_spec(self):
        self.assertIsNone(D.EpisodeSampler.from_spec(None))
        self.assertIsNone(D.EpisodeSampler.from_spec("off"))
        self.assertEqual(D.EpisodeSampler.from_spec("meta").decks, "meta")
        self.assertEqual(D.EpisodeSampler.from_spec({"levels": "ladder"}).levels, "ladder")
        with self.assertRaises(ValueError):
            D.EpisodeSampler(decks="bogus")
        with self.assertRaises(ValueError):
            D.EpisodeSampler(meta_decks=("No Such Deck",))


class EnvSamplingTest(unittest.TestCase):
    def test_default_env_draws_nothing_extra(self):
        plain = _env.CrsimEnv(agent_team="random")
        sampled = _env.CrsimEnv(agent_team="random",
                                sampler={"decks": "random", "levels": "ladder",
                                         "tower_troops": "random"})
        for seed in range(5):
            _, a = plain.reset(seed=seed)
            _, b = sampled.reset(seed=seed)
            self.assertEqual((a["battle_seed"], a["agent_team"]),
                             (b["battle_seed"], b["agent_team"]))
            self.assertIsNone(a["deck_names"])
            self.assertIsNone(plain.setup)
            self.assertEqual(b["deck_names"][0], "random")

    def test_the_sampled_setup_reaches_the_battle(self):
        env = _env.CrsimEnv(agent_team="random",
                            sampler={"decks": "meta", "levels": "ladder",
                                     "tower_troops": "random"})
        for seed in range(6):
            env.reset(seed=seed)
            battle, setup = env.bridge.battle, env.setup
            for team in (0, 1):
                side = battle.sides[team]
                self.assertEqual(tuple(c.name for c in side.deck), setup.decks[team])
                self.assertEqual(tuple(side.slot_flags), setup.slot_flags[team])
                king = battle._kings[team]
                self.assertEqual(king.level, setup.king_levels[team])
                self.assertEqual(battle.tower_troops[team][0].name, setup.tower_troops[team])
                self.assertEqual(battle.tower_troops[team][1], setup.tower_levels[team])
                card = setup.decks[team][0]
                self.assertEqual(battle._level(team, card), setup.card_levels[team][card])


class EvoObservationTest(unittest.TestCase):
    def _env(self, flags=(EVO_FLAGS, EVO_FLAGS)):
        env = _env.CrsimEnv(opponent="noop", start_cooldown=False, slot_flags=flags)
        env.reset(seed=3)
        return env

    def _slot(self, env, team, index):
        return list(env.bridge.battle.sides[team].hand.slots).index(index)

    def test_shapes_and_zero_without_flags(self):
        env = _env.CrsimEnv()
        obs, _ = env.reset(seed=1)
        self.assertEqual(obs["units"].shape[1], 11)
        self.assertEqual(obs["hand_info"].shape, (4, 6))
        self.assertEqual(obs["scalars"].shape, (12,))
        self.assertFalse(obs["hand_info"][:, 3:].any())

    def test_readiness_follows_the_count_and_an_evolved_play_shows_on_the_board(self):
        env = self._env()
        side = env.bridge.battle.sides[0]
        side.elixir = 100000
        if KNIGHT not in side.hand.slots:
            side.hand.slots[0] = KNIGHT
        slot = self._slot(env, 0, KNIGHT)
        for count, (progress, ready) in enumerate(((0.0, 0.0), (0.5, 0.0), (1.0, 1.0))):
            side.evolution_counts[KNIGHT] = count
            obs = env._encode(env.bridge.snapshot(), 0)
            np.testing.assert_allclose(obs["hand_info"][slot, 3:], (1.0, progress, ready))
        non_evo = next(s for s, i in enumerate(side.hand.slots) if i not in (KNIGHT, SKELETON))
        self.assertFalse(obs["hand_info"][non_evo, 3:].any())
        env._last_masks = {}
        mask = env.action_masks()
        block = np.flatnonzero(mask[1 + slot * env.n_tiles:1 + (slot + 1) * env.n_tiles])
        obs, *_ = env.step(1 + slot * env.n_tiles + int(block[0]))
        self.assertEqual(side.evolution_counts[KNIGHT], 0)
        for _ in range(4):
            obs, *_ = env.step(0)
        evolved = obs["units"][:, UF["evolved"]] == 1.0
        self.assertTrue(evolved.any(), "the evolved Knight is on the board")
        self.assertTrue((obs["units"][evolved, UF["enemy"]] == 0).all())
        # The opponent sees the evolved body too, as an enemy.
        theirs = env._encode(env.bridge.snapshot(), 1)
        self.assertTrue(((theirs["units"][:, UF["evolved"]] == 1)
                         & (theirs["units"][:, UF["enemy"]] == 1)).any())

    def test_next_card_and_hero_slot(self):
        env = self._env()
        side = env.bridge.battle.sides[0]
        nxt = side.hand.queue[0]
        side.slot_flags[nxt] = EVOLUTION_SLOT
        card = side.deck[nxt]
        if card.form_row(1) is card:
            self.skipTest("next card has no evolution in this deal")
        side.evolution_counts[nxt] = 2
        obs = env._encode(env.bridge.snapshot(), 0)
        self.assertEqual(obs["scalars"][SF["next_card_evo_ready"]], 1.0)
        side.slot_flags[nxt] = EVOLUTION_SLOT | HERO_SLOT
        obs = env._encode(env.bridge.snapshot(), 0)
        self.assertEqual(obs["scalars"][SF["next_card_evo_ready"]], 0.0)

    def test_the_opponents_readiness_is_hidden(self):
        env = self._env()
        before = env._encode(env.bridge.snapshot(), 0)
        env.bridge.battle.sides[1].evolution_counts[KNIGHT] = 2
        env.bridge.battle.sides[1].evolution_counts[SKELETON] = 1
        after = env._encode(env.bridge.snapshot(), 0)
        for key in before:
            np.testing.assert_array_equal(before[key], after[key], key)


class VisionParityTest(unittest.TestCase):
    """The vision adapter (``BridgeEncoder``) with exact HUD readings (hand, elixir,
    evolution pips) encodes the board exactly as the env does, evolutions included."""

    def test_encoder_matches_the_env_over_a_sampled_episode(self):
        env = _env.CrsimEnv(sampler={"decks": "meta", "meta_decks": ("Hog 2.6 Cycle",),
                                     "levels": "ladder", "tower_troops": "random"},
                            opponent="random", agent_team=0)
        obs, _ = env.reset(seed=11)
        enc = BridgeEncoder()
        rng = np.random.default_rng(0)
        ready_seen = 0
        for step in range(400):
            team = env.agent_team
            elixir = env.bridge.battle.sides[team].whole_elixir()
            got = enc.encode_dict(env.bridge, team=team, elixir=elixir,
                                  hand=env.bridge.get_hand(team),
                                  evo=hud_evo(env.bridge, team))
            for key in obs:
                np.testing.assert_array_equal(obs[key], got[key], "%s at %d" % (key, step))
            ready_seen += int(obs["hand_info"][:, HF["evo_ready"]].any())
            legal = np.flatnonzero(obs["action_mask"])
            obs, _, term, trunc, _ = env.step(int(legal[rng.integers(legal.size)]))
            if term or trunc:
                break
        self.assertGreater(ready_seen, 0, "an evolution became ready")

    def test_hud_readings_override_the_fold(self):
        env = _env.CrsimEnv(start_cooldown=False, slot_flags=(EVO_FLAGS, EVO_FLAGS))
        env.reset(seed=2)
        enc = BridgeEncoder(start_cooldown=False)
        hand = env.bridge.get_hand(0)
        evo = [1.0, None, 0.5, None, 1.0]
        obs = enc.encode_dict(env.bridge, team=0, evo=evo)
        np.testing.assert_allclose(obs["hand_info"][:, 3:],
                                   [(1, 1, 1), (0, 0, 0), (1, 0.5, 0), (0, 0, 0)])
        self.assertEqual(obs["scalars"][SF["next_card_evo_ready"]], 1.0)
        # A slot the HUD hand changes drops the engine's count for the card it held.
        side = env.bridge.battle.sides[0]
        side.evolution_counts[KNIGHT] = 2
        if KNIGHT in side.hand.slots:
            slot = list(side.hand.slots).index(KNIGHT)
            other = [c for c in HOG_CYCLE_2_8 if c not in hand][0]
            swapped = list(hand)
            swapped[slot] = other
            obs = enc.encode_dict(env.bridge, team=0, hand=swapped)
            self.assertFalse(obs["hand_info"][slot, 3:].any())
        with self.assertRaises(ValueError):
            enc.encode_dict(env.bridge, team=0, evo=[None] * 4)
        feat, cards, mask = enc.encode(env.bridge, team=0, evo=evo)
        self.assertEqual(feat.shape, pack(obs)[0].shape)


class VecEnvSamplingTest(unittest.TestCase):
    KW = {"frame_skip": 5, "agent_team": "random", "max_ticks": 200,
          "sampler": {"decks": "mixed", "levels": "ladder", "tower_troops": "random"}}

    def _run(self, venv, steps=50):
        rng = np.random.default_rng(1)
        obs = venv.reset()
        trace, finals = [obs["feat"].copy()], []
        for _ in range(steps):
            obs, _, _, _, info = venv.step(masked_random_actions(obs["mask"], rng))
            trace.append(obs["feat"].copy())
            finals += [f for f in info["final"] if f is not None]
        return np.stack(trace), finals

    def test_subprocess_matches_in_process(self):
        a = self._run(SyncVecEnv(2, self.KW, "random", seed=4))
        with SubprocVecEnv(2, self.KW, "random", seed=4, workers=2) as venv:
            b = self._run(venv)
        np.testing.assert_array_equal(a[0], b[0])
        self.assertEqual(a[1], b[1])
        self.assertTrue(a[1] and all(len(f["deck_names"]) == 2 for f in a[1]))


class PPOFlagsTest(unittest.TestCase):
    def test_flags_build_the_sampler(self):
        try:
            from crsim.rl import ppo
        except ImportError:
            self.skipTest("torch not installed")
        args = ppo.build_parser().parse_args([])
        self.assertNotIn("sampler", ppo.env_kwargs_from(args))
        args = ppo.build_parser().parse_args(
            ["--decks", "mixed", "--opponent-decks", "meta", "--levels", "ladder",
             "--tower-troops", "King_PrincessTowers,King_CannonTowers"])
        sampler = ppo.env_kwargs_from(args)["sampler"]
        self.assertEqual((sampler.decks, sampler.opponent_decks, sampler.levels),
                         ("mixed", "meta", "ladder"))
        self.assertEqual(sampler.tower_troops, ("King_PrincessTowers", "King_CannonTowers"))
        self.assertIsInstance(sampler, D.EpisodeSampler)


if __name__ == "__main__":
    unittest.main()
