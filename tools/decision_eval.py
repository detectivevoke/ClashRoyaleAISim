"""Paired table of decision players vs every counter bot: same seeds and sides for every
player, the seeds of tools/quick_gate_bots.py.

    python tools/decision_eval.py NAME=SPEC [NAME=SPEC ...] [--per 24] [--procs 12] [--out FILE]

SPEC is ``rules`` (the 2.8 Hog rules expert) or a crsim.rl.decision player, such as
``random``, ``lookahead:horizon=60,guesses=2`` or ``http:source=broad``. The http players
read DECISION_URL, DECISION_MODEL and DECISION_API_KEY. ``--log DIR`` keeps every question.

``--suite bait`` is the two Log Bait opponents: ``cb_bait`` (a Barrel whenever it has one) and
``log_bait`` (a Barrel when The Log is out of our hand), their deck unknown to the guesser.
``--suite hard`` is the strong ones: lookahead players with Log Bait and X-Bow Cycle (``hard_bait``,
``hard_xbow``; crsim.rl.experts.hard), their decks unknown to the guesser.
``--suite counter`` is the six counter bots. ``counter-blind`` is the same with each game's
deck (and any sharing 6+ cards) removed from what the opponent guesser knows. ``ladder-blind``
is the general bots on random ladder decks, also unknown to the guesser; ``pro-blind`` the same on the most played top-ladder decks and the
ones that beat 2.6 Hog (data/pro_decks.json). ``mirror`` is the
2.8 Hog mirror against the rules expert and the search bot (``--search-budget`` simulations a
move). ``self`` plays every listed player against the LAST one, the mirror again, each seed
from both sides (so ``--per 24`` is 48 games a player):

    python tools/decision_eval.py new=lookahead:horizon=100 old=lookahead --suite self

``--noise SPEC`` shows the listed players (``rules`` too, and both sides of ``self``) the board
with vision mistakes: ``measured``, ``measured,scale=0.5``, ``miss_play=0.2,late_ticks=10-30``.
``--fine`` lets the listed players act on any 50 ms tick; the other side keeps its 250 ms
rhythm. Meant for ``think`` players, whose times are in ticks.
``--delay-ms`` adds to the time between seeing and acting, rounded up to 250 ms steps. Other
opponents see and act perfectly. What the noise leaves out: crsim.rl.decision_noise.
"""
import argparse, json, math, multiprocessing as mp, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import numpy as np
from crsim import env as _env
from crsim.rl import az_loop as L
from crsim.rl import bots as B
from crsim.rl import decision as D
from crsim.rl import decision_noise as DN
from crsim.rl import decks as decks_
from crsim.rl import search as S
from crsim.rl.experts import counters as C
from crsim.rl.experts import hard as HB
from crsim.rl.experts.hog28 import card_key
from crsim.seeding import rng as seeded


HOGS = {"28": L.HOG_2_8, "26": tuple("IceGolemite" if c == "Knight" else c for c in L.HOG_2_8)}
HOG_EVOS = {"28": ("Knight", "Skeletons"), "26": ("Cannon", "Skeletons")}


class Meter(_env.Policy):
    """Passes a player through and measures its game from the live battle. Barrel damage is what
    our princess towers lose while a goblin of a Goblin Barrel is within 2.5 tiles of them."""

    def __init__(self, inner):
        self.inner = inner

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def reset(self, seed=None):
        self.inner.reset(seed)
        self.m = {"barrels": 0, "barrel_damage": 0, "log_ready": 0, "tower_damage": 0, "full_s": 0.0,
                  "plays": 0, "back": 0, "logs": 0, "hogs": 0, "hog_damage": 0}
        self.n, self.due, self.goblins, self.known, self.hp = 0, [], set(), set(), {}

    def act(self, obs, mask, ctx):
        b, team, m = ctx._env.bridge.battle, ctx.team, self.m
        dt = ctx._env.frame_skip
        for t_ms, side, card, x, y in (p[:5] for p in b.plays[self.n:]):
            if side != team:
                if card.startswith("GoblinBarrel"):
                    m["barrels"] += 1
                    self.due.append([t_ms // 50 + 59, x, y, False])
                continue
            m["plays"] += 1
            key = card_key(card)
            m["logs"] += key == "Log"
            m["hogs"] += key == "HogRider"
            m["back"] += (y if team == 0 else 32000 - y) < 4000 and key not in ("Log", "Fireball")
        self.n = len(b.plays)
        m["full_s"] += dt / 20.0 * (b.sides[team].elixir >= 100000)
        alive = {}
        for u in b.units:
            alive[u.id] = u
        for d in self.due:
            if not d[3] and b.tick >= d[0]:              # just landed: is The Log in our hand?
                d[3] = True
                hand = [c for c in ctx._env.bridge.get_hand(team) if c]
                m["log_ready"] += "Log" in [card_key(c) for c in hand]
            if d[0] - 1 <= b.tick <= d[0] + dt + 1:
                self.goblins |= {i for i, u in alive.items() if i not in self.known and u.side != team
                                 and u.card == "Goblin" and abs(u.entity.x - d[1]) + abs(u.entity.y - d[2]) < 3500}
        hogs = [u for u in alive.values() if u.side == team and u.card == "HogRider" and not u.dead]
        gobs = [alive[i] for i in self.goblins if i in alive]
        for u in alive.values():
            if u.kind not in ("princess", "king") or u.hp is None:
                continue
            lost = self.hp.get(u.id, u.hp.hit_points) - u.hp.hit_points
            self.hp[u.id] = u.hp.hit_points
            near = gobs if u.side == team else hogs
            hit = lost > 0 and any(abs(g.entity.x - u.entity.x) < 2500 and abs(g.entity.y - u.entity.y) < 2500
                                   for g in near)
            if u.side == team:
                m["tower_damage"] += max(lost, 0)
                m["barrel_damage"] += lost if hit else 0
            else:
                m["hog_damage"] += lost if hit else 0
        self.known |= set(alive)
        return self.inner.act(obs, mask, ctx)


def ladder_decks(name="ladder_decks"):
    path = os.path.join(os.path.dirname(S.__file__), "data", name + ".json")
    with open(path, encoding="utf8") as f:
        return [tuple(d["cards"]) for d in json.load(f)["decks"]]


def every_deck():
    """[(cards, evolutions)]: all top-ladder and ladder decks, each once. A list without evolutions
    gets them on its first cards that have one, as many as the slots allow."""
    out = {}
    for name in ("ladder_decks", "pro_decks"):
        with open(os.path.join(os.path.dirname(S.__file__), "data", name + ".json"), encoding="utf8") as f:
            for d in json.load(f)["decks"]:
                cards = tuple(d["cards"])
                if frozenset(cards) in out:
                    continue
                room = min(decks_.MAX_EVOLUTION_SLOTS,
                           decks_.MAX_SPECIAL_SLOTS - sum(c in decks_.CHAMPIONS for c in cards))
                evos = list(d.get("evolutions") or ()) or [c for c in cards if decks_.evolved_spell(c)]
                out[frozenset(cards)] = (cards, tuple(evos[:room]))
    return [out[k] for k in sorted(out, key=sorted)]


def make(spec, seed, log, noise, delay_ms):
    me = L._new_expert(seed) if spec == "rules" else D.make_player(spec, log)
    return Meter(DN.harden(me, noise, delay_ms))


def game(job):
    name, spec, bot, seed, team, logdir, suite, rival, noise, delay_ms, hog, fine, card = job
    ours = HOGS[hog]
    log = None
    if logdir and spec != "rules":
        side = "_t%d" % team if suite == "self" else ""
        log = open(os.path.join(logdir, "%s_%s_%d%s.jsonl" % (name, bot.replace(":", "-"), seed, side)),
                   "w", encoding="utf8")
    me = make(spec, seed, log, noise, delay_ms)
    if suite == "self":
        opp, deck = make(rival, seed, None, noise, delay_ms), ours
    elif suite == "mirror":
        opp, deck = B.make_bot(bot), ours
    elif suite in ("ladder-blind", "pro-blind"):
        pool = ladder_decks("pro_decks" if suite == "pro-blind" else "ladder_decks")
        if card:
            pool = sorted({d for n in ("pro_decks", "ladder_decks") for d in ladder_decks(n) if card in d})
        opp, deck = B.make_bot(bot), pool[int(seeded([seed, 5]).integers(len(pool)))]
    elif suite == "hard":
        opp = HB.make(bot)
        deck = opp.deck
    elif suite in ("all", "hard-evo"):
        opp = deck = None                    # below
    elif bot == "log_bait":
        opp, deck = C.make_log_bait(), C.LogBaitBot.deck
    else:
        opp = dict(L.counter_bots())[bot]()
        deck = tuple(getattr(opp, "deck", ()) or L._meta_counter_deck(seeded(seed)))
    evos = None
    if suite == "all":                       # ``card``: which of ``every_deck``; evolutions on
        deck, theirs = every_deck()[card]
        opp = HB.make(bot, deck=deck) if bot.startswith("hard") else B.make_bot(bot)
    elif suite == "hard-evo":
        theirs = {"hard_bait": ("GoblinBarrel", "Knight"), "hard_xbow": ("Tesla", "Knight")}[bot.partition(":")[0]]
        opp = HB.make(bot)
        deck = opp.deck
    if suite in ("all", "hard-evo"):
        evos = (decks_.slot_flags(ours, HOG_EVOS[hog]), decks_.slot_flags(deck, theirs))
        evos = evos if team == 0 else evos[::-1]
    S._DECKS = None                                          # workers are reused: start clean
    if suite.endswith("-blind") or suite in ("bait", "hard", "all", "hard-evo"):
        S.forget_deck(deck)
    decks = (ours, deck) if team == 0 else (deck, ours)
    t0 = time.time()
    w, diff, env = L.play_game(me, opp, seed, team, decks, max_ticks=7200, fine=fine, slot_flags=evos)
    if log:
        log.close()
    row = {"player": name, "bot": bot, "seed": seed, "team": team,
            "score": 0.5 if w is None else float(w == team),
            "crowns": int(env.bridge.battle.crowns(team)), "crowns_lost": int(env.bridge.battle.crowns(1 - team)),
            "seconds": round(time.time() - t0, 1),
            "asked": getattr(me, "asked", 0), "errors": getattr(me, "errors", 0),
            "last_error": getattr(me, "last_error", None),
            "model_ms": round(float(np.mean(getattr(me, "model_ms", None) or [0.0])), 1)}
    if hog != "28":
        row["hog"] = hog
    if suite.endswith("-blind") or suite == "all":
        row["deck"] = ",".join(deck)
    if getattr(me, "spent", None):
        row.update(units=round(float(np.mean(me.spent)), 1), reactions=me.reactions)
    row.update({k: round(v, 1) for k, v in me.m.items()})
    if noise or delay_ms:
        row.update(noise=noise, delay_ms=delay_ms)
    if suite == "self":
        row.update(opp_errors=getattr(opp, "errors", 0), opp_last_error=getattr(opp, "last_error", None))
    return row


def table(rows, players, bots):
    out = ["| Player | " + " | ".join(b.replace("cb_", "") for b in bots) + " | avg | 95% | asked | failed | ms |",
           "|---" * (len(bots) + 6) + "|"]
    for p in players:
        mine = [r for r in rows if r["player"] == p]
        if not mine:
            continue
        cells = []
        for b in bots:
            x = [r["score"] for r in mine if r["bot"] == b]
            cells.append("%d%%" % round(100 * np.mean(x)) if x else "-")
        m, n = float(np.mean([r["score"] for r in mine])), len(mine)
        z = 1.96                                             # Wilson interval
        mid, half = (m + z * z / 2 / n) / (1 + z * z / n), z * math.sqrt(m * (1 - m) / n + z * z / 4 / n / n) / (1 + z * z / n)
        asked = sum(r["asked"] for r in mine)
        out.append("| %s | %s | **%d%%** | %d-%d%% | %d | %d | %.0f |" % (
            p, " | ".join(cells), round(100 * m), round(100 * (mid - half)), round(100 * (mid + half)),
            asked, sum(r["errors"] for r in mine), np.mean([r["model_ms"] for r in mine])))
    return "\n".join(out)


def pairs(rows, players):
    """Every player against the FIRST one on the games both played: games only one of them
    won, and the two-sided sign test on those (p near 1: no evidence of a difference)."""
    of = {p: {(r["bot"], r["seed"], r["team"]): r["score"] for r in rows if r["player"] == p} for p in players}
    first, out = players[0], []
    for p in players[1:]:
        both = of[p].keys() & of[first].keys()
        up, down = sum(of[p][k] > of[first][k] for k in both), sum(of[p][k] < of[first][k] for k in both)
        n = up + down
        sign = min(1.0, 2 * sum(math.comb(n, i) for i in range(min(up, down) + 1)) / 2 ** n)
        out.append("%s against %s, %d shared games: better in %d, worse in %d, p=%.2f" % (
            p, first, len(both), up, down, sign))
    return "\n".join(out)


def measures(rows, players):
    """Per game means, and each player against the first one on the same games."""
    cols = ("barrels", "barrel_damage", "log_ready", "tower_damage", "full_s", "plays", "back", "logs", "hogs",
            "hog_damage")
    out = ["", "| Per game | " + " | ".join(cols) + " | games | better / worse than first | p | barrel damage vs first |",
           "|---" * (len(cols) + 5) + "|"]
    by = {p: {(r["bot"], r["seed"], r["team"]): r for r in rows if r["player"] == p and "barrels" in r} for p in players}
    for p in players:
        if not by[p]:
            continue
        pairs = [(r, by[players[0]][k]) for k, r in by[p].items() if k in by[players[0]]]
        up = sum(r["score"] > q["score"] for r, q in pairs)
        down = sum(r["score"] < q["score"] for r, q in pairs)
        n = up + down                                        # sign test, two-sided
        sign = min(1.0, 2 * sum(math.comb(n, k) for k in range(min(up, down) + 1)) / 2 ** n)
        d = np.array([r["barrel_damage"] - q["barrel_damage"] for r, q in pairs] or [0.0])
        se = d.std(ddof=1) / math.sqrt(len(d)) if len(d) > 1 else 0.0
        out.append("| %s | %s | %d | %d / %d | %.2f | %+.0f +/- %.0f |" % (
            p, " | ".join("%.1f" % np.mean([r[c] for r in by[p].values()]) for c in cols), len(by[p]),
            up, down, sign, d.mean(), 1.96 * se))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("players", nargs="+")
    ap.add_argument("--per", type=int, default=24, help="seeds per opponent")
    ap.add_argument("--skip", type=int, default=0, help="leave out the first SKIP seeds (already played)")
    ap.add_argument("--procs", type=int, default=12)
    ap.add_argument("--out", default="runs/decision/eval.jsonl")
    ap.add_argument("--log", default=None)
    ap.add_argument("--suite", default="counter",
                    choices=("counter", "counter-blind", "ladder-blind", "pro-blind", "bait", "hard", "mirror", "self"))
    ap.add_argument("--hog", choices=sorted(HOGS), default="28", help="our deck: 2.8 (Knight) or 2.6 (Ice Golem)")
    ap.add_argument("--card", default=None, help="ladder-blind, pro-blind: only decks with this card, e.g. Xbow")
    ap.add_argument("--fresh", type=int, default=0, metavar="N",
                    help="another set of seeds, to confirm a setting on games it was not picked on")
    ap.add_argument("--search-budget", type=int, default=16, help="mirror: the search bot's simulations")
    ap.add_argument("--seed", type=int, default=11, help="another number: other games")
    ap.add_argument("--bots", default=None, help="only these opponents of the suite, with commas")
    ap.add_argument("--noise", default=None, metavar="SPEC")
    ap.add_argument("--fine", action="store_true")
    ap.add_argument("--delay-ms", type=int, default=0)
    a = ap.parse_args()
    players = [p.partition("=")[::2] if "=" in p.partition(":")[0] else (p, p) for p in a.players]
    for _, spec in players:
        if spec != "rules":
            D.make_player(spec)                              # fail on a typo before any game
    DN.noise_from_spec(a.noise)
    if a.fine and a.suite == "self":
        ap.error("--fine gives only one side the finer clock, so it cannot be used with --suite self")
    rival, sides = None, 1
    if a.suite == "self":
        if len(players) < 2:
            ap.error("--suite self needs at least two players; the last one is the opponent")
        (name, rival), sides = players.pop(), 2
        bots = [name]
    elif a.suite == "mirror":
        bots = ["hog28", "hog28_mcts:%d" % a.search_budget]
    elif a.suite in ("ladder-blind", "pro-blind"):
        bots = list(B.BOT_NAMES)
    elif a.suite == "hard":
        bots = list(HB.BOTS)
    elif a.suite == "bait":
        bots = ["cb_bait", "log_bait"]
    else:
        bots = [n for n, _ in L.counter_bots()]
    if a.bots:
        bots = (a.bots.split(",") if a.suite == "hard" else
                [b for b in bots if b in a.bots.split(",")])           # hard: hard_bait:horizon=100 too
    rng = seeded([a.seed, 2026] + [a.fresh] * bool(a.fresh))
    seeds = [int(rng.integers(1, 2 ** 31)) for _ in range(a.skip + a.per)]
    for d in (os.path.dirname(a.out), a.log):
        if d:
            os.makedirs(d, exist_ok=True)
    jobs = [(n, s, b, seed, (i + k) % 2, a.log, a.suite, rival, a.noise, a.delay_ms, a.hog, a.fine, a.card)
            for i, seed in list(enumerate(seeds))[a.skip:] for b in bots for n, s in players for k in range(sides)]
    rows, t0 = [], time.time()
    with mp.get_context("spawn").Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for r in pool.imap_unordered(game, jobs):
            rows.append(r)
            f.write(json.dumps(r) + "\n")
            f.flush()
    print(table(rows, [n for n, _ in players], bots))
    if len(players) > 1:
        print(pairs(rows, [n for n, _ in players]))
    print(measures(rows, [n for n, _ in players]))
    print("%d games in %.0f s" % (len(rows), time.time() - t0))
    errs = {e for r in rows for e in (r["last_error"], r.get("opp_last_error")) if e}
    if sum(r.get("opp_errors", 0) for r in rows):
        print("the opponent's failed requests: %d" % sum(r["opp_errors"] for r in rows))
    if errs:
        print("FAILED REQUESTS:", *sorted(errs)[:5], sep="\n  ")


if __name__ == "__main__":
    main()
