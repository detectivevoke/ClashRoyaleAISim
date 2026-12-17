"""Offline evaluation of PPO snapshots.

    cd src
    python -m crsim.rl.evaluate ../runs/pilot/snap_u000000.pt ../runs/pilot/snap_u000120.pt \
        --games 200 --opponents random cycle --deck-pair hog26_mirror --level 11 --jobs 3 \
        --out ../runs/pilot/eval

Every snapshot (or the built-in learners ``cycle`` / ``random`` / ``noop``, for
calibration) plays ``--games`` episodes against each opponent. Game ``g`` is
seeded ``seed + g`` and the learner plays team ``g % 2`` (so with an
asymmetric pair such as ``hog26_vs_giant``, even games are team 0's deck and odd
games team 1's); the policy samples from its own distribution with a torch generator
seeded per game, so a row of the output is a pure function of the snapshot and
the flags. Episodes run one per task over ``--jobs`` CPU processes (1 torch
thread each).

Outputs in ``--out``:

- ``curves.csv``: one row per (learner, opponent): win/draw/loss, crowns for and
  against, episode length (env steps, engine ticks), elixir spent / leaked,
  tower damage per elixir, illegal plays, and the behaviour metrics below.
- ``games.jsonl``: one line per game (seed, side, outcome, crowns, every play
  with its tick, card, perspective tile and the threat count) so any game can be
  replayed exactly: ``replay_game(snapshot, opponent, seed, team, env_kwargs)``.

Behaviour metrics (learner's perspective; y = 0 is its own back row):

- ``threat_response``: of the moments an enemy troop first enters the learner's
  half (0 -> >0 enemy non-building units with y < 15000), the fraction answered
  by a learner play within 2 s (40 ticks).
- ``def_play_frac``: plays made while an enemy troop is in the learner's half
  and placed in its own half (y < 15000).
- ``bridge_frac``: troop plays (not spells) on the bridge tiles (y >= 13000 and
  within 1.5 tiles of a lane centre x = 3500 / 14500).
- ``counter_push``: defensive plays followed by learner tower damage within
  15 s (300 ticks).
- ``spell_on_tower``: spell plays aimed within 2.5 tiles of an enemy crown tower.

Deck-plan metrics (2.8 Hog; the development notes §9):

- ``wait_frac``: of the decisions where a play was legal, the fraction that waited.
- ``plays_per_min``: plays per minute of game time.
- ``hog_elixir``: the learner's elixir just before a Hog Rider play (mean).
- ``hog_counter_out``: of the Hog plays made after at least one Hog counter
  (``decks.HOG_COUNTERS``) of the opponent was seen, the fraction where every
  seen counter was out of hand (played within the opponent's last 3 plays, from
  the learner's own ``OpponentTracker``, i.e. public information).
- ``caster_spell_kills``: enemy Witch / Wizard-family units that died within 2 s
  of a learner spell landing within 3.5 tiles of them, over such units deployed
  (``casters``).

Playbook detectors (docs/HOG28_PLAYBOOK.md, from the game log, so they apply to any
learner; the share is over the plays named):

- ``pb_hog_low_elixir`` (#1): Hog plays with the public opponent-elixir estimate <= 3;
- ``pb_hog_punish`` (#1): Hog plays within 3 s of an opponent play costing >= 6, in the
  other lane;
- ``pb_hog_counter_out_true`` (#2): Hog plays, against a deck with a Hog counter, while
  the opponent's true hand held none (the harness reads the engine; the learner never does);
- ``pb_hog_spirit`` / ``pb_pig_push`` (#3): Hog plays followed within 2 s by an Ice
  Spirit / by Skeletons or Ice Spirit placed behind the Hog in its lane;
- ``pb_dual_lane`` (#6): double-elixir bridge troop plays answered within 5 s by one in
  the other lane;
- ``pb_cannon_43`` (#7): Cannon plays within 1.5 tiles of the 4-3 tiles (W/2 -+ 2.5
  tiles, 4 tiles from the river);
- ``pb_skel_distract`` (#9): Skeleton plays within 2 tiles of an enemy troop in our half;
- ``pb_air_musk`` (#11): Musketeer plays while an enemy air unit is in our half;
- ``leaked`` (#12) and ``hog_counter_out`` (#13, public tracker) as above.
"""

import argparse
import csv
import json
import multiprocessing as mp
import os
import time

import numpy as np

from crsim import env as _env
from crsim.rl import obs as _obs
from crsim.rl.deck_presets import decks_from

HALF = 15000
THREAT_WINDOW = 40
PUSH_WINDOW = 300
LANES = (3500, 14500)
CASTERS = frozenset(("Witch", "Wizard", "DarkWitch", "IceWizard", "ElectroWizard"))
SPELL_KILL_WINDOW = 40
SPELL_KILL_RADIUS = 3500
# Enemy crown towers in the learner's perspective (its side is y ~ 0).
ENEMY_TOWERS = ((3500, 25500), (14500, 25500), (9000, 29000))

_MODELS = {}


def _init_worker(threads=1):
    import torch
    torch.set_num_threads(threads)


def make_player(spec):
    """A scripted player by name:

    - ``mcts:<net.pt>[@budget]`` / ``mcts:default[@budget]``: ``crsim.rl.search`` with the
      net as evaluator (or the search's default evaluator) at that budget (default 64);
    - ``expert[:mode]``: the rules-only 2.8 Hog teacher (``crsim.rl.experts.hog28``);
    - ``cb_*``: a Hog-counter bot with its own deck (``crsim.rl.experts.counters``);
    - anything else: ``crsim.rl.bots.make_bot`` (random, cycle, defender, ..., mixed).
    """
    from crsim.rl import bots as _bots
    if isinstance(spec, str) and spec.startswith("mcts:"):
        from crsim.rl.az import NetEvaluator
        from crsim.rl.az_loop import SearchPlayer
        body, _, budget = spec[5:].partition("@")
        ev = None if body in ("", "default") else NetEvaluator.from_path(body)
        return SearchPlayer(ev, int(budget or 32), search_every=4)
    if isinstance(spec, str) and (spec == "expert" or spec.startswith("expert:")):
        from crsim.rl.experts import hog28
        mode = spec.partition(":")[2]
        return hog28.make_expert(mode) if mode else hog28.make_expert()
    if isinstance(spec, str) and spec.startswith("cb_"):
        from crsim.rl.experts import counters
        return counters.make_counter_bot(spec)
    return _bots.make_bot(spec)


def _load(spec):
    if not str(spec).endswith(".pt"):
        return spec   # a scripted learner (make_player)
    if spec not in _MODELS:
        from crsim.rl.ppo import load_policy
        _MODELS.clear()
        _MODELS[spec] = load_policy(spec, device="cpu")
    return _MODELS[spec]


def env_kwargs(decks="", level=0, frame_skip=5, max_ticks=7200, sample_decks="fixed",
               opponent_decks=None, opponent_weighting=None):
    """``decks`` is a fixed ``--deck-pair``; ``sample_decks`` a ``crsim.rl.decks`` mode
    (``mixed``, ``meta``, ``random``) drawn per game over it (tournament levels,
    Tower Princess), as ``ppo --decks`` does."""
    kw = {"frame_skip": frame_skip, "max_ticks": max_ticks}
    d = decks_from(decks)
    if d is not None:
        kw["decks"] = d
    if level:
        kw["levels"] = (level, level)
        kw["king_levels"] = (level, level)
    if (sample_decks and sample_decks != "fixed") or opponent_decks not in (None, "", "fixed"):
        from crsim.rl.decks import EpisodeSampler
        kw["sampler"] = EpisodeSampler(decks=sample_decks or "fixed", levels="fixed",
                                       tower_troops="fixed",
                                       opponent_decks=opponent_decks or None,
                                       opponent_weighting=opponent_weighting or None)
    return kw


def play_game(learner, opponent, seed, team, kwargs, greedy=False, record=True):
    """One episode; returns the per-game record (see module docstring)."""
    import torch
    model = _load(learner)
    opp = make_player(opponent)
    deck = getattr(opp, "deck", None)
    if deck:
        # A counter bot brings its own deck; the learner keeps its side of the pair.
        kwargs = dict(kwargs)
        kwargs.pop("sampler", None)
        mine = (kwargs.get("decks") or (_env._battle.HOG_CYCLE_2_8,) * 2)[team]
        kwargs["decks"] = (mine, tuple(deck)) if team == 0 else (tuple(deck), mine)
    env = _env.CrsimEnv(opponent=opp, agent_team=team, **kwargs)
    if hasattr(opp, "env"):
        opp.env = env
    obs, info = env.reset(seed=seed)
    scripted = None
    if isinstance(model, str):
        scripted = make_player(model)
        if hasattr(scripted, "env"):
            scripted.env = env
        scripted.reset(seed + 1_000_003)
        ctx = _env.PolicyContext(env, team)
    gen = torch.Generator().manual_seed(seed)
    battle = env.bridge.battle
    me, them = env.agent_team, 1 - env.agent_team
    plays, opp_spent, threat_onsets, answered = [], 0, [], 0
    prev_threat = 0
    dmg_ticks = []  # ticks at which the learner dealt crown-tower damage
    prev_enemy_hp = sum(h for h, _ in env._tower_hp(them))
    max0 = sum(m for _, m in env._tower_hp(them))
    my_max = sum(m for _, m in env._tower_hp(me))
    steps = 0
    done = False
    from crsim.rl.decks import HOG_COUNTERS
    counters = frozenset().union(*HOG_COUNTERS.values())
    could, waited = 0, 0
    hogs, hog_known, hog_out = [], 0, 0
    spell_marks = []          # (tick, game x, game y) of the learner's spells
    casters_alive, casters_seen, caster_kills = {}, 0, 0
    opp_plays = []            # (tick, card, x, y, cost) in the learner's perspective
    while not done:
        if scripted is not None:
            action = scripted.act(obs, obs["action_mask"], ctx)
        else:
            feat, cards, mask = _obs.pack(obs)
            with torch.no_grad():
                logits, _ = model(torch.as_tensor(feat[None]), torch.as_tensor(cards[None]),
                                  torch.as_tensor(mask[None]))
                if greedy:
                    action = int(logits.argmax(-1))
                else:
                    probs = torch.softmax(logits, -1)
                    action = int(torch.multinomial(probs, 1, generator=gen))
        units = obs["units"]
        enemy = (units[:, 0] > 0) & (units[:, 1] > 0) & (units[:, 7] == 0)
        threat = int((enemy & (units[:, 3] * _env.ARENA_HEIGHT < HALF)).sum())
        tick = battle.tick
        if threat and not prev_threat:
            threat_onsets.append(tick)
        prev_threat = threat
        if int(obs["action_mask"].sum()) > 1:
            could += 1
            waited += int(action == 0)
        elixir_before = float(obs["scalars"][0]) * 10.0
        tracker = env._trackers[me]
        seen = [c for c in tracker.order if _env._resolve(c) in counters or c in counters]
        out_of_hand = bool(seen) and all(tracker.count - tracker.last[c][0] < 4 for c in seen)
        opp_est = tracker.estimate
        true_hand = [c for c in env.bridge.get_hand(them) if c is not None]
        counter_in_hand = any(c in counters or _env._resolve(c) in counters for c in true_hand)
        in_half = enemy & (units[:, 3] * _env.ARENA_HEIGHT < HALF)
        foes = [(float(u[2]) * _env.ARENA_WIDTH, float(u[3]) * _env.ARENA_HEIGHT, bool(u[6]))
                for u in units[in_half]]
        obs, reward, term, trunc, info = env.step(action)
        steps += 1
        done = term or trunc
        if info["played"] is not None:
            card, gx, gy = info["played"]
            x, y = (gx, gy) if me == 0 else (_env.ARENA_WIDTH - gx, _env.ARENA_HEIGHT - gy)
            spell = env._placement_kind(me, card) == "free"
            plays.append({"t": tick, "card": card, "x": int(x), "y": int(y), "spell": spell,
                          "threat": threat, "cost": int(battle._cost(card) or 0), "a": action,
                          "opp_est": round(opp_est, 2), "counter_in_hand": counter_in_hand,
                          "deck_has_counter": None, "foes": foes})
            if spell:
                spell_marks.append((tick, gx, gy))
            if card == "HogRider":
                hogs.append(elixir_before)
                if seen:
                    hog_known += 1
                    hog_out += int(out_of_hand)
        alive = {}
        for u in battle.units:
            if u.side == them and not u.dead and getattr(u, "card", None) in CASTERS:
                alive[u.id] = (u.entity.x, u.entity.y)
        casters_seen += len(set(alive) - set(casters_alive))
        for uid, (ux, uy) in casters_alive.items():
            if uid not in alive and any(
                    battle.tick - SPELL_KILL_WINDOW <= t <= battle.tick
                    and (sx - ux) ** 2 + (sy - uy) ** 2 <= SPELL_KILL_RADIUS ** 2
                    for t, sx, sy in spell_marks):
                caster_kills += 1
        casters_alive = alive
        if info["opponent_played"] is not None:
            ocard, ogx, ogy = info["opponent_played"]
            ocost = int(battle._cost(ocard) or 0)
            opp_spent += ocost
            ox, oy = (ogx, ogy) if me == 0 else (_env.ARENA_WIDTH - ogx, _env.ARENA_HEIGHT - ogy)
            opp_plays.append((tick, ocard, ox, oy, ocost))
        hp = sum(h for h, _ in env._tower_hp(them))
        if hp < prev_enemy_hp:
            dmg_ticks.append(battle.tick)
        prev_enemy_hp = hp
    for t0 in threat_onsets:
        if any(t0 <= p["t"] <= t0 + THREAT_WINDOW for p in plays):
            answered += 1
    defensive = [p for p in plays if p["threat"] and p["y"] < HALF]
    pushes = sum(1 for p in defensive
                 if any(p["t"] < t <= p["t"] + PUSH_WINDOW for t in dmg_ticks))
    troops = [p for p in plays if not p["spell"]]
    bridge = sum(1 for p in troops if p["y"] >= 13000
                 and min(abs(p["x"] - lx) for lx in LANES) <= 1500)
    spells = [p for p in plays if p["spell"]]
    on_tower = sum(1 for p in spells
                   if min((p["x"] - tx) ** 2 + (p["y"] - ty) ** 2 for tx, ty in ENEMY_TOWERS)
                   <= 2500 ** 2)
    pb = playbook_stats(plays, opp_plays, battle, them, counters)
    for p in plays:
        p.pop("foes", None)
    dealt = max0 - sum(h for h, _ in env._tower_hp(them))
    taken = my_max - sum(h for h, _ in env._tower_hp(me))
    rec = {"learner": row_name(str(learner)), "opponent": opponent, "seed": seed,
           "team": me, "outcome": info["outcome"] or 0, "crowns": list(info["crowns"]),
           "steps": steps, "ticks": battle.tick, "truncated": bool(trunc),
           "illegal": env.stats["illegal_actions"], "preempted": env.stats["opponent_preempted"],
           "spent": sum(p["cost"] for p in plays), "opp_spent": opp_spent,
           "leaked": battle.sides[me].wasted / 10000.0, "dealt": int(dealt), "taken": int(taken),
           "n_plays": len(plays), "threats": len(threat_onsets), "answered": answered,
           "defensive": len(defensive), "pushes": pushes, "troop_plays": len(troops),
           "bridge": bridge, "spells": len(spells), "spell_on_tower": on_tower,
           "could_play": could, "waited": waited, "hogs": len(hogs),
           "hog_elixir_sum": float(sum(hogs)), "hog_known": hog_known, "hog_out": hog_out,
           "casters": casters_seen, "caster_kills": caster_kills, **pb,
           "deck_names": list(info.get("deck_names") or [])}
    if record:
        rec["plays"] = plays
    return rec


def _lane(x):
    return 0 if x < _env.ARENA_WIDTH / 2 else 1


def playbook_stats(plays, opp_plays, battle, them, counters):
    """Counts for the playbook detectors (module docstring): ``pb_<name>`` hits and
    ``pb_<name>_n`` the plays they are a share of."""
    deck = [c.name if hasattr(c, "name") else c for c in getattr(battle.sides[them], "deck", [])]
    has_counter = any(str(c) in counters or _env._resolve(str(c)) in counters for c in deck)
    hogs = [p for p in plays if p["card"] == "HogRider"]
    out = {"pb_hog_n": len(hogs),
           "pb_hog_low_elixir": sum(p["opp_est"] <= 3.0 for p in hogs),
           "pb_hog_counter_out_true": sum(not p["counter_in_hand"] for p in hogs) if has_counter else 0,
           "pb_hog_counter_n": len(hogs) if has_counter else 0}
    punish = spirit = push = 0
    for h in hogs:
        if any(h["t"] - 60 <= t <= h["t"] and cost >= 6 and _lane(ox) != _lane(h["x"])
               for t, _c, ox, _oy, cost in opp_plays):
            punish += 1
        after = [p for p in plays if h["t"] < p["t"] <= h["t"] + 40]
        if any(p["card"] == "IceSpirits" for p in after):
            spirit += 1
        if any(p["card"] in ("Skeleton", "Skeletons", "IceSpirits") and _lane(p["x"]) == _lane(h["x"])
               and p["y"] < h["y"] + 500 for p in after):
            push += 1
    out.update(pb_hog_punish=punish, pb_hog_spirit=spirit, pb_pig_push=push)
    bridge = [p for p in plays if not p["spell"] and p["y"] >= 13000 and p["t"] >= 2400]
    out["pb_dual_lane_n"] = len(bridge)
    out["pb_dual_lane"] = sum(any(q["t"] - 100 <= p["t"] < q["t"] and _lane(q["x"]) != _lane(p["x"])
                                  for q in bridge) for p in bridge)
    cannons = [p for p in plays if p["card"] == "Cannon"]
    w2 = _env.ARENA_WIDTH / 2
    out["pb_cannon_n"] = len(cannons)
    out["pb_cannon_43"] = sum(min((p["x"] - (w2 + dx)) ** 2 for dx in (-2500, 2500))
                              + (p["y"] - 12000) ** 2 <= 1500 ** 2 for p in cannons)
    skel = [p for p in plays if p["card"] in ("Skeleton", "Skeletons")]
    out["pb_skel_n"] = len(skel)
    out["pb_skel_distract"] = sum(any((fx - p["x"]) ** 2 + (fy - p["y"]) ** 2 <= 2000 ** 2
                                      for fx, fy, _air in p["foes"]) for p in skel)
    musk = [p for p in plays if p["card"] == "Musketeer"]
    out["pb_musk_n"] = len(musk)
    out["pb_air_musk"] = sum(any(air for _x, _y, air in p["foes"]) for p in musk)
    return out


def row_name(learner):
    """The learner's name in curves.csv: a file's basename; ``mcts:<file>@B`` keeps the
    prefix and budget."""
    if learner.startswith("mcts:"):
        body, _, budget = learner[5:].partition("@")
        return "mcts:%s@%s" % (os.path.basename(body) or "default", budget or 64)
    return os.path.basename(learner)


def _task(args):
    learner, opponent, seed, team, kwargs, greedy = args
    return play_game(learner, opponent, seed, team, kwargs, greedy=greedy)


def aggregate(rows):
    def s(k):
        return float(np.sum([r[k] for r in rows]))
    n = len(rows)
    out = np.array([r["outcome"] for r in rows])
    agg = {"games": n, "win": float((out == 1).mean()), "draw": float((out == 0).mean()),
           "loss": float((out == -1).mean()),
           "crowns_for": float(np.mean([r["crowns"][0] for r in rows])),
           "crowns_against": float(np.mean([r["crowns"][1] for r in rows])),
           "ep_steps": float(np.mean([r["steps"] for r in rows])),
           "ep_ticks": float(np.mean([r["ticks"] for r in rows])),
           "spent": s("spent") / n, "opp_spent": s("opp_spent") / n, "leaked": s("leaked") / n,
           "dmg_per_elixir": s("dealt") / max(s("spent"), 1),
           "opp_dmg_per_elixir": s("taken") / max(s("opp_spent"), 1),
           "illegal": int(s("illegal")), "plays": s("n_plays") / n,
           "threat_response": s("answered") / max(s("threats"), 1),
           "def_play_frac": s("defensive") / max(s("n_plays"), 1),
           "bridge_frac": s("bridge") / max(s("troop_plays"), 1),
           "counter_push": s("pushes") / max(s("defensive"), 1),
           "spell_on_tower": s("spell_on_tower") / max(s("spells"), 1),
           "wait_frac": s("waited") / max(s("could_play"), 1),
           "plays_per_min": s("n_plays") / max(s("ticks") / (60.0 * _env.TICKS_PER_SECOND), 1e-9),
           "hog_plays": s("hogs") / n,
           "hog_elixir": s("hog_elixir_sum") / max(s("hogs"), 1),
           "hog_counter_out": s("hog_out") / max(s("hog_known"), 1),
           "caster_spell_kills": s("caster_kills") / max(s("casters"), 1),
           "pb_hog_low_elixir": s("pb_hog_low_elixir") / max(s("pb_hog_n"), 1),
           "pb_hog_punish": s("pb_hog_punish") / max(s("pb_hog_n"), 1),
           "pb_hog_counter_out_true": s("pb_hog_counter_out_true") / max(s("pb_hog_counter_n"), 1),
           "pb_hog_spirit": s("pb_hog_spirit") / max(s("pb_hog_n"), 1),
           "pb_pig_push": s("pb_pig_push") / max(s("pb_hog_n"), 1),
           "pb_dual_lane": s("pb_dual_lane") / max(s("pb_dual_lane_n"), 1),
           "pb_cannon_43": s("pb_cannon_43") / max(s("pb_cannon_n"), 1),
           "pb_skel_distract": s("pb_skel_distract") / max(s("pb_skel_n"), 1),
           "pb_air_musk": s("pb_air_musk") / max(s("pb_musk_n"), 1)}
    for team in (0, 1):
        sub = [r for r in rows if r["team"] == team]
        if sub:
            agg["win_team%d" % team] = float(np.mean([r["outcome"] == 1 for r in sub]))
    return agg


def replay_game(learner, opponent, seed, team, kwargs):
    """Re-run one game of ``games.jsonl`` exactly (same seed, side and sampling)."""
    return play_game(learner, opponent, seed, team, kwargs)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Evaluate PPO snapshots against scripted bots")
    ap.add_argument("learners", nargs="+",
                    help="snapshot .pt files, or a scripted learner (cycle, random, noop, or a "
                         "crsim.rl.bots name: defender, beatdown, chip, mixed)")
    ap.add_argument("--opponents", nargs="+", default=["random", "cycle"],
                    help="random, cycle, noop or a crsim.rl.bots name (beatdown, mixed, ...)")
    ap.add_argument("--games", type=int, default=200)
    ap.add_argument("--seed", type=int, default=20261201)
    ap.add_argument("--deck-pair", default="hog28_mirror")
    ap.add_argument("--level", type=int, default=11)
    ap.add_argument("--decks", default="fixed",
                    help="fixed (the --deck-pair) or a per-game deck mode: mixed, meta, random")
    ap.add_argument("--opponent-decks", default="",
                    help="the opponent's deck mode (meta, random, mixed); default --decks")
    ap.add_argument("--opponent-weighting", default="",
                    help="hog_counters: weight the opponent's meta draw towards Hog counters")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--out", required=True)
    ap.add_argument("--greedy", action="store_true",
                    help="a net plays its most likely action (row name gets ':greedy')")
    ap.add_argument("--skip-done", action="store_true",
                    help="skip (learner, opponent) rows already in curves.csv")
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    kwargs = env_kwargs(args.deck_pair, args.level, sample_decks=args.decks,
                        opponent_decks=args.opponent_decks,
                        opponent_weighting=args.opponent_weighting)
    curves = os.path.join(args.out, "curves.csv")
    done = set()
    if args.skip_done and os.path.exists(curves):
        with open(curves) as f:
            done = {(r["learner"], r["opponent"]) for r in csv.DictReader(f)}
    ctx = mp.get_context("spawn")
    with ctx.Pool(args.jobs, initializer=_init_worker) as pool:
        for learner in args.learners:
            meta = {"update": "", "global_step": "", "wall_s": ""}
            if learner.endswith(".pt"):
                import torch
                ck = torch.load(learner, map_location="cpu", weights_only=False)
                meta = {"update": ck.get("update"), "global_step": ck.get("global_step"),
                        "wall_s": ck.get("wall_s")}
            for opp in args.opponents:
                name = row_name(learner) + (":greedy" if args.greedy else "")
                if (name, opp) in done:
                    continue
                t0 = time.perf_counter()
                tasks = [(learner, opp, args.seed + g, g % 2, kwargs, args.greedy)
                         for g in range(args.games)]
                rows = pool.map(_task, tasks, chunksize=1)
                agg = aggregate(rows)
                row = {"learner": name, "opponent": opp, **meta, **agg,
                       "eval_s": round(time.perf_counter() - t0, 1)}
                new = not os.path.exists(curves)
                with open(curves, "a", newline="") as f:
                    w = csv.DictWriter(f, fieldnames=list(row))
                    if new:
                        w.writeheader()
                    w.writerow(row)
                with open(os.path.join(args.out, "games.jsonl"), "a") as f:
                    for r in rows:
                        f.write(json.dumps(r) + "\n")
                print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v)
                                  for k, v in row.items()}), flush=True)


if __name__ == "__main__":
    main()
