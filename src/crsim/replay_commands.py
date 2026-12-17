# Built from the checked-in 16.635.8 replay scenarios under crsim/tests/data/replays.
"""Turn a recorded scenario's commands into ``tick -> (side, card, x, y)`` plays.

A command carries no side of its own, so the side is read from the recording's
own evidence, strongest first:

1. the decks: a card only one side's deck holds was played by that side;
2. the hands: the side whose frame hand held the card at ``tick - 1`` and no
   longer holds it at ``tick`` played it (mirror cards in both decks);
3. the bodies: a new entity on that tick whose row is the card's body (or its
   hero row), each entity paired with at most one command;
4. the position: ``y < 16000`` is side 0's half.

Pairing commands with new entities purely by position in the tick's list was
wrong whenever one of the commands was an effect-only spell (Arrows, Zap...):
it spawns no body, so it took another command's body, or another unit's spawn,
and with it that body's side.
"""

from .card_aliases import hero_card
from .card_data_all import HERO_CARD_PROJECTILES, HERO_CARDS, resolve as resolve_card_row

# The river: a point below it is on side 0's half.
_HALF_Y = 16000


def _body_rows(card):
    """The entity rows a play of `card` can create on its tick."""
    rows = {card}
    try:
        row = resolve_card_row(card)
    except (KeyError, TypeError, ValueError):
        return rows
    rows.add(row)
    # A hero play's body (HERO_CARDS: Knight -> KnightHero, Goblins ->
    # GoblinHero). The hero Barbarian Barrel's barbarian stands only at the end
    # of its roll, not on the play tick, as the plain barrel's Barbarian.
    hero = hero_card(card)
    if hero is not None and hero not in HERO_CARD_PROJECTILES:
        rows.add(HERO_CARDS[hero])
    return rows


def _deck_ids(scenario, side):
    try:
        return [entry["d"] for entry in scenario["battle"]["deck%d" % side]["sp"]]
    except (KeyError, TypeError):
        return None


def _side_from_hands(frames, tick, card_id, decks):
    """The single side whose hand lost `card_id` on `tick`, or None."""
    if tick < 1 or tick >= len(frames):
        return None
    found = []
    for side in (0, 1):
        deck = decks[side]
        if not deck or card_id not in deck:
            continue
        try:
            before = frames[tick - 1]["sides"][side]["hand"]
            after = frames[tick]["sides"][side]["hand"]
        except (KeyError, IndexError, TypeError):
            return None
        indices = [index for index, entry in enumerate(deck) if entry == card_id]
        if any(index in before and index not in after for index in indices):
            found.append(side)
    return found[0] if len(found) == 1 else None


def plays_from_scenario(frames, scenario, id_to_name):
    """Returns ``(plays, abilities)`` keyed by the tick the command lands on."""
    decks = [_deck_ids(scenario, side) for side in (0, 1)]
    by_tick = {}
    for command in scenario["cmd"]:
        c = command["c"]
        tick = (c.get("t2") or c["t"]) + 1
        group = by_tick.setdefault(tick, {"abilities": [], "commands": []})
        if "cgid" in c:
            group["abilities"].append(c["cgid"])
            continue
        if "sel" not in c or "os" not in c["sel"]:
            continue
        card_id = c["sel"]["os"]
        group["commands"].append((card_id, id_to_name[card_id], c["px"], c["py"]))

    plays = {}
    abilities = {}
    for tick, group in by_tick.items():
        if group["abilities"]:
            abilities[tick] = group["abilities"]
        if tick >= len(frames) or not group["commands"]:
            continue
        previous = {e["id"] for e in frames[tick - 1]["entities"]}
        new = sorted((e for e in frames[tick]["entities"]
                      if e["id"] not in previous and e.get("row") is not None),
                     key=lambda e: e["id"])
        used = set()
        for card_id, card, x, y in group["commands"]:
            holders = [side for side in (0, 1)
                       if decks[side] is not None and card_id in decks[side]]
            side = holders[0] if len(holders) == 1 else None
            if side is None:
                side = _side_from_hands(frames, tick, card_id, decks)
            # The command's own body: never available to a later command.
            rows = _body_rows(card)
            matches = [e for e in new if e["id"] not in used and e["row"] in rows
                       and (side is None or e["side"] == side)]
            if matches:
                # The body nearest the command's point, then the lowest id.
                body = min(matches, key=lambda e: (abs(e.get("x", x) - x)
                                                   + abs(e.get("y", y) - y),
                                                   e["id"]))
                used.add(body["id"])
                if side is None:
                    side = body["side"]
            if side is None:
                side = 0 if y < _HALF_Y else 1
            plays.setdefault(tick, []).append((side, card, x, y))
    return plays, abilities
