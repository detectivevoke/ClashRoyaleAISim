"""Observation packing for the learner, and the vision -> observation adapter.

``CrsimEnv`` returns a dict observation. The policy consumes three arrays:

- ``feat``  float32 ``(FEAT_SIZE,)``: units ``(max_units, 11)``, towers ``(6, 3)``,
  hand_info ``(4, 6)``, scalars ``(12,)``, opp_info ``(8, 4)``, opp_scalars ``(2,)``,
  flattened in that order (the column names are ``crsim.env.UNIT_FEATURES`` /
  ``HAND_FEATURES`` / ``SCALAR_FEATURES`` / ``OPP_INFO_FEATURES`` /
  ``OPP_SCALAR_FEATURES``; the evolution columns are zero for a battle without
  evolution slots; the opp_* blocks are ``crsim.env.OpponentTracker``'s model of
  the opponent from its visible plays);
- ``cards`` int64 ``(max_units + 5 + 8,)``: ``unit_cards``, ``hand``, then
  ``opp_cards`` (vocab ids, embedded by the policy);
- ``mask``  int8 ``(n_actions,)``: the env's action mask.

The same three arrays can be built from **any** live crsim ``Bridge``, including
the vision fold's cursor (``vision/harness/sim_bridge.py`` ``CrsimBridge``), with
:class:`BridgeEncoder`. That is the whole vision adapter: the vision path ends in
an engine board (events -> ``replay_from_seed`` -> ``Bridge``), and the env
encodes an engine board, so one encoder serves both. See the development notes §5 for
the field-by-field mapping and what vision cannot supply.
"""

import numpy as np

from crsim import env as _env
from crsim.bridge import card_name as _card_name

SLOTS = _env.SLOTS
N_UNIT_F = len(_env.UNIT_FEATURES)
N_TOWER_F = len(_env.TOWER_FEATURES)
N_HAND_F = len(_env.HAND_FEATURES)
N_SCALAR_F = len(_env.SCALAR_FEATURES)
CARD_VOCAB = _env.CARD_VOCAB
VOCAB_SIZE = len(_env.CARD_VOCAB)
OPP_DECK = _env.OPP_DECK
N_OPP_F = len(_env.OPP_INFO_FEATURES)
N_OPP_SCALAR_F = len(_env.OPP_SCALAR_FEATURES)


def feat_size(max_units=64):
    return (max_units * N_UNIT_F + 6 * N_TOWER_F + SLOTS * N_HAND_F + N_SCALAR_F
            + OPP_DECK * N_OPP_F + N_OPP_SCALAR_F)


def cards_size(max_units=64):
    return max_units + SLOTS + 1 + OPP_DECK


def pack(obs):
    """``(feat, cards, mask)`` of one env dict observation."""
    feat = np.concatenate([
        obs["units"].ravel(), obs["towers"].ravel(),
        obs["hand_info"].ravel(), obs["scalars"].ravel(),
        obs["opp_info"].ravel(), obs["opp_scalars"].ravel(),
    ]).astype(np.float32, copy=False)
    cards = np.concatenate([obs["unit_cards"], obs["hand"],
                            obs["opp_cards"]]).astype(np.int64, copy=False)
    return feat, cards, np.asarray(obs["action_mask"], dtype=np.int8)


def unpack_feat(feat, max_units=64):
    """Split a (batch of) ``feat`` back into units/towers/hand_info/scalars views
    (the first four blocks; :func:`unpack_opp` has the opponent model)."""
    lead = feat.shape[:-1]
    a = max_units * N_UNIT_F
    b = a + 6 * N_TOWER_F
    c = b + SLOTS * N_HAND_F
    d = c + N_SCALAR_F
    return (feat[..., :a].reshape(*lead, max_units, N_UNIT_F),
            feat[..., a:b].reshape(*lead, 6, N_TOWER_F),
            feat[..., b:c].reshape(*lead, SLOTS, N_HAND_F),
            feat[..., c:d])


def unpack_opp(feat, max_units=64):
    """(opp_info ``(..., 8, 4)``, opp_scalars ``(..., 2)``) of a (batch of) ``feat``."""
    lead = feat.shape[:-1]
    d = max_units * N_UNIT_F + 6 * N_TOWER_F + SLOTS * N_HAND_F + N_SCALAR_F
    e = d + OPP_DECK * N_OPP_F
    return feat[..., d:e].reshape(*lead, OPP_DECK, N_OPP_F), feat[..., e:]


class BridgeEncoder:
    """The env's observation of an arbitrary live ``crsim.bridge.Bridge``.

    ``env_kwargs`` must match the training env (``tile_size``, ``max_units``,
    ``observe_opponent_elixir``) so the arrays line up with the policy.

    Vision use (team 0 is the camera owner in the vision contract)::

        cb = CrsimBridge(); cb.fold(events)          # vision/harness/sim_bridge.py
        enc = BridgeEncoder()
        feat, cards, mask = enc.encode(cb._cursor, team=0,
                                       elixir=hud_elixir, hand=hud_hand)

    The fold injects plays without spending elixir or cycling the hand
    (docs/CONTRACT.md "Outcomes"), so the engine's own elixir is an upper bound
    and its hand is only right after a ``hand_change`` line. ``elixir`` (float,
    from the HUD) and ``hand`` (4 card names, from the HUD) override them: the
    scalar is replaced and every slot whose cost exceeds ``elixir`` is masked
    out. The encoder never mutates the bridge it reads.

    ``evo`` is the HUD's evolution readiness, as the client shows it on each card:
    5 entries (the 4 slots, then the next card), each ``None`` for a card with no
    evolution badge, else the fraction of its cycle pips filled (``1.0``: the
    evolved art is showing, the next play of it is evolved). The fold injects
    plays without counting cycles, so the engine's own counts (used when ``evo``
    is not given) are right only for plays it made itself; a slot the ``hand``
    override changes has no evolution unless ``evo`` says so.
    """

    def __init__(self, **env_kwargs):
        self.env = _env.CrsimEnv(**env_kwargs)

    def encode_dict(self, bridge, team=0, elixir=None, hand=None, evo=None):
        env = self.env
        env.bridge = bridge
        env._last_masks = {}
        env._units_dropped = 0
        try:
            obs = env._encode(bridge.snapshot(), team)
            if hand is not None:
                self._override_hand(obs, bridge, team, list(hand))
        finally:
            env.bridge = None
            env._last_masks = {}
        if evo is not None:
            self._override_evo(obs, list(evo))
        if elixir is not None:
            obs["scalars"][0] = env.elixir_scalar(elixir)
            for slot in range(SLOTS):
                cost = obs["hand_info"][slot, 0] * 10.0
                if cost > float(elixir) + 1e-6:
                    start = 1 + slot * env.n_tiles
                    obs["action_mask"][start:start + env.n_tiles] = 0
                    obs["hand_info"][slot, 1] = 0.0
        return obs

    def _override_hand(self, obs, bridge, team, hand):
        """Re-derive the slot rows the HUD hand disagrees with the engine on.

        The slot's tiles are the env's strict landing tiles for the HUD card
        (``CrsimEnv._card_tiles``), none during the battle-start lock or after
        the game; its elixir gate is applied by ``elixir`` afterwards. A Mirror
        the engine does not hold is masked out (its cost and placement follow a
        last play the fold may not know).
        """
        if len(hand) != SLOTS:
            raise ValueError("hand must be %d card names" % SLOTS)
        env = self.env
        battle = bridge.battle
        engine_hand = list(bridge.get_hand(team))
        # Vision writes card keys ("hog_rider"); the engine's tables use rows.
        hand = [None if c is None else _card_name(c) for c in hand]
        for slot, (card, held) in enumerate(zip(hand, engine_hand)):
            if _env.card_index(card) == _env.card_index(held):
                continue
            start = 1 + slot * env.n_tiles
            block = obs["action_mask"][start:start + env.n_tiles]
            obs["hand"][slot] = _env.card_index(card)
            block[:] = 0
            # The engine's evolution count belongs to the card it holds, not the HUD's.
            obs["hand_info"][slot, 3:] = 0.0
            if card is None:
                obs["hand_info"][slot, :3] = (0.0, 0.0, 1.0)
                continue
            kind = None if card == "Mirror" else env._placement_kind(team, card)
            cost = battle._cost(card) if kind is not None else 0
            if (kind is not None and cost <= battle.sides[team].whole_elixir()
                    and not battle.game_over and not _env.start_locked(battle)):
                # The env's own strict landing tiles for this card (the rule
                # _compute_mask uses; there was no card-blind troop mask).
                block[:] = env._card_tiles(team, card)
            obs["hand_info"][slot, :3] = (cost / 10.0, float(block.any()), 0.0)

    @staticmethod
    def _override_evo(obs, evo):
        """The HUD's evolution readiness (see the class docstring) into the obs."""
        if len(evo) != SLOTS + 1:
            raise ValueError("evo must be %d entries (4 slots, then the next card)"
                             % (SLOTS + 1))
        for slot, reading in enumerate(evo[:SLOTS]):
            obs["hand_info"][slot, 3:] = evo_columns(reading)
        obs["scalars"][-1] = evo_columns(evo[SLOTS])[2]

    def encode(self, bridge, team=0, elixir=None, hand=None, evo=None):
        return pack(self.encode_dict(bridge, team, elixir=elixir, hand=hand, evo=evo))


def evo_columns(reading):
    """(evo_slot, evo_progress, evo_ready) of one HUD evolution reading: ``None``
    (no badge) or the fraction of the cycle pips filled, 1.0 when ready."""
    if reading is None:
        return (0.0, 0.0, 0.0)
    progress = min(max(float(reading), 0.0), 1.0)
    return (1.0, progress, 1.0 if progress >= 1.0 - 1e-6 else 0.0)


def hud_evo(bridge, team=0):
    """The ``evo`` readings an exact HUD would give for ``bridge``'s own engine
    (4 slots, then the next card): what a test or a sim-driven client passes."""
    side = bridge.battle.sides[team]
    out = []
    for index in list(side.hand.slots) + [side.hand.queue[0] if side.hand.queue else -1]:
        if index < 0:
            out.append(None)
            continue
        badge, progress, _ = _env.evo_readiness(side, index)
        out.append(progress if badge else None)
    return out
