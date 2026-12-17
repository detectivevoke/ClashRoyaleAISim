"""Training-time observation noise that mimics the vision pipeline's errors.

A policy trained on the exact sim sees every unit the instant it is played, at
its true tile, with its true card, plus the exact elixir and hand. Through
vision it sees a fold of *detected plays*: some plays are
never detected, a detected one shows up late, at a slightly wrong tile, now and
then as the wrong card, and the HUD elixir and hand readers misread a little.
:class:`VisionNoiseWrapper` puts those errors into ``CrsimEnv``'s observation.

Default off: ``VisionNoise.off()`` (every rate 0) is the identity, bit for bit.
``VisionNoise.measured()`` is the profile below. Each figure is the measured
number it was taken from; the source is beside it.

=================  =========  ======================================================
error              measured   source
=================  =========  ======================================================
missed play        0.311      1 - 0.689: ``D`` detector (proposal AND spawn gate) on
                              13,125 public tracks, the development notes §3
late play          10-30 tk   the log gate confirms a play about one deploy (20 ticks)
                              after it lands (docs/CONTRACT.md D1, sim_bridge.py),
                              +-10 ticks play-tick error at 2 fps (GOLD §4 tick-tol)
tile error         0.5 sd     eval tolerance 1.0 tile (GOLD §4 tile-tol); a normal
                   clip 1.0   with sd 0.5 puts 95% of plays inside it
wrong card         0.039      ``wrong-class`` 21/535 targets, the development notes
                              §6.2; partners from VISION_PLAN §15.2 (Minion/Bat/
                              Skeleton, Goblin/Spear Goblin), the wizard->witch repair
                              (vision/STATE.md) and README's Battle Ram/Elixir Golem
                              double box
elixir misread     0.010      NumberDetector 0.990 on the reference setup
                              (VISION_PLAN §20 Q5); a misread is +-1
hand slot misread  0.033      open-set hand reader 96.7% (VISION_PLAN §20 Q3). The
                              closed-set reader measured 100% on the reference
                              frames but is unvalidated on our HUD, so the open-set
                              figure is the default
=================  =========  ======================================================

How each error reaches the observation:

* Missed / late / tile / card errors are decided once per **play**, not per
  frame: the fold places every body of a play from one event, so a play missed
  stays missed for its whole life, and a tile error moves every body of it by
  the same offset for as long as it lives. A play is the bodies of one team and
  card first seen on the same decision tick.
* Only the opponent's plays are noised by default (``teams="enemy"``): the
  learner's own plays are the actions it sent. ``teams="both"`` noises both.
* The elixir error changes ``scalars[0]``; a low read also masks out the slots
  it can no longer afford, exactly as ``BridgeEncoder(elixir=...)`` does live. A
  high read changes only the scalar (live, the engine's elixir is the upper
  bound, so the mask cannot grow).
* A hand misread replaces the slot's card id and cost with another card of the
  same deck (the reader is deck-restricted, so it confuses within the deck). The
  mask is untouched: the action is a tap on the slot, which plays the real card.
* The opponent's observation (self-play ``opp_*``) is never noised.

Determinism: every draw comes from a generator keyed by ``(seed, the env's
episode seed, ...)`` through ``crsim.seeding``, so the same env seed and actions
give the same noisy observations, whatever the worker layout or call order.
"""

from dataclasses import dataclass, field, replace

import numpy as np

from crsim import env as _env
from crsim.seeding import rng as _seeded_rng

#: Unit-row confusion pairs (both directions). Rows as the snapshot spells them.
CONFUSION_PAIRS = (
    ("Minion", "Bat"),
    ("Bat", "Skeleton"),
    ("Minion", "Skeleton"),
    ("Goblin", "SpearGoblin"),
    ("Wizard", "Witch"),
    ("BattleRam", "ElixirGolem"),
)

_TEAMS = ("enemy", "both")


def _partners(pairs):
    out = {}
    for a, b in pairs:
        for x, y in ((a, b), (b, a)):
            out.setdefault(_env.card_index(x), []).append(_env.card_index(y))
    return {k: tuple(sorted(set(v))) for k, v in out.items()}


@dataclass(frozen=True)
class VisionNoise:
    """The error rates (see the module docstring for where each comes from)."""

    miss_play: float = 0.0
    late_ticks: tuple = (0, 0)
    tile_sigma: float = 0.0
    tile_clip: float = 1.0
    wrong_card: float = 0.0
    confusion: tuple = CONFUSION_PAIRS
    elixir_misread: float = 0.0
    hand_misread: float = 0.0
    teams: str = "enemy"
    seed: int = 0
    _partners: dict = field(default=None, compare=False, repr=False)

    def __post_init__(self):
        for name in ("miss_play", "wrong_card", "elixir_misread", "hand_misread"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError("%s must be a probability, got %r" % (name, value))
        lo, hi = self.late_ticks
        if not 0 <= lo <= hi:
            raise ValueError("late_ticks must be (lo, hi) with 0 <= lo <= hi")
        if self.tile_sigma < 0 or self.tile_clip < 0:
            raise ValueError("tile_sigma and tile_clip must be >= 0")
        if self.teams not in _TEAMS:
            raise ValueError("teams must be one of %s" % (_TEAMS,))
        object.__setattr__(self, "late_ticks", (int(lo), int(hi)))
        object.__setattr__(self, "_partners", _partners(self.confusion))

    @classmethod
    def off(cls, **kw):
        return cls(**kw)

    @classmethod
    def measured(cls, **kw):
        base = dict(miss_play=0.311, late_ticks=(10, 30), tile_sigma=0.5, tile_clip=1.0,
                    wrong_card=0.039, elixir_misread=0.010, hand_misread=0.033)
        base.update(kw)
        return cls(**base)

    @classmethod
    def from_spec(cls, spec, seed=0):
        """``None``/``"off"`` -> off, ``"measured"`` -> measured, a dict -> fields,
        a ``VisionNoise`` -> itself. The CLI's ``--obs-noise`` goes through here."""
        if isinstance(spec, VisionNoise):
            return spec
        if spec in (None, "", "off"):
            return cls.off(seed=seed)
        if spec == "measured":
            return cls.measured(seed=seed)
        if isinstance(spec, dict):
            kw = dict(spec)
            profile = kw.pop("profile", "off")
            kw.setdefault("seed", seed)
            if "late_ticks" in kw:
                kw["late_ticks"] = tuple(kw["late_ticks"])
            if "confusion" in kw:
                kw["confusion"] = tuple(tuple(p) for p in kw["confusion"])
            return cls.measured(**kw) if profile == "measured" else cls(**kw)
        raise ValueError("unknown obs-noise spec %r" % (spec,))

    @property
    def enabled(self):
        return bool(self.miss_play or self.late_ticks[1] or self.tile_sigma
                    or self.wrong_card or self.elixir_misread or self.hand_misread)

    def with_seed(self, seed):
        return replace(self, seed=int(seed))


class VisionNoiseWrapper:
    """``CrsimEnv`` with :class:`VisionNoise` applied to the learner's observation.

    Behaves as the env it wraps (attribute access is delegated). The noise is
    applied inside the env's encoder, so ``reset``/``step``/``_encode`` return the
    noisy view for the learner team and the exact view for the opponent.
    """

    def __init__(self, env, noise):
        self.__dict__["env"] = env
        self.__dict__["noise"] = VisionNoise.from_spec(noise)
        self.__dict__["_exact_encode"] = env._encode
        self.__dict__["_bridge"] = None
        self.__dict__["_first_seen"] = {}
        self.__dict__["_plays"] = {}
        self.__dict__["stats"] = env.stats
        env.stats.update({"noise_hidden_units": 0, "noise_relabelled_units": 0,
                          "noise_elixir_misreads": 0, "noise_hand_misreads": 0})
        if self.noise.enabled:
            env._encode = self._encode

    def __getattr__(self, name):
        return getattr(self.env, name)

    def __setattr__(self, name, value):
        setattr(self.env, name, value)

    # -- the env API, delegated --------------------------------------------------

    def reset(self, *args, **kwargs):
        return self.env.reset(*args, **kwargs)

    def step(self, action):
        return self.env.step(action)

    # -- noise ---------------------------------------------------------------------

    def _rng(self, *key):
        episode = self.env._episode_seed or 0
        return _seeded_rng([int(self.noise.seed) & 0xFFFFFFFF, int(episode) & 0xFFFFFFFF]
                           + [int(k) & 0xFFFFFFFF for k in key])

    def _new_episode(self):
        d = self.__dict__
        d["_bridge"] = self.env.bridge
        d["_first_seen"] = {}
        d["_plays"] = {}

    def _play(self, team, card, first_tick):
        """The per-play decision: (missed, delay ticks, dx, dy, relabel id or None)."""
        key = (team, card, first_tick)
        play = self._plays.get(key)
        if play is None:
            noise = self.noise
            card_id = _env.card_index(card)
            r = self._rng(1, team, card_id, first_tick)
            u_miss, u_wrong = r.random(), r.random()
            lo, hi = noise.late_ticks
            delay = int(r.integers(lo, hi + 1)) if hi else 0
            dx, dy = r.normal(0.0, 1.0, 2) * noise.tile_sigma if noise.tile_sigma else (0.0, 0.0)
            if noise.tile_clip:
                dx = float(np.clip(dx, -noise.tile_clip, noise.tile_clip))
                dy = float(np.clip(dy, -noise.tile_clip, noise.tile_clip))
            relabel = None
            if u_wrong < noise.wrong_card:
                partners = noise._partners.get(card_id)
                if partners:
                    relabel = partners[int(r.integers(len(partners)))]
                else:
                    relabel = int(r.integers(2, len(_env.CARD_VOCAB) - 1))
                    if relabel >= card_id:
                        relabel += 1
            play = (u_miss < noise.miss_play, delay, float(dx), float(dy), relabel)
            self._plays[key] = play
        return play

    def _encode(self, snap, team):
        env = self.env
        if team != env.agent_team:
            return self._exact_encode(snap, team)
        if env.bridge is not self._bridge:
            self._new_episode()
        noise = self.noise
        tick = snap["tick"]
        kept, relabels = [], []
        for row in snap["units"]:
            uid = row["unit_id"]
            first = self._first_seen.setdefault(uid, tick)
            if noise.teams == "enemy" and row["team"] == team:
                kept.append(row)
                relabels.append(None)
                continue
            missed, delay, dx, dy, relabel = self._play(row["team"], row["card"], first)
            if missed or tick - first < delay:
                env.stats["noise_hidden_units"] += 1
                continue
            if dx or dy:
                row = dict(row)
                row["x"] = int(np.clip(row["x"] + dx * 1000.0, 0, _env.ARENA_WIDTH - 1))
                row["y"] = int(np.clip(row["y"] + dy * 1000.0, 0, _env.ARENA_HEIGHT - 1))
            kept.append(row)
            relabels.append(relabel)
        noisy = dict(snap)
        noisy["units"] = kept
        obs = self._exact_encode(noisy, team)
        for i, relabel in enumerate(relabels[:env.max_units]):
            if relabel is not None:
                obs["unit_cards"][i] = relabel
                env.stats["noise_relabelled_units"] += 1
        self._hud(obs, team, tick)
        return obs

    def _hud(self, obs, team, tick):
        noise = self.noise
        env = self.env
        r = self._rng(2, tick)
        u_elixir, sign = r.random(), r.random()
        hand_draws = r.random(_env.SLOTS)
        picks = r.random(_env.SLOTS)
        if u_elixir < noise.elixir_misread:
            env.stats["noise_elixir_misreads"] += 1
            # The scalar is float32 (0.7 * 10 = 6.9999999); 1e-6 keeps a whole
            # HUD value whole before the +-1 misread.
            whole = float(np.floor(float(obs["scalars"][0]) * 10.0 + 1e-6))
            read = float(np.clip(whole + (1.0 if sign < 0.5 else -1.0), 0.0, 10.0))
            obs["scalars"][0] = read / 10.0
            if read < whole:
                for slot in range(_env.SLOTS):
                    if obs["hand_info"][slot, 0] * 10.0 > read + 1e-6:
                        start = 1 + slot * env.n_tiles
                        obs["action_mask"][start:start + env.n_tiles] = 0
                        obs["hand_info"][slot, 1] = 0.0
        if noise.hand_misread:
            battle = env.bridge.battle
            held = set(int(h) for h in obs["hand"][:_env.SLOTS])
            deck = sorted({_env.card_index(c.name) for c in battle.sides[team].deck} - held)
            names = {_env.card_index(c.name): c.name for c in battle.sides[team].deck}
            for slot in range(_env.SLOTS):
                if hand_draws[slot] < noise.hand_misread and obs["hand"][slot] and deck:
                    wrong = deck[int(picks[slot] * len(deck))]
                    obs["hand"][slot] = wrong
                    obs["hand_info"][slot, 0] = battle._cost(names[wrong]) / 10.0
                    env.stats["noise_hand_misreads"] += 1


def wrap(env, noise):
    """``env`` itself when ``noise`` is off, else a :class:`VisionNoiseWrapper`."""
    noise = VisionNoise.from_spec(noise)
    return VisionNoiseWrapper(env, noise) if noise.enabled else env
