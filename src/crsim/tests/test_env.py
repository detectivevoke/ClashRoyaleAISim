# Tests for the training environment, src/crsim/env.py (docs/ENV.md).
#
# Pins the reset/step contract, that the action mask is exactly the engine's
# own legality, strict (a masked-in play is accepted by Battle.play_card and
# lands on the tile asked for; a masked-out one with a card in the slot is
# refused or pulled to another tile by deploy_mask), determinism of seeded
# rollouts, and that a full random-vs-random episode ends with a valid result.
# A throughput benchmark is printed, not asserted.

import copy
import os
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import battle_state as BS
from crsim import env as E
from crsim.battle import Battle
from crsim.timeline import DEFAULT_TIMELINE


def rollout_states(env, seed, steps, policy="random"):
    """Yield the env after each of ``steps`` seeded random steps (stops at the end)."""
    policy = E.make_policy(policy)
    obs, _ = env.reset(seed=seed)
    policy.reset(seed)
    ctx = E.PolicyContext(env, env.agent_team)
    yield env
    for _ in range(steps):
        obs, _, terminated, truncated, _ = env.step(policy.act(obs, env.action_masks(), ctx))
        if terminated or truncated:
            return
        yield env


def past_start_lock(env):
    """Step the env's battle to the end of the real 4.5 s battle-start lock
    (docs/MATCH_RULES.md M8) without playing, as the real game opens."""
    battle = env.bridge.battle
    while battle.tick < E.START_LOCK_TICKS:
        battle.step()
    env._last_masks = {}


def landed_on_tile(fork, before, x, y):
    """Whether every play the engine recorded since ``before`` sits on (x, y)'s 1000-unit tile."""
    return all(px // 1000 == x // 1000 and py // 1000 == y // 1000
               for _, _, _, px, py in fork.battle.plays[before:])


def check_mask_against_engine(test, env, team, rng, samples=24):
    """Every sampled masked-in action plays on its own tile; every sampled
    masked-out one is refused or relocated to another tile."""
    mask = env.action_masks(team)
    test.assertEqual(mask[0], 1, "the no-op is always legal")
    hand = env.bridge.get_hand(team)
    legal = np.flatnonzero(mask[1:]) + 1
    illegal = np.flatnonzero(mask[1:] == 0) + 1
    picks = list(rng.choice(legal, size=min(samples, legal.size), replace=False)) if legal.size else []
    picks += list(rng.choice(illegal, size=min(samples, illegal.size), replace=False)) if illegal.size else []
    for action in picks:
        slot, tile, x, y = env.decode_action(action, team)
        card = hand[slot]
        if card is None:
            test.assertEqual(mask[action], 0, "an empty slot is never playable")
            continue
        fork = env.bridge.fork()
        before = len(fork.battle.plays)
        accepted = fork.battle.play_card(team, card, x, y)
        unmoved = bool(accepted) and landed_on_tile(fork, before, x, y)
        test.assertEqual(unmoved, bool(mask[action]),
                         "team %d %s at (%d, %d): mask %d, engine %s, on its tile %s"
                         % (team, card, x, y, mask[action], accepted, unmoved))


class SpacesAndContractTest(unittest.TestCase):
    def test_reset_returns_an_observation_in_the_space(self):
        env = E.CrsimEnv()
        obs, info = env.reset(seed=0)
        self.assertEqual(env.action_space.n, 1 + 4 * 18 * 32)
        self.assertEqual(set(obs), set(env.observation_space.spaces))
        self.assertTrue(env.observation_space.contains(obs))
        self.assertEqual(obs["units"].shape, (64, len(E.UNIT_FEATURES)))
        self.assertEqual(obs["towers"].shape, (6, 3))
        self.assertTrue((obs["towers"][:, 0] == 1).all(), "six towers up at the start")
        self.assertEqual(obs["units"][:, 0].sum(), 0, "no troops at the start")
        self.assertTrue((obs["hand"] > 1).all(), "four known hand cards and a known next card")
        # The engine's opening elixir (DEFAULT_TIMELINE.starting_elixir), over 10.
        self.assertAlmostEqual(float(obs["scalars"][0]), DEFAULT_TIMELINE.starting_elixir / 10,
                               places=5)
        for key in ("tick", "agent_team", "crowns", "winner", "outcome", "action_mask",
                    "illegal_action", "played", "opponent_played"):
            self.assertIn(key, info)
        self.assertEqual(info["tick"], 0)

    def test_step_returns_the_five_tuple_and_advances_frame_skip_ticks(self):
        env = E.CrsimEnv(frame_skip=4)
        env.reset(seed=1)
        obs, reward, terminated, truncated, info = env.step(0)
        self.assertTrue(env.observation_space.contains(obs))
        self.assertIsInstance(reward, float)
        self.assertIsInstance(terminated, bool)
        self.assertIsInstance(truncated, bool)
        self.assertEqual(info["tick"], 4)

    def test_step_before_reset_and_out_of_range_actions_are_refused(self):
        env = E.CrsimEnv()
        with self.assertRaises(RuntimeError):
            env.step(0)
        env.reset(seed=0)
        with self.assertRaises(ValueError):
            env.step(env.action_space.n)
        with self.assertRaises(ValueError):
            env.step(-1)

    def test_a_masked_out_action_is_a_flagged_no_op_or_raises_when_strict(self):
        env = E.CrsimEnv(opponent="noop")
        env.reset(seed=2)
        mask = env.action_masks()
        bad = int(np.flatnonzero(mask == 0)[0])
        _, _, _, _, info = env.step(bad)
        self.assertTrue(info["illegal_action"])
        self.assertIsNone(info["played"])
        self.assertEqual(env.bridge.battle.plays, [])
        strict = E.CrsimEnv(opponent="noop", strict=True)
        strict.reset(seed=2)
        with self.assertRaises(RuntimeError):
            strict.step(bad)

    def test_a_legal_play_spends_and_places(self):
        env = E.CrsimEnv(opponent="noop", strict=True)
        obs, _ = env.reset(seed=3)
        past_start_lock(env)
        action = env.encode_action(0, 9, 10)   # slot 0, own half, mid lane
        self.assertEqual(env.action_masks()[action], 1)
        _, _, _, _, info = env.step(action)
        card, x, y = info["played"]
        self.assertEqual((x, y), (9500, 10500))
        self.assertEqual(env.bridge.battle.plays[0][1:3], (0, card))

    def test_flat_observation_matches_its_space(self):
        env = E.CrsimEnv(flat_obs=True, max_units=32)
        obs, info = env.reset(seed=0)
        self.assertEqual(obs.shape, env.observation_space.shape)
        self.assertEqual(obs.shape, (E.flat_size(32),))
        self.assertEqual(obs.dtype, np.float32)
        self.assertEqual(info["action_mask"].shape, (env.action_space.n,))

    def test_fallback_spaces_work_without_gymnasium(self):
        space = E.Discrete(5, seed=0)
        mask = np.array([0, 0, 1, 0, 1], dtype=np.int8)
        for _ in range(20):
            self.assertIn(space.sample(mask), (2, 4))
        self.assertTrue(space.contains(3))
        self.assertFalse(space.contains(5))
        box = E.Box(0.0, 1.0, (2, 3), np.float32, seed=0)
        self.assertTrue(box.contains(box.sample()))
        self.assertFalse(box.contains(np.full((2, 3), 2.0)))
        both = E.Dict({"a": space, "b": box})
        self.assertTrue(both.contains(both.sample()))

    def test_team_one_sees_its_own_towers_at_the_bottom(self):
        env = E.CrsimEnv(agent_team=1, opponent="noop", strict=True)
        env.reset(seed=4)
        past_start_lock(env)
        action = env.encode_action(0, 9, 10)
        self.assertEqual(env.action_masks()[action], 1)
        _, _, _, _, info = env.step(action)
        _, x, y = info["played"]
        self.assertEqual((x, y), (18000 - 9500, 32000 - 10500))
        self.assertEqual(env.bridge.battle.plays[0][1], 1)


class MaskLegalityTest(unittest.TestCase):
    """The mask is the engine's verdict: never a refused play, never a hidden legal one."""

    def test_the_mask_agrees_with_play_card_along_rollouts(self):
        rng = np.random.default_rng(0)
        for team in (0, 1):
            env = E.CrsimEnv(agent_team=team, strict=True)
            for k, state in enumerate(rollout_states(env, seed=10 + team, steps=160)):
                if k % 20:
                    continue
                for side in (0, 1):
                    check_mask_against_engine(self, state, side, rng)

    def assert_cached_equals_exact(self, env, cards):
        exact = E.CrsimEnv(strict=True, exact_mask=True, tile_size=env.tile_size)
        exact.bridge = env.bridge
        for side in (0, 1):
            for card in cards:
                np.testing.assert_array_equal(env._card_tiles(side, card),
                                              exact._card_tiles(side, card),
                                              "team %d %s" % (side, card))

    def test_cached_landing_tiles_equal_deploy_mask_place_per_tile(self):
        cards = ("HogRider", "Knight", "Cannon", "IceSpirits", "FireballSpell",
                 "LogProjectileRolling", "Miner", "GoblinDrill", "Heal", "Fireball",
                 "GoblinBarrel", "XBow")
        env = E.CrsimEnv(strict=True)
        for k, state in enumerate(rollout_states(env, seed=21, steps=200)):
            if k % 50:
                continue
            self.assert_cached_equals_exact(state, cards)
        # A building and fallen towers change the board (the pocket opens).
        env.reset(seed=22)
        past_start_lock(env)
        env.bridge.battle.sides[0].elixir = 100000
        self.assertTrue(env.bridge.set_hand(0, ["Cannon", "Knight", "Musketeer", "HogRider"]))
        env.bridge.destroy_tower(1, "left")
        env.bridge.destroy_tower(0, "right")
        self.assertTrue(env.bridge.battle.play_card(0, "Cannon", 9500, 8500))
        for _ in range(3):
            env.bridge.battle.step()
        self.assertTrue(any(u.kind == "building" for u in env.bridge.battle.units))
        self.assert_cached_equals_exact(env, cards)
        fine = E.CrsimEnv(strict=True, tile_size=500)
        fine.reset(seed=22)
        fine.bridge = env.bridge
        self.assert_cached_equals_exact(fine, ("HogRider", "Cannon", "Miner", "Heal"))

    def test_an_enemy_half_drop_the_engine_would_relocate_is_masked_off(self):
        # The real client refuses a troop on the enemy half; deploy_mask pulls
        # it back to the nearest own-half tile. The env masks it off rather
        # than issue a play that lands somewhere else.
        env = E.CrsimEnv(opponent="noop", strict=True)
        env.reset(seed=23)
        past_start_lock(env)
        self.assertTrue(env.bridge.set_hand(0, ["Knight", "HogRider", "Musketeer", "IceSpirits"]))
        env.bridge.battle.sides[0].elixir = 100000
        env._last_masks = {}
        action = env.encode_action(0, 4, 22)          # enemy half, left lane
        _, _, x, y = env.decode_action(action)
        fork = env.bridge.fork()
        self.assertTrue(fork.battle.play_card(0, "Knight", x, y), "the engine relocates it")
        self.assertLess(fork.battle.plays[-1][4], 16000, "landed on the own half")
        self.assertEqual(env.action_masks()[action], 0)
        # Once the enemy's left princess tower falls the pocket in front of it opens.
        env.bridge.destroy_tower(1, "left")
        env._last_masks = {}
        pocket = env.encode_action(0, 4, 18)
        self.assertEqual(env.action_masks()[pocket], 1)
        _, _, _, _, info = env.step(pocket)
        self.assertEqual(info["played"][1:], (4500, 18500))
        self.assertFalse(info["illegal_action"])

    def test_spells_and_the_miner_reach_the_enemy_half(self):
        env = E.CrsimEnv(opponent="noop", strict=True)
        env.reset(seed=24)
        enemy_tile = 21 * env.cols + 9
        own_tile = 10 * env.cols + 9
        for card in ("FireballSpell", "Miner"):
            self.assertTrue(env._card_tiles(0, card)[enemy_tile], card)
        self.assertFalse(env._card_tiles(0, "Heal")[enemy_tile])
        self.assertTrue(env._card_tiles(0, "Heal")[own_tile])

    def test_no_elixir_means_only_the_no_op(self):
        env = E.CrsimEnv()
        env.reset(seed=5)
        env.bridge.battle.sides[0].elixir = 0
        env._last_masks = {}
        mask = env.action_masks()
        self.assertEqual(int(mask.sum()), 1)
        self.assertEqual(mask[0], 1)

    def test_strict_episodes_never_see_a_refused_play(self):
        for opponent, policy in (("random", "random"), ("cycle", "cycle")):
            env = E.CrsimEnv(opponent=opponent, strict=True, frame_skip=10)
            E.run_episode(env, policy, seed=31)
            self.assertEqual(env.stats["illegal_actions"], 0)


class BattleStateLegalTilesTest(unittest.TestCase):
    """BattleState.legal_tiles (the older Gym env's legal mask);
    it must be the same strict card-aware rule, in each player's own view."""

    def check_against_engine(self, state, player_id, card):
        tiles = state.legal_tiles(player_id, card)
        self.assertEqual(tiles.shape, (32, 18))
        row_name = BS.CARD_ALIASES.get(card, card)
        for y in range(32):
            for x in range(18):
                gx, gy = (x * 1000 + 500, y * 1000 + 500)
                if player_id == 1:
                    gx, gy = 18000 - gx, 32000 - gy
                fork = copy.deepcopy(state.battle)
                fork.sides[player_id].elixir = 100000
                before = len(fork.plays)
                ok = fork.play_card(player_id, row_name, gx, gy)
                lands = bool(ok) and all(px // 1000 == gx // 1000 and py // 1000 == gy // 1000
                                         for _, _, _, px, py in fork.plays[before:])
                self.assertEqual(bool(tiles[y, x]), lands,
                                 "p%d %s tile (%d, %d)" % (player_id, card, x, y))

    def test_legal_tiles_match_play_card_and_open_the_pocket(self):
        state = BS.BattleState()
        env_tiles = E.landing_tiles(state.battle, 0, "Knight").reshape(32, 18)
        np.testing.assert_array_equal(state.legal_tiles(0, "Knight"), env_tiles)
        mirrored = E.landing_tiles(state.battle, 1, "Knight").reshape(32, 18)[::-1, ::-1]
        np.testing.assert_array_equal(state.legal_tiles(1, "Knight"), mirrored)
        np.testing.assert_array_equal(mirrored, env_tiles, "the board is mirror-symmetric")
        self.assertEqual(int(state.legal_tiles(0, "Knight")[16:].sum()), 0, "own half only")
        before = int(state.legal_tiles(0, "Knight").sum())
        for unit in state.battle.units:
            if unit.side == 1 and unit.kind == "princess" and unit.slot == "left":
                unit.dead = True
        opened = int(state.legal_tiles(0, "Knight").sum()) - before
        self.assertGreater(opened, 0, "the pocket opens after a princess tower falls")
        self.assertGreater(int(state.legal_tiles(0, "Miner")[16:].sum()), 0)

    def test_a_refilling_slot_shows_the_card_sliding_in_not_deck_minus_one(self):
        # The slot a play empties is EMPTY (-1) for the refill cooldown; the
        # view used to read deck[-1] for it (a card the hand does not hold).
        # The first play refills at once and starts the cooldown; a second play
        # inside it leaves its slot EMPTY until the cooldown runs out.
        state = BS.BattleState()
        side = state.battle.sides[0]
        side.elixir = 100000
        opener = state.players[0].cycle[0]
        self.assertTrue(state.battle.play_card(0, BS.CARD_ALIASES.get(opener, opener), 9500, 10500))
        state.step(0.05)
        self.assertNotIn(-1, side.hand.slots)
        self.assertGreater(side.hand.cooldown_ms, 0)
        first = state.players[0].cycle[1]
        incoming = state.players[0].cycle[4]
        self.assertTrue(state.battle.play_card(0, BS.CARD_ALIASES.get(first, first), 3500, 10500))
        state.step(0.05)
        self.assertIn(-1, side.hand.slots, "inside the refill cooldown")
        cycle = state.players[0].cycle
        self.assertEqual(len(cycle), 8)
        self.assertEqual(len(set(cycle)), 8, "every deck card once")
        self.assertEqual(cycle[side.hand.slots.index(-1)], incoming)
        self.assertEqual(cycle[-1], first, "the played card at the back")
        self.assertFalse(state.players[0].can_play_card(incoming), "not playable until it lands")
        while -1 in side.hand.slots:
            state.step(0.05)
        self.assertTrue(state.players[0].can_play_card(incoming) or side.whole_elixir() < 5)

    def test_legal_tiles_agree_with_the_engine_per_tile(self):
        state = BS.BattleState()
        for player_id in (0, 1):
            # Cards in the hand, so play_card's hand gate passes and only placement decides.
            for card in state.players[player_id].cycle[:4]:
                self.check_against_engine(state, player_id, card)


class DeterminismTest(unittest.TestCase):
    def _trace(self, seed, steps=150, team="random"):
        env = E.CrsimEnv(agent_team=team, opponent="random")
        trace = []
        rng = np.random.default_rng(seed)
        obs, info = env.reset(seed=seed)
        trace.append((info["agent_team"], info["battle_seed"]))
        for _ in range(steps):
            legal = np.flatnonzero(env.action_masks())
            action = int(rng.choice(legal))
            obs, reward, terminated, truncated, info = env.step(action)
            trace.append((action, reward, info["tick"], info["played"], info["opponent_played"],
                          {k: v.tobytes() for k, v in obs.items()}))
            if terminated or truncated:
                break
        return trace

    def test_two_seeded_rollouts_are_identical(self):
        self.assertEqual(self._trace(77), self._trace(77))

    def test_a_different_seed_diverges(self):
        self.assertNotEqual(self._trace(77, steps=40), self._trace(78, steps=40))

    def test_encoding_matches_a_column_by_column_reference(self):
        # _encode writes each unit's row as one tuple (perf-rl); the reference below is
        # the column-by-column encoding it replaced, on both teams' views of mid-game
        # boards, including a noise-wrapper-style snapshot with moved units.
        def reference(env, snap, team):
            battle = env.bridge.battle
            flip = team == 1
            units = np.zeros((env.max_units, len(E.UNIT_FEATURES)), dtype=np.float32)
            cards = np.zeros(env.max_units, dtype=np.int64)
            by_id = {u.id: u for u in battle.units}
            for i, row in enumerate(snap["units"][:env.max_units]):
                unit = by_id.get(row["unit_id"])
                x, y = row["x"], row["y"]
                if flip:
                    x, y = E.ARENA_WIDTH - x, E.ARENA_HEIGHT - y
                units[i, 0] = 1.0
                units[i, 1] = 1.0 if row["team"] != team else 0.0
                units[i, 2] = x / E.ARENA_WIDTH
                units[i, 3] = y / E.ARENA_HEIGHT
                units[i, 4] = row["fraction"]
                units[i, 5] = min(row["hp"] / E.HP_SCALE, 4.0)
                if unit is not None:
                    units[i, 6] = 1.0 if unit.entity.air else 0.0
                    units[i, 7] = 1.0 if unit.kind == "building" else 0.0
                    if battle._evo_on and unit.evolved:
                        units[i, 10] = 1.0
                units[i, 8] = 1.0 if row["state"] in E._DEPLOYING_STATES else 0.0
                units[i, 9] = (row["level"] or 0) / 16.0
                cards[i] = E.card_index(row["card"])
            return units, cards

        env = E.CrsimEnv(agent_team="random", opponent="random", max_units=12)
        checked = 0
        for k, state in enumerate(rollout_states(env, seed=31, steps=400)):
            if k % 25:
                continue
            snap = state.bridge.snapshot()
            if len(snap["units"]) > 2:
                moved = dict(snap)
                moved["units"] = [dict(r, x=r["x"] + 777, y=r["y"] - 333, unit_id=-1)
                                  if i % 2 else r for i, r in enumerate(snap["units"])]
                snaps = (snap, moved)
            else:
                snaps = (snap,)
            for s in snaps:
                for team in (0, 1):
                    obs = state._encode(s, team)
                    units, cards = reference(state, s, team)
                    np.testing.assert_array_equal(obs["units"], units)
                    np.testing.assert_array_equal(obs["unit_cards"], cards)
                    playable = [float(obs["action_mask"][1 + j * state.n_tiles:
                                                         1 + (j + 1) * state.n_tiles].any())
                                for j in range(E.SLOTS)]
                    for j, card in enumerate(s["hands"][team]):
                        if card is not None:
                            self.assertEqual(obs["hand_info"][j, 1], playable[j])
                    checked += 1
        self.assertGreater(checked, 20)

    def test_reset_with_the_same_seed_reproduces_the_opening(self):
        env = E.CrsimEnv(agent_team="random")
        a, ia = env.reset(seed=9)
        env.step(0)
        b, ib = env.reset(seed=9)
        self.assertEqual(ia["battle_seed"], ib["battle_seed"])
        for key in a:
            np.testing.assert_array_equal(a[key], b[key])


class EpisodeTest(unittest.TestCase):
    def test_a_random_vs_random_episode_terminates_with_a_valid_result(self):
        env = E.CrsimEnv(opponent="random", strict=True)
        steps, ticks, info, total = E.run_episode(env, "random", seed=0)
        self.assertTrue(info["game_over"])
        self.assertIn(info["outcome"], (-1, 0, 1))
        self.assertLessEqual(ticks, env.max_ticks)
        crowns_me, crowns_them = info["crowns"]
        if info["outcome"] == 1:
            self.assertGreaterEqual(crowns_me, crowns_them)
        elif info["outcome"] == -1:
            self.assertGreaterEqual(crowns_them, crowns_me)
        self.assertEqual(info["winner"] is None, info["outcome"] == 0)
        self.assertTrue(np.isfinite(total))
        with self.assertRaises(RuntimeError):
            env.step(0)

    def test_reward_pays_for_a_crown_and_the_tower_hp(self):
        env = E.CrsimEnv(opponent="noop")
        env.reset(seed=6)
        env.bridge.destroy_tower(1, "left")
        _, reward, _, _, info = env.step(0)
        cfg = env.reward_config
        self.assertEqual(info["crowns"], (1, 0))
        self.assertAlmostEqual(reward, cfg.crown + cfg.tower_damage, places=6)
        env.bridge.destroy_tower(0, "right")
        _, reward, _, _, _ = env.step(0)
        self.assertAlmostEqual(reward, -(cfg.crown + cfg.tower_damage), places=6)

    def test_a_callable_opponent_is_consulted_with_its_own_mask(self):
        seen = []

        def opponent(obs, mask):
            seen.append(int(mask.sum()))
            return 0

        env = E.CrsimEnv(opponent=opponent)
        env.reset(seed=7)
        steps = E.START_LOCK_TICKS // env.frame_skip + 5
        for _ in range(steps):
            env.step(0)
        self.assertEqual(len(seen), steps)
        # The no-op only through the 4.5 s start lock, cards after it.
        locked = E.START_LOCK_TICKS // env.frame_skip
        self.assertEqual(seen[:locked], [1] * locked)
        self.assertTrue(all(n > 1 for n in seen[locked:]))
        self.assertFalse(any(u.side == 1 and u.kind not in ("king", "princess")
                             for u in env.bridge.battle.units))


class RealGameRulesTest(unittest.TestCase):
    """The env trains on the real game: the 4.5 s battle-start lock, the HUD's
    whole-elixir numeral, and no information the real client hides."""

    def test_the_start_lock_leaves_only_the_no_op_until_tick_90(self):
        # docs/MATCH_RULES.md M8: no play before 4.5 s, elixir fills meanwhile
        # (6 at tick 0, 7 whole at the first legal play).
        env = E.CrsimEnv(opponent="noop")
        obs, _ = env.reset(seed=3)
        self.assertEqual(E.START_LOCK_TICKS, 90)
        self.assertAlmostEqual(float(obs["scalars"][0]), 0.6, places=6)
        card = env.encode_action(0, 9, 10)
        while env.bridge.battle.tick < E.START_LOCK_TICKS:
            mask = env.action_masks()
            self.assertEqual(int(mask.sum()), 1, "tick %d" % env.bridge.battle.tick)
            self.assertEqual(int(obs["action_mask"].sum()), 1)
            self.assertFalse(obs["hand_info"][:, 1].any(), "no slot shows playable")
            obs, _, _, _, info = env.step(card)
            self.assertTrue(info["illegal_action"])
            self.assertIsNone(info["played"])
        self.assertEqual(env.bridge.battle.plays, [])
        self.assertEqual(env.bridge.battle.tick, E.START_LOCK_TICKS)
        self.assertAlmostEqual(float(obs["scalars"][0]), 0.7, places=6)
        self.assertEqual(obs["action_mask"][card], 1)
        _, _, _, _, info = env.step(card)
        self.assertIsNotNone(info["played"])
        self.assertEqual(env.bridge.battle.plays[0][0], 4500)

    def test_neither_side_plays_inside_the_lock_in_a_strict_episode(self):
        env = E.CrsimEnv(opponent="random", strict=True)
        rollout = list(rollout_states(env, seed=41, steps=60))
        plays = env.bridge.battle.plays
        self.assertTrue(rollout and plays, "a random game plays cards after the lock")
        self.assertGreaterEqual(min(p[0] for p in plays), 4500)
        self.assertEqual({p[1] for p in plays}, {0, 1})

    def test_the_tick_zero_opt_out_is_explicit(self):
        env = E.CrsimEnv(start_cooldown=False)
        env.reset(seed=3)
        self.assertGreater(int(env.action_masks().sum()), 1)
        self.assertFalse(env.bridge.battle.start_cooldown)
        self.assertTrue(E.CrsimEnv().start_cooldown, "the lock is the default")

    def test_elixir_is_the_hud_numeral_unless_exact_is_asked(self):
        hud, exact = E.CrsimEnv(opponent="noop"), E.CrsimEnv(opponent="noop", elixir_obs="exact")
        for env in (hud, exact):
            env.reset(seed=3)
            past_start_lock(env)
        true = hud.bridge.battle.sides[0].elixir / 10000.0      # 7.602 at tick 90
        self.assertGreater(true % 1.0, 0.1)
        snap = hud.bridge.snapshot()
        self.assertAlmostEqual(float(hud._encode(snap, 0)["scalars"][0]), 0.7, places=6)
        self.assertAlmostEqual(float(exact._encode(exact.bridge.snapshot(), 0)["scalars"][0]),
                               true / 10.0, places=5)
        with self.assertRaises(ValueError):
            E.CrsimEnv(elixir_obs="bar")

    def test_the_observation_hides_the_opponents_hand_queue_and_elixir(self):
        # The real client never shows the opponent's hand, cycle order or
        # elixir: re-dealing them must not change a single observed number.
        env = E.CrsimEnv(opponent="random")
        for state in rollout_states(env, seed=12, steps=40):
            pass
        self.assertFalse(env.observe_opponent_elixir, "hidden by default")
        for me in (0, 1):
            them = 1 - me
            env._last_masks = {}
            before = env._encode(env.bridge.snapshot(), me)
            side = env.bridge.battle.sides[them]
            saved = (list(side.hand.slots), list(side.hand.queue), side.elixir)
            try:
                side.hand.slots[:] = saved[1][:len(saved[0])][::-1]
                side.hand.queue[:] = (saved[0] + saved[1][len(saved[0]):])[::-1]
                side.elixir = (side.elixir + 37000) % 100001
                env._last_masks = {}
                after = env._encode(env.bridge.snapshot(), me)
                self.assertNotEqual(env.bridge.get_hand(them), [None] * 4)
                for key in before:
                    np.testing.assert_array_equal(before[key], after[key],
                                                  "team %d sees the opponent's %s" % (me, key))
            finally:
                side.hand.slots[:], side.hand.queue[:], side.elixir = saved
                env._last_masks = {}


    def test_the_rolling_spells_are_masked_to_the_own_half_and_pocket(self):
        # Clash Royale Wiki, The Log / Barbarian Barrel: "It can only be
        # deployed on the player's own side" (deploy_mask.SPELL_OWN_SIDE). A
        # bot once rolled a Barbarian Barrel from the back of the enemy half.
        battle = Battle()
        for card in ("Log", "BarbLog"):
            for team in (0, 1):
                with self.subTest(card=card, team=team):
                    lands = E.landing_tiles(battle, team, card).reshape(32, 18)
                    enemy = lands[17:] if team == 0 else lands[:15]
                    own = lands[:15] if team == 0 else lands[17:]
                    self.assertEqual(int(enemy.sum()), 0)
                    self.assertEqual(int(lands[15:17].sum()), 0, "the river, towers up")
                    self.assertGreater(int(own.sum()), 100)
        # A fallen princess opens her lane's pocket and river to them.
        for unit in battle.units:
            if unit.side == 1 and unit.kind == "princess" and unit.slot == "left":
                unit.dead = True
        for card in ("Log", "BarbLog"):
            with self.subTest(card=card, pocket=True):
                lands = E.landing_tiles(battle, 0, card).reshape(32, 18)
                self.assertTrue(lands[16, 4] and lands[20, 4] and lands[15, 4])
                self.assertFalse(lands[16:, 9:].any(), "the right lane stays closed")
                self.assertFalse(lands[21:].any(), "the king's box")


class ThroughputBenchmark(unittest.TestCase):
    def test_print_steps_per_second(self):
        result = E.benchmark(episodes=1, frame_skip=5, seed=100)
        t0 = time.perf_counter()
        for k in range(20):
            Battle(seed=k + 1)
        battle_ms = (time.perf_counter() - t0) / 20 * 1000
        print("\n[env benchmark] frame_skip=5 random-vs-random: %d steps, %d ticks in %.2f s ->"
              " %.1f steps/s, %.0f ticks/s; reset %.2f ms (Battle() %.2f ms); results %s"
              % (result["steps"], result["ticks"], result["seconds"], result["steps_per_sec"],
                 result["ticks_per_sec"], result["reset_ms"], battle_ms, result["results"]))
        self.assertGreater(result["steps_per_sec"], 0)


if __name__ == "__main__":
    unittest.main()
