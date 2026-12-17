#!/usr/bin/env python3
"""Watch crsim matches in a browser: pick each side's pilot (bot) and deck, a seed and a
playback speed, and the server simulates the match while the page plays it back.

    python tools/live_viewer.py            # then open http://localhost:8765/watch
    python tools/live_viewer.py --port 9000

The server is local only (127.0.0.1). The simulation runs in a background thread and is
faster than real time, so playback at 1x starts at once and never waits for the sim.
Page: tools/live_viewer.html.

http://localhost:8765 (or /play): you against an AI in real time. The decision players
(docs/AI.md) show the options behind each play; a served model is offered too
when DECISION_URL (and DECISION_MODEL, DECISION_API_KEY) are set.
"""

import argparse
import copy
import dataclasses
import functools
import hmac
import itertools
import json
import os
import secrets
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from crsim import env as E  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.rl import bots, decks, decision  # noqa: E402
from crsim.rl import opponent as O  # noqa: E402
from crsim.rl.experts import hard, hog28 as H  # noqa: E402

PAGE = os.path.join(ROOT, "tools", "live_viewer.html")

AZ_RUN = os.environ.get("CRSIM_AZ_RUN", os.path.join(ROOT, "runs", "az2"))


def _az_pilots():
    """The AlphaZero run's current best net and pool generations, played as net + search."""
    out = []
    best = os.path.join(AZ_RUN, "net_best.pt")
    if os.path.exists(best):
        out.append(("mcts:%s@32" % best, "AI: current best net + search (32 sims, slow)"))
    latest = os.path.join(AZ_RUN, "net_latest.pt")
    if os.path.exists(latest):
        out.append(("mcts:%s@32" % latest, "AI: latest training weights, untested (+ search)"))
    pool = os.path.join(AZ_RUN, "pool")
    if os.path.isdir(pool):
        for f in sorted(os.listdir(pool), reverse=True):
            out.append(("mcts:%s@32" % os.path.join(pool, f), "AI: %s + search" % f[:-3]))
    return out


#: The Hog AIs (docs/AI.md). Each thinks on every core but one while the game runs.
_HOG = "decision:live:stages=60x1,ask=20,delay=5,react=5,horizon=60,hold=1,ties=1,spots=1,incoming=1,edge=0.5,send=0.5,siege=160,bell=1,crossing=110,clock=240,breadth=5,pro=0.5"
DECISION_PILOTS = [
    (_HOG, "Hog AI 2: counter-attacks, times its Hogs, plays around X-Bows (strongest in tests)"),
    (_HOG + ",exposed=1,king=2,runner=1,paid=1",
     "Hog AI 3: attacks more, keeps troops out of Rockets, lets the king sleep"),
    (_HOG + ",exposed=1,king=2,runner=1,paid=1,bank=0.5", "Hog AI 4: as 3, and saves its elixir"),
    (_HOG + ",exposed=1,king=2,runner=1,paid=1,bank=0.5,opponent=sharp,far=300",
     "Hog AI 5: expects to be punished, looks 15 s ahead (experimental, weaker in tests)"),
    # Below: one search, no thinking ahead of time; only who picks differs.
    ("decision:lookahead:horizon=60,ties=1,spots=1,incoming=1,hold=1", "Hog AI 1: the first lookahead player"),
    ("decision:lookahead:horizon=60", "Hog AI 0: lookahead with no corrections"),
    ("decision:random:horizon=60", "Decision player: random pick among the same options"),
] + ([("decision:http:horizon=60", "Decision player: model %s" % (
    os.environ.get("DECISION_MODEL") or "at DECISION_URL"))] if os.environ.get("DECISION_URL") else [])

#: Lookahead opponents with their own deck (crsim.rl.experts.hard), set to think quickly enough
#: for a live game. Always played with that deck.
HARD_PILOTS = [
    ("hard_bait:horizon=110+first=50+guesses=1+refine=1+pairs=1", "Tough bot: Log Bait (play Hog against it)"),
    ("hard_bait:horizon=110+first=50+guesses=1+refine=1+pairs=1+sharp=1", "Tougher bot: Log Bait that Rockets and punishes"),
    ("hard_xbow:horizon=110+first=50+guesses=1+refine=1+pairs=1", "Tough bot: X-Bow (play Hog against it)"),
]

PILOTS = _az_pilots() + DECISION_PILOTS + HARD_PILOTS + [
    ("hog28", "2.8 Hog expert (rules)"),
    ("hog28_strong", "2.8 Hog expert (rules + look-ahead, slow)"),
    ("mixed", "Mixed rule bot"),
    ("beatdown", "Beatdown rule bot"),
    ("chip", "Chip rule bot"),
    ("defender", "Defender rule bot"),
    ("cycle", "Cycle bot"),
    ("random", "Random"),
    ("noop", "Does nothing"),
] + [(n, "Counter bot: " + n[3:]) for n in bots.EXPERT_BOT_NAMES if n.startswith("cb_")]


def deck_options():
    out = [{"name": d.name, "cards": list(d.cards), "evolutions": list(d.evolutions)}
           for d in decks.META_DECKS]
    for name in bots.EXPERT_BOT_NAMES:
        if name.startswith("cb_"):
            deck = getattr(bots.make_bot(name), "deck", None)
            if deck:
                out.append({"name": "Counter deck: " + name[3:], "cards": list(deck),
                            "evolutions": []})
    return out


def looks():
    """How the page draws things: {unit row: [shape, body radius in tiles]} and
    {card: {cost, kind, radius in game units, ground}} for every card in a deck."""
    units = {}
    for row, c in E._ALL_CARDS.items():
        hp, speed = c.get("hitpoints", 0) or 0, c.get("speed", 0) or 0
        shape = ("building" if not speed else "air" if c.get("flying_height") else
                 "runner" if c.get("target_only_buildings") else
                 "ranged" if (c.get("range", 0) or 0) >= 3000 else
                 "small" if hp < 150 else "tank" if hp >= 1200 else "melee")
        units[row] = [shape, round((c.get("collision_radius", 500) or 500) / 1000, 2)]
    cards = {}
    for k in sorted({H.card_key(c) for d in DECKS for c in d["cards"]}):
        i = O.card(k)
        cards[k] = {"cost": i.cost, "radius": i.radius, "ground": i.ground_only, "kind": (
            "barrel" if i.troop_spell else "spell" if i.spell else "building" if i.building else
            "air" if i.air else "runner" if i.wincon else "ranged" if i.ranged else
            "small" if i.hp / max(i.count, 1) < 150 else "tank" if i.tank else "melee")}
    return {"units": units, "cards": cards}


DECKS = deck_options()
DECK_BY_NAME = {d["name"]: d for d in DECKS}
JOBS = {}
_ids = itertools.count(1)


def make_pilot(name):
    """A rule bot / counter bot / expert by name, ``mcts:<net.pt>@budget`` (net + search),
    or ``decision:<crsim.rl.decision spec>``."""
    if name.startswith("decision:"):
        return decision.make_player(name[len("decision:"):])
    if name.partition(":")[0] in hard.BOTS:
        return hard.make(name)
    from crsim.rl import evaluate
    return evaluate.make_player(name)


def parse_deck(spec):
    if spec in DECK_BY_NAME:
        d = DECK_BY_NAME[spec]
        return tuple(d["cards"]), tuple(d["evolutions"])
    cards = tuple(c.strip() for c in spec.split(",") if c.strip())
    if len(cards) != 8:
        raise ValueError("a custom deck needs 8 comma-separated card names, got %d" % len(cards))
    return cards, ()


class Job:
    def __init__(self, pa, da, pb, db, seed, evos):
        self.frames, self.plays, self.done, self.error, self.result = [], [], False, None, None
        self.args = (pa, da, pb, db, seed, evos)
        self.meta = {"pilots": [pa, pb]}

    def run(self):
        try:
            self._run()
        except Exception:
            self.error = traceback.format_exc()
        self.done = True

    def _run(self):
        pa_name, da, pb_name, db, seed, evos = self.args
        cards_a, evo_a = parse_deck(da)
        cards_b, evo_b = parse_deck(db)
        flags = None
        if evos:
            flags = (decks.slot_flags(cards_a, evo_a), decks.slot_flags(cards_b, evo_b))
        pa, pb = make_pilot(pa_name), make_pilot(pb_name)
        env = E.CrsimEnv(opponent=pb, frame_skip=5, max_ticks=9000, agent_team=0,
                         decks=(cards_a, cards_b), slot_flags=flags)
        obs, info = env.reset(seed=seed)
        if hasattr(pa, "reset"):
            pa.reset(seed * 7919 + 17)
        ctx = env._contexts[env.agent_team]
        battle = env.bridge.battle
        self.meta.update(decks=[list(cards_a), list(cards_b)])
        seen = set()

        def snap():
            units = []
            for u in battle.units:
                if u.dead or u.removed:
                    continue
                hp = u.hp.hit_points if u.hp else 0
                mx = u.hp.maximum if u.hp else 0
                units.append([u.id, u.side, u.kind[0], str(u.card), int(u.entity.x),
                              int(u.entity.y), int(hp), int(mx),
                              int(bool(getattr(u, "evolved", False)))])
                if u.kind in ("troop", "building") and u.id not in seen:
                    seen.add(u.id)
                    self.plays.append([battle.tick, u.side, str(u.card)])
            projs = []
            for p in battle.projectiles:
                x, y = getattr(p, "x", None), getattr(p, "y", None)
                if x is None and hasattr(p, "entity"):
                    x, y = p.entity.x, p.entity.y
                if x is not None:
                    projs.append([int(x), int(y)])
            zones = []
            for z in battle.zones:
                x, y = getattr(z, "x", None), getattr(z, "y", None)
                if x is None and hasattr(z, "entity"):
                    x, y = z.entity.x, z.entity.y
                if x is not None:
                    zones.append([int(x), int(y), int(getattr(z, "radius", 0) or 0),
                                  int(getattr(z, "side", 0) or 0),
                                  str(getattr(z, "card", getattr(z, "name", "")))])
            elix = []
            for s in (0, 1):
                try:
                    elix.append(round(battle.sides[s].elixir_milli / 1000.0, 2))
                except Exception:
                    elix.append(battle.whole_elixir(s))
            self.frames.append({"t": battle.tick, "u": units, "p": projs, "z": zones, "e": elix})

        orig = battle.step

        def step_and_snap(*a, **k):
            r = orig(*a, **k)
            snap()
            return r

        battle.step = step_and_snap
        snap()
        while True:
            action = pa.act(obs, obs["action_mask"], ctx)
            obs, _, term, trunc, info = env.step(action)
            if term or trunc:
                break
        self.result = {"crowns": list(info.get("crowns", ())), "outcome": info.get("outcome"),
                       "tick": info.get("tick")}


def make_snapper(battle, frames, plays, extra=None, casts=None):
    """A function that appends the battle's current frame to ``frames`` (the viewer's
    format) and logs first sightings of troops/buildings into ``plays``.

    With ``casts``, every card either side plays is added to it, spells too, as [tick, side,
    card, x, y], and a frame also has (only when there are any) ``s``, the shots in flight as
    [id, projectile, side, x, y, target x, target y, radius, from x, from y, is a spell], and
    ``d``, the troops still landing as [unit id, ms left]."""
    seen = set()
    logged = len(battle.plays)

    def more(f):
        nonlocal logged
        for _, side, card, x, y in battle.plays[logged:]:
            casts.append([battle.tick, int(side), H.card_key(card), int(x), int(y)])
        logged = len(battle.plays)
        shots = []
        for p in battle.projectiles:
            side = getattr(p, "side", None)
            if side is None:
                side = p.owner.side if p.owner is not None else -1
            shots.append([p.id, p.name, int(side), int(p.x), int(p.y), int(p.target_x), int(p.target_y),
                          int(p.radius), int(p.origin_x), int(p.origin_y), int(p.cast)])
        landing = [[u.id, int(u.deploy_countdown)] for u in battle.units
                   if u.deploy_countdown > 0 and not u.dead and u.kind in ("troop", "building")]
        if shots:
            f["s"] = shots
        if landing:
            f["d"] = landing

    def snap():
        units = []
        for u in battle.units:
            if u.dead or u.removed:
                continue
            hp = u.hp.hit_points if u.hp else 0
            mx = u.hp.maximum if u.hp else 0
            units.append([u.id, u.side, u.kind[0], str(u.card), int(u.entity.x),
                          int(u.entity.y), int(hp), int(mx),
                          int(bool(getattr(u, "evolved", False)))])
            if u.kind in ("troop", "building") and u.id not in seen:
                seen.add(u.id)
                plays.append([battle.tick, u.side, str(u.card)])
        projs = []
        for p in battle.projectiles:
            x, y = getattr(p, "x", None), getattr(p, "y", None)
            if x is None and hasattr(p, "entity"):
                x, y = p.entity.x, p.entity.y
            if x is not None:
                projs.append([int(x), int(y)])
        zones = []
        for z in battle.zones:
            x, y = getattr(z, "x", None), getattr(z, "y", None)
            if x is None and hasattr(z, "entity"):
                x, y = z.entity.x, z.entity.y
            if x is not None:
                zones.append([int(x), int(y), int(getattr(z, "radius", 0) or 0),
                              int(getattr(z, "side", 0) or 0),
                              str(getattr(z, "card", getattr(z, "name", "")))])
        elix = []
        for s in (0, 1):
            try:
                elix.append(round(battle.sides[s].elixir_milli / 1000.0, 2))
            except Exception:
                elix.append(battle.whole_elixir(s))
        f = {"t": battle.tick, "u": units, "p": projs, "z": zones, "e": elix}
        if casts is not None:
            more(f)
        if extra:
            f.update(extra())
        frames.append(f)

    return snap


class Engine:
    """One thread in the engine at a time, the live games first.

    Battles share module-level row tables (``evolution.activate_rows``), so a fork stepped
    in a thread while the live battle steps would corrupt both. The thinking thread holds
    this lock and gives way between any two of its ticks (``breathe``)."""

    def __init__(self):
        self.lock, self.waiting = threading.Lock(), set()

    def __enter__(self):
        me = threading.get_ident()
        self.waiting.add(me)
        self.lock.acquire()
        self.waiting.discard(me)

    def __exit__(self, *exc):
        self.lock.release()

    def breathe(self):
        if self.waiting:
            self.lock.release()
            while self.waiting:
                time.sleep(0.0005)
            self.lock.acquire()


ENGINE = Engine()


def private_copy(env, keep=()):
    """A copy of the env to think on; ``keep`` is shared. The battle goes through
    ``Bridge.fork``: a plain deep copy leaves its id-keyed tables stale."""
    bridge = env.bridge.fork()
    memo = {id(o): o for o in keep}
    memo.update({id(env.bridge): bridge, id(env.bridge.battle): bridge.battle})
    return copy.deepcopy(env, memo)


THINKING = threading.local()


def _breathing(step):
    @functools.wraps(step)
    def step_then_breathe(self, *a, **k):
        out = step(self, *a, **k)
        if getattr(THINKING, "on", False):
            ENGINE.breathe()
        return out
    return step_then_breathe


#: Every battle the thinking thread steps lets the live game in after each tick. On the class,
#: not on one fork: the lookahead restores its copies from snapshots, which carry no wrappers.
Battle.step = _breathing(Battle.step)


class Witness:
    """A selector that passes the question on and keeps what was offered and answered."""

    def __init__(self, inner):
        self.inner, self.name = inner, inner.name
        self.options, self.pick, self.probs, self.ms = {}, None, None, 0.0

    def choose(self, state, instructions, criteria, options, rng):
        self.options, self.pick, self.probs = options, None, None
        t0 = time.perf_counter()
        ENGINE.lock.release()                       # a model may take seconds
        try:
            self.pick, self.probs = self.inner.choose(state, instructions, criteria, options, rng)
        finally:
            self.ms = 1000 * (time.perf_counter() - t0)
            ENGINE.lock.acquire()
        return self.pick, self.probs

    def record(self):
        """The options for the page, best outcome first, places as the human sees them."""
        turned = {"left": "right", "right": "left", "our": "its", "enemy": "your", "the": ""}
        probs = self.probs if isinstance(self.probs, dict) else {}
        best = (self.options[self.pick].outcome or {}).get("score") if self.pick in self.options else None
        out = []
        for key, o in self.options.items():
            d = {"card": o.card, "cost": int(o.cost), "picked": key == self.pick, "p": probs.get(key),
                 "intent": o.intent, "tie": best is not None and (o.outcome or {}).get("score") == best}
            if o.action:
                d["xy"] = [int(E.ARENA_WIDTH - o.x), int(E.ARENA_HEIGHT - o.y)]
                d["where"] = " ".join(
                    filter(None, (turned.get(w, w) for w in json.loads(o.describe())["where"].split())))
            if getattr(o, "then", None):
                d["then"] = o.partner                # a second card right behind the first
            d.update({k: v for k, v in (o.outcome or {}).items() if k != "score"})
            out.append((-(o.outcome or {}).get("score", 0.0), len(out), d))
        return [d for *_, d in sorted(out)]


def read_of_human(expert, counters=True):
    """What the AI has worked out about the human from the public play log."""
    t = getattr(expert, "tracker", None)
    if t is None:
        return None
    from crsim.rl import search
    decks_ = search.infer_decks(t.seen(), top=1)
    recent = [k for _, k, _, _ in t.history[-4:]]
    return {"elixir": round(t.elixir, 1), "recent": recent[::-1],
            "ready": [k for k in t.seen() if k not in recent], "counters": t.counters_in_hand() if counters else [],
            "deck": [decks_[0][0], round(100 * decks_[0][1])] if decks_ else None}


def option(env, team, action, then=None, **outcome):
    """A ``decision.Option`` for an env action, for the players that only know actions."""
    place = env.decode_action(action, team)
    if place is None:
        o = decision.Option(0)
    else:
        hand = env.bridge.snapshot()["hands"][team]
        x, y = place[2:]
        if team == 1:
            x, y = E.ARENA_WIDTH - x, E.ARENA_HEIGHT - y
        key = hand[place[0]]
        info = O.card(H.card_key(key))
        o = decision.Option(action, key, info.cost, x, y,
                            "spell" if info.spell else "attack" if info.wincon else
                            "defend" if info.building and y < 14000 else "")
        if then:
            o.then, o.partner = int(then), hand[env.decode_action(then, team)[0]]
    o.outcome = outcome
    return o


def hard_record(env, team, bot, best, seen, name):
    """The decision record of a ``HardBot``, from what it logged; None if it only looked."""
    if not bot.log:
        return None
    plays = list(bot.log[-1][2])
    if best not in plays:
        plays.append(best)
    seen.options, seen.pick = {}, None
    for i, p in enumerate(plays):
        # A wait that a rule forbids is worth -9: below everything, not a score.
        score = {"score": p.value, "balance": round(p.value, 2)} if (p.value or 0.0) > -2 else {"score": -9.0}
        o = seen.options[i] = option(env, team, p.action, p.then, **score)
        if p.wait:
            o.outcome["in_s"] = p.wait / 20          # the same play, but a moment later
        if p is best:
            seen.pick = i
    return {"tick": env.bridge.battle.tick, "selector": name, "ahead_s": bot.horizon / 20,
            "read": read_of_human(bot, counters=False), "model_ms": 0.0, "options": seen.record(),
            "error": None, "status": "waited" if best.wait else None}


class AsyncAI:
    """Runs a thinking player (``az_loop.SearchPlayer`` or ``decision.DecisionPlayer``) in a
    background thread on a copy of the game while the real game keeps running in real time.
    Its chosen play is applied when the thinking finishes, if still legal. Scripted pilots
    run inline. ``decisions`` logs what a DecisionPlayer was offered and did."""

    LAG = (4, 40)         # ticks: the bounds on the thinking time the prediction allows for

    def __init__(self, inner, decide_every=4):
        self.inner = inner
        self.deciding = isinstance(inner, decision.DecisionPlayer)
        self.hard = isinstance(inner, hard.HardBot)
        self.decide_every = inner.cfg.ask_every * 5 if self.deciding else decide_every
        self.decisions = []
        # Whether there is any thinking to show: a scripted bot only follows its rules.
        self.thinks = (self.deciding or self.hard or hasattr(inner, "on_report")
                       or hasattr(inner, "evaluator"))
        if hasattr(inner, "on_report"):              # decision_think_live: never blocks, runs inline
            inner.on_report = self._live_report
        self.reset()

    def reset(self, seed=None):
        self.step, self.asked, self.pending, self.thread = 0, 0, None, None
        self.holding = False                         # it looked and saw no reason to play
        self.follow = 0                              # the second card of a two-card play, one tick later
        self.last_ms, self.since, self.lag = 0.0, None, 20
        if hasattr(self.inner, "reset"):
            self.inner.reset(seed)

    def _live_report(self, report, options):
        """``options`` best first after a prepared reply; after a decision in no order, and
        ``report["best"]`` is where the task keeps the winner. ``action`` is 0 if that play was
        no longer legal."""
        seen = Witness(self.inner)
        seen.options = {o.key: o for o in options}
        first = self.inner.task.work.options[report["best"]] if "best" in report else options[0]
        seen.options.setdefault(first.key, first)
        seen.pick = first.key
        self.last_ms = report["ms"]
        back = round(report["ms"] / 50)
        cfg = getattr(self.inner, "cfg", None)
        self.decisions.append({
            "tick": max(report["tick"] - back, 0), "done": report["tick"], "selector": seen.name,
            "ahead_s": max(getattr(cfg, "horizon", 0), getattr(cfg, "deep", 0)) / 20,
            "read": read_of_human(self.inner.expert),
            "ms": report["ms"], "model_ms": 0.0, "options": seen.record(), "how": report["how"],
            "error": None,
            "status": "played" if report["action"] else "no longer legal" if first.action else "waited"})

    def thinking_ms(self):
        since = self.since
        return None if since is None else round(1000 * (time.perf_counter() - since))

    def act(self, obs, mask, ctx):
        self.step += 1
        expert = getattr(self.inner, "expert", None)
        if expert is not None:
            expert._track(ctx)
        if self.hard:
            self.inner.watch(ctx)
        elif not self.deciding and not hasattr(self.inner, "budget"):    # a scripted bot: inline
            return self.inner.act(obs, mask, ctx)
        if self.pending is not None:
            (a, rec), self.pending = self.pending, None
            legal = not a or bool(mask[a])
            if rec is not None:
                self.lag = min(max(self.step - self.asked, self.LAG[0]), self.LAG[1])
                rec["done"] = ctx._env.bridge.battle.tick
                rec["status"] = rec["status"] or (
                    "waited" if not a else "played" if legal else "no longer legal")
                self.decisions.append(rec)
            if not legal:
                self.follow = 0                      # no first card, no second
            if a and legal:
                if self.follow:
                    self.pending, self.follow = (self.follow, None), 0
                return a
        if self.thread is None and self.step - self.asked >= self.decide_every and mask[1:].any():
            self.asked = self.step
            shared = [self, self.inner, getattr(self.inner, "evaluator", None)]
            env = private_copy(ctx._env, shared)
            think = self._decide if self.deciding else self._hard if self.hard else self._search
            if self.hard:
                expert = self.inner
            self.since = time.perf_counter()
            self.thread = threading.Thread(
                target=self._think, args=(think, env, copy.deepcopy(expert), obs, ctx.team), daemon=True)
            self.thread.start()
        return 0

    def _think(self, think, *args):
        try:
            self.pending = think(*args)
        except Exception:
            traceback.print_exc()
        self.last_ms = 1000 * (time.perf_counter() - self.since)
        self.since = self.thread = None

    def _hard(self, env, bot, obs, team):
        """``bot`` is a copy with its own play log; its play is timed to land when thinking ends."""
        bot.delay, bot.log, rec = self.lag, [], None
        with ENGINE.lock:
            THINKING.on = True
            try:
                best = bot.decide(obs, obs["action_mask"], env._contexts[team])
                rec = hard_record(env, team, bot, best, Witness(self.inner), self.inner.name)
            finally:
                THINKING.on = False
        self.inner.rng = bot.rng
        self.lag = min(max(round(self.thinking_ms() / 50), self.LAG[0]), self.LAG[1])
        self.holding = rec is None
        if rec is not None:
            rec["ms"] = self.thinking_ms()
        if not best.action or best.wait:
            return None if rec is None else (0, rec)
        self.follow = best.then
        return best.action, rec

    def _search(self, env, expert, obs, team):
        from crsim.rl import search
        kw = {"expert": expert} if expert is not None else {}
        res = search.run(env, team, evaluator=self.inner.evaluator, budget=self.inner.budget,
                         seed=int(self.inner.rng.integers(2 ** 31)), **kw)
        seen, total = Witness(self.inner), max(int(res.visits.sum()), 1)
        seen.name = getattr(self.inner, "name", "search")
        for a, n in sorted(zip(res.actions, res.visits), key=lambda v: -v[1])[:6]:
            seen.options[int(a)] = option(env, team, int(a), score=int(n) / total)
        seen.pick, seen.probs = int(res.chosen), {a: round(o.outcome["score"], 3) for a, o in seen.options.items()}
        rec = {"tick": env.bridge.battle.tick, "selector": seen.name, "ahead_s": None,
               "read": read_of_human(expert), "ms": self.thinking_ms(), "model_ms": 0.0,
               "options": seen.record(), "error": None, "status": None}
        return int(res.chosen), rec

    def _decide(self, env, expert, obs, team):
        """(action, record). ``decide`` is called directly, so the player's own delay never
        runs; its ``delay_steps`` (ticks: frame_skip is 1) only tells the prediction when
        the play should land, from how long the last decision really took."""
        player, seen = copy.copy(self.inner), Witness(self.inner.selector)
        player.expert, player.selector = expert, seen
        player.cfg = dataclasses.replace(self.inner.cfg, delay_steps=self.lag)
        action, error = 0, None
        rec = {"tick": env.bridge.battle.tick, "selector": seen.name,
               "ahead_s": self.inner.cfg.horizon / 20, "read": read_of_human(expert)}
        with ENGINE.lock:
            THINKING.on = True
            try:
                action = int(player.decide(obs, env._contexts[team]))
            except decision.DecisionError as e:
                error = str(e)
            except Exception as e:
                traceback.print_exc()
                error = "bug in the player: %r" % e
            finally:
                THINKING.on = False
        if not seen.options and error is None:
            return None                              # nothing to choose between
        rec.update(ms=self.thinking_ms(), model_ms=round(seen.ms, 1), options=seen.record(),
                   error=error, status="failed" if error else None)
        self.follow = int(player.then or 0) if action else 0
        return action, rec


class PlayJob:
    """You (blue, team 0) against an AI pilot (red), in real time (50 ms per tick).
    Your clicks arrive through ``act``; the frames are recorded and saved."""

    def __init__(self, ai, my_deck, ai_deck, seed, evos, speed=1.0):
        self.frames, self.plays, self.done, self.error, self.result = [], [], False, None, None
        self.args = (ai, my_deck, ai_deck, seed, evos)
        self.speed = max(0.1, float(speed))
        self.meta = {"pilots": ["you", ai], "mode": "play", "thinks": True}
        self.queue = []          # (slot, x, y) clicks in game units
        self.feedback = ""
        self.tiles = {}          # card -> where it could be played when it last could be
        self.casts = []          # every card either side played: [tick, side, card, x, y]
        self.actions = []        # every env action of the human that was not a wait: [tick, action]
        self.saved = None
        self.decisions = []
        self.stop = False        # a newer game replaced this one

    HOLD = 40                # ticks a click waits for its card to become playable (2 s)

    def act(self, slot, x, y, card=None):
        """Play the card in ``slot`` at (x, y). With ``card``, only if the slot still holds it:
        the hand may have moved on since the page was drawn."""
        self.queue.append((int(slot), int(x), int(y), card))

    def cancel(self):
        """Take back a placement that is still waiting for its elixir."""
        self.queue.append(None)

    def where(self, slot):
        """The tiles the card in ``slot`` could last be played on, as [x, y]; [] if unknown."""
        hand = (self.frames[-1].get("hand") if self.frames else None) or []
        return self.tiles.get(hand[int(slot)], []) if int(slot) < len(hand) else []

    def run(self):
        try:
            self._run()
        except Exception:
            self.error = traceback.format_exc()
        self.done = True

    def _run(self):
        import numpy as np
        ai_name, my_deck, ai_deck, seed, evos = self.args
        cards_a, evo_a = parse_deck(my_deck)
        pilot = make_pilot(ai_name)
        cards_b, evo_b = (pilot.deck, ()) if isinstance(pilot, hard.HardBot) else parse_deck(ai_deck)
        flags = None
        if evos:
            flags = (decks.slot_flags(cards_a, evo_a), decks.slot_flags(cards_b, evo_b))
        ai = AsyncAI(pilot)
        self.meta["thinks"] = ai.thinks
        env = E.CrsimEnv(opponent=ai, frame_skip=1, max_ticks=9000, agent_team=0,
                         decks=(cards_a, cards_b), slot_flags=flags)
        obs, info = env.reset(seed=seed)
        battle = env.bridge.battle
        self.decisions = ai.decisions
        self.meta.update(decks=[list(cards_a), list(cards_b)], seed=seed, evos=bool(evos), speed=self.speed)

        def hud():
            s = env.bridge.snapshot()
            hand = [c for c in s["hands"][0]]
            q = s["queue"][0]
            costs = [battle.play_cost(0, c) if c else None for c in hand]
            tracker = getattr(getattr(ai.inner, "expert", None), "tracker", None)
            known = tuple(tracker.seen()) if tracker is not None else ()
            if known not in guesses:                 # changes only when a new card is seen
                from crsim.rl import search as _search
                guesses[known] = ", ".join("%s %d%%" % (n, round(100 * p))
                                           for n, p, _ in _search.infer_decks(known, top=2))
            out = {"hand": hand, "next": q[0] if q else None, "costs": costs,
                   "msg": self.feedback, "ai_ms": round(ai.last_ms), "guess": guesses[known],
                   "think": ai.thinking_ms(), "holding": ai.holding}
            if waiting is not None:
                out["wait"] = [waiting[1], *waiting[4]]          # your card, where it will land
            return out

        guesses = {}
        waiting = None           # (distance to each tile, card, slot, the tick it gives up, (x, y))
        snap = make_snapper(battle, self.frames, self.plays, hud, self.casts)
        snap()
        gx, gy = env._game_xy[0]
        masks = {}
        t_next = time.perf_counter()
        while True:
            action = 0
            mask = obs["action_mask"]
            hand = list(env.bridge.snapshot()["hands"][0])
            for slot, card in enumerate(hand):
                block = mask[1 + slot * env.n_tiles:1 + (slot + 1) * env.n_tiles]
                if card and block.any() and not np.array_equal(masks.get(card), block):
                    masks[card] = block.copy()
                    self.tiles[card] = [[int(gx[i]), int(gy[i])] for i in np.flatnonzero(block)]
            # A click made just before the card is affordable waits for it, as in the real game.
            while self.queue:
                click = self.queue.pop(0)
                if click is None:
                    self.feedback, waiting = "Taken back" if waiting else "", None
                    continue
                slot, x, y, card = click
                if slot < len(hand) and hand[slot] and card in (None, hand[slot]):
                    dist = (gx - x) ** 2 + (gy - y) ** 2
                    known = self.tiles.get(hand[slot])
                    spot = min(known, key=lambda t: (t[0] - x) ** 2 + (t[1] - y) ** 2) if known else (x, y)
                    waiting = (dist, hand[slot], slot, battle.tick + self.HOLD, tuple(spot))
            if waiting is not None:
                dist, card, slot, until, _ = waiting
                block = mask[1 + slot * env.n_tiles:1 + (slot + 1) * env.n_tiles]
                legal = np.flatnonzero(block)
                if hand[slot] != card or battle.tick > until:
                    self.feedback = "" if hand[slot] != card else "Not enough elixir for that card"
                    waiting = None
                elif len(legal):
                    action = int(1 + slot * env.n_tiles + legal[int(np.argmin(dist[legal]))])
                    self.feedback, waiting = "", None
                    self.actions.append([int(battle.tick), action])
                else:
                    self.feedback = "Waiting for enough elixir"
            with ENGINE:
                obs, _, term, trunc, info = env.step(action)
            snap()
            if term or trunc or self.stop:
                break
            t_next += 0.05 / self.speed
            delay = t_next - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.5:       # catch up after a hitch, but never sprint
                t_next = time.perf_counter()
        self.result = {"crowns": list(info.get("crowns", ())), "outcome": info.get("outcome"),
                       "tick": info.get("tick")}
        out_dir = os.path.join(ROOT, "recordings")
        os.makedirs(out_dir, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + "_you_vs_" + os.path.basename(
            ai_name.split("@")[0]).replace(":", "_").replace("=", "") + ".json"
        path, n = os.path.join(out_dir, name), 1
        while os.path.exists(path):             # two games ending in the same second
            n += 1
            name = name[:-5].rsplit("~", 1)[0] + "~%d.json" % n
            path = os.path.join(out_dir, name)
        with open(path, "w") as fh:
            json.dump({"meta": self.meta, "actions": self.actions, "frames": self.frames, "plays": self.plays,
                       "casts": self.casts, "decisions": self.decisions, "result": self.result}, fh, separators=(",", ":"))
        self.saved = name


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"            # one connection for all of a page's requests
    wbufsize, disable_nagle_algorithm = 1 << 16, True

    def log_message(self, *a):
        pass

    def _started(self, jid):
        """A game began; ``PublicHandler`` remembers whose it is."""

    def _told(self, error):
        return error

    def _send(self, body, ctype="application/json", code=200):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/watch":
                with open(PAGE, "rb") as fh:
                    return self._send(fh.read(), "text/html; charset=utf-8")
            if url.path in ("/", "/play", "/play.html"):
                with open(os.path.join(ROOT, "tools", "play.html"), "rb") as fh:
                    return self._send(fh.read(), "text/html; charset=utf-8")
            if url.path == "/api/options":
                return self._send(json.dumps({"pilots": PILOTS, "decks": DECKS, **looks()}))
            if url.path == "/api/start":
                job = Job(q["pa"], q["da"], q["pb"], q["db"], int(q.get("seed", 1)),
                          q.get("evos", "1") == "1")
                jid = str(next(_ids))
                JOBS[jid] = job
                threading.Thread(target=job.run, daemon=True).start()
                for old in [k for k in JOBS if int(k) < int(jid) - 5]:
                    JOBS.pop(old, None)
                return self._send(json.dumps({"job": jid}))
            if url.path == "/api/play/start":
                job = PlayJob(q["ai"], q["mine"], q["theirs"], int(q.get("seed", 1)),
                              q.get("evos", "1") == "1", float(q.get("speed", 1)))
                for old in JOBS.values():
                    old.stop = True              # an abandoned game would slow this one
                jid = str(next(_ids))
                job.asked = time.time()
                JOBS[jid] = job
                self._started(jid)
                threading.Thread(target=job.run, daemon=True).start()
                return self._send(json.dumps({"job": jid}))
            if url.path == "/api/play/act":
                JOBS[q["job"]].act(q["slot"], q["x"], q["y"], q.get("card"))
                return self._send("{}")
            if url.path == "/api/play/cancel":
                JOBS[q["job"]].cancel()
                return self._send("{}")
            if url.path == "/api/play/where":
                return self._send(json.dumps(JOBS[q["job"]].where(q["slot"])))
            if url.path == "/api/recordings":
                d = os.path.join(ROOT, "recordings")
                names = sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []
                return self._send(json.dumps(names))
            if url.path == "/api/recording":
                d = os.path.join(ROOT, "recordings")
                name = os.path.basename(q["name"])
                with open(os.path.join(d, name), "rb") as fh:
                    return self._send(fh.read())
            if url.path == "/api/frames":
                job = JOBS[q["job"]]
                job.asked = time.time()
                start = int(q.get("from", 0))
                patience = time.perf_counter() + min(float(q.get("wait", 0)), 5.0)
                while len(job.frames) <= start and not job.done and time.perf_counter() < patience:
                    time.sleep(0.005)            # the page asks once and hears at the next tick
                frames = job.frames[start:start + 1200]
                return self._send(json.dumps({
                    "frames": frames, "next": start + len(frames),
                    # The play page follows ``casts``; only the watching page needs every sighting.
                    "plays": [] if "cfrom" in q else job.plays,
                    "casts": getattr(job, "casts", [])[int(q.get("cfrom", 0)):],
                    "done": job.done and start + len(frames) >= len(job.frames),
                    "decisions": getattr(job, "decisions", [])[int(q.get("dfrom", 0)):],
                    "error": self._told(job.error), "result": job.result, "meta": job.meta,
                    "saved": getattr(job, "saved", None)},
                    separators=(",", ":")))
            self._send("not found", "text/plain", 404)
        except Exception:
            self._send(json.dumps({"error": traceback.format_exc()}), code=500)


class PublicHandler(Handler):
    """The game for people on other machines (``--public-port``, behind a tunnel). It opens only
    with the key of the link, plays only the listed AIs and decks, and shows no errors' details.
    One game runs at a time: while somebody plays, others are told to wait."""

    timeout = 20                             # for a silent connection
    key = None
    playing = [None, None, 0.0]              # job id, player, when they last asked for frames
    gate = threading.Lock()

    def _cookie(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _known(self, text):
        return hmac.compare_digest(text.encode(), self.key.encode())

    def _send(self, body, ctype="application/json", code=200):
        if code == 500:
            body = json.dumps({"error": "That did not work. Please reload the page."})
        super()._send(body, ctype, code)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/" and self._known(q.get("key", "")):
            self.send_response(303)              # the key leaves the address bar
            for c in ("key=" + self.key, "player=" + (self._cookie("player") or secrets.token_urlsafe(12))):
                self.send_header("Set-Cookie", c + "; Path=/; Max-Age=2592000; HttpOnly; Secure; SameSite=Lax")
            self.send_header("Location", "/")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if not self._known(self._cookie("key")):
            return self._send("This game needs its full link.", "text/plain", 403)
        if url.path == "/api/recordings":        # the saved games are the owner's
            return self._send("[]")
        refused = self._refuse(url.path, q)
        if refused:
            return self._send(json.dumps({"error": refused}))
        super().do_GET()

    def _refuse(self, path, q):
        """Why this request is not answered, or None."""
        cls, me = PublicHandler, self._cookie("player")
        if path in ("/", "/play", "/api/options"):
            return None
        if path not in ("/api/play/start", "/api/play/act", "/api/play/cancel", "/api/play/where", "/api/frames"):
            return "Not available here."
        with cls.gate:
            job, player, seen = cls.playing
            if path == "/api/play/start":
                if q.get("ai") not in [p[0] for p in PILOTS] or \
                        any(q.get(k) not in DECK_BY_NAME for k in ("mine", "theirs")) or \
                        q.get("speed", "1") not in ("0.5", "0.75", "1"):
                    return "Pick an AI and a deck from the lists."
                busy = [j for j in list(JOBS.values()) if isinstance(j, PlayJob) and not j.done
                        and time.time() - getattr(j, "asked", 0) < 10]
                if busy and not (job in JOBS and busy == [JOBS[job]] and player == me):
                    return "Somebody is playing right now. Try again in a few minutes."
                cls.playing = [None, me, time.time()]      # the job's number follows, see _started
                return None
            if q.get("job") != job or player != me:
                return "That game is over or belongs to somebody else."
        return None

    def _started(self, jid):
        PublicHandler.playing = [jid, self._cookie("player"), time.time()]
        JOBS[jid].meta["public"] = True          # perhaps not the owner's own game

    def _told(self, error):
        return error and "The game hit a problem."


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):       # a closed page is no error
            super().handle_error(request, client_address)


class PublicServer(Server):
    """Serves ``PublicHandler``, at most ``ROOM`` connections at once."""

    ROOM = 48

    def __init__(self, address):
        super().__init__(address, PublicHandler)
        self.room = threading.BoundedSemaphore(self.ROOM)

    def process_request(self, request, client_address):
        if not self.room.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except Exception:
            self.room.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()


def prefer_this_process():
    """Above-normal priority on Windows: the game and the AI hand the engine over 20 times a
    second, and on a full CPU each hand-over would otherwise wait behind the other jobs."""
    if sys.platform == "win32":
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x8000)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--public-port", type=int, default=0,
                    help="also serve the locked-down game here, for a tunnel; the key is in $CRSIM_PUBLIC_KEY")
    args = ap.parse_args()
    prefer_this_process()
    if args.public_port:
        PublicHandler.key = os.environ.get("CRSIM_PUBLIC_KEY", "")
        if len(PublicHandler.key) < 16:
            ap.error("--public-port needs a key of 16 characters or more in CRSIM_PUBLIC_KEY")
        threading.Thread(target=PublicServer(("127.0.0.1", args.public_port)).serve_forever,
                         daemon=True).start()
    srv = Server(("127.0.0.1", args.port), Handler)
    print("crsim live viewer on http://localhost:%d/" % args.port, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
