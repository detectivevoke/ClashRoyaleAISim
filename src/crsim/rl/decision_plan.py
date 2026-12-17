"""The slow loop of the decision player: a game plan, and a guess of the opponent's next play.

Both are questions with a fixed list of answers, asked through the selector interface of
``crsim.rl.decision``: ``http`` (a model), ``random`` (the control) or ``prior`` (the plain
rules below, the control a model has to beat). Only public information is read: our
observation, the play log, and what ``OpponentTracker`` derives from them.

**Plan** (``plan=advise`` or ``plan=constrain``, asked of ``planner``). Asked every
``plan_every`` seconds and early when a tower falls, double elixir or overtime begins, a Hog
counter is played, or the plan in force stops applying. ``advise`` marks each option as
fitting the plan or not and removes nothing, so a selector that does not read text
(``lookahead``, ``prior``, ``random``) plays exactly as without it. ``constrain`` offers only
the options that fit, except that:

* waiting is never removed;
* under a real threat every option that answers it stays, and if no option is known to
  answer it, nothing is removed;
* at 9+ elixir the filter never leaves waiting as the only choice.

``spell_cycle`` also offers the Fireball on the named tower, which the option builders only
do late; this is the one option ``constrain`` can add.

**Next play** (``next_play=prior|random|http``): which card, and which lane. The answer is
shown to the fast question as ``enemy.next_play_guess``. ``DecisionPlayer.slow.card_probs()``
and ``hand_weight(hand, probs)`` are there to weight sampled opponents; nothing uses them yet.

An answer takes effect ``delay_steps`` after its question, like a play. A failed request
keeps the old plan and is counted in the player's ``errors``.

    python -m crsim.rl.decision_plan [--games 6] [--selectors prior,random]   # score the guess
"""

import argparse
import json
import math
from collections import namedtuple

import numpy as np

from crsim import env as _env
from crsim.battle import resolve_card_row
from crsim.rl import bots as B
from crsim.rl import decision as D
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

LANES = ("left", "right")
FULL = 9.0                         # elixir from which holding back wastes it
EVENT_GAP_S = 3.0                  # least time between two plan questions

PLAN_INSTRUCTIONS = (
    "You are the strategist for the side called `mine` in a live match; `briefing` explains the game and "
    "our deck, the rest of the state is the board now. Choose the game plan for the next 10 to 20 seconds. "
    "A faster player picks each card to fit your plan and always answers real threats first."
)
NEXT_INSTRUCTIONS = (
    "Predict the opponent. Each option is a card that may be in the hand of the side called `enemy`, and the "
    "lane they would play it in. `elixir_estimate` is what they can spend. Choose the play they make next."
)
PLANS = {
    "defend": "Defend cheaply and counter-push: hold the Hog until one of our troops survives to walk with it, "
              "and keep elixir for an answer.",
    "pressure": "Pressure the %(lane)s lane, where their defence is weaker: send the Hog there whenever it is "
                "affordable and cycle cheap cards to get back to it.",
    "bait": "Bait out %(card)s, their counter to the Hog: hold the Hog and play other cards until they spend it.",
    "punish": "Punish now: their Hog counters are out of hand or they are low on elixir. Send the Hog in the "
              "%(lane)s lane as soon as possible and save elixir for it.",
    "spell_cycle": "Finish the low %(lane)s tower with spells: keep Fireball and The Log for that tower, defend, "
                   "and cycle cheap cards to get back to them.",
    "protect": "Protect the lead: no attacks, keep at least 4 elixir for defence, let the clock run.",
}


# -- shared ---------------------------------------------------------------------------

def ask(selector, state, instructions, options, rng):
    """One question. ``options`` have ``.describe()`` and ``.prior``. Returns (index of the
    choice, probability per option, the criteria sent)."""
    order = [int(i) for i in rng.permutation(len(options))]
    shown = {"option_%d" % (n + 1): options[i] for n, i in enumerate(order)}
    criteria = {k: o.describe() for k, o in shown.items()}
    pick, probs = selector.choose(state, instructions, criteria, shown, rng)
    p = np.zeros(len(options))
    if probs:
        for n, i in enumerate(order):
            p[i] = max(float(probs.get("option_%d" % (n + 1), 0.0)), 0.0)
    elif isinstance(selector, D.PriorSelector):
        p[:] = [o.prior for o in options]
    chosen = order[list(shown).index(pick)]
    if not p.sum() > 0:                                # no probabilities: what is known of them
        p[:] = 1.0
        if len(p) > 1 and not isinstance(selector, D.RandomSelector):
            p[chosen] = len(p) - 1.0                   # half the mass on the choice
    return chosen, p / p.sum(), criteria


_INFO = {}


def _info(key):
    if key not in _INFO:
        try:
            row = resolve_card_row(key)
        except Exception:
            row = key
        _INFO[key] = B.card_info(row, S._cost(key), S._is_spell(key))
    return _INFO[key]


def _lane(x):
    return 0 if x < B.W / 2 else 1


# -- the plan -------------------------------------------------------------------------

class Plan:
    def __init__(self, name, prior, lane=0, card=None):
        self.name, self.prior, self.lane, self.card = name, float(prior), lane, card
        self.key = (name, card)
        self.text = PLANS[name] % {"lane": LANES[lane], "card": card}

    def describe(self):
        return self.text

    def allows(self, o, view):
        """Does option ``o`` fit this plan, when there is no threat to answer?"""
        if not o.action:
            return True
        full, left = view.elixir >= FULL, view.elixir - o.cost
        hog, attack = _info(o.card).wincon, o.intent == "attack"
        if hog and self.name in ("pressure", "punish"):
            return _lane(o.x) == self.lane
        if self.name == "protect":
            return full or (not attack and left >= 4)
        if self.name == "defend":
            if attack:
                return full or any(r["value"] >= 2 and not r["building"] and r["frac"] >= 0.3
                                   and r["y"] > B.RIVER_Y - 4000 for r in view.own)
            return full or left >= 3
        if self.name == "bait":
            return full or not hog
        if self.name == "spell_cycle" and o.intent == "spell":
            return o.y >= 12500 and abs(o.x - B.LANE_X[self.lane]) <= 3000
        if self.name == "punish" and not full:
            return o.cost <= 2 or left >= next((s.cost for s in view.slots if s.info.wincon), 11)
        return full or o.cost <= 2 or not attack or _lane(o.x) == self.lane


def plans(view, expert):
    """The plans that make sense now. ``prior`` is the rules' preference."""
    tracker = expert.tracker
    lane, weak = expert._hog_lane(view), view.weak_lane()
    ahead, behind = expert._standing(view)
    counters = tracker.counters_in_hand()
    push = sum(r["value"] for r in view.enemy if not r["building"])
    out = [Plan("defend", 2.5 if push >= 5 else 1.0),
           Plan("pressure", 3.5 if behind and view.double else 1.5, lane)]
    if counters:
        count = [k for _, k, _, _ in tracker.history].count
        out.append(Plan("bait", 2.0, lane, max(counters, key=count)))
    if tracker.elixir <= 3.0 or (tracker.counters() and not counters):
        out.append(Plan("punish", 3.0, lane))
    alive = [k for k in (0, 1) if view.enemy_towers[k][0]]
    weak = min(alive, key=lambda k: view.enemy_towers[k][1]) if alive else None
    if weak is not None and view.enemy_towers[weak][1] <= (0.3 if view.overtime else 0.16):
        out.append(Plan("spell_cycle", 5.0, weak))      # 3 Fireballs take about 16% of a tower
    if ahead:
        out.append(Plan("protect", 4.0 if view.double else 1.0))
    return out


def threats(view, tracker):
    """Where the enemy is attacking or about to: troops near or past the river, and a
    troop or troop spell just played on our half (a Goblin Barrel still in the air)."""
    out = [(r["x"], r["y"]) for r in view.enemy
           if not r["building"] and r["y"] < B.RIVER_Y + 4000]
    for tick, k, x, y in (tracker.history[-3:] if tracker is not None else ()):
        if y < B.RIVER_Y and view.tick - tick <= 3 * B.TICKS_PER_S \
                and (_info(k).troop_spell or not _info(k).spell):
            out.append((x, y))
    return out


def answers(o, spots):
    """Could option ``o`` answer an attack at ``spots``? Any spell, and any card but a
    building-targeter on our half in an attacked lane or the centre."""
    if not o.action or not spots or _info(o.card).wincon:
        return False
    return _info(o.card).spell or o.intent == "defend" or (o.y < B.RIVER_Y and (
        abs(o.x - B.W / 2) < 3000 or _lane(o.x) in {_lane(x) for x, _ in spots}))


def constrain(plan, options, view, tracker):
    """The options that fit ``plan``; the module docstring lists what is never removed."""
    spots = threats(view, tracker)
    if spots and not any(answers(o, spots) for o in options):
        return options
    keep = [o for o in options if answers(o, spots) or plan.allows(o, view)]
    if view.elixir >= FULL and not any(o.action for o in keep):
        return options
    return keep


def _tower_fireball(plan, view, options):
    for s in view.playable:
        if H.card_key(s.info.row) == "Fireball":
            x, y = B.LANE_X[plan.lane], B.H - 6500.0
            a = int(view.place(s, x, y))
            if a and a not in [o.action for o in options]:
                return [D.Option(a, "Fireball", s.cost, x, y, "spell", 0.1)]
    return []


# -- the opponent's next play -----------------------------------------------------------

def hand_odds(tracker):
    """{card: chance that it is in the opponent's hand}, from the public play log."""
    recent = [k for _, k, _, _ in tracker.history[-4:]]
    seen = tracker.seen()
    held = [k for k in seen if k not in recent][-4:]
    odds = {k: 1.0 for k in held}
    need = 4 - len(held)
    if need <= 0 or len(seen) >= 8:
        return odds
    if S._POOL is None:
        S._POOL = S._meta_pool()
    pool = {k: n for k, n in S._POOL.items() if k not in seen}
    decks = S.infer_decks(seen)
    total = float(sum(pool.values()))
    q = {k: (0.15 if decks else 1.0) * (8 - len(seen)) * n / total for k, n in pool.items()}
    for _, p, keys in decks:
        for k in keys:
            if k not in seen:
                q[k] = q.get(k, 0.0) + 0.85 * p
    scale = need / sum(q.values())
    odds.update((k, min(v * scale, 1.0)) for k, v in q.items())
    return odds


class NextPlay:
    """One possible next play."""

    def __init__(self, card, lane, prior, facts):
        self.card, self.lane, self.prior, self.facts = card, lane, float(prior), facts

    def describe(self):
        return json.dumps({"card": self.card, "lane": LANES[self.lane], **self.facts}, separators=(",", ":"))


def next_plays(view, tracker, max_cards=8):
    """The plays on offer (card x lane) with the rules' odds as ``prior``."""
    odds = hand_odds(tracker)
    cards = sorted(odds, key=lambda k: (-odds[k], k))[:max_cards]
    played = [k for _, k, _, _ in tracker.history]
    # What they may be answering: our troops at or past the river, by lane.
    ours = [[r for r in view.own if not r["building"] and r["y"] > B.RIVER_Y - 1500 and _lane(r["x"]) == k]
            for k in (0, 1)]
    push = [sum(r["value"] for r in view.enemy if not r["building"] and _lane(r["x"]) == k) for k in (0, 1)]
    ready = [sum(r["value"] for r in view.own if not r["building"] and _lane(r["x"]) == k) for k in (0, 1)]
    weak = 0 if view.own_towers[0][1] <= view.own_towers[1][1] else 1
    last = _lane(tracker.history[-1][2]) if tracker.history else None
    out = []
    for k in cards:
        i = _info(k)
        facts = {"cost": int(i.cost), "affordable_now": bool(i.cost <= tracker.elixir + 0.5),
                 "times_played": played.count(k),
                 "plays_since": played[::-1].index(k) if k in played else "never seen"}
        for lane in (0, 1):
            f = -0.7 * max(i.cost - tracker.elixir - 0.5, 0.0) + 0.1 * min(facts["plays_since"] if k in played else 0, 8)
            f += 0.2 * (lane == last)
            if ours[lane]:
                runner = any(r["wincon"] for r in ours[lane])
                if runner and H.is_hog_counter(k):
                    f += 2.0
                elif i.spell:
                    f += 0.8 if i.damage_spell and sum(r["value"] for r in ours[lane]) >= i.cost else -0.5
                else:
                    f += -0.5 if i.wincon else 1.0
            elif i.spell and not i.troop_spell:
                f += 0.3 if i.damage_spell and ready[lane] >= i.cost else -1.5
            elif i.building:
                f -= 0.7
            elif i.wincon or i.troop_spell:
                f += 0.5 + 0.4 * (lane == weak)
            else:
                f += 0.7 * (push[lane] >= 3)
            out.append(NextPlay(k, lane, odds[k] * math.exp(f), facts))
    return out


def by_card(plays, p):
    out = {}
    for o, q in zip(plays, p):
        out[o.card] = out.get(o.card, 0.0) + float(q)
    return out


def hand_weight(hand, probs, floor=0.05):
    """Relative weight of a sampled opponent hand (card keys) given the next-play odds:
    the chance that the predicted next card is one it holds. ``probs`` None: 1."""
    return 1.0 if not probs else floor + sum(probs.get(H.card_key(c), 0.0) for c in set(hand))


# -- the loop -------------------------------------------------------------------------

class SlowLoop:
    """Keeps the plan and the next-play guess of one ``DecisionPlayer``."""

    def __init__(self, cfg, planner=None, guesser=None):
        self.cfg = cfg
        if cfg.plan not in ("", "advise", "constrain"):
            raise ValueError("plan must be 'advise' or 'constrain', not %r" % cfg.plan)
        self.planner = planner or (self._selector(cfg.planner) if cfg.plan else None)
        self.guesser = guesser or (self._selector(cfg.next_play) if cfg.next_play else None)
        self.reset(None)

    @staticmethod
    def _selector(name):
        if name not in ("http", "random", "prior"):
            raise ValueError("a plan or next play comes from http, random or prior, not %r" % name)
        return D.SELECTORS[name]()

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)           # its own stream: the fast loop's draws stay the same
        self.plan, self.guess = None, None     # in force: a Plan; [(NextPlay, probability)]
        self.landing = []                      # [(step, "plan" or "guess", value, plays seen)]
        self.asked_at, self.mark = None, None
        self.asked = self.errors = 0
        self.history = []                      # (tick, plan key) of every answer

    def card_probs(self):
        """{card: probability that the opponent plays it next}, or None."""
        return by_card(*zip(*self.guess)) if self.guess else None

    def _ask(self, player, kind, selector, state, instructions, options):
        self.asked += 1
        try:
            i, p, criteria = ask(selector, state, instructions, options, self.rng)
        except D.DecisionError as e:
            self.errors += 1
            player.errors += 1
            player.last_error = str(e)
            return None
        if player.log is not None:
            player.log.write(json.dumps({"step": player.step, "question": kind, "state": state, "criteria": criteria,
                                         "choice": options[i].describe(),
                                         "probabilities": [round(float(x), 3) for x in p]}) + "\n")
        return i, p

    def _land(self, step, n_plays):
        for due, kind, value, n in list(self.landing):
            if step >= due:
                self.landing.remove((due, kind, value, n))
                setattr(self, kind, value)
                if kind == "guess":
                    self.guess_at = n
        if self.guess is not None and self.guess_at != n_plays:
            self.guess = None                  # they have played: it answered an older question

    def update(self, player, view):
        """Ask what is due and bring landed answers into force."""
        cfg, tracker, step = self.cfg, player.expert.tracker, player.step
        n_plays = len(tracker.history)
        self._land(step, n_plays)
        if self.planner is not None:
            offer = plans(view, player.expert)
            now = ([t[0] for t in view.own_towers + view.enemy_towers], view.double, view.overtime,
                   sum(H.is_hog_counter(k) for _, k, _, _ in tracker.history))
            age = math.inf if self.asked_at is None else (view.tick - self.asked_at) / B.TICKS_PER_S
            stale = self.plan is not None and self.plan.key not in [p.key for p in offer]
            if age >= cfg.plan_every or (age >= EVENT_GAP_S and (stale or now != self.mark)):
                self.asked_at, self.mark = view.tick, now
                state = D.board_state(view, player.expert, cfg)
                state["current_plan"] = self.plan.text if self.plan else "none yet"
                got = self._ask(player, "plan", self.planner, state, PLAN_INSTRUCTIONS, offer)
                if got is not None:
                    self.history.append((int(view.tick), offer[got[0]].key))
                    self.landing.append((step + cfg.delay_steps, "plan", offer[got[0]], n_plays))
        if self.guesser is not None:
            offer = next_plays(view, tracker)
            got = self._ask(player, "next_play", self.guesser, D.board_state(view, player.expert, cfg),
                            NEXT_INSTRUCTIONS, offer)
            if got is not None:
                self.landing.append((step + cfg.delay_steps, "guess", list(zip(offer, got[1])), n_plays))
        self._land(step, n_plays)

    def options(self, options, view, tracker):
        if self.plan is None:
            return options
        if self.cfg.plan == "constrain":
            extra = _tower_fireball(self.plan, view, options) if self.plan.name == "spell_cycle" else []
            return constrain(self.plan, options + extra, view, tracker)
        fits = {id(o) for o in constrain(self.plan, options, view, tracker)}
        for o in options:
            o.note = "yes" if id(o) in fits else "no"
        return options

    def annotate(self, state):
        if self.plan is not None:
            state = {**state, "current_plan": self.plan.text}
        if self.guess:
            top = sorted(self.guess, key=lambda g: -g[1])[:3]
            state = {**state, "enemy": {**state["enemy"], "next_play_guess": [
                {"card": o.card, "lane": LANES[o.lane], "chance": round(float(p), 2)} for o, p in top]}}
        return state


# -- scoring the next-play guess offline ---------------------------------------------------

def baselines(tracker):
    """{name: {card: weight}}: what counting alone predicts."""
    played = [k for _, k, _, _ in tracker.history]
    odds = hand_odds(tracker)
    seen = {k: played.count(k) for k in played}
    since = {k: played[::-1].index(k) for k in seen}
    return {"frequency": {**{k: 0.01 * v for k, v in odds.items() if k not in seen}, **seen},
            "cycle": {k: v * (1 + since.get(k, 0)) for k, v in odds.items()},
            "frequency+cycle": {k: v * (1 + seen.get(k, 0)) + 0.001 * since.get(k, 0) for k, v in odds.items()}}


Question = namedtuple("Question", "state plays base")


class _Watcher(_env.Policy):
    """Plays the rules expert and scores guesses against what the opponent then does.

    A question is drawn up every second and after each enemy play, as the player would;
    the newest one from before a play is the one scored."""

    def __init__(self, selectors, libraries, rows, tag):
        self.expert, self.selectors, self.libraries = H.Hog28Expert(), selectors, libraries
        self.rows, self.tag, self.cfg = rows, tag, D.DecisionConfig()

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.rng, self.n, self.step, self.q = _seeded_rng(seed), 0, 0, None

    def _question(self, obs, mask, ctx):
        view, tracker, out = B.View(obs, mask, ctx), self.expert.tracker, {}
        for name, decks in self.libraries.items():
            S._DECKS = decks
            out[name] = Question(D.board_state(view, self.expert, self.cfg), next_plays(view, tracker),
                                 baselines(tracker))
        return out

    def _score(self, play):
        _, card, x, _ = play
        lane = _lane(x)
        for lib, q in self.q.items():
            found = {k: (w, None) for k, w in q.base.items()}
            for name, sel in self.selectors.items():
                try:
                    _, p, _ = ask(sel, q.state, NEXT_INSTRUCTIONS, q.plays, self.rng)
                except D.DecisionError:
                    self.rows.append({**self.tag, "decks": lib, "guess": name, "failed": 1})
                    continue
                best = max(range(len(p)), key=lambda i: (p[i], self.rng.random()))
                found[name] = (by_card(q.plays, p), q.plays[best])
            for name, (w, best) in found.items():
                # Ties are broken at random, so equal weights score like chance.
                order = sorted(w, key=lambda k: (-w[k], self.rng.random()))
                rank = order.index(card) if w.get(card, 0) > 0 else 99
                row = {**self.tag, "decks": lib, "guess": name, "n": self.n, "card": card, "rank": rank,
                       "p": w.get(card, 0.0) / sum(w.values())}
                if best is not None:
                    row["both"] = best.card == card and best.lane == lane
                self.rows.append(row)

    def act(self, obs, mask, ctx):
        action = self.expert.act(obs, mask, ctx)
        history = self.expert.tracker.history
        new = len(history) > self.n
        if new and self.q is not None:
            self._score(history[self.n])
        self.n = len(history)
        if new or self.step % self.cfg.ask_every == 0:
            self.q = self._question(obs, mask, ctx)
        self.step += 1
        return action


def score(selectors, games=6, seed=2026):
    """Rows of every guess in ``games`` games (the rules expert against each counter bot in
    turn). ``decks=blind``: the opponent's deck, and any like it, removed from the guesser."""
    from crsim.rl import az_loop as L
    rows, bots, before = [], L.counter_bots(), S._DECKS
    try:
        for g in range(games):
            name, make = bots[g % len(bots)]
            opp = make()
            deck = tuple(getattr(opp, "deck", ()) or L._meta_counter_deck(_seeded_rng(seed + g)))
            S.forget_deck(deck)
            libs = {"known": S._known_decks(), "blind": S._DECKS}
            me, team = _Watcher(selectors, libs, rows, {"bot": name, "game": g}), g % 2
            L.play_game(me, opp, seed + g, team, (L.HOG_2_8, deck) if team == 0 else (deck, L.HOG_2_8))
    finally:
        S._DECKS = before
    return rows


def table(rows):
    out = ["| Opponent's deck | Guess | Plays | Top-1 | Top-3 | Card and lane | Failed |", "|---|---|---|---|---|---|---|"]
    for lib in ("known", "blind"):
        for name in dict.fromkeys(r["guess"] for r in rows):
            mine = [r for r in rows if r["decks"] == lib and r["guess"] == name]
            ok = [r for r in mine if "rank" in r]
            if not ok:
                continue
            both = [r["both"] for r in ok if "both" in r]
            out.append("| %s | %s | %d | %.0f%% | %.0f%% | %s | %d |" % (
                lib, name, len(ok), 100 * np.mean([r["rank"] < 1 for r in ok]),
                100 * np.mean([r["rank"] < 3 for r in ok]),
                "%.0f%%" % (100 * np.mean(both)) if both else "-", len(mine) - len(ok)))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="Score the next-play guess against simulated opponents.")
    ap.add_argument("--games", type=int, default=6)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--selectors", default="prior,random", help="comma-separated: prior, random, http")
    ap.add_argument("--out", default=None, help="keep the rows as JSON lines")
    a = ap.parse_args()
    rows = score({n: SlowLoop._selector(n) for n in a.selectors.split(",")}, a.games, a.seed)
    if a.out:
        with open(a.out, "w", encoding="utf8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)
    print(table(rows))


if __name__ == "__main__":
    main()
