"""The AlphaZero loop: self-play actors, the GPU learner and gating.

    cd src
    # learner + gate on the local GPU (reads <dir>/replay, writes <dir>/net_*.pt)
    python -m crsim.rl.az_loop learner --dir ../runs/az1 --init ../runs/ft/bc_f30.pt --device cuda
    # actors: N processes, each plays games with search + the current best net
    python -m crsim.rl.az_loop actors --dir ../runs/az1 --procs 6 --device cuda   # PC: shared GPU server
    python -m crsim.rl.az_loop actors --dir ~/az1 --procs 11 --device cpu          # a node (no GPU)

Files in ``--dir``: ``net_best.pt`` (what actors play; replaced on a gate pass),
``net_latest.pt`` (the learner's newest), ``pool/net_gen*.pt`` (every past
best, the self-play opponents), ``replay/*.npz`` (shards; nodes' shards are
copied in), ``gates.jsonl`` (one line per gate), ``learner.csv``.

**Actor.** Each game: the learner side plays 2.8 Hog with
``search.run(env, team, evaluator, budget)`` and the best net as evaluator; the
other side is, with ``--p-bot``, a scripted Hog-counter bot with its deck
(``experts.counters``, else ``crsim.rl.bots`` on Hog-counter meta decks), and
otherwise a past best (net + search, the 2.8 Hog mirror). Every searched
decision of either searching side is recorded: the packed obs, the root
candidates and visit counts. A decision is searched when a card is playable
and the step is a multiple of ``--search-every`` (else the side waits); the
first ``--temp-moves`` searched decisions pick in proportion to the visits, the
rest take the search's choice.

**Learner.** Waits for ``--min-replay`` decisions, then trains continuously:
``az.train_step`` (cross-entropy to the visit distribution, value MSE to the
outcome plus ``--tower-coef`` x the final tower-HP difference, AdamW weight
decay as L2) on minibatches from the newest ``--capacity`` decisions, keeping
the sample reuse at about ``--reuse`` epochs. Every ``--gate-every`` steps it
writes ``net_latest.pt`` and gates it: ``--gate-games`` games of candidate vs
best (both with search at ``--gate-budget``, both 2.8 Hog) plus the same number
against the counter bots; it becomes the best when it scores at least
``--gate-threshold`` against the best and does not drop more than
``--gate-margin`` against the bots.
"""

import argparse
import csv
import glob
import json
import math
import multiprocessing as mp
import os
import shutil
import time

import numpy as np

from crsim import env as _env
from crsim.rl import az as _az
from crsim.seeding import rng as _seeded_rng

HOG_2_8 = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeleton",
           "FireballSpell", "LogProjectileRolling")
FALLBACK_BOTS = ("defender", "beatdown", "chip", "mixed")


# -- players --------------------------------------------------------------------------

def _search_module():
    from crsim.rl import search   # the teacher work's PUCT search (crsim/rl/search.py)
    return search


def counter_bots():
    """[(name, factory)] of the scripted Hog-counter opponents: the experts' counter
    bots with their decks when that package exists, else the ladder bots (their decks
    are then drawn from the Hog-counter-weighted meta pool by the env sampler)."""
    try:
        from crsim.rl.experts import counters as _c
        return [(n, (lambda n=n: _c.make_counter_bot(n))) for n in _c.COUNTER_BOT_NAMES]
    except ImportError:
        from crsim.rl import bots as _bots
        return [(n, (lambda n=n: _bots.make_bot(n))) for n in FALLBACK_BOTS]


def _new_expert(seed=None):
    """A fresh rules expert to carry the opponent tracker for the search (None when
    crsim.rl.experts is not installed)."""
    try:
        from crsim.rl.experts import hog28
    except ImportError:
        return None
    ex = hog28.make_expert()
    ex.reset(seed)
    return ex


class SearchPlayer(_env.Policy):
    """An ``env.Policy`` that searches with ``evaluator`` (None: the search's default
    evaluator) and optionally records its decisions into a ``ShardWriter``."""

    def __init__(self, evaluator, budget, search_every=1, temp_moves=0, writer=None, seed=0,
                 env=None, full_budget=0, p_full=0.0, search_cfg=None):
        """Playout cap randomisation (KataGo): with ``p_full`` > 0 each search is a deep
        one (``full_budget`` sims, recorded as a training target) with probability
        ``p_full``, else a fast one (``budget`` sims, played but not recorded)."""
        self.evaluator, self.budget = evaluator, budget
        self.full_budget, self.p_full, self.search_cfg = full_budget, p_full, search_cfg
        self.search_every, self.temp_moves = search_every, temp_moves
        self.writer, self.env = writer, env
        self.rng = _seeded_rng(seed)
        self.step = 0
        self.searched = 0
        self.ms = 0.0
        self.expert = None

    def reset(self, seed=None):
        self.rng = _seeded_rng(seed)
        self.step = 0
        self.searched = 0
        self.expert = _new_expert(seed)

    def act(self, obs, mask, ctx):
        self.step += 1
        if self.expert is not None:
            # The search's root determinisation reads the opponent's public history
            # from the rules expert's tracker: feed it every step.
            self.expert._track(ctx)
        if not mask[1:].any() or (self.step - 1) % self.search_every:
            return 0
        env = self.env if self.env is not None else ctx._env
        t0 = time.perf_counter()
        kw = {"expert": self.expert} if self.expert is not None else {}
        deep = self.p_full > 0 and self.full_budget > 0 and self.rng.random() < self.p_full
        budget = self.full_budget if deep else self.budget
        cfg = self.search_cfg
        if not deep and cfg is not None and getattr(cfg, "root_noise", 0) > 0:
            # Exploration noise only on the deep, recorded searches (KataGo): the fast
            # ones just play the move.
            import dataclasses
            cfg = dataclasses.replace(cfg, root_noise=0.0)
        res = _search_module().run(env, ctx.team, evaluator=self.evaluator, budget=budget,
                                   config=cfg,
                                   seed=int(self.rng.integers(2 ** 31)), **kw)
        self.ms += 1000 * (time.perf_counter() - t0)
        actions = np.asarray(res.actions, np.int64)
        visits = np.asarray(res.visits, np.float32)
        record = deep or self.p_full <= 0
        if self.writer is not None and record and visits.sum() > 0:
            self.writer.add(obs, actions, visits, ctx.team, q=float(res.root_value))
        self.searched += 1
        if self.searched <= self.temp_moves and visits.sum() > 0:
            a = int(actions[self.rng.choice(len(actions), p=visits / visits.sum())])
        else:
            a = int(res.chosen)
        return a if mask[a] else 0


def _evaluator(spec, device="cpu", server=None):
    """'default' -> None (the search's own evaluator); a path -> NetEvaluator."""
    if spec in (None, "", "default"):
        return None
    if server is not None:
        return server
    return _az.NetEvaluator.from_path(spec, device)


def tower_diff(env):
    """Team 0's crown-tower HP fraction sum minus team 1's."""
    def frac(team):
        return sum(h / m for h, m in env._tower_hp(team) if m)
    return frac(0) - frac(1)


def play_game(a, b, seed, team_a, decks, max_ticks=7200, level=11, fine=False, slot_flags=None):
    """One game of policy ``a`` (team ``team_a``) against ``b``; see below. ``fine``: ``a``
    acts on any 50 ms tick; ``b`` still decides every 250 ms. ``slot_flags``: both sides' evolution
    slots (``rl.decks.slot_flags``); None: no evolutions."""
    return _play_game(a, b, seed, team_a, decks, max_ticks, level, fine, slot_flags)


def _play_game(a, b, seed, team_a, decks, max_ticks=7200, level=11, fine=False, slot_flags=None):
    """One game of policy ``a`` (team ``team_a``) against ``b``; ``a`` and ``b`` are
    ``env.Policy``s (a ``SearchPlayer``'s ``env`` is set here). Returns
    (winner, tower_diff_team0, env)."""
    lead = getattr(b, "lead", 0)              # a tougher practice bot: its cards are this many levels ahead
    env = _env.CrsimEnv(decks=decks, opponent=b, agent_team=team_a, max_ticks=max_ticks,
                        slot_flags=slot_flags,
                        levels=tuple(level + (lead if t != team_a else 0) for t in (0, 1)), king_levels=(level, level),
                        **(dict(frame_skip=1, opponent_every=5) if fine else {}))
    for p in (a, b):
        if isinstance(p, SearchPlayer):
            p.env = env
    obs, _ = env.reset(seed=seed)
    a.reset(seed * 7 + 1)
    ctx = env._contexts[env.agent_team]
    done = False
    info = {}
    while not done:
        obs, _r, term, trunc, info = env.step(a.act(obs, obs["action_mask"], ctx))
        done = term or trunc
    return env.bridge.battle.winner, tower_diff(env), env


# -- actor ----------------------------------------------------------------------------

def actor_main(cfg, idx, evaluator=None):
    if evaluator is None:
        # A CPU actor runs its own net; one served by an InferenceServer never imports
        # torch (about 0.25 GB less per process).
        import torch
        torch.set_num_threads(1)
    rng = _seeded_rng([cfg["seed"], idx])
    writer = _az.ShardWriter(os.path.join(cfg["dir"], "replay"), "%s_a%02d" % (cfg["tag"], idx),
                             flush_every=cfg["flush_every"])
    best = os.path.join(cfg["dir"], "net_best.pt")
    bots = counter_bots()
    ev, ev_mtime = evaluator, None
    stats_path = os.path.join(cfg["dir"], "actors", "%s_a%02d.jsonl" % (cfg["tag"], idx))
    os.makedirs(os.path.dirname(stats_path), exist_ok=True)
    games = 0
    pool_nets = {}
    bot_w = np.full(len(bots), 1.0 / len(bots))
    parent = cfg.get("parent_pid")
    while cfg["games"] <= 0 or games < cfg["games"]:
        if parent and os.getppid() != parent:
            break   # the launcher is gone (killed): do not keep playing as an orphan
        if evaluator is None and os.path.getmtime(best) != ev_mtime:
            ev_mtime = os.path.getmtime(best)
            ev = _az.NetEvaluator.from_path(best, cfg["device"])
        seed = int(rng.integers(1, 2 ** 31))
        team = int(rng.integers(2))
        scfg = _search_module().config_from_spec(cfg.get("search_cfg", ""))
        sp = dict(full_budget=cfg.get("full_budget", 0), p_full=cfg.get("p_full", 0.0),
                  search_cfg=scfg)
        me = SearchPlayer(ev, cfg["budget"], cfg["search_every"], cfg["temp_moves"], writer,
                          seed=seed, **sp)
        if rng.random() < cfg["p_bot"]:
            if games % 10 == 0:
                bot_w = _bot_weights(cfg["dir"], [n for n, _ in bots])
            name, make = bots[int(rng.choice(len(bots), p=bot_w))]
            opp = make()
            deck = tuple(getattr(opp, "deck", ()) or _meta_counter_deck(rng))
            opp_name = name
        else:
            pool = sorted(os.listdir(os.path.join(cfg["dir"], "pool")))
            pick = pool[-1 - int(rng.integers(min(len(pool), cfg["pool_recent"])))] if pool else None
            path = os.path.join(cfg["dir"], "pool", pick) if pick else best
            if path == best:
                opp_ev = ev
            else:
                # One loaded copy per pool net (loading a fresh one every game leaked RAM).
                if path not in pool_nets:
                    if len(pool_nets) >= 2:
                        pool_nets.pop(next(iter(pool_nets)))
                    pool_nets[path] = _az.NetEvaluator.from_path(path, "cpu")
                opp_ev = pool_nets[path]
            opp = SearchPlayer(opp_ev, cfg["budget"], cfg["search_every"], cfg["temp_moves"],
                               writer, seed=seed + 1, **sp)
            deck, opp_name = HOG_2_8, "self:" + os.path.basename(path)
        decks = (HOG_2_8, deck) if team == 0 else (deck, HOG_2_8)
        t0 = time.perf_counter()
        winner, td, env = play_game(me, opp, seed, team, decks, max_ticks=cfg["max_ticks"])
        writer.finish(winner, td)
        games += 1
        rec = {"game": games, "opp": opp_name, "team": team, "winner": winner,
               "outcome": 0 if winner is None else (1 if winner == team else -1),
               "tower_diff": round(td if team == 0 else -td, 3), "ticks": env.bridge.battle.tick,
               "searched": me.searched, "search_ms": round(me.ms / max(me.searched, 1), 1),
               "wall_s": round(time.perf_counter() - t0, 1)}
        with open(stats_path, "a") as f:
            f.write(json.dumps(rec) + "\n")
    writer.flush()


def _bot_weights(run_dir, names, floor=0.05, recent=400):
    """Sampling weights for the scripted opponents: each bot's recent loss rate (from
    this host's actors/*.jsonl, last ``recent`` games per bot) plus ``floor``, so the
    matchups the AI loses get played most. Uniform until a bot has 5 games."""
    import glob as _glob
    games = {n: [] for n in names}
    for path in _glob.glob(os.path.join(run_dir, "actors", "*.jsonl")):
        try:
            with open(path) as f:
                for line in f:
                    if line.strip():
                        r = json.loads(line)
                        if r.get("opp") in games:
                            games[r["opp"]].append(r["outcome"])
        except (OSError, ValueError):
            continue
    w = []
    for n in names:
        g = games[n][-recent:]
        loss = (sum(1 for o in g if o != 1) / len(g)) if len(g) >= 5 else 0.5
        w.append(loss + floor)
    w = np.asarray(w, float)
    return w / w.sum()


def _meta_counter_deck(rng):
    from crsim.rl.decks import META_DECKS, hog_counter_weight
    w = np.array([hog_counter_weight(d.cards) for d in META_DECKS])
    return META_DECKS[int(rng.choice(len(w), p=w / w.sum()))].cards


def run_actors(cfg):
    ctx = mp.get_context("spawn")
    servers = []
    if cfg["device"].startswith("cuda"):
        # Several servers on the one GPU: one Python process cannot unpickle and batch
        # hundreds of actors' requests fast enough.
        k = max(1, int(cfg.get("servers") or 1))
        per = [len(range(j, cfg["procs"], k)) for j in range(k)]
        servers = [_az.InferenceServer(os.path.join(cfg["dir"], "net_best.pt"), per[j],
                                       device=cfg["device"]) for j in range(k)]
    procs = []
    for i in range(cfg["procs"]):
        ev = servers[i % len(servers)].client(i // len(servers)) if servers else None
        p = ctx.Process(target=actor_main, args=(dict(cfg, parent_pid=os.getpid()), i, ev),
                        daemon=True)
        p.start()
        procs.append(p)
    try:
        for p in procs:
            p.join()
    finally:
        for server in servers:
            server.close()


# -- learner and gate -----------------------------------------------------------------

def _gate_game(job):
    """One gate game: ("vs_best", ...) candidate vs best; ("vs_bots"/"best_vs_bots", ...) a
    net with search vs a counter bot. Returns (key, score) with a draw as 0.5."""
    import torch
    torch.set_num_threads(1)
    key, cfg, net_a, net_b, bot, seed, team = job
    ev_a = _az.NetEvaluator.from_path(net_a, "cpu")
    me = SearchPlayer(ev_a, cfg["gate_budget"], cfg["search_every"])
    if key == "vs_best":
        opp = SearchPlayer(_az.NetEvaluator.from_path(net_b, "cpu"), cfg["gate_budget"],
                           cfg["search_every"])
        decks = (HOG_2_8, HOG_2_8)
    else:
        opp = dict(counter_bots())[bot]()
        deck = tuple(getattr(opp, "deck", ()) or _meta_counter_deck(_seeded_rng(seed)))
        decks = (HOG_2_8, deck) if team == 0 else (deck, HOG_2_8)
    w, _td, _ = play_game(me, opp, seed, team, decks, max_ticks=cfg["max_ticks"])
    return key, (0.5 if w is None else float(w == team))


def gate(cfg, candidate, best, round_no, jobs=1):
    """Sequential gate. Candidate vs best (search with each net, the 2.8 Hog mirror,
    alternating sides) in batches of ``jobs`` games, stopping once at least
    ``gate_min`` games are in and the score's 95% interval (normal approx.) clears or
    misses ``gate_threshold``, or at ``gate_games``. Alongside: the candidate vs every
    counter bot (two seeds each), compared with the best net's score on the same seeds,
    which is cached per best net (``gate_bots_cache.json``) instead of replayed."""
    rng = _seeded_rng([cfg["seed"], 99, round_no])
    names = [n for n, _ in counter_bots()]
    bot_seeds = [(names[g % len(names)], int(rng.integers(1, 2 ** 31)), g % 2)
                 for g in range(2 * len(names))]
    cache_path = os.path.join(cfg["dir"], "gate_bots_cache.json")
    best_key = "%s:%d" % (os.path.basename(best), int(os.path.getmtime(best)))
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path) as f:
            cache = json.load(f)
    tasks = [("vs_bots", cfg, candidate, None, b, sd, tm) for b, sd, tm in bot_seeds]
    if cache.get("key") != best_key:
        tasks += [("best_vs_bots", cfg, best, None, b, sd, tm) for b, sd, tm in bot_seeds]
    scores = {"vs_best": [], "vs_bots": [], "best_vs_bots": []}
    pool = mp.get_context("spawn").Pool(max(1, jobs)) if jobs > 1 else None
    try:
        run = (lambda ts: pool.map(_gate_game, ts, chunksize=1)) if pool else               (lambda ts: [_gate_game(t) for t in ts])
        for key, v in run(tasks):
            scores[key].append(v)
        g = 0
        thr = cfg["gate_threshold"]
        while g < cfg["gate_games"]:
            batch = []
            for _ in range(max(1, jobs)):
                if g >= cfg["gate_games"]:
                    break
                batch.append(("vs_best", cfg, candidate, best, None,
                              int(rng.integers(1, 2 ** 31)), g % 2))
                g += 1
            for key, v in run(batch):
                scores[key].append(v)
            n = len(scores["vs_best"])
            if n >= cfg.get("gate_min", 1):
                m = float(np.mean(scores["vs_best"]))
                half = 1.96 * math.sqrt(max(m * (1 - m), 0.05) / n)
                if m - half > thr or m + half < thr:
                    break
    finally:
        if pool:
            pool.close()
            pool.join()
    if scores["best_vs_bots"]:
        cache = {"key": best_key, "best_vs_bots": float(np.mean(scores["best_vs_bots"]))}
        with open(cache_path, "w") as f:
            json.dump(cache, f)
    res = {"round": round_no, "games_vs_best": len(scores["vs_best"]),
           "vs_best": float(np.mean(scores["vs_best"])),
           "vs_bots": float(np.mean(scores["vs_bots"])),
           "best_vs_bots": float(cache["best_vs_bots"])}
    res["passed"] = bool(res["vs_best"] >= cfg["gate_threshold"]
                         and res["vs_bots"] >= res["best_vs_bots"] - cfg["gate_margin"])
    return res


def _gate_and_promote(cfg, candidate, round_no, step):
    """The gate in its own process (the learner keeps training): on a pass the candidate
    becomes net_best.pt and joins the pool."""
    best = os.path.join(cfg["dir"], "net_best.pt")
    t0 = time.perf_counter()
    res = gate(cfg, candidate, best, round_no, jobs=cfg["gate_jobs"])
    pool_dir = os.path.join(cfg["dir"], "pool")
    gen = len([f for f in os.listdir(pool_dir) if f.endswith(".pt")]) - 1
    res.update(step=step, gen=gen, gate_s=round(time.perf_counter() - t0, 1))
    if res["passed"]:
        gen += 1
        shutil.copy(candidate, os.path.join(pool_dir, "net_gen%03d.pt" % gen))
        tmp = best + ".tmp"
        shutil.copy(candidate, tmp)
        os.replace(tmp, best)
        res["new_gen"] = gen
    with open(os.path.join(cfg["dir"], "gates.jsonl"), "a") as f:
        f.write(json.dumps(res) + "\n")


def learner_main(cfg):
    import torch
    from crsim.rl.ppo import load_policy, save_weights
    os.makedirs(os.path.join(cfg["dir"], "pool"), exist_ok=True)
    os.makedirs(os.path.join(cfg["dir"], "replay"), exist_ok=True)
    device = torch.device(cfg["device"])
    best = os.path.join(cfg["dir"], "net_best.pt")
    latest = os.path.join(cfg["dir"], "net_latest.pt")
    if not os.path.exists(best):
        shutil.copy(cfg["init"], best)
        shutil.copy(cfg["init"], os.path.join(cfg["dir"], "pool", "net_gen000.pt"))
    model = load_policy(latest if os.path.exists(latest) else best, device).train()
    opt = torch.optim.AdamW(model.parameters(), lr=cfg["lr"], weight_decay=cfg["l2"])
    rb = _az.ReplayBuffer(os.path.join(cfg["dir"], "replay"), cfg["capacity"])
    rng = _seeded_rng(cfg["seed"])
    log_path = os.path.join(cfg["dir"], "learner.csv")
    gen = len(os.listdir(os.path.join(cfg["dir"], "pool"))) - 1
    steps, round_no = 0, 0
    # A restart continues the step count (the sample-reuse budget) and the gate rounds.
    if os.path.exists(log_path):
        with open(log_path, newline="") as f:
            rows = list(csv.DictReader(f))
        if rows:
            steps = int(rows[-1]["step"])
    gates_path = os.path.join(cfg["dir"], "gates.jsonl")
    if os.path.exists(gates_path):
        with open(gates_path) as f:
            round_no = sum(1 for line in f if line.strip())
    gate_proc = None
    arrived = {}           # shard path -> decisions, every shard ever seen
    t_start = time.perf_counter()
    last_ckpt = time.time()
    archive = os.path.join(cfg["dir"], "replay_archive")
    while cfg["time_limit"] <= 0 or time.perf_counter() - t_start < cfg["time_limit"]:
        n = rb.refresh()
        if cfg.get("archive", True):
            # Shards that have left the training window move out of replay/ (kept, not
            # deleted), so the folder the learner lists every loop stays small.
            os.makedirs(archive, exist_ok=True)
            now = time.time()
            for p in glob.glob(os.path.join(cfg["dir"], "replay", "*.npz")):
                if p not in rb.loaded and not p.endswith(".tmp.npz") and now - os.path.getmtime(p) > 600:
                    try:
                        shutil.move(p, os.path.join(archive, os.path.basename(p)))
                    except OSError:
                        pass
        for p, v in rb.loaded.items():
            arrived.setdefault(p, len(v["z"]))
        total = sum(arrived.values())
        if n < cfg["min_replay"]:
            time.sleep(30)
            continue
        # Sample reuse: about cfg["reuse"] passes over every decision that arrives.
        budget = int(cfg["reuse"] * total / cfg["batch"]) - steps
        if budget <= 0:
            time.sleep(20)
            continue
        agg = []
        # Step-decayed learning rate: halves every lr_half_life steps, floored.
        lr = cfg["lr"] * max(cfg.get("lr_floor", 0.1), 0.5 ** (steps / max(cfg.get("lr_half_life", 0), 1)))             if cfg.get("lr_half_life") else cfg["lr"]
        for g in opt.param_groups:
            g["lr"] = lr
        for _ in range(min(budget, cfg["gate_every"])):
            agg.append(_az.train_step(model, opt,
                                      rb.sample(cfg["batch"], rng, device, mirror=cfg.get("mirror", 0.0)),
                                      q_coef=cfg.get("q_coef", 0.0),
                                      tower_coef=cfg["tower_coef"]))
            steps += 1
            if steps % cfg["gate_every"] == 0:
                break
        row = {"step": steps, "wall_s": round(time.perf_counter() - t_start, 1), "replay": n,
               "gen": gen, **{k: float(np.mean([a[k] for a in agg])) for k in agg[0]}, "lr": lr}
        if time.time() - last_ckpt > cfg.get("ckpt_every_s", 600):
            save_weights(latest, model, {"step": steps})   # a crash loses minutes, not a round
            last_ckpt = time.time()
        new_log = not os.path.exists(log_path)
        with open(log_path, "a", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(row))
            if new_log:
                w.writeheader()
            w.writerow(row)
        if steps % cfg["gate_every"] == 0:
            save_weights(latest, model, {"step": steps})
            if gate_proc is None or not gate_proc.is_alive():
                # Gate a frozen copy; training goes on while it plays.
                round_no += 1
                cand = os.path.join(cfg["dir"], "gate_candidate_%03d.pt" % round_no)
                shutil.copy(latest, cand)
                gate_proc = mp.get_context("spawn").Process(
                    target=_gate_and_promote, args=(cfg, cand, round_no, steps))
                gate_proc.start()
            gen = len([f for f in os.listdir(os.path.join(cfg["dir"], "pool"))
                       if f.endswith(".pt")]) - 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="AlphaZero loop (actors / learner)")
    ap.add_argument("role", choices=("actors", "learner"))
    ap.add_argument("--dir", required=True)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--tag", default="pc")
    # actors
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--servers", type=int, default=1,
                    help="GPU inference servers shared by the actors (--device cuda)")
    ap.add_argument("--games", type=int, default=0, help="per actor; 0 = forever")
    ap.add_argument("--budget", type=int, default=32)
    ap.add_argument("--search-every", type=int, default=4)
    ap.add_argument("--temp-moves", type=int, default=8)
    ap.add_argument("--p-bot", type=float, default=0.3)
    ap.add_argument("--full-budget", type=int, default=200,
                    help="playout cap randomisation: sims of a deep (recorded) search")
    ap.add_argument("--p-full", type=float, default=0.33,
                    help="share of searches that are deep and recorded (0: every search, at --budget)")
    ap.add_argument("--search-cfg", default="event_nodes=1,score=strategic,root_noise=0.25",
                    help="crsim.rl.search.config_from_spec for self-play searches")
    ap.add_argument("--q-coef", type=float, default=0.5,
                    help="value target = (1-q)*(outcome + tower term) + q*search root value")
    ap.add_argument("--gate-min", type=int, default=20,
                    help="sequential gate: the fewest candidate-vs-best games before stopping")
    ap.add_argument("--pool-recent", type=int, default=5)
    ap.add_argument("--flush-every", type=int, default=2048)
    ap.add_argument("--max-ticks", type=int, default=7200)
    # learner
    ap.add_argument("--init", default="")
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--lr-half-life", type=int, default=50000,
                    help="learning rate halves every this many steps (0: constant)")
    ap.add_argument("--lr-floor", type=float, default=0.1, help="lowest lr as a share of --lr")
    ap.add_argument("--mirror", type=float, default=0.5,
                    help="share of each batch mirrored left<->right (data augmentation)")
    ap.add_argument("--ckpt-every-s", type=float, default=600)
    ap.add_argument("--no-archive", dest="archive", action="store_false",
                    help="leave out-of-window shards in replay/")
    ap.add_argument("--l2", type=float, default=1e-4)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--capacity", type=int, default=400_000)
    ap.add_argument("--min-replay", type=int, default=10_000)
    ap.add_argument("--reuse", type=float, default=4.0)
    ap.add_argument("--tower-coef", type=float, default=0.25)
    ap.add_argument("--gate-every", type=int, default=300)
    ap.add_argument("--gate-games", type=int, default=80,
                    help="sequential gate: the most candidate-vs-best games")
    ap.add_argument("--gate-budget", type=int, default=16)
    ap.add_argument("--gate-threshold", type=float, default=0.55)
    ap.add_argument("--gate-margin", type=float, default=0.1)
    ap.add_argument("--gate-device", default="cpu")
    ap.add_argument("--gate-jobs", type=int, default=3, help="processes playing the gate games")
    ap.add_argument("--time-limit", type=float, default=0)
    args = ap.parse_args(argv)
    cfg = vars(args)
    os.makedirs(os.path.join(args.dir, "pool"), exist_ok=True)
    if args.role == "actors":
        run_actors(cfg)
    else:
        learner_main(cfg)


if __name__ == "__main__":
    main()
