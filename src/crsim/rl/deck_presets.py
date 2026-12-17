"""Deck pairs by name for the training and evaluation scripts (no torch needed)."""


HOG_2_6 = ("HogRider", "Musketeer", "Cannon", "IceGolemite", "IceSpirits", "Skeleton",
           "FireballSpell", "LogProjectileRolling")
GIANT_BEATDOWN = ("Giant", "MiniPekka", "Musketeer", "Witch", "MegaMinion", "Valkyrie",
                  "Arrows", "Zap")
# hog26_vs_giant is deck-decided in the sim (Giant beatdown wins ~100% of games
# whoever pilots either side, even random vs the cycle bot), so its win rates
# say nothing about learning; the pilot uses the Hog 2.6 mirror
#.
# 2.8 Hog Cycle (the engine default deck; Hog 2.6 with Knight for Ice Golem).
HOG_2_8 = ("HogRider", "Musketeer", "Knight", "Cannon", "IceSpirits", "Skeleton",
           "FireballSpell", "LogProjectileRolling")
DECK_PRESETS = {"hog26_vs_giant": (HOG_2_6, GIANT_BEATDOWN),
                "hog26_mirror": (HOG_2_6, HOG_2_6),
                "hog28_mirror": (HOG_2_8, HOG_2_8)}


def decks_from(spec):
    """``--deck-pair``: a preset name, ``"A;B"`` (comma-separated card rows), or empty (env default)."""
    if not spec:
        return None
    if spec in DECK_PRESETS:
        return DECK_PRESETS[spec]
    a, sep, b = spec.partition(";")
    if not sep:
        raise SystemExit("--deck-pair: a preset (%s) or 'deck0;deck1'" % ", ".join(DECK_PRESETS))
    return tuple(tuple(c.strip() for c in d.split(",")) for d in (a, b))
