"""Behaviour cloning from the scripted bots: demonstrations and a warm start for PPO.

    cd src
    python -m crsim.rl.bc collect --teachers mixed,beatdown --games 600 --jobs 6 \
        --deck-pair hog26_mirror --level 11 --out ../runs/bc/demos.npz
    python -m crsim.rl.bc train ../runs/bc/demos.npz --head factored --device cuda \
        --out ../runs/bc/bc.pt

``ppo --bc-games N`` runs both steps itself before PPO.

**Demonstrations.** A teacher (``cycle`` or a ``crsim.rl.bots`` name) drives the
learner's seat of an ordinary ``CrsimEnv`` against an opponent drawn per game
from ``opponents``; every step records the learner-side packed observation
(``crsim.rl.obs.pack``: the same arrays PPO sees), the env's exact action mask
and the teacher's action. The teacher reads the same observation, mask and
``PolicyContext`` the learner gets, so its labels never use hidden state, and
it never picks a masked action (its plays are counted; illegal ones fail).
No-op steps far outnumber plays (a play every ~20 decisions), so only a
``noop_keep`` fraction of them is stored, with weight ``1 / noop_keep``: the
weighted loss is the full-data loss. Each stored step also carries the
discounted return of the env reward from that step (``gamma``), the value
head's warm-start target.

Game ``g`` uses seed ``seed + g``, teacher ``teachers[g % len]``, opponent
``opponents[(g // len(teachers)) % len]`` and the learner team ``g % 2``, so a
demo file is a pure function of its arguments.

**Training.** The weighted negative log-likelihood of the teacher's action under
the policy's masked distribution, plus ``vf_coef`` x the squared error of the
value head against the stored return. With the factored head the NLL splits into
the slot choice (no-op or which card) and the tile given the card. A held-out
fraction of the games (whole games, not steps) gives the validation accuracy.
"""

import argparse
import json
import multiprocessing as mp
import os
import time

import numpy as np

from crsim import env as _env
from crsim.rl import obs as _obs
from crsim.seeding import rng as _seeded_rng

DEFAULT_TEACHERS = ("mixed", "beatdown", "cycle")
DEFAULT_OPPONENTS = ("cycle", "random", "beatdown", "mixed", "defender", "chip")


def demo_game(teacher, opponent, seed, team, kwargs, gamma=0.995, noop_keep=0.2):
    """One teacher game; the stored rows (dict of arrays) and a summary."""
    from crsim.rl.evaluate import make_player
    opp = make_player(opponent)
    deck = getattr(opp, "deck", None)
    if deck:   # a counter bot brings its own deck (crsim.rl.experts.counters)
        kwargs = dict(kwargs)
        kwargs.pop("sampler", None)
        mine = (kwargs.get("decks") or (_env._battle.HOG_CYCLE_2_8,) * 2)[team]
        kwargs["decks"] = (mine, tuple(deck)) if team == 0 else (tuple(deck), mine)
    env = _env.CrsimEnv(opponent=opp, agent_team=team, **kwargs)
    obs, info = env.reset(seed=seed)
    bot = make_player(teacher)   # a bot name, "expert", or "mcts:<net>@budget"
    if hasattr(bot, "env"):
        bot.env = env
    bot.reset(int(seed) * 7919 + 17)
    ctx = env._contexts[env.agent_team]
    feats, cards, masks, actions, rewards = [], [], [], [], []
    done = False
    while not done:
        mask = obs["action_mask"]
        a = int(bot.act(obs, mask, ctx))
        if a and not mask[a]:
            raise RuntimeError("teacher %s picked masked action %d" % (teacher, a))
        f, c, m = _obs.pack(obs)
        feats.append(f)
        cards.append(c)
        masks.append(m)
        actions.append(a)
        obs, r, term, trunc, info = env.step(a)
        rewards.append(r)
        done = term or trunc
    n = len(actions)
    ret = np.zeros(n, np.float32)
    acc = 0.0
    for t in range(n - 1, -1, -1):
        acc = rewards[t] + gamma * acc
        ret[t] = acc
    actions = np.asarray(actions, np.int64)
    rng = _seeded_rng([int(seed), 0xBC])
    keep = (actions != 0) | (rng.random(n) < noop_keep)
    weight = np.where(actions != 0, 1.0, 1.0 / noop_keep).astype(np.float32)
    idx = np.flatnonzero(keep)
    rows = {"feat": np.stack(feats)[idx].astype(np.float16),
            "cards": np.stack(cards)[idx].astype(np.int16),
            "mask": np.packbits(np.stack(masks)[idx].astype(bool), axis=1),
            "action": actions[idx].astype(np.int16),
            "weight": weight[idx], "ret": ret[idx],
            "game": np.full(idx.size, seed, np.int64)}
    summary = {"teacher": teacher, "opponent": opponent, "seed": seed, "team": team,
               "outcome": int(info["outcome"] or 0), "steps": n,
               "plays": int((actions != 0).sum()), "stored": int(idx.size)}
    return rows, summary


def _task(job):
    return demo_game(*job)


def collect(teachers, opponents, games, kwargs, seed=0, jobs=4, gamma=0.995, noop_keep=0.2,
            log=print):
    """Demonstrations of ``games`` teacher games (see the module docstring)."""
    teachers, opponents = list(teachers), list(opponents)
    tasks = [(teachers[g % len(teachers)], opponents[(g // len(teachers)) % len(opponents)],
              seed + g, g % 2, kwargs, gamma, noop_keep) for g in range(games)]
    t0 = time.perf_counter()
    out, summaries = [], []
    if jobs <= 1:
        results = map(_task, tasks)
    else:
        pool = mp.get_context("spawn").Pool(jobs)
        results = pool.imap(_task, tasks, chunksize=1)
    try:
        for i, (rows, summary) in enumerate(results):
            out.append(rows)
            summaries.append(summary)
            if log and (i + 1) % max(1, games // 10) == 0:
                log("bc collect: %d/%d games, %.0f s" % (i + 1, games, time.perf_counter() - t0))
    finally:
        if jobs > 1:
            pool.close()
            pool.join()
    data = {k: np.concatenate([r[k] for r in out]) for k in out[0]}
    data["n_actions"] = np.array(masks_width(kwargs), np.int64)
    win = {}
    for s in summaries:
        win.setdefault(s["teacher"], []).append(s["outcome"] == 1)
    meta = {"games": games, "teachers": teachers, "opponents": opponents, "seed": seed,
            "gamma": gamma, "noop_keep": noop_keep, "rows": int(data["action"].size),
            "plays": int(sum(s["plays"] for s in summaries)),
            "steps": int(sum(s["steps"] for s in summaries)),
            "teacher_win": {k: float(np.mean(v)) for k, v in win.items()},
            # card ids in ``cards`` follow this vocabulary (it is sorted, so card data
            # changes reorder it)
            "vocab": list(_env.CARD_VOCAB),
            "wall_s": round(time.perf_counter() - t0, 1)}
    return data, meta


def masks_width(kwargs):
    probe = _env.CrsimEnv(**{k: v for k, v in kwargs.items() if k not in ("opponent", "sampler")})
    return probe.n_actions


def save(path, data, meta):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    np.savez(path, meta=np.array(json.dumps(meta)), **data)


def load(path):
    z = np.load(path)
    data = {k: z[k] for k in z.files if k != "meta"}
    return data, json.loads(str(z["meta"]))


#: Cards the real game deploys on the player's own half only (then they roll on); before
#: the 2026-12-02 rule fix the env mask allowed them anywhere.
OWN_HALF_ROLLERS = ("LogProjectileRolling", "Log", "BarbLog", "BarbLogProjectileRolling")


def own_half_filter(data, n_tiles=576, cols=18, rows=32, max_units=64, vocab=None):
    """Demos recorded under the old mask, made consistent with the own-half rule: the
    mask loses the enemy-half tiles (row >= rows / 2, learner's perspective) of every
    hand slot holding The Log or Barbarian Barrel, and rows whose action was such a
    play are dropped. Returns (data, dropped)."""
    if vocab is not None:
        ids = {i for i, name in enumerate(vocab) if name in OWN_HALF_ROLLERS}
    else:
        ids = {_env.card_index(c) for c in OWN_HALF_ROLLERS} - {0, 1}
    hand = data["cards"][:, max_units:max_units + 4].astype(np.int64)
    mask = np.unpackbits(data["mask"], axis=1)[:, :1 + 4 * n_tiles].astype(bool)
    enemy_half = (np.arange(n_tiles) // cols) >= rows // 2
    act = data["action"].astype(np.int64)
    slot = np.where(act > 0, (act - 1) // n_tiles, -1)
    tile = np.where(act > 0, (act - 1) % n_tiles, 0)
    bad = np.zeros(len(act), bool)
    for s in range(4):
        roller = np.isin(hand[:, s], list(ids))
        block = mask[:, 1 + s * n_tiles:1 + (s + 1) * n_tiles]
        block[np.ix_(roller, enemy_half)] = False
        mask[:, 1 + s * n_tiles:1 + (s + 1) * n_tiles] = block
        bad |= roller & (slot == s) & enemy_half[tile]
    keep = ~bad
    out = {k: (v[keep] if getattr(v, "ndim", 0) and len(v) == len(act) else v)
           for k, v in data.items()}
    out["mask"] = np.packbits(mask[keep], axis=1)
    return out, int(bad.sum())


class Demos:
    """Demo arrays as device tensors, with minibatch sampling (masks unpacked lazily)."""

    def __init__(self, data, device, idx=None):
        import torch
        idx = np.arange(data["action"].size) if idx is None else idx
        self.n_actions = int(data["n_actions"])
        self.device = device
        t = lambda a, dt: torch.as_tensor(a[idx], device=device).to(dt)  # noqa: E731
        self.feat = t(data["feat"], torch.float16)   # cast per batch: half the memory
        self.cards = t(data["cards"], torch.long)
        self.mask_bits = torch.as_tensor(data["mask"][idx], device=device)
        self.action = t(data["action"], torch.long)
        self.weight = t(data["weight"], torch.float32)
        self.ret = t(data["ret"], torch.float32)
        self.n = int(idx.size)
        self._bits = 2 ** torch.arange(7, -1, -1, device=device, dtype=torch.uint8)

    def mask(self, i):
        import torch
        bits = (self.mask_bits[i][..., None] & self._bits) != 0
        return bits.flatten(1)[:, :self.n_actions].to(torch.int8)

    def batch(self, i):
        return (self.feat[i].float(), self.cards[i], self.mask(i), self.action[i], self.weight[i],
                self.ret[i])

    def sample(self, size, generator=None):
        import torch
        i = torch.randint(self.n, (size,), device=self.device, generator=generator)
        return self.batch(i)


def bc_loss(model, batch, vf_coef=0.5):
    """(loss, stats) of one demo minibatch: weighted NLL + vf_coef * value MSE."""
    import torch
    feat, cards, mask, action, weight, ret = batch
    logits, v = model(feat, cards, mask)
    logp = torch.log_softmax(logits, -1)
    lp = logp.gather(-1, action[:, None]).squeeze(-1)
    nll = -(weight * lp).sum() / weight.sum()
    v_loss = ((v - ret) ** 2).mean()
    with torch.no_grad():
        pred = logits.argmax(-1)
        play = action != 0
        tiles = (logits.shape[-1] - 1) // _obs.SLOTS
        slot = lambda a: torch.where(a == 0, a, (a - 1) // tiles + 1)  # noqa: E731
        stats = {"nll": nll.item(), "v_mse": v_loss.item(),
                 # weighted accuracy of "no-op or which slot" (weights undo the no-op subsampling)
                 "slot_acc": float((weight * (slot(pred) == slot(action))).sum() / weight.sum()),
                 "play_slot_acc": float((slot(pred) == slot(action))[play].float().mean())
                 if play.any() else float("nan"),
                 "play_exact_acc": float((pred == action)[play].float().mean())
                 if play.any() else float("nan"),
                 # given that the teacher played: the policy's best play's card and exact tile
                 "play_card_acc": float((slot(logits[:, 1:].argmax(-1) + 1) == slot(action))[play]
                                        .float().mean()) if play.any() else float("nan"),
                 "play_tile_acc": float((logits[:, 1:].argmax(-1) + 1 == action)[play]
                                        .float().mean()) if play.any() else float("nan"),
                 "p_noop":float((weight * logp[:, 0].exp()).sum() / weight.sum())}
    return nll + vf_coef * v_loss, stats


def train_bc(model, data, device, epochs=10, batch=1024, lr=1e-3, val_frac=0.1, vf_coef=0.5,
             seed=0, log=print):
    """Pretrain ``model`` in place on demo arrays; returns the per-epoch history."""
    import torch
    games = np.unique(data["game"])
    rng = _seeded_rng(seed)
    val_games = set(rng.choice(games, max(1, int(len(games) * val_frac)), replace=False).tolist()) \
        if val_frac > 0 and len(games) > 1 else set()
    is_val = np.isin(data["game"], list(val_games))
    train = Demos(data, device, np.flatnonzero(~is_val))
    val = Demos(data, device, np.flatnonzero(is_val)) if is_val.any() else None
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    steps = max(1, train.n // batch)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs * steps)
    gen = torch.Generator(device=device).manual_seed(seed)
    history = []
    model.train()
    for ep in range(epochs):
        t0 = time.perf_counter()
        perm = torch.randperm(train.n, device=device, generator=gen)
        agg = []
        for s in range(steps):
            loss, st = bc_loss(model, train.batch(perm[s * batch:(s + 1) * batch]), vf_coef)
            opt.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            agg.append(st)
        row = {"epoch": ep + 1, **{"train_" + k: float(np.nanmean([a[k] for a in agg]))
                                   for k in agg[0]}}
        if val is not None:
            model.eval()
            vals = []
            with torch.no_grad():
                for s in range(0, val.n, batch):
                    i = torch.arange(s, min(s + batch, val.n), device=device)
                    vals.append(bc_loss(model, val.batch(i), vf_coef)[1])
            model.train()
            row.update({"val_" + k: float(np.nanmean([a[k] for a in vals])) for k in vals[0]})
        row["s"] = round(time.perf_counter() - t0, 1)
        history.append(row)
        if log:
            log("bc epoch " + " ".join("%s=%.4g" % (k, v) if isinstance(v, float) else
                                       "%s=%s" % (k, v) for k, v in row.items()))
    return history


def demo_kwargs(deck_pair="hog28_mirror", level=11, frame_skip=5, max_ticks=7200,
                sample_decks="fixed", opponent_decks=None, opponent_weighting=None):
    from crsim.rl.evaluate import env_kwargs
    return env_kwargs(deck_pair, level, frame_skip, max_ticks, sample_decks=sample_decks,
                      opponent_decks=opponent_decks, opponent_weighting=opponent_weighting)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Behaviour cloning from the scripted bots")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="play teacher games and store demonstrations")
    c.add_argument("--teachers", default=",".join(DEFAULT_TEACHERS))
    c.add_argument("--opponents", default=",".join(DEFAULT_OPPONENTS))
    c.add_argument("--games", type=int, default=300)
    c.add_argument("--seed", type=int, default=0)
    c.add_argument("--jobs", type=int, default=4)
    c.add_argument("--deck-pair", default="hog28_mirror")
    c.add_argument("--level", type=int, default=11)
    c.add_argument("--decks", default="fixed", help="per-game deck mode (mixed, meta, random)")
    c.add_argument("--opponent-decks", default="", help="the opponent's deck mode (e.g. meta)")
    c.add_argument("--opponent-weighting", default="", help="hog_counters or uniform")
    c.add_argument("--noop-keep", type=float, default=0.2)
    c.add_argument("--out", required=True)
    t = sub.add_parser("train", help="pretrain a policy on demonstrations")
    t.add_argument("demos", nargs="+")
    t.add_argument("--head", default="factored")
    t.add_argument("--hidden", type=int, default=256)
    t.add_argument("--epochs", type=int, default=10)
    t.add_argument("--batch", type=int, default=1024)
    t.add_argument("--lr", type=float, default=1e-3)
    t.add_argument("--vf-coef", type=float, default=0.5)
    t.add_argument("--device", default="auto")
    t.add_argument("--seed", type=int, default=0)
    t.add_argument("--out", required=True)
    t.add_argument("--no-own-half-filter", action="store_true",
                   help="keep Log / Barbarian Barrel plays in the enemy half (demos from "
                        "before the own-half rule are filtered by default)")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        kw = demo_kwargs(args.deck_pair, args.level, sample_decks=args.decks,
                         opponent_decks=args.opponent_decks,
                         opponent_weighting=args.opponent_weighting)
        data, meta = collect(args.teachers.split(","), args.opponents.split(","), args.games, kw,
                             seed=args.seed, jobs=args.jobs, noop_keep=args.noop_keep)
        save(args.out, data, meta)
        print(json.dumps(meta))
        return meta
    import torch
    from crsim.rl.policy import ActorCritic
    loaded = [load(p) for p in args.demos]
    vocabs = {tuple(m.get("vocab") or ()) for _, m in loaded}
    if len(vocabs) > 1 or (vocabs and next(iter(vocabs)) and
                           list(next(iter(vocabs))) != list(_env.CARD_VOCAB)):
        raise SystemExit("demos were recorded with another card vocabulary; re-collect them")
    datas = [d for d, _ in loaded]
    data = {k: np.concatenate([d[k] for d in datas]) if datas[0][k].ndim else datas[0][k]
            for k in datas[0]}
    if not args.no_own_half_filter:
        data, dropped = own_half_filter(data)
        print("bc: own-half rule: dropped %d enemy-half Log/Barrel plays" % dropped)
    device = torch.device(args.device if args.device != "auto"
                          else ("cuda" if torch.cuda.is_available() else "cpu"))
    torch.manual_seed(args.seed)
    model = ActorCritic(int(data["n_actions"]), hidden=args.hidden, head=args.head).to(device)
    hist = train_bc(model, data, device, epochs=args.epochs, batch=args.batch, lr=args.lr,
                    vf_coef=args.vf_coef, seed=args.seed)
    from crsim.rl.ppo import save_weights
    save_weights(args.out, model, {"bc_history": hist, "demos": args.demos})
    return hist


if __name__ == "__main__":
    main()
