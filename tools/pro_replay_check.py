"""How exactly does the engine reproduce recorded pro games?

Replays games of the IL_Replay_1115 dataset (docs/AI.md) through
``crsim.bridge.Bridge`` with every recorded input at its exact tick and point, and compares
the final towers, crowns and winner with the recorded ones.

    python tools/pro_replay_check.py sample              # draw the 500 + 100 games
    python tools/pro_replay_check.py sanity              # elixir, cycle, full tower HP
    python tools/pro_replay_check.py hits miner          # damage a card really does to a tower
    python tools/pro_replay_check.py run --out base      # replay them (3 processes)
    python tools/pro_replay_check.py report base         # scores, baselines, card ranking
    python tools/pro_replay_check.py compare base fix    # two runs, game by game
    python tools/pro_replay_check.py noise base late     # one run scored against another
    python tools/pro_replay_check.py bias base           # cards whose side does too much damage
    (--set holdout: the 100 games kept aside; --set extra: 2,000 more for the rankings)

What the data's numbers mean (measured, see the doc): ``replay_tick_20hz`` is the engine tick
on which the play is charged and placed (tick 0 is the battle's start, the first play comes
after the 90-tick lock); the recorded duration is the end of the battle plus 91 ticks;
``data_i`` 1 means the ``team`` player is engine side 1, so the recorded (display) points are
rotated by 180 degrees here; ``princess0`` is the tower at the engine's low x when both stand,
and the survivor when one fell.
"""

import argparse
import collections
import glob
import json
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

DATA = os.environ.get("PRO_REPLAYS", "path/to/IL_Replay_1115")
OUT = os.path.join(ROOT, "runs", "pro_check")
SEED = 20261216
N_MAIN, N_HOLDOUT, N_EXTRA = 500, 100, 2000
END_MARKER = 91          # recorded duration minus the battle's last tick
SCALE = 10000

CHAMPIONS = ("archer-queen", "golden-knight", "skeleton-king", "mighty-miner", "monk",
             "little-prince", "goblinstein", "boss-bandit")


# -- the dataset -----------------------------------------------------------------------

def split_form(key):
    from crsim.rl.pro_replays import split_form as split
    return split(key)


def deck_name(key):
    """The deck spelling of a replay card key (``pro_replays.resolve``)."""
    from crsim.rl.pro_replays import resolve
    name = resolve(key)
    if name is None:
        raise KeyError(key)
    return name


def convert(row, payload=None):
    """One replays row -> a plain dict in the engine's frame, or (None, reason)."""
    from crsim import tower_troops as troops
    payload = payload or json.loads(row["payload_json"])
    battle = payload["battle"]
    players = [battle["team"]["players"], battle["opponent"]["players"]]
    if any(len(p) != 1 for p in players):
        return None, "not 1v1"
    flips = {e["source_fields"]["data_i"] for e in payload["events"]}
    if len(flips) != 1:
        return None, "no single orientation"
    flip = flips.pop()
    order = ("opponent", "team") if flip else ("team", "opponent")
    sides = []
    for who in order:
        player = battle[who]["players"][0]
        deck = []
        for card in player["deck"]:
            base, form = split_form(card["card_key"])
            try:
                name = deck_name(card["card_key"])
            except Exception:
                return None, "unknown card " + base
            deck.append([base, form, name, card["level"]])
        if len(deck) != 8 or len({d[0] for d in deck}) != 8:
            return None, "not eight cards"
        tower = player["tower_card"]
        try:
            selection = troops.tower_troop(tower["card_key"]).name
        except ValueError:
            return None, "unknown tower troop"
        hp = player["source_final_tower_hp"]
        ranked = row["battle_type"] == "pathOfLegend"
        sides.append({"deck": deck, "tower": selection, "tower_level": tower["level"],
                      "king_level": 16 if ranked else 11, "crowns": battle[who]["crowns"],
                      "hp": [hp["king"], hp["princess0"], hp["princess1"]]})
    events = []
    for e in payload["events"]:
        side = order.index(e["side"])
        if e["kind"] == "play_card":
            p = e["coordinates"]["native_world_units"]
            x, y = (18000 - p["x"], 32000 - p["y"]) if flip else (p["x"], p["y"])
            events.append([e["replay_tick_20hz"], side, e["card_key"], x, y])
        else:
            events.append([e["replay_tick_20hz"], side, None, 0, 0])
    c0, c1 = sides[0]["crowns"], sides[1]["crowns"]
    return {"tag": row["replay_tag"], "sides": sides, "events": events, "flip": flip,
            "end": round(payload["replay"]["duration"]["timeline_seconds"] * 20) - END_MARKER,
            "winner": None if c0 == c1 else (0 if c0 > c1 else 1)}, None


def shards():
    return sorted(glob.glob(os.path.join(DATA, "replays", "*.parquet")))


def draw_sample():
    """The fixed random samples: 500 main + 100 held-out games, 2,000 more, and what was
    excluded."""
    games = _draw(SEED, (N_MAIN + N_HOLDOUT) * 2, N_MAIN + N_HOLDOUT, ())
    _save("main", games[:N_MAIN])
    _save("holdout", games[N_MAIN:])
    _save("extra", _draw(SEED + 1, N_EXTRA + 100, N_EXTRA, {g["tag"] for g in games}))


def _save(name, games):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name + ".json"), "w") as stream:
        json.dump(games, stream)


def _draw(seed, n_drawn, n_kept, seen):
    import pyarrow.parquet as pq
    counts = [pq.ParquetFile(f).metadata.num_rows for f in shards()]
    order = random.Random(seed).sample(range(sum(counts)), n_drawn)
    where = {}
    for rank, index in enumerate(order):
        shard = 0
        while index >= counts[shard]:
            index -= counts[shard]
            shard += 1
        where.setdefault(shard, []).append((index, rank))
    found = {}
    for shard, picks in where.items():
        table = pq.read_table(shards()[shard])
        for index, rank in picks:
            found[rank] = convert(table.slice(index, 1).to_pylist()[0])
    games, excluded = [], collections.Counter()
    for rank in range(len(order)):
        game, reason = found[rank]
        if game is None:
            excluded[reason] += 1
            continue
        if game["tag"] not in seen:
            games.append(game)
        if len(games) == n_kept:
            break
    print("seed %d: %d games; excluded on the way: %s"
          % (seed, len(games), dict(excluded) or "none"))
    return games


def load(name):
    with open(os.path.join(OUT, name + ".json")) as stream:
        return json.load(stream)


# -- the driver ------------------------------------------------------------------------

def make_bridge(game, seed=1):
    from crsim.bridge import Bridge
    sides = game["sides"]
    decks = tuple([d[2] for d in s["deck"]] for s in sides)
    flags = tuple([{"evo": 1, "hero": 2}.get(d[1], 0) for d in s["deck"]] for s in sides)
    heroes = {(k, d[0]) for k, s in enumerate(sides) for d in s["deck"] if d[1] == "hero"}
    levels = tuple({d[2]: d[3] for d in s["deck"]} for s in sides)
    return Bridge(decks=decks, slot_flags=flags, heroes=heroes or None, card_levels=levels,
                  levels=(11, 11), king_levels=tuple(s["king_level"] for s in sides),
                  tower_troops=tuple(s["tower"] for s in sides),
                  tower_levels=tuple(s["tower_level"] for s in sides), seed=seed)


def _source_name(attacker):
    for field in ("played_card", "card", "row", "name"):
        value = getattr(attacker, field, None)
        if isinstance(value, str):
            return value
    return type(attacker).__name__


class Driver:
    """Feeds one recorded game to the engine and notes every input it would have refused."""

    def __init__(self, game, seed=1):
        self.game = game
        self.bridge = make_bridge(game, seed)
        self.battle = self.bridge.battle
        self.clues = []                        # [tick, kind, side, card, detail]
        self.towers = {(u.side, u.slot): u for u in self.battle.units
                       if u.kind in ("king", "princess")}
        self.by_source = collections.Counter()
        self.abilities = [self._ability_cards(s) for s in game["sides"]]
        self.last_play = {}
        self.fell = {}
        self.fed = 0                           # events given to the engine so far

    @staticmethod
    def _ability_cards(side):
        return [(d[0], d[2]) for d in side["deck"] if d[1] == "hero" or d[0] in CHAMPIONS]

    def note(self, kind, side, card, detail=None):
        self.clues.append([self.battle.tick, kind, side, card, detail])

    # plays

    def play(self, side, key, x, y):
        battle, bridge = self.battle, self.bridge
        state = battle.sides[side]
        name = deck_name(key)
        hand = bridge.get_hand(side)
        if name not in hand:
            keep = [h for h in hand if h is not None]
            rest = [d[2] for d in self.game["sides"][side]["deck"]
                    if d[2] != name and d[2] not in keep]
            if not bridge.set_hand(side, [name] + (keep + rest)[:3]):
                self.note("not in deck", side, key)
                return
        cost = battle.play_cost(side, name)
        if cost is None:
            self.note("mirror with nothing to repeat", side, key)
            return
        if state.whole_elixir() < cost:
            self.note("elixir", side, key, round(cost - state.elixir / SCALE, 4))
            state.elixir = cost * SCALE
        from crsim import battle as module
        original = module.deploy_place

        def place(*args, **kwargs):
            # A point our board does not allow (a pocket whose tower still stands here, a
            # tile our building holds) is noted, then used as recorded.
            spot = original(*args, **kwargs)
            off = max(abs(spot.x - x), abs(spot.y - y)) if spot.code == module.DEPLOY_OK else None
            if off is None or off > 600:
                self.note("placement", side, key, [off, x, y])
                return spot._replace(code=module.DEPLOY_OK, x=x, y=y, interval=None)
            return spot

        module.deploy_place = place
        try:
            done = battle.play_card(side, name, x, y)
        finally:
            module.deploy_place = original
        if not done:
            self.note("refused", side, key, [x, y])
        self.last_play[side, name] = battle.tick

    # abilities

    def ability(self, side):
        from crsim.battle import resolve_card_row
        cards = self.abilities[side]
        if not cards:
            self.note("ability without a source", side, None)
            return
        battle = self.battle
        tried = []
        for base, name in cards:
            bodies = self._bodies(side, base, name)
            for unit in bodies:
                state = battle.sides[side]
                row = battle.abilities.ability_of(unit)
                short = (row.mana_cost - state.elixir / SCALE) if row is not None else 0
                kept = state.elixir
                if short > 0:
                    state.elixir = row.mana_cost * SCALE
                if battle.activate_ability(unit.id):
                    if short > 0:
                        self.note("elixir", side, base + " ability", round(short, 4))
                    return
                state.elixir = kept
                tried.append([base, str(battle.abilities.last_refusal)])
        base = max(cards, key=lambda c: self.last_play.get((side, c[1]), -1))
        since = self.last_play.get((side, base[1]))
        since = None if since is None else battle.tick - since
        if tried:
            self.note("ability refused", side, tried[0][0], [tried[0][1], since])
        else:
            self.note("ability, body dead", side, base[0], since)

    def _bodies(self, side, base, name):
        from crsim import bridge as module, card_aliases, hero_abilities_more
        battle = self.battle
        rows = module._HERO_ABILITY_ROWS.get(card_aliases.hero_card(base), ())
        found, seen = [], set()
        for unit in battle.units:
            if unit.dead or unit.side != side or unit.kind in ("king", "princess"):
                continue
            if unit.row not in rows and not unit.row.lower().startswith(name.lower()) \
                    and unit.card != name:
                continue
            owner = hero_abilities_more.ability_body_id(battle, unit.id) if battle.heroes else unit.id
            unit = next((u for u in battle.units if u.id == owner), unit)
            if unit.id not in seen and battle.abilities.ability_of(unit) is not None:
                seen.add(unit.id)
                found.append(unit)
        return found

    # the game

    def run(self, until=None):
        """Plays on to tick ``until`` (default: the recorded end); may be called again."""
        from crsim import battle as module
        battle, events, end = self.battle, self.game["events"], self.game["end"]
        by_source = self.by_source
        original = module.UnitDamageQueries.hit_points_taken

        def taken(queries, amount):
            target = queries.target_unit
            if target.kind in ("king", "princess"):
                by_source["%d %s %s" % (target.side, target.slot,
                                        _source_name(queries.attacker))] += amount
            return original(queries, amount)

        # The tiebreaker's drain has no recorded length: let the engine finish it.
        stop = until if until is not None else (end + 1 if end < 6000 else 6600)
        module.UnitDamageQueries.hit_points_taken = taken
        k = self.fed
        try:
            while not battle.game_over and battle.tick < stop:
                while k < len(events) and events[k][0] <= battle.tick:
                    _, side, key, x, y = events[k]
                    k += 1
                    self.fed = k
                    if key is None:
                        self.ability(side)
                    else:
                        self.play(side, key, x, y)
                battle.step()
                for spot, tower in self.towers.items():
                    if spot not in self.fell and (tower.dead or tower.hp.hit_points <= 0):
                        self.fell[spot] = battle.tick
        finally:
            module.UnitDamageQueries.hit_points_taken = original
        return self

    def result(self):
        battle = self.battle
        hp = [[0 if self.towers[s, t].dead else max(0, self.towers[s, t].hp.hit_points)
               for t in ("king", "left", "right")] for s in (0, 1)]
        crowns = [battle.crowns(0), battle.crowns(1)]
        crowns = [3 if hp[1 - s][0] == 0 else crowns[s] for s in (0, 1)]
        if crowns[0] != crowns[1]:
            winner = 0 if crowns[0] > crowns[1] else 1
        else:                                  # undecided at the recorded end: who leads
            low = [min(v for v in h if v > 0) for h in hp]
            winner = None if low[0] == low[1] else (0 if low[0] > low[1] else 1)
        unplayed = sum(e[0] >= battle.tick for e in self.game["events"])
        return {"tag": self.game["tag"], "tick": battle.tick, "over": battle.game_over,
                "winner": winner, "crowns": crowns, "hp": hp, "clues": self.clues,
                "unplayed": unplayed, "by_source": dict(self.by_source),
                "fell": {"%d %s" % k: v for k, v in self.fell.items()}}


def _work(game):
    start = time.time()
    try:
        result = Driver(game).run().result()
    except Exception as error:
        import traceback
        result = {"tag": game["tag"], "error": repr(error), "trace": traceback.format_exc()[-1500:]}
    result["seconds"] = round(time.time() - start, 2)
    return result


def _low_priority():
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), 0x4000)
    else:
        os.nice(10)


def run(name, out, jobs, limit=None, shift=0):
    import multiprocessing
    games = load(name)[:limit]
    if shift:
        for game in games:
            game["events"] = sorted(([e[0] + shift * e[1]] + e[1:] for e in game["events"]),
                                    key=lambda e: e[0])
    start = time.time()
    with multiprocessing.Pool(jobs, initializer=_low_priority) as pool:
        results = list(pool.imap(_work, games, chunksize=2))
    path = os.path.join(OUT, "%s.%s.json" % (out, name))
    with open(path, "w") as stream:
        json.dump(results, stream)
    print("%d games in %.0f s, %d errors -> %s" % (len(results), time.time() - start,
                                                  sum("error" in r for r in results), path))


# -- scoring ---------------------------------------------------------------------------

def full_hp(game):
    from crsim import tower_troops as troops
    out = []
    for side in game["sides"]:
        princess = troops.princess_stats(side["tower"], side["tower_level"])[0]
        out.append([troops.king_stats(side["king_level"])[0], princess, princess])
    return out


def pocket_lanes(game):
    """(side whose princess is down, lane 1 = low x / 2 = high x) -> the first tick a troop
    was placed in that lane's pocket: the recorded game's own proof that the tower fell."""
    free = {"miner", "goblin-drill", "goblin-barrel", "graveyard", "mirror"}
    from crsim.card_data_all import SPELL_CARDS
    out = {}
    for tick, side, key, x, y in game["events"]:
        if key is None or key in free or deck_name(key) in SPELL_CARDS or key == "the-log":
            continue
        deep = y if side == 0 else 32000 - y
        if deep > 17000 and x != 9000:
            out.setdefault((1 - side, 1 if x < 9000 else 2), tick)
    return out


def compare_hp(game, hp):
    """Per tower (side, slot): (recorded, simulated, full). With one princess down the data
    does not say which lane; a pocket play does, else the closer reading is taken."""
    full, lanes, rows = full_hp(game), pocket_lanes(game), []
    for s in (0, 1):
        king, a, b = game["sides"][s]["hp"]
        readings = [(a, b)]
        if (a == 0) != (b == 0):
            if ((s, 1) in lanes) != ((s, 2) in lanes):
                alive = max(a, b)
                readings = [(0, alive) if (s, 1) in lanes else (alive, 0)]
            else:
                readings = [(a, b), (b, a)]
        best = min(readings, key=lambda r: abs(r[0] - hp[s][1]) + abs(r[1] - hp[s][2]))
        rows += [(s, 0, king, hp[s][0], full[s][0]), (s, 1, best[0], hp[s][1], full[s][1]),
                 (s, 2, best[1], hp[s][2], full[s][2])]
    return rows


def score(game, result):
    rows = compare_hp(game, result["hp"])
    errors = [abs(real - sim) / full for _, _, real, sim, full in rows]
    crowns = [s["crowns"] for s in game["sides"]]
    return {"winner": result["winner"] == game["winner"], "crowns": result["crowns"] == crowns,
            "hp": sum(errors) / 6, "within5": sum(e <= .05 for e in errors) / 6,
            "within10": sum(e <= .10 for e in errors) / 6, "all10": max(errors) <= .10,
            "all5": max(errors) <= .05, "exact": sum(e == 0 for e in errors) / 6,
            "touched": [(real, sim, full) for _, _, real, sim, full in rows]}


MEASURES = ("winner", "crowns", "all10", "all5", "within10", "within5", "exact", "hp")


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else float("nan")


def pairs(games, results, rng=None, same_winner=False):
    """Scores of each game with its own simulation, or (with rng) with another game's."""
    if rng is None:
        return [score(g, r) for g, r in zip(games, results)]
    groups = collections.defaultdict(list)
    for i, game in enumerate(games):
        groups[game["winner"] if same_winner else 0].append(i)
    out = []
    for group in groups.values():
        order = group[:]
        rng.shuffle(order)
        out += [score(games[i], results[j]) for i, j in zip(group, order)]
    return out


BINS = (("under 2:30", 0, 3000), ("2:30-3:00", 3000, 3600), ("3:00 exactly", 3600, 3601),
        ("sudden death 3:00-4:00", 3601, 4800), ("4:00-5:00", 4800, 6000),
        ("tiebreak", 6000, 9999))


def line(name, scores):
    print("%-30s %4d " % (name, len(scores))
          + " ".join("%7.1f%%" % (100 * mean(s[m] for s in scores)) for m in MEASURES))


IMPOSSIBLE = ("placement", "ability, body dead")


def first_impossible(game, result):
    """The first tick at which the engine's board contradicts the recording."""
    ticks = [c[0] for c in result["clues"] if c[1] == "ability, body dead"
             or (c[1] == "placement" and is_pocket(c))]
    if result["over"] and result["tick"] < game["end"] - 5:
        ticks.append(result["tick"])
    return min(ticks) if ticks else None


def is_pocket(clue):
    _, _, side, key, (_, x, y) = clue
    return (y if side == 0 else 32000 - y) > 17000 and key != "the-log"


def read(run_name, which):
    games = load(which)
    with open(os.path.join(OUT, "%s.%s.json" % (run_name, which))) as stream:
        results = json.load(stream)
    kept = [(g, r) for g, r in zip(games, results) if "error" not in r]
    for _, r in zip(games, results):
        if "error" in r:
            print("error", r["tag"], r["error"])
    return [g for g, _ in kept], [r for _, r in kept]


def card_keys(game):
    return {d[0] + {"evo": "-ev1", "hero": "-hero"}.get(d[1], "")
            for s in game["sides"] for d in s["deck"]}


def report(run_name, which):
    games, results = read(run_name, which)
    scores = pairs(games, results)
    print("%-30s %4s " % ("", "n") + " ".join("%8s" % m for m in MEASURES))
    line("engine", scores)
    rng = random.Random(1)
    line("another game's inputs", [s for _ in range(20) for s in pairs(games, results, rng)])
    line("  same recorded winner", [s for _ in range(20)
                                    for s in pairs(games, results, rng, True)])
    for name, low, high in BINS:
        part = [i for i, g in enumerate(games) if low <= g["end"] < high]
        if part:
            line(name, [scores[i] for i in part])
            line("  another game's inputs", [s for _ in range(20) for s in pairs(
                [games[i] for i in part], [results[i] for i in part], rng)])
    kinds = collections.Counter()
    short = []
    for result in results:
        for clue in result["clues"]:
            kind = clue[1]
            if kind == "placement":
                kind += " (enemy pocket)" if is_pocket(clue) else " (own side) " + clue[3]
            kinds[kind] += 1
            if clue[1] == "elixir":
                short.append(clue[4])
    plays = sum(e[2] is not None and e[0] < r["tick"] for g, r in zip(games, results)
                for e in g["events"])
    uses = sum(e[2] is None and e[0] < r["tick"] for g, r in zip(games, results)
               for e in g["events"])
    print("\n%d plays, %d ability uses replayed; inputs the engine would have refused:"
          % (plays, uses))
    for kind, n in kinds.most_common():
        print("  %5d %s" % (n, kind))
    short.sort()
    if short:
        print("  elixir short by: median %.3f, 90%% under %.3f, max %.2f"
              % (short[len(short) // 2], short[int(len(short) * .9)], short[-1]))
    firsts = [first_impossible(g, r) for g, r in zip(games, results)]
    for second in (30, 60, 90, 120, 150, 180):
        tick = second * 20
        alive = [f for f, g in zip(firsts, games) if g["end"] >= tick]
        print("  no contradiction up to %3d s: %.0f%%"
              % (second, 100 * mean(f is None or f > tick for f in alive)))
    untouched = [(real, sim, full) for s in scores for real, sim, full in s["touched"]
                 if real == full]
    print("\ntowers untouched in the recording: %d, untouched here too: %.0f%%"
          % (len(untouched), 100 * mean(sim == full for _, sim, full in untouched)))
    ranking(games, scores)


def ranking(games, scores):
    """How much worse games with a card reproduce: the mean tower HP error with it minus
    without it, with a permutation-free normal interval."""
    rows = []
    values = [s["hp"] for s in scores]
    with_card = collections.defaultdict(list)
    for i, game in enumerate(games):
        for key in card_keys(game):
            with_card[key].append(i)
    for key, part in with_card.items():
        if len(part) < 20:
            continue
        inside = set(part)
        a = [values[i] for i in part]
        b = [v for i, v in enumerate(values) if i not in inside]
        ma, mb = mean(a), mean(b)
        va = sum((v - ma) ** 2 for v in a) / (len(a) - 1)
        vb = sum((v - mb) ** 2 for v in b) / (len(b) - 1)
        se = (va / len(a) + vb / len(b)) ** .5
        rows.append(((ma - mb) / se, key, len(a), 100 * (ma - mb), 196 * se))
    rows.sort(reverse=True)
    print("\ntower HP error, games with the card minus games without (points, 95%% interval);"
          " %d cards compared, so |z| under about 3.3 may be chance" % len(rows))
    for z, key, n, diff, half in rows[:12] + rows[-5:]:
        print("  %-24s n=%3d  %+5.1f +/- %.1f  z=%.1f" % (key, n, diff, half, z))


def bias(run_name, which):
    """Signed: for every card, the princess and king HP its side takes here minus what it
    really took, in points of a tower; a ridge regression over all cards at once, so a card
    is not blamed for its usual partners. "attack" is the side that owns the card,
    "defend" the same games seen from the towers it defends."""
    import numpy as np
    games, results = read(run_name, which)
    keys = collections.Counter()
    rows = []
    for game, result in zip(games, results):
        lost = {0: 0.0, 1: 0.0}
        for s, _, real, sim, full in compare_hp(game, result["hp"]):
            lost[s] += 100 * (real - sim) / full
        for s in (0, 1):
            own, other = ({d[0] + {"evo": "-ev1", "hero": "-hero"}.get(d[1], "")
                           for d in game["sides"][i]["deck"]} for i in (1 - s, s))
            rows.append((own, other, lost[s]))
            keys.update(own)
    cards = sorted(k for k, n in keys.items() if n >= 40)
    index = {k: i for i, k in enumerate(cards)}
    x = np.zeros((len(rows), 2 * len(cards)))
    y = np.array([row[2] for row in rows])
    for i, (own, other, _) in enumerate(rows):
        for key in own & index.keys():
            x[i, index[key]] = 1
        for key in other & index.keys():
            x[i, len(cards) + index[key]] = 1
    x, centre = x - x.mean(0), y.mean()
    inverse = np.linalg.inv(x.T @ x + 5 * np.eye(x.shape[1]))
    weight = inverse @ x.T @ (y - centre)
    noise_ = (y - centre - x @ weight).var() * len(y) / (len(y) - x.shape[1])
    error = np.sqrt(np.diag(inverse @ x.T @ x @ inverse) * noise_)
    z = weight / error
    print("%d towers' sides; mean HP taken here minus really: %+.1f points; %d effects, so |z| "
          "under about 3.6 may be chance" % (len(rows), centre, len(z)))
    order = sorted(range(len(z)), key=lambda i: -abs(z[i]))[:30]
    for i in order:
        print("  %-7s %-24s n=%4d  %+6.1f +/- %.1f  z=%+.1f"
              % ("attack" if i < len(cards) else "defend", cards[i % len(cards)],
                 keys[cards[i % len(cards)]], weight[i], 1.96 * error[i], z[i]))


# -- checks that need no simulation ----------------------------------------------------

def sanity(which):
    """Elixir by plain accounting, the four-card cycle and the full tower HP."""
    from crsim.battle import COST
    from crsim.card_data_all import cost as shipped_cost
    skip = {"elixir-collector", "elixir-golem", "mirror", "spirit-empress"}
    count = collections.Counter()
    for game in load(which):
        full = full_hp(game)
        for s, side in enumerate(game["sides"]):
            count["towers"] += 3
            count["towers above our full HP"] += sum(h > f for h, f in zip(side["hp"], full[s]))
        if any(d[0] == "elixir-golem" for side in game["sides"] for d in side["deck"]):
            continue
        for s, side in enumerate(game["sides"]):
            events = [e for e in game["events"] if e[1] == s]
            names = {d[0]: d[2] for d in side["deck"]}
            if names.keys() & skip or any(e[2] is None for e in events):
                continue
            elixir, tick, last = 6.0, 0, []
            for when, _, key, _, _ in events:
                while tick < when:
                    elixir = min(10.0, elixir + (1 if tick < 2400 else 2 if tick < 4800 else 3)
                                 / 56.0)
                    tick += 1
                elixir -= COST.get(names[key], shipped_cost(names[key]))
                count["plays"] += 1
                count["plays short of elixir by over 0.1"] += elixir < -0.1
                count["plays back before four others"] += key in last[-4:]
                elixir = max(elixir, 0.0)
                last.append(key)
    for name, n in count.items():
        print("%8d %s" % (n, name))


def hits(cards):
    """What a card's side really takes off a tower that lost little: the losses of standing
    level-16 towers over the whole dataset, most over-represented first. One hit, two hits
    and so on of one card stand out as its exact damage."""
    import pickle
    import pyarrow.parquet as pq
    from crsim import tower_troops as troops
    path = os.path.join(OUT, "hits.pkl")
    if not os.path.exists(path):
        lost = collections.defaultdict(collections.Counter)
        for shard in shards():
            for row in pq.read_table(shard, columns=["battle_type", "payload_json"]).to_pylist():
                if row["battle_type"] != "pathOfLegend":
                    continue
                battle = json.loads(row["payload_json"])["battle"]
                for who, enemy in (("team", "opponent"), ("opponent", "team")):
                    tower = battle[who]["players"][0]
                    deck = [c["card_key"] for c in battle[enemy]["players"][0]["deck"]
                            if c["level"] == 16]
                    if tower["tower_card"]["level"] != 16:
                        continue
                    name = troops.tower_troop(tower["tower_card"]["card_key"]).name
                    hp = tower["source_final_tower_hp"]
                    for kind, full, left in (
                            ("king", troops.king_stats(16)[0], hp["king"]),
                            ("princess", troops.princess_stats(name, 16)[0], hp["princess0"]),
                            ("princess", troops.princess_stats(name, 16)[0], hp["princess1"])):
                        if 0 < left < full:
                            lost[kind, full - left].update(deck + ["all"])
        with open(path, "wb") as stream:
            pickle.dump(dict(lost), stream)
    with open(path, "rb") as stream:
        lost = pickle.load(stream)
    total = collections.Counter()
    for counter in lost.values():
        total.update(counter)
    for card in cards:
        share = total[card] / total["all"]
        rows = []
        for (kind, amount), counter in lost.items():
            expected = counter["all"] * share
            if counter[card] >= 10 and expected:
                rows.append(((counter[card] - expected) / expected ** .5, kind, amount,
                             counter[card], expected))
        print("%s: %d damaged towers" % (card, total[card]))
        for z, kind, amount, n, expected in sorted(rows, reverse=True)[:12]:
            print("  %-8s -%-5d %5d times, %.1f expected" % (kind, amount, n, expected))


def compare(a, b, which):
    """Two engine runs over the same games: paired changes."""
    first, second = ({g["tag"]: (g, r) for g, r in zip(*read(name, which))} for name in (a, b))
    tags = [tag for tag in first if tag in second]
    games = [first[tag][0] for tag in tags]
    first, second = [first[t][1] for t in tags], [second[t][1] for t in tags]
    before, after = pairs(games, first), pairs(games, second)
    for name, scores in ((a, before), (b, after)):
        line(name, scores)
    changed = [i for i in range(len(games)) if first[i]["hp"] != second[i]["hp"]]
    better = sum(after[i]["hp"] < before[i]["hp"] - 1e-9 for i in changed)
    diffs = [after[i]["hp"] - before[i]["hp"] for i in range(len(games))]
    m = mean(diffs)
    se = (sum((d - m) ** 2 for d in diffs) / (len(diffs) - 1) / len(diffs)) ** .5
    print("%d games changed: %d closer, %d further; HP error %+.2f +/- %.2f points"
          % (len(changed), better, len(changed) - better, 100 * m, 196 * se))


def noise(a, b, which):
    """Run ``b`` scored as if run ``a`` were the recorded games: the score an otherwise
    perfect engine gets when its inputs are off by as much as the two runs differ."""
    games, first = read(a, which)
    by_tag = {r["tag"]: r for r in read(b, which)[1]}
    scores = []
    for game, result in zip(games, first):
        if result["tag"] not in by_tag:
            continue
        sides = [dict(side, hp=result["hp"][s], crowns=result["crowns"][s])
                 for s, side in enumerate(game["sides"])]
        fake = dict(game, sides=sides, winner=result["winner"], events=[])
        scores.append((game, score(fake, by_tag[result["tag"]])))
    print("%-30s %4s " % ("", "n") + " ".join("%8s" % m for m in MEASURES))
    line("%s against %s" % (b, a), [s for _, s in scores])
    for name, low, high in BINS:
        line(name, [s for g, s in scores if low <= g["end"] < high])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("sample", "run", "report", "compare", "noise", "bias",
                                            "sanity", "hits"))
    parser.add_argument("names", nargs="*")
    parser.add_argument("--set", default="main", choices=("main", "holdout", "extra"))
    parser.add_argument("--out", default="base")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--shift", type=int, default=0,
                        help="play side 1's inputs this many ticks late (how fast a tiny "
                             "error grows: compare with the unshifted run)")
    args = parser.parse_args(argv)
    if args.command == "sample":
        draw_sample()
    elif args.command == "run":
        run(args.set, args.out, args.jobs, args.limit, args.shift)
    elif args.command == "report":
        report(args.names[0], args.set)
    elif args.command == "compare":
        compare(args.names[0], args.names[1], args.set)
    elif args.command == "bias":
        bias(args.names[0], args.set)
    elif args.command == "sanity":
        sanity(args.set)
    elif args.command == "hits":
        hits(args.names)
    elif args.command == "noise":
        noise(args.names[0], args.names[1], args.set)


if __name__ == "__main__":
    main()
