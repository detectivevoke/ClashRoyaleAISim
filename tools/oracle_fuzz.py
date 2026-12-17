"""Differential fuzz: random legal scenarios in crforge and crsim, first divergences ranked.

Every scenario is two random decks of shipped cards (cards crsim's gamedata and crforge's tables
both carry), a random seed and player words, and random plays over ``--ticks`` (default 1200,
60 s). Plays are chosen by a planner that steps crsim and only issues a play its hand and elixir
allow, at a point its deploy rule accepts (crforge may still move the point; the oracle then hands
crsim crforge's point, see tools/crforge_oracle.py). The same scenario then runs in both engines
through tools/crforge_oracle.py, and the first divergence of each is grouped by mechanic.

Also ``--sweep``: one short scenario per card (the card against a Knight, or a spell on the
enemy's left Princess tower), the per-card work queue.

All results compare the PORT against crforge; neither engine is checked against the real game.

    python tools/oracle_fuzz.py -n 60 --jobs 3 --out runs/fuzz
    python tools/oracle_fuzz.py --sweep --jobs 3 --out runs/sweep
"""

import argparse
import json
import multiprocessing
import os
import random
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import crforge_oracle as O  # noqa: E402

# Cards left out of random decks, with the reason.
EXCLUDED = {
    "Mirror": "its packed item repeats the last card (cost/level fields depend on the battle)",
    "MergeMaiden": "a variant card: a play must name one of its options (the oracle has no "
                   "option field); crforge refuses the plain item",
    "SuperMiniPekka": "crforge refuses it mid-battle: its spawner makes SuperMiniPekkaPancakes, "
                      "a character without hit points crforge does not model",
}

MECHANIC = {
    "position": "movement / pathing",
    "hp": "damage / hit points",
    "max_hp": "level scaling / max hp",
    "shield": "shield",
    "state": "state machine (view state)",
    "z": "height (fly / jump)",
    "hz": "height offset",
    "row": "row identity / form change",
    "side": "side / ownership",
}


def shipped_pool():
    """Cards both engines carry, minus the excluded ones."""
    with open(O.GAMEDATA, encoding="utf-8") as f:
        gamedata = json.load(f)
    names = {c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    cat = O.catalog()
    pool = sorted(n for n in names if n in cat and not cat[n]["not_in_use"]
                  and 1 <= cat[n]["cost"] <= 9 and n not in EXCLUDED
                  and cat[n]["table"] != "support_cards")
    return pool


def is_spell(name):
    return O.catalog()[name]["table"] == "spells_other"


# crforge refuses a play before the battle start cooldown (LadderMatch.gate START_COOLDOWN,
# LOGIC_BATTLE_START_COOLDOWN 4500 ms = 90 ticks); crsim has no such gate (START_COOLDOWN_MS is
# defined in battle.py but unused), a divergence the validation scenario `early_play` shows. The
# fuzz plays from tick 110 on so it does not mask everything else.
FIRST_PLAY = 110
# Wall-clock budget of one scenario's planning run in crsim.
PLAN_SECONDS = 150


def _apply_horizon(spec):
    """Moves a planner's horizon marker (if any) from the plays into the spec's ticks."""
    marks = [p["horizon"] for p in spec["plays"] if "horizon" in p]
    spec["plays"] = [p for p in spec["plays"] if "horizon" not in p]
    if marks:
        spec["ticks"] = min(spec["ticks"], marks[0])
        spec["truncated"] = True
    return spec

ENEMY_TOWERS = {0: [(3500, 25500), (14500, 25500), (9000, 29000)],
                1: [(3500, 6500), (14500, 6500), (9000, 3000)]}


def pick_point(rng, battle, side, card):
    """A point for a play: a spell at an enemy, a tower or the enemy half; a troop on a tile
    of its own half where crsim's card-aware deploy rule lands the play unmoved
    (crsim.env.landing_tiles, the strict rule the RL mask uses)."""
    if is_spell(card):
        roll = rng.random()
        enemies = [u for u in battle.units if u.side != side and not u.dead and not u.removed
                   and u.kind not in ("king", "princess")]
        if enemies and roll < 0.5:
            u = rng.choice(enemies)
            return u.entity.x, u.entity.y
        if roll < 0.8:
            return rng.choice(ENEMY_TOWERS[side][:2])
        y0, y1 = (17, 31) if side == 0 else (1, 15)
        return 500 + 1000 * rng.randrange(18), 500 + 1000 * rng.randrange(y0, y1)
    from crsim.env import landing_tiles
    tiles = landing_tiles(battle, side, card)
    for _ in range(30):
        x = 500 + 1000 * rng.randrange(18)
        y = 500 + 1000 * (rng.randrange(1, 15) if side == 0 else rng.randrange(17, 31))
        if tiles[(y // 1000) * 18 + x // 1000]:
            return x, y
    return (3500, 10500) if side == 0 else (3500, 21500)


def plan_plays(spec, rng, ticks, script=None):
    """Steps crsim and records legal plays. ``script(tick, side, battle)`` may force a play."""
    spec = dict(spec, plays=[])
    battle = O.crsim_battle(O.scenario_from_spec(spec))
    plays = []
    started = time.time()
    next_at = [rng.randint(FIRST_PLAY, FIRST_PLAY + 120), rng.randint(FIRST_PLAY, FIRST_PLAY + 120)]
    for tick in range(1, ticks + 1):
        run_tick = tick - 1  # the oracle issues a play running on T before step T+1
        for side in (0, 1):
            if run_tick < FIRST_PLAY:
                continue
            if script is not None:
                choice = script(run_tick, side, battle)
                if choice is None:
                    continue
                card, (x, y) = choice
                if battle.play_card(side, card, x, y):
                    plays.append({"side": side, "card": card, "x": x, "y": y,
                                  "tick": run_tick})
                continue
            if tick < next_at[side]:
                continue
            s = battle.sides[side]
            deck = s.deck
            hand = [deck[i].name for i in s.hand.slots if i >= 0]
            cost = {c: battle.play_cost(side, c) for c in hand}
            affordable = [c for c in hand if cost[c] is not None
                          and s.whole_elixir() >= cost[c]]
            if not affordable:
                continue
            card = rng.choice(affordable)
            for _ in range(5):
                x, y = pick_point(rng, battle, side, card)
                if battle.play_card(side, card, x, y):
                    plays.append({"side": side, "card": card, "x": x, "y": y,
                                  "tick": run_tick})
                    next_at[side] = tick + rng.randint(10, 120)
                    break
        try:
            battle.step(continue_after_end=True)
        except Exception:
            break
        if time.time() - started > PLAN_SECONDS:
            # crsim slows down with the unit count; a crowded battle's horizon is cut here and
            # the scenario then runs only this far in both engines.
            plays.append({"horizon": tick})
            break
    return plays


def random_spec(index, seed, ticks, pool):
    rng = random.Random(seed)
    cat = O.catalog()
    decks = []
    while len(decks) < 2:
        deck = rng.sample(pool, 8)
        # crforge refuses a deck with more champions than the king's two slots.
        if sum(cat[c]["rarity"] == "Champion" for c in deck) <= 2:
            decks.append(deck)
    words = rng.sample(range(1, 30000), 2)
    spec = {"name": "fuzz%03d" % index, "seed": rng.randint(-2**31, 2**31 - 1), "words": words,
            "decks": decks, "card_level": 11, "tower_level": 11, "ticks": ticks}
    spec["plays"] = plan_plays(spec, rng, ticks)
    return _apply_horizon(spec)


FILLER = ["Knight", "Archer", "Goblins", "Giant", "Minions", "Arrows", "Fireball", "Musketeer",
          "Bomber", "SpearGoblins", "Skeletons", "Valkyrie"]


def _hand_has(spec, side, card):
    battle = O.crsim_battle(O.scenario_from_spec(dict(spec, plays=[])))
    s = battle.sides[side]
    return card in [s.deck[i].name for i in s.hand.slots if i >= 0]


def sweep_spec(card, ticks=500, solo=False):
    """``card`` (side 0) against a Knight (side 1); a spell on the enemy left Princess tower.
    ``solo``: no Knight, the card alone against the towers."""
    deck0 = [card] + [c for c in FILLER if c != card][:7]
    deck1 = ["Knight"] + [c for c in FILLER if c != "Knight"][:7]
    spec = {"name": "sweep_" + card, "words": [1, 2], "decks": [deck0, deck1],
            "card_level": 11, "tower_level": 11, "ticks": ticks}
    for seed in range(1, 400):
        spec["seed"] = seed
        if _hand_has(spec, 0, card) and _hand_has(spec, 1, "Knight"):
            break
    spell = is_spell(card)
    done = {0: False, 1: False}

    def script(run_tick, side, battle):
        if done[side]:
            return None
        if side == 1:
            if solo:
                return None
            if battle.sides[1].whole_elixir() >= 3 and done[0]:
                done[1] = True
                return "Knight", (3500, 21500)
            return None
        cost = battle.play_cost(0, card)
        if cost is None or battle.sides[0].whole_elixir() < cost:
            return None
        done[0] = True
        return card, ((3500, 25500) if spell else (3500, 10500))

    spec["plays"] = plan_plays(spec, random.Random(0), ticks, script)
    return _apply_horizon(spec)


MECHANIC_OF_KIND = {
    "rng": "random stream",
    "proj": "projectile",
    "area": "area effect",
    "side:elixir": "elixir",
    "side:hand": "hand cycle",
    "side:queue": "hand cycle",
    "side:refill_ms": "hand cycle",
    "crsim_crash": "crsim crash",
    "crforge_failed": "crforge refused / failed",
    "agree": "agree",
}


def group_of(report):
    """(mechanic, channel, row) of a report's first divergence."""
    r = report["result"]
    if report.get("crforge_status") not in ("completed",) and report["group"] in (
            "crforge_failed", "agree"):
        return "crforge refused / failed", "crforge:%s" % (
            (report.get("crforge_error") or "?").split(" @ ")[0][:90]), None
    if report["group"] == "agree":
        if report.get("crforge_status") != "completed":
            return "crforge refused / failed (partial trace agrees)", "crforge:%s" % (
                (report.get("crforge_error") or "?").split(" @ ")[0][:90]), None
        return "agree", "agree", None
    t = r.get("first_tick")
    for m in report.get("play_mismatch", []):
        if t is not None and m["tick"] + 1 == t:
            who = "crsim refused" if m["crforge"] else "crforge refused"
            return "placement / play legality", "%s:%s" % (who, m["card"]), m["card"]
    g = report["group"]
    if g not in ("crsim_crash", "crforge_failed") and r.get("diffs"):
        g = O.classify(r)
    if g.startswith("id_shift:"):
        return "entity id allocation", g, g.split(":", 1)[1]
    if g in MECHANIC_OF_KIND:
        return MECHANIC_OF_KIND[g], g, None
    if g.startswith("side:"):
        return MECHANIC_OF_KIND.get(g, "match side"), g, None
    if g.startswith("missing_in_crsim:"):
        return "spawn / lifetime (crsim lacks entity)", g, g.split(":", 1)[1]
    if g.startswith("extra_in_crsim:"):
        return "spawn / lifetime (crsim extra entity)", g, g.split(":", 1)[1]
    row, field = g.rsplit(":", 1)
    return MECHANIC.get(field, field), g, row


def _run_chunk(args):
    specs, out_dir, tables = args
    items = [(s["name"], O.scenario_from_spec(s), s["ticks"]) for s in specs]
    reports = O.run_scenarios(items, out_dir, tables, window=2, ignore=O.DEFAULT_IGNORE)
    slim = []
    for spec, rep in zip(specs, reports):
        r = rep["result"]
        slim.append({
            "name": rep["name"], "group": rep["group"], "crforge_status": rep["crforge_status"],
            "crforge_error": rep.get("crforge_error"), "crsim_error": rep.get("crsim_error"),
            "play_mismatch": rep.get("play_mismatch", []),
            "relocated": len(rep.get("relocated", [])),
            "result": {"agree": r.get("agree"), "first_tick": r.get("first_tick"),
                       "diffs": r.get("diffs", [])[:8],
                       "channels": r.get("channels", {})},
            "decks": spec["decks"], "plays": len(spec["plays"]),
            "cards_played": sorted({p["card"] for p in spec["plays"]}),
            "ticks": rep.get("ticks")})
        with open(os.path.join(out_dir, rep["name"] + ".spec.json"), "w",
                  encoding="utf-8") as f:
            json.dump(spec, f, indent=1)
    return slim


def _build_spec(task):
    kind, arg, ticks, seed, pool = task
    if kind in ("sweep", "solo"):
        return sweep_spec(arg, ticks, kind == "solo")
    return random_spec(arg, seed, ticks, pool)


def table(results):
    groups = {}
    for rep in results:
        mech, chan, row = group_of(rep)
        g = groups.setdefault((mech, chan), {"mechanic": mech, "channel": chan, "count": 0,
                                             "ticks": [], "examples": []})
        g["count"] += 1
        if rep["result"].get("first_tick") is not None:
            g["ticks"].append(rep["result"]["first_tick"])
        if len(g["examples"]) < 3:
            d = rep["result"]["diffs"][0] if rep["result"]["diffs"] else None
            g["examples"].append({"name": rep["name"], "tick": rep["result"].get("first_tick"),
                                  "diff": d})
    ranked = sorted(groups.values(), key=lambda g: (g["mechanic"] == "agree", -g["count"],
                                                    g["channel"]))
    return ranked


def mechanic_table(ranked):
    mech = {}
    for g in ranked:
        m = mech.setdefault(g["mechanic"], {"mechanic": g["mechanic"], "count": 0, "channels": []})
        m["count"] += g["count"]
        m["channels"].append("%s (%d)" % (g["channel"], g["count"]))
    return sorted(mech.values(), key=lambda m: (m["mechanic"] == "agree", -m["count"]))


def channel_prevalence(results):
    """How many scenarios show each channel at all (first ticks, cascade included)."""
    seen = {}
    for rep in results:
        for chan in rep["result"].get("channels", {}):
            seen[chan] = seen.get(chan, 0) + 1
    return sorted(seen.items(), key=lambda kv: -kv[1])


def _fmt_diff(d):
    if not d:
        return ""
    who = "id %s %s " % (d["id"], d.get("row")) if "id" in d else ""
    return "%s%s: crforge=%s crsim=%s" % (who, d["field"], str(d["crforge"])[:40],
                                          str(d["crsim"])[:40])


def markdown(ranked, results, title):
    lines = ["# %s" % title, "",
             "Port (crsim) vs crforge. %d scenarios; first divergence per scenario "
             "(channels %s ignored, see docs/ORACLE.md). Real-game check: unverified for "
             "every group." % (len(results), ", ".join(O.DEFAULT_IGNORE)), "",
             "| # | mechanic | first-divergence channel | scenarios | median tick | "
             "example (scenario @tick: diff) | real-game check |",
             "|---|---|---|---|---|---|---|"]
    for i, g in enumerate(ranked, 1):
        med = int(statistics.median(g["ticks"])) if g["ticks"] else "-"
        ex = g["examples"][0]
        lines.append("| %d | %s | `%s` | %d | %s | %s @%s: %s | unverified |" % (
            i, g["mechanic"], g["channel"], g["count"], med, ex["name"], ex["tick"],
            _fmt_diff(ex["diff"]).replace("|", "/")))
    lines += ["", "## By mechanic", "", "| mechanic | scenarios | channels |", "|---|---|---|"]
    for m in mechanic_table(ranked):
        lines.append("| %s | %d | %s |" % (m["mechanic"], m["count"],
                                           ", ".join(m["channels"][:8])))
    lines += ["", "## Channel prevalence (any tick, cascades included)", "",
              "| channel | scenarios |", "|---|---|"]
    for chan, n in channel_prevalence(results)[:30]:
        lines.append("| `%s` | %d |" % (chan, n))
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-n", type=int, default=50, help="random scenarios")
    ap.add_argument("--seed", type=int, default=20261130)
    ap.add_argument("--ticks", type=int, default=1200)
    ap.add_argument("--jobs", type=int, default=3, help="worker processes (<= 3)")
    ap.add_argument("--sweep", action="store_true", help="one scenario per shipped card")
    ap.add_argument("--cards", default="", help="comma-separated cards for --sweep")
    ap.add_argument("--solo", action="store_true",
                    help="with --sweep: no opposing Knight, the card alone against the towers")
    ap.add_argument("--out", default=os.path.join(O.SCRATCH, "fuzz"))
    ap.add_argument("--tables", default=O.DEFAULT_TABLES)
    args = ap.parse_args(argv)
    jobs = max(1, min(3, args.jobs))
    os.makedirs(args.out, exist_ok=True)
    O.ensure_driver()
    pool = shipped_pool()
    if args.sweep:
        cards = [c for c in args.cards.split(",") if c] or pool
        tasks = [("solo" if args.solo else "sweep", c, min(args.ticks, 500), 0, pool)
                 for c in cards]
    else:
        master = random.Random(args.seed)
        tasks = [("fuzz", i, args.ticks, master.randrange(2**31), pool) for i in range(args.n)]
    t0 = time.time()
    with multiprocessing.Pool(jobs) as mp:
        specs = mp.map(_build_spec, tasks)
        chunks = [specs[i::jobs] for i in range(jobs)]
        parts = mp.map(_run_chunk, [(c, args.out, args.tables) for c in chunks if c])
    results = sorted((r for part in parts for r in part), key=lambda r: r["name"])
    ranked = table(results)
    title = "Oracle sweep (one card each)" if args.sweep else "Oracle fuzz (%d scenarios)" % len(
        results)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"results": results, "groups": ranked, "pool": pool,
                   "seconds": round(time.time() - t0, 1)}, f, indent=1, default=str)
    md = markdown(ranked, results, title)
    with open(os.path.join(args.out, "table.md"), "w", encoding="utf-8") as f:
        f.write(md)
    print(md)
    print("%d scenarios in %.0f s -> %s" % (len(results), time.time() - t0, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
