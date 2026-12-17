"""PPO learner and inference throughput on CPU vs GPU (no env in the loop).

    cd src
    ..\\vision\\.venv\\Scripts\\python.exe -m crsim.rl.learner_bench --devices cpu cuda --batch 1536

Builds a batch of real packed observations (masked-random play of the
``--deck-pair``, so the masks and unit lists are realistic), then times:

- ``learner_samples_per_s``: the PPO update exactly as ``ppo.train`` runs it
  (``--epochs`` x ``--minibatches`` of forward, clipped loss, backward, grad clip,
  Adam), in (sample x epoch) gradient passes per second;
- ``update_s``: wall seconds of one whole update of ``--batch`` samples;
- ``act_ms``: one ``ActorCritic.act`` on ``--act-rows`` rows (the learner's and
  the self-play opponents' rows of a vector step), host arrays in, actions out.

CPU uses ``--torch-threads`` (1, as in training: the env workers own the cores).
"""

import argparse
import json
import time

import numpy as np
import torch

from crsim import env as _env
from crsim.rl import obs as _obs
from crsim.rl.policy import ActorCritic, to_tensors
from crsim.rl.ppo import decks_from
from crsim.seeding import rng as _seeded_rng


def sample_batch(n, decks="hog26_mirror", seed=0):
    env = _env.CrsimEnv(decks=decks_from(decks), opponent="random", agent_team="random")
    rng = _seeded_rng(seed)
    obs, _ = env.reset(seed=seed)
    rows = []
    while len(rows) < n:
        rows.append(_obs.pack(obs))
        legal = np.flatnonzero(obs["action_mask"])
        a = 0 if rng.random() < 0.8 else int(legal[rng.integers(legal.size)])
        obs, _, term, trunc, _ = env.step(a)
        if term or trunc:
            obs, _ = env.reset()
    feat, cards, mask = (np.stack([r[i] for r in rows]) for i in range(3))
    return feat, cards, mask, env.n_actions, env.max_units


def bench(device, feat, cards, mask, n_actions, max_units, epochs=4, minibatches=4,
          repeats=3, act_rows=20):
    device = torch.device(device)
    torch.manual_seed(0)
    model = ActorCritic(n_actions, max_units, noop_bias=7.0).to(device)
    optim = torch.optim.Adam(model.parameters(), lr=2.5e-4, eps=1e-5)
    bf, bc, bm = to_tensors(feat, cards, mask, device)
    b = bf.shape[0]
    with torch.no_grad():
        ba, blp, bval = model.act(bf, bc, bm)
    badv = torch.randn(b, device=device)
    bret = bval + badv

    def update():
        mb = max(1, b // minibatches)
        for _ in range(epochs):
            perm = torch.randperm(b, device=device)
            for s in range(0, b, mb):
                idx = perm[s:s + mb]
                logits, v = model(bf[idx], bc[idx], bm[idx])
                logp_all = torch.log_softmax(logits, -1)
                newlogp = logp_all.gather(-1, ba[idx, None]).squeeze(-1)
                entropy = -(logp_all.exp() * logp_all.masked_fill(bm[idx] == 0, 0.0)).sum(-1).mean()
                ratio = (newlogp - blp[idx]).exp()
                a = badv[idx]
                a = (a - a.mean()) / (a.std() + 1e-8)
                pg = torch.max(-a * ratio, -a * ratio.clamp(0.8, 1.2)).mean()
                loss = pg + 0.5 * 0.5 * ((v - bret[idx]) ** 2).mean() - 0.01 * entropy
                optim.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 0.5)
                optim.step()
                pg.item()  # ppo.train reads the losses every minibatch
        if device.type == "cuda":
            torch.cuda.synchronize()

    update()  # warm-up (cuDNN / allocator)
    t0 = time.perf_counter()
    for _ in range(repeats):
        update()
    upd = (time.perf_counter() - t0) / repeats

    f, c, m = feat[:act_rows], cards[:act_rows], mask[:act_rows]
    for _ in range(3):
        model.act(*to_tensors(f, c, m, device))[0].cpu()
    t0 = time.perf_counter()
    k = 50
    for _ in range(k):
        model.act(*to_tensors(f, c, m, device))[0].cpu().numpy()
    act_ms = 1000 * (time.perf_counter() - t0) / k
    return {"device": str(device), "batch": b, "update_s": round(upd, 3),
            "learner_samples_per_s": round(epochs * b / upd, 1), "act_rows": act_rows,
            "act_ms": round(act_ms, 2)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--devices", nargs="+", default=["cpu", "cuda"])
    ap.add_argument("--batch", type=int, default=1536)
    ap.add_argument("--deck-pair", default="hog26_mirror")
    ap.add_argument("--torch-threads", type=int, default=1)
    ap.add_argument("--act-rows", type=int, default=20)
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    torch.set_num_threads(args.torch_threads)
    data = sample_batch(args.batch, args.deck_pair)
    rows = []
    for d in args.devices:
        if d.startswith("cuda") and not torch.cuda.is_available():
            continue
        rows.append(bench(d, *data, act_rows=args.act_rows))
        print(json.dumps(rows[-1]), flush=True)
    if args.json:
        with open(args.json, "w") as f:
            json.dump(rows, f, indent=2)
    return rows


if __name__ == "__main__":
    main()
