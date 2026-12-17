"""Why does the Hog player lose towers to ``hard_any``? Diagnosis: it reads the true board and replies.

``record`` plays games again and keeps both sides' actions. ``analyse`` repeats each without thinking
and takes the worst stretches of damage to our towers. At boards around the moment the attack crosses
the river it plays alternatives against what the opponent really did next, and asks how much damage
the best of these would have left:

offered   what the player chose from          grid   any card it could pay for, many places, pairs
rich      the same hand with 10 elixir        any    any of our 8 cards with the elixir it had

``python tools/any_losses.py record --like runs/decision/decks_final_hard.jsonl --out A.jsonl [--won]``
``python tools/any_losses.py analyse A.jsonl --out B.jsonl``
``python tools/any_losses.py show B.jsonl [--games A.jsonl]``
"""

import argparse, collections, copy, json, math, multiprocessing as mp, os, sys, time, traceback

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")]
import hard_decks as Q  # noqa: E402
import siege_diag as SD  # noqa: E402
from crsim import env as _env  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.bridge import Bridge  # noqa: E402
from crsim.card_data_all import CARDS  # noqa: E402
from crsim.rl import bots as B, decision as D, opponent as O, search as S  # noqa: E402
from crsim.rl.experts import hard as HB  # noqa: E402
from crsim.rl.experts.hog28 import card_key  # noqa: E402

E, L = Q.E, Q.L
STOP = 0.5                                      # a play "stops" an attack if it leaves this share
TOWERS = ("princess", "king")


class OppTape(SD.Tape):
    """The opponent's actions and the champion abilities it used, by step."""

    def __init__(self, inner):
        super().__init__(inner)
        self.uses, champion = [], getattr(inner, "_champion", None)
        if champion:
            plain = Battle.activate_ability

            def spy(battle, uid, *a, **k):
                ok = plain(battle, uid, *a, **k)
                if ok:
                    self.uses.append([len(self.actions), uid])
                return ok

            def logged(ctx):
                Battle.activate_ability = spy
                try:
                    champion(ctx)
                finally:
                    Battle.activate_ability = plain
            inner._champion = logged


class OppReplay(SD.Replay):
    def __init__(self, actions, uses):
        super().__init__(actions)
        self.uses = collections.defaultdict(list)
        for step, uid in uses:
            self.uses[step].append(uid)

    def act(self, obs, mask, ctx):
        for uid in self.uses.get(self.n, ()):
            ctx._env.bridge.battle.activate_ability(uid)
        return super().act(obs, mask, ctx)


def setup(n, team):
    deck, theirs = E.every_deck()[n]
    evos = E.decks_.slot_flags(L.HOG_2_8, E.HOG_EVOS["28"]), E.decks_.slot_flags(deck, theirs)
    S._DECKS = None
    S.forget_deck(deck)
    return deck, ((L.HOG_2_8, deck) if team == 0 else (deck, L.HOG_2_8)), (evos if team == 0 else evos[::-1])


def play(job):
    spec, n, seed, team, old = job
    deck, decks, evos = setup(n, team)
    me, opp = SD.Tape(D.make_player(spec)), OppTape(HB.make("hard_any", deck=deck))
    w, _, env = L.play_game(me, opp, seed, team, decks, max_ticks=7200, slot_flags=evos)
    b = env.bridge.battle
    return {"spec": spec, "n": n, "deck": deck, "type": Q.archetype(deck), "seed": seed, "team": team, "old": old,
            "score": 0.5 if w is None else float(w == team), "crowns": [b.crowns(team), b.crowns(1 - team)],
            "ticks": b.tick, "ours": me.actions, "theirs": opp.actions, "asks": me.asks, "uses": opp.uses}


def replay(g, last=False):
    """Yields (step, player, obs, ctx) before each of our steps of a recorded game, and ``last`` the end."""
    _, decks, evos = setup(g["n"], g["team"])
    env = _env.CrsimEnv(decks=decks, opponent=OppReplay(g["theirs"], g["uses"]), agent_team=g["team"],
                        max_ticks=7200, slot_flags=evos, levels=(11, 11), king_levels=(11, 11))
    obs, _ = env.reset(seed=g["seed"])
    me = D.make_player(g["spec"])
    me.reset(g["seed"] * 7 + 1)
    ctx = env._contexts[g["team"]]
    for step, a in enumerate(g["ours"]):
        me.expert._track(ctx)
        yield step, me, obs, ctx
        obs = env.step(a)[0]
    if last:
        yield len(g["ours"]), me, obs, ctx
    assert env.bridge.battle.tick == g["ticks"], "the replay went another way"


def ours_hp(battle, team):
    return {u.id: u.hp.hit_points for u in battle.units
            if u.side == team and u.kind in TOWERS and u.hp is not None and not u.dead}


def stretches(g):
    """The stretches of damage to our towers: who did it, when it crossed, what we held, and our plays."""
    team, out, hp, cross, born, state = g["team"], [], None, {}, {}, {}
    n = 0
    plays = []
    old_near = []
    for step, me, obs, ctx in replay(g, last=True):
        b = ctx._env.bridge.battle
        flip = (lambda x, y: (x, y)) if team == 0 else (lambda x, y: (18000 - x, 32000 - y))
        for p in b.plays[n:]:
            x, y = flip(p[3], p[4])
            plays.append([p[0] // 50, p[1] == team, card_key(p[2]), x, y])
        n = len(b.plays)
        state[step] = [b.tick, round(b.sides[team].elixir / 1e4, 1), round(b.sides[1 - team].elixir / 1e4, 1),
                       [card_key(c) for c in ctx._env.bridge.get_hand(team) if c]]
        near = []
        now = ours_hp(b, team)
        towers = {u.id: u for u in b.units if u.id in now}
        for u in b.units:
            if u.side == team or u.dead or u.kind in TOWERS or u.hp is None:
                continue
            x, y = flip(u.entity.x, u.entity.y)
            born.setdefault(u.id, step)
            if y < 16500 and u.id not in cross:
                cross[u.id] = step
            near.append(u)
        for i, before in (hp or {}).items():
            lost = before - now.get(i, 0)
            if lost <= 0:
                continue
            t = towers.get(i)
            tx, ty = last[i] if t is None else (t.entity.x, t.entity.y)
            who = []
            for u in near:
                reach = max(((CARDS.get(u.row) or {}).get("range") or 0), 800) + 2300
                d = math.hypot(u.entity.x - tx, u.entity.y - ty)
                if d < reach:
                    who.append((O.card(card_key(u.card)).wincon is False, d / reach, u))
            spell = [p for p in plays if not p[1] and b.tick - p[0] < 190 and O.card(p[2]).damage_spell
                     and math.hypot(*(a - c for a, c in zip(flip(tx, ty), p[3:5]))) < 4500]
            if who:
                names = [(u.card, u.id) for _, _, u in who]
            else:
                names = [("spell " + spell[-1][2], None)] if spell else [(c, None) for c, d in old_near if math.hypot(d[0] - tx, d[1] - ty) < 5500][:3] or [("gone", None)]
            s = next((s for s in out if s["tower"] == i and step - s["last"] <= 12), None)
            if s is None:
                s = {"tower": i, "first": step, "last": step, "damage": 0, "by": collections.Counter(),
                     "cross": step, "born": step, "fell": False}
                out.append(s)
            s["last"], s["damage"] = step, s["damage"] + lost
            s["fell"] |= t is None
            for name, uid in names:
                s["by"][name] += lost / len(names)
                if uid is not None and s["last"] - s["first"] < 20:
                    s["cross"], s["born"] = min(s["cross"], cross.get(uid, step)), min(s["born"], born[uid])
        old_near = [(u.card, (u.entity.x, u.entity.y)) for u in near]
        hp, last = now, {u.id: (u.entity.x, u.entity.y) for u in towers.values()}
    return out, plays, state


def spots(card, b, team, flip):
    """Many places for a card, our view, around the enemy units nearest to our side."""
    i = O.card(card)
    foes = sorted((flip(u.entity.x, u.entity.y) for u in b.units if u.side != team and not u.dead and u.kind not in TOWERS
                   and u.hp is not None), key=lambda p: p[1])
    front = [p for p in foes if p[1] < 21000][:8]
    pts = []
    if i.spell:
        for x, y in front[::2][:4]:
            pts += [(x, max(y - 1500, 1000)), (x, max(y - 4000, 1000))] if card == "Log" else [(x, y), (x, max(y - 1500, 1000))]
        return [(x, min(y, 14500) if card == "Log" else y) for x, y in pts]
    if i.building:
        return [(x, y) for x in (7500, 9500, 10500) for y in (9500, 11500)] + [(5500, 12500), (12500, 12500)]
    if front:
        x, y = front[0]
        pts = [(x, min(y - 1000, 15000)), (x, min(y - 3000, 15000)), (x + (2000 if x < 9000 else -2000), min(y - 2000, 15000))]
        if len(front) > 1:
            x, y = front[-1]
            pts.append((x, min(y, 15000)))
    return pts + [(8500, 9500), (3500, 9500), (14500, 9500), (3500, 14500), (14500, 14500), (9000, 5500)]


def analyse_game(g):
    try:
        return _analyse(g)
    except Exception:
        return [{"n": g["n"], "error": traceback.format_exc()[-1200:]}]


def _analyse(g, most=3):
    team, (hits, plays, state) = g["team"], stretches(g)
    flip = (lambda x, y: (x, y)) if team == 0 else (lambda x, y: (18000 - x, 32000 - y))
    asks = {a[0]: a for a in g["asks"]}
    uses = collections.defaultdict(list)
    for step, uid in g["uses"]:
        uses[step].append(uid)
    hits = [s for s in hits if s["damage"] >= 300 and state[s["first"]][0] < 6000]
    hits.sort(key=lambda s: (-s["fell"], -s["damage"]))
    hits, want = hits[:most], collections.defaultdict(list)
    for s in hits:
        c = s["cross"]
        near = sorted(k for k in asks if c - 12 <= k <= min(c + 16, s["first"]))
        s["boards"] = sorted({near[0], min(near, key=lambda k: abs(k - c)), near[-1]}) if near else [c]
        for k in s["boards"]:
            want[k].append(s)
        s["tried"] = []
    for step, me, obs, ctx in replay(g):
        for s in want.get(step, ()):
            s["tried"].append(_board(g, s, step, me, obs, ctx, asks, uses, flip))
    rows = []
    for s in hits:
        c = s["cross"]
        t = state[c]
        rows.append({k: g[k] for k in ("n", "seed", "team", "type", "score", "crowns")} | {
            "fell": s["fell"], "damage": s["damage"], "by": dict(s["by"].most_common(4)),
            "born": state[s["born"]][0], "cross": t[0], "first": state[s["first"]][0], "last": state[s["last"]][0],
            "elixir": t[1], "their_elixir": t[2], "hand": t[3], "tried": s["tried"],
            "spent": [p for p in plays if p[1] and 0 <= t[0] - p[0] <= 120],
            "after": [p for p in plays if p[1] and 0 < p[0] - t[0] <= 120],
            "threat": [p for p in plays if not p[1] and -60 <= t[0] - p[0] <= 300]})
    return rows


def _board(g, s, step, me, obs, ctx, asks, uses, flip):
    env, team = ctx._env, g["team"]
    b = env.bridge.battle
    end = min(s["last"] + 3, step + 90)                 # steps; at most 22 s
    base = S.score_state(b, team)
    scfg = S.SearchConfig()
    hp0 = sum(ours_hp(b, team).values())
    start = env.bridge.snapshot_state()

    def run(todo, elixir=None, hand=None, marks=()):
        """Damage to our towers until ``end`` if we play ``todo`` ([step, play]) and nothing else.
        A play: an action, or (card, x, y) in our view. None: refused. With ``marks``: scores too."""
        f, got, n = Bridge.from_state(start), [], 0
        fb = f.battle
        if elixir is not None:
            fb.sides[team].elixir = int(elixir * 1e4)
        if hand is not None:
            fb.sides[team].hand.slots[:] = hand
        todo = dict(todo)
        for k in range(step, end):
            if fb.game_over or k >= len(g["theirs"]):
                break
            for uid in uses.get(k, ()):
                try:
                    fb.activate_ability(uid)
                except ValueError:
                    pass
            p = todo.get(k)
            if isinstance(p, tuple):
                x, y = flip(p[1], p[2])
                name = next((c for c in f.get_hand(team) if c and card_key(c) == p[0]), None)
                try:
                    ok = name is not None and fb.play_card(team, name, int(x), int(y))
                except Exception:
                    ok = False
                if not ok:
                    return None
            elif p:
                S._apply(env, f, team, p)
            S._apply(env, f, 1 - team, g["theirs"][k])
            for _ in range(env.frame_skip):
                fb.step()
                n += 1
                if fb.game_over:
                    break
                if n in marks:
                    got.append(S.leaf_value(fb, team, base, scfg))
        d = hp0 - sum(ours_hp(fb, team).values())
        return (d, got) if marks else d
    real = run([(k, a) for k, a in enumerate(g["ours"]) if step <= k < end and a])
    out = {"tick": b.tick, "before": step - s["cross"], "elixir": round(b.sides[team].elixir / 1e4, 1), "real": real,
           "nothing": run([])}
    good = lambda v: v is not None  # noqa: E731
    if step in asks:
        _, action, then, rs = asks[step]
        seen = {}
        me.rng.bit_generator.state = rs
        plain = me._ask
        me._ask = lambda st, ins, options: (seen.update(options), plain(st, ins, options))[1]
        me.decide(obs, ctx)
        me._ask = plain
        opts = list(seen.values())
        marks = (65, 115, 165)
        res = [run([(step + 1, o.action), (step + 2, o.then or 0)], marks=marks) for o in opts]
        out["options"] = [[o.card or "wait", o.partner, round(o.x), round(o.y), round(o.outcome["score"], 3), r[0],
                           [round(v, 3) for v in r[1]]] for o, r in zip(opts, res)]
        out["pick"] = next((i for i, o in enumerate(opts) if (o.action, o.then or 0) == (action, then)), None)
        # What the same player would choose with a longer look against the same guess.
        seed = int(step)
        out["look"] = {}
        for look in (60, 110, 160) if opts else ():     # no question is asked if waiting is all there is
            more = [copy.copy(o) for o in opts]
            D.add_lookahead(env, team, me.expert, more, look, seed, 1, env.frame_skip)
            D.correct(more, B.View(obs, obs["action_mask"], ctx), me.expert, me.cfg)
            out["look"][look] = max(range(len(more)), key=lambda i: (more[i].outcome["score"], more[i].prior))
    hand = [card_key(c) for c in env.bridge.get_hand(team) if c]
    have = out["elixir"]

    def best(cards, **how):
        """The best single play or pair: [damage left, plays]."""
        one = []
        for c in cards:
            v = [(d, (c, x, y)) for x, y in dict.fromkeys(spots(c, b, team, flip))
                 if good(d := run([(step + 1, (c, min(max(x, 500), 17500), y))], **how))]
            one += sorted(v)[:2]
        one.sort()
        if not one:
            return None
        top = [one[0][0], [one[0][1]]]
        if top[0] > STOP * real:
            for d1, p in one[:3]:
                for d2, q in one:
                    if q[0] != p[0]:
                        for a in (step + 2, step + 8):
                            d = run([(step + 1, p), (a, q)], **how)
                            if good(d) and d < top[0]:
                                top = [d, [p, q]]
        return top
    side = b.sides[team]
    out["grid"] = best([c for c in hand if O.card(c).cost <= have + 1])
    if out["grid"] is None or out["grid"][0] > STOP * real:
        out["rich"] = best(hand, elixir=10)
        deck = [card_key(c.name) for c in side.deck]
        rest = [i for i in range(8) if i not in side.hand.slots]
        wide = []
        for i in rest:                                   # one missing card at a time, in the first slot
            if O.card(deck[i]).cost <= have + 1:
                keep = list(side.hand.slots)
                v = best([deck[i]], hand=[i] + keep[1:])
                if v:
                    wide.append(v)
        out["any"] = min(wide, default=None, key=lambda v: v[0])
    return out


def worths(g):
    """What each of our plays was worth: the board 8 s on with it and without it, the opponent doing
    what it did, nothing more from us. In elixir, its cost taken off; towers as in the search's score."""
    team, rows, n = g["team"], [], 0
    uses = collections.defaultdict(list)
    for step, uid in g["uses"]:
        uses[step].append(uid)
    end = None
    for step, me, obs, ctx in replay(g):
        env = ctx._env
        b = env.bridge.battle
        if b.tick < 6000:
            end = {"lowest": [min([h / u for h, u in _full(b, t)], default=0) for t in (team, 1 - team)], "tick": b.tick,
                   "crowns": [b.crowns(team), b.crowns(1 - team)]}
        a = g["ours"][step]
        if not a or b.tick >= 6000:
            continue
        slot, _, gx, gy = env.decode_action(a, team)
        card = card_key(env.bridge.get_hand(team)[slot])
        start, base, res = env.bridge.snapshot_state(), S.score_state(b, team), []
        towers = [sum(ours_hp(b, t).values()) for t in (team, 1 - team)]
        near = any(u.side != team and not u.dead and u.kind not in TOWERS
                   and (u.entity.y if team == 0 else 32000 - u.entity.y) < 18000 for u in b.units)
        for do in (a, 0):
            f = Bridge.from_state(start)
            fb = f.battle
            for k in range(step, min(step + 32, len(g["theirs"]))):
                if fb.game_over:
                    break
                for uid in uses.get(k, ()):
                    try:
                        fb.activate_ability(uid)
                    except ValueError:
                        pass
                if k == step:
                    S._apply(env, f, team, do)
                S._apply(env, f, 1 - team, g["theirs"][k])
                for _ in range(env.frame_skip):
                    fb.step()
                    if fb.game_over:
                        break
            v = S.H.Hog28Expert._value(base, S.H.Hog28Expert._score_state(None, fb, team), team)
            res.append([v, *(towers[i] - sum(ours_hp(fb, t).values()) for i, t in enumerate((team, 1 - team)))])
        rows.append({"card": card, "tick": b.tick, "elixir": round(b.sides[team].elixir / 1e4, 1), "near": near,
                     "y": gy if team == 0 else 32000 - gy, "worth": round(res[0][0] - res[1][0], 2),
                     "saved": res[1][1] - res[0][1], "dealt": res[0][2] - res[1][2]})
    return {k: g[k] for k in ("n", "type", "score", "ticks", "crowns")} | {"plays": rows, "end": end}


def _full(b, side):
    return [(u.hp.hit_points, u.hp.maximum) for u in b.units
            if u.side == side and u.kind in TOWERS and u.hp is not None]


def worth(a):
    games = [json.loads(x) for x in open(a.path, encoding="utf8")][:a.most]
    with mp.Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for r in pool.imap_unordered(worths, games, 1):
            f.write(json.dumps(r) + "\n")
            f.flush()


def _score(fb, base, team):
    H = S.H.Hog28Expert
    return 99.0 * (1 if fb.winner == team else -1) if fb.game_over and fb.winner is not None else H._value(
        base, H._score_state(None, fb, team), team)


def savings(job):
    """For attacks we could not pay an answer to: each play of the 8 s before, left out, and the best
    answer at the crossing with the elixir saved, against the best answer after what we did."""
    g, crosses = job
    team = g["team"]
    flip = (lambda x, y: (x, y)) if team == 0 else (lambda x, y: (18000 - x, 32000 - y))
    uses = collections.defaultdict(list)
    for step, uid in g["uses"]:
        uses[step].append(uid)
    starts, rows, want = {}, [], collections.defaultdict(list)
    for c, last, by in crosses:
        for k in range(max(c - 32, 0), c + 1):
            if g["ours"][k]:
                want[k].append((c, last, by))
    for step, me, obs, ctx in replay(g):
        env = ctx._env
        b = env.bridge.battle

        def run(f, first, stop, plays):
            for k in range(first, min(stop, len(g["theirs"]))):
                if f.battle.game_over:
                    return
                for uid in uses.get(k, ()):
                    try:
                        f.battle.activate_ability(uid)
                    except ValueError:
                        pass
                for p in plays.get(k, ()):
                    if isinstance(p, tuple):
                        x, y = flip(p[1], p[2])
                        name = next((c for c in f.get_hand(team) if c and card_key(c) == p[0]), None)
                        try:
                            f.battle.play_card(team, name, int(x), int(y))
                        except Exception:
                            pass
                    else:
                        S._apply(env, f, team, p)
                S._apply(env, f, 1 - team, g["theirs"][k])
                for _ in range(env.frame_skip):
                    f.battle.step()
                    if f.battle.game_over:
                        return
        for c, last, by in want.get(step, ()):
            t = me.expert.tracker
            slot, _, gx, gy = env.decode_action(g["ours"][step], team)
            card, base = card_key(env.bridge.get_hand(team)[slot]), S.score_state(b, team)
            hp0, end = sum(ours_hp(b, team).values()), min(last + 3, c + 90)
            foes = [(card_key(u.card), round(flip(u.entity.x, u.entity.y)[1])) for u in b.units
                    if u.side != team and not u.dead and u.kind not in TOWERS and u.hp is not None]
            got = []
            for keep in (True, False):
                f = Bridge.from_state(env.bridge.snapshot_state())
                plays = {k: [a] for k, a in enumerate(g["ours"][:c + 1]) if k >= step and a and (keep or k != step)}
                run(f, step, c + 1, plays)
                state, fb, one = f.snapshot_state(), f.battle, []
                hand, have = [card_key(x) for x in f.get_hand(team) if x], fb.sides[team].elixir / 1e4

                def outcome(todo):
                    h = Bridge.from_state(state)
                    run(h, c + 1, end, todo)
                    return _score(h.battle, base, team), hp0 - sum(ours_hp(h.battle, team).values())
                for k in hand:
                    if O.card(k).cost <= have + 2:
                        for x, y in dict.fromkeys(spots(k, fb, team, flip)):
                            p = (k, min(max(x, 500), 17500), y)
                            one += [(*outcome({c + 1 + w: [p]}), (p, w)) for w in (0, 6) if O.card(k).cost <= have + w / 11.2]
                one.sort(key=lambda r: -r[0])
                best = max([(*outcome({}), None)] + one[:1], key=lambda r: r[0])
                for i, (_, _, (p, w)) in enumerate(one[:3]):
                    for _, _, (q, v) in one[:12]:
                        if q[0] != p[0] and O.card(p[0]).cost + O.card(q[0]).cost <= have + 1.5:
                            for at in (w + 1, w + 7):
                                plan = collections.defaultdict(list)
                                plan[c + 1 + w].append(p)
                                plan[c + 1 + at].append(q)
                                best = max(best, (*outcome(plan), ((p, w), (q, at))), key=lambda r: r[0])
                got.append([round(best[0], 2), best[1], round(have, 1), hand])
            rows.append({"n": g["n"], "type": g["type"], "card": card, "y": round(gy if team == 0 else 32000 - gy),
                         "tick": b.tick, "before": c - step, "elixir": round(b.sides[team].elixir / 1e4, 1),
                         "theirs": round(b.sides[1 - team].elixir / 1e4, 1), "guess": round(t.elixir, 1), "seen": t.seen(),
                         "history": [p[1] for p in t.history[-6:]], "foes": foes, "by": by,
                         "played": got[0], "kept": got[1], "gain": round(got[1][0] - got[0][0], 2)})
    return rows


def saving(a):
    games = {g["n"]: g for g in (json.loads(x) for x in open(a.path, encoding="utf8"))}
    jobs = collections.defaultdict(list)
    for r in (json.loads(x) for x in open(a.like, encoding="utf8")):
        if "error" not in r and cause(r)[0] == "held, not enough elixir":
            jobs[r["n"]].append((r["cross"] // 5, r["last"] // 5, r["by"]))
    with mp.Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for rows in pool.imap_unordered(savings, [(games[n], v) for n, v in jobs.items()], 1):
            f.writelines(json.dumps(r) + "\n" for r in rows)
            f.flush()


def record(a):
    rows = [json.loads(x) for x in open(a.like, encoding="utf8")]
    rows = [r for r in rows if "error" not in r and (r["score"] == 1) == a.won]
    rows.sort(key=lambda r: ({"Balloon": 0, "Hogs and Rams": 1}.get(r["type"], 2), r["n"]))
    jobs = [(a.player, r["n"], r["seed"], r["team"], r["score"]) for r in rows[:a.most]]
    t0 = time.time()
    with mp.Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for n, g in enumerate(pool.imap_unordered(play, jobs, 1)):
            f.write(json.dumps(g) + "\n")
            f.flush()
            print(n + 1, len(jobs), g["n"], g["score"], g["old"], g["crowns"], "%.0f s" % (time.time() - t0), flush=True)


def analyse(a):
    games = [json.loads(x) for x in open(a.path, encoding="utf8")][:a.most]
    t0 = time.time()
    with mp.Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for n, rows in enumerate(pool.imap_unordered(analyse_game, games, 1)):
            f.writelines(json.dumps(r) + "\n" for r in rows)
            f.flush()
            print(n + 1, len(games), len(rows), [r["error"] for r in rows if "error" in r], "%.0f s" % (time.time() - t0), flush=True)


def cause(r):
    """(cause, the board that shows it): the first that holds at any of the boards tried."""
    stop = lambda v, t: v is not None and t["real"] > 0 and v <= STOP * t["real"]  # noqa: E731
    for name, left in (("offered, not chosen", lambda t: min((o[5] for o in t.get("options", ())), default=None)),
                       ("held and paid for, not offered", lambda t: (t["grid"] or [None])[0]),
                       ("held, not enough elixir", lambda t: (t.get("rich") or [None])[0]),
                       ("not in hand", lambda t: (t.get("any") or [None])[0])):
        for t in r["tried"]:
            if stop(left(t), t):
                return name, t
    return "nothing we own stops half of it", None


def show(a):
    rows = [json.loads(x) for x in open(a.path, encoding="utf8")]
    print("errors", sum("error" in r for r in rows))
    rows = [r for r in rows if "error" not in r]
    for name, part in (("towers that fell", [r for r in rows if r["fell"]]), ("all stretches of 300+", rows)):
        n, total = collections.Counter(), collections.Counter()
        for r in part:
            c = cause(r)[0]
            n[c] += 1
            total[c] += r["damage"]
        print("%s: %d, damage %d" % (name, len(part), sum(total.values())))
        for c, k in n.most_common():
            mine = [r for r in part if cause(r)[0] == c]
            print("  %3d  %3.0f%% of damage  elixir at the river %.1f (theirs %.1f)  %s" % (
                k, 100 * total[c] / sum(total.values()), sum(r["elixir"] for r in mine) / k,
                sum(r["their_elixir"] for r in mine) / k, c))
    for c in ("offered, not chosen", "held and paid for, not offered"):
        mine = [(r, t) for r in rows for name, t in [cause(r)] if name == c and t.get("options") and t["pick"] is not None]
        if mine:
            dmg = lambda t, i: t["options"][i][5]  # noqa: E731
            top = lambda t, k: max(range(len(t["options"])), key=lambda i: t["options"][i][6][min(k, len(t["options"][i][6]) - 1)] if t["options"][i][6] else 0)  # noqa: E731
            print("%s, %d boards: mean damage left by the player's pick %.0f, by a look of 60/110/160 ticks %s, by the same "
                  "looks if it knew their replies %s, by the best option %.0f" % (
                      c, len(mine), sum(dmg(t, t["pick"]) for _, t in mine) / len(mine),
                      ["%.0f" % (sum(dmg(t, t["look"][k]) for _, t in mine) / len(mine)) for k in ("60", "110", "160")],
                      ["%.0f" % (sum(dmg(t, top(t, k)) for _, t in mine) / len(mine)) for k in range(3)],
                      sum(min(o[5] for o in t["options"]) for _, t in mine) / len(mine)))
    by = collections.Counter()
    for r in rows:
        for k, v in r["by"].items():
            by[k] += v
    print("damage by", [(k, round(v)) for k, v in by.most_common(20)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("record", "analyse", "show", "worth", "saving"))
    ap.add_argument("path", nargs="?")
    ap.add_argument("--like")
    ap.add_argument("--won", action="store_true", help="the games it won, not those it did not")
    ap.add_argument("--player", default=Q.PLAY)
    ap.add_argument("--most", type=int, default=1000)
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--out")
    a = ap.parse_args()
    {"record": record, "analyse": analyse, "show": show, "worth": worth, "saving": saving}[a.what](a)


if __name__ == "__main__":
    main()
