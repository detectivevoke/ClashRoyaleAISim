"""Harder conditions for the decision player: vision mistakes and slower reactions.

``harden(player, noise, delay_ms)`` wraps any ``env.Policy`` that reads its board through
``ctx`` (a ``decision.DecisionPlayer`` or the rules expert). With no noise and no delay it
returns the player itself.

**Noise.** The lookahead forks the battle in ``ctx._env.bridge`` and the opponent tracker
reads that battle's play log, so noise on ``obs`` alone would leave both with perfect
sight. :class:`Sight` instead builds a *seen battle* every step: a fork of the true one,
made wrong. The observation, the action mask, the tracker's log and every lookahead fork
come from that one battle, and the player gets no reference to the true one.

The rates are ``noise.VisionNoise``'s, drawn once per opponent play: a missed play is gone
from the board *and* the log for its whole life; a late one appears in both
``late_ticks`` after it was made; a shifted one keeps its offset; a misnamed one is
another card's body, under that name in the log. Bodies no play explains (death spawns,
spawner waves) are rolled as their own play, as in ``noise.py``. Our own elixir and hand
are misread per look. A tap on a misread slot plays the card really there, and a play
that the true board does not allow is lost.

Still unrealistically perfect: tower HP, the clock, our own units; a seen body's HP,
target, attack timer and buffs; every body of a seen play is seen; no invented units; a
late play's true time is known; our elixir between whole numbers; fights are predicted by
the very engine that plays them.

**Delay.** The board is read, then the play lands ``delay_steps`` + the extra steps later
and nothing else is decided meanwhile, so each play is as stale as the whole delay. The
player knows its (constant) delay: its lookahead starts from the landing time. Plays land
on env steps (250 ms), so ``delay_ms`` is rounded up to one.
"""

import math

from crsim import env as _env
from crsim.battle import resolve_card_row
from crsim.rl import noise as N
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H

STEP_MS = 250                 # one env step at the default frame_skip
SPAWN_TICKS = 10              # a new body belongs to a play of its card at most this long before the last look
RATES = ("miss_play", "tile_sigma", "wrong_card", "elixir_misread", "hand_misread")


def noise_from_spec(spec):
    """``"measured"``, ``"measured,scale=0.5"`` or ``"miss_play=0.2,late_ticks=10-30"``.
    ``scale`` multiplies every rate and the lateness."""
    kw, scale = {}, 1.0
    for part in filter(None, (spec or "").split(",")):
        key, sep, val = part.partition("=")
        if not sep and key in ("measured", "off"):
            kw["profile"] = key
        elif key == "scale" and sep:
            scale = float(val)
        elif key == "late_ticks" and sep:
            kw[key] = tuple(int(v) for v in val.split("-"))
        elif sep and key in RATES + ("tile_clip", "seed"):
            kw[key] = int(val) if key == "seed" else float(val)
        else:
            raise ValueError("unknown noise setting %r" % part)
    noise = N.VisionNoise.from_spec(kw)
    if scale != 1.0:
        scaled = {k: getattr(noise, k) * scale for k in RATES}
        scaled["late_ticks"] = tuple(round(t * scale) for t in noise.late_ticks)
        noise = N.replace(noise, **scaled)
    return noise


def delay_steps(delay_ms):
    return max(0, math.ceil(delay_ms / STEP_MS))


def harden(player, noise=None, delay_ms=0):
    noise, steps = noise_from_spec(noise), delay_steps(delay_ms)
    if steps and hasattr(player, "add_delay"):
        player.add_delay(steps * STEP_MS // 50)
    elif steps and hasattr(player, "cfg"):
        player.cfg.delay_steps += steps          # its lookahead then allows for it too
    elif steps:
        player = Late(player, steps)
    return Sight(player, noise) if noise.enabled else player


class _Wrapper(_env.Policy):
    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):                 # asked, errors, model_ms, deck...
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)


class Late(_Wrapper):
    """Lands a delay-unaware policy's plays ``steps`` env steps after they were chosen."""

    def __init__(self, inner, steps):
        super().__init__(inner)
        self.steps, self.held = steps, None

    def reset(self, seed=None):
        self.inner.reset(seed)
        self.held = None

    def act(self, obs, mask, ctx):
        if self.held is None:
            action = self.inner.act(obs, mask, ctx)
            if action:
                self.held = [self.steps, action]
            return 0
        self.held[0] -= 1
        if self.held[0]:
            return 0
        action, self.held = self.held[1], None
        return action if mask[action] else 0


def _remove(battle, unit):
    """Takes ``unit`` off the board as if it had never been there: no death effects."""
    unit.dead = True
    if unit.hp is not None:
        unit.hp.hit_points = 0
    unit.view.hit_points_present = False
    for chain in battle._all_chains():
        if chain.state.reference is unit.view:
            chain.state.reference = None
    battle._retire(unit)
    battle.units.remove(unit)
    battle.projectiles = [p for p in battle.projectiles
                          if p.owner is not unit and p.target is not unit]


class Sight(_Wrapper):
    """Shows ``inner`` a battle with the vision pipeline's mistakes in it."""

    _rng = N.VisionNoiseWrapper._rng             # the same draws, keyed by the episode seed
    _play = N.VisionNoiseWrapper._play

    def __init__(self, inner, noise):
        super().__init__(inner)
        self.noise = noise
        self._start()

    def _start(self):
        self.n_log = self.last_look = 0
        self.plays = []            # the opponent's true plays: (tick, card key, roll, log row)
        self.log = []              # the play log as seen, in the order it was seen
        self.waiting = []          # plays not seen yet
        self.rolls = {}            # unit id -> the roll of its play
        self._plays = {}           # VisionNoiseWrapper._play's memory
        self.trackers = {0: _env.OpponentTracker(), 1: _env.OpponentTracker()}

    def reset(self, seed=None):
        self.inner.reset(seed)
        self._start()

    def act(self, obs, mask, ctx):
        obs, ctx = self.look(ctx)
        return self.inner.act(obs, obs["action_mask"], ctx)

    # -- what is seen ------------------------------------------------------------------

    def _wrong(self, name, relabel):
        """The card key a misnamed ``name`` is taken for: a lookalike, else the same kind."""
        if relabel in self.noise._partners.get(_env.card_index(name), ()):
            return H.card_key(_env.CARD_VOCAB[relabel])

        def kind(k):
            return S._is_spell(k), H._is_building_card(k)
        pool = [k for k in sorted(S._meta_pool()) if kind(k) == kind(name) and k != H.card_key(name)]
        return pool[relabel % len(pool)]

    def _observe(self, battle, them):
        """Roll the plays and bodies new on the true board; extend the seen log."""
        for entry in battle.plays[self.n_log:]:
            t_ms, side, card, x, y = entry[:5]
            if side != them:
                self.log.append(entry)
                continue
            roll = self._play(them, card, t_ms // 50)
            _, _, dx, dy, relabel = roll
            x, y = self._shift(x, y, dx, dy)
            row = (t_ms, side, card if relabel is None else self._wrong(card, relabel), x, y)
            self.plays.append((t_ms // 50, H.card_key(card), roll, row))
            self.waiting.append(self.plays[-1])
        self.n_log = len(battle.plays)
        for p in list(self.waiting):
            if self._shown(p, battle.tick):
                self.log.append(p[3])
            if p[2][0] or self._shown(p, battle.tick):
                self.waiting.remove(p)
        for u in battle.units:
            if u.side != them or u.id in self.rolls or u.kind in ("princess", "king"):
                continue
            key = H.card_key(u.played_card or u.card)
            mine = [p for p in self.plays if p[1] == key and p[0] >= self.last_look - SPAWN_TICKS]
            self.rolls[u.id] = mine[-1] if mine else (
                battle.tick, key, self._play(them, u.card, battle.tick), None)
        self.last_look = battle.tick

    @staticmethod
    def _shown(play, tick):
        missed, delay = play[2][:2]
        return not missed and tick - play[0] >= delay

    @staticmethod
    def _shift(x, y, dx, dy):
        return (min(max(int(x + dx * 1000), 250), _env.ARENA_WIDTH - 250),
                min(max(int(y + dy * 1000), 250), _env.ARENA_HEIGHT - 250))

    def _effect_shown(self, name, tick):
        """Whether a spell effect in flight belongs to a play seen, under its own name."""
        mine = [p for p in self.plays if p[1] == H.card_key(name)] or self.plays
        return not mine or (self._shown(mine[-1], tick) and mine[-1][2][4] is None)

    def look(self, ctx):
        """(observation, context) of the seen battle."""
        self.env, team, them = ctx._env, ctx.team, 1 - ctx.team
        self._observe(self.env.bridge.battle, them)
        bridge = self.env.bridge.fork()
        b = bridge.battle
        self._spoil_board(bridge, them)
        self._spoil_hud(b.sides[team], team, b.tick)
        b.plays = list(self.log)
        # Both trackers start over on a new battle object; this one is the same match.
        mine, theirs = getattr(self.inner, "expert", self.inner), self.trackers[team]
        tracker = getattr(mine, "tracker", None)
        if tracker is not None and tracker.battle_id is not None:
            tracker.battle_id = id(b)
        if theirs.battle is not None:
            theirs.battle = b
        env = S._shell(self.env, bridge)
        env._trackers = self.trackers
        return env._encode(bridge.snapshot(), team), _env.PolicyContext(env, team)

    def _spoil_board(self, bridge, them):
        b = bridge.battle
        replaced = set()
        for u in list(b.units):
            if u.side != them or u.kind in ("princess", "king"):
                continue
            play = self.rolls[u.id]
            _, _, dx, dy, relabel = play[2]
            if not self._shown(play, b.tick):
                _remove(b, u)
                continue
            x, y = self._shift(u.entity.x, u.entity.y, dx, dy)
            if not u.entity.air and b.tile_map.is_water(x // 500, y // 500):
                x, y = u.entity.x, u.entity.y      # nobody reads a walker in the river
            if relabel is None:
                if (x, y) != (u.entity.x, u.entity.y):
                    bridge._move_body(u, (x, y))
                continue
            hp = u.hp.hit_points / max(u.hp.maximum, 1) if u.hp is not None else 1.0
            _remove(b, u)
            lookalike = relabel in self.noise._partners.get(_env.card_index(u.card), ())
            if not lookalike and id(play) in replaced:
                continue                           # a swarm read as a Golem is one Golem
            replaced.add(id(play))
            n = len(b.units)
            b._spawn(them, resolve_card_row(self._wrong(u.card, relabel)), x, y,
                     level=u.level, deploy_ms=0)
            for new in b.units[n:]:
                if new.hp is not None:
                    new.hp.hit_points = max(1, int(hp * new.hp.maximum))
        # Spells and drops in flight: seen with their play or not at all.
        def seen(name):
            return self._effect_shown(name, b.tick)
        b.projectiles = [p for p in b.projectiles if not p.cast
                         or getattr(p, "side", p.owner.side) != them
                         or seen(getattr(p, "spell_card", p.name))]
        b.pending_spawns = [e for e in b.pending_spawns
                            if e[1] != them or seen(e[11] if len(e) > 11 else e[2])]
        b.pending_spells = [e for e in b.pending_spells if e[1] != them or seen(e[2])]
        b.zones = [z for z in b.zones if z.side != them or seen(z.card)]
        b.bolt_areas = [a for a in b.bolt_areas if a["side"] != them or seen("Lightning")]
        b._rebuild_index()

    def _spoil_hud(self, side, team, tick):
        r = self._rng(2, team, tick)
        u_elixir, sign = r.random(2)
        misread, picks = r.random(_env.SLOTS), r.random(_env.SLOTS)
        if u_elixir < self.noise.elixir_misread:
            side.elixir = min(max(side.elixir + (10000 if sign < 0.5 else -10000), 0), 100000)
        hand = side.hand
        for s in range(_env.SLOTS):
            if misread[s] < self.noise.hand_misread and hand.slots[s] >= 0 and hand.queue:
                q = int(picks[s] * len(hand.queue))
                hand.slots[s], hand.queue[q] = hand.queue[q], hand.slots[s]
