"""What each card does to a tower after a short look ends, for every card in the pro replays.

    python tools/card_horizon.py [--look 60] [--procs 4] [--out runs/decision/card_horizon.json]

Each card is played alone, unanswered, on its most common placements in the replays
(data/pro_counts.json). ``seen`` is the tower damage inside the look, ``later`` what follows it,
``score`` what the lookahead's score books at the end of the look against us, in elixir, and
``missed`` the later damage in the same unit (a tower is 12, its crown 6) less the units' worth
already booked. A large ``missed`` is a card the look undervalues. Cards that need company (a
tank, a spell) look harmless here: this finds what is dangerous alone.
"""

import argparse
import json
import multiprocessing as mp
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from crsim.env import CrsimEnv
from crsim.rl import search as S

HOG = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeletons", "Fireball", "Log")
FILL = ("Knight", "Archer", "Skeletons", "IceSpirits", "Fireball", "Log", "Musketeer", "Cannon", "Giant")


def hp(b):
    out = [0, 0]
    for u in b.units:
        if u.side == 0 and u.kind in ("princess", "king") and u.hp is not None and not u.dead:
            out[u.kind == "king"] += u.hp.hit_points
    return sum(out)


def one(job):
    card, tile, share, look = job
    deck = (card,) + tuple(c for c in FILL if c != card)[:7]
    try:
        for seed in range(1, 60):
            env = CrsimEnv(decks=(HOG, deck))
            env.reset(seed=seed)
            if card in env.bridge.get_hand(1):
                break
        b = env.bridge.battle
        for _ in range(95):
            b.step()
        x, y = (int(v) for v in tile.split(","))
        b.sides[1].elixir = 100000
        base, before = S.score_state(b, 0), hp(b)
        if not b.play_card(1, card, (17 - x) * 1000 + 500, (31 - y) * 1000 + 500):
            return {"card": card, "tile": tile, "error": "refused"}
        at = {}
        for t in range(1, 1001):
            b.step()
            if t in (look, 120, 200, 400, 1000):
                at[t] = before - hp(b)
            if t == look:
                end = S.score_state(b, 0)
                units = end["units"][1] - base["units"][1]
                crowns = b.crowns(1)
            if b.game_over:
                break
        total = max(at.values())
        crown = 6.0 * (b.crowns(1) - crowns)
        seen = at[look]
        later = total - seen
        return {"card": card, "tile": tile, "share": share, "seen": seen, "later": later, "at": at,
                "units": round(units, 1), "missed": round(12.0 * later / 3052 + crown - units, 1)}
    except Exception as e:
        return {"card": card, "tile": tile, "error": repr(e)[:160]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--look", type=int, default=60)
    ap.add_argument("--procs", type=int, default=4)
    ap.add_argument("--places", type=int, default=3)
    ap.add_argument("--out", default="runs/decision/card_horizon.json")
    a = ap.parse_args()
    with open(os.path.join(os.path.dirname(S.__file__), "data", "pro_counts.json"), encoding="utf8") as f:
        place = json.load(f)["place"]
    jobs = [(c, t, round(n / sum(p.values()), 2), a.look) for c, p in sorted(place.items())
            for t, n in sorted(p.items(), key=lambda q: -q[1])[:a.places]]
    with mp.get_context("spawn").Pool(a.procs) as pool:
        rows = pool.map(one, jobs, chunksize=4)
    with open(a.out, "w", encoding="utf8") as f:
        json.dump(rows, f, indent=0)
    good = {}
    for r in rows:
        if "error" not in r and (r["card"] not in good or r["missed"] > good[r["card"]]["missed"]):
            good[r["card"]] = r
    print("%d cards, %d simulated" % (len(place), len(good)))
    print("%-22s %6s %6s %6s %6s %7s" % ("card", "place", "seen", "later", "booked", "missed"))
    for r in sorted(good.values(), key=lambda r: -r["missed"]):
        print("%-22s %6s %6d %6d %6.1f %7.1f" % (r["card"], r["tile"], r["seen"], r["later"], r["units"], r["missed"]))
    bad = {r["card"]: r["error"] for r in rows if "error" in r and r["card"] not in good}
    print("not simulated:", bad)


if __name__ == "__main__":
    main()
