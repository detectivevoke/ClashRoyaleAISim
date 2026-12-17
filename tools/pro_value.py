#!/usr/bin/env python3
"""What the things on a board are worth, counted from recorded pro games.

    python tools/pro_value.py openings --games 10000 --jobs 3

    python tools/pro_value.py fit        (how well each model names the winner of unseen games)
    python tools/pro_value.py table      (writes src/crsim/rl/data/pro_value.json)
    python tools/pro_value.py tempo --jobs 3

``openings`` replays the first 90 s of recorded games in the engine (tools/pro_replay_check.py's
driver: exact ticks, points, levels, forms) and keeps the board every 5 s, up to the first
input that our board makes impossible. The games are a random sample (seed ``SEED``) without
those of pro_replay_check's main, holdout and extra sets. Output, outside git, in ``--out``:

* ``part-NNNN.npz``: ``games`` (tag, winner, crowns, levels, first contradiction), ``decks``
  (card keys), ``boards`` (game, tick, hit points of the six towers, elixir of both sides) and
  ``units`` (board, side, row, card, x, y, hit points in 1/255, age in ticks, form);
* ``names.json``: the names behind the numbers; ``manifest.json``: engine commit, seed, counts.

Side 0 plays from low y. The boards are what OUR engine makes of the recorded inputs: a board
without a contradiction is possible, not proven.
"""
import argparse
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "src")]

import numpy as np  # noqa: E402

import pro_replay_check as R  # noqa: E402

SEED = R.SEED + 2
EVERY, LAST = 100, 1800
OUT = os.environ.get("PRO_OPENINGS", "runs/pro/openings")
PART = 500

GAME = np.dtype([("tag", "S16"), ("winner", "i1"), ("crowns", "i1", 2), ("king", "i1", 2),
                 ("tower", "i1", 2), ("cards", "i1", (2, 8)), ("impossible", "i4"), ("end", "i4")])
BOARD = np.dtype([("game", "i4"), ("tick", "i2"), ("hp", "i2", (2, 3)), ("elixir", "f4", 2)])
UNIT = np.dtype([("board", "i4"), ("side", "i1"), ("row", "i2"), ("card", "i2"), ("x", "i2"),
                 ("y", "i2"), ("hp", "i2"), ("age", "i2"), ("form", "i1")])


def boards_of(game):
    """(boards, units, first contradiction or None) of one game; names still as text."""
    driver = R.Driver(game)
    battle = driver.battle
    boards, units, born, bad = [], [], {}, None
    for tick in range(EVERY, min(LAST, game["end"] - 1) + 1, EVERY):
        for at in range(tick - EVERY + 1, tick + 1):
            driver.run(at)
            for u in battle.units:
                born.setdefault(u.id, at)
        bad = R.first_impossible(game, {"clues": driver.clues, "over": battle.game_over,
                                        "tick": battle.tick})
        if bad is not None:
            break
        hp = [[0 if driver.towers[s, t].dead else max(0, driver.towers[s, t].hp.hit_points)
               for t in ("king", "left", "right")] for s in (0, 1)]
        boards.append((tick, hp, [side.elixir / R.SCALE for side in battle.sides]))
        here = []
        for u in battle.units:
            if u.dead or u.removed or u.kind in ("king", "princess") or u.hp is None \
                    or not u.entity.targetable and "dummy" in u.row:
                continue
            here.append((u.side, u.row, str(u.card), u.entity.x, u.entity.y,
                         round(255 * u.hp.hit_points / max(u.hp.maximum, 1)), tick - born[u.id],
                         1 if u.evolved else 2 if u.hero_form else 0))
        units.append(here)
    return boards, units, bad


def _work(game):
    try:
        return boards_of(game)
    except Exception as error:
        return repr(error)


def openings(args):
    import multiprocessing
    os.makedirs(args.out, exist_ok=True)
    seen = {g["tag"] for name in ("main", "holdout", "extra") for g in R.load(name)}
    games = R._draw(SEED, int(args.games * 1.03) + 200, args.games, seen)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                            cwd=HERE).stdout.strip()
    names, index = [], {}

    def number(name):
        if name not in index:
            index[name] = len(names)
            names.append(name)
        return index[name]

    start, errors, total = time.time(), [], [0, 0, 0]
    with multiprocessing.Pool(args.jobs, initializer=R._low_priority) as pool:
        results = pool.imap(_work, games, chunksize=4)
        for part in range(0, len(games), PART):
            g, d, b, n = [], [], [], []
            for game in games[part:part + PART]:
                found = next(results)
                if isinstance(found, str):
                    errors.append([game["tag"], found])
                    continue
                boards, units, bad = found
                sides = game["sides"]
                for (tick, hp, elixir), here in zip(boards, units):
                    n += [(len(b), s, number(row), number(card), x, y, hp_, age, form)
                          for s, row, card, x, y, hp_, age, form in here]
                    b.append((len(g), tick, hp, elixir))
                g.append((game["tag"].encode(), -1 if game["winner"] is None else game["winner"],
                          [s["crowns"] for s in sides], [s["king_level"] for s in sides],
                          [s["tower_level"] for s in sides],
                          [[c[3] for c in s["deck"]] for s in sides],
                          -1 if bad is None else bad, game["end"]))
                d.append([[c[0] + {"evo": "-ev1", "hero": "-hero"}.get(c[1], "")
                           for c in s["deck"]] + [s["tower"]] for s in sides])
            np.savez_compressed(os.path.join(args.out, "part-%04d.npz" % (part // PART)),
                                games=np.array(g, GAME), decks=np.array(d, "U24"),
                                boards=np.array(b, BOARD), units=np.array(n, UNIT))
            total = [a + len(c) for a, c in zip(total, (g, b, n))]
            print("%d games, %d boards, %d units, %.0f s" % (*total, time.time() - start),
                  flush=True)
            with open(os.path.join(args.out, "names.json"), "w") as stream:
                json.dump(names, stream)
            with open(os.path.join(args.out, "manifest.json"), "w") as stream:
                json.dump({"engine commit": commit, "seed": SEED, "asked": args.games,
                           "games": total[0], "boards": total[1], "units": total[2],
                           "every": EVERY, "last": LAST, "errors": errors,
                           "source": "A1A2CV3/IL_Replay_1115, game data 16.635.8",
                           "made by": "tools/pro_value.py openings",
                           "seconds": round(time.time() - start)}, stream, indent=1)


# -- the fit ------------------------------------------------------------------------------------
# log odds that side 0 wins = sum of weight x (side 0's amount - side 1's amount). Every term is
# a difference, so swapping the sides swaps the sign and there is no constant. The deck and
# level terms are there to keep a card's weight free of the decks it is in; a game's decks do
# not change while it is played, so the table for the player leaves them out.

RIVER = 16000


class Boards:
    """All converted boards as arrays, side 1 turned around to play from low y."""

    def __init__(self, folder=OUT):
        import glob
        from crsim.rl import bots
        with open(os.path.join(folder, "names.json")) as stream:
            self.names = json.load(stream)
        games, decks, boards, units = [], [], [], []
        n_games = n_boards = 0
        for path in sorted(glob.glob(os.path.join(folder, "part-*.npz"))):
            part = np.load(path)
            b, u = part["boards"].copy(), part["units"].copy()
            b["game"] += n_games
            u["board"] += n_boards
            n_games, n_boards = n_games + len(part["games"]), n_boards + len(b)
            games.append(part["games"])
            decks.append(part["decks"])
            boards.append(b)
            units.append(u)
        self.games, self.decks = np.concatenate(games), np.concatenate(decks)
        self.boards, self.units = np.concatenate(boards), np.concatenate(units)
        keep = self.games["winner"][self.boards["game"]] >= 0
        self.keep = np.flatnonzero(keep)
        self.game = self.boards["game"][keep]
        self.won = (self.games["winner"][self.game] == 0).astype(float)
        self.time = self.boards["tick"][keep] / 20.0
        # what the current score gives a unit, and its repaired price (rl/leaf_values.py); units
        # are told apart by the name they are priced under
        from crsim.rl import leaf_values
        self.value = np.array([bots.unit_value(n) for n in self.names])
        self.prices = np.array([leaf_values.cost(n, n) for n in self.names])
        own = np.array([n in leaf_values.PRICES for n in self.names])
        self.name = np.where(own[self.units["row"]], self.units["row"], self.units["card"])

    def by_side(self, amount, where=None):
        """Side 0's sum of ``amount`` over its units minus side 1's, per kept board."""
        u = self.units
        signed = np.where(u["side"] == 0, 1.0, -1.0) * amount
        if where is not None:
            signed = signed * where
        return np.bincount(u["board"], signed, len(self.boards))[self.keep]


def full_tower_hp(data):
    """[game, side, (king, princess)] full hit points."""
    from crsim import tower_troops as troops
    cache, out = {}, np.zeros((len(data.games), 2, 2))
    for i, (game, deck) in enumerate(zip(data.games, data.decks)):
        for s in (0, 1):
            key = (deck[s][8], int(game["king"][s]), int(game["tower"][s]))
            if key not in cache:
                name = troops.tower_troop(str(key[0])).name
                cache[key] = (troops.king_stats(key[1])[0], troops.princess_stats(name, key[2])[0])
            out[i, s] = cache[key]
    return out


def features(data):
    """(names, matrix) per group of terms."""
    u, b = data.units, data.boards[data.keep]
    share = np.minimum(u["hp"] / 255.0, 2.0)
    price = data.prices[data.name]
    worth = price * share
    y = np.where(u["side"] == 0, u["y"], 32000 - u["y"])
    full = full_tower_hp(data)[data.game]
    king = b["hp"][:, :, 0] / full[:, :, 0]
    princess = b["hp"][:, :, 1:] / full[:, :, 1:]
    crowns = (princess == 0).sum(2)
    towers = king + princess.sum(2)
    elixir = b["elixir"]
    late = data.time / 60.0 - 0.75
    diff = lambda a: a[:, 0] - a[:, 1]
    units = data.by_side(worth)
    base = {"towers": diff(towers), "crowns": -diff(crowns), "elixir": diff(elixir), "units": units}
    place = {
        "units across the river": data.by_side(worth, y > RIVER),
        "units at home": data.by_side(worth, y < RIVER - 6000),
        "units played under 5 s ago": data.by_side(worth, u["age"] < 100),
        "units in evolved form": data.by_side(worth, u["form"] == 1),
        "units in hero form": data.by_side(worth, u["form"] == 2),
        "units, whatever their hit points": data.by_side(price),
        "elixir above 9": diff(np.maximum(elixir - 9, 0)),
        "weaker princess tower": diff(princess.min(2)),
    }
    clock = {"towers x minutes": base["towers"] * late, "elixir x minutes": base["elixir"] * late,
             "units x minutes": units * late}
    cards, seen = {}, np.bincount(data.name, minlength=len(data.names))
    for i in np.flatnonzero((seen >= 200) & (data.prices > 0)):
        cards[data.names[i]] = data.by_side(worth, data.name == i)
    levels = np.stack([diff(data.games["king"].astype(float)),
                       diff(data.games["tower"].astype(float)),
                       diff(data.games["cards"].mean(2))], 1)
    keys, at = np.unique(data.decks, return_inverse=True)
    at = at.reshape(data.decks.shape)
    deck = np.zeros((len(data.games), len(keys)), np.float32)
    for s, sign in ((0, 1), (1, -1)):
        for c in range(9):
            np.add.at(deck, (np.arange(len(deck)), at[:, s, c]), sign)
    group = lambda d: (list(d), np.stack(list(d.values()), 1).astype(np.float32))
    return {"old units": data.by_side(data.value[u["card"]] * share),
            "base": group(base), "place": group(place), "clock": group(clock),
            "cards": group(cards),
            "levels": (["king level", "tower level", "card level"], levels[data.game]),
            "deck": ([str(k) for k in keys], deck[data.game])}


def hand_set(table):
    """The score the player uses now, both sides' elixir counted (score=lead)."""
    _, x = table["base"]
    return 12.0 * x[:, 0] + 6.0 * x[:, 1] + x[:, 2] + table["old units"]


def logistic(x, won, penalty, steps=12):
    """Ridge logistic regression by Newton steps; ``penalty`` per column."""
    w = np.zeros(x.shape[1])
    for _ in range(steps):
        p = 1 / (1 + np.exp(-np.clip(x @ w, -30, 30)))
        h = np.zeros((len(w), len(w)))
        g = -penalty * w
        for at in range(0, len(x), 50000):
            part, q = x[at:at + 50000], p[at:at + 50000]
            h += (part * (q * (1 - q))[:, None].astype(part.dtype)).T @ part
            g += part.T @ (won[at:at + 50000] - q)
        step = np.linalg.solve(h + np.diag(penalty + 1e-6), g)
        w += step
        if np.abs(step).max() < 1e-5:
            break
    return w


def log_loss(score, won):
    return np.logaddexp(0, np.where(won > 0, -score, score))


# model -> groups of terms; "hand" is the current score as one column
MODELS = {"decks and levels only": ("levels", "deck"),
          "hand-set": ("hand", "levels", "deck"),
          "score=cost": ("repaired", "levels", "deck"),
          "four terms refitted": ("base", "levels", "deck"),
          "+ place, form, age": ("base", "place", "levels", "deck"),
          "+ minutes": ("base", "place", "clock", "levels", "deck"),
          "+ cards": ("base", "place", "clock", "cards", "levels", "deck"),
          "the table": ("towers as set", "elixir and units", "cards", "levels", "deck"),
          "cards, no place": ("base", "cards", "levels", "deck")}
RIDGE = {"deck": (300.0, 1000.0, 3000.0), "cards": (1000.0, 3000.0, 10000.0, 30000.0)}


def group_of(table, g):
    x = table["base"][1]
    if g == "hand":
        return ["hand-set score"], hand_set(table)[:, None]
    if g == "repaired":
        return (["hand-set score, costs repaired"],
                (hand_set(table) - table["old units"] + x[:, 3])[:, None])
    if g == "towers as set":                    # openings hold too few fallen towers to weigh them
        return ["12 x towers + 6 x crowns"], (12.0 * x[:, 0] + 6.0 * x[:, 1])[:, None]
    if g == "elixir and units":
        return ["elixir", "units"], x[:, 2:]
    return table[g]


def build(table, groups, ridge):
    names, blocks, penalty = [], [], []
    for g in groups:
        n, x = group_of(table, g)
        names += [(g, k) for k in n]
        blocks.append(x.astype(np.float32))
        penalty += [ridge.get(g, 1.0)] * len(n)
    return names, np.concatenate(blocks, 1), np.array(penalty)


def choose_ridge(table, game, won, rows, groups, ridge, name, seed=0):
    """The strength with the least log loss in 4 folds by game, inside ``rows``."""
    fold = np.random.default_rng(seed).integers(0, 4, game.max() + 1)[game]
    names, x, _ = build(table, groups, ridge)
    best = None
    for strength in RIDGE[name]:
        penalty = np.array([strength if g == name else ridge.get(g, 1.0) for g, _ in names])
        loss = 0.0
        for f in range(4):
            fit_, test = rows & (fold != f), rows & (fold == f)
            loss += log_loss(x[test] @ logistic(x[fit_], won[fit_], penalty), won[test]).sum()
        loss /= rows.sum()
        print("    %s ridge %6.0f: %.5f" % (name, strength, loss), flush=True)
        if best is None or loss < best[0]:
            best = (loss, strength)
    return best[1]


def splits(data):
    """Held-out rows: a fifth of the games; and all games with one of the held-out deck kinds
    (kind = the deck's tower-hitting cards), trained on games without any of them."""
    import zlib
    rng = np.random.default_rng(1)
    by_game = rng.random(len(data.games)) < 0.2
    win = {"hog-rider", "royal-giant", "giant", "golem", "lava-hound", "balloon", "x-bow", "mortar",
           "goblin-barrel", "graveyard", "miner", "battle-ram", "ram-rider", "royal-hogs",
           "skeleton-barrel", "wall-breakers", "goblin-drill", "electro-giant", "goblin-giant",
           "elixir-golem", "rune-giant", "pekka", "mega-knight", "bandit", "three-musketeers",
           "sparky", "suspicious-bush", "goblinstein"}
    out = np.zeros((len(data.games), 2), bool)
    for i, deck in enumerate(data.decks):
        for s in (0, 1):
            kind = "+".join(sorted(k for k in (str(c).replace("-ev1", "").replace("-hero", "")
                                               for c in deck[s][:8]) if k in win))
            out[i, s] = zlib.crc32(kind.encode()) % 100 < 15
    return {"by game": (~by_game, by_game), "by deck": (~out.any(1), out.any(1))}


def table_of(data, table, rows, ridge):
    """The readable table: what a unit of each row is worth at full hit points, on the scale
    where the units not listed are worth their elixir. The towers keep the weights set by hand
    (12 a tower's hit points, 6 a crown): replayed tower hit points are too rough to weigh
    them, and the plays alone (``tempo``) put a fallen tower at 19 to 28 elixir in hand."""
    names, x, penalty = build(table, MODELS["the table"], ridge)
    w = dict(zip(names, logistic(x[rows], data.won[rows], penalty)))
    unit = common = w["elixir and units", "units"]
    worth = {}
    for i, name in enumerate(data.names):
        extra = w.get(("cards", name))
        if extra is not None:
            worth[name] = max(0.0, data.prices[i] * (common + extra) / unit)
    return {"log_odds_per_point": unit, "elixir": w["elixir and units", "elixir"] / unit,
            "towers": w["towers as set", "12 x towers + 6 x crowns"] / unit, "worth": worth}


def make_table(args):
    data = Boards(args.out)
    table = features(data)
    ridge = {"deck": 3000.0, "cards": 10000.0}
    half = np.random.default_rng(5).random(len(data.games))[data.game] < 0.5
    a, b = (table_of(data, table, rows, ridge)["worth"] for rows in (half, ~half))
    value = dict(zip(data.names, data.prices))
    ratio = [np.array([part[n] / value[n] for n in a]) for part in (a, b)]
    print("worth per elixir, fitted on two halves of the games: correlation %.2f"
          % np.corrcoef(*ratio)[0, 1])
    out = table_of(data, table, np.ones(len(data.won), bool), ridge)
    count = np.bincount(data.name, minlength=len(data.names))
    print("%.4f log odds a point, elixir %.2f; the boards would give the towers %.2f x their"
          " weight" % (out["log_odds_per_point"], out["elixir"], out["towers"]))
    print("%-28s %8s %8s %8s %8s %8s" % ("unit", "seen", "elixir", "worth", "half a", "half b"))
    for n, v in sorted(out["worth"].items(), key=lambda kv: -kv[1] / value[kv[0]]):
        print("%-28s %8d %8.2f %8.2f %8.2f %8.2f" % (
            n, count[data.names.index(n)], value[n], v, a[n], b[n]))
    with open(os.path.join(args.out, "manifest.json")) as stream:
        made = json.load(stream)
    path = os.path.join(HERE, "..", "src", "crsim", "rl", "data", "pro_value.json")
    with open(path, "w", encoding="utf8", newline="\n") as stream:
        json.dump({"about": "What a unit at full hit points is worth, in the points of the hand-set"
                            " score (12 a tower's hit points, 6 a crown, an average unit its"
                            " elixir). Fitted by"
                            " tools/pro_value.py table to the first 90 s of recorded pro games.",
                   "games": made["games"], "engine commit": made["engine commit"],
                   "log_odds_per_point": round(out["log_odds_per_point"], 4),
                   "elixir": round(out["elixir"], 3),
                   "worth": {n: round(v, 2) for n, v in sorted(out["worth"].items())}},
                  stream, indent=1)
        stream.write("\n")


def fit(args):
    data = Boards(args.out)
    table = features(data)
    game, won = data.game, data.won
    print("%d games, %d boards, %d card terms" % (len(np.unique(game)), len(game),
                                                  len(table["cards"][0])))
    report = {}
    for split, (train_g, test_g) in splits(data).items():
        train, test = train_g[game], test_g[game]
        print("\n%s: fitted on %d games, judged on %d" % (
            split, len(np.unique(game[train])), len(np.unique(game[test]))))
        ridge = {"deck": choose_ridge(table, game, won, train, ("base", "levels", "deck"), {}, "deck")}
        ridge["cards"] = choose_ridge(table, game, won, train, MODELS["+ cards"], ridge, "cards")
        losses, scores = {}, {}
        for model, groups in MODELS.items():
            names, x, penalty = build(table, groups, ridge)
            w = logistic(x[train], won[train], penalty)
            scores[model] = x[test] @ w
            losses[model] = log_loss(scores[model], won[test])
        # what score=pro computes: towers at 12 and 6, an average unit at its price
        made = table_of(data, table, train, ridge)
        worth = np.array([made["worth"].get(n, v) for n, v in zip(data.names, data.prices)])
        x = table["base"][1]
        pro = (12.0 * x[:, 0] + 6.0 * x[:, 1] + made["elixir"] * x[:, 2] + data.by_side(
            worth[data.name] * np.minimum(data.units["hp"] / 255.0, 2.0)))
        _, rest, penalty = build(table, ("levels", "deck"), ridge)
        x = np.concatenate([pro[:, None].astype(np.float32), rest], 1)
        w = logistic(x[train], won[train], np.concatenate([[1.0], penalty]))
        scores["score=pro"] = x[test] @ w
        losses["score=pro"] = log_loss(scores["score=pro"], won[test])
        # how sure: games, not boards, are independent
        ids, at = np.unique(game[test], return_inverse=True)
        size = np.bincount(at)
        draw = np.random.default_rng(2).integers(0, len(ids), (1000, len(ids)))
        print("  %-24s %8s  %-32s %s" % ("model", "log loss", "less than hand-set (95%)",
                                         "winner named"))
        for better, than in (("score=pro", "score=cost"), ("+ cards", "+ minutes")):
            gain = np.bincount(at, losses[than] - losses[better])
            print("  %s beside %s: %+.5f (%+.5f to %+.5f)" % (
                better, than, gain.sum() / size.sum(),
                *np.percentile(gain[draw].sum(1) / size[draw].sum(1), (2.5, 97.5))))
        for model, loss in losses.items():
            gain = np.bincount(at, losses["hand-set"] - loss)
            boot = gain[draw].sum(1) / size[draw].sum(1)
            print("  %-24s %.5f  %+.5f (%+.5f to %+.5f)   %.1f%%" % (
                model, loss.mean(), gain.sum() / size.sum(), *np.percentile(boot, (2.5, 97.5)),
                100 * ((scores[model] > 0) == (won[test] > 0)).mean()))
        for model in ("hand-set", "+ cards"):
            p = 1 / (1 + np.exp(-scores[model]))
            cells = np.minimum((p * 10).astype(int), 9)
            print("  calibration, %s: said -> came" % model)
            print("   " + "  ".join("%.0f->%.0f" % (100 * p[cells == c].mean(),
                                                    100 * won[test][cells == c].mean())
                                    for c in range(10) if (cells == c).sum() >= 200))
        for low, high in ((0, 30), (30, 60), (60, 91)):
            part = (data.time[test] > low) & (data.time[test] <= high)
            print("  %2d-%2d s: " % (low, high) + "  ".join(
                "%s %.4f" % (m, losses[m][part].mean()) for m in (
                    "decks and levels only", "hand-set", "four terms refitted", "+ cards")))
        report[split] = ridge
    # the final weights use every game
    ridge = report["by game"]
    for model in ("hand-set", "four terms refitted", "+ cards"):
        names, x, penalty = build(table, MODELS[model], ridge)
        w = logistic(x, won, penalty)
        print("\n%s, all games:" % model)
        for (g, name), weight in zip(names, w):
            if g in ("hand", "base", "place", "clock", "levels"):
                print("  %-36s %+.4f" % (name, weight))
        if model == "+ cards":
            unit = w[names.index(("base", "units"))]
            cards = sorted(((weight, name) for (g, name), weight in zip(names, w) if g == "cards"),
                           reverse=True)
            print("  one elixir of a card's units, beside the common %.4f:" % unit)
            for weight, name in cards[:15] + cards[-15:]:
                print("    %-28s %+.4f" % (name, weight))


# -- the whole game, from the plays alone -------------------------------------------------------

# what each ability costs (taken from the engine; Magic Archer's was never seen used)
ABILITY_COST = {
    "archer-queen": 1, "balloon": 2, "barbarian-barrel": 1, "berserker": 3, "boss-bandit": 1,
    "bowler": 2, "dark-prince": 3, "electro-wizard": 2, "giant": 2, "goblins": 1,
    "goblinstein": 2, "golden-knight": 1, "ice-golem": 2, "ice-wizard": 2, "knight": 2,
    "little-prince": 3, "mega-minion": 2, "mighty-miner": 1, "mini-pekka": 1, "monk": 1,
    "musketeer": 3, "skeleton-king": 2, "tombstone": 5, "valkyrie": 3, "wizard": 1}
TEMPO_AT = tuple(range(15, 300, 15))            # seconds


def _ability_costs(side):
    return {ABILITY_COST.get(base) for base, _ in R.Driver._ability_cards(side)}


def _tempo_shard(path):
    """Per game: plain elixir accounting and first plays in the other side's half."""
    import pyarrow.parquet as pq
    from crsim.battle import COST
    from crsim.card_data_all import cost as shipped_cost
    odd = {"elixir-collector", "elixir-golem", "mirror", "spirit-empress"}
    rates = ((0, 2400, 1), (2400, 4800, 2), (4800, 10 ** 9, 3))

    def made(a, b):
        return sum(max(0, min(b, hi) - max(a, lo)) * rate for lo, hi, rate in rates) / 56.0

    out, why = [], {}
    for row in pq.read_table(path).to_pylist():
        game, reason = R.convert(row)
        if game is None:
            reason = reason.split()[0]
        elif game["winner"] is None:
            reason = "draw"
        elif any(e[2] is None and (None in _ability_costs(game["sides"][e[1]])
                                   or len(_ability_costs(game["sides"][e[1]])) != 1)
                 for e in game["events"]):
            reason = "ability of unknown cost"  # which of two abilities was used is not recorded
        elif any(d[0] in odd for s in game["sides"] for d in s["deck"]):
            reason = "odd elixir card"
        if reason:
            why[reason] = why.get(reason, 0) + 1
            continue
        table = np.full((len(TEMPO_AT), 2, 4), np.nan, np.float32)
        for s, side in enumerate(game["sides"]):
            names = {d[0]: d[2] for d in side["deck"]}
            ability = next(iter(_ability_costs(side)), 0)
            plays = [(e[0], ability, False) if e[2] is None else
                     (e[0], COST.get(names[e[2]], shipped_cost(names[e[2]])),
                      (e[4] if s == 0 else 32000 - e[4]) > 17000 and R.is_pocket(
                          (0, 0, s, e[2], (0, e[3], e[4]))) and e[2] not in SPELLS_AND_MINERS)
                     for e in game["events"] if e[1] == s]
            elixir, leaked, at, pocket, k = 6.0, 0.0, 0, 0.0, 0
            for j, second in enumerate(TEMPO_AT):
                tick = second * 20
                if tick >= game["end"]:
                    break
                while k < len(plays) and plays[k][0] <= tick:
                    when, cost, beyond = plays[k]
                    elixir += made(at, when)
                    leaked += max(0.0, elixir - 10.0)
                    elixir, at = max(0.0, min(elixir, 10.0) - cost), when
                    pocket = max(pocket, float(beyond))
                    k += 1
                now = elixir + made(at, tick)
                recent = sum(c for when, c, _ in plays[max(0, k - 8):k] if when > tick - 100)
                table[j, s] = min(now, 10.0), leaked + max(0.0, now - 10.0), recent, pocket
        out.append((table, game["winner"],
                    [[c[0] + {"evo": "-ev1", "hero": "-hero"}.get(c[1], "") for c in s["deck"]]
                     + [s["tower"]] for s in game["sides"]],
                    [(s["king_level"], s["tower_level"], np.mean([c[3] for c in s["deck"]]))
                     for s in game["sides"]]))
    return out, why


# cards that may land in the other half while its towers stand
SPELLS_AND_MINERS = {
    "miner", "goblin-drill", "goblin-barrel", "graveyard", "royal-delivery", "the-log",
    "barbarian-barrel", "goblin-curse", "vines", "void", "clone", "rage", "arrows", "zap",
    "fireball", "rocket", "lightning", "poison", "freeze", "tornado", "earthquake",
    "giant-snowball"}


def tempo(args):
    import multiprocessing
    path = os.path.join(args.out, "tempo.npz")
    if not os.path.exists(path):
        rows, why = [], {}
        with multiprocessing.Pool(args.jobs, initializer=R._low_priority) as pool:
            for part, reasons in pool.imap(_tempo_shard, R.shards()):
                rows += part
                for k, n in reasons.items():
                    why[k] = why.get(k, 0) + n
        print("left out:", why)
        np.savez_compressed(path, state=np.stack([r[0] for r in rows]),
                            winner=np.array([r[1] for r in rows], "i1"),
                            decks=np.array([r[2] for r in rows], "U24"),
                            levels=np.array([r[3] for r in rows], "f4"))
    found = np.load(path)
    state, won = found["state"], (found["winner"] == 0).astype(float)
    keys, at = np.unique(found["decks"], return_inverse=True)
    at = at.reshape(found["decks"].shape)
    levels = found["levels"][:, 0] - found["levels"][:, 1]
    deck = np.zeros((len(won), len(keys) + 3), np.float32)
    for s, sign in ((0, 1), (1, -1)):
        for c in range(9):
            np.add.at(deck, (np.arange(len(deck)), at[:, s, c]), sign)
    deck[:, -3:] = levels
    strength = deck @ logistic(deck, won, np.full(deck.shape[1], 100.0))
    print("%d games; the decks and levels name %.1f%% of the winners" % (
        len(won), 100 * ((strength > 0) == (won > 0)).mean()))
    print("log odds of winning for one more than the other side (95% +- in brackets)")
    print("second   games  elixir in hand   elixir leaked    spent last 5 s   a play in the pocket")
    for j, second in enumerate(TEMPO_AT):
        rows = np.isfinite(state[:, j, :, 0]).all(1)
        if rows.sum() < 3000:
            continue
        d = state[rows, j, 0] - state[rows, j, 1]
        x = np.concatenate([strength[rows, None], d], 1).astype(np.float64)
        w = logistic(x, won[rows], np.full(5, 1e-3))
        p = 1 / (1 + np.exp(-x @ w))
        wide = 1.96 * np.sqrt(np.diag(np.linalg.pinv((x * (p * (1 - p))[:, None]).T @ x)))
        print("%6d %7d  " % (second, rows.sum()) + "  ".join(
            "%+.3f (%.3f)" % (w[i], wide[i]) for i in (1, 2, 3, 4))
              + "   pocket in %.0f%%" % (100 * state[rows, j, :, 3].max(1).mean()))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("openings", "fit", "table", "tempo"))
    parser.add_argument("--games", type=int, default=10000)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--out", default=OUT)
    args = parser.parse_args(argv)
    {"table": make_table}.get(args.command, globals().get(args.command))(args)


if __name__ == "__main__":
    main()
