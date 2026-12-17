"""Shorter or differently worded requests for the decision model (``DecisionConfig.prompt``).

Each variant rewrites the finished default request (``full``) and reads nothing else from
the game, so it can show nothing the default does not. Keys it does not know (a new
simulated outcome, a game plan) are carried over as they are. Each variant changes one thing:

``compact``  the same facts as short lines; text that never changes comes first.
``facts``    compact + what each card in hand or on the board targets, its health and damage.
``words``    compact with the options as sentences instead of JSON.
``minimal``  compact without the board: what does seeing the board add?
``near``     compact + distances (unit to the tower it threatens, play to the closest enemy),
             because small models are poor at geometry from coordinates.
``versus``   words with each outcome given relative to waiting, because most options differ
             by a few hundredths and the difference is what the choice turns on.

``python -m crsim.rl.decision_prompts full.jsonl OUTDIR`` rewrites saved request bodies.
"""

import json
import math
import os
import sys
from functools import lru_cache

from crsim import scaling
from crsim.battle import TOWER_POSITIONS, resolve_card_row
from crsim.card_data_all import CARDS, PROJECTILES, SPAWN_ALL, SPELLS
from crsim.rl import bots as B

VARIANTS = ("compact", "facts", "words", "minimal", "near", "versus")
PROMPTS = ("full",) + VARIANTS
LEVEL = 11                          # tournament level, for the health and damage classes

RULES = (                           # decision.BRIEFING, cut to a third: change the two together
    "Clash Royale, real-time 1v1. Destroy more towers than you lose; destroying the king tower wins at once. "
    "A princess tower guards each lane, the king tower is behind. Elixir above 10 is lost; stopping a play for "
    "less than it cost puts us ahead. Our deck: HogRider (win condition, hits only buildings), Musketeer, "
    "Knight, Cannon, IceSpirits, Skeletons, Fireball, Log. Plan: stop real threats first, as cheaply as "
    "possible. A central Cannon pulls troops that only attack buildings. Send the Hog when its counters are out "
    "of hand or they are low on elixir, not alone into a counter unless about to leak. Use spells for "
    "good value or to finish a tower. With no threat, cycle cheap cards rather than sit at 10, else wait."
)
PLACES = ("Positions are x,y in an 18x32 arena: we are at low y; ground troops cross the river (y 16) at two "
          "bridges.")
BOARD = "Units are on the ground and unhurt unless stated."
SIMULATED = ("Simulated %s s ahead against a guessed enemy hand: lost = damage to our towers, dealt = to theirs "
             "(%s if not given), balance = towers, units and elixir, -100 bad to 100 good. It can be wrong.")
CLASSES = ("Health: very low dies to Log, low to Fireball, medium to both together, high and very high to "
           "neither. Damage is per second.")
QUESTION = "Choose the option that most improves our chance of winning."
_SHORT = {"our_tower_damage": "lost", "enemy_tower_damage": "dealt"}


def _dump(v):
    return json.dumps(v, separators=(",", ":"))


def _pct(f):
    return "destroyed" if f == 0 and isinstance(f, int) else "%d%%" % round(100 * f)


def _xy(at):
    return "%g,%g" % tuple(at)


# -- card facts, from the engine's tables ----------------------------------------------

def _at_level(value, rarity):
    table = scaling.BY_NAME.get(rarity, scaling.COMMON)
    level = scaling.PackedLevel.from_level(max(LEVEL, table.first_level()), table)
    return scaling.scale(None, value, level, scaling.CARD_HITPOINTS, table)


def _spell_damage(name):
    s = SPELLS[name]
    return _at_level(s.get("damage") or 0, s.get("rarity"))


@lru_cache(maxsize=None)
def card_facts(card):
    """One line on a card or unit; None when the tables say nothing about it."""
    row = resolve_card_row(card)
    c = CARDS.get(row) or CARDS.get(card)
    if c is None or not c.get("hitpoints"):
        s = SPELLS.get(card)
        if s is None:
            return None
        info, hit = B.card_info(card, 0, True), _spell_damage(card)
        out = ["spell", "hits ground only" if info.ground_only else "hits ground and air"]
        cut = s.get("crown_tower_damage_percent")
        if hit and cut and s.get("waves", 1) == 1:
            out.append("%d damage, %d to a tower" % (hit, -(-hit * (100 + cut) // 100)))
        return ", ".join(out)
    get, rarity = (lambda k: c.get(k) or 0), c.get("rarity")
    shot = PROJECTILES.get(c.get("projectile") or "") or {}
    # The last stage of a ramping beam; every pellet of a spread shot.
    hit = (get("variable_damage3") or get("damage") or shot.get("damage") or 0) * max(get("multiple_projectiles"), 1)
    out = [] if not (hit or get("speed")) else [        # a building that does not shoot targets nothing
        "targets " + ("buildings only" if get("target_only_buildings") else
                      "ground and air" if get("attacks_air") else "ground only")]
    out += [word for word, yes in (("flying", get("flying_height")), ("building", not get("speed")),
                                   ("ranged", get("range") >= 3000),
                                   ("splash", get("area_damage_radius") or shot.get("radius"))) if yes]
    n = sum(k for r, k, _ in (SPAWN_ALL.get(card) or {}).get("children", ()) if r == row)
    if n > 1:
        out.append("%d units" % n)
    hp, log, fireball = _at_level(get("hitpoints"), rarity), _spell_damage("Log"), _spell_damage("Fireball")
    out.append(("very low" if hp <= log else "low" if hp <= fireball else "medium" if hp <= log + fireball
                else "high" if hp < 2500 else "very high") + " health")
    if hit and get("kamikaze"):
        out.append("hits once and dies")
    elif hit and get("hit_speed"):
        dps = _at_level(hit, rarity) * 1000 / get("hit_speed")
        out.append(("low" if dps < 100 else "medium" if dps < 250 else "high") + " damage")
    return ", ".join(out)


# -- the board ---------------------------------------------------------------------------

def _units(units, towers=None):
    """Units of one kind, lane and side share an entry; ``towers``: ours, to add distances."""
    groups = {}
    for u in units:
        kind = u["unit"] + (" (flying)" if u["flies"] else "") + (" (building)" if u["building"] else "")
        text = _xy(u["at"]) + ("" if u["health"] == 1 else " " + _pct(u["health"]))
        if towers is not None and not u["building"]:
            slot = u["lane"] if towers[u["lane"]] else "king"
            x, y = TOWER_POSITIONS[0][slot]
            text += " (%.1f from our %s tower)" % (math.dist(u["at"], (x / 1000, y / 1000)), slot)
        groups.setdefault((kind, u["lane"], u["side"]), []).append(text)
    return "; ".join("%s%s %s, %s side %s" % (
        "%d " % len(at) if len(at) > 1 else "", kind, lane, "our" if side == "ours" else "their", " | ".join(at))
        for (kind, lane, side), at in groups.items()) or "none"


_KNOWN = {"elixir", "hand", "towers", "units", "elixir_estimate", "cards_seen", "last_plays",
          "hog_counters_maybe_in_hand"}


def _board(state, name):
    mine, enemy = state["mine"], state["enemy"]

    def towers(side):
        hurt = ["%s %s" % (k, _pct(v)) for k, v in side["towers"].items() if v != 1]
        return "towers unhurt" + (" except " + ", ".join(hurt) if hurt else "")

    def cards(key):
        return ", ".join(enemy[key]) or "none"
    hand = ", ".join("%s %d%s" % (h["card"], h["cost"], "" if h["affordable"] else " (not yet)")
                     for h in mine["hand"])
    theirs = towers(enemy)
    if "elixir_estimate" in enemy:
        theirs = "about %s elixir; %s; seen %s; last plays %s; Hog counters maybe in hand: %s" % (
            enemy["elixir_estimate"], theirs, cards("cards_seen"), cards("last_plays"),
            cards("hog_counters_maybe_in_hand"))
    out = {"we": "%d s, %s; %s elixir; %s; hand (cost) %s; units: %s" % (
               state["time_s"], state["phase"], mine["elixir"], towers(mine), hand, _units(mine["units"])),
           "enemy": "%s; units: %s" % (theirs, _units(enemy["units"], mine["towers"] if name == "near" else None))}
    for label, side in (("our_", mine), ("enemy_", enemy)):
        out.update({label + k: v for k, v in side.items() if k not in _KNOWN})
    if name == "facts":
        known = dict.fromkeys([h["card"] for h in mine["hand"]] + [u["unit"] for s in (mine, enemy) for u in s["units"]])
        out["cards"] = "; ".join("%s: %s" % (c, card_facts(c)) for c in known if card_facts(c))
    return out


# -- the options ---------------------------------------------------------------------------

def _sim(d):
    """The simulated outcome under short names, balances as whole hundredths (fewer tokens)."""
    return {_SHORT.get(k, k): round(100 * v) if k.endswith("balance") else v
            for k, v in d.get("simulated", {}).items()}


def _plain(d):
    return ", ".join("%s %s" % (k.replace("_", " "), v if isinstance(v, (int, float, str)) else _dump(v))
                     for k, v in d.items())


def _option(d, name, enemies, wait):
    sim, idle = _sim(d), "at" not in d
    rest = {k: v for k, v in d.items() if k not in ("play", "cost", "at", "where", "simulated")}
    if name == "near" and enemies and not idle:
        u = min(enemies, key=lambda u: math.dist(u["at"], d["at"]))
        rest["closest_enemy"] = "%s, %.1f tiles" % (u["unit"], math.dist(u["at"], d["at"]))
    start = ""
    if name == "versus" and wait and not idle:
        start = "Compared with waiting: "
        sim = {k: v - wait[k] if k in wait and isinstance(v, (int, float)) else v for k, v in sim.items()}
        sim = {k: "%+g" % v if isinstance(v, (int, float)) else v for k, v in sim.items() if v != 0} \
            or {"no": "difference"}
    else:
        sim = {k: v for k, v in sim.items() if v != 0 or name == "versus" or k not in ("lost", "dealt")}
    if name not in ("words", "versus"):
        play = "nothing" if idle else "%s (%d) %s %s" % (
            d["play"], d["cost"], _xy(d["at"]), d["where"].replace("near ", ""))
        return _dump({"play": play, **rest, **sim})
    play = "Play nothing and keep the elixir." if idle else "Play %s for %d elixir at %s, %s." % (
        d["play"], d["cost"], _xy(d["at"]), d["where"])
    out = [play] + (["%s." % _plain(rest)] if rest else []) + (["%s%s." % (start, _plain(sim))] if sim else [])
    return " ".join(t[0].upper() + t[1:] for t in out)


# -- the request -----------------------------------------------------------------------------

def render(name, state, instructions, criteria):
    """The default request rewritten as variant ``name``: (state, instructions, criteria)."""
    if name == "full":
        return state, instructions, criteria
    if name not in VARIANTS:
        raise ValueError("unknown prompt %r (choose from %s)" % (name, ", ".join(PROMPTS)))
    from crsim.rl import decision as D
    extra = instructions.replace(D.INSTRUCTIONS, "", 1)          # a question of someone else's: kept
    head, tail = D.LOOKAHEAD_INSTRUCTIONS.split("%.1f")
    seconds = None
    if head in extra and tail in extra:
        before, rest = extra.split(head, 1)
        seconds, after = rest.split(tail, 1)
        extra = before + after
    board = name != "minimal"
    notes = ([RULES] if "briefing" in state else []) + [PLACES]
    if board:
        notes.append(BOARD)
    if seconds:
        notes.append(SIMULATED % (seconds, "as when waiting" if name == "versus" else "0"))
    if name == "facts":
        notes.append(CLASSES)
    out = {"game": " ".join(notes)}
    out.update({k: v for k, v in state.items() if k not in ("briefing", "time_s", "phase", "mine", "enemy")})
    if board:
        out.update(_board(state, name))
    options = {}
    for k, v in criteria.items():
        d = json.loads(v) if v.startswith("{") else None
        options[k] = d if isinstance(d, dict) and "play" in d else None     # None: plain text, kept
    wait = next((_sim(d) for d in options.values() if d and "at" not in d), None)
    return out, QUESTION + extra, {k: criteria[k] if d is None else _option(d, name, state["enemy"]["units"], wait)
                                   for k, d in options.items()}


def rewrite(body, name):
    """A saved request body as variant ``name``."""
    questions = {}
    for q, spec in body["questions"].items():
        state, instructions, criteria = render(name, body["state"], spec["instructions"], spec["criteria"])
        questions[q] = {**spec, "instructions": instructions, "criteria": criteria}
    return {**body, "state": state, "questions": questions}


if __name__ == "__main__":
    source, outdir = sys.argv[1:]
    os.makedirs(outdir, exist_ok=True)
    with open(source, encoding="utf8") as f:
        bodies = [json.loads(line) for line in f]
    for variant in PROMPTS:
        with open(os.path.join(outdir, variant + ".jsonl"), "w", encoding="utf8", newline="\n") as f:
            f.writelines(json.dumps(rewrite(b, variant)) + "\n" for b in bodies)
