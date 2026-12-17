"""Differential oracle: run one scenario in crforge (Java) and crsim (Python), compare per tick.

crforge (https://github.com/voonhous/crforge, commit 1f4243c4) is the Java engine crsim is a
port of. This tool plays the same scenario in both and reports the first tick, entity and field
where they differ, with a compact window around it. It checks the PORT against crforge; it does
not check either engine against the real game (see docs/ORACLE.md).

Scenario spec (JSON, the oracle's own format; ``--spec FILE``)::

    {"name": "knight_vs_knight", "seed": 1131, "words": [1, 2],
     "decks": [["Knight", ...8 cards], [...8 cards]],
     "card_level": 11, "tower_level": 11, "ticks": 600,
     "plays": [{"side": 0, "card": "Knight", "x": 3500, "y": 14000, "tick": 220}]}

``tick`` is the tick the play RUNS on (crforge's ``t2``); the client stamp ``t`` is ``tick-20``.
A recorded crforge scenario can be used as is with ``--scenario FILE`` (e.g. the checked-in
``src/crsim/tests/data/replays/*_scenario.json``) or ``--recording NAME``.

The crforge side runs through ``tools/oracle/OracleDriver.java`` (compiled into
``runs/crforge/classes`` on first use) against crforge's built conformance jars, copied
into ``runs/crforge/lib``. See docs/ORACLE.md for the build, the id mapping and the
normalised per-tick format.

Usage::

    python tools/crforge_oracle.py --recording knight
    python tools/crforge_oracle.py --spec my.json --out runs/oracle/my --window 3
"""

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

REPLAYS = os.path.join(SRC, "crsim", "tests", "data", "replays")
GAMEDATA = os.path.join(SRC, "clasher_new", "gamedata.json")
SCRATCH = os.path.join(ROOT, "runs")
CRFORGE_DIR = os.path.join(SCRATCH, "crforge")
DRIVER_SRC = os.path.join(ROOT, "tools", "oracle", "OracleDriver.java")

DEFAULT_LIB = os.environ.get(
    "CRFORGE_LIB",
    os.path.join("crforge", "conformance", "build", "install", "conformance", "lib"))
DEFAULT_TABLES = os.environ.get(
    "CRFORGE_TABLES", os.path.join(os.path.expanduser("~"), ".crforge", "tables", "16.635.8"))

# crsim numbers entities from id_base + 1; with this base its ids line up with crforge's 5000000.
ID_BASE = 4999999
FIRST_ID = ID_BASE + 1
# Crown towers: crforge creates each side's King, left Princess, right Princess (ids 5000000+3*side
# +0/1/2); crsim creates left, right, King. Mapped by (side, slot); every later id is shared.
CRFORGE_TOWER_SLOT = ("king", "left", "right")
CHAR_FIELDS = ("row", "side", "x", "y", "hp", "max_hp", "shield", "state", "z", "hz")
SIDE_FIELDS = ("elixir", "hand", "queue", "refill_ms")
PLAY_DELAY = 20  # a command runs 20 ticks after the client stamps it
# Channels left out of the first-divergence search by default: a crown tower's view state is 0
# (idle) in crforge and 1 in crsim from tick 1 of every battle, a known, damage-neutral
# representation difference that would otherwise be the first divergence of every scenario.
# It is still listed in each report's channel table. Pass --ignore '' to search everything.
DEFAULT_IGNORE = ("PrincessTower:state", "KingTower:state")

_CATALOG = None


# ---------------------------------------------------------------------------
# Card catalog (from crforge's own tables, cross-checked with crsim's gamedata)
# ---------------------------------------------------------------------------

def catalog(tables=DEFAULT_TABLES):
    """``{name: {id, cost, rarity, rel}}`` for every card row of the tables."""
    global _CATALOG
    if _CATALOG is not None:
        return _CATALOG
    with open(os.path.join(tables, "rarities.json"), encoding="utf-8") as f:
        rarities = json.load(f)
    rel = {n: (r["columns"].get("RelativeLevel") or 0) for n, r in rarities["rows"].items()}
    cards = {}
    for table in ("spells_characters", "spells_buildings", "spells_other"):
        with open(os.path.join(tables, table + ".json"), encoding="utf-8") as f:
            data = json.load(f)
        for name, row in data["rows"].items():
            cols = row["columns"]
            rarity = cols.get("Rarity") or "Common"
            cards[name] = {"id": data["id"] * 1000000 + row["index"], "name": name,
                           "cost": cols.get("ManaCost") or 0, "rarity": rarity,
                           "rel": rel.get(rarity, 0), "not_in_use": bool(cols.get("NotInUse")),
                           "table": table}
    _CATALOG = cards
    return cards


def by_id():
    return {c["id"]: c for c in catalog().values()}


def level_index(card, level):
    """The scenario's ``l`` for a card at an absolute level (ReplayScenario.level inverse)."""
    return max(0, level - card["rel"] - 1)


def packed_item(card, deck_index, level_idx, slot_flags=0):
    """The ``sel.pd`` packed item ReplayScenario checks: cost, deck index, slot, level."""
    return ((card["cost"] & 0xF) << 28 | ((deck_index + 1) & 0x3F) << 22
            | (slot_flags & 0x7) << 19 | ((level_idx + card["rel"]) & 0x7F) << 10)


# ---------------------------------------------------------------------------
# Spec -> crforge scenario
# ---------------------------------------------------------------------------

def _template():
    with open(os.path.join(REPLAYS, "scripted_ladder_scenario.json"), encoding="utf-8") as f:
        return json.load(f)


def scenario_from_spec(spec):
    """A crforge replay-shape scenario (the scripted_ladder header) for an oracle spec."""
    cards = catalog()
    level = spec.get("card_level", 11)
    tower = spec.get("tower_level", 11)
    words = spec.get("words", [1, 2])
    sc = _template()
    battle = sc["battle"]
    for side in (0, 1):
        deck = spec["decks"][side]
        if len(deck) != 8:
            raise ValueError("a deck has 8 cards: %r" % (deck,))
        battle["deck%d" % side]["sp"] = [
            {"d": cards[n]["id"], "l": level_index(cards[n], level)} for n in deck]
        battle["deck%d" % side]["sc"] = [{"d": 159000000, "l": tower - 1, "t": 0}]
        battle["avatar%d" % side]["accountID.hi"] = side
        battle["avatar%d" % side]["accountID.lo"] = words[side]
    battle["hbd"] = [{"kt": tower, "em": {"oe": [], "de": []}} for _ in (0, 1)]
    sc["rndSeed"] = spec.get("seed", 1)
    sc["endTick"] = spec.get("ticks", 1200)
    sc["evt"] = []
    cmds = []
    for play in sorted(spec["plays"], key=lambda p: p["tick"]):
        side = play["side"]
        deck = spec["decks"][side]
        card = cards[play["card"]]
        index = deck.index(play["card"])
        lvl = level_index(card, level)
        cmds.append({"ct": 153, "c": {
            "t": play["tick"] - PLAY_DELAY, "t2": play["tick"], "idHi": side,
            "idLo": words[side], "px": play["x"], "py": play["y"], "sid": -1,
            "sel": {"os": card["id"], "pd": packed_item(card, index, lvl)}}})
    sc["cmd"] = cmds
    return sc


def plays_from_crforge_scenario(scenario):
    """``(plays, abilities)`` keyed by run tick: side from the avatar the command names."""
    ids = by_id()
    battle = scenario["battle"]
    avatars = {(battle["avatar%d" % s].get("accountID.hi", 0),
                battle["avatar%d" % s].get("accountID.lo", 0)): s for s in (0, 1)}
    plays, abilities = [], []
    for index, command in enumerate(scenario["cmd"]):
        c = command["c"]
        side = avatars.get((c.get("idHi", 0), c.get("idLo", 0)))
        tick = c.get("t2", c["t"] + PLAY_DELAY)
        if "cgid" in c:
            abilities.append({"side": side, "unit": c["cgid"], "tick": tick,
                              "cmd": "cmd%d" % index})
        elif "sel" in c:
            plays.append({"side": side, "card": ids[c["sel"]["os"]]["name"],
                          "x": c["px"], "y": c["py"], "tick": tick, "cmd": "cmd%d" % index})
    return plays, abilities


# ---------------------------------------------------------------------------
# crforge side
# ---------------------------------------------------------------------------

def ensure_driver(lib=DEFAULT_LIB):
    """Copies crforge's jars into runs/ and compiles the driver when it is stale."""
    libdir = os.path.join(CRFORGE_DIR, "lib")
    if not glob.glob(os.path.join(libdir, "core-*.jar")):
        os.makedirs(libdir, exist_ok=True)
        for jar in glob.glob(os.path.join(lib, "*.jar")):
            shutil.copy2(jar, libdir)
    classes = os.path.join(CRFORGE_DIR, "classes")
    target = os.path.join(classes, "org", "crforge", "conformance", "OracleDriver.class")
    if (not os.path.exists(target)
            or os.path.getmtime(target) < os.path.getmtime(DRIVER_SRC)):
        os.makedirs(classes, exist_ok=True)
        subprocess.run(["javac", "-d", classes, "-cp", os.path.join(libdir, "*"), DRIVER_SRC],
                       check=True)
    return os.pathsep.join([classes, os.path.join(libdir, "*")])


def run_crforge(jobs, tables=DEFAULT_TABLES):
    """Runs ``[(scenario_file, out_file, ticks, shape)]`` in one JVM; answers the status lines."""
    cp = ensure_driver()
    lines = "\n".join(json.dumps({"scenario": s, "out": o, "ticks": t, "shape": sh})
                      for s, o, t, sh in jobs) + "\n"
    proc = subprocess.run(["java", "-Xss8m", "-cp", cp, "org.crforge.conformance.OracleDriver",
                           "--tables", tables], input=lines, capture_output=True, text=True,
                          encoding="utf-8")
    out = [json.loads(l) for l in proc.stdout.splitlines() if l.startswith("{")]
    if not out or not out[0].get("ready"):
        raise RuntimeError("crforge driver failed: %s" % proc.stderr[-2000:])
    return out[1:]


def normalise_crforge(frame):
    chars, proj, area = {}, [], []
    for e in frame["entities"]:
        if "row" in e:
            chars[e["id"]] = {k: e.get(k) for k in CHAR_FIELDS}
        elif e.get("kind") == "projectile":
            proj.append((e["side"], e["x"], e["y"]))
        else:
            area.append((e["side"], e["x"], e["y"]))
    return {"tick": frame["tick"], "rng": frame["rng"],
            "sides": [{k: s[k] for k in SIDE_FIELDS} for s in frame["sides"]],
            "chars": chars, "proj": sorted(proj), "area": sorted(area),
            "stopped": frame.get("stopped", False)}


def load_crforge(path, raw=False):
    """Normalised crforge frames.

    crforge observes a projectile on the step that creates it, at its launch point; crsim
    creates the same shot one step later and moves it in that step, so from the second tick on
    the two positions agree (checked on the Knight recording). A spell's projectile is created
    on the same step in both. Unless ``raw``, a crforge projectile in its first observed tick is
    moved to ``proj_new``, which crsim may lack but may not contradict (see diff_frame).
    """
    frames = []
    seen = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            frame = json.loads(line)
            norm = normalise_crforge(frame)
            ids = {e["id"] for e in frame["entities"] if e.get("kind") == "projectile"}
            if not raw:
                new = [(e["side"], e["x"], e["y"]) for e in frame["entities"]
                       if e.get("kind") == "projectile" and e["id"] not in seen]
                for p in new:
                    norm["proj"].remove(p)
                norm["proj_new"] = sorted(new)
            seen = ids
            frames.append(norm)
    return frames


def self_check(name, out_dir=None, tables=DEFAULT_TABLES):
    """crforge against itself: the driver's trace (oracle fields stripped) equals the
    checked-in recording frame for frame, and two runs are byte-identical."""
    import gzip
    out_dir = out_dir or os.path.join(SCRATCH, "oracle", "selfcheck")
    os.makedirs(out_dir, exist_ok=True)
    scenario, ticks = load_recording(name)
    shape = scenario.pop("_shape", "replay")
    path = os.path.join(REPLAYS, name + "_scenario.json")
    outs = [os.path.join(out_dir, "%s.run%d.jsonl" % (name, i)) for i in (1, 2)]
    statuses = run_crforge([(path, o, ticks, shape) for o in outs], tables)
    with open(outs[0], "rb") as a, open(outs[1], "rb") as b:
        identical = a.read() == b.read()
    with gzip.open(os.path.join(REPLAYS, name + ".jsonl.gz"), "rt", encoding="utf-8") as f:
        recorded = [json.loads(l) for l in f]
    mismatch = None
    count = 0
    with open(outs[0], encoding="utf-8") as f:
        for t, line in enumerate(f):
            frame = json.loads(line)
            for e in frame["entities"]:
                for k in ("z", "hz", "kind"):
                    e.pop(k, None)
            if "stopped" not in recorded[min(t, len(recorded) - 1)]:
                frame.pop("stopped", None)
            count += 1
            if t >= len(recorded) or frame != recorded[t]:
                mismatch = t
                break
    return {"name": name, "status": statuses[0].get("status"), "deterministic": identical,
            "frames": count, "recorded_frames": len(recorded),
            "matches_recording": mismatch is None and count == len(recorded),
            "first_mismatch": mismatch}


# ---------------------------------------------------------------------------
# crsim side
# ---------------------------------------------------------------------------

def crsim_battle(scenario):
    """A crsim Battle set up from a crforge scenario: decks, levels, seed, player words, heroes."""
    from crsim.battle import Battle
    from crsim.scenario_levels import card_levels
    ids = by_id()
    with open(GAMEDATA, encoding="utf-8") as f:
        gamedata = json.load(f)
    id_to_name = {c["id"]: c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    battle = scenario["battle"]
    decks = tuple(tuple(ids[e["d"]]["name"] for e in battle["deck%d" % s]["sp"]) for s in (0, 1))
    heroes = {ids[e["d"]]["name"] for s in (0, 1) for e in battle["deck%d" % s]["sp"]
              if e.get("el", 0) & 2}
    tower = battle["deck0"]["sc"][0].get("l", 10) + 1
    kings = tuple(h.get("kt", tower) for h in battle.get("hbd", [{}, {}]))
    words = tuple(battle["avatar%d" % s].get("accountID.lo", 0) for s in (0, 1))
    return Battle(decks=decks, levels=(tower, tower), king_levels=kings, id_base=ID_BASE,
                  card_levels=card_levels(scenario, id_to_name, gamedata), heroes=heroes,
                  seed=scenario["rndSeed"], player_words=words)


def _tower_id_map(battle):
    """crsim tower id -> crforge tower id, by side and slot."""
    mapping = {}
    for u in battle.units:
        if u.kind in ("king", "princess"):
            slot = getattr(u, "slot", "king")
            mapping[u.id] = FIRST_ID + 3 * u.side + CRFORGE_TOWER_SLOT.index(slot)
    return mapping


def normalise_crsim(battle, tower_ids):
    from crsim.tower_troops import projectiles_in_view
    chars = {}
    for u in battle.units:
        if u.removed:
            continue
        if u.dead and u.kind != "king":
            continue
        e = u.entity
        hp = u.hp
        chars[tower_ids.get(u.id, u.id)] = {
            "row": u.row, "side": u.side, "x": e.x, "y": e.y,
            "hp": hp.hit_points if hp else None, "max_hp": hp.maximum if hp else None,
            "shield": hp.shield if hp else None, "state": e.state,
            "z": e.z, "hz": e.height_offset}
    # projectiles_in_view adds the Royal Chef's pancakes, which crforge observes as projectile
    # entities (no row) from their launch point; crsim flies them in TowerTroopRuns.
    proj = sorted((p.owner.side if p.owner is not None else -1, p.x, p.y)
                  for p in projectiles_in_view(battle) if not p.dead)
    area = sorted((z.side, z.x, z.y) for z in battle.zones)
    sides = []
    for s in battle.sides:
        sides.append({"elixir": s.elixir, "hand": list(s.hand.slots),
                      "queue": list(s.hand.queue), "refill_ms": s.hand.cooldown_ms})
    return {"tick": battle.tick, "rng": battle.random.state & 0xFFFFFFFF, "sides": sides,
            "chars": chars, "proj": proj, "area": area, "stopped": bool(battle.game_over)}


def run_crsim(scenario, ticks, placed=None, stop=None):
    """Steps crsim through ``ticks`` steps with the scenario's plays; answers normalised frames.

    A play that runs on tick T (crforge ``t2``) is issued before the step that produces
    observation T+1, the convention the recordings' harness (tests/test_harness.py) uses.
    ``placed`` maps a command name (``cmdN``) to the point crforge actually put the card down
    (PlacementSearch's snap or relocation); crsim is then given that point instead of the
    requested one, so the known no-snap port gap does not mask everything after the play.
    """
    plays, abilities = plays_from_crforge_scenario(scenario)
    for p in plays:
        if placed and p["cmd"] in placed:
            p["requested"] = (p["x"], p["y"])
            p["x"], p["y"] = placed[p["cmd"]]
    battle = crsim_battle(scenario)
    tower_ids = _tower_id_map(battle)
    by_tick = {}
    for p in plays:
        by_tick.setdefault(p["tick"] + 1, []).append(("play", p))
    for a in abilities:
        by_tick.setdefault(a["tick"] + 1, []).append(("ability", a))
    frames = [normalise_crsim(battle, tower_ids)]
    results = []
    error = None
    for tick in range(1, ticks + 1):
        try:
            for kind, item in by_tick.get(tick, []):
                if kind == "play":
                    ok = bool(battle.play_card(item["side"], item["card"], item["x"], item["y"]))
                    results.append({"cmd": item["cmd"], "tick": item["tick"],
                                    "side": item["side"], "card": item["card"], "placed": ok,
                                    "x": item["x"], "y": item["y"],
                                    "requested": item.get("requested")})
                else:
                    battle.activate_ability(item["unit"])
            battle.step(continue_after_end=True)
        except Exception as exc:  # a crash is a divergence too; keep what ran
            error = "tick %d: %s: %s" % (tick, type(exc).__name__, exc)
            break
        frames.append(normalise_crsim(battle, tower_ids))
        if stop is not None and stop(frames):
            break
    return frames, results, error


def early_stop(cf, ignore, after=200):
    """A ``run_crsim`` stop rule: end ``after`` ticks past the first kept divergence."""
    ignore = set(ignore)
    state = {"first": None}

    def stop(frames):
        t = len(frames) - 1
        if state["first"] is None and t < len(cf):
            if any(diff_key(d) not in ignore for d in diff_frame(cf[t], frames[t])):
                state["first"] = t
        return state["first"] is not None and t >= state["first"] + after
    return stop


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

def diff_frame(a, b):
    """Every difference between a crforge frame ``a`` and a crsim frame ``b``."""
    diffs = []
    if a["rng"] != b["rng"]:
        diffs.append({"kind": "rng", "field": "rng", "crforge": a["rng"], "crsim": b["rng"]})
    for s in (0, 1):
        for k in SIDE_FIELDS:
            if a["sides"][s][k] != b["sides"][s][k]:
                diffs.append({"kind": "side", "side": s, "field": k,
                              "crforge": a["sides"][s][k], "crsim": b["sides"][s][k]})
    for i in sorted(set(a["chars"]) | set(b["chars"])):
        ea, eb = a["chars"].get(i), b["chars"].get(i)
        if ea is None:
            diffs.append({"kind": "extra_in_crsim", "id": i, "row": eb["row"], "field": "exists",
                          "crforge": None, "crsim": [eb["x"], eb["y"]]})
        elif eb is None:
            diffs.append({"kind": "missing_in_crsim", "id": i, "row": ea["row"],
                          "field": "exists", "crforge": [ea["x"], ea["y"]], "crsim": None})
        else:
            for k in CHAR_FIELDS:
                if ea[k] != eb[k]:
                    diffs.append({"kind": "char", "id": i, "row": ea["row"], "field": k,
                                  "crforge": ea[k], "crsim": eb[k]})
    # A crforge projectile in its first observed tick may be missing from crsim (crsim creates
    # a troop's or tower's shot one step later, already moved), but every crsim projectile must
    # match one of crforge's and every older crforge projectile must be in crsim.
    if a.get("proj_new"):
        from collections import Counter
        old, new, ours = Counter(a["proj"]), Counter(a["proj_new"]), Counter(b["proj"])
        if (ours - (old + new)) or (old - ours):
            diffs.append({"kind": "proj", "field": "proj",
                          "crforge": sorted(a["proj"] + a["proj_new"])[:6],
                          "crsim": b["proj"][:6],
                          "count": [len(a["proj"]) + len(a["proj_new"]), len(b["proj"])]})
    elif a["proj"] != b["proj"]:
        diffs.append({"kind": "proj", "field": "proj", "crforge": a["proj"][:6],
                      "crsim": b["proj"][:6], "count": [len(a["proj"]), len(b["proj"])]})
    for k in ("area",):
        if a[k] != b[k]:
            diffs.append({"kind": k, "field": k, "crforge": a[k][:6], "crsim": b[k][:6],
                          "count": [len(a[k]), len(b[k])]})
    return diffs


def diff_key(d):
    """The channel a diff belongs to: ``Row:field``, ``side:field``, ``rng``, ``proj`` ..."""
    if d["kind"] == "char":
        return "%s:%s" % (d["row"], d["field"])
    if d["kind"] in ("missing_in_crsim", "extra_in_crsim"):
        return "%s:%s" % (d["kind"], d["row"])
    if d["kind"] == "side":
        return "side:%s" % d["field"]
    return d["kind"]


def compare(cf, cs, window=3, ignore=()):
    """The first divergent tick and its diffs, with a window of the involved entities.

    ``ignore`` names channels (see :func:`diff_key`) left out of the first-divergence search;
    ``channels`` still records the first tick of every channel seen up to 200 ticks past the
    first divergence, ignored ones included.
    """
    n = min(len(cf), len(cs))
    ignore = set(ignore)
    channels = {}
    first = None
    for t in range(n):
        diffs = diff_frame(cf[t], cs[t])
        for d in diffs:
            channels.setdefault(diff_key(d), t)
        kept = [d for d in diffs if diff_key(d) not in ignore]
        if kept:
            first = (t, kept)
            for u in range(t + 1, min(n, t + 200)):
                for d in diff_frame(cf[u], cs[u]):
                    channels.setdefault(diff_key(d), u)
            break
    if first is None:
        return {"agree": True, "first_tick": None, "diffs": [], "window": [],
                "compared_ticks": n, "channels": channels}
    t, diffs = first
    ids = sorted({d["id"] for d in diffs if "id" in d})[:6]
    rows = []
    for u in range(max(0, t - window), min(n, t + window + 1)):
        for i in ids:
            rows.append({"tick": u, "id": i, "crforge": cf[u]["chars"].get(i),
                         "crsim": cs[u]["chars"].get(i)})
    return {"agree": False, "first_tick": t, "diffs": diffs, "window": rows,
            "compared_ticks": n, "channels": channels}


def classify(result):
    """One group key for a first divergence: what diverged first, on which row."""
    if result.get("agree"):
        return "agree"
    diffs = result["diffs"]
    chars = [d for d in diffs if d["kind"] in ("char", "missing_in_crsim", "extra_in_crsim")]
    # Prefer a unit-level cause over the global symptoms (rng, elixir) when both appear at once.
    if chars:
        # The same row missing under one id and present under another, at the same point: crsim
        # numbered it differently (crsim spends character ids on projectiles and hits, crforge
        # keeps projectiles in their own id space).
        missing = {(d["row"], tuple(d["crforge"])) for d in chars
                   if d["kind"] == "missing_in_crsim"}
        for d in chars:
            if d["kind"] == "extra_in_crsim" and (d["row"], tuple(d["crsim"])) in missing:
                return "id_shift:%s" % d["row"]
        d = chars[0]
        field = d["field"]
        if field in ("x", "y"):
            field = "position"
        if d["kind"] != "char":
            return "%s:%s" % (d["kind"], d["row"])
        return "%s:%s" % (d["row"], field)
    d = diffs[0]
    if d["kind"] == "side":
        return "side:%s" % d["field"]
    return d["kind"]


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------

def run_scenarios(items, out_dir, tables=DEFAULT_TABLES, window=3, keep_frames=False,
                  ignore=(), snap=True):
    """Runs ``[(name, scenario_dict, ticks)]`` in both engines; answers one report each."""
    os.makedirs(out_dir, exist_ok=True)
    jobs = []
    for name, scenario, ticks in items:
        path = os.path.join(out_dir, name + ".scenario.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(scenario, f, indent=1)
        jobs.append((path, os.path.join(out_dir, name + ".crforge.jsonl"), ticks,
                     scenario.get("_shape", "replay")))
    # The shape key is the oracle's own; crforge refuses unknown top-level keys.
    for (path, _, _, _), (_, scenario, _) in zip(jobs, items):
        if "_shape" in scenario:
            clean = {k: v for k, v in scenario.items() if k != "_shape"}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(clean, f, indent=1)
    statuses = run_crforge(jobs, tables)
    reports = []
    for (name, scenario, ticks), job, status in zip(items, jobs, statuses):
        report = {"name": name, "crforge_status": status.get("status"),
                  "crforge_error": status.get("error"), "crforge_plays": status.get("plays")}
        if not os.path.exists(job[1]) or os.path.getsize(job[1]) == 0:
            report["result"] = {"agree": False, "first_tick": None, "diffs": [],
                                "error": "no crforge trace"}
            report["group"] = "crforge_failed"
            reports.append(report)
            continue
        cf = load_crforge(job[1])
        clean = {k: v for k, v in scenario.items() if k != "_shape"}
        placed = None
        if snap:
            placed = {p["name"]: (p["x"], p["y"]) for p in (status.get("plays") or [])
                      if p.get("placed") and "x" in p}
        cs, results, error = run_crsim(clean, len(cf) - 1, placed,
                                       None if keep_frames else early_stop(cf, ignore))
        report["crsim_plays"] = results
        report["crsim_error"] = error
        # Plays the two engines did not both accept, and points crforge moved (the port has
        # no PlacementSearch; with snap on crsim is handed crforge's point).
        cf_placed = {p["name"]: p for p in (status.get("plays") or [])}
        report["play_mismatch"] = [
            {"cmd": r["cmd"], "card": r["card"], "tick": r["tick"],
             "crforge": bool(cf_placed.get(r["cmd"], {}).get("placed")), "crsim": r["placed"]}
            for r in results if bool(cf_placed.get(r["cmd"], {}).get("placed")) != r["placed"]]
        report["relocated"] = [
            {"cmd": r["cmd"], "card": r["card"], "requested": r["requested"],
             "placed": [r["x"], r["y"]]}
            for r in results if r.get("requested") and tuple(r["requested"]) != (r["x"], r["y"])]
        result = compare(cf, cs, window, ignore)
        if result["agree"] and error:
            result = {"agree": False, "first_tick": len(cs), "diffs": [
                {"kind": "crsim_crash", "field": "crash", "crforge": None, "crsim": error}],
                "window": [], "compared_ticks": len(cs)}
        report["result"] = result
        report["group"] = "crsim_crash" if (not result["agree"] and result["diffs"]
                                            and result["diffs"][0]["kind"] == "crsim_crash") \
            else classify(result)
        report["ticks"] = {"crforge": len(cf) - 1, "crsim": len(cs) - 1}
        if keep_frames:
            with open(os.path.join(out_dir, name + ".normalised.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"crforge": [_jsonable(x) for x in cf],
                           "crsim": [_jsonable(x) for x in cs]}, f)
        with open(os.path.join(out_dir, name + ".report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, indent=1, default=str)
        reports.append(report)
    return reports


def _jsonable(frame):
    out = dict(frame)
    out["chars"] = {str(k): v for k, v in frame["chars"].items()}
    return out


def format_report(report, max_diffs=12):
    r = report["result"]
    lines = ["== %s: crforge %s (%s ticks), crsim %s ticks" % (
        report["name"], report["crforge_status"], report.get("ticks", {}).get("crforge"),
        report.get("ticks", {}).get("crsim"))]
    if report.get("crforge_error"):
        lines.append("   crforge: %s" % report["crforge_error"])
    if report.get("crsim_error"):
        lines.append("   crsim:   %s" % report["crsim_error"])
    if report.get("relocated"):
        lines.append("   crforge moved %d play(s) (crsim given crforge's point): %s" % (
            len(report["relocated"]), ", ".join("%s %s->%s" % (p["card"], p["requested"],
                                                               p["placed"])
                                                for p in report["relocated"][:4])))
    for m in report.get("play_mismatch", []):
        lines.append("   PLAY MISMATCH %s %s tick %s: crforge placed=%s crsim placed=%s" % (
            m["cmd"], m["card"], m["tick"], m["crforge"], m["crsim"]))
    if r.get("agree"):
        lines.append("   AGREE on all %d compared ticks" % r["compared_ticks"])
        return "\n".join(lines)
    lines.append("   FIRST DIVERGENCE tick %s  group=%s" % (r.get("first_tick"), report["group"]))
    for d in r["diffs"][:max_diffs]:
        who = ("id=%s %s " % (d["id"], d.get("row"))) if "id" in d else (
            "side=%s " % d["side"] if "side" in d else "")
        lines.append("   %s%s: crforge=%s crsim=%s" % (who, d["field"], d["crforge"], d["crsim"]))
    if len(r["diffs"]) > max_diffs:
        lines.append("   ... %d more" % (len(r["diffs"]) - max_diffs))
    if r.get("channels"):
        chans = sorted(r["channels"].items(), key=lambda kv: (kv[1], kv[0]))
        lines.append("   channels (first tick): " + ", ".join(
            "%s@%d" % kv for kv in chans[:14]) + (" ..." if len(chans) > 14 else ""))
    for row in r.get("window", [])[:24]:
        def short(e):
            return None if e is None else "%s(%s,%s) hp=%s st=%s z=%s" % (
                e["row"], e["x"], e["y"], e["hp"], e["state"], e["z"])
        lines.append("   t=%d id=%d  crforge=%s | crsim=%s" % (
            row["tick"], row["id"], short(row["crforge"]), short(row["crsim"])))
    return "\n".join(lines)


def load_recording(name):
    with open(os.path.join(REPLAYS, name + "_scenario.json"), encoding="utf-8") as f:
        scenario = json.load(f)
    with open(os.path.join(REPLAYS, name + "_reference.json"), encoding="utf-8") as f:
        reference = json.load(f)
    ticks = int(reference["ticks"])
    if name == "knight":
        scenario["_shape"] = "generated"
    return scenario, ticks


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--spec", help="oracle scenario spec (JSON)")
    g.add_argument("--scenario", help="a crforge scenario.json")
    g.add_argument("--recording", help="a checked-in recording: knight, real_ladder, ...")
    g.add_argument("--self-check", action="store_true",
                   help="crforge vs itself and the three checked-in recordings, then exit")
    ap.add_argument("--ticks", type=int, help="horizon (default: the spec's / recording's)")
    ap.add_argument("--shape", default=None, help="crforge scenario shape: replay|generated")
    ap.add_argument("--out", default=os.path.join(SCRATCH, "oracle"))
    ap.add_argument("--window", type=int, default=3)
    ap.add_argument("--tables", default=DEFAULT_TABLES)
    ap.add_argument("--ignore", default=None,
                    help="comma-separated channels (e.g. PrincessTower:state,rng) left out of "
                         "the first-divergence search; default %s, '' for none"
                         % ",".join(DEFAULT_IGNORE))
    ap.add_argument("--raw-points", action="store_true",
                    help="give crsim the requested point, not the point crforge placed the card")
    ap.add_argument("--keep-frames", action="store_true",
                    help="also write both normalised per-tick traces as <name>.normalised.json")
    args = ap.parse_args(argv)
    if args.self_check:
        ok = True
        for name in ("knight", "real_ladder", "scripted_ladder"):
            r = self_check(name, tables=args.tables)
            print(json.dumps(r))
            ok = ok and r["deterministic"] and r["matches_recording"]
        return 0 if ok else 1
    ignore = [c for c in args.ignore.split(",") if c] if args.ignore is not None \
        else list(DEFAULT_IGNORE)
    if args.spec:
        with open(args.spec, encoding="utf-8") as f:
            spec = json.load(f)
        scenario = scenario_from_spec(spec)
        name = spec.get("name", os.path.splitext(os.path.basename(args.spec))[0])
        ticks = args.ticks or spec.get("ticks", 1200)
    elif args.scenario:
        with open(args.scenario, encoding="utf-8") as f:
            scenario = json.load(f)
        name = os.path.splitext(os.path.basename(args.scenario))[0]
        ticks = args.ticks or scenario.get("endTick", 1200)
    else:
        scenario, ticks = load_recording(args.recording)
        name = args.recording
        ticks = args.ticks or ticks
    if args.shape:
        scenario["_shape"] = args.shape
    report = run_scenarios([(name, scenario, ticks)], args.out, args.tables, args.window,
                           args.keep_frames, ignore, snap=not args.raw_points)[0]
    print(format_report(report))
    return 0 if report["result"].get("agree") else 1


if __name__ == "__main__":
    sys.exit(main())
