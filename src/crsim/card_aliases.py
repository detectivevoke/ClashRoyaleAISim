# One canonical card-name resolution for the perception bridge.
#
# docs/CONTRACT.md D2, D5 and the D9 engine remainder: the vision log writes card
# keys ("the-log", "royal-recruits", "ronin"), BRIDGE_API says display names
# ("The Log") are accepted too, and the engine's own decks use curated rows
# ("FireballSpell", "LogProjectileRolling", "Skeleton").  card_data_all.resolve
# answers each spelling on its own, so one card could land on two rows (D2), a
# deck row could not be named by its card's key (D5), and some keys resolved to a
# wrong row or none at all (D9).
#
# This module is pure: it reads the shipped tables only (src/crsim/data/legacy/
# gamedata.json for the card list, card_data_all / card_data for rows) and never
# touches a Battle.  The bridge hooks that route through it are in
# the development notes.
"""Canonical card identity and play row for every spelling of a card.

Three questions, three functions:

* ``shipped_card(card)`` - which real card (gamedata ``name``) a spelling means,
  or ``None``.
* ``play_row(card)`` - the row the bridge places for a play of it.  Every
  spelling of one card gives the same row, except an explicit row name or a
  numeric id, which keep their own identity (as ``bridge.card_name`` documents).
* ``same_card(a, b)`` - whether two spellings name one card (a deck slot match).
"""

import json
import os
import re

from .card_data import CARDS as CURATED
from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import HERO_CARDS, PROJECTILES, SPELL_CARDS, SPELLS
from .card_data_all import resolve as resolve_row

# The curated deck rows (card_data.py, the engine's default deck) are rows of a
# shipped card that the gamedata names differently.  FireballSpell and
# LogProjectileRolling are the projectile rows the Fireball / The Log cards fire
# (card_data_all.SPELLS["Fireball"]["projectile"] == "FireballSpell", and
# likewise for Log); card_data.SPAWN["Skeleton"] is the Skeletons card (count 3).
DECK_ROW_CARDS = {
    "FireballSpell": "Fireball",
    "LogProjectileRolling": "Log",
    "Skeleton": "Skeletons",
}

# The row a *card spelling* (key or display name) of these cards places.  The
# Log: the display name has always resolved to the rolling projectile row
# (card_data_all.OVERRIDES["The Log"]) and so does the engine's own deck; the
# key resolved to the SPELLS row instead, which reads the Legendary level table
# at the wrong index (tests/test_spell_tower_damage.py: 614 damage / 123 tower
# at level 11 against the rolling row's 290 / 58).  One card, one row: the
# rolling row, the one the default deck and the display name already play.
CARD_PLAY_ROWS = {
    "Log": "LogProjectileRolling",
}

# Detector card keys with a shipped stats row but no alias and no gamedata card
# (the D9 engine remainder).  Each row is in card_data_all.CARDS; the real-game
# identity is src/crsim/data/real_game/real_game_stats.json.
#   ronin          -> Ronin          data/tables/csv_logic__characters__ronin.toml
#                                    [CHARACTER.Ronin]; real_game_stats "Ronin"
#   minion-giant   -> MinionGiant    data/tables/csv_logic__characters__minion_giant.toml;
#                                    real_game_stats "Minion Giant"
#   goblin-brawler -> GoblinBrawler  Goblin Cage's DeathSpawnCharacter
#                                    (csv_logic__characters__goblincage.toml:8, :48)
#   baby-goblin    -> BabyGoblin     BabyGoblin_Projectile.spawn_character;
#                                    real_game_stats "Baby Goblins" (Tower Troop)
# vines and rocket-silo have no stats row (Vines is only an AEO block in
# csv_logic__characters__vines.toml; GoblinRocketSilo is a gamedata card with no
# CARDS row), so they stay unplaceable until their content lands.
BOARD_ROWS = {
    "ronin": "Ronin",
    "minion-giant": "MinionGiant",
    "goblin-brawler": "GoblinBrawler",
    "baby-goblin": "BabyGoblin",
}

_GAMEDATA = None


def card_key(card):
    """The repo's card key (vision/harness/events.card_key): lowercase, hyphens."""
    text = str(card or "").strip().lower().replace("_", "-")
    if " " in text:
        text = "-".join(text.split())
    while "--" in text:
        text = text.replace("--", "-")
    return text.strip("-")


def normalize(name):
    """card_data_all.normalize: lowercase alphanumerics only."""
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _gamedata_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "crsim", "data", "legacy", "gamedata.json")


def _load():
    """(names_by_id, ids_by_name, by_english_key, by_normalized_name)."""
    global _GAMEDATA
    if _GAMEDATA is not None:
        return _GAMEDATA
    with open(_gamedata_path(), encoding="utf-8") as stream:
        gamedata = json.load(stream)
    names_by_id = {}
    for item in gamedata["items"]["spells"]:
        if item.get("id") is None or not item.get("name"):
            continue
        names_by_id[int(item["id"])] = (item["name"], item.get("englishName") or "")
    by_english = {}
    by_normal = {}
    # Base cards first: a variant name ("RoyalRecruits_Chess",
    # "SkeletonWarriors_SpookyChess") shares its English name with the base
    # card and must never win the key.  Ties go to the lowest id.
    ordered = sorted(names_by_id.items(),
                     key=lambda item: ("_" in item[1][0], item[0]))
    for cid, (name, english) in ordered:
        if english:
            by_english.setdefault(card_key(english), name)
        by_normal.setdefault(normalize(name), name)
    # A run-together English name ("thelog", "royalrecruits") is the same
    # spelling with its separators dropped; the gamedata name wins a clash.
    for cid, (name, english) in ordered:
        if english:
            by_normal.setdefault(normalize(english), name)
    ids_by_name = {name: cid for cid, (name, _english) in names_by_id.items()}
    _GAMEDATA = ({cid: name for cid, (name, _e) in names_by_id.items()},
                 ids_by_name, by_english, by_normal)
    return _GAMEDATA


def _is_row(name):
    """Whether a string is itself a table row the engine can place."""
    return (name in ALL_CARDS or name in CURATED or name in SPELLS
            or name in PROJECTILES or name in SPELL_CARDS)


def shipped_card(card):
    """The shipped gamedata card ``name`` a spelling means, or ``None``.

    Accepts a numeric id, a gamedata name, a curated deck row, a vision card key
    or an English display name.  Evolution/hero variant keys are not stripped:
    vision maps detector classes to cards before logging
    (spawn.card_for_class).  A body row that is not itself a card (``Recruit``,
    ``Minion``) answers ``None``.
    """
    names_by_id, ids_by_name, by_english, by_normal = _load()
    if isinstance(card, bool):
        return None
    if isinstance(card, int):
        return names_by_id.get(card)
    if not isinstance(card, str) or not card.strip():
        return None
    if card in ids_by_name:
        return card
    if card in DECK_ROW_CARDS:
        return DECK_ROW_CARDS[card]
    key = card_key(card)
    if key in by_english:
        return by_english[key]
    return by_normal.get(normalize(key))


def legacy_play_row(card):
    """The row ``Bridge.inject`` places today (bridge.py, before the hook)."""
    if isinstance(card, int) and not isinstance(card, bool):
        names_by_id = _load()[0]
        if card not in names_by_id:
            raise KeyError("no card with id %r in the shipped tables" % (card,))
        return names_by_id[card]
    if card in SPELL_CARDS:
        return card
    return resolve_row(card)


def _card_row(shipped):
    """The row a shipped card's own play places (``Battle.play_card``'s rule)."""
    return shipped if shipped in SPELL_CARDS else resolve_row(shipped)


def play_row(card):
    """The row a play of ``card`` places; one row for every spelling of a card.

    Starts from what ``Bridge.inject`` places today (``legacy_play_row``) and
    changes it only where today's answer is wrong:

    * a numeric id or an explicit table row (``Log``, ``Fireball``,
      ``Skeleton``) keeps its own identity, as ``bridge.card_name`` documents;
    * a card in ``CARD_PLAY_ROWS`` places that row from every other spelling
      (D2: ``the-log`` and ``The Log`` both place ``LogProjectileRolling``);
    * a spelling that resolves to *another* shipped card's own row is moved to
      the row of the card it names (``lightning`` resolved to the event card
      ``GlobalLightning``, ``clone`` to ``GlobalClone``);
    * a spelling with no placeable row goes to its card's row
      (``royal-recruits`` resolved to ``SkeletonWarriors_SpookyChess``, which has
      no stats; ``RoyalRecruits`` places ``Recruit``), else to its
      ``BOARD_ROWS`` row (``ronin`` -> ``Ronin``; D9 remainder).

    Anything still unplaceable is returned as today, so the caller's existing
    ``KeyError`` naming the card is unchanged.
    """
    if isinstance(card, bool):
        raise KeyError("a boolean is not a card: %r" % (card,))
    legacy = legacy_play_row(card)
    if not isinstance(card, str) or _is_row(card):
        return legacy
    ids_by_name = _load()[1]
    shipped = shipped_card(card)
    if shipped in CARD_PLAY_ROWS:
        return CARD_PLAY_ROWS[shipped]
    own = _card_row(shipped) if shipped is not None else None
    if _is_row(legacy):
        if (own is not None and _is_row(own) and legacy != shipped
                and legacy in ids_by_name):
            return own
        return legacy
    if own is not None and _is_row(own):
        return own
    if shipped is None:
        return BOARD_ROWS.get(card_key(card), legacy)
    return legacy


def card_identity(card):
    """One key per real card: its shipped name, else its play row."""
    shipped = shipped_card(card)
    if shipped is not None:
        return shipped
    try:
        return play_row(card)
    except KeyError:
        return card


def same_card(a, b):
    """Whether two spellings name the same card (a ``hand_change`` deck match).

    Two shipped cards are one card only when they are the same card: so
    ``fireball`` matches the deck row ``FireballSpell`` and ``the-log`` matches
    ``LogProjectileRolling`` (D5), while ``skeleton-army`` no longer matches a
    ``Skeletons`` deck slot just because both place ``Skeleton`` bodies.  When
    either side is a bare row with no card behind it, the rows decide, as
    ``set_hand`` always did.
    """
    left = shipped_card(a)
    right = shipped_card(b)
    if left is not None and right is not None:
        return left == right
    try:
        return resolve_row(play_row(a)) == resolve_row(play_row(b))
    except (KeyError, TypeError):
        return False


def hero_card(card):
    """The hero card a spelling names (a ``HERO_CARDS`` key), or ``None``.

    Any spelling of a card with a shipped hero form answers its gamedata name:
    ``goblins``, ``Goblins`` and id 26000002 answer ``Goblins``, ``Barbarian
    Barrel`` answers ``BarbLog``.  A body row is not a card: ``Goblin`` (the
    Goblins card's resolved row, also Goblin Gang's and the Goblin Barrel's
    child) answers ``None``, so declaring a hero never retypes another card's
    goblins.
    """
    if isinstance(card, str) and card in HERO_CARDS:
        return card
    shipped = shipped_card(card)
    return shipped if shipped in HERO_CARDS else None


def hero_row(card):
    """The hero body a hero play of `card` makes (``HERO_CARDS``), or ``None``.

    Knight -> KnightHero, Goblins -> GoblinHero (four of them), Tombstone ->
    TombstoneHero (with its dummy and passive monster), Barbarian Barrel ->
    BarbLogBarbarianHero (left at the end of the hero roll).
    """
    key = hero_card(card)
    return HERO_CARDS[key] if key is not None else None


__all__ = ["DECK_ROW_CARDS", "CARD_PLAY_ROWS", "BOARD_ROWS", "card_key", "normalize",
           "shipped_card", "play_row", "legacy_play_row", "card_identity",
           "same_card", "hero_card", "hero_row"]
