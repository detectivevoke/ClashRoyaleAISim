"""What a unit on the board is worth in the search's leaf score, beside ``bots.unit_value``.

``bots.unit_value`` prices a body that is not a card of its own as a whole card (a Lava Pup 7, an
Ice Wizard 7, any unknown body 3). Two settings of the leaf score (``score=``, off by default)
do better, and leave ``bots.unit_value`` as it is for everything else that uses it:

``cost``  the same elixir costs with ``PRICES`` in front. The rules behind ``PRICES``, tested over
          all cards, evolutions and heroes (tests/test_leaf_values.py):

          * what a card puts down at once is worth no more than the card (one elixir of slack:
            a hut or a Witch makes its first unit at once, goblins are shared with cheaper cards);
          * what comes out when a unit dies is worth no more than half its card;
          * what an ability or a later spawn adds is worth no more than the ability costs, or
            what the same body costs in its own card;
          * decoys, riders that cannot be hit and bombs on a timer are worth nothing: the
            simulation shows what they do. A clone (1 hit point) is worth a quarter.

``pro``   ``data/pro_value.json``: the worth fitted to recorded pro games (tools/pro_value.py),
          ``cost`` for a body that is not in it.
"""

import json
import os

from crsim.rl import bots as B

PRICES = {
    # a card in several bodies
    "IceWizard": 3.0, "IceWizardHeroFloatingCube": 0.0, "Ram": 2.5, "RamRider": 2.5,
    "RascalBoy": 2.0, "RascalGirl": 1.5, "GoblinGiant": 5.0, "SpearGoblinGiant": 0.5,
    "Goblinstein": 4.0, "Goblinstein_doctor": 1.0, "SkeletonArmy_EV1_General_Base": 0.5,
    "SkeletonArmy_EV1_General": 0.5, "GoblinHero": 0.5, "BarbLogBarbarianHero": 1.5,
    "DeliveryRecruit": 1.2, "ThreeMusketeer_Rework": 3.0, "MergeMaiden_Normal": 3.0,
    "GoblinDummy": 0.0, "TombstoneHero_visual_dummy": 0.0,
    "TombstoneHero_Monster_Passive": 0.0,
    # what comes out at a death, or is left of a unit
    "LavaPups": 0.5, "Golemite": 1.0, "ElixirGolem2": 0.75, "ElixirGolem4": 0.25,
    "GoblinBrawler": 2.0, "BrokenCannon": 2.0, "BushGoblin": 0.5, "PhoenixEgg": 1.0,
    "PhoenixNoRespawn": 2.0, "GoblinDemolisher_kamikaze_form": 2.0, "Wallbreaker_mini": 0.5,
    "RageBarbarianEvoGhost": 1.5, "SkeletonArmy_EV1_Spectral": 0.1, "SkeletonContainerNew": 0.0,
    "BalloonBomb": 0.0, "BalloonHero_Bomb": 0.0, "GiantSkeletonBomb": 0.0, "BombTowerBomb": 0.0,
    "RageBarbarianBottle": 0.0,
    # abilities and later spawns
    "SkeletonKingSkeleton": 0.2, "TombstoneHeroSkeleton": 0.2, "TombstoneHero_Monster_Active": 2.0,
    "VoodooHog": 1.0, "GoblinHero_Flag_Building": 0.5, "Goblin_dummy": 0.0,
    "MusketeerTurret": 2.0, "DarkPrinceHero_Mount": 2.0, "SkeletonTrooper": 1.0,
    "ChampionGuard": 3.0, "EliteArcherHero_Dummy": 0.0, "IceWizardHero_IceCube": 0.5, "Ghost_EV1_Summon_Left": 0.5,
    "Ghost_EV1_Summon_Right": 0.5}
CLONE = 0.25

_PRO = None


def name_of(row, card):
    """The name a body is priced under: its own row if it has a price, else its card."""
    return row if row in PRICES else card


def cost(row, card):
    name = name_of(row, card)
    value = PRICES.get(name)
    return B.unit_value(name) if value is None else value


def pro_table():
    global _PRO
    if _PRO is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pro_value.json")
        with open(path, encoding="utf-8") as stream:
            _PRO = json.load(stream)
    return _PRO


def unit_worth(unit, score):
    """What ``unit`` (a battle unit) is worth at full hit points under ``score``."""
    row, card = unit.row, unit.card
    if score == "pro":
        value = pro_table()["worth"].get(name_of(row, card))
        value = cost(row, card) if value is None else value
    elif score == "cost":
        value = cost(row, card)
    else:
        return B.unit_value(card)
    return value * CLONE if unit.is_clone else value


def units(battle, score):
    """[side 0, side 1] worth of the troops and buildings, each by its share of hit points."""
    total = [0.0, 0.0]
    for u in battle.units:
        if u.dead or u.hp is None or u.kind in ("princess", "king"):
            continue
        total[u.side] += unit_worth(u, score) * u.hp.hit_points / max(u.hp.maximum, 1)
    return total
