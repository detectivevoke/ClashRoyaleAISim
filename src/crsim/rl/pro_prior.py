"""What strong ladder players do, as counts (``rl/data/pro_counts.json``, tools/pro_guess.py):
the prior of the simulated opponent ``opponent=pro`` before it has shown its own habits.

``unseen(seen)``            {card: chance that it is in the deck}, for cards not seen yet
``sample_deck(seen, rng)``  a whole deck that fits the seen cards
``answer_rate(ours, k)``    how often ``k`` is the first reply to ``ours`` when it is in hand
``quiet_rate(k)``           how often ``k`` is the card played, when in hand and nothing is going on

Nothing is trained. Decks seen in few games are not in the list, so a deck that misses one or two
seen cards still counts, at a discount.
"""

import json
import os

import numpy as np

from crsim.rl import search as S

_D = None
MISS = 0.02                        # what a deck is worth for each seen card it lacks


class _Counts:
    def __init__(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pro_counts.json")
        with open(path, encoding="utf8") as f:
            doc = json.load(f)
        self.cards = sorted({c for cards, _ in doc["decks"] for c in cards} | set(doc["quiet"]))
        self.at = {c: i for i, c in enumerate(self.cards)}
        self.has = np.zeros((len(doc["decks"]), len(self.cards)), dtype=np.float32)
        for i, (cards, _) in enumerate(doc["decks"]):
            self.has[i, [self.at[c] for c in cards]] = 1.0
        self.games = np.array([n for _, n in doc["decks"]], dtype=float)
        self.blind = {}
        self.answers, self.quiet, self.place = doc["answers"], doc["quiet"], doc["place"]


def counts():
    global _D
    if _D is None:
        _D = _Counts()
    return _D


def _games(d):
    """Games per deck, without those an evaluation hides (``search.forget_deck``)."""
    hide = getattr(S._DECKS, "without", None)
    if hide is None:
        return d.games
    if hide not in d.blind:
        keys, shared = hide
        near = d.has[:, [d.at[c] for c in keys if c in d.at]].sum(1) >= shared
        d.blind = {hide: np.where(near, 0.0, d.games)}
    return d.blind[hide]


def _weights(seen):
    d = counts()
    known = [d.at[c] for c in seen if c in d.at]
    missing = len(known) - d.has[:, known].sum(1)
    w = _games(d) * MISS ** missing
    return w / w.sum()


def unseen(seen):
    d = counts()
    p = _weights(seen) @ d.has
    return {c: float(p[i]) for i, c in enumerate(d.cards) if c not in seen and p[i] > 0}


def sample_deck(seen, rng):
    """``seen`` plus 8 - len(seen) other cards, together in a real deck where possible."""
    d = counts()
    out = list(seen)[:8]
    odds = None
    pick = int(rng.choice(len(d.games), p=_weights(seen)))
    rest = [c for i, c in enumerate(d.cards) if d.has[pick, i] and c not in out]
    if len(rest) > 8 - len(out):                        # the deck lacks a seen card: drop the unlikely
        odds = unseen(seen)
        keys = {c: odds.get(c, 1e-9) * float(rng.exponential()) for c in rest}
        rest = sorted(rest, key=lambda c: -keys[c])
    return out + rest[:8 - len(out)]


def unseen_known(seen):
    """The same from the deck list ``search.infer_decks`` uses, as ``search.OpponentModel`` does."""
    need = 8 - len(seen)
    decks = S.infer_decks(seen)
    pool = {k: n for k, n in S._POOL.items() if k not in seen}
    total = float(sum(pool.values()))
    if not decks:
        return {k: min(need * n / total, 1.0) for k, n in pool.items()}
    out = {}
    for _, p, keys in decks:
        for k in keys:
            if k not in seen:
                out[k] = out.get(k, 0.0) + p
    return out


def answer_rate(ours, k):
    n, held = counts().answers.get(ours, {}).get(k, (0, 0))
    return (n + 2.0) / (held + 40.0)


def quiet_rate(k):
    n, held = counts().quiet.get(k, (0, 0))
    return (n + 5.0) / (held + 40.0)
