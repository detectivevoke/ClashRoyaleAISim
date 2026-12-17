# Pins every card in the shipped summon table (SPAWN_ALL) at tile (9000, 10000)
# on side 0 at level 11: the exact (x, y), body row and deploy state of every
# child, then recomputes the formation independently from the published rows.
#
# Measurements only: the placement code is read-only here. The reference is
# crforge core/src/main/java/org/crforge/core/battle/deploy/Formation.java and
# CardPlacement.java @ 1f4243c4aec474199ba83edc329b651686c350c6. The creation
# inset, the primary-count widening, the 7+ spiral, the angle shift and the
# two-group reflection are all now pinned to that reference.
#
# (9500, 10500) is a 1000-unit tile centre near the middle of side 0's deploy
# half. Since play_card places through deploy_mask (crforge PlacementSearch.find
# snaps every drop to a tile centre), a play there lands unmoved; the former
# (9000, 10000) is a tile corner and now lands on (9500, 10500), which moved every
# pin below by exactly (+500, +500) and changed nothing else. Each play uses a fresh battle with the card forced into hand slot 0; the children
# are all queued by play_card and created by the first step, which is the play
# tick. Coordinates below are the pending spawns read before that step, so they
# are the formation's own output and not the collision push that follows it.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, HEIGHT, WIDTH
from crsim.card_data import CARDS as CURATED
from crsim.card_data_all import CARDS as ALL_CARDS
from crsim.card_data_all import SPAWN_ALL, resolve
from crsim.deploy_mask import board_from_battle, card_rules
from crsim.deploy_mask import column_interval as mask_column_interval
from crsim.deploy_mask import mask as deploy_mask
from crsim.fixedmath import div_or_zero, isqrt, sine1024
from crsim.lane import lane as assign_lane
from crsim.tilemap import standard_1v1

TILE_X, TILE_Y = 9500, 10500
TILE_MAP = standard_1v1()
ARENA_WIDTH = WIDTH * 500
ARENA_HEIGHT = HEIGHT * 500

# The one entry in SPAWN_ALL that cannot currently be played to completion:
# SuperKnight has no card row at all. Goblinstein used to fail the same way
# because its doctor child was spelled "Goblinstein_doctor" in the card data
# while the shipped CHARACTER row is "goblinstein_doctor"; the generator now
# aliases the two, so both children spawn. It is pinned below with the rest.
SPAWN_CARDS = tuple(SPAWN_ALL)
UNPLAYABLE = ("SuperKnight",)
PLAYABLE_SPAWN_CARDS = tuple(c for c in SPAWN_CARDS if c not in UNPLAYABLE)

# card -> ((body row, x, y, wait ms at creation), ...) in creation order.
PINNED_SPAWNS = {
    'Archer': (('Archer', 9000, 10500, 0), ('Archer', 10000, 10500, 100)),
    # Re-pinned: the ring widens by 577/(sine1024(90/count)*1000/1024), not a
    # flat 577/500 (Formation.java:90-94 @ 1f4243c4).
    'Goblins': (('Goblin', 10261, 9739, 0), ('Goblin', 10261, 11261, 200), ('Goblin', 8739, 11261, 400), ('Goblin', 8739, 9739, 600)),
    'Minions': (('Minion', 9500, 11077, 0), ('Minion', 9999, 10212, 100), ('Minion', 9001, 10212, 200)),
    'Barbarians': (('Barbarian', 9500, 11811, 0), ('Barbarian', 8254, 10904, 100), ('Barbarian', 8730, 9440, 200), ('Barbarian', 10270, 9440, 300), ('Barbarian', 10746, 10904, 400)),
    # Three Musketeers deploy the reworked row, which keeps the retired row's
    # SpawnRadius 800 (main's rework block). Skeletons stay on 500 (main d078b42).
    'Skeletons': (('Skeleton', 9500, 11077, 0), ('Skeleton', 9999, 10212, 0), ('Skeleton', 9001, 10212, 0)),
    # Re-pinned: 15 slots widen by 577/(sine1024(6)*1000/1024) and then spiral
    # by (3*index)%7 sixths (Formation.java:90-98).
    'SkeletonArmy': (('Skeleton', 9500, 10500, 0), ('Skeleton', 10063, 9234, 0), ('Skeleton', 11561, 8645, 0), ('Skeleton', 10378, 10215, 0), ('Skeleton', 11797, 10741, 0), ('Skeleton', 9900, 10731, 0), ('Skeleton', 10587, 11995, 0), ('Skeleton', 9500, 10500, 0), ('Skeleton', 9212, 11857, 0), ('Skeleton', 7870, 12743, 0), ('Skeleton', 8700, 10962, 0), ('Skeleton', 7203, 10741, 0), ('Skeleton', 9061, 10358, 0), ('Skeleton', 8126, 9264, 0), ('Skeleton', 9500, 10500, 0)),
    'SpearGoblins': (('SpearGoblin', 9500, 11077, 0), ('SpearGoblin', 9999, 10212, 100), ('SpearGoblin', 9001, 10212, 200)),
    'GiantSkeleton': (('GiantSkeleton', 9500, 10500, 0),),
    'HogRider': (('HogRider', 9500, 10500, 0),),
    'MinionHorde': (('Minion', 9500, 9159, 0), ('Minion', 10661, 9830, 100), ('Minion', 10661, 11170, 200), ('Minion', 9500, 11841, 300), ('Minion', 8339, 11170, 400), ('Minion', 8339, 9830, 500)),
    'SkeletonWarriors': (('SkeletonWarrior', 9500, 11423, 0), ('SkeletonWarrior', 10299, 10039, 100), ('SkeletonWarrior', 8701, 10039, 200)),
    # main's Three Musketeers block (f7883c2) keeps the 2023 row's SpawnRadius 800 for the
    # formation (the table publishes none); ring 923.
    'ThreeMusketeers': (('ThreeMusketeer_Rework', 9500, 11423, 0), ('ThreeMusketeer_Rework', 10299, 10039, 100), ('ThreeMusketeer_Rework', 8701, 10039, 200)),
    # Wizard Trio plays since 2026-12 (the shipped TriWizard + Electro + Ice
    # Wizard). The trio's 350 ms ACTION delay is not on the formation path.
    'TriWizards': (('TriWizard', 9500, 10788, 0), ('ElectroWizard', 9703, 10297, 0), ('IceWizard', 9297, 10297, 0)),
    'IceSpirits': (('IceSpirits', 9500, 10500, 0),),
    # 2026-12-01 (heal-spirit): the "Heal" card (28000016) plays one HealSpirit.
    'Heal': (('HealSpirit', 9500, 10500, 0),),
    'FireSpirits': (('FireSpirits', 9500, 10500, 0),),
    'RageBarbarian': (('RageBarbarian', 9500, 10500, 0),),
    'BattleRam': (('BattleRam', 9500, 10500, 0),),
    'InfernoDragon': (('InfernoDragon', 9500, 10500, 0),),
    'IceGolemite': (('IceGolemite', 9500, 10500, 0),),
    'MegaMinion': (('MegaMinion', 9500, 10500, 0),),
    'BlowdartGoblin': (('BlowdartGoblin', 9500, 10500, 0),),
    'GoblinGang': (('Goblin', 8501, 11077, 0), ('Goblin', 9500, 11654, 100), ('Goblin', 10499, 11077, 200), ('SpearGoblin', 10499, 9923, 300), ('SpearGoblin', 9500, 9346, 400), ('SpearGoblin', 8501, 9923, 500)),
    'ElectroWizard': (('ElectroWizard', 9500, 10500, 0),),
    'AngryBarbarians': (('AngryBarbarian', 8800, 10500, 0), ('AngryBarbarian', 10200, 10500, 100)),
    'Hunter': (('Hunter', 9500, 10500, 0),),
    'AxeMan': (('AxeMan', 9500, 10500, 0),),
    'Assassin': (('Assassin', 9500, 10500, 0),),
    # Re-pinned 2026-12-01: a line of SummonWidth 14000 (was a hexagon).
    'RoyalRecruits': (('Recruit', 16500, 10750, 0), ('Recruit', 13700, 10250, 100), ('Recruit', 10900, 10750, 200), ('Recruit', 8100, 10250, 300), ('Recruit', 5300, 10750, 400), ('Recruit', 2500, 10250, 500)),
    'DarkWitch': (('DarkWitch', 9500, 10500, 0),),
    # Re-pinned: the first row publishes spawn_angle_shift 45, which turns the
    # whole five-slot formation (Formation.java:81-88, CardPlacement.java:200).
    'Bats': (('Bat', 8507, 11493, 0), ('Bat', 8249, 9862, 100), ('Bat', 9719, 9113, 200), ('Bat', 10887, 10281, 300), ('Bat', 10138, 11751, 400)),
    'Ghost': (('Ghost', 9500, 10500, 0),),
    'MiniSparkys': (('MiniZapMachine', 9500, 11654, 0), ('MiniZapMachine', 10499, 9923, 100), ('MiniZapMachine', 8501, 9923, 200)),
    # Re-pinned: primaryCount is 1, so the two-group ring divides by
    # sine1024(90)*1000/1024 and keeps radius 1731 (Formation.java:90-94), and
    # four slots reflect on lane 2 (Formation.java:79-80).
    # Re-pinned 2026-12-01: the girls staggered by SummonDeployDelaySecond 100.
    'Rascals': (('RascalBoy', 9500, 12231, 0), ('RascalGirl', 10723, 9277, 100), ('RascalGirl', 8277, 9277, 200)),
    'MovingCannon': (('MovingCannon', 9500, 10500, 0),),
    'MegaKnight': (('MegaKnight', 9500, 10500, 0),),
    'SkeletonBalloon': (('SkeletonBalloon', 9500, 10500, 0),),
    'DartBarrell': (('DartBarrell', 9500, 10500, 0),),
    'Wallbreakers': (('Wallbreaker', 8750, 10500, 0), ('Wallbreaker', 10250, 10500, 100)),
    # Re-pinned 2026-12-01: a line of SummonWidth 3500 (were stacked on the point).
    'RoyalHogs': (('RoyalHog', 11250, 10500, 0), ('RoyalHog', 10084, 10499, 100), ('RoyalHog', 8917, 10500, 200), ('RoyalHog', 7750, 10499, 300)),
    'GoblinGiant': (('GoblinGiant', 9500, 10500, 0),),
    'Fisherman': (('Fisherman', 9500, 10500, 0),),
    'EliteArcher': (('EliteArcher', 9500, 10500, 0),),
    'ElectroDragon': (('ElectroDragon', 9500, 10500, 0),),
    'Firecracker': (('Firecracker', 9500, 10500, 0),),
    'SuperWitch': (('SuperWitch', 9500, 10500, 0),),
    'ElixirGolem': (('ElixirGolem1', 9500, 10500, 0),),
    'BattleHealer': (('BattleHealer', 9500, 10500, 0),),
    'SuperEliteArcher': (('SuperEliteArcher', 9500, 10500, 0),),
    'ArcherQueen': (('ArcherQueen', 9500, 10500, 0),),
    'SuperHogRider': (('SuperHogRider', 9500, 10500, 0),),
    'SuperIceGolemite': (('SuperIceGolemite', 9500, 10500, 0),),
    'SuperArcher': (('SuperArcher', 9000, 10500, 0), ('SuperArcher', 10000, 10500, 100)),
    # Re-pinned: eight slots widen to 303 and then spiral by (3*index)%7 sixths,
    # so indices 0 and 7 land on the point (Formation.java:90-98).
    # Re-pinned 2026-12-01: a line of SummonWidth 17000 (was a spiral ring).
    'RoyalRecruits_Chess': (('Recruit_Chess', 17750, 10500, 0), ('Recruit_Chess', 15572, 10475, 100), ('Recruit_Chess', 13143, 10550, 200), ('Recruit_Chess', 10715, 10483, 300), ('Recruit_Chess', 8286, 10541, 400), ('Recruit_Chess', 5858, 10492, 500), ('Recruit_Chess', 3429, 10533, 600), ('Recruit_Chess', 1000, 10500, 700)),
    'SkeletonDragons': (('SkeletonDragon', 8000, 10500, 0), ('SkeletonDragon', 11000, 10500, 100)),
    'SuperHogRiderTerry': (('SuperHogRider_Terry', 9500, 10500, 0),),
    'SuperMiniPekka': (('SuperMiniPekka', 9500, 10500, 0),),
    'ElectroSpirit': (('ElectroSpirit', 9500, 10500, 0),),
    'ElectroGiant': (('ElectroGiant', 9500, 10500, 0),),
    'Phoenix': (('Phoenix', 9500, 10500, 0),),
    'LittlePrince': (('LittlePrince', 9500, 10500, 0),),
    'GoblinDemolisher': (('GoblinDemolisher', 9500, 10500, 0),),
    'GoblinMachine': (('GoblinMachine', 9500, 10500, 0),),
    'SuspiciousBush': (('SuspiciousBush', 9500, 10500, 0),),
    'Goblinstein': (('Goblinstein', 9500, 14000, 0), ('Goblinstein_doctor', 9500, 7000, 0)),
    'Berserker': (('Berserker', 9500, 10500, 0),),
    'BossBandit': (('BossBandit', 9500, 10500, 0),),
}

# card -> ((body row, entity state, wait_countdown, deploy_countdown), ...)
# after the play tick, in creation order. State 4 is DEPLOYING, 11 is
# WAITING_TO_DEPLOY; the tick has already taken 50 ms off every countdown.
PINNED_POST = {
    'Archer': (('Archer', 4, 0, 950), ('Archer', 11, 50, 1000)),
    'Goblins': (('Goblin', 4, 0, 950), ('Goblin', 11, 150, 1000), ('Goblin', 11, 350, 1000), ('Goblin', 11, 550, 1000)),
    'Minions': (('Minion', 4, 0, 950), ('Minion', 11, 50, 1000), ('Minion', 11, 150, 1000)),
    'Barbarians': (('Barbarian', 4, 0, 950), ('Barbarian', 11, 50, 1000), ('Barbarian', 11, 150, 1000), ('Barbarian', 11, 250, 1000), ('Barbarian', 11, 350, 1000)),
    'Skeletons': (('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950)),
    'SkeletonArmy': (('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950), ('Skeleton', 4, 0, 950)),
    'SpearGoblins': (('SpearGoblin', 4, 0, 950), ('SpearGoblin', 11, 50, 1000), ('SpearGoblin', 11, 150, 1000)),
    'GiantSkeleton': (('GiantSkeleton', 4, 0, 950),),
    'HogRider': (('HogRider', 4, 0, 950),),
    'MinionHorde': (('Minion', 4, 0, 950), ('Minion', 11, 50, 1000), ('Minion', 11, 150, 1000), ('Minion', 11, 250, 1000), ('Minion', 11, 350, 1000), ('Minion', 11, 450, 1000)),
    'SkeletonWarriors': (('SkeletonWarrior', 4, 0, 950), ('SkeletonWarrior', 11, 50, 1000), ('SkeletonWarrior', 11, 150, 1000)),
    'ThreeMusketeers': (('ThreeMusketeer_Rework', 4, 0, 950), ('ThreeMusketeer_Rework', 11, 50, 1000), ('ThreeMusketeer_Rework', 11, 150, 1000)),
    'IceSpirits': (('IceSpirits', 4, 0, 950),),
    'Heal': (('HealSpirit', 4, 0, 950),),
    'FireSpirits': (('FireSpirits', 4, 0, 950),),
    'RageBarbarian': (('RageBarbarian', 4, 0, 950),),
    'BattleRam': (('BattleRam', 4, 0, 950),),
    'InfernoDragon': (('InfernoDragon', 4, 0, 950),),
    'IceGolemite': (('IceGolemite', 4, 0, 950),),
    'MegaMinion': (('MegaMinion', 4, 0, 950),),
    'BlowdartGoblin': (('BlowdartGoblin', 4, 0, 950),),
    'GoblinGang': (('Goblin', 4, 0, 950), ('Goblin', 11, 50, 1000), ('Goblin', 11, 150, 1000), ('SpearGoblin', 11, 250, 1000), ('SpearGoblin', 11, 350, 1000), ('SpearGoblin', 11, 450, 1000)),
    'ElectroWizard': (('ElectroWizard', 4, 0, 950),),
    'AngryBarbarians': (('AngryBarbarian', 4, 0, 950), ('AngryBarbarian', 11, 50, 1000)),
    'Hunter': (('Hunter', 4, 0, 950),),
    'AxeMan': (('AxeMan', 4, 0, 950),),
    'Assassin': (('Assassin', 4, 0, 950),),
    'RoyalRecruits': (('Recruit', 4, 0, 950), ('Recruit', 11, 50, 1000), ('Recruit', 11, 150, 1000), ('Recruit', 11, 250, 1000), ('Recruit', 11, 350, 1000), ('Recruit', 11, 450, 1000)),
    'DarkWitch': (('DarkWitch', 4, 0, 950),),
    'TriWizards': (('TriWizard', 4, 0, 950), ('ElectroWizard', 4, 0, 950), ('IceWizard', 4, 0, 950)),
    'Bats': (('Bat', 4, 0, 950), ('Bat', 11, 50, 1000), ('Bat', 11, 150, 1000), ('Bat', 11, 250, 1000), ('Bat', 11, 350, 1000)),
    'Ghost': (('Ghost', 4, 0, 950),),
    'MiniSparkys': (('MiniZapMachine', 4, 0, 950), ('MiniZapMachine', 11, 50, 1000), ('MiniZapMachine', 11, 150, 1000)),
    # Re-pinned 2026-12-01: the girls staggered by SummonDeployDelaySecond 100.
    'Rascals': (('RascalBoy', 4, 0, 950), ('RascalGirl', 11, 50, 1000), ('RascalGirl', 11, 150, 1000)),
    'MovingCannon': (('MovingCannon', 4, 0, 950),),
    'MegaKnight': (('MegaKnight', 4, 0, 950),),
    'SkeletonBalloon': (('SkeletonBalloon', 4, 0, 950),),
    'DartBarrell': (('DartBarrell', 4, 0, 950),),
    'Wallbreakers': (('Wallbreaker', 4, 0, 950), ('Wallbreaker', 11, 50, 1000)),
    'RoyalHogs': (('RoyalHog', 4, 0, 950), ('RoyalHog', 11, 50, 1000), ('RoyalHog', 11, 150, 1000), ('RoyalHog', 11, 250, 1000)),
    'GoblinGiant': (('GoblinGiant', 4, 0, 950),),
    'Fisherman': (('Fisherman', 4, 0, 950),),
    'EliteArcher': (('EliteArcher', 4, 0, 950),),
    'ElectroDragon': (('ElectroDragon', 4, 0, 950),),
    'Firecracker': (('Firecracker', 4, 0, 950),),
    'SuperWitch': (('SuperWitch', 4, 0, 950),),
    'ElixirGolem': (('ElixirGolem1', 4, 0, 950),),
    'BattleHealer': (('BattleHealer', 4, 0, 950),),
    'SuperEliteArcher': (('SuperEliteArcher', 4, 0, 950),),
    'ArcherQueen': (('ArcherQueen', 4, 0, 950),),
    'SuperHogRider': (('SuperHogRider', 4, 0, 950),),
    'SuperIceGolemite': (('SuperIceGolemite', 4, 0, 950),),
    'SuperArcher': (('SuperArcher', 4, 0, 950), ('SuperArcher', 11, 50, 1000)),
    'RoyalRecruits_Chess': (('Recruit_Chess', 4, 0, 950), ('Recruit_Chess', 11, 50, 1000), ('Recruit_Chess', 11, 150, 1000), ('Recruit_Chess', 11, 250, 1000), ('Recruit_Chess', 11, 350, 1000), ('Recruit_Chess', 11, 450, 1000), ('Recruit_Chess', 11, 550, 1000), ('Recruit_Chess', 11, 650, 1000)),
    'SkeletonDragons': (('SkeletonDragon', 4, 0, 950), ('SkeletonDragon', 11, 50, 1000)),
    'SuperHogRiderTerry': (('SuperHogRider_Terry', 4, 0, 950),),
    'SuperMiniPekka': (('SuperMiniPekka', 4, 0, 950),),
    'ElectroSpirit': (('ElectroSpirit', 4, 0, 950),),
    'ElectroGiant': (('ElectroGiant', 4, 0, 950),),
    'Phoenix': (('Phoenix', 4, 0, 950),),
    'LittlePrince': (('LittlePrince', 4, 0, 950),),
    'GoblinDemolisher': (('GoblinDemolisher', 4, 0, 950),),
    'GoblinMachine': (('GoblinMachine', 4, 0, 950),),
    'SuspiciousBush': (('SuspiciousBush', 4, 0, 950),),
    'Goblinstein': (('Goblinstein', 4, 0, 950), ('Goblinstein_doctor', 4, 0, 950)),
    'Berserker': (('Berserker', 4, 0, 950),),
    'BossBandit': (('BossBandit', 4, 0, 950),),
}


def row_data(name):
    """The published row for a body, curated table first."""
    return CURATED.get(name) or ALL_CARDS.get(name) or {}


def formation_radius(card):
    """The widened ring radius for a card, from Formation.java:88-94.

    The formation is handed primaryCount = groups[0][1] and slots from the two
    groups; a ring of three or more widens by
    577 / (sine1024(90/primaryCount)*1000/1024), truncating in that order.
    """
    spawn = SPAWN_ALL[card]
    count = spawn.get("count", 1) or 1
    radius = spawn.get("radius", 0) or 0
    groups = spawn.get("children") or [(card, count, 0)]
    first = row_data(groups[0][0])
    if not radius:
        radius = (first.get("spawn_radius", 0) or 0
                  or first.get("collision_radius", 0) or 0)
    primary = groups[0][1]
    secondary = sum(children for _, children, _ in groups[1:]) if len(groups) > 1 else 0
    slots = 2 * max(primary, secondary) if secondary else primary
    if slots >= 3 and not spawn.get("width"):
        denominator = div_or_zero(sine1024(div_or_zero(90, primary)) * 1000, 1024)
        radius = div_or_zero(radius * 577, denominator)
    return radius, count, groups


def column_interval(battle, side, x):
    """CardPlacement.columnInterval for one tile column, read from deploy_mask.

    play_card takes the interval from deploy_mask.place (the card's mask with
    onBuildings off, start/end rows 0); this rebuilds that mask for a plain
    troop and reads the column, so the formula below is checked against the
    same interval the engine clamps with.
    """
    rules = card_rules("Knight")
    grid = deploy_mask(TILE_MAP, rules, side, board_from_battle(battle).entities,
                       on_buildings=False, start_y=0, end_y=0)
    return mask_column_interval(grid, TILE_MAP.width >> 1, TILE_MAP.height >> 1,
                                x, side, TILE_MAP.height)


def expected_placements(card, x, y, side, interval):
    """The formation formula recomputed from the published tables.

    Formation.offset() @ 1f4243c4: one slot centres on the point; seven centre
    the first unit and ring the other six; otherwise the index angle is
    (index * 360) // slots plus the first row's spawn_angle_shift and the
    slot-specific turn. Two groups interleave with a half-slot phase each.
    The offset is sine1024 * radius / 1024 (the second axis divided by -1024
    for two groups), side 0 negates the length, a mirrored lane negates the
    width, and a non-flying body's length is clamped into the point's open
    column interval. Every child is then held 250 units inside the arena.
    """
    spawn = SPAWN_ALL[card]
    count = spawn.get("count", 1) or 1
    radius = spawn.get("radius", 0) or 0
    groups = spawn.get("children") or [(card, count, 0)]
    first = row_data(groups[0][0])
    if not radius:
        radius = (first.get("spawn_radius", 0) or 0
                  or first.get("collision_radius", 0) or 0)
    primary = groups[0][1]
    secondary = sum(children for _, children, _ in groups[1:]) if len(groups) > 1 else 0
    base_slots = count if not secondary else 2 * max(primary, secondary)
    angle_shift = first.get("spawn_angle_shift", 0) or 0
    # SummonWidth (Formation.java:144-151): the units are laid on a line of
    # this width, alternately half the radius ahead and behind, unwidened.
    width = spawn.get("width", 0) or 0
    origin_lane = assign_lane(TILE_MAP, x, y, -1, 0)
    out = []
    offset = 0
    for name, children, _ in groups:
        flying = (row_data(name).get("flying_height", 0) or 0) > 0
        for i in range(children):
            index = offset + i
            slots = base_slots
            shift = angle_shift
            reflect = False
            slot_index = index
            if slots == 1:
                dx = dy = 0
            elif slots == 7 and index == 0:
                dx = dy = 0
            else:
                if slots == 7:
                    slot_index = index - 1
                    slots = 6
                else:
                    reflected_lane = 1 if slots in (2, 3) else 2
                    reflect = origin_lane == reflected_lane
                    shift += {2: 90, 3: 180, 4: 45, 5: 180}.get(slots, 0)
                child_radius = radius
                if slots >= 3 and not width:
                    denominator = div_or_zero(
                        sine1024(div_or_zero(90, primary)) * 1000, 1024)
                    child_radius = div_or_zero(child_radius * 577, denominator)
                if slots >= 7:
                    child_radius = div_or_zero(
                        child_radius * ((3 * slot_index) % 7), 6)
                if secondary:
                    secondary_phase = div_or_zero(div_or_zero(360, slots), 2)
                    primary_phase = secondary_phase
                    if primary < secondary:
                        primary_phase += div_or_zero(180, secondary) // 2
                    elif secondary < primary:
                        secondary_phase += div_or_zero(180, primary) // 2
                    group_shift = 0 if primary == 1 else shift
                    if primary == 1 and slot_index == 0:
                        primary_phase = 90
                    if primary >= 2 and secondary == 1:
                        if slot_index < primary:
                            primary_phase = 90 // primary
                        group_shift = 0
                    secondary_angle = (secondary_phase + group_shift
                                       + div_or_zero(360 * (slot_index - primary), slots))
                    primary_angle = (primary_phase + group_shift
                                     + div_or_zero(360 * slot_index, slots))
                    if slot_index >= primary:
                        x_angle = secondary_angle + 270
                        y_angle = secondary_angle + 180
                    else:
                        x_angle = primary_angle + 90
                        y_angle = primary_angle
                    y_divisor = -1024
                else:
                    angle = div_or_zero(360 * slot_index, slots) + shift
                    x_angle, y_angle, y_divisor = angle + 180, angle + 90, 1024
                dx = div_or_zero(sine1024(x_angle) * child_radius, 1024)
                dy = div_or_zero(sine1024(y_angle) * child_radius, y_divisor)
                if width:
                    dx = div_or_zero(slot_index * width, slots - 1) - div_or_zero(width, 2)
                    dy = child_radius * (slot_index % 2) - div_or_zero(child_radius, 2)
                    if side == 0:
                        dx, dy = -dx, -dy
                        reflect = origin_lane == 1
                elif side == 0:
                    dy = -dy
                if reflect:
                    dx = -dx
            px, py = x + dx, y + dy
            if interval is not None and not flying:
                py = min(py, interval[1]) if py > interval[0] else interval[0]
            px = min(max(px, 250), ARENA_WIDTH - 250)
            py = min(max(py, 250), ARENA_HEIGHT - 250)
            out.append((name, px, py))
        offset += children
    return out


def play(card, x=TILE_X, y=TILE_Y, side=0):
    """Play a card and return (battle, pending spawns before the tick, new units)."""
    decks = ((card,) * 8, ("Knight",) * 8) if side == 0 else (("Knight",) * 8, (card,) * 8)
    # An event battle (2026-12, new-cards hooks): this file pins formation
    # geometry, and Wizard Trio's formation is a NotVisible event card the
    # ladder now refuses (test_card_effects.EventOnlyTest pins that).
    battle = Battle(decks=decks, levels=(11, 11), event_cards=True)
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    if not battle.play_card(side, card, x, y):
        return battle, None, None
    spawns = list(battle.pending_spawns)
    before = {u.id for u in battle.units}
    battle.step()
    # An attached rider (riders.py: Goblin Giant's two Spear Goblins, the Ram's
    # rider) is placed on its parent's ring, not on a spawn slot of the play;
    # the placement table is about the card's bodies.
    units = [u for u in battle.units if u.id not in before and not u.entity.attached]
    return battle, spawns, units


def measured_spawns(spawns):
    return tuple((p[2], p[3], p[4], p[6]) for p in spawns)


class SpawnAllTableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.placement = Battle()

    def test_the_pinned_table_covers_every_playable_summon_card(self):
        self.assertEqual(len(PINNED_SPAWNS), len(PLAYABLE_SPAWN_CARDS))
        self.assertEqual(set(PINNED_SPAWNS), set(PLAYABLE_SPAWN_CARDS))
        self.assertEqual(len(PINNED_POST), len(PLAYABLE_SPAWN_CARDS))

    def test_every_card_places_the_pinned_bodies_at_the_fixed_tile(self):
        for card in PLAYABLE_SPAWN_CARDS:
            with self.subTest(card=card):
                _, spawns, units = play(card)
                self.assertEqual(measured_spawns(spawns), PINNED_SPAWNS[card])
                self.assertEqual(tuple(u.card for u in units),
                                 tuple(body[0] for body in PINNED_SPAWNS[card]))
                self.assertEqual(
                    tuple((u.card, u.entity.state, u.wait_countdown, u.deploy_countdown)
                          for u in units),
                    PINNED_POST[card])

    def test_every_measured_body_matches_the_recomputed_formula(self):
        for card in PLAYABLE_SPAWN_CARDS:
            with self.subTest(card=card):
                interval = column_interval(self.placement, 0, TILE_X)
                # The fixed tile's open column runs from the back edge to 14500;
                # every pinned body already lies inside it, so nothing clamps.
                self.assertEqual(interval, (0, 14500))
                expected = expected_placements(card, TILE_X, TILE_Y, 0, interval)
                measured = [(body[0], body[1], body[2]) for body in PINNED_SPAWNS[card]]
                self.assertEqual(measured, expected)

    def test_ring_radius_is_widened_by_the_primary_count_sine(self):
        # Formation.java:90-94: radius * 577 // (sine1024(90//primaryCount)
        # * 1000 // 1024). Only three slots happen to widen by 577/500.
        expected_radius = {
            "Archer": 500,           # count 2: no widening, collision 500
            "Minions": 577,          # 0 -> collision 500, widened
            "Goblins": 1077,         # 700 * 577 // 375
            "Barbarians": 1311,      # 700 * 577 // 308
            "Skeletons": 577,
            "SkeletonArmy": 2774,    # 500 * 577 // 104, before the spiral
            "SpearGoblins": 577,
            "MinionHorde": 1341,     # 600 * 577 // 258
            "SkeletonWarriors": 923,
            # The reworked row inherits the retired row's SpawnRadius 800 (main's
            # Three Musketeers block in generate_card_data), so 800 * 577 // 500.
            "ThreeMusketeers": 923,
            "GoblinGang": 1154,      # primary 3: 1000 * 577 // 500
            "AngryBarbarians": 700,  # count 2: no widening
            # A card with a SummonWidth is laid on a line and never widened
            # (Formation.java:90 `slots >= 3 && width == 0`): was 1118 / 303.
            "RoyalRecruits": 500,    # width 14000: the line's half-radius stagger
            "Bats": 1405,            # 750 * 577 // 308
            "MiniSparkys": 1154,
            "Rascals": 1731,         # primary 1: 3000 * 577 // 1000
            "Wallbreakers": 750,     # count 2
            "RoyalHogs": 1,          # published radius is 1
            "SuperArcher": 500,      # count 2
            "RoyalRecruits_Chess": 100,  # width 17000
            "SkeletonDragons": 1500,     # count 2
        }
        for card, want in expected_radius.items():
            with self.subTest(card=card):
                self.assertEqual(formation_radius(card)[0], want)
                if want <= 2 or SPAWN_ALL[card].get("width"):
                    continue
                radial = max(
                    isqrt((x - TILE_X) ** 2 + (y - TILE_Y) ** 2)
                    for _, x, y, _ in PINNED_SPAWNS[card]
                )
                # Truncating each component toward zero loses at most a unit,
                # and the spiral's step 6 reaches the full widened radius.
                self.assertLessEqual(radial, want)
                self.assertGreaterEqual(radial, want - 2)

    def test_single_body_cards_land_exactly_on_the_tile(self):
        singles = [c for c in PLAYABLE_SPAWN_CARDS if len(PINNED_SPAWNS[c]) == 1]
        self.assertGreater(len(singles), 30)
        published = 0
        for card in singles:
            with self.subTest(card=card):
                body = PINNED_SPAWNS[card][0]
                self.assertEqual((body[1], body[2]), (TILE_X, TILE_Y))
                _, _, units = play(card)
                self.assertEqual((units[0].entity.x, units[0].entity.y),
                                 (TILE_X, TILE_Y))
                # One slot is the centre even when the row publishes a radius.
                if row_data(body[0]).get("collision_radius", 0):
                    published += 1
        self.assertGreater(published, 20)

    def test_delayed_children_exist_on_the_play_tick_and_none_before(self):
        delayed = [c for c in PLAYABLE_SPAWN_CARDS
                   if any(body[3] > 0 for body in PINNED_SPAWNS[c])]
        self.assertGreater(len(delayed), 10)
        for card in delayed:
            with self.subTest(card=card):
                decks = ((card,) * 8, ("Knight",) * 8)
                battle = Battle(decks=decks, levels=(11, 11), event_cards=True)
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
                self.assertTrue(battle.play_card(0, card, TILE_X, TILE_Y))
                before = {u.id for u in battle.units}
                # Every child is queued; none exists before the play tick.
                self.assertEqual(len(battle.pending_spawns), len(PINNED_SPAWNS[card]))
                self.assertEqual({u.id for u in battle.units}, before)
                battle.step()
                bodies = [u for u in battle.units if u.id not in before]
                self.assertEqual(len(bodies), len(PINNED_SPAWNS[card]))
                self.assertEqual(
                    tuple((u.entity.state, u.wait_countdown, u.deploy_countdown)
                          for u in bodies),
                    tuple((body[1], body[2], body[3]) for body in PINNED_POST[card]))
                waiting = [u.wait_countdown for u in bodies if u.entity.state == 11]
                self.assertTrue(waiting)
                self.assertTrue(all(wait > 0 for wait in waiting))


class TwoGroupTest(unittest.TestCase):
    def test_goblin_gang_interleaves_three_goblins_and_three_spear_goblins(self):
        spawn = SPAWN_ALL["GoblinGang"]
        self.assertEqual(spawn["count"], 6)
        self.assertEqual(spawn["children"],
                         [("Goblin", 3, 0), ("SpearGoblin", 3, 100)])
        rows = tuple(body[0] for body in PINNED_SPAWNS["GoblinGang"])
        # The secondary group starts at index = primary count (3).
        self.assertEqual(rows, ("Goblin",) * 3 + ("SpearGoblin",) * 3)
        self.assertEqual(PINNED_SPAWNS["GoblinGang"][3][0], "SpearGoblin")
        # slots = 2 * max(3, 3) = 6, both phases 30 degrees, six 60-degree steps.
        self.assertEqual(
            [(body[1], body[2]) for body in PINNED_SPAWNS["GoblinGang"]],
            [(8501, 11077), (9500, 11654), (10499, 11077),
             (10499, 9923), (9500, 9346), (8501, 9923)])

    def test_rascals_has_one_primary_boy_and_two_secondary_girls(self):
        spawn = SPAWN_ALL["Rascals"]
        self.assertEqual(spawn["count"], 3)
        self.assertEqual(spawn["children"],
                         [("RascalBoy", 1, 0), ("RascalGirl", 2, 0)])
        rows = tuple(body[0] for body in PINNED_SPAWNS["Rascals"])
        self.assertEqual(rows, ("RascalBoy", "RascalGirl", "RascalGirl"))
        # slots = 2 * max(1, 2) = 4; the lone primary gets phase 90 and the
        # second group 45 plus 90-degree steps, so index 1 is the first girl.
        # Primary count 1 widens the 3000 radius to 1731 (not 3462), and the
        # four-slot formation mirrors on lane 2, putting the +x girl first.
        self.assertEqual(
            [(body[1], body[2]) for body in PINNED_SPAWNS["Rascals"]],
            [(9500, 12231), (10723, 9277), (8277, 9277)])

    def test_skeleton_army_and_its_variants_pin_the_single_group_angles(self):
        cases = {
            "Skeletons": (3, ["Skeleton"] * 3),
            "SkeletonArmy": (15, ["Skeleton"] * 15),
            "SkeletonWarriors": (3, ["SkeletonWarrior"] * 3),
            "SkeletonDragons": (2, ["SkeletonDragon"] * 2),
        }
        for card, (count, rows) in cases.items():
            with self.subTest(card=card):
                self.assertEqual(SPAWN_ALL[card]["count"], count)
                self.assertEqual(tuple(body[0] for body in PINNED_SPAWNS[card]),
                                 tuple(rows))
                interval = column_interval(Battle(), 0, TILE_X)
                self.assertEqual(
                    [(body[0], body[1], body[2]) for body in PINNED_SPAWNS[card]],
                    expected_placements(card, TILE_X, TILE_Y, 0, interval))
                # Angle step is (index*360)//slots plus the slot turn: 24 degrees
                # for the 15-skeleton army, 180 then 60 for the three-body
                # variants. The army's radius then spirals by (3*index)%7, so
                # indices 0, 7 and 14 sit on the point.
                self.assertEqual((0 * 360) // count + (0 if count == 15 else 180),
                                 0 if count == 15 else 180)
                if count == 15:
                    for k in (0, 7, 14):
                        self.assertEqual(PINNED_SPAWNS[card][k][1:3], (TILE_X, TILE_Y))

    def test_goblinstein_spawns_its_doctor_from_the_aliased_row(self):
        # Goblinstein's card data names the second child "Goblinstein_doctor",
        # but the shipped CHARACTER row (and crforge's own table) is
        # "goblinstein_doctor". The generator aliases the card-data spelling to
        # the real row, so the play tick no longer raises KeyError after the
        # card has been paid for. The placement and post state are pinned in
        # PINNED_SPAWNS/PINNED_POST like every other summon.
        spawn = SPAWN_ALL["Goblinstein"]
        self.assertEqual(spawn["children"],
                         [("Goblinstein", 1, 0), ("Goblinstein_doctor", 1, 0)])
        self.assertNotIn("Goblinstein_doctor", ALL_CARDS)
        self.assertIn("goblinstein_doctor", ALL_CARDS)
        self.assertEqual(resolve("Goblinstein_doctor"), "goblinstein_doctor")
        battle, _, units = play("Goblinstein")
        self.assertEqual(tuple(u.card for u in units),
                         ("Goblinstein", "Goblinstein_doctor"))
        self.assertEqual(tuple(u.row for u in units),
                         ("Goblinstein", "goblinstein_doctor"))

    def test_superknight_is_a_summon_with_no_card_row(self):
        self.assertIn("SuperKnight", SPAWN_ALL)
        self.assertEqual(resolve("SuperKnight"), "SuperKnight")
        self.assertNotIn("SuperKnight", ALL_CARDS)
        battle = Battle(decks=(("SuperKnight",) * 8, ("Knight",) * 8), levels=(11, 11))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "SuperKnight")
        self.assertFalse(battle.play_card(0, "SuperKnight", TILE_X, TILE_Y))
        self.assertEqual(battle.pending_spawns, [])


class ClampTest(unittest.TestCase):
    def test_a_ground_formation_is_clamped_into_the_column_interval(self):
        # Re-pinned for the deploy mask: the drop at (3500, 18000) snaps to the
        # tile centre (3500, 18500) and then takes the symmetrical snap (-1 x on
        # the left half, -1 y for side 1), landing on (3499, 18499)
        # (PlacementSearch.find). The mask's column runs to 31000, not the
        # legacy rule's 30000: the legacy rule closed the back corner (500-unit
        # rows 62-63, columns <= 10), which crforge's mask leaves open.
        battle, spawns, _ = play("Rascals", 3500, 18000, side=1)
        interval = column_interval(battle, 1, 3499)
        self.assertEqual(interval, (17499, 31000))
        measured = [(p[2], p[3], p[4]) for p in spawns]
        # The boy's raw length is 18499 - 1731 = 16768, below the interval's
        # 17499, so the clamp lifts him onto the interval's low edge.
        self.assertEqual(18499 - formation_radius("Rascals")[0], 16768)
        self.assertEqual(measured[0], ("RascalBoy", 3499, 17499))
        for _, _, py in measured:
            self.assertGreaterEqual(py, interval[0])
            self.assertLessEqual(py, interval[1])
        self.assertEqual(measured,
                         expected_placements("Rascals", 3499, 18499, 1, interval))

    def test_a_flying_formation_ignores_the_column_interval(self):
        # (2500, 14500)'s open column stops at 14500, but Minions fly, so the
        # first body is created at 15077, outside the interval.
        battle, spawns, _ = play("Minions", 2500, 14500)
        # Re-pinned: the mask's column opens the back corner the legacy rule
        # closed, so it starts at 0, not 1000 (flying bodies ignore it anyway).
        interval = column_interval(battle, 0, 2500)
        self.assertEqual(interval, (0, 14500))
        self.assertEqual((spawns[0][3], spawns[0][4]), (2500, 15077))
        self.assertGreater(spawns[0][4], interval[1])
        self.assertEqual([(p[2], p[3], p[4]) for p in spawns],
                         expected_placements("Minions", 2500, 14500, 0, interval))

    def test_a_near_edge_play_stays_inside_the_creation_inset(self):
        # CardPlacement.java:213-214 holds every child 250 units inside the
        # arena. Before that inset the RascalGirl at this near-edge tile was
        # made at x = -947; now every multi-body card stays inside 0..18000.
        violations = {}
        for card in PLAYABLE_SPAWN_CARDS:
            if len(PINNED_SPAWNS[card]) == 1:
                continue
            _, spawns, _ = play(card, 1500, 14500, side=0)
            self.assertIsNotNone(spawns, card)
            outside = [(p[2], p[3], p[4]) for p in spawns
                       if not (0 <= p[3] <= ARENA_WIDTH
                               and 0 <= p[4] <= ARENA_HEIGHT)]
            if outside:
                violations[card] = outside
        self.assertEqual(violations, {})
        battle, spawns, _ = play("Rascals", 1500, 14500, side=0)
        # Re-pinned for the deploy mask: (1500, 14500) is a tile centre on the
        # left half, so the symmetrical snap lands the play on (1499, 14500)
        # (PlacementSearch.find), one unit left of the old pins; the mask's
        # column opens the back corner the legacy rule closed (0, not 1000).
        interval = column_interval(battle, 0, 1499)
        self.assertEqual(interval, (0, 14500))
        # The boy's 16231 length clamps to the column's 14500 edge; the two
        # girls land at x 276 and 2722, the former just inside the 250 inset.
        self.assertEqual([(p[2], p[3], p[4]) for p in spawns],
                         [("RascalBoy", 1499, 14500),
                          ("RascalGirl", 276, 13277),
                          ("RascalGirl", 2722, 13277)])
        self.assertEqual([(p[2], p[3], p[4]) for p in spawns],
                         expected_placements("Rascals", 1499, 14500, 0, interval))


class SideAndLaneTest(unittest.TestCase):
    def test_side_zero_negates_the_formations_length(self):
        # Tile centres, so the deploy mask lands both plays unmoved (flying
        # Minions take no symmetrical snap).
        _, bottom, _ = play("Minions", 9500, 10500, side=0)
        _, top, _ = play("Minions", 9500, 22500, side=1)
        bottom_offsets = [(p[3] - 9500, p[4] - 10500) for p in bottom]
        top_offsets = [(p[3] - 9500, p[4] - 22500) for p in top]
        self.assertEqual(bottom_offsets, [(0, 577), (499, -288), (-499, -288)])
        self.assertEqual(top_offsets, [(0, -577), (499, 288), (-499, 288)])
        self.assertEqual([(dx, -dy) for dx, dy in top_offsets], bottom_offsets)

    def test_the_lane_mirror_negates_the_width_on_a_lane_one_tile(self):
        # For a three-slot formation the mirror applies on lane 1 only.
        self.assertEqual(assign_lane(TILE_MAP, 9500, 10500, -1, 0), 2)
        self.assertEqual(assign_lane(TILE_MAP, 2500, 14500, -1, 0), 1)
        _, base, _ = play("Minions", 9500, 10500, side=0)
        _, mirrored, _ = play("Minions", 2500, 14500, side=0)
        base_offsets = [(p[3] - 9500, p[4] - 10500) for p in base]
        mirror_offsets = [(p[3] - 2500, p[4] - 14500) for p in mirrored]
        self.assertEqual(mirror_offsets, [(-dx, dy) for dx, dy in base_offsets])


class ReferenceConformanceTest(unittest.TestCase):
    """Pins the port's placement to the crforge reference @ 1f4243c4."""

    def test_the_ring_widens_by_the_primary_count_sine(self):
        # Formation.java:90-94 divides radius*577 by
        # sine1024(90/primaryCount)*1000/1024, so only three slots widen by
        # 577/500. Cases are (count, base radius, reference radius).
        cases = {
            "Goblins": (4, 700, 1077),
            "Barbarians": (5, 700, 1311),
            "MinionHorde": (6, 600, 1341),
            # RoyalRecruits_Chess (8, 100 -> 303) left this list: its
            # SummonWidth 17000 lays it on a line, which is never widened.
            "SkeletonArmy": (15, 500, 2774),
        }
        for card, (count, base, reference_radius) in cases.items():
            with self.subTest(card=card):
                self.assertEqual(SPAWN_ALL[card]["count"], count)
                self.assertEqual(formation_radius(card)[0], reference_radius)
                denominator = sine1024(90 // count) * 1000 // 1024
                self.assertEqual(base * 577 // denominator, reference_radius)
        # Eight or more slots then spiral out (Formation.java:95-98): every
        # seventh index lands on the point, and the 15-skeleton army no longer
        # stands on a single ring.
        self.assertEqual(PINNED_SPAWNS["SkeletonArmy"][0][1:3], (TILE_X, TILE_Y))
        self.assertGreater(len(set((x, y) for _, x, y, _ in PINNED_SPAWNS["SkeletonArmy"])),
                           7)

    def test_bats_uses_the_published_45_degree_angle_shift(self):
        self.assertEqual(row_data("Bat")["spawn_angle_shift"], 45)
        # Formation.java:81-88 adds the first row's angle shift (45) to the
        # five-slot 180-degree turn, so the first body is off the +length axis.
        self.assertEqual(PINNED_SPAWNS["Bats"][0],
                         ("Bat", 8507, 11493, 0))
        self.assertNotEqual(PINNED_SPAWNS["Bats"][0][1], TILE_X)


if __name__ == "__main__":
    unittest.main()
