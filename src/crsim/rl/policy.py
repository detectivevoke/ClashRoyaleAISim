"""The actor-critic over packed crsim observations (``crsim.rl.obs``).

Units: card embedding + 11 features -> per-unit MLP -> masked mean and max pool
(permutation-invariant over the unit list). Hand: the 5 card ids embedded with
the 4 slots' ``hand_info``. Opponent model: each seen opponent card's embedding
with its ``opp_info`` row (seen, plays since, maybe in hand, time since) through
a small MLP, sum-pooled, plus the elixir estimate. Towers and scalars go in as
they are. A two-layer trunk feeds the policy head and a value head.

Two policy heads (``head``, recorded in the checkpoint's ``config``):

- ``"flat"`` (the pilot's baseline): one logit per action of the env's
  ``Discrete(1 + 4 * n_tiles)``, masked with ``-1e9`` outside the legal set.
  A play's card is then in effect chosen in proportion to how many legal tiles
  it has, and the no-op is one logit among ~2,000.
- ``"factored"``: first *what* to do, then *where*.
  ``p(a) = p(slot) * p(tile | slot)``. The slot head has 5 options: the no-op
  and the 4 hand slots, each slot's logit computed from the trunk and that
  slot's card (embedding + ``hand_info``), so waiting is one of five choices and
  every affordable card competes on its own merit. The tile head is conditioned
  on the chosen card: a query from (trunk, card) dotted with per-tile features
  of a small conv net over the board (own / enemy units scattered on the
  18 x 32 tile grid, plus coordinates) and a learned per-tile embedding.

  Masks are exact: a slot is legal iff its block of the env mask has a legal
  tile, and the tile distribution of a slot is masked by that block, so the
  joint is zero exactly where the env mask is zero. ``forward`` returns the
  joint log-probabilities over the same flat ``Discrete`` space (illegal
  entries ``-1e9``), so sampling, ``log_softmax``, PPO ratios, entropy
  (``H(slot) + E[H(tile | slot)]``) and the evaluators work unchanged with
  either head.
"""

import torch
import torch.nn as nn

from crsim.rl import obs as _obs

NEG = -1e9
HEADS = ("flat", "factored")
# Board channels of the factored tile head's grid (per tile, summed over units).
_GRID_CH = 7   # own, enemy, enemy air, enemy building, own hp, enemy hp, deploying
_COORD_CH = 2


class ActorCritic(nn.Module):
    def __init__(self, n_actions, max_units=64, card_dim=16, unit_dim=64, hidden=256,
                 noop_bias=0.0, head="flat", grid_cols=18, conv_dim=32, vocab=None):
        super().__init__()
        if head not in HEADS:
            raise ValueError("head must be one of %s, got %r" % (HEADS, head))
        self.n_actions = n_actions
        self.max_units = max_units
        self.head = head
        self.config = {"n_actions": n_actions, "max_units": max_units, "card_dim": card_dim,
                       "unit_dim": unit_dim, "hidden": hidden, "noop_bias": noop_bias,
                       "head": head,
                       # The card vocabulary the embedding rows follow (sorted names, so
                       # new card data shifts ids); load_state remaps an older one.
                       "vocab": list(_obs.CARD_VOCAB)}
        self.card_emb = nn.Embedding(_obs.VOCAB_SIZE, card_dim)
        self.unit_mlp = nn.Sequential(
            nn.Linear(_obs.N_UNIT_F + card_dim, unit_dim), nn.ReLU(),
            nn.Linear(unit_dim, unit_dim), nn.ReLU())
        self.opp_mlp = nn.Sequential(nn.Linear(card_dim + _obs.N_OPP_F, unit_dim), nn.ReLU())
        flat_in = (3 * unit_dim + 6 * _obs.N_TOWER_F
                   + (_obs.SLOTS + 1) * card_dim + _obs.SLOTS * _obs.N_HAND_F + _obs.N_SCALAR_F
                   + _obs.N_OPP_SCALAR_F)
        self.trunk = nn.Sequential(nn.Linear(flat_in, hidden), nn.ReLU(),
                                   nn.Linear(hidden, hidden), nn.ReLU())
        self.v = nn.Linear(hidden, 1)
        nn.init.orthogonal_(self.v.weight, gain=1.0)
        nn.init.zeros_(self.v.bias)
        if head == "flat":
            self.pi = nn.Linear(hidden, n_actions)
            nn.init.orthogonal_(self.pi.weight, gain=0.01)
            nn.init.zeros_(self.pi.bias)
            # With ~1000-2000 legal plays and one no-op, a uniform init plays a card
            # almost every step and sits at 0 elixir. A no-op bias near log(#plays)
            # starts the policy at roughly "wait half the time".
            with torch.no_grad():
                self.pi.bias[0] = noop_bias
        else:
            self._init_factored(hidden, card_dim, grid_cols, conv_dim, noop_bias)

    # -- factored head ------------------------------------------------------------

    def _init_factored(self, hidden, card_dim, cols, conv_dim, noop_bias):
        self.config.update(grid_cols=cols, conv_dim=conv_dim)
        n_tiles = (self.n_actions - 1) // _obs.SLOTS
        if 1 + _obs.SLOTS * n_tiles != self.n_actions or n_tiles % cols:
            raise ValueError("n_actions %d is not 1 + 4 x (%d-column grid)" % (self.n_actions, cols))
        self.n_tiles, self.cols, self.rows = n_tiles, cols, n_tiles // cols
        slot_in = hidden + card_dim + _obs.N_HAND_F
        self.noop_head = nn.Linear(hidden, 1)
        self.slot_head = nn.Sequential(nn.Linear(slot_in, hidden // 2), nn.ReLU(),
                                       nn.Linear(hidden // 2, 1))
        self.conv = nn.Sequential(
            nn.Conv2d(_GRID_CH + _COORD_CH, conv_dim, 3, padding=1), nn.ReLU(),
            nn.Conv2d(conv_dim, conv_dim, 3, padding=1), nn.ReLU(),
            nn.Conv2d(conv_dim, conv_dim, 3, padding=1), nn.ReLU())
        self.tile_emb = nn.Parameter(torch.zeros(n_tiles, conv_dim))
        self.tile_query = nn.Sequential(nn.Linear(slot_in, hidden), nn.ReLU(),
                                        nn.Linear(hidden, 2 * conv_dim))
        ys, xs = torch.meshgrid(torch.linspace(0, 1, self.rows), torch.linspace(0, 1, cols),
                                indexing="ij")
        self.register_buffer("coords", torch.stack([xs, ys])[None], persistent=False)
        for last in (self.noop_head, self.slot_head[-1], self.tile_query[-1]):
            nn.init.orthogonal_(last.weight, gain=0.01)
            nn.init.zeros_(last.bias)
        with torch.no_grad():
            self.noop_head.bias[0] = noop_bias

    def _grid(self, units):
        """(B, 7, rows, cols) unit sums per tile, in the learner's perspective."""
        b, mu, _ = units.shape
        present = units[..., 0]
        enemy = units[..., 1] * present
        own = (1.0 - units[..., 1]) * present
        hp = units[..., 5]
        ch = torch.stack([own, enemy, enemy * units[..., 6], enemy * units[..., 7],
                          own * hp, enemy * hp, present * units[..., 8]], dim=-1)  # (B, mu, 7)
        col = (units[..., 2] * self.cols).long().clamp(0, self.cols - 1)
        row = (units[..., 3] * self.rows).long().clamp(0, self.rows - 1)
        tile = (row * self.cols + col) * (present > 0)   # absent rows add zeros at tile 0
        grid = units.new_zeros(b, self.n_tiles, _GRID_CH)
        grid.scatter_add_(1, tile[..., None].expand(-1, -1, _GRID_CH), ch)
        return grid.transpose(1, 2).reshape(b, _GRID_CH, self.rows, self.cols)

    def _factored_logp(self, h, units, hand, hand_info, mask):
        b = h.shape[0]
        S, T = _obs.SLOTS, self.n_tiles
        slot_x = torch.cat([h[:, None].expand(-1, S, -1), self.card_emb(hand[:, :S]), hand_info],
                           dim=-1)                                           # (B, S, in)
        tile_mask = mask[:, 1:].reshape(b, S, T) != 0
        slot_ok = tile_mask.any(-1)
        slot_logits = torch.cat([self.noop_head(h), self.slot_head(slot_x).squeeze(-1)], dim=-1)
        slot_logits = slot_logits.masked_fill(
            torch.cat([slot_ok.new_ones(b, 1), slot_ok], dim=-1) == 0, NEG)
        slot_lp = torch.log_softmax(slot_logits, -1)                         # (B, 1 + S)
        grid = self._grid(units)
        feat = self.conv(torch.cat([grid, self.coords.expand(b, -1, -1, -1)], 1))
        feat = feat.flatten(2).transpose(1, 2)                               # (B, T, C)
        q = self.tile_query(slot_x)                                          # (B, S, 2C)
        c = feat.shape[-1]
        tile_logits = (torch.einsum("bsc,btc->bst", q[..., :c], feat)
                       + torch.einsum("bsc,tc->bst", q[..., c:], self.tile_emb))
        tile_lp = torch.log_softmax(tile_logits.masked_fill(~tile_mask, NEG), -1)
        joint = slot_lp[:, 1:, None] + tile_lp                               # (B, S, T)
        joint = joint.masked_fill(~tile_mask, NEG)
        return torch.cat([slot_lp[:, :1], joint.reshape(b, S * T)], dim=-1)

    # -- shared -------------------------------------------------------------------

    def forward(self, feat, cards, mask):
        """(logits, value). For the factored head the logits are the joint
        log-probabilities, already normalised over the legal set."""
        units, towers, hand_info, scalars = _obs.unpack_feat(feat, self.max_units)
        mu = self.max_units
        unit_cards, hand = cards[:, :mu], cards[:, mu:mu + _obs.SLOTS + 1]
        opp_info, opp_scalars = _obs.unpack_opp(feat, self.max_units)
        opp = self.opp_mlp(torch.cat([self.card_emb(cards[:, mu + _obs.SLOTS + 1:]), opp_info],
                                     dim=-1))
        opp = (opp * opp_info[..., :1]).sum(1)   # only the seen cards
        u = self.unit_mlp(torch.cat([units, self.card_emb(unit_cards)], dim=-1))
        present = units[..., :1]
        n = present.sum(1).clamp(min=1.0)
        mean = (u * present).sum(1) / n
        mx = (u * present).max(1).values   # u >= 0 (ReLU), so a zeroed row never wins
        x = torch.cat([mean, mx, opp, towers.flatten(1), self.card_emb(hand).flatten(1),
                       hand_info.flatten(1), scalars, opp_scalars], dim=-1)
        h = self.trunk(x)
        if self.head == "flat":
            logits = self.pi(h).masked_fill(mask == 0, NEG)
        else:
            logits = self._factored_logp(h, units, hand, hand_info, mask)
        return logits, self.v(h).squeeze(-1)

    @torch.no_grad()
    def act(self, feat, cards, mask, greedy=False):
        logits, value = self.forward(feat, cards, mask)
        if greedy:
            action = logits.argmax(-1)
        else:
            action = torch.distributions.Categorical(logits=logits).sample()
        logp = torch.log_softmax(logits, -1).gather(-1, action[:, None]).squeeze(-1)
        return action, logp, value


def load_state(model, state, saved_vocab=None):
    """``model.load_state_dict(state)``, remapping the card embedding by name when the
    checkpoint was saved with another card vocabulary (``config["vocab"]``): rows of
    names both know are copied, new names get the old ``<unknown>`` row."""
    w = state.get("card_emb.weight")
    vocab = list(_obs.CARD_VOCAB)
    if w is not None and saved_vocab is not None and list(saved_vocab) != vocab:
        if w.shape[0] != len(saved_vocab):
            raise ValueError("card_emb has %d rows, its vocab %d" % (w.shape[0], len(saved_vocab)))
        old = {name: i for i, name in enumerate(saved_vocab)}
        unknown = old.get("<unknown>", 1)
        idx = torch.tensor([old.get(name, unknown) for name in vocab], dtype=torch.long)
        state = dict(state)
        state["card_emb.weight"] = w[idx].clone()
    elif w is not None and w.shape[0] != len(vocab):
        raise ValueError("checkpoint card vocabulary has %d rows, this build %d, and the "
                         "checkpoint does not record its vocab (config['vocab'])"
                         % (w.shape[0], len(vocab)))
    model.load_state_dict(state)
    return model


def to_tensors(feat, cards, mask, device):
    return (torch.as_tensor(feat, device=device),
            torch.as_tensor(cards, device=device),
            torch.as_tensor(mask, device=device))
