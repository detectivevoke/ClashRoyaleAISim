"""A bank of positions that scores a decision model or a prompt in minutes, not hours of games.

    python tools/decision_bank.py build [--games 100] [--per-game 6] [--samples 16] [--procs 4]
    python tools/decision_bank.py score NAME=SELECTOR[@FILE.json] ... [--split tune] [--parallel 8]
                                        [--games EVAL.jsonl]

**A position** is a question a ``crsim.rl.decision`` player faced, with 3 or more options.
It keeps the exact request (``DecisionPlayer`` builds it, shuffled ``option_N`` keys and
all), the option -> action map, and what the control selectors read. The 2.8 Hog deck plays
the counter bots (odd games) and the general bots with a ladder deck each (even games); our
side is played by the random, prior or lookahead control, so the boards are not all the
product of one style. A game's positions all go to one split, ``tune`` or ``test``. No game
seed is one of decision_eval's. ``build`` skips the games already in the file, so it can be
stopped, and extended with a larger ``--games``.

**The reference value of an option** comes from ``--samples`` forks of the battle, each with
its own sample of the opponent's hidden hand and elixir (``search.determinise``: the public
play log only) and its own timing. The option lands after the same delay as in a game. From the
player's next question, 1 s after this one (plus 0-0.45 s), the rules expert plays our side,
deciding every 0.5 s; the scripted opponent model plays its sampled hand, deciding every
0.25, 0.5, 0.75 or 1 s. Without the timing draws many options had one identical future in
every sample and a standard error of 0, which was false. The value is
``search.leaf_value`` 12 s after the play lands: tanh(v / 6), where v adds up, against the
board at the question, 12 x tower health fraction, 6 x crowns, unit elixir and our elixir
(so near 0, 0.1 is worth about 0.6 elixir); a finished game is +1, -1 or 0 (draw).
Every option meets the same samples, so options are compared in pairs. Values at 3, 6 and
9 s are kept too (``--at``).

**Its noise** is the spread over samples: ``se`` per option, and for "within noise of the best"
the standard error of the paired difference (2 of them). It covers the hidden hand,
the elixir and the timing only. The reference is NOT the truth: it shares the engine, the opponent model and the
value formula with the 3 s lookahead, so it flatters that control, and "wait" means "the
rules expert plays from the next question", not "idle for 12 s".

**Regret** is the best option's reference value minus the chosen one's. The best of several
noisy means is too high, by the same amount for every player on a position: compare players,
do not read it as points lost. ``noise floor`` is the regret, on one half of the samples, of
picking the best option of the other half.

**Validity (2026-12-15, 417 positions): do not choose a prompt on this number alone.** At no
reference time does it rank the controls as games do: random scores as well as or better than
the rules' favourite (games: rules 43%, random 14%), and a random pick among the lookahead's
near-ties scores better than the lookahead (games: 52% against 81%). Cause: v pays for troops
still on the board, so playing beats waiting although it loses tower health by 9-12 s. On 77
positions, towers and crowns alone at 9-12 s removed both reversals. The bank does not store
the terms of v, so using that needs a rebuild that keeps them.

FILE.json changes the prompt: ``instructions`` (replaces decision.INSTRUCTIONS),
``lookahead_instructions`` (the text after it), ``briefing`` (replaces the state's; null
drops it), ``simulated: false`` (drops the prediction from the options and its text).
"""
import argparse, copy, json, multiprocessing as mp, os, sys, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
import numpy as np
from crsim import env as E
from crsim.rl import az_loop as L
from crsim.rl import bots as B
from crsim.rl import decision as D
from crsim.rl import search as S
from crsim.seeding import rng as seeded

MARKS = (60, 120, 180, 240)            # ticks after the play lands at which the value is read
EXPERT_EVERY = 10                      # ticks between the rules expert's decisions on a fork
SEED = 775001                          # game i is drawn from [SEED, i]
CONTROLS = ("random", "prior", "lookahead")
BANK = "runs/decision/bank.jsonl"


# -- the reference --------------------------------------------------------------------

def _expert_on(expert, fork):
    """A copy of the expert whose tracker goes on from here on the fork's play log."""
    e = copy.copy(expert)
    e.tracker = copy.copy(expert.tracker)
    e.tracker.history = list(expert.tracker.history)
    e.tracker.battle_id = id(fork.battle)
    e.decision_ms, e.search_ms, e.events = [], [], []
    return e


def reference(env, team, expert, actions, seed, samples=16, delay=5, ask=20, marks=MARKS):
    """Values [action][sample][mark]; see the module docstring. Never touches ``env``."""
    cfg = S.SearchConfig()
    base = S.score_state(env.bridge.battle, team)
    out = np.zeros((len(actions), samples, len(marks)))
    for g in range(samples):
        # How each sample's two sides are timed: our expert's phase, the opponent's pace and phase.
        j = seeded([*seed, g, 1])
        first, every = ask + int(j.integers(EXPERT_EVERY)), 5 * int(j.integers(1, 5))
        phase = int(j.integers(every))
        for i, action in enumerate(actions):
            fork = env.bridge.fork()
            b = fork.battle
            model = S.determinise(fork, team, expert.tracker, seeded([*seed, g]), cfg, expert.level)
            me = _expert_on(expert, fork)
            shell = S._shell(env, fork)
            shell._trackers = {0: E.OpponentTracker(), 1: E.OpponentTracker()}   # not the live env's
            ctx = E.PolicyContext(shell, team)
            for t in range(delay + marks[-1] + 1):
                if t - delay in marks:
                    out[i, g, marks.index(t - delay)] = S.leaf_value(b, team, base, cfg)
                if b.game_over:
                    continue
                if t == delay:
                    S._apply(env, fork, team, action)
                if t >= first and (t - first) % EXPERT_EVERY == 0:
                    shell._last_masks = {}
                    obs = shell._encode(fork.snapshot(), team)
                    S._apply(env, fork, team, me.act(obs, obs["action_mask"], ctx))
                if t % every == phase:
                    model.act(b)
                b.step()
    return out


# -- build ----------------------------------------------------------------------------

class _Capture:
    """A selector that keeps the request and answers the first option."""
    name = "capture"
    request = None

    def choose(self, state, instructions, criteria, options, rng):
        self.request = state, instructions, criteria, options
        return next(iter(criteria)), None


class Sampler(D.DecisionPlayer):
    """Plays as a control; at the first real choice after each target tick, banks the position."""

    def __init__(self, style, ask_cfg, targets, seed, samples):
        super().__init__(D.SELECTORS[style](), D.DecisionConfig(horizon=60 if style == "lookahead" else 0))
        self.ask_cfg, self.targets, self.seed, self.samples = ask_cfg, sorted(targets), seed, samples
        self.bank = []

    def request(self, obs, ctx, rng):
        """What a player with ``ask_cfg`` would send here: (state, instructions, criteria, options)."""
        saved, cap = (self.selector, self.cfg, self.rng), _Capture()
        self.selector, self.cfg, self.rng = cap, self.ask_cfg, rng
        try:
            super().decide(obs, ctx)
        finally:
            self.selector, self.cfg, self.rng = saved
        return cap.request

    def decide(self, obs, ctx):
        env = ctx._env
        tick = env.bridge.battle.tick
        if self.targets and tick >= self.targets[0]:
            t0 = time.perf_counter()
            req = self.request(obs, ctx, seeded([self.seed, tick, 1]))
            if req and len(req[2]) >= 3:
                while self.targets and tick >= self.targets[0]:
                    self.targets.pop(0)
                state, instructions, criteria, options = req
                skip = env.frame_skip
                ref = reference(env, ctx.team, self.expert, [options[k].action for k in criteria],
                                [self.seed, tick, 2], self.samples, self.ask_cfg.delay_steps * skip,
                                self.ask_cfg.ask_every * skip)
                final = ref[:, :, -1]
                self.bank.append({
                    "tick": tick, "state": state, "instructions": instructions, "criteria": criteria,
                    "options": {k: {"action": o.action, "card": o.card, "intent": o.intent, "prior": o.prior,
                                    "outcome": o.outcome, "value": round(float(v.mean()), 4),
                                    "se": round(float(v.std(ddof=1) / len(v) ** 0.5), 4),
                                    "samples": r.T.round(4).tolist()}          # [mark][sample]
                                for (k, o), v, r in zip(options.items(), final, ref)},
                    "seconds": round(time.perf_counter() - t0, 2)})
        return super().decide(obs, ctx)


def plan(i, per_game):
    """Game ``i``: opponent, deck, split, seed, side, our style, target ticks."""
    rng, j = seeded([SEED, i]), i // 2
    eval_rng = seeded([11, 2026])                                    # decision_eval's games
    used = {int(eval_rng.integers(1, 2 ** 31)) for _ in range(2000)}
    seed = next(s for s in iter(lambda: int(rng.integers(1, 2 ** 31)), None) if s not in used)
    if i % 2:
        bots = L.counter_bots()
        bot, deck = bots[j % len(bots)][0], None
    else:
        path = os.path.join(os.path.dirname(S.__file__), "data", "ladder_decks.json")
        with open(path, encoding="utf8") as f:
            decks = json.load(f)["decks"]
        bot, deck = B.BOT_NAMES[j % len(B.BOT_NAMES)], decks[int(seeded([SEED]).permutation(len(decks))[j % len(decks)])]["cards"]
    edges = np.linspace(100, 4300, per_game + 1)
    return {"game": i, "bot": bot, "deck": deck, "split": ("tune", "test")[(j % 6 + j // 6) % 2],
            "seed": seed, "team": int(rng.integers(2)), "style": CONTROLS[int(rng.integers(3))],
            "targets": [float(rng.uniform(a, b)) for a, b in zip(edges, edges[1:])]}


def build_game(job):
    i, per_game, samples, spec = job
    p = plan(i, per_game)
    opp = B.make_bot(p["bot"])
    deck = tuple(p.pop("deck") or opp.deck)
    me = Sampler(p["style"], D.config_from_spec(spec), p.pop("targets"), p["seed"], samples)
    decks = (L.HOG_2_8, deck) if p["team"] == 0 else (deck, L.HOG_2_8)
    t0 = time.time()
    w, _, _ = L.play_game(me, opp, p["seed"], p["team"], decks)
    p.update(result=0.5 if w is None else float(w == p["team"]), samples=samples, spec=spec)
    return {**p, "game_seconds": round(time.time() - t0, 1)}, [{**p, **r} for r in me.bank]


def build(a):
    cfg = D.config_from_spec(a.config)
    if cfg.staged or cfg.horizon <= 0 or a.samples < 4:
        raise SystemExit("the bank needs staged=0, horizon > 0 (the lookahead control reads it) and 4+ samples")
    games_file = os.path.splitext(a.bank)[0] + "_games.jsonl"
    os.makedirs(os.path.dirname(os.path.abspath(a.bank)), exist_ok=True)
    done = {r["game"] for r in read(games_file)} if os.path.exists(games_file) else set()
    jobs = [(i, a.per_game, a.samples, a.config) for i in range(a.games) if i not in done]
    n, secs, t0 = 0, 0.0, time.time()
    with mp.get_context("spawn").Pool(a.procs) as pool, open(a.bank, "a", encoding="utf8") as f, \
            open(games_file, "a", encoding="utf8") as g:
        for game, rows in pool.imap_unordered(build_game, jobs):
            f.writelines(json.dumps(r) + "\n" for r in rows)
            f.flush()
            g.write(json.dumps({**game, "positions": len(rows)}) + "\n")
            g.flush()
            n, secs = n + len(rows), secs + sum(r["seconds"] for r in rows)
            print("game %d %s: %d positions, %.0f s (total %d, %.0f s)" % (
                game["game"], game["bot"], len(rows), game["game_seconds"], n, time.time() - t0), flush=True)
    print("%d positions, %.1f s of one process each, %.0f s in all" % (n, secs / max(n, 1), time.time() - t0))


# -- score ----------------------------------------------------------------------------

def read(path):
    with open(path, encoding="utf8") as f:
        return [json.loads(line) for line in f if line.strip()]


def prompt(row, over):
    """The banked request with a prompt file's changes."""
    state, text, criteria = dict(row["state"]), row["instructions"], row["criteria"]
    unknown = set(over) - {"instructions", "lookahead_instructions", "briefing", "simulated"}
    if unknown:
        raise SystemExit("unknown prompt settings: %s" % sorted(unknown))
    tail = text[len(D.INSTRUCTIONS):] if text.startswith(D.INSTRUCTIONS) else None
    if tail is None and {"instructions", "lookahead_instructions"} & set(over):
        raise SystemExit("decision.INSTRUCTIONS changed since the bank was built: give the whole text "
                         "as `instructions` in a bank built again")
    if over:
        tail = over.get("lookahead_instructions", tail) or ""
        if not over.get("simulated", True):
            tail = ""
            criteria = {k: json.dumps({x: y for x, y in json.loads(c).items() if x != "simulated"},
                                      separators=(",", ":")) for k, c in criteria.items()}
        text = over.get("instructions", D.INSTRUCTIONS) + tail
    if "briefing" in over:
        state = {k: v for k, v in state.items() if k != "briefing"}
        if over["briefing"] is not None:
            state = {"briefing": over["briefing"], **state}
    return state, text, criteria


def options_of(row):
    out = {}
    for k, o in row["options"].items():
        out[k] = D.Option(o["action"], o["card"], intent=o["intent"], prior=o["prior"])
        out[k].outcome = o["outcome"]
    return out


def ask(selector, row, over, repeats=1):
    """Pick(s) on one position. A failed request is a wait, as in a game, and is counted."""
    state, text, criteria = prompt(row, over)
    options, rng = options_of(row), seeded([row["seed"], row["tick"], 3])
    t0, failed = time.perf_counter(), None
    try:
        picks = [selector.choose(state, text, criteria, options, rng)[0] for _ in range(repeats)]
    except D.DecisionError as e:
        failed, picks = str(e), [k for k, o in options.items() if not o.action]
    return {"picks": picks, "failed": failed, "ms": (time.perf_counter() - t0) * 1e3 / repeats}


def judge(row, mark=-1):
    """{option: (regret, within noise)}, the best option's intent, the stake, the noise floor."""
    v = np.array([o["samples"][mark] for o in row["options"].values()])
    mean = v.mean(1)
    best = int(mean.argmax())
    diff = v[best] - v
    se = diff.std(1, ddof=1) / v.shape[1] ** 0.5
    per = {k: (float(mean[best] - mean[i]), bool(i == best or diff[i].mean() <= 2 * se[i]))
           for i, k in enumerate(row["options"])}
    a, b = v[:, ::2].mean(1), v[:, 1::2].mean(1)
    floor = (b.max() - b[a.argmax()] + a.max() - a[b.argmax()]) / 2
    return per, list(row["options"].values())[best]["intent"], float(mean.max() - mean.min()), float(floor)


def interval(x, games, n=2000):
    """(mean, low, high): 95% bootstrap over whole games."""
    x, (_, g) = np.asarray(x, float), np.unique(games, return_inverse=True)
    total, count = np.bincount(g, x), np.bincount(g)
    pick = seeded([SEED, n]).integers(len(count), size=(n, len(count)))
    lo, hi = np.percentile(total[pick].sum(1) / count[pick].sum(1), (2.5, 97.5))
    return float(x.mean()), float(lo), float(hi)


def score_table(rows, results, against="lookahead", mark=-1):
    """``results``: {player: [ask() per row]}. Returns (text, {player: regret per position})."""
    judged = [judge(r, mark) for r in rows]
    games = [r["game"] for r in rows]
    regret = {p: np.array([np.mean([j[0][k][0] for k in x["picks"]]) for j, x in zip(judged, res)])
              for p, res in results.items()}
    near = {p: np.array([np.mean([j[0][k][1] for k in x["picks"]]) for j, x in zip(judged, res)])
            for p, res in results.items()}
    intents, stakes = np.array([j[1] for j in judged]), np.array([j[2] for j in judged])
    cuts = np.percentile(stakes, (100 / 3, 200 / 3))
    level = np.digitize(stakes, cuts)
    names = ["low stake (<%.2f)" % cuts[0], "middle", "high stake (>%.2f)" % cuts[1]]
    cols = [(n, level == i) for i, n in enumerate(names)] + [("best is " + n, intents == n) for n in D.INTENTS]
    cols = [c for c in cols if c[1].any()]
    out = ["%d positions, %d games. Mean regret (share within noise of the best)." % (len(rows), len(set(games))),
           "Noise floor %.3f; noise per option (standard error) %.3f." % (
               np.mean([j[3] for j in judged]),
               np.mean([np.std(o["samples"][mark], ddof=1) / len(o["samples"][mark]) ** 0.5
                        for r in rows for o in r["options"].values()])), "",
           "| Player | regret | 95%% | within noise | minus %s, 95%% | failed | ms | " % against
           + " | ".join("%s, n=%d" % (n, m.sum()) for n, m in cols) + " |", "|---" * (7 + len(cols)) + "|"]
    for p, res in results.items():
        m, lo, hi = interval(regret[p], games)
        d = interval(regret[p] - regret[against], games) if against in regret and p != against else None
        out.append("| %s | **%.3f** | %.3f-%.3f | %d%% | %s | %d | %.0f | %s |" % (
            p, m, lo, hi, round(100 * near[p].mean()), "%+.3f (%+.3f to %+.3f)" % d if d else "-",
            sum(x["failed"] is not None for x in res), np.mean([x["ms"] for x in res]),
            " | ".join("%.3f (%d%%)" % (regret[p][c].mean(), round(100 * near[p][c].mean())) for _, c in cols)))
    return "\n".join(out), regret


def against_games(rows, regret, path):
    """Does lower regret go with winning? decision_eval.py results, players matched by name."""
    won = {}
    for r in read(path):
        won.setdefault(r["player"], {})[r["bot"], r["seed"]] = r["score"]
    both = [p for p in regret if p in won]
    out = ["", "Against games (%s): %s" % (path, ", ".join(
        "%s %.0f%% of %d" % (p, 100 * np.mean(list(won[p].values())), len(won[p])) for p in both) or "no shared players")]
    for i, p in enumerate(both):
        for q in both[i + 1:]:
            same = sorted(set(won[p]) & set(won[q]))
            if not same:
                continue
            b = interval(regret[q] - regret[p], [r["game"] for r in rows])
            g = interval([won[p][k] - won[q][k] for k in same], [k[1] for k in same])
            clear = b[1] * b[2] > 0 and g[1] * g[2] > 0
            out.append("- %s vs %s: bank %+.3f (%+.3f to %+.3f), games %+.0f points (%+.0f to %+.0f), %d pairs: %s" % (
                (p, q) + b + tuple(100 * x for x in g) + (len(same), (
                    "AGREE" if b[0] * g[0] > 0 else "DISAGREE") + ("" if clear else " in direction, not clear of noise"))))
    return "\n".join(out)


def score(a):
    rows = [r for r in read(a.bank) if a.split in ("all", r["split"])]
    rows = rows[:a.limit] if a.limit else rows
    if not rows:
        raise SystemExit("no positions in split %r of %s" % (a.split, a.bank))
    players = {c: (c, {}) for c in CONTROLS}
    for spec in a.players:
        name, _, rest = spec.rpartition("=")
        sel, _, path = rest.partition("@")
        if sel not in D.SELECTORS:
            raise SystemExit("unknown selector %r (choose from %s)" % (sel, sorted(D.SELECTORS)))
        over = {}
        if path:
            with open(path, encoding="utf8") as f:
                over = json.load(f)
        players[name or rest] = sel, over
    results = {}
    for name, (sel, over) in players.items():
        selector, t0 = D.SELECTORS[sel](), time.time()
        if sel == "http":
            selector.timeout = a.timeout
        with ThreadPoolExecutor(a.parallel if sel == "http" else 1) as pool:
            results[name] = list(pool.map(lambda r: ask(selector, r, over, 200 if sel == "random" else 1), rows))
        if sel == "http":
            print("%s: %d requests in %.1f s" % (name, len(rows), time.time() - t0))
            for e in sorted({x["failed"] for x in results[name] if x["failed"]})[:5]:
                print("  FAILED REQUEST:", e)
    text, regret = score_table(rows, results, mark=MARKS.index(a.at * 20))
    print(text)
    print("\nWARNING: this reference overvalues playing a card and misranks known players; see Validity in --help.")
    if a.games:
        print(against_games(rows, regret, a.games))
    if a.out:
        with open(a.out, "w", encoding="utf8") as f:
            for name, res in results.items():
                for r, x, g in zip(rows, res, regret[name]):
                    f.write(json.dumps({"player": name, "game": r["game"], "tick": r["tick"],
                                        "pick": x["picks"][0] if len(x["picks"]) == 1 else None,
                                        "regret": round(float(g), 4), "failed": x["failed"]}) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--games", type=int, default=100)
    b.add_argument("--per-game", type=int, default=6)
    b.add_argument("--samples", type=int, default=16)
    b.add_argument("--procs", type=int, default=4)
    b.add_argument("--config", default="", help="DecisionConfig settings of the banked requests")
    s = sub.add_parser("score")
    s.add_argument("players", nargs="*", help="besides the controls, which are always scored")
    s.add_argument("--split", choices=("tune", "test", "all"), default="tune")
    s.add_argument("--parallel", type=int, default=8, help="requests at once (http)")
    s.add_argument("--timeout", type=float, default=60.0)
    s.add_argument("--at", type=int, choices=[m // 20 for m in MARKS], default=12, help="reference seconds")
    s.add_argument("--games", help="decision_eval.py results to compare the ranking with")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--out")
    for p in (b, s):
        p.add_argument("--bank", default=BANK)
    a = ap.parse_args()
    (build if a.cmd == "build" else score)(a)


if __name__ == "__main__":
    main()
