"""Pro replays (Hugging Face ``IL_Replay``-style parquet, built from RoyaleAPI) as
engine-ready games.

Two tables, joined on ``replay_tag``:

- ``replays``: one row per battle; ``payload_json`` holds ``battle.team`` /
  ``battle.opponent`` with ``players[].deck`` (``{"card_key", "level"}``), crowns and
  ``result`` (from the ``team`` side's view);
- ``actions``: one row per event, ordered by ``source_index``: ``replay_tick_20hz``
  (the engine's own 20 Hz clock), ``side`` (``team`` / ``opponent``), ``kind``
  (``play_card`` / ``activate_ability``), ``card_key`` and ``native_x`` /
  ``native_y`` in engine world units (1000 per tile, 18 x 32 tiles).

In native coordinates the ``team`` side plays on the low-y half (engine side 0) and
the ``opponent`` on the high-y half (side 1), the engine's own layout, so a play maps
to ``(tick, side, card, x, y)`` with no flip.

Card keys are RoyaleAPI keys (``the-log``, ``hog-rider``) that
``crsim.card_aliases`` resolves; ``-ev1`` (evolution) and ``-hero`` (champion form)
suffixes are split off into ``form``.
"""

import json
from collections import namedtuple

import numpy as np

from crsim import card_aliases as _A

SIDES = {"team": 0, "opponent": 1}
Play = namedtuple("Play", "tick side card form x y")
Game = namedtuple("Game", "tag decks levels plays winner crowns league")


def split_form(card_key):
    """``"wall-breakers-ev1"`` -> ``("wall-breakers", "evo")``; ``"mini-pekka-hero"``
    -> ``("mini-pekka", "hero")``; a plain key -> ``(key, "")``."""
    k = card_key or ""
    for suffix, form in (("-ev1", "evo"), ("-ev2", "evo"), ("-hero", "hero")):
        if k.endswith(suffix):
            return k[: -len(suffix)], form
    return k, ""


def resolve(card_key):
    """The deck spelling of a replay card key, or None when unknown: the card's shipped
    name, never the row of the body it places (the card ``Barbarians`` places five, the row
    ``Barbarian`` one). ``the-log`` is ``LogProjectileRolling``, as decks name it."""
    base, _ = split_form(card_key)
    if base == "the-log":
        return "LogProjectileRolling"
    try:
        return _A.shipped_card(base) or _A.play_row(base)     # Vines, Ronin: a row only
    except Exception:
        return None


def _deck(side_obj):
    players = (side_obj or {}).get("players") or []
    if len(players) != 1:
        return None, None
    deck = players[0].get("deck") or []
    return [d.get("card_key") for d in deck], [d.get("level") for d in deck]


def parse_game(replay_row, action_rows):
    """One battle -> ``Game`` (decks as engine names, plays in order), or None when
    it is not a resolvable 1v1 (a 2v2, an unknown card, an unplaced play)."""
    payload = replay_row["payload_json"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    battle = payload.get("battle") or {}
    decks, levels = [], []
    for name in ("team", "opponent"):
        keys, lv = _deck(battle.get(name))
        if not keys or len(keys) != 8:
            return None
        names = [resolve(k) for k in keys]
        if None in names:
            return None
        decks.append(tuple(names))
        levels.append(tuple(lv))
    plays = []
    for a in sorted(action_rows, key=lambda r: r["source_index"]):
        if a["kind"] != "play_card":
            continue   # champion abilities: no card, no tile
        card = resolve(a["card_key"])
        if card is None or a["native_x"] is None or a["native_y"] is None:
            return None
        side = SIDES[a["side"]]
        if card not in decks[side]:
            return None
        plays.append(Play(int(a["replay_tick_20hz"]), side, card,
                          split_form(a["card_key"])[1], int(a["native_x"]), int(a["native_y"])))
    result = replay_row.get("result")
    winner = 0 if result == "victory" else (1 if result == "defeat" else None)
    crowns = (replay_row.get("team_crowns"), replay_row.get("opponent_crowns"))
    return Game(replay_row["replay_tag"], tuple(decks), tuple(levels), plays, winner, crowns,
                replay_row.get("ranked_league"))


def has_card(game, side, card="HogRider"):
    return card in game.decks[side]


def load(replays_path, actions_path, keep=None):
    """Yield ``Game``s from one replays parquet and its actions parquet; ``keep(game)``
    filters (e.g. ``lambda g: has_card(g, 0) or has_card(g, 1)``)."""
    import pyarrow.parquet as pq
    acts = {}
    for row in pq.read_table(actions_path).to_pylist():
        acts.setdefault(row["replay_tag"], []).append(row)
    for row in pq.read_table(replays_path).to_pylist():
        g = parse_game(row, acts.get(row["replay_tag"], []))
        if g is not None and (keep is None or keep(g)):
            yield g


# -- re-driving a replay through the engine --------------------------------------------

LOOKAHEAD = 4      # a forced hand keeps the cards of this side's next plays


class ReplayPlayer:
    """An ``env.Policy`` that plays one side's recorded plays at their ticks.

    The replays carry no opening hand or cycle, and the engine's elixir drifts from
    the real game's, so one step before each play the card is forced into the hand
    (``Bridge.set_hand``, keeping the cards of the next plays) and the elixir is
    topped up to its cost. The play lands on the legal tile nearest the recorded
    point. ``writer`` (an ``az.ShardWriter``) records this side's (observation,
    action) at every step: the play, or 0 (wait), as a one-hot visit target.
    ``stats`` counts what had to be forced."""

    def __init__(self, plays, side, writer=None):
        self.plays = [p for p in plays if p.side == side]
        self.side, self.writer = side, writer
        self.i = 0
        self.stats = {"played": 0, "forced_hand": 0, "topped_up": 0, "late": 0,
                      "no_tile": 0, "steps": 0}

    def reset(self, seed=None):
        self.i = 0

    def _prepare(self, env):
        """Ready the next play (hand, elixir) so the next observation shows it."""
        if self.i >= len(self.plays):
            return
        from crsim.rl import search as _S
        b = env.bridge
        p = self.plays[self.i]
        hand = list(b.get_hand(self.side))
        if not any(h is not None and _A.same_card(h, p.card) for h in hand):
            keep = [q.card for q in self.plays[self.i + 1:self.i + LOOKAHEAD]]
            # Replace the slot whose card is needed last (or not soon at all).
            def need(c):
                for k, q in enumerate(keep):
                    if c is not None and _A.same_card(c, q):
                        return k
                return len(keep) + 1
            slot = max(range(4), key=lambda j: need(hand[j]))
            hand[slot] = p.card
            if b.set_hand(self.side, [h for h in hand]):
                self.stats["forced_hand"] += 1
        side = b.battle.sides[self.side]
        cost = int(round(_S._cost(p.card) * 10000))
        if side.elixir < cost:
            side.elixir = cost
            self.stats["topped_up"] += 1

    def act(self, obs, mask, ctx):
        env = ctx._env
        tick = env.bridge.battle.tick
        self.stats["steps"] += 1
        a = 0
        while self.i < len(self.plays) and self.plays[self.i].tick < tick - 2 * env.frame_skip:
            self.i += 1             # the engine missed its moment (game already over...)
            self.stats["late"] += 1
        if self.i < len(self.plays) and self.plays[self.i].tick <= tick + env.frame_skip:
            p = self.plays[self.i]
            self.i += 1
            a = self._action(env, mask, p)
            if a:
                self.stats["played"] += 1
            else:
                self.stats["no_tile"] += 1
        if self.writer is not None:
            self.writer.add(obs, [a], [1.0], self.side)
        # redrive() calls _prepare after every env step, so the next observation
        # already shows the next play's card in hand.
        return a

    def _action(self, env, mask, p):
        hand = env.bridge.get_hand(self.side)
        gx, gy = env._game_xy[self.side]
        for slot, card in enumerate(hand):
            if card is None or not _A.same_card(card, p.card):
                continue
            block = mask[1 + slot * env.n_tiles:1 + (slot + 1) * env.n_tiles]
            legal = np.flatnonzero(block)
            if legal.size == 0:
                return 0
            d = (gx[legal] - p.x) ** 2 + (gy[legal] - p.y) ** 2
            return int(1 + slot * env.n_tiles + legal[int(np.argmin(d))])
        return 0


def redrive(game, team, writer=None, level=11, seed=0):
    """Play ``game`` through the engine with ``team`` as the agent (recorded into
    ``writer``). Returns a dict: the engine's winner and tower difference, the
    recorded winner, and both players' forcing stats."""
    from crsim import env as _env
    end = max([p.tick for p in game.plays] + [3600]) + 200
    opp = ReplayPlayer(game.plays, 1 - team)
    me = ReplayPlayer(game.plays, team, writer)
    env = _env.CrsimEnv(decks=game.decks, opponent=_Prep(opp), agent_team=team,
                        max_ticks=min(end, 9600), levels=(level, level),
                        king_levels=(level, level))
    obs, _ = env.reset(seed=seed)
    ctx = env._contexts[team]
    done = False
    while not done:
        a = me.act(obs, obs["action_mask"], ctx)
        obs, _r, term, trunc, _info = env.step(a)
        me._prepare(env)
        opp._prepare(env)
        done = term or trunc
    battle = env.bridge.battle
    from crsim.rl.az_loop import tower_diff
    td = tower_diff(env)
    if writer is not None:
        writer.finish(game.winner, td)
    return {"engine_winner": battle.winner, "winner": game.winner, "tower_diff": td,
            "ticks": battle.tick, "me": me.stats, "opp": opp.stats}


class _Prep:
    """Wraps the opponent ``ReplayPlayer`` (the env calls ``act`` only)."""

    def __init__(self, player):
        self.player = player

    def reset(self, seed=None):
        self.player.reset(seed)

    def act(self, obs, mask, ctx):
        return self.player.act(obs, mask, ctx)
