# Ported from crforge core/src/main/java/org/crforge/core/battle/replay/ReplayScenario.java
#   (level(int levelIndex, GameRow card)) and csv_logic__support_rarities.toml's
#   RelativeLevel column @ 1f4243c4aec474199ba83edc329b651686c350c6
#   (https://github.com/voonhous/crforge).
"""Turn a recorded scenario's per-card level indices into absolute card levels.

A deck entry's ``l`` is an index, not the level itself: the card's rarity adds
its RelativeLevel and one. For example a Common Skeletons entry with ``l=13``
is level 14, and a Legendary LavaHound with ``l=7`` is level 16.
"""

RELATIVE_LEVEL = {"Common": 0, "Rare": 2, "Epic": 5, "Legendary": 8, "Champion": 10}


def hero_cards(frames):
    """The cards whose hero form the recording actually deploys.

    Only a hero card's body row (``HERO_CARDS``: KnightHero, TombstoneHero,
    GoblinHero, BarbLogBarbarianHero) marks a hero slot; the skeletons a hero
    spawns are not themselves hero cards. The card is the gamedata card
    (Goblins, BarbLog), not the body's base row (GoblinHero_Base, Barbarian).
    """
    from .card_data_all import HERO_CARDS
    card_of = {row: card for card, row in HERO_CARDS.items()}
    cards = set()
    for frame in frames:
        for entity in frame["entities"]:
            card = card_of.get(entity.get("row"))
            if card is not None:
                cards.add(card)
    return cards


def card_levels(scenario, id_to_name, gamedata):
    """Returns ``({name: level}, {name: level})`` for the two recorded decks."""
    rarity = {c["name"]: c.get("rarity", "Common")
              for c in gamedata["items"]["spells"] if c.get("name")}
    decks = []
    for side in (0, 1):
        levels = {}
        for entry in scenario["battle"]["deck%d" % side]["sp"]:
            name = id_to_name.get(entry["d"])
            if name is not None:
                rel = RELATIVE_LEVEL.get(rarity.get(name, "Common"), 0)
                levels[name] = entry["l"] + rel + 1
        decks.append(levels)
    return tuple(decks)
