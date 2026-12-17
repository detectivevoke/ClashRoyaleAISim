"""A player whose moves are chosen by an off-the-shelf *decision model* (docs/AI.md).

A decision model (any model served behind the same HTTP shape) reads a ``state`` and a question with
a fixed list of options and returns a probability per option. It writes no text. Nothing
here is trained: what the player knows is the briefing, the options and their facts.

One decision:

1. ``board_state``   the board as JSON, from what a player can see (the observation and
   the public play log; never the opponent's hand or elixir).
2. ``build_options`` the plays on offer. ``candidates``: the search's pruned plays
   (``crsim.rl.search.candidates``). ``broad``: every playable card at each named spot.
3. ``lookahead``     (optional) each option is played on an exact fork of the battle and
   stepped ``horizon`` ticks against a *sampled* opponent; the outcome becomes facts in
   the option's text. All options meet the same samples, so their facts are comparable.
   ``margin`` then drops every option that simulates clearly worse than the best one.
4. ``staged``        (optional) the model first picks an intent (defend, attack...), and
   only that intent's options are offered next.
5. A *selector* picks one option; the play lands ``delay_steps`` env steps later, because
   the real game does not pause while a model thinks.

Selectors: ``HTTPSelector`` (any ``/v1/systemone`` server), and the controls that say how
much of a result is the model's own: ``random`` (uniform over the same options), ``prior``
(the rules' ordering) and ``lookahead`` (the best simulated outcome, no model).

``make_player("random")``, ``make_player("lookahead:horizon=80")``,
``make_player("http:source=broad,staged=1")``.
"""

import copy
import json
import math
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

import numpy as np

from crsim import env as _env
from crsim.bridge import Bridge
from crsim.rl import bots as B
from crsim.rl import decision_prompts as P
from crsim.rl import decision_afford as DA
from crsim.rl import decision_hold as DH
from crsim.rl import decision_siege as DG
from crsim.rl import decision_exposed
from crsim.rl import decision_vision as DV
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

TILE = 1000.0
WAIT = "wait"
QUESTION = "decision"

BRIEFING = {
    "game": "Clash Royale: a real-time 1v1 card battle. Destroy more enemy crown towers than you lose. "
            "Destroying the king tower wins at once.",
    "arena": "18 tiles wide, 32 long. You are at the bottom. A river crosses the middle; ground troops "
             "cross at the left or right bridge. One princess tower guards each lane; the king tower is "
             "behind them.",
    "elixir": "Cards cost elixir, 10 is the cap and elixir gained at the cap is lost. Spending less than the "
              "opponent to cancel their play is the main way to get ahead.",
    "our_deck": "2.8 Hog cycle: Hog Rider (the win condition; runs to buildings only), Musketeer, Knight, "
                "Cannon, Ice Spirits, Skeletons, Fireball, The Log.",
    "plan": [
        "Answer a real threat first, with the cheapest play that stops it.",
        "Cannon in the centre pulls troops that only attack buildings.",
        "Send the Hog when the opponent's counters to it are out of hand or they are low on elixir.",
        "Do not send the Hog alone into a counter they hold, unless you are about to leak elixir.",
        "Use Fireball and The Log for good value, or to finish a tower.",
        "With nothing to answer, cycle cheap cards rather than sit at 10 elixir; otherwise wait.",
    ],
}

INSTRUCTIONS = (
    "You are playing the side called `mine` in a live match. `briefing` explains the game and the plan for "
    "our deck; the rest of the state is the board now. Positions are in tiles; larger y is closer to the "
    "enemy. Choose the option that most improves our chance of winning."
)
LOOKAHEAD_INSTRUCTIONS = (
    " `simulated` is what a simulation of the next %.1f seconds predicts for each option, against a guess of "
    "the opponent's hidden hand. `balance` runs from -1 (bad for us) to 1 (good) and sums up towers, units "
    "and elixir. It is short-sighted and it can be wrong about the opponent."
)
INTENTS = {
    "defend": "Place a card against enemy units that threaten our towers.",
    "attack": "Commit to damaging an enemy tower now.",
    "spell": "Cast a damage spell on enemy units or a tower.",
    "cycle": "Play a card with no immediate target, to set up or to avoid wasting elixir.",
    WAIT: "Play nothing now and keep the elixir.",
}


@dataclass
class DecisionConfig:
    source: str = "candidates"    # "candidates" (pruned plays) or "broad" (every card, named spots)
    horizon: int = 60             # lookahead ticks per option (20 = 1 s); 0: no lookahead
    margin: float = -1.0          # offer only options this close to the best simulated balance (<0: all)
    guesses: int = 1              # lookahead: sampled opponent hands per option
    staged: bool = False          # ask for an intent first, then offer only its options
    ask_every: int = 4            # env steps between questions (4 = 1 s at frame_skip 5)
    delay_steps: int = 1          # env steps between the question and the play landing
    max_options: int = 24
    briefing: bool = True         # send BRIEFING with the state
    units: float = 1.0            # worth of troops on the board in the simulated score (1: their elixir)
    weight: float = 0.0           # >0: pick by simulated score + weight * log(model probability)
    prompt: str = "full"          # how the request is worded (decision_prompts.PROMPTS)
    # Longer predictions (crsim.rl.decision_lookahead); these defaults: add_lookahead as is.
    follow: str = "idle"          # our side after the option: "idle" or "rules"
    score_every: int = 0          # score every so many ticks and average; 0: at the end only
    score: str = "basic"          # "basic", "strategic", "lead" (decision_lookahead), "cost", "pro" (leaf_values)
    deep: int = 0                 # second stage: run the best `top` options on to this tick
    top: int = 3
    deep_guesses: int = 0         # opponents per option in the second stage, if over `guesses`
    plan: str = ""                # game plan (crsim.rl.decision_plan): "advise" or "constrain"
    planner: str = "prior"        # who picks the plan: "prior" (rules), "random" or "http"
    plan_every: int = 15          # seconds between plan questions
    opponent: str = "script"      # who plays the simulated opponent: "script", "habits", "pro" (rl.opponent), "sharp" or "snipe"
    next_play: str = ""           # who guesses the opponent's next play: "prior", "random", "http"
    # What the prediction leaves out (crsim.rl.decision_hold), in elixir; 0: off.
    hold: float = 0.0             # weight of keeping a spell or building for a card they have shown
    hog: float = 0.0              # Hog: gains this when its known counters are out, loses it when not
    edge: float = 0.0             # a play must beat waiting by this (half in double elixir) ...
    edge_full: float = 9.0        # ... below this much elixir (the Hog is exempt)
    last: float = 0.0             # weight of the last elixir: going below what they can spend costs more and more
    pull: float = 0.0             # Hog: weight of what it still loses to a standing building after the look
    send: float = 0.0             # Hog: weight of what it should still do after the look, given their likely answers
    reserve: float = 0.0          # weight of keeping cards and elixir for what they can play now
    flight: int = 0               # with a Goblin Barrel in the air, look this far past its landing (ticks)
    guard: float = 0.0            # damage to our towers counts 1 + this times
    ties: bool = False            # rounding noise is a tie: the rules' order decides, not the 16th digit
    incoming: bool = False        # offer timed answers to a Goblin Barrel in the air, pairs too
    spots: bool = False           # offer troops in the middle, ahead of the back
    # After ``horizon`` nobody plays another card for ``quiet`` ticks and the board plays itself out;
    # its score then counts ``tail``, the score at ``horizon`` the rest (tools/card_horizon.py: why).
    quiet: int = 0
    tail: float = 0.5
    siege: int = 0                # look this many ticks ahead while an X-Bow reaches our tower (decision_siege)
    # Found in games lost to ``hard_any`` (crsim.rl.decision_afford); 0: off.
    afford: float = 0.0           # weight of the elixir that the answer to what is coming needs
    walls: bool = False           # more tiles for a building while something is on its way
    crossing: int = 0             # look this many ticks ahead while a troop is crossing the river
    bell: bool = False            # near the end of overtime the tie-breaker is the score (decision_bell)
    # What human testers punished (crsim.rl.decision_exposed); 0: off.
    exposed: float = 0.0          # share of what one big spell of theirs would gain that counts against us
    king: float = 0.0             # elixir it costs to wake a king tower
    paid: float = 0.0             # share of the elixir they spend in the simulation that counts for us
    bank: float = 0.0             # price of spending from a small purse (decision_hold.bank_cost)
    # Both sides play on (crsim.rl.decision_far); 0: off.
    far: int = 0                  # run the best options on to this tick
    far_top: int = 3              # ... this many, waiting and the best Hog besides
    far_foes: int = 3             # ... against this many opponents
    far_weight: float = 0.5       # share of the far score in the mix
    runner: bool = False          # the best win condition play always gets the wide look
    edge_double: float = 0.5      # share of ``edge`` (and ``last``) that counts from double elixir on
    # Look as far and as widely as what is coming asks for (crsim.rl.decision_vision); 0: off.
    clock: int = 0                # look until the next enemy troop is at our tower, if that is within this many ticks
    pad: int = 40                 # ... and this many ticks more
    breadth: int = 0              # then judge this many options with what we can still play later
    moments: int = 2              # ... at this many later times
    answers: int = 6              # ... this many later plays at each
    foes: int = 3                 # ... against this many opponents
    futures: int = 0              # ... that stand for so many drawn from what strong players do next (push_prior)
    keep: float = 0.0             # elixir by which another play must beat the plan made while it was coming
    contact: int = 0              # ... also while a troop is at our tower, looking this many ticks ahead
    distinct: bool = False        # ... options that came to the same thing count as one of the ``breadth``
    lean: float = 0.3             # ... leaning this much from their mean to the worst
    gain: float = 1.0             # share of a better end that counts: nobody answers our attack there either


def config_from_spec(spec):
    cfg = DecisionConfig()
    for part in filter(None, (spec or "").replace("+", ",").split(",")):
        key, sep, val = part.partition("=")
        if not sep or not hasattr(cfg, key):
            raise ValueError("unknown decision setting %r" % part)
        cur = getattr(cfg, key)
        if isinstance(cur, bool):
            val = val not in ("0", "false", "False", "")
        elif isinstance(cur, int):
            val = int(val)
        elif isinstance(cur, float):
            val = float(val)
        setattr(cfg, key, val)
    if cfg.source not in ("candidates", "broad"):
        raise ValueError("source must be 'candidates' or 'broad', not %r" % cfg.source)
    if cfg.margin >= 0 and cfg.horizon <= 0:
        raise ValueError("margin needs horizon > 0")
    if cfg.weight < 0 or (cfg.weight > 0 and (cfg.horizon <= 0 or cfg.staged)):
        raise ValueError("weight must be positive, with horizon > 0 and without staged")
    if cfg.opponent not in S.OPPONENTS:
        raise ValueError("opponent must be one of %s, not %r" % (", ".join(S.OPPONENTS), cfg.opponent))
    if cfg.prompt not in P.PROMPTS:
        raise ValueError("prompt must be one of %s, not %r" % (", ".join(P.PROMPTS), cfg.prompt))
    from crsim.rl import decision_lookahead
    decision_lookahead.check(cfg)
    DH.check(cfg)
    DG.check(cfg)
    DA.check(cfg)
    DV.check(cfg)
    from crsim.rl import decision_far
    decision_far.check(cfg)
    return cfg


# -- the state ------------------------------------------------------------------------

def _tiles(x, y):
    return [round(float(x) / TILE, 1), round(float(y) / TILE, 1)]


def _unit(r):
    return {"unit": H.card_key(r["row"]), "at": _tiles(r["x"], r["y"]),
            "lane": "left" if r["x"] < B.W / 2 else "right",
            "side": "ours" if r["y"] < B.RIVER_Y else "theirs",
            "health": round(r["frac"], 2), "flies": bool(r["air"]), "building": bool(r["building"])}


def board_state(view, expert, cfg):
    """The board as a JSON-ready dict, from public information only."""
    names = ("left", "right", "king")
    tracker = expert.tracker
    state = {
        "time_s": int(view.tick / B.TICKS_PER_S),
        "phase": "overtime" if view.overtime else ("double elixir" if view.double else "single elixir"),
        "mine": {
            "elixir": round(view.elixir, 1),
            "hand": [{"card": H.card_key(s.info.row), "cost": int(s.cost), "affordable": s.playable}
                     for s in view.slots],
            "towers": {n: round(f, 2) if a else 0 for n, (a, f) in zip(names, view.own_towers)},
            "units": [_unit(r) for r in view.own if r["row"] not in ("KingTower", "PrincessTower")],
        },
        "enemy": {
            "towers": {n: round(f, 2) if a else 0 for n, (a, f) in zip(names, view.enemy_towers)},
            "units": [_unit(r) for r in view.enemy if r["row"] not in ("KingTower", "PrincessTower")],
        },
    }
    if tracker is not None:
        state["enemy"].update({
            "elixir_estimate": round(tracker.elixir, 1),
            "cards_seen": tracker.seen(),
            "hog_counters_maybe_in_hand": tracker.counters_in_hand(),
            "last_plays": [k for _, k, _, _ in tracker.history[-4:]],
        })
    if cfg.briefing:
        state = {"briefing": BRIEFING, **state}
    return state


# -- the options ----------------------------------------------------------------------

SPOTS = {                          # our half, in our coordinates
    "left bridge": (B.LANE_X[0], B.BRIDGE_Y), "right bridge": (B.LANE_X[1], B.BRIDGE_Y),
    "in front of our left tower": (B.LANE_X[0], 9500.0),
    "in front of our right tower": (B.LANE_X[1], 9500.0),
    "centre": (B.W / 2, 10500.0),
    "back left": (B.LANE_X[0], 1500.0), "back right": (B.LANE_X[1], 1500.0),
}


class Option:
    __slots__ = ("action", "card", "cost", "x", "y", "intent", "prior", "outcome", "note",
                 "then", "partner")

    def __init__(self, action, card=None, cost=0.0, x=0.0, y=0.0, intent=WAIT, prior=0.0):
        self.action, self.card, self.cost = int(action), card, cost
        self.x, self.y, self.intent, self.prior = x, y, intent, float(prior)
        self.outcome = None
        self.note = None               # plan=advise: does it fit the plan?
        self.then = self.partner = None    # a second card right after this one: its action, its name

    @property
    def key(self):
        return self.action, self.then

    def describe(self):
        if not self.action:
            d = {"play": "nothing; keep the elixir"}
        else:
            near = min(SPOTS, key=lambda n: (SPOTS[n][0] - self.x) ** 2 + (SPOTS[n][1] - self.y) ** 2)
            where = "near " + near if self.y < B.RIVER_Y else "on the enemy side"
            d = {"play": self.card, "cost": int(self.cost), "at": _tiles(self.x, self.y), "where": where}
            if self.then:
                d["play"] += " then " + self.partner
        if self.outcome is not None:
            d["simulated"] = {k: v for k, v in self.outcome.items() if k != "score"}
        if self.note is not None:
            d["fits_plan"] = self.note
        return json.dumps(d, separators=(",", ":"))


def _intent(info, x, y, view):
    if info.spell:
        return "spell"
    if info.wincon:
        return "attack"
    lane = 0 if x < B.W / 2 else 1
    for g in view.threat_groups():
        if g.lane == lane or info.building or abs(x - B.W / 2) < 2500:
            return "defend"
    return "attack" if y >= B.BRIDGE_Y - 1500 else "cycle"


def build_options(expert, obs, ctx, view, cfg):
    """The plays on offer, ``wait`` first; every one is legal now."""
    mask = obs["action_mask"]
    acts, pri = S.candidates(expert, obs, ctx, S.SearchConfig(max_candidates=cfg.max_options))
    prior = {int(a): float(p) for a, p in zip(acts, pri)}
    if cfg.source == "broad":
        found = []
        for s in view.playable:
            if s.info.spell:
                spots = [(u["x"], u["y"]) for u in view.enemy]
            else:
                spots = list(SPOTS.values())
            for x, y in spots:
                a = int(view.place(s, x, y))
                if a and a not in found:
                    found.append(a)
        # No ordering by the rules: an even cut over the list when there are too many.
        room = cfg.max_options - 1
        if len(found) > room:
            found = [found[int(i)] for i in np.linspace(0, len(found) - 1, room)]
        acts = [0] + found
    slots = {s.index: s for s in view.slots}
    out = []
    for a in acts:
        a = int(a)
        if a == 0:
            out.append(Option(0, prior=prior.get(0, 0.0)))
            continue
        if not mask[a]:
            continue
        slot, tile = divmod(a - 1, ctx.n_tiles)
        info = slots[slot].info
        x, y = float(ctx.tile_x[tile]), float(ctx.tile_y[tile])
        out.append(Option(a, H.card_key(info.row), slots[slot].cost, x, y,
                          _intent(info, x, y, view), prior.get(a, 0.0)))
    return out


def offer(expert, obs, ctx, view, cfg):
    """Every option a player with these settings chooses from; ``decision_think`` offers the
    same. New kinds of options belong here."""
    options = build_options(expert, obs, ctx, view, cfg)
    if cfg.incoming or cfg.spots:
        options = DH.extra_options(options, view, expert, cfg)
    if cfg.siege:
        options = DG.extra_options(options, view)
    if cfg.bell:
        from crsim.rl import decision_bell
        options = decision_bell.extra_options(options, view)
    if cfg.walls:
        options = DA.extra_options(options, view)
    return options


def correct(options, view, expert, cfg, prepared=None):
    """Adjusts the simulated outcomes for what a short prediction leaves out;
    ``decision_think`` adjusts the same way. New adjustments belong here. ``prepared``: what
    ``DH.prepare`` simulated for this decision (``pull`` and ``send`` need it)."""
    if DH.wanted(cfg):
        DH.adjust(options, view, expert, cfg, prepared)
    if cfg.afford:
        DA.adjust(options, view, expert, cfg)


# -- lookahead ------------------------------------------------------------------------

def _tower_hp(battle, side):
    return sum(u.hp.hit_points for u in battle.units
               if u.side == side and u.kind in ("princess", "king") and u.hp is not None and not u.dead)


def _play_out(env, start, team, guess, elixir, actions, delay_ticks, horizon, base, unit_weight=1.0):
    """[(our tower hp, their tower hp, value)] of each action against one guess."""
    landed = Bridge.from_state(start)
    landed.battle.sides[1 - team].elixir = elixir
    if base.get("score") == "pro":
        base = {**base, "their_elixir": guess.elixir}
    # Until the play lands every option lives the same ticks: run them once.
    S._advance(landed, guess, delay_ticks)
    landing = landed.snapshot_state()
    out = []
    for left, action in zip(range(len(actions) - 1, -1, -1), actions):
        action, then = action if isinstance(action, tuple) else (action, None)
        fork = Bridge.from_state(landing) if left else landed    # the last option: no copy
        model = copy.deepcopy(guess)
        S._apply(env, fork, team, action)
        second = min(env.frame_skip, horizon) if then else 0
        if then:                               # two cards: the second lands a step later
            S._advance(fork, model, second)
            S._apply(env, fork, team, then)
        S._advance(fork, model, horizon - second)
        b = fork.battle
        cfg = S.SearchConfig(unit_weight=unit_weight, score=base.get("score", "basic"))
        ours, theirs, value = _tower_hp(b, team), _tower_hp(b, 1 - team), S.leaf_value(b, team, base, cfg, model)
        out.append((ours, theirs, quiet_tail(b, team, base, cfg, value, *base.get("quiet", (0, 0.0)),
                                             model=model)))
    return out


def quiet_tail(battle, team, base, scfg, value, quiet, tail, gain=1.0, model=None):
    """``value``, the score of ``battle`` now, mixed with its score after ``quiet`` ticks in
    which nobody plays (see ``DecisionConfig.quiet``). Steps ``battle`` itself."""
    if not quiet or battle.game_over:
        return value
    elixir = battle.sides[team].elixir
    for _ in range(quiet):
        battle.step()
        if battle.game_over:
            break
    battle.sides[team].elixir = elixir        # nobody spends here: what comes in is not a gain
    change = S.leaf_value(battle, team, base, scfg, model) - value
    return value + tail * (change if change < 0 else gain * change)


def add_lookahead(env, team, expert, options, horizon, seed, guesses=1, delay_ticks=0, pool=None,
                  unit_weight=1.0, opponent="script", quiet=0, tail=0.5, gain=1.0, score="basic", bell=False, care=None):
    """Fill ``option.outcome`` by playing each option on forks of the battle.

    ``guesses`` forks per option, each with another sample of the opponent's hidden hand
    and elixir; every option meets the same samples, so their facts compare. The play
    lands after ``delay_ticks`` (the model's thinking time), then ``horizon`` ticks run.
    ``pool`` (``lookahead_pool.LookaheadPool``) spreads the forks over processes; the
    outcomes are the same.
    """
    cfg = S.SearchConfig(opponent=opponent)
    root = env.bridge.battle
    base = S.score_state(root, team)
    base["quiet"], base["score"], base["bell"] = (quiet, tail, gain), score, bell   # in here they reach the pool's workers too
    decision_exposed.note(base, root, care)
    mine, theirs = _tower_hp(root, team), _tower_hp(root, 1 - team)
    start = env.bridge.snapshot_state()
    scratch = Bridge.from_state(start)
    samples = []
    for g in range(guesses):
        guess = S.determinise(scratch, team, expert.tracker, _seeded_rng([seed, g]), cfg, expert.level)
        samples.append((guess, scratch.battle.sides[1 - team].elixir))
    actions = [o.key if o.then else o.action for o in options]
    if pool is not None:
        if unit_weight != 1.0:
            raise ValueError("the process pool only scores with unit_weight 1")
        ends = pool.play_out(env, team, samples, actions, delay_ticks, horizon, base)
    else:
        ends = [_play_out(env, start, team, guess, elixir, actions, delay_ticks, horizon, base, unit_weight)
                for guess, elixir in samples]
    runs = [[(max(mine - ours, 0), max(theirs - enemy, 0), value) for ours, enemy, value in of_option]
            for of_option in zip(*ends)]
    for o, outcomes in zip(options, runs):
        ours, enemy, value = np.array(outcomes, dtype=float).T
        o.outcome = {"our_tower_damage": int(ours.mean()), "enemy_tower_damage": int(enemy.mean()),
                     "balance": round(float(value.mean()), 2), "score": float(value.mean())}
        if guesses > 1:
            o.outcome["worst_balance"] = round(float(value.min()), 2)


# -- selectors --------------------------------------------------------------------------

class DecisionError(RuntimeError):
    pass


class HTTPSelector:
    """Asks a ``/v1/systemone`` server (for example a local model serving that shape)."""

    name = "http"

    def __init__(self, url=None, model=None, key=None, timeout=10.0):
        # DECISION_URL may list several replicas, separated by commas: requests take turns.
        self.urls = (url or os.environ.get("DECISION_URL", "http://127.0.0.1:8000/v1/systemone")).split(",")
        self.turn = os.getpid()
        self.model = model or os.environ.get("DECISION_MODEL", "")
        self.key = key or os.environ.get("DECISION_API_KEY", "")
        self.timeout = timeout

    def choose(self, state, instructions, criteria, options, rng):
        body = {"state": state, "questions": {QUESTION: {
            "type": "choice", "instructions": instructions, "criteria": criteria}}}
        if self.model:
            body["model"] = self.model
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = "Bearer " + self.key
        self.turn += 1
        req = urllib.request.Request(self.urls[self.turn % len(self.urls)], json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                ans = json.load(r)["answers"][QUESTION]
            choice = ans["choice"]
        except urllib.error.HTTPError as e:
            raise DecisionError("HTTP %d: %s" % (e.code, e.read(300).decode("utf-8", "replace"))) from e
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise DecisionError(repr(e)) from e
        if choice not in criteria:
            raise DecisionError("the model returned %r, which was not offered" % (choice,))
        return choice, ans.get("probabilities")


class RandomSelector:
    """Uniform over the same options: what the options alone are worth."""
    name = "random"

    def choose(self, state, instructions, criteria, options, rng):
        return list(criteria)[int(rng.integers(len(criteria)))], None


class _Scored:
    def choose(self, state, instructions, criteria, options, rng):
        def best(key):
            group = options[key]
            return max(self.score(o) for o in (group if isinstance(group, list) else [group]))
        return max(criteria, key=best), None


class PriorSelector(_Scored):
    """The rules' own favourite among the same options."""
    name = "prior"

    def score(self, o):
        return o.prior


class LookaheadSelector(_Scored):
    """The best simulated outcome, the rules' ordering breaking ties: no model."""
    name = "lookahead"

    def score(self, o):
        return (o.outcome["score"], o.prior)


class ActiveLookaheadSelector(_Scored):
    """The best simulated outcome; a play beats waiting on a tie, then the rules' ordering."""
    name = "lookplay"

    def score(self, o):
        return (o.outcome["score"], o.action != 0, o.prior)


SELECTORS = {c.name: c for c in (HTTPSelector, RandomSelector, PriorSelector, LookaheadSelector,
                                 ActiveLookaheadSelector)}


# -- the player -------------------------------------------------------------------------

class DecisionPlayer(_env.Policy):
    """An ``env.Policy`` whose plays are picked by a selector from described options."""

    deck = H.HOG_DECK

    def __init__(self, selector, config=None, log=None):
        self.selector, self.cfg, self.log = selector, config or DecisionConfig(), log
        if isinstance(selector, LookaheadSelector) and self.cfg.horizon <= 0:
            raise ValueError("the lookahead selector needs horizon > 0")
        self.name = "decision:" + selector.name
        self.expert = H.Hog28Expert()
        self.slow = None
        if self.cfg.plan or self.cfg.next_play:
            from crsim.rl.decision_plan import SlowLoop
            self.slow = SlowLoop(self.cfg)
        self.reset(None)

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.rng = _seeded_rng(seed)
        self.step = 0
        self.plan = None               # decision_vision.Plan: what we mean to play when it arrives
        self.pending = None            # (step it lands on, action, second card's action or None)
        self.then = None               # the second card of the play last decided on
        self.asked = self.errors = 0
        self.last_error = None
        self.model_ms = []
        if self.slow is not None:
            self.slow.reset(seed)

    def _ask(self, state, instructions, options):
        """``options``: {meaning key: Option or [Option]}; returns the chosen key."""
        # Shuffled, neutral keys: neither the order nor the name carries the rules' opinion.
        keys = list(options)
        order = [keys[int(i)] for i in self.rng.permutation(len(keys))]
        alias = {"option_%d" % (i + 1): k for i, k in enumerate(order)}
        shown = {a: options[k] for a, k in alias.items()}
        criteria = {a: INTENTS[k] if isinstance(options[k], list) else options[k].describe()
                    for a, k in alias.items()}
        state, instructions, criteria = P.render(self.cfg.prompt, state, instructions, criteria)
        self.asked += 1
        t0 = time.perf_counter()
        try:
            pick, probs = self.selector.choose(state, instructions, criteria, shown, self.rng)
        finally:
            self.model_ms.append((time.perf_counter() - t0) * 1e3)
        if self.log is not None:
            self.log.write(json.dumps({"step": self.step, "state": state, "criteria": criteria,
                                       "choice": pick, "probabilities": probs,
                                       "ms": round(self.model_ms[-1], 1)}) + "\n")
        self.probs = {k: probs[a] for a, k in alias.items()} if probs and set(alias) <= set(probs) else None
        return alias[pick]

    def decide(self, obs, ctx):
        """The action chosen for this board (0: wait); ``self.then`` is its second card, if any."""
        self.then = None
        pick = self._decide(obs, ctx)
        self.then = pick.then if pick is not None else None
        return pick.action if pick is not None else 0

    def _decide(self, obs, ctx):
        view = B.View(obs, obs["action_mask"], ctx)
        self.expert._levels(obs)
        options = offer(self.expert, obs, ctx, view, self.cfg)
        if self.cfg.keep:
            self.plan = DV.still(self.plan, view, self.expert.tracker)
            options = DV.with_plan(options, self.plan, view, obs)
        if self.slow is not None:
            self.slow.update(self, view)
            options = self.slow.options(options, view, self.expert.tracker)
        if len(options) < 2:
            return None
        instructions = INSTRUCTIONS
        if self.cfg.horizon > 0:
            from crsim.rl import decision_lookahead as DL
            seed, delay = int(self.rng.integers(2 ** 31)), self.cfg.delay_steps * ctx._env.frame_skip
            if DL.wanted(self.cfg):
                DL.add_deep_lookahead(ctx._env, ctx.team, self.expert, options, self.cfg, seed, delay,
                                       DA.look(self.cfg, view))
            else:
                mode, far, arrive = DV.clock(self.cfg, view)[:3] if self.cfg.clock else ("", 0, 0)
                later = None
                look = max(far, DG.look(self.cfg, view), DA.look(self.cfg, view),
                           DH.look_ticks(self.cfg.horizon, view, self.expert.tracker, self.cfg.flight, delay))
                add_lookahead(ctx._env, ctx.team, self.expert, options, look, seed,
                              self.cfg.guesses, delay, unit_weight=self.cfg.units,
                              opponent=self.cfg.opponent, quiet=self.cfg.quiet, tail=self.cfg.tail,
                              gain=self.cfg.gain, score=self.cfg.score, bell=self.cfg.bell, care=self.cfg)
                DV.note(mode or "plain", len(options) * self.cfg.guesses, len(options) * self.cfg.guesses * look)
                if DV.widens(self.cfg, mode):
                    later = DV.widen(ctx._env, ctx.team, self.expert, options, view, self.cfg, seed, delay, look, arrive,
                                     self.plan and self.plan.action)
            if self.cfg.far:
                from crsim.rl import decision_far
                decision_far.add_far(ctx._env, ctx.team, self.expert, options, self.cfg, seed, delay)
            correct(options, view, self.expert, self.cfg,
                    # What ``send`` adds, our later plays, is in the wide look already.
                    {} if not DL.wanted(self.cfg) and later is not None else
                    DH.prepare(options, view, self.expert, self.cfg, ctx._env, ctx.team, delay))
            if self.cfg.keep:
                DV.prefer(options, self.plan, view, self.cfg.keep)
                best = max(options, key=lambda o: (o.outcome["score"], o.prior))
                self.plan = DV.planned(self.plan, best, later, view, self.expert.tracker, delay)
            if self.cfg.margin >= 0:
                top = max(o.outcome["score"] for o in options)
                options = [o for o in options if o.outcome["score"] >= top - self.cfg.margin]
                if len(options) == 1:
                    return options[0]
            instructions += LOOKAHEAD_INSTRUCTIONS % (max(self.cfg.horizon, self.cfg.deep) / B.TICKS_PER_S)
            instructions += DL.explain(self.cfg)
        state = board_state(view, self.expert, self.cfg)
        if self.slow is not None:
            state = self.slow.annotate(state)
        if self.cfg.staged:
            groups = {}
            for o in options:
                groups.setdefault(o.intent, []).append(o)
            if len(groups) > 1:
                intent = self._ask(state, INSTRUCTIONS + " Choose what to do now; the exact play is next.",
                                   groups)
                options = groups[intent]
                state = {**state, "chosen_intent": INTENTS[intent]}
        if len(options) == 1:
            return options[0]
        shown = {o.key: o for o in options}
        pick = shown[self._ask(state, instructions, shown)]
        if self.cfg.weight > 0:
            if self.probs is None:
                raise DecisionError("weight needs a probability for every option")
            pick = max(options, key=lambda o: o.outcome["score"]
                       + self.cfg.weight * math.log(max(self.probs[o.key], 1e-3)))
        return pick

    def act(self, obs, mask, ctx):
        if self.cfg.opponent != "script" and self.expert.tracker is None:
            from crsim.rl.opponent import WatchingTracker
            self.expert.tracker = WatchingTracker(ctx.team)
        self.expert._track(ctx)
        self.step += 1
        if self.pending is not None:
            due, action, then = self.pending
            if self.step < due:
                return 0
            self.pending = None
            if not mask[action]:
                return 0                              # the board moved on: the play is lost
            if then:
                self.pending = (self.step + 1, then, None)
            return action
        if not mask[1:].any() or (self.step - 1) % self.cfg.ask_every:
            return 0
        try:
            action = int(self.decide(obs, ctx))
        except DecisionError as e:
            # Waits, and is counted: a failed request is never passed off as a decision.
            self.errors += 1
            self.last_error = str(e)
            return 0
        if action and self.cfg.delay_steps > 0:
            self.pending = (self.step + self.cfg.delay_steps, action, self.then)
            return 0
        if action and self.then:
            self.pending = (self.step + 1, self.then, None)
        return action


def make_player(spec, log=None):
    """``"<selector>[:setting=value,...]"`` -> DecisionPlayer."""
    name, _, settings = spec.partition(":")
    if name == "think":                       # a budget of simulations, spent where it matters
        from crsim.rl import decision_think
        return decision_think.make_player(settings)
    if name == "live":                        # the same against the clock, over processes
        from crsim.rl import decision_think_live
        return decision_think_live.make_player(settings)
    if name not in SELECTORS:
        raise ValueError("unknown selector %r (choose from %s)" % (name, sorted(SELECTORS) + ["think", "live"]))
    return DecisionPlayer(SELECTORS[name](), config_from_spec(settings), log)
