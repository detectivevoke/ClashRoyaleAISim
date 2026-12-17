"""AlphaZero-style training around the policy-value net.

Pieces (the search itself, PUCT over pruned candidate plays with the engine
fork, is ``crsim.rl.search``, owned by the teacher work):

- :class:`NetEvaluator`: the search's pluggable evaluator,
  ``evaluate(batch) -> [(priors, value)]`` for ``batch = [(obs, candidates)]``:
  ``obs`` is the acting team's env dict observation, ``candidates`` flat action
  ids of the env's ``Discrete(2305)`` (0 = wait). ``priors`` is the net's joint
  ``p(card) * p(tile | card)`` restricted to the candidates and renormalised
  (floor 1e-6); ``value`` the value head clipped to [-1, 1], the expected final
  result from the acting team's view. One call is one batched forward.
- :class:`InferenceServer` / :class:`RemoteEvaluator`: many actor processes on
  one machine share one model on the GPU (cuda:0). The server batches whatever
  requests are waiting (up to ``max_batch``) into one forward.
- Replay shards: an actor writes ``.npz`` shards of
  ``(feat, cards, mask, cand, visits, z, tower_diff)`` per decision (the root
  candidates and their visit counts, the game's final result from the acting
  team's view, and the final crown-tower HP difference). :class:`ReplayBuffer`
  reads the newest ``capacity`` samples of a directory; shards from the nodes
  arrive by scp into the same directory.
- :func:`train_step`: cross-entropy of the net's joint distribution to the
  visit distribution (zero outside the candidates), value MSE to
  ``z + tower_coef * tower_diff`` clipped to [-1, 1], L2 by AdamW weight decay.
"""

import glob
import os
import queue as _queue

import numpy as np

from crsim.rl import obs as _obs

PRIOR_FLOOR = 1e-6


# -- evaluation -----------------------------------------------------------------------

def _priors_values(model, feat, cards, mask, cands, device):
    """Batched forward; ``cands`` a list of int arrays. Returns [(priors, value)]."""
    import torch
    with torch.no_grad():
        logp, v = model(torch.as_tensor(feat, device=device), torch.as_tensor(cards, device=device),
                        torch.as_tensor(mask, device=device))
        logp = logp.float().cpu().numpy()
        v = v.clamp(-1.0, 1.0).float().cpu().numpy()
    out = []
    for i, c in enumerate(cands):
        c = np.asarray(c, dtype=np.int64)
        if c.size == 0:
            out.append((np.zeros(0, np.float32), float(v[i])))
            continue
        lp = logp[i, c]
        p = np.exp(lp - lp.max())
        p = np.maximum(p / p.sum(), PRIOR_FLOOR)
        out.append(((p / p.sum()).astype(np.float32), float(v[i])))
    return out


def _pack_batch(batch):
    feats, cards, masks, cands = [], [], [], []
    for obs, cand in batch:
        if isinstance(obs, dict):
            f, c, m = _obs.pack(obs)
        else:
            f, c, m = obs
        cand = np.asarray(cand, dtype=np.int64)
        if cand.size and not m[cand].all():
            raise ValueError("a candidate action is illegal under the obs mask: %s"
                             % cand[~m[cand].astype(bool)])
        feats.append(f)
        cards.append(c)
        masks.append(m)
        cands.append(cand)
    return np.stack(feats), np.stack(cards), np.stack(masks), cands


class NetEvaluator:
    """The net as the search's evaluator, in this process (CPU or GPU)."""

    def __init__(self, model, device="cpu"):
        self.model = model.eval()
        self.device = device
        self.calls = 0
        self.rows = 0

    @classmethod
    def from_path(cls, path, device="cpu"):
        from crsim.rl.ppo import load_policy
        import torch
        torch.set_num_threads(1)
        return cls(load_policy(path, device), device)

    def evaluate(self, batch):
        if not batch:
            return []
        feat, cards, mask, cands = _pack_batch(batch)
        self.calls += 1
        self.rows += len(batch)
        return _priors_values(self.model, feat, cards, mask, cands, self.device)

    __call__ = evaluate


# -- one model on the GPU, many actor processes ---------------------------------------

def _server_main(path, device, requests, replies, max_batch, ready):
    import torch
    from crsim.rl.ppo import load_policy
    torch.set_num_threads(1)
    model = load_policy(path, device)
    mtime = os.path.getmtime(path)
    ready.set()
    while True:
        item = requests.get()
        if item is None:
            break
        items = [item]
        while len(items) < max_batch:
            try:
                nxt = requests.get_nowait()
            except _queue.Empty:
                break
            if nxt is None:
                requests.put(None)
                break
            items.append(nxt)
        if os.path.exists(path) and os.path.getmtime(path) != mtime:
            # A new checkpoint at the same path: reload between batches.
            try:
                model = load_policy(path, device)
                mtime = os.path.getmtime(path)
            except Exception:   # mid-write: keep the old weights this round
                pass
        feats, cards, masks, cands, owners = [], [], [], [], []
        for actor, req, f, c, m, cand in items:
            for j in range(len(cand)):
                feats.append(f[j])
                cards.append(c[j])
                masks.append(m[j])
                cands.append(cand[j])
                owners.append((actor, req))
        res = _priors_values(model, np.stack(feats), np.stack(cards), np.stack(masks), cands,
                             device)
        by = {}
        for (actor, req), r in zip(owners, res):
            by.setdefault((actor, req), []).append(r)
        for (actor, req), rs in by.items():
            replies[actor].put((req, rs))


class InferenceServer:
    """A process holding the net on ``device``; ``client(i)`` gives actor ``i`` an
    evaluator. The model reloads when the file at ``path`` changes."""

    def __init__(self, path, n_actors, device="cuda", max_batch=512, ctx=None):
        import multiprocessing as mp
        ctx = ctx or mp.get_context("spawn")
        self.requests = ctx.Queue()
        self.replies = [ctx.Queue() for _ in range(n_actors)]
        ready = ctx.Event()
        self.proc = ctx.Process(target=_server_main, daemon=True,
                                args=(path, device, self.requests, self.replies, max_batch, ready))
        self.proc.start()
        ready.wait(300)

    def client(self, actor):
        return RemoteEvaluator(self.requests, self.replies[actor], actor)

    def close(self):
        self.requests.put(None)
        self.proc.join(10)
        if self.proc.is_alive():
            self.proc.terminate()


class RemoteEvaluator:
    """Picklable client of an :class:`InferenceServer` (pass it to an actor process)."""

    def __init__(self, requests, reply, actor):
        self.requests, self.reply, self.actor = requests, reply, actor
        self.req = 0

    def evaluate(self, batch):
        if not batch:
            return []
        feat, cards, mask, cands = _pack_batch(batch)
        self.req += 1
        self.requests.put((self.actor, self.req, feat, cards, mask, cands))
        while True:
            req, rs = self.reply.get()
            if req == self.req:
                return rs

    __call__ = evaluate


# -- replay ---------------------------------------------------------------------------

class ShardWriter:
    """Collects decisions of one game; ``finish`` stamps the outcome and appends them
    to the actor's current shard, written every ``flush_every`` decisions."""

    def __init__(self, out_dir, tag, flush_every=4096):
        os.makedirs(out_dir, exist_ok=True)
        self.out_dir, self.tag, self.flush_every = out_dir, tag, flush_every
        self.rows, self.game = [], []
        # Continue the numbering of this tag's shards (a restarted actor never overwrites).
        self.n_shards = len(glob.glob(os.path.join(out_dir, tag + "_*.npz")))

    def add(self, obs, cand, visits, team, q=float("nan")):
        """``q``: the search's root value for ``team`` (a bootstrapped value target)."""
        f, c, m = _obs.pack(obs) if isinstance(obs, dict) else obs
        self.game.append((f.astype(np.float16), c.astype(np.int16), np.packbits(m.astype(bool)),
                          np.asarray(cand, np.int16), np.asarray(visits, np.float32), int(team),
                          float(q)))

    def finish(self, winner, tower_diff_team0):
        """``winner`` 0/1/None; ``tower_diff_team0`` team 0's crown-tower HP fraction sum
        minus team 1's at the end (each side's view is the sign flip)."""
        for f, c, m, cand, vis, team, q in self.game:
            z = 0.0 if winner is None else (1.0 if winner == team else -1.0)
            td = tower_diff_team0 if team == 0 else -tower_diff_team0
            self.rows.append((f, c, m, cand, vis, z, td, q))
        self.game = []
        if len(self.rows) >= self.flush_every:
            self.flush()

    def flush(self):
        if not self.rows:
            return None
        k = max(len(r[3]) for r in self.rows)
        n = len(self.rows)
        cand = np.full((n, k), -1, np.int16)
        vis = np.zeros((n, k), np.float32)
        for i, r in enumerate(self.rows):
            cand[i, :len(r[3])] = r[3]
            vis[i, :len(r[4])] = r[4]
        path = os.path.join(self.out_dir, "%s_%05d.npz" % (self.tag, self.n_shards))
        tmp = path + ".tmp.npz"
        np.savez(tmp, feat=np.stack([r[0] for r in self.rows]), cards=np.stack([r[1] for r in self.rows]),
                 mask=np.stack([r[2] for r in self.rows]), cand=cand, visits=vis,
                 z=np.array([r[5] for r in self.rows], np.float32),
                 tower_diff=np.array([r[6] for r in self.rows], np.float32),
                 q=np.array([r[7] for r in self.rows], np.float32))
        os.replace(tmp, path)
        self.rows = []
        self.n_shards += 1
        return path


# The packed feat layout (crsim.rl.obs.pack): units (64 x 11, x in column 2 as x/width,
# column 0 "present"), then towers (6 x 3: own left/right/king, enemy left/right/king).
_UNITS, _UNIT_F, _UNIT_X = 64, 11, 2
_TOWER0, _TOWER_F = 64 * 11, 3
_COLS = 18


def mirror_lr(feat, mask, cand, n_actions=2305, cols=_COLS):
    """The left<->right mirror of packed decisions: unit x -> 1 - x (present units only),
    the left and right towers swapped on both sides, and every action's tile column
    flipped (action 1 + slot * n_tiles + row * cols + col). The arena, the bridges and
    the deploy mask are mirror-symmetric, so a mirrored decision is a legal one."""
    feat, mask, cand = feat.copy(), mask.copy(), cand.copy()
    units = feat[:, :_UNITS * _UNIT_F].reshape(len(feat), _UNITS, _UNIT_F)
    present = units[:, :, 0] > 0
    units[:, :, _UNIT_X] = np.where(present, 1.0 - units[:, :, _UNIT_X], units[:, :, _UNIT_X])
    feat[:, :_UNITS * _UNIT_F] = units.reshape(len(feat), -1)
    towers = feat[:, _TOWER0:_TOWER0 + 6 * _TOWER_F].reshape(len(feat), 6, _TOWER_F).copy()
    towers = towers[:, [1, 0, 2, 4, 3, 5]]
    feat[:, _TOWER0:_TOWER0 + 6 * _TOWER_F] = towers.reshape(len(feat), -1)
    n_tiles = (n_actions - 1) // 4
    rows = n_tiles // cols
    body = mask[:, 1:].reshape(len(mask), 4, rows, cols)[:, :, :, ::-1]
    mask[:, 1:] = body.reshape(len(mask), -1)
    act = cand > 0
    slot, tile = np.divmod(cand - 1, n_tiles)
    row, col = np.divmod(tile, cols)
    cand = np.where(act, 1 + slot * n_tiles + row * cols + (cols - 1 - col), cand)
    return feat, mask, cand


class ReplayBuffer:
    """The newest ``capacity`` decisions of the shards in ``directory``."""

    def __init__(self, directory, capacity=500_000, n_actions=2305):
        self.directory, self.capacity, self.n_actions = directory, capacity, n_actions
        self.loaded = {}
        self.data = None

    def refresh(self):
        paths = sorted(glob.glob(os.path.join(self.directory, "*.npz")), key=os.path.getmtime)
        paths = [p for p in paths if not p.endswith(".tmp.npz")]
        for p in paths:
            if p not in self.loaded:
                try:
                    z = np.load(p)
                    self.loaded[p] = {k: z[k] for k in z.files}
                except Exception:   # a partial copy: next refresh
                    continue
        total, keep = 0, []
        for p in reversed(list(self.loaded)):
            keep.append(p)
            total += len(self.loaded[p]["z"])
            if total >= self.capacity:
                break
        for p in list(self.loaded):
            if p not in keep:
                del self.loaded[p]
        shards = [self.loaded[p] for p in reversed(keep)]
        if not shards:
            self.data = None
            return 0
        k = max(s["cand"].shape[1] for s in shards)
        def pad(a, fill):
            if a.shape[1] == k:
                return a
            out = np.full((a.shape[0], k), fill, a.dtype)
            out[:, :a.shape[1]] = a
            return out
        self.data = {
            "feat": np.concatenate([s["feat"] for s in shards])[-self.capacity:],
            "cards": np.concatenate([s["cards"] for s in shards])[-self.capacity:],
            "mask": np.concatenate([s["mask"] for s in shards])[-self.capacity:],
            "cand": np.concatenate([pad(s["cand"], -1) for s in shards])[-self.capacity:],
            "visits": np.concatenate([pad(s["visits"], 0.0) for s in shards])[-self.capacity:],
            "z": np.concatenate([s["z"] for s in shards])[-self.capacity:],
            "tower_diff": np.concatenate([s["tower_diff"] for s in shards])[-self.capacity:],
            # Older shards carry no search value: NaN means "use the outcome target".
            "q": np.concatenate([s["q"] if "q" in s else np.full(len(s["z"]), np.nan, np.float32)
                                 for s in shards])[-self.capacity:],
        }
        return len(self.data["z"])

    def __len__(self):
        return 0 if self.data is None else len(self.data["z"])

    def sample(self, size, rng, device, mirror=0.0):
        """A random batch; with ``mirror`` > 0 that share of it is flipped left<->right
        (the arena is symmetric): unit x, the left/right towers and the action tiles."""
        import torch
        i = rng.integers(len(self), size=size)
        d = self.data
        mask = np.unpackbits(d["mask"][i], axis=1)[:, :self.n_actions].astype(np.int8)
        if mirror > 0:
            flip = rng.random(size) < mirror
            if flip.any():
                feat = d["feat"][i].astype(np.float32)
                cand = d["cand"][i].astype(np.int64)
                feat[flip], mask[flip], cand[flip] = mirror_lr(feat[flip], mask[flip], cand[flip],
                                                               self.n_actions)
                return self._tensors(feat, d["cards"][i], mask, cand, d["visits"][i], d["z"][i],
                                     d["tower_diff"][i], d["q"][i], device)
        return self._tensors(d["feat"][i].astype(np.float32), d["cards"][i], mask, d["cand"][i],
                             d["visits"][i], d["z"][i], d["tower_diff"][i], d["q"][i], device)

    @staticmethod
    def _tensors(feat, cards, mask, cand, visits, z, td, q, device):
        import torch
        t = lambda a, dt: torch.as_tensor(a, device=device).to(dt)  # noqa: E731
        return (t(feat, torch.float32), t(cards.astype(np.int64), torch.long), t(mask, torch.int8),
                t(cand.astype(np.int64), torch.long), t(visits, torch.float32), t(z, torch.float32),
                t(td, torch.float32), t(q, torch.float32))


def train_step(model, opt, batch, tower_coef=0.25, value_coef=1.0, q_coef=0.0):
    """One gradient step: CE(visits, net) + value_coef * MSE(v, target). The value target
    is the outcome plus ``tower_coef`` x the final tower-HP difference, mixed with the
    search's root value ``q`` by ``q_coef`` where a decision recorded it. Returns stats."""
    import torch
    feat, cards, mask, cand, visits, z, td = batch[:7]
    q = batch[7] if len(batch) > 7 else None
    logp, v = model(feat, cards, mask)
    valid = cand >= 0
    pi = visits * valid
    pi = pi / pi.sum(-1, keepdim=True).clamp(min=1e-8)
    lp = logp.gather(-1, cand.clamp(min=0)) * valid
    ce = -(pi * lp).sum(-1).mean()
    target = (z + tower_coef * td).clamp(-1.0, 1.0)
    if q is not None and q_coef > 0:
        mixed = ((1.0 - q_coef) * target + q_coef * q.clamp(-1.0, 1.0))
        target = torch.where(torch.isnan(q), target, mixed)
    v_loss = ((v - target) ** 2).mean()
    loss = ce + value_coef * v_loss
    opt.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    opt.step()
    with torch.no_grad():
        top = (lp.masked_fill(~valid, -1e9).argmax(-1) == pi.argmax(-1)).float().mean()
    return {"ce": ce.item(), "v_mse": v_loss.item(), "top1": top.item()}
