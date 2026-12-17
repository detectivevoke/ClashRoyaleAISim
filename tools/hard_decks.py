"""Every ladder and pro deck against the Hog player: how well does an opponent handle its cards?

One game a deck. ``hard`` is ``hard_any`` (crsim.rl.experts.hard), ``plain`` one of the general bots
(crsim.rl.bots; the same one for a deck every time), ``old`` HardBot without roles. All meet the
same seeds and sides, so a deck's games compare; evolutions are on for both sides. The Hog player does not know the deck.

``python tools/hard_decks.py run hard --out runs/decision/decks_hard.jsonl [--procs 5] [--only Giant]``
``python tools/hard_decks.py show runs/decision/decks_hard.jsonl [more.jsonl ...]``
"""

import argparse, collections, json, multiprocessing as mp, os, sys, time, traceback

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)),
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src")]
import decision_eval as E  # noqa: E402
from crsim import env as _env  # noqa: E402
from crsim.rl import az_loop as L, bots as B, decision as D, opponent as O, search as S  # noqa: E402
from crsim.rl.experts import hard as HB  # noqa: E402
from crsim.rl.experts.hog28 import card_key  # noqa: E402
from crsim.seeding import rng as seeded  # noqa: E402

PLAY = "lookahead:horizon=60,ties=1,spots=1,incoming=1,hold=1"
LIVE = dict(horizon=110, first=50, guesses=1, refine=1, pairs=1)
GENERAL = ("mixed", "beatdown", "defender", "chip")
# The first that a deck holds names its archetype.
TYPES = (("Golem", ("Golem", "ElectroGiant", "ElixirGolem")), ("Lava Hound", ("LavaHound",)),
         ("Giant", ("Giant", "GoblinGiant", "RoyalGiant", "GiantBuffer")), ("Graveyard", ("Graveyard",)),
         ("X-Bow, Mortar", ("Xbow", "Mortar")), ("Balloon", ("Balloon",)),
         ("Hogs and Rams", ("HogRider", "RoyalHogs", "RamRider", "BattleRam")),
         ("Miner, Drill, bait", ("GoblinBarrel", "GoblinDrill", "Miner", "SkeletonBalloon", "Wallbreakers")))


def archetype(deck):
    keys = {card_key(c) for c in deck}
    return next((name for name, cards in TYPES if keys & set(cards)), "Heavy troops, other")


class Usage(_env.Policy):
    """Passes a bot through; counts what it held, could pay for and played."""

    def __init__(self, inner, deck):
        self.inner, self.deck = inner, deck
        self.held, self.plays = collections.Counter(), collections.Counter()
        self.full = self.steps = 0

    def reset(self, seed=None):
        self.inner.reset(seed)

    def act(self, obs, mask, ctx):
        view = B.View(obs, mask, ctx)
        self.steps += 1
        self.full += view.elixir >= 9.9
        for s in view.playable:
            self.held[card_key(s.info.row)] += 1
        return self.inner.act(obs, mask, ctx)


def game(job):
    kind, n, (deck, theirs), settings = job
    seed, team = int(seeded([2026, 77, n]).integers(1, 2 ** 31)), n % 2
    row = {"kind": kind, "n": n, "deck": deck, "type": archetype(deck), "seed": seed, "team": team}
    t0 = time.time()
    try:
        if kind == "plain":
            bot = B.make_bot(GENERAL[n // 2 % 4])
        elif kind == "old":
            bot = HB.HardBot(deck, "hard_old", **settings)
        else:
            bot = HB.make("hard_any", deck=deck)
        opp = Usage(bot, deck)
        S._DECKS = None
        S.forget_deck(deck)
        me = E.Meter(D.make_player(PLAY))
        evos = E.decks_.slot_flags(L.HOG_2_8, E.HOG_EVOS["28"]), E.decks_.slot_flags(deck, theirs)
        w, _, env = L.play_game(me, opp, seed, team, (L.HOG_2_8, deck) if team == 0 else (deck, L.HOG_2_8),
                                max_ticks=7200, slot_flags=evos if team == 0 else evos[::-1])
        b = env.bridge.battle
        plays = collections.Counter(card_key(p[2]) for p in b.plays if p[1] != team)
        row.update(score=0.5 if w is None else float(w == team), crowns=[b.crowns(team), b.crowns(1 - team)],
                   ticks=b.tick, full=round(opp.full / max(opp.steps, 1), 3), plays=dict(plays),
                   held={k: round(v / 4) for k, v in opp.held.items()}, asked=getattr(bot, "asked", 0),
                   abilities=getattr(bot, "abilities", 0), **{k: round(v, 1) for k, v in me.m.items() if k != "plays"})
    except Exception:
        row["error"] = traceback.format_exc()[-1500:]
    row["seconds"] = round(time.time() - t0, 1)
    return row


def show(paths):
    for path in paths:
        rows = [json.loads(x) for x in open(path, encoding="utf8")]
        good = [r for r in rows if "error" not in r]
        print("\n%s: %d decks, %d errors" % (path, len(rows), len(rows) - len(good)))
        for text, n in collections.Counter(r["error"].strip().splitlines()[-1] for r in rows if "error" in r).most_common(8):
            print("   ", n, text)
        by = collections.defaultdict(list)
        for r in good:
            by[r["type"]].append(r)
        mean = lambda v, k: sum(r[k] for r in v) / len(v)  # noqa: E731
        for name, v in [*sorted(by.items()), ("all", good)]:
            if v:
                print("  %-22s Hog player won %5.1f of %3d   tower damage %5.0f   at 10 elixir %3.0f%%   %3.0f s" % (
                    name, sum(r["score"] for r in v), len(v), mean(v, "tower_damage"), 100 * mean(v, "full"), mean(v, "seconds")))
        held, plays, games = collections.Counter(), collections.Counter(), collections.Counter()
        for r in good:
            games.update({card_key(c) for c in r["deck"]})
            held.update(r["held"])
            plays.update(r["plays"])
        print("  cards played least for the time they could be (seconds payable in hand per play):")
        worst = sorted(games, key=lambda k: -held[k] / (plays[k] + 0.2))[:28]
        print("   ", "; ".join("%s%s %d/%dg %.0fs" % ("*" if O.card(k).wincon else "", k, plays[k], games[k],
                                                      held[k] / max(plays[k], 1)) for k in worst))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("run", "show"))
    ap.add_argument("args", nargs="+")
    ap.add_argument("--out")
    ap.add_argument("--procs", type=int, default=5)
    ap.add_argument("--only", help="decks with one of these cards, with commas")
    ap.add_argument("--every", type=int, default=1, help="every n-th deck only")
    a = ap.parse_args()
    if a.what == "show":
        return show(a.args)
    want = set(a.only.split(",")) if a.only else None
    jobs = [(a.args[0], n, d, LIVE) for n, d in enumerate(E.every_deck()) if n % a.every == 0 and (not want or want & set(d[0]))]
    t0 = time.time()
    with mp.Pool(a.procs) as pool, open(a.out, "w", encoding="utf8") as f:
        for k, r in enumerate(pool.imap_unordered(game, jobs)):
            f.write(json.dumps(r) + "\n")
            f.flush()
            if k % 10 == 9:
                print(k + 1, "of", len(jobs), "%.0f s" % (time.time() - t0), flush=True)
    show([a.out])


if __name__ == "__main__":
    main()
