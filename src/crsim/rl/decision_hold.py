"""What a 3 s prediction leaves out of a play's score: the cards it can no longer answer with.

``decision.add_lookahead`` scores what a play does within ``horizon``. It has no term for no
longer holding the card, and the simulated opponent never throws a Goblin Barrel, so The Log on
a lone Knight looks as good as its damage. The settings here (``decision.DecisionConfig``; all
off at 0) correct the simulated score, in elixir (the score's own unit before its ``tanh``), or
add options for the simulation to judge. Everything is a weight: nothing is forbidden. Only the
observation and the public play log (``hog28.OpponentTracker``) are read.

``hold``      spending a spell or building costs ``hold`` x what it is worth, above half of the
              best other answer left in our hand, against the card the opponent has SHOWN that needs
              it most, scaled by how soon the tracker says that card can be back in hand. What
              the play itself answers is taken off, so The Log on the gang it is held for is free.
              Troops are not charged: they stay on the board and still answer.
``hog``       the win condition gains ``hog`` when every Hog counter seen is out of hand or
              unaffordable, and loses it when one is ready or stands on the board (half of it in
              the lane away from a building that does not stand in the centre). Nothing before a counter is seen.
``pull``      the win condition pays ``pull`` x what it still loses after the short look while an
              enemy building stands: the same board run on to 9 s with and without the play, no
              new cards on either side. Range, ramp and the building's remaining life are the
              engine's own; a Hog that gets past it, or sees it expire, pays nothing.
``send``      the win condition gains ``send`` x what it is still expected to do after the short
              look, up to 9 s: simulated on this board once for nobody answering and once for each
              shown card that could answer it, weighted by how likely that card is in their hand
              and paid for. So a spent counter, low elixir, a troop walking in front and the other
              lane all count through what they do to the damage. Also offers the outer bridge tiles.
              Replaces ``pull`` and ``hog`` (do not add them).
``reserve``   a play pays ``reserve`` x what it costs us against the card they can play now that
              it leaves us least able to answer: cards and elixir left after it, against those
              left after waiting. Only a card that would take ``DANGER`` of what is left of our
              weaker tower counts (with no such limit it took about 500 more tower damage a game),
              and a troop or building placed against a live attack is free. Not added to ``hold``:
              the larger of the two counts.
              A Goblin Barrel in the air counts as ready, unless the play is an answer to it.
``flight``    while a Goblin Barrel is in the air every option is looked at until this many ticks
              after it lands. A play made within 1.5 s of the throw otherwise ends its 3 s look
              before the first stab (88 ticks after the throw), so a Cannon elsewhere looks free.
``guard``     damage to our towers within the short look counts ``1 + guard`` times.
``edge``      a play must beat waiting by ``edge`` unless we have ``edge_full`` elixir; half of
              it in double elixir.
              Not for the Hog: it needs longer than the prediction to reach a tower, so it can
              only lose here; ``hog`` judges it.
``last``      the last elixir is dearer than the first: a play pays ``last`` x the growth of
              (what they can spend - what we have left)^2 / (2 x what they can spend), their elixir by
              the tracker's estimate and at most ``SPEND``; half of it in double elixir. Nothing while
              we keep more than they have. Unlike ``edge`` it depends on cost and on both sides'
              elixir and the Hog pays too; unlike ``reserve`` it needs no card to be named.
              From 78 lost games: before attacks we could not pay an answer to, leaving out the
              Hog, the Musketeer or The Log of the 8 s before would mostly have helped.
``ties``      scores that differ by rounding noise are equal, so the rules' order breaks the tie.
              Without it a troop at the back (its cost lost, its worth gained) beats waiting
              whenever the two sums happen to differ in the 16th digit.
``incoming``  options while a Goblin Barrel is in the air: The Log from three distances, each
              cheap troop on the landing spot, and two cheap troops together.
``spots``     troops are also offered in the middle (centre, in front of each tower), and melee
              ones at both bridges; the rules' wish to cycle at the back becomes a wish to
              cycle there, except for a ranged troop, which top players do start at the back.

What each card is worth against each other card comes from simulation, not from a list: an
isolated attack on one tower with and without the answer, at several moments and places
(``data/answer_values.json``). For another deck or a changed engine:

    python -m crsim.rl.decision_hold --build [--procs 3]
"""

import argparse
import json
import math
import os

from crsim.rl import bots as B
from crsim.rl import search as S
from crsim.rl.experts import hog28 as H

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "answer_values.json")
PAIR = "IceSpirits+Skeletons"
PLACE_TICKS = 20                   # from the play to the launch
BARREL_SPEED = 594.0               # units a tick: 59 ticks from the play to the goblins (measured)
LANDED_TICKS = 25                  # the goblins' first hit comes 29 ticks after they land
ELSEWHERE = 0.5                    # chance that another answer in hand now is still there, and paid for
MAX_WORTH = 4.0                    # elixir; a tower lost in the isolated attack would dwarf the rest
SOON_TICKS = 40                    # an answer may be paid for this long after the threat is played
SPEND = 6.0                        # ``last``: they rarely put more than this into one attack at once
DANGER = 0.4                       # ``reserve``: the part of the weaker tower a card must threaten
CROWN = 6.0                        # elixir a crown is worth in the simulated score
LONG_LOOK = 180                    # ticks ``pull`` looks on after the play lands
ANSWER_TICKS = 20                  # ``send``: their answer comes this long after the Hog
#: Chance that a card we have not seen is a building, or a plain body in the way (one per deck or so).
UNSEEN = {"Cannon": 0.12, "Knight": 0.25}
_TABLE = None


def wanted(cfg):
    return bool(cfg.hold or cfg.hog or cfg.edge or cfg.ties or cfg.pull or cfg.send or cfg.reserve or cfg.guard or cfg.last or cfg.bank)


def check(cfg):
    if min(cfg.hold, cfg.hog, cfg.edge, cfg.pull, cfg.send, cfg.reserve, cfg.guard, cfg.flight, cfg.last, cfg.bank) < 0:
        raise ValueError("the weights of decision_hold must not be negative")
    if wanted(cfg) and cfg.horizon <= 0:
        raise ValueError("the corrections of decision_hold need horizon > 0")


def table():
    """{"values": {threat: {our card: elixir}}, "units": {threat: [unit rows]},
    "harm": {threat: hit points a full tower loses to it unanswered}}"""
    global _TABLE
    if _TABLE is None:
        with open(PATH, encoding="utf8") as f:
            _TABLE = json.load(f)
    return _TABLE


# -- what the opponent can do, from the play log ------------------------------------------

def readiness(tracker, key):
    """How soon a shown card can be played again: 1 in hand, 0.75 one play away ... 0 just played."""
    played = [k for _, k, _, _ in tracker.history]
    return min(played[::-1].index(key), 4) / 4.0 if key in played else 0.0


def in_flight(view, tracker):
    """[(card, x, y, ticks until it lands)] of troop spells on our half, until just after landing."""
    from crsim.rl.decision_plan import _info
    out = []
    for tick, k, x, y in (tracker.history[-4:] if tracker is not None else ()):
        if y >= B.RIVER_Y or not _info(k).troop_spell:
            continue
        fly = math.hypot(x - B.W / 2, B.H - 3000.0 - y) / BARREL_SPEED if k.startswith("GoblinBarrel") else 0
        left = tick + PLACE_TICKS + fly - view.tick
        if left > -LANDED_TICKS:
            out.append((k, x, y, left))
    return out


# -- the holding cost -----------------------------------------------------------------------

def worth(card, threat, hand):
    """Elixir ``card`` is worth against ``threat``, less what ``hand`` can do without it."""
    v = table()["values"].get(threat, {})
    rest = [h for h in hand if h != card]
    other = [v.get(h, 0.0) for h in rest]
    if all(p in rest for p in PAIR.split("+")):
        other.append(v.get(PAIR, 0.0))
    return min(max(v.get(card, 0.0) - ELSEWHERE * max(other + [0.0]), 0.0), MAX_WORTH)


def _reaches(o, x, y):
    if o.card == "Log":
        return abs(x - o.x) <= 2500 and -500 <= y - o.y <= H.LOG_RANGE + 500
    if o.intent == "spell":
        return math.hypot(x - o.x, y - o.y) <= 3000
    return y < B.RIVER_Y + 2000                    # a building: whatever is coming


def holding_cost(o, view, tracker, hand, flying):
    """Elixir of future answers that playing ``o`` gives up (before the ``hold`` weight)."""
    units = table()["units"]
    seen = tracker.seen()
    flying_now = {k for k, *_ in flying}
    here = [(r["row"], r["x"], r["y"]) for r in view.enemy if not r["building"]]
    answered = [k for k in seen if any(row in units.get(k, ()) and _reaches(o, x, y) for row, x, y in here)]
    answered += [k for k, x, y, _ in flying if _reaches(o, x, y)]
    needed = max([worth(o.card, k, hand) * (1.0 if k in flying_now else readiness(tracker, k))
                  for k in seen] + [0.0])
    return max(needed - max([worth(o.card, k, hand) for k in answered] + [0.0]), 0.0)


# -- elixir kept for the next threat --------------------------------------------------------------

def _answer(threat, hand, elixir, hp):
    """Elixir the best affordable answer to ``threat`` saves us."""
    v, harm = table()["values"].get(threat, {}), table()["harm"].get(threat, 0)
    cards = [c for c in set(hand) if H._cost(c) <= elixir]
    if set(PAIR.split("+")) <= set(hand) and sum(map(H._cost, PAIR.split("+"))) <= elixir:
        cards.append(PAIR)
    got = max([v.get(c, 0.0) for c in cards] + [0.0])
    if not got:
        return 0.0
    return min(got, MAX_WORTH) + CROWN * min(harm / max(hp, 1.0), 1.0) * got / max(v.values())


def look_ticks(horizon, view, tracker, flight, delay):
    """``horizon``, stretched to ``flight`` ticks after the landing of what is in the air."""
    ends = [int(math.ceil(left)) + flight - delay for *_, left in in_flight(view, tracker)] if flight else []
    return max([horizon] + ends)


def reserve_cost(o, view, tracker, hand, flying=()):
    """Elixir that playing ``o`` takes from our answer to what they can play now."""
    alive = [f for a, f in view.own_towers[:2] if a]
    hp = 3052.0 * min(alive) if alive else 3052.0
    rate = 1.0 if not view.double else (3.0 if view.tick >= 4800 else 2.0)
    soon = SOON_TICKS / B.TICKS_PER_S / 2.8 * rate
    left = [h for h in hand if h not in (o.card, o.partner)]
    worst = 0.0
    coming = {}
    for k, x, y, _ in flying:
        at_it = _reaches(o, x, y) if o.intent == "spell" else math.hypot(o.x - x, o.y - y) <= 4000
        coming[k] = not at_it
    if o.intent == "defend":
        return 0.0
    for k in tracker.seen():
        ready = readiness(tracker, k)
        if table()["harm"].get(k, 0) < DANGER * hp:
            continue
        if k in coming:
            ready = float(coming[k])
        elif ready < 0.75 or H._cost(k) > tracker.elixir + 1.0:
            continue
        before = _answer(k, hand, view.elixir + soon, hp)
        worst = max(worst, ready * (before - _answer(k, left, view.elixir - o.cost + soon, hp)))
    return worst


def last_cost(cost, ours, theirs):
    """Elixir that spending ``cost`` of ``ours`` is dearer than its face value (``last``)."""
    need = min(max(theirs, 0.0), SPEND)
    if not need:
        return 0.0
    return (max(need - max(ours - cost, 0.0), 0.0) ** 2 - max(need - ours, 0.0) ** 2) / (2 * need)


PURSE = 6.0                        # elixir: a Hog and something to answer with


def bank_cost(cost, ours):
    """Elixir that spending ``cost`` of ``ours`` is dearer than its face value (``bank``): nothing above
    ``PURSE``, more the emptier the purse gets. Unlike ``last`` it does not ask what they hold: against a
    person the player lived at 2.0 elixir on average, under 3 two thirds of the time, on plays worth 0.02
    more than waiting, and could pay for no Hog from 0:10 to 2:35."""
    return (max(PURSE - max(ours - cost, 0.0), 0.0) ** 2 - max(PURSE - ours, 0.0) ** 2) / (2 * PURSE)


# -- Hog timing ------------------------------------------------------------------------------

def hog_outlook(view, tracker, x):
    """1: every Hog counter seen is out of reach; down to -1: one is ready or standing; 0: none seen."""
    standing = [r for r in view.enemy if r["building"] and r["y"] > B.RIVER_Y and r["frac"] > 0.25
                and r["row"] not in ("KingTower", "PrincessTower")]
    if standing:
        return -1.0 if any(abs(r["x"] - B.W / 2) <= 3000 or (r["x"] < B.W / 2) == (x < B.W / 2)
                           for r in standing) else -0.5
    if not tracker.counters():
        return 0.0
    return -1.0 if any(H._cost(k) <= tracker.elixir + 1.0 for k in tracker.counters_in_hand()) else 1.0


def pull_losses(env, team, options, short, delay):
    """{option key: elixir (<= 0)} the win condition still loses between ``short`` and LONG_LOOK."""
    from crsim.bridge import Bridge
    start = env.bridge.snapshot_state()

    def run(o):
        fork, marks = Bridge.from_state(start), []
        root = S.score_state(fork.battle, team)
        S._advance(fork, None, delay)
        S._apply(env, fork, team, o.action if o is not None else 0)
        if o is not None and o.then:
            S._apply(env, fork, team, o.then)
        for ticks in (short, LONG_LOOK - short):
            S._advance(fork, None, ticks)
            end = S.score_state(fork.battle, team)
            end["elixir"] = root["elixir"]            # both sides of the comparison spend the same
            marks.append(H.Hog28Expert._value(root, end, team))
        return marks

    wait = run(None)
    out = {}
    for o in options:
        near, far = run(o)
        out[o.key] = min((far - wait[1]) - (near - wait[0]), 0.0)
    return out


def likely_answers(tracker):
    """[(card, chance it can be played now)] for what they could put in the Hog's way."""
    from crsim.rl.decision_plan import _info
    seen, out = tracker.seen(), []

    def paid(cost):                                # the tracker's elixir is right to about 1
        return min(max(tracker.elixir + 1.0 - cost, 0.0), 1.0)
    for k in seen:
        info = _info(k)
        if not (info.spell or info.troop_spell or info.wincon):
            out.append((k, readiness(tracker, k) * paid(H._cost(k))))
    # Cards not shown yet: the hand holds 4, and some of those are answers nobody has seen.
    hidden = min(max(4 - sum(readiness(tracker, k) >= 1.0 for k in seen), 0), 8 - min(len(seen), 8))
    for k, share in UNSEEN.items():
        if k not in seen:
            out.append((k, (1.0 - (1.0 - share) ** hidden) * paid(H._cost(k))))
    return [(k, p) for k, p in out if p >= 0.1]


def send_values(env, team, options, short, delay, tracker):
    """{option key: elixir} a win condition is still expected to gain between ``short`` and LONG_LOOK."""
    from crsim.bridge import Bridge
    start, answers = env.bridge.snapshot_state(), likely_answers(tracker)

    def run(o, answer=None):
        fork = Bridge.from_state(start)
        b = fork.battle
        root = S.score_state(b, team)
        S._advance(fork, None, delay)
        old = {u.id for u in b.units}
        if o is not None:
            S._apply(env, fork, team, o.action)
        marks, extra = [], 0.0
        for a, z in ((0, ANSWER_TICKS), (ANSWER_TICKS, short), (short, LONG_LOOK)):
            if a == ANSWER_TICKS and answer is not None:
                mine = [u for u in b.units if u.side == team and u.id not in old]
                if H._is_building_card(answer):
                    x, y = B.W / 2 - 500, B.H - 10500.0
                elif mine:
                    x, y = mine[0].entity.x, mine[0].entity.y
                    x, y = (x, y) if team == 0 else (B.W - x, B.H - y)
                    y = max(y + 1000.0, B.H - B.BRIDGE_Y)
                else:
                    x, y = o.x, B.H - B.BRIDGE_Y
                if _spawn(b, 1 - team, answer, *((x, y) if team == 0 else (B.W - x, B.H - y))):
                    extra = H._cost(answer)         # they paid for what now stands there
            S._advance(fork, None, z - a)
            end = S.score_state(b, team)
            end["elixir"] = root["elixir"]
            marks.append(H.Hog28Expert._value(root, end, team) + extra)
        return marks[1], marks[2]

    wait, out = run(None), {}
    for o in options:
        near, free = run(o)
        ends = sorted((run(o, k)[1], p) for k, p in answers)
        left, far = 1.0, 0.0
        for v, p in ends:                          # they use the best answer they have
            if v >= free:
                break
            far, left = far + left * p * v, left * (1.0 - p)
        far += left * free
        out[o.key] = (far - wait[1]) - (near - wait[0])
    return out


# -- the correction ---------------------------------------------------------------------------

def prepare(options, view, expert, cfg, env, team, delay):
    """{option key: elixir} of ``pull`` and ``send``, simulated once from the board of the decision."""
    from crsim.rl.decision_plan import _info
    runners = [o for o in options if o.action and not o.then and _info(o.card).wincon]
    if expert.tracker is None or not runners:
        return {}
    short, out = min(cfg.horizon, LONG_LOOK - 1), {}
    if cfg.pull and any(r["building"] and r["row"] not in ("KingTower", "PrincessTower") for r in view.enemy):
        for k, v in pull_losses(env, team, runners, short, delay).items():
            out[k] = cfg.pull * v
    if cfg.send:
        for k, v in send_values(env, team, runners, short, delay, expert.tracker).items():
            out[k] = out.get(k, 0.0) + cfg.send * v
    return out


def adjust(options, view, expert, cfg, prepared=None):
    """Correct every option's simulated ``score`` (and the ``balance`` shown) in elixir.
    ``pull`` and ``send`` need what ``prepare`` returned for this decision."""
    if (cfg.pull or cfg.send) and prepared is None:
        raise ValueError("pull and send need decision_hold.prepare first")
    from crsim.rl.decision_plan import _info
    tracker, scale = expert.tracker, S.SearchConfig().value_scale
    if tracker is None:
        return
    hand = [H.card_key(s.info.row) for s in view.slots]
    flying = in_flight(view, tracker)
    late = 1.0
    if cfg.bell:                                    # at the end nothing is worth keeping
        from crsim.rl import decision_bell
        late = 1.0 - decision_bell.weight(view.tick)
    edge = 0.0 if view.elixir >= cfg.edge_full else cfg.edge * (cfg.edge_double if view.double else 1.0)
    for o in options:
        s = o.outcome["score"]
        if abs(s) >= 1.0:                           # the game ends in the simulation
            continue
        delta = -cfg.guard * 12.0 * o.outcome["our_tower_damage"] / 3052.0 if cfg.guard else 0.0
        info = _info(o.card) if o.action else None
        if info is not None:
            delta -= 0.0 if info.wincon else edge
            if cfg.last:
                delta -= cfg.last * (cfg.edge_double if view.double else 1.0) * last_cost(o.cost, view.elixir, tracker.elixir)
            if cfg.bank and not info.wincon:
                delta -= cfg.bank * (cfg.edge_double if view.double else 1.0) * bank_cost(o.cost, view.elixir)
            held = 0.0
            if cfg.hold and (info.spell or info.building):
                held = cfg.hold * holding_cost(o, view, tracker, hand, flying)
            if cfg.reserve:
                held = max(held, cfg.reserve * reserve_cost(o, view, tracker, hand, flying))
            delta += (prepared or {}).get(o.key, 0.0) - held
        if cfg.hog and info is not None and info.wincon:
            delta += cfg.hog * hog_outlook(view, tracker, o.x)
        if delta and late:
            o.outcome["score"] = math.tanh(math.atanh(s) + late * delta / scale)
            o.outcome["balance"] = round(o.outcome["score"], 2)
    if cfg.ties:
        for o in options:
            o.outcome["score"] = round(o.outcome["score"], 9)


# -- more options ------------------------------------------------------------------------------

def extra_options(options, view, expert, cfg):
    """``options`` plus those of ``incoming`` and ``spots``; waiting stays first."""
    from crsim.rl import decision as D
    have = {o.key: o for o in options}
    out = list(options)

    def add(slot, x, y, prior, then=None):
        a = int(view.place(slot, x, y))
        if a and (a, then) not in have:
            info = slot.info
            tx, ty = view.ctx.tile_x[(a - 1) % view.ctx.n_tiles], view.ctx.tile_y[(a - 1) % view.ctx.n_tiles]
            o = D.Option(a, H.card_key(info.row), slot.cost, float(tx), float(ty),
                         D._intent(info, x, y, view), prior)
            o.then = then
            have[o.key] = o
            out.append(o)
            return o
        return None

    troops = sorted((s for s in view.playable if not (s.info.spell or s.info.building or s.info.wincon)),
                    key=lambda s: s.cost)
    if cfg.send:
        for s in view.playable:
            if s.info.wincon:
                for x in (1500.0, B.W - 1500.0):
                    near = [o.prior for o in options if o.card == H.card_key(s.info.row) and abs(o.x - x) < 4000]
                    add(s, x, B.BRIDGE_Y, 0.9 * max(near + [0.02]))
    if cfg.spots:
        weak = view.weak_lane()
        for s in troops:
            key = H.card_key(s.info.row)
            back = [o for o in options if o.card == key and o.y < 4000 and o.intent == "cycle"]
            prior = max([o.prior for o in back] + [0.02])
            if not s.info.ranged:
                for o in back:
                    o.prior *= 0.1
            lanes = B.LANE_X[1 - weak], B.LANE_X[weak]
            spots = [(B.W / 2, 10500.0)] + [(x, 9500.0) for x in lanes]
            if not s.info.ranged:
                spots += [(x, B.BRIDGE_Y) for x in lanes]
            for i, (x, y) in enumerate(spots):
                add(s, x, y, prior * (0.95 - 0.05 * i))
    if cfg.incoming:
        for _, x, y, _ in in_flight(view, expert.tracker):
            for s in view.playable:
                if H.card_key(s.info.row) == "Log":
                    for short in (1500.0, 3500.0, 5500.0):
                        add(s, x, max(y - short, 500.0), 0.2)
            cheap = [s for s in troops if s.cost <= 3]
            for i, s in enumerate(cheap):
                add(s, x, y, 0.1)
                for t in cheap[i + 1:]:
                    if s.cost + t.cost <= min(view.elixir, 4.0):
                        b = int(view.place(t, x, y))
                        o = add(s, x, y, 0.1, then=b) if b else None
                        if o is not None:
                            o.partner, o.cost = H.card_key(t.info.row), s.cost + t.cost
    return out


# -- building the table --------------------------------------------------------------------------

def _spawn(battle, side, card, x, y):
    """Play ``card`` without needing it in hand or paying for it."""
    battle._mirror_replay, battle._mirror_replay_level = True, 11
    try:
        return bool(battle.play_card(side, card, int(x), int(y)))
    finally:
        battle._mirror_replay, battle._mirror_replay_level = False, None


def _places(card, battle, threat_xy):
    """Where to try ``card`` (side 0, at the bottom) against what is on the board."""
    foes = [(u.entity.x, u.entity.y) for u in battle.units
            if u.side == 1 and not u.dead and u.kind not in ("princess", "king", "building")]
    x, y = min(foes, key=lambda p: p[1]) if foes else threat_xy
    if card == "Log":
        return [(x, min(max(y - d, 500), H.LOG_OWN_MAX_Y)) for d in (1500, 3500, 5500)
                if y - min(max(y - d, 500), H.LOG_OWN_MAX_Y) <= H.LOG_RANGE]
    if S._is_spell(card):
        return [(x, y)]
    if H._is_building_card(card):
        return [(B.W / 2 - 500, 10500)]
    if y < 9000:
        return [(x + 1500, y), (x, y + 1500), (x + 1500, y - 1500)]
    return [(x, min(y - d, 14500)) for d in (500, 2500)] + [(B.LANE_X[0] + 2000, 5500)]


def harm(threat, span=240):
    """Hit points a full tower loses to ``threat`` when nobody answers."""
    from crsim.env import CrsimEnv
    from crsim.rl.decision_plan import _info
    env = CrsimEnv(decks=(H.HOG_DECK, H.HOG_DECK), opponent=None, agent_team=0)
    env.reset(seed=1)
    b = env.bridge.fork().battle
    for _ in range(20):
        b.step()
    _spawn(b, 1, threat, B.LANE_X[0], 6500 if _info(threat).troop_spell else B.H - B.BRIDGE_Y)
    full = sum(u.hp.hit_points for u in b.units if u.side == 0)
    for _ in range(span):
        b.step()
    return int(full - sum(u.hp.hit_points for u in b.units if u.side == 0 and not u.dead))


def measure(threat, ours=None, span=240):
    """({our card: elixir gained by answering ``threat`` with it}, [its unit rows])."""
    from crsim.bridge import Bridge
    from crsim.env import CrsimEnv
    from crsim.rl.decision_plan import _info
    ours = [c for c in (ours or H.HOG_DECK) if not _info(c).wincon] + [PAIR]
    env = CrsimEnv(decks=(H.HOG_DECK, H.HOG_DECK), opponent=None, agent_team=0)
    env.reset(seed=1)
    fork = env.bridge.fork()
    b = fork.battle
    for _ in range(20):
        b.step()
    troop_spell = _info(threat).troop_spell
    spot = (B.LANE_X[0], 6500) if troop_spell else (B.LANE_X[0], B.H - B.BRIDGE_Y)
    root = S.score_state(b, 0)
    before = {u.id for u in b.units}
    if not _spawn(b, 1, threat, *spot):
        return {}, []
    start = b.tick

    def value(battle):
        return H.Hog28Expert._value(root, S.score_state(battle, 0), 0)

    states, rows = {}, set()
    while b.tick - start < span:
        t = b.tick - start
        if t and t <= 90 and t % 15 == 0:
            states[t] = fork.snapshot_state()
        b.step()
        rows |= {u.card for u in b.units if u.id not in before and u.kind != "building"}
    nothing = value(b)
    best = {}
    for c in ours:
        parts = c.split("+")
        cost = sum(H._cost(p) for p in parts)
        for t, state in states.items():
            for x, y in _places(parts[0], Bridge.from_state(state).battle, spot):
                f = Bridge.from_state(state).battle
                if not all([_spawn(f, 0, p, x, y) for p in parts]):
                    continue
                for _ in range(span - t):
                    f.step()
                best[c] = max(best.get(c, 0.0), value(f) - cost - nothing)
    return {c: round(v, 2) for c, v in best.items() if v > 0}, sorted(rows)


def build(procs=3):
    import multiprocessing as mp
    from crsim.rl.decision_plan import _info
    from crsim.rl.experts.counters import COUNTER_DECKS
    cards = set(S._meta_pool()) | {H.card_key(c) for d in COUNTER_DECKS.values() for c in d[0]}
    cards = sorted(k for k in cards if _info(k).troop_spell
                   or not (_info(k).spell or _info(k).building or H._is_building_card(k)))
    out = {"values": {}, "units": {}, "harm": {k: harm(k) for k in cards}}
    with mp.get_context("spawn").Pool(procs, maxtasksperchild=10) as pool:
        for k, (values, rows) in zip(cards, pool.imap(measure, cards)):
            out["values"][k], out["units"][k] = values, rows
            print(k, values, rows, flush=True)
    with open(PATH, "w", encoding="utf8", newline="\n") as f:
        json.dump(out, f, indent=1, sort_keys=True)
        f.write("\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true", required=True)
    ap.add_argument("--procs", type=int, default=3)
    build(ap.parse_args().procs)
