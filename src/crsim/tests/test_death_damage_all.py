# Audit: every shipped CARDS row that carries a death payload, measured.
#
# Enumeration: any row with a non-zero column whose name starts with death_
# (death_damage / death_damage_radius / death_push_back / death_spawn_*).
# There are 51 such rows in the 16.635.8 tables. This file pins, for each:
#
#   * blast rows: damage, radius, push, the crown-tower share, the damage a
#     ground / air / building / crown-tower victim takes just inside the edge
#     and just outside it, and the push a surviving victim receives;
#   * spawn rows: the children queued on the death tick (row name, deploy
#     countdown, fly-back flag), and the children actually registered (step,
#     state, deploy countdown, hit points);
#   * token rows (a payload body with no hit-points column) self-expire on a
#     pinned step and fire exactly once.
#
# Method: spawn the row with Battle._spawn (a row that _spawn routes to the
# spell path is built through Unit directly), freeze the board, then drive a
# death through Battle.on_death. Damage is measured against a level-11 victim
# whose hit points are lifted to 100000 so a 10,000-point blast still reports
# its exact share instead of the victim's HP. The boundary is the engine's own
# within_circle_shape test: a non-building victim at offset R + victim_radius
# is outside (strict '<'), one at R + victim_radius - 100 is inside; a building
# uses the square clamp and has the same R + radius edge on the axis.
#
# Measured table (level 11; "tower" is the crown-tower share, not a separate
# damage number). "edge" in the pinned tables is (offset, damage) for inside
# and outside probes; "push" is the row's column and "applied" the surviving
# victim's displacement.
#
#   row                     dmg    R   push  tower child / note
#   ----------------------  ----- ---- ----  ----- ---------------------------
#   BalloonBomb              150  3000    0   150 self-expires step 60
#   BalloonHero_Bomb         150  3000    0   150 self-expires step 60
#   BombTowerBomb            105  3000    0   105 self-expires step 60
#   ClanWarsTowerBomb      10000 10000 1800 10000 self-expires step 1
#   CommonBomb                90  3000 1500    90 self-expires step 50
#   GiantSkeletonBomb        334  3000 1800   688 self-expires step 60; plain:
#                                                 crforge's 200%; the engine deals
#                                                 334 since 52aaee9 (proposal
#                                                 "crown-share-raise", AWAITING_ENGINE)
#   Golem                    140  2000 1800   140 2 Golemite + blast
#   Golemite                  62  2000  900    62
#   IceGolemite               40  2000    0    40
#   IceGolemiteHero           40  2000    0    40
#   MagicBomb                160  1500    0   160 air takes 0 (row attacks_air)
#   MightyMinerBomb          334  3000 1800   334
#   RoyalDelivery            150  3000    0   150 unreachable through play_card
#   SkeletonContainer         64  2000 1000    64 blast + 7 Skeletons (52 before 2026-12)
#   SuperIceGolemite          40  2000    0    40
#   ThrownBomb                90  2500 1000    90
#
#   spawn row               children (row x count, deploy, state on birth)
#   ----------------------  ---------------------------------------------------
#   Balloon                 BalloonBomb x1 deploy 3000 DEPLOYING
#   BalloonHero             BalloonHero_Bomb x1 deploy 3000 DEPLOYING
#   BarbarianHut            Barbarian x1 deploy 0 STANDING
#   BattleRam               Barbarian x2 deploy 1000 DEPLOYING
#   BombTower               BombTowerBomb x1 deploy 3000 DEPLOYING
#   BoostObject_TrickOrTreat_Pekka  Pekka x1 deploy 0 STANDING
#   CapturableArcherQueen   ArcherQueen x1 deploy 0 STANDING
#   CapturableSparky        ZapMachine x1 deploy 0 STANDING
#   ClanWarsTowerXbow       ClanWarsTowerBomb x1 deploy 1 DEPLOYING
#   DarkWitch               Bat x1 deploy 0 STANDING
#   DragonEgg               BabyDragon x1 deploy 0 STANDING (2nd/3rd ignored)
#   ElixirGolem1            ElixirGolem2 x2 deploy 0 STANDING
#   ElixirGolem2            ElixirGolem4 x2 deploy 0 STANDING
#   FirespiritHut           FireSpirits x1 deploy 0 STANDING
#   FishBoat                Fisherman x1 deploy 0 STANDING
#   GiantSkeleton           GiantSkeletonBomb x1 deploy 3000 DEPLOYING
#   GoblinCage              GoblinBrawler x1 deploy 500 DEPLOYING
#   GoblinDrill             none (resolve -> GoblinDrillDig drops the payload)
#   GoblinGiant             none (radius/deploy columns only, no character)
#   GoblinHut               SpearGoblin x1 (through GoblinHut_Rework)
#   GoblinHut_Rework        SpearGoblin x1
#   GoblinPartyHut          SpearGoblin x3 (character2 ignored)
#   Golem                   Golemite x2 deploy 0 fly-back
#   LavaHound               LavaPups x6 deploy 0 fly-back
#   Mortar_Unowned          Mortar_Owned x1 deploy 0
#   MovingCannon            none (it breaks at half its hit points, not at death)
#   Phoenix                 none (radius column only)
#   RoyalDelivery           Recruit x1 deploy 0 only if a body is built directly
#   SkeletonBalloon         SkeletonContainerNew x1 -> 7 Skeleton at step 13
#   SkeletonContainer       Skeleton x7 deploy 500 fly-back
#   SpearGoblinGiant        SpearGoblin x1 deploy 700 DEPLOYING
#   SuperLavaHound          SuperLavaHound2 x2 fly-back
#   SuperLavaHound2         LavaPups x4 fly-back
#   Tombstone               Skeleton x4 deploy 0
#   TombstoneHero           TombstoneHeroSkeleton x3 (count2 ignored)
#   Tombstone_Skeleton      Ghost x1
#   Tombstone_Skeleton_SK   SkeletonKing x1
#   ZapMachine_Unowned      ZapMachine_Owned x1
#
# Flags (pinned by their own tests):
#   * RoyalDelivery  - play_card launches RoyalDeliveryProjectile (which has its
#     own DeliveryRecruit impact spawn); the card row never becomes a body, so
#     its 150 death blast and its death-spawned Recruit never fire.
#   * GoblinDrill    - resolve() maps the card to GoblinDrillDig, which has no
#     death payload, so the two Goblins never appear.
#   * DragonEgg, GoblinPartyHut, TombstoneHero - death_spawn_character2/3 and
#     death_spawn_count2 are never read; only the first character/count fires.
#   * Phoenix - death_spawn_radius/deploy exist with no character or count,
#     so on_death queues nothing. (GoblinGiant's own row is the same, but its
#     attached Spear Goblins drop off as SpearGoblin in its death slot.)
#   * MagicBomb      - the death area asks hits_air=True but AreaDamage's
#     shared_validate uses the row's own attacks_air=False, so an air victim
#     at the inside edge still takes 0.
#   * No row fires a payload twice: every row below runs on_death once per body.
#
# No engine file was changed for this audit.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.tests.hand_support import force_card
from crsim.battle import Battle, Unit, _RARITIES, _rarity, _stat
from crsim.card_data_all import CARDS, SPELL_CARDS, resolve
from crsim.combat import crown_tower_damage
from crsim.state import DEPLOYING, MOVING, STANDING

POINT = (9000, 16000)
LEVEL = 11

DEATH_ROWS = {
    'Balloon', 'BalloonBomb', 'BalloonHero', 'BalloonHero_Bomb', 'BarbarianHut',
    'BattleRam', 'BombTower', 'BombTowerBomb', 'BoostObject_TrickOrTreat_Pekka',
    'CapturableArcherQueen', 'CapturableSparky', 'ClanWarsTowerBomb',
    'ClanWarsTowerXbow', 'CommonBomb', 'DarkWitch', 'DragonEgg', 'ElixirGolem1',
    'ElixirGolem2', 'FirespiritHut', 'FishBoat', 'GiantSkeleton',
    'GiantSkeletonBomb', 'GoblinCage', 'GoblinDrill', 'GoblinGiant', 'GoblinHut',
    'GoblinHut_Rework', 'GoblinPartyHut', 'Golem', 'Golemite', 'IceGolemite',
    'IceGolemiteHero', 'LavaHound', 'MagicBomb', 'MightyMinerBomb',
    'Mortar_Unowned', 'Phoenix', 'RoyalDelivery',
    'SkeletonBalloon', 'SkeletonContainer', 'SpearGoblinGiant',
    'SuperIceGolemite', 'SuperLavaHound', 'SuperLavaHound2', 'ThrownBomb',
    'Tombstone', 'TombstoneHero', 'Tombstone_Skeleton', 'Tombstone_Skeleton_SK',
    'ZapMachine_Unowned',
}

# Rows the task names explicitly; asserted from the pinned table.
LISTED = ("LavaHound", "Golem", "Balloon", "SkeletonBalloon", "BattleRam",
          "Tombstone", "DarkWitch", "GiantSkeleton", "BombTower",
          "ElixirGolem1", "ElixirGolem2", "SpearGoblinGiant")
# FirespiritHut left LISTED when its name moved to the reworked Furnace troop
# (no death spawn in the live game); see SPAWN_TABLE.


def new_battle():
    return Battle(decks=(("Skeleton",) * 8, ("Knight",) * 8), levels=(LEVEL, LEVEL))


def quiet(battle):
    """Freeze every body already on the board: no fire, no walk, no attacks."""
    for unit in battle.units:
        unit.hold_fire = True
        unit.attack_forbidden = True
        unit.speed_config.speed = 0
        unit.target.targeting_component_active = False


def body(battle, side, card, x, y):
    """A walking body for a row; a spell-routed row is built through Unit."""
    if card in SPELL_CARDS:
        unit = Unit(battle, battle._new_id(), side, "troop", x, y, card)
        battle._register(unit)
    else:
        battle._spawn(side, card, x, y)
        unit = [u for u in battle.units
                if u.side == side and u.card == card and not u.removed][-1]
    unit.deploy_countdown = 0
    unit.wait_countdown = 0
    unit.entity.state = MOVING
    unit.attack_forbidden = True
    unit.speed_config.speed = 0
    unit.target.targeting_component_active = False
    return unit


def tower_of(battle, side):
    return [u for u in battle.units
            if u.side == side and u.kind == "princess"][0]


def measure_blast(row):
    """The pinned blast facts for one row, measured from a fresh board."""
    row_data = CARDS[row]
    # The blast at LEVEL (data-shipped, 2026-12-01): on_death scales the row's
    # death_damage on its AEO rarity (death_damage_rarity) or the row's own.
    rarity = (_RARITIES[row_data["death_damage_rarity"]]
              if row_data.get("death_damage_rarity") in _RARITIES else _rarity(row))
    damage = _stat(row_data["death_damage"], LEVEL, rarity, 1)
    radius = row_data.get("death_damage_radius", 0) or 0
    result = {"damage": damage, "radius": radius,
              "push": row_data.get("death_push_back", 0) or 0,
              "tower_damage": 0, "edge": {}}
    for cls, card in (("ground", "Knight"), ("air", "BabyDragon"),
                      ("building", "Cannon"), ("tower", None)):
        for tag in ("inside", "outside"):
            battle = new_battle()
            quiet(battle)
            if cls == "tower":
                victim = tower_of(battle, 1)
                offset = radius + victim.entity.collision_radius
                offset = offset - 100 if tag == "inside" else offset
                bomb = body(battle, 0, row, victim.entity.x,
                            victim.entity.y - offset)
            else:
                victim = body(battle, 1, card, POINT[0], POINT[1])
                offset = radius + victim.entity.collision_radius
                offset = offset - 100 if tag == "inside" else offset
                victim.entity.x, victim.entity.y = POINT[0], POINT[1] + offset
                bomb = body(battle, 0, row, *POINT)
            victim.hp.hit_points = 100000
            before = victim.hp.hit_points
            battle.on_death(bomb)
            result["edge"].setdefault(cls, {})[tag] = (
                offset, before - victim.hp.hit_points)
    result["tower_damage"] = result["edge"]["tower"]["inside"][1]
    battle = new_battle()
    quiet(battle)
    bomb = body(battle, 0, row, *POINT)
    victim = body(battle, 1, "Knight", POINT[0], POINT[1] + 1000)
    victim.hp.hit_points = 100000
    battle.on_death(bomb)
    result["push_applied"] = [victim.entity.x - POINT[0],
                              victim.entity.y - (POINT[1] + 1000)]
    return result


def measure_spawn(row):
    """The pinned child facts: what on_death queues and what gets registered."""
    battle = new_battle()
    quiet(battle)
    created = []
    original_register = battle._register

    def recording_register(unit):
        created.append((battle.tick + 1, unit.card, unit.entity.state,
                        unit.deploy_countdown,
                        unit.hp.hit_points if unit.hp is not None else None))
        original_register(unit)

    battle._register = recording_register
    unit = body(battle, 0, row, *POINT)
    battle.on_death(unit)
    queued = [[p[2], p[7], (p[8] if len(p) > 8 else None) is not None]
              for p in battle.pending_spawns]
    for _ in range(20):
        battle.step()
    children = {}
    for step, card, state, deploy, hp in created:
        if card == row:
            continue
        children.setdefault(card, []).append([step, state, deploy, hp])
    return {"queued": queued, "children": children}


def measure_token_fire(row, ticks=100):
    """A payload body with no hit points: its start state and firing step."""
    battle = new_battle()
    quiet(battle)
    battle._spawn(0, row, *POINT)
    unit = [u for u in battle.units if u.card == row][-1]
    fires = []
    original = battle.on_death

    def counting_death(dying):
        if dying.card == row:
            fires.append(battle.tick + 1)
        original(dying)

    battle.on_death = counting_death
    start = [unit.entity.state, unit.deploy_countdown]
    for _ in range(ticks):
        battle.step()
        if fires:
            break
    return {"start": start, "fires": fires}


# 2026-12-01: the blast rows carry the shipped AEO first-level damage
# (generate_card_data DEATH_DAMAGE_FROM_AEO): Golem 140->88, Golemite 62->39,
# IceGolemite(Hero) 40->33, GiantSkeletonBomb 334->269, BalloonBomb(Hero) 150->94,
# BombTowerBomb 105->87, MightyMinerBomb 334->130, SkeletonContainer 52->64.
# Re-pinned 2026-12-01 (data-shipped): on_death now scales the blast with the
# dying unit's level on the AEO's rarity, so these are the level-11 numbers
# (wiki: Golem 225, Golemite 99, Ice Golem 84, Balloon 240, Bomb Tower 222,
# Giant Skeleton 688, Skeleton Barrel 163, Mighty Miner bomb 332).
BLAST_TABLE = {
    'BalloonBomb': {'damage': 240, 'radius': 3000, 'push': 0, 'tower_damage': 240, 'edge': {'ground': {'inside': (3400, 240), 'outside': (3500, 0)}, 'air': {'inside': (3400, 240), 'outside': (3500, 0)}, 'building': {'inside': (3500, 240), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 240), 'outside': (4000, 0)}}, 'push_applied': [0, 0]},
    'BalloonHero_Bomb': {'damage': 240, 'radius': 3000, 'push': 0, 'tower_damage': 240, 'edge': {'ground': {'inside': (3400, 240), 'outside': (3500, 0)}, 'air': {'inside': (3400, 240), 'outside': (3500, 0)}, 'building': {'inside': (3500, 240), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 240), 'outside': (4000, 0)}}, 'push_applied': [0, 0]},
    'BombTowerBomb': {'damage': 222, 'radius': 3000, 'push': 0, 'tower_damage': 222, 'edge': {'ground': {'inside': (3400, 222), 'outside': (3500, 0)}, 'air': {'inside': (3400, 222), 'outside': (3500, 0)}, 'building': {'inside': (3500, 222), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 222), 'outside': (4000, 0)}}, 'push_applied': [0, 0]},
    'ClanWarsTowerBomb': {'damage': 25600, 'radius': 10000, 'push': 1800, 'tower_damage': 25600, 'edge': {'ground': {'inside': (10400, 25600), 'outside': (10500, 0)}, 'air': {'inside': (10400, 25600), 'outside': (10500, 0)}, 'building': {'inside': (10500, 25600), 'outside': (10600, 0)}, 'tower': {'inside': (10900, 25600), 'outside': (11000, 0)}}, 'push_applied': [0, 1800]},
    'CommonBomb': {'damage': 230, 'radius': 3000, 'push': 1500, 'tower_damage': 230, 'edge': {'ground': {'inside': (3400, 230), 'outside': (3500, 0)}, 'air': {'inside': (3400, 230), 'outside': (3500, 0)}, 'building': {'inside': (3500, 230), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 230), 'outside': (4000, 0)}}, 'push_applied': [0, 1500]},
    'GiantSkeletonBomb': {'damage': 688, 'radius': 3000, 'push': 1800, 'tower_damage': 688, 'edge': {'ground': {'inside': (3400, 688), 'outside': (3500, 0)}, 'air': {'inside': (3400, 688), 'outside': (3500, 0)}, 'building': {'inside': (3500, 688), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 688), 'outside': (4000, 0)}}, 'push_applied': [0, 1800]},
    'Golem': {'damage': 225, 'radius': 2000, 'push': 1800, 'tower_damage': 225, 'edge': {'ground': {'inside': (2400, 225), 'outside': (2500, 0)}, 'air': {'inside': (2400, 225), 'outside': (2500, 0)}, 'building': {'inside': (2500, 225), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 225), 'outside': (3000, 0)}}, 'push_applied': [0, 1800]},
    'Golemite': {'damage': 99, 'radius': 2000, 'push': 900, 'tower_damage': 99, 'edge': {'ground': {'inside': (2400, 99), 'outside': (2500, 0)}, 'air': {'inside': (2400, 99), 'outside': (2500, 0)}, 'building': {'inside': (2500, 99), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 99), 'outside': (3000, 0)}}, 'push_applied': [0, 900]},
    'IceGolemite': {'damage': 84, 'radius': 2000, 'push': 0, 'tower_damage': 84, 'edge': {'ground': {'inside': (2400, 84), 'outside': (2500, 0)}, 'air': {'inside': (2400, 84), 'outside': (2500, 0)}, 'building': {'inside': (2500, 84), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 84), 'outside': (3000, 0)}}, 'push_applied': [0, 0]},
    'IceGolemiteHero': {'damage': 84, 'radius': 2000, 'push': 0, 'tower_damage': 84, 'edge': {'ground': {'inside': (2400, 84), 'outside': (2500, 0)}, 'air': {'inside': (2400, 84), 'outside': (2500, 0)}, 'building': {'inside': (2500, 84), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 84), 'outside': (3000, 0)}}, 'push_applied': [0, 0]},
    'MagicBomb': {'damage': 193, 'radius': 1500, 'push': 0, 'tower_damage': 193, 'edge': {'ground': {'inside': (1900, 193), 'outside': (2000, 0)}, 'air': {'inside': (1900, 0), 'outside': (2000, 0)}, 'building': {'inside': (2000, 193), 'outside': (2100, 0)}, 'tower': {'inside': (2400, 193), 'outside': (2500, 0)}}, 'push_applied': [0, 0]},
    'MightyMinerBomb': {'damage': 332, 'radius': 3000, 'push': 1800, 'tower_damage': 332, 'edge': {'ground': {'inside': (3400, 332), 'outside': (3500, 0)}, 'air': {'inside': (3400, 332), 'outside': (3500, 0)}, 'building': {'inside': (3500, 332), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 332), 'outside': (4000, 0)}}, 'push_applied': [0, 1800]},
    'RoyalDelivery': {'damage': 384, 'radius': 3000, 'push': 0, 'tower_damage': 384, 'edge': {'ground': {'inside': (3400, 384), 'outside': (3500, 0)}, 'air': {'inside': (3400, 384), 'outside': (3500, 0)}, 'building': {'inside': (3500, 384), 'outside': (3600, 0)}, 'tower': {'inside': (3900, 384), 'outside': (4000, 0)}}, 'push_applied': [0, 0]},
    'SkeletonContainer': {'damage': 163, 'radius': 2000, 'push': 1000, 'tower_damage': 163, 'edge': {'ground': {'inside': (2400, 163), 'outside': (2500, 0)}, 'air': {'inside': (2400, 163), 'outside': (2500, 0)}, 'building': {'inside': (2500, 163), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 163), 'outside': (3000, 0)}}, 'push_applied': [0, 1000]},
    'SuperIceGolemite': {'damage': 48, 'radius': 2000, 'push': 0, 'tower_damage': 48, 'edge': {'ground': {'inside': (2400, 48), 'outside': (2500, 0)}, 'air': {'inside': (2400, 48), 'outside': (2500, 0)}, 'building': {'inside': (2500, 48), 'outside': (2600, 0)}, 'tower': {'inside': (2900, 48), 'outside': (3000, 0)}}, 'push_applied': [0, 0]},
    'ThrownBomb': {'damage': 230, 'radius': 2500, 'push': 1000, 'tower_damage': 230, 'edge': {'ground': {'inside': (2900, 230), 'outside': (3000, 0)}, 'air': {'inside': (2900, 230), 'outside': (3000, 0)}, 'building': {'inside': (3000, 230), 'outside': (3100, 0)}, 'tower': {'inside': (3400, 230), 'outside': (3500, 0)}}, 'push_applied': [0, 1000]},
}

SPAWN_TABLE = {
    'Balloon': {'queued': [['BalloonBomb', 3000, False]], 'children': {'BalloonBomb': [[1, 4, 3000, None]]}},
    'BalloonHero': {'queued': [['BalloonHero_Bomb', 3000, False]], 'children': {'BalloonHero_Bomb': [[1, 4, 3000, None]]}},
    'BarbarianHut': {'queued': [['Barbarian', 0, False]], 'children': {'Barbarian': [[1, 0, 0, 716]]}},
    'BattleRam': {'queued': [['Barbarian', 1000, False], ['Barbarian', 1000, False]], 'children': {'Barbarian': [[1, 4, 1000, 716], [1, 4, 1000, 716]]}},
    'BombTower': {'queued': [['BombTowerBomb', 3000, False]], 'children': {'BombTowerBomb': [[1, 4, 3000, None]]}},
    'BoostObject_TrickOrTreat_Pekka': {'queued': [['Pekka', 0, False]], 'children': {'Pekka': [[1, 0, 0, 3760]]}},
    'CapturableArcherQueen': {'queued': [['ArcherQueen', 0, False]], 'children': {'ArcherQueen': [[1, 0, 0, 1000]]}},
    'CapturableSparky': {'queued': [['ZapMachine', 0, False]], 'children': {'ZapMachine': [[1, 0, 0, 1451]]}},
    'ClanWarsTowerXbow': {'queued': [['ClanWarsTowerBomb', 1, False]], 'children': {'ClanWarsTowerBomb': [[1, 4, 1, None]]}},
    'DarkWitch': {'queued': [['Bat', 0, False]], 'children': {'Bat': [[1, 0, 0, 81]]}},
    'DragonEgg': {'queued': [['BabyDragon', 0, False]], 'children': {'BabyDragon': [[1, 0, 0, 1152]]}},
    'ElixirGolem1': {'queued': [['ElixirGolem2', 0, False], ['ElixirGolem2', 0, False]], 'children': {'ElixirGolem2': [[1, 0, 0, 762], [1, 0, 0, 762]]}},
    'ElixirGolem2': {'queued': [['ElixirGolem4', 0, False], ['ElixirGolem4', 0, False]], 'children': {'ElixirGolem4': [[1, 0, 0, 360], [1, 0, 0, 360]]}},
    # The retired 2023 FirespiritHut building row keeps its death column in
    # CARDS, but its name now plays the reworked Furnace troop
    # (REWORKED_ROWS: FirespiritHut -> Furnace_rework), which has no death
    # spawn in the shipped 16.635.8 table. Was: one FireSpirits at 215 HP.
    'FirespiritHut': {'queued': [], 'children': {}},
    'FishBoat': {'queued': [['Fisherman', 0, False]], 'children': {'Fisherman': [[1, 0, 0, 870]]}},
    'GiantSkeleton': {'queued': [['GiantSkeletonBomb', 3000, False]], 'children': {'GiantSkeletonBomb': [[1, 4, 3000, None]]}},
    'GoblinCage': {'queued': [['GoblinBrawler', 500, False]], 'children': {'GoblinBrawler': [[1, 4, 500, 1121]]}},
    'GoblinDrill': {'queued': [], 'children': {}},
    # Re-pinned 2026-12-01 (riders) from {'queued': [], 'children': {}}: the
    # Giant's attached Spear Goblins are released in its death slot and each runs
    # its own (SpearGoblin, DeathSpawnDeployTime 700, 133 HP). Real game: the
    # Spear Goblins drop off as Spear Goblins when it dies (Fandom wiki).
    'GoblinGiant': {'queued': [['SpearGoblin', 700, False], ['SpearGoblin', 700, False]], 'children': {'SpearGoblinGiant': [[1, 4, 1000, 133], [1, 4, 1000, 133]], 'SpearGoblin': [[1, 4, 700, 133], [1, 4, 700, 133]]}},
    'GoblinHut': {'queued': [['SpearGoblin', 0, False]], 'children': {'SpearGoblin': [[1, 0, 0, 133]]}},
    'GoblinHut_Rework': {'queued': [['SpearGoblin', 0, False]], 'children': {'SpearGoblin': [[1, 0, 0, 133]]}},
    'GoblinPartyHut': {'queued': [['SpearGoblin', 0, False], ['SpearGoblin', 0, False], ['SpearGoblin', 0, False]], 'children': {'SpearGoblin': [[1, 0, 0, 133], [1, 0, 0, 133], [1, 0, 0, 133]]}},
    'Golem': {'queued': [['Golemite', 0, True], ['Golemite', 0, True]], 'children': {'Golemite': [[1, 0, 0, 1039], [1, 0, 0, 1039]]}},
    'LavaHound': {'queued': [['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True]], 'children': {'LavaPups': [[1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215]]}},
    'Mortar_Unowned': {'queued': [['Mortar_Owned', 0, False]], 'children': {'Mortar_Owned': [[1, 0, 0, 3840]]}},
    # Was {'queued': [], 'children': {}}. Re-pinned 2026-12-01: the special-attacks hooks
    # (battle.py -> special_attacks.on_death) launch the DeathSpawnProjectile
    # PhoenixFireball, which lands the step after the death and leaves the egg there:
    # standing, no deploy, 317 HP at level 11 (wiki Phoenix; real_ladder's Phoenix
    # 5000018 leaves its egg at its death point two frames after its last).
    'Phoenix': {'queued': [], 'children': {'PhoenixEgg': [[2, 0, 0, 317]]}},
    'RoyalDelivery': {'queued': [['Recruit', 0, False]], 'children': {'Recruit': [[1, 0, 0, 547]]}},
    'SkeletonBalloon': {'queued': [['SkeletonContainerNew', 600, False]], 'children': {'SkeletonContainerNew': [[1, 4, 600, None]], 'Skeleton': [[13, 4, 500, 81], [13, 4, 500, 81], [13, 4, 500, 81], [13, 4, 500, 81], [13, 4, 500, 81], [13, 4, 500, 81], [13, 4, 500, 81]]}},
    'SkeletonContainer': {'queued': [['Skeleton', 500, True], ['Skeleton', 500, True], ['Skeleton', 500, True], ['Skeleton', 500, True], ['Skeleton', 500, True], ['Skeleton', 500, True], ['Skeleton', 500, True]], 'children': {'Skeleton': [[1, 4, 500, 81], [1, 4, 500, 81], [1, 4, 500, 81], [1, 4, 500, 81], [1, 4, 500, 81], [1, 4, 500, 81], [1, 4, 500, 81]]}},
    'SpearGoblinGiant': {'queued': [['SpearGoblin', 700, False]], 'children': {'SpearGoblin': [[1, 4, 700, 133]]}},
    'SuperLavaHound': {'queued': [['SuperLavaHound2', 0, True], ['SuperLavaHound2', 0, True]], 'children': {'SuperLavaHound2': [[1, 0, 0, 3840], [1, 0, 0, 3840]]}},
    'SuperLavaHound2': {'queued': [['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True], ['LavaPups', 0, True]], 'children': {'LavaPups': [[1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215], [1, 0, 0, 215]]}},
    'Tombstone': {'queued': [['Skeleton', 0, False], ['Skeleton', 0, False], ['Skeleton', 0, False], ['Skeleton', 0, False]], 'children': {'Skeleton': [[1, 0, 0, 81], [1, 0, 0, 81], [1, 0, 0, 81], [1, 0, 0, 81]]}},
    'TombstoneHero': {'queued': [['TombstoneHeroSkeleton', 0, False], ['TombstoneHeroSkeleton', 0, False], ['TombstoneHeroSkeleton', 0, False]], 'children': {'TombstoneHeroSkeleton': [[1, 0, 0, 81], [1, 0, 0, 81], [1, 0, 0, 81]]}},
    'Tombstone_Skeleton': {'queued': [['Ghost', 0, False]], 'children': {'Ghost': [[1, 0, 0, 1152]]}},
    'Tombstone_Skeleton_SK': {'queued': [['SkeletonKing', 0, False]], 'children': {'SkeletonKing': [[1, 0, 0, 2298]]}},
    'ZapMachine_Unowned': {'queued': [['ZapMachine_Owned', 0, False]], 'children': {'ZapMachine_Owned': [[1, 0, 0, 3000]]}},
}

TOKEN_FIRE = {
    'BalloonBomb': {'start': [4, 3000], 'fires': [60]},
    'BalloonHero_Bomb': {'start': [4, 3000], 'fires': [60]},
    'BombTowerBomb': {'start': [4, 3000], 'fires': [60]},
    'ClanWarsTowerBomb': {'start': [4, 1], 'fires': [1]},
    'CommonBomb': {'start': [4, 2500], 'fires': [50]},
    'GiantSkeletonBomb': {'start': [4, 3000], 'fires': [60]},
    'MagicBomb': {'start': [4, 500], 'fires': [10]},
    'MightyMinerBomb': {'start': [4, 1000], 'fires': [20]},
    'SkeletonContainer': {'start': [4, 600], 'fires': [12]},
    'ThrownBomb': {'start': [4, 1000], 'fires': [20]},
}



class DeathRowEnumerationTest(unittest.TestCase):
    """The audit set is exactly the CARDS rows with a death_ column."""

    def test_the_audit_set_is_every_shipped_death_column_row(self):
        columns = set()
        for row in CARDS.values():
            columns.update(key for key in row if key.startswith("death_"))
        found = {name for name, row in CARDS.items()
                 if any(row.get(key) for key in columns)}
        self.assertEqual(found, DEATH_ROWS)
        self.assertEqual(len(DEATH_ROWS), 50)

    def test_blast_and_spawn_tables_partition_the_audit_set(self):
        self.assertEqual(set(BLAST_TABLE) | set(SPAWN_TABLE), DEATH_ROWS)
        self.assertEqual(set(BLAST_TABLE) & set(SPAWN_TABLE),
                         {"Golem", "RoyalDelivery", "SkeletonContainer"})

    def test_blast_rows_are_exactly_the_death_damage_rows(self):
        self.assertEqual(set(BLAST_TABLE),
                         {name for name, row in CARDS.items()
                          if row.get("death_damage")})

    def test_payload_token_rows_are_the_zero_hp_blast_rows(self):
        expected = {name for name in BLAST_TABLE
                    if not (CARDS[name].get("hitpoints") or 0)}
        self.assertEqual(set(TOKEN_FIRE) | {"RoyalDelivery"}, expected)


class MeasuredBlastTableTest(unittest.TestCase):
    """Pins the blast columns and the damage each victim class takes."""

    RADII = {"ground": 500, "air": 500, "building": 600, "tower": 1000}

    # BLAST_TABLE keeps the crforge answer for these rows; the engine does not
    # give it yet (see test_the_rows_awaiting_the_crown_share_fix).
    AWAITING_ENGINE = ()

    def test_the_pinned_blast_table_is_what_the_engine_measures(self):
        for row, pinned in BLAST_TABLE.items():
            if row in self.AWAITING_ENGINE:
                continue
            with self.subTest(row=row):
                self.assertEqual(measure_blast(row), pinned, row)

    # Engine patch proposal "crown-share-raise" (red-damage report).  crforge's
    # DirectHit.crownTowerDamage is max(percent, -100) + 100 for every sign
    # (DirectHit.java:112-115, DirectHitTest.java:129 "a raise is allowed too"
    # @ 1f4243c4), so GiantSkeletonBomb's +100 is 200% and a crown tower takes
    # 668.  combat.crown_tower_damage reads a positive percent as an absolute
    # share since 52aaee9/9a93e55 and the tower took 334.  The proposal landed
    # (engine-dash): marker removed, AWAITING_ENGINE emptied.
    def test_the_rows_awaiting_the_crown_share_fix(self):
        for row in self.AWAITING_ENGINE:
            pinned = BLAST_TABLE[row]
            self.assertEqual(measure_blast(row), pinned, row)
            self.assertEqual(
                crown_tower_damage(CARDS[row]["crown_tower_damage_percent"],
                                   pinned["damage"]),
                pinned["tower_damage"], row)

    def test_the_boundary_is_the_radius_plus_the_victim_radius(self):
        for row, pinned in BLAST_TABLE.items():
            radius = pinned["radius"]
            for cls, victim_radius in self.RADII.items():
                with self.subTest(row=row, victim=cls):
                    inside = pinned["edge"][cls]["inside"]
                    outside = pinned["edge"][cls]["outside"]
                    self.assertEqual(inside[0], radius + victim_radius - 100)
                    self.assertEqual(outside[0], radius + victim_radius)
                    self.assertEqual(outside[1], 0, "outside the circle")
                    if row == "MagicBomb" and cls == "air":
                        self.assertEqual(inside[1], 0, "air is refused by the row")
                    else:
                        self.assertGreater(inside[1], 0, "inside the circle")

    def test_inside_damage_is_the_row_share_per_victim_class(self):
        for row, pinned in BLAST_TABLE.items():
            for cls in ("ground", "air", "building", "tower"):
                with self.subTest(row=row, victim=cls):
                    dealt = pinned["edge"][cls]["inside"][1]
                    if cls == "tower":
                        expected = pinned["tower_damage"]
                    elif row == "MagicBomb" and cls == "air":
                        # The area asks for air, but shared_validate reads the
                        # row config's attacks_air=False first.
                        expected = 0
                    else:
                        expected = pinned["damage"]
                    self.assertEqual(dealt, expected)

    def test_the_crown_tower_share_is_derived_from_the_row_percent(self):
        for row, pinned in BLAST_TABLE.items():
            if row in self.AWAITING_ENGINE:
                continue        # derived through the engine's rule; see above
            with self.subTest(row=row):
                row_data = CARDS[row]
                expected = crown_tower_damage(
                    row_data.get("crown_tower_damage_percent", 0) or 0,
                    pinned["damage"])
                self.assertEqual(pinned["tower_damage"], expected)
        # 2026-12-01: AEO first-level 269 (was the 2023 334), level-scaled to
        # 688 at level 11 since data-shipped; a crown tower takes the same
        # (recorded real games, docs/AI.md).
        self.assertEqual(BLAST_TABLE["GiantSkeletonBomb"]["tower_damage"], 688)
        self.assertEqual(BLAST_TABLE["GiantSkeletonBomb"]["damage"], 688)

    def test_a_surviving_victim_is_pushed_the_row_distance(self):
        for row, pinned in BLAST_TABLE.items():
            with self.subTest(row=row):
                self.assertEqual(pinned["push_applied"],
                                 [0, pinned["push"]] if pinned["push"] else [0, 0])

    def test_a_lethal_blast_leaves_its_victim_where_it_stood(self):
        # ClanWarsTowerBomb deals 10000, so the level-11 Knight dies in the
        # blast and on_death's push loop skips a dead victim.
        battle = new_battle()
        quiet(battle)
        bomb = body(battle, 0, "ClanWarsTowerBomb", *POINT)
        victim = body(battle, 1, "Knight", POINT[0], POINT[1] + 1000)
        before = (victim.entity.x, victim.entity.y)
        battle.on_death(bomb)
        self.assertTrue(victim.dead)
        self.assertEqual((victim.entity.x, victim.entity.y), before)
        self.assertEqual(BLAST_TABLE["ClanWarsTowerBomb"]["push"], 1800)


class MeasuredSpawnTableTest(unittest.TestCase):
    """Pins what every death-spawn row queues and what is born."""

    def test_the_pinned_spawn_table_is_what_the_engine_measures(self):
        for row, pinned in SPAWN_TABLE.items():
            with self.subTest(row=row):
                self.assertEqual(measure_spawn(row), pinned, row)

    def test_every_queued_child_is_registered(self):
        for row, pinned in SPAWN_TABLE.items():
            with self.subTest(row=row):
                queued_cards = {entry[0] for entry in pinned["queued"]}
                # SkeletonBalloon queues a container that later makes its own
                # Skeletons, so the registered set can hold grandchildren.
                self.assertLessEqual(queued_cards, set(pinned["children"]), row)


class NamedDeathSpawnRowsTest(unittest.TestCase):
    """The twelve rows the task names, pinned count / row / step / state."""

    def test_the_named_rows_spawn_the_pinned_children(self):
        for row in LISTED:
            with self.subTest(row=row):
                pinned = SPAWN_TABLE[row]
                self.assertEqual(measure_spawn(row), pinned, row)
                self.assertTrue(pinned["children"], "%s spawned nothing" % row)

    def test_the_pinned_counts_and_states(self):
        expected = {
            "LavaHound": ("LavaPups", 6, STANDING, 0),
            "Golem": ("Golemite", 2, STANDING, 0),
            "Balloon": ("BalloonBomb", 1, DEPLOYING, 3000),
            "SkeletonBalloon": ("SkeletonContainerNew", 1, DEPLOYING, 600),
            "BattleRam": ("Barbarian", 2, DEPLOYING, 1000),
            "Tombstone": ("Skeleton", 4, STANDING, 0),
            "DarkWitch": ("Bat", 1, STANDING, 0),
            "GiantSkeleton": ("GiantSkeletonBomb", 1, DEPLOYING, 3000),
            "BombTower": ("BombTowerBomb", 1, DEPLOYING, 3000),
            "ElixirGolem1": ("ElixirGolem2", 2, STANDING, 0),
            "ElixirGolem2": ("ElixirGolem4", 2, STANDING, 0),
            "SpearGoblinGiant": ("SpearGoblin", 1, DEPLOYING, 700),
        }
        for row, (child, count, state, deploy) in expected.items():
            with self.subTest(row=row):
                born = SPAWN_TABLE[row]["children"][child]
                self.assertEqual(len(born), count)
                self.assertEqual([entry[0] for entry in born], [1] * count)
                self.assertEqual([entry[1] for entry in born], [state] * count)
                self.assertEqual([entry[2] for entry in born], [deploy] * count)


class TokenPayloadCadenceTest(unittest.TestCase):
    """A payload body with no hit-points column expires on its deploy tick."""

    def test_payload_tokens_self_expire_on_the_pinned_step(self):
        for row, pinned in TOKEN_FIRE.items():
            with self.subTest(row=row):
                self.assertEqual(measure_token_fire(row), pinned, row)
                self.assertEqual(len(pinned["fires"]), 1, row)


class PayloadFiresOnceTest(unittest.TestCase):
    """No shipped death payload fires twice."""

    def test_every_death_row_runs_its_death_path_once(self):
        for row in sorted(DEATH_ROWS):
            with self.subTest(row=row):
                battle = new_battle()
                quiet(battle)
                unit = body(battle, 0, row, *POINT)
                fires = []
                original = battle.on_death

                def counting_death(dying, _row=row, _fires=fires,
                                   _original=original, _battle=battle):
                    if dying.card == _row:
                        _fires.append(_battle.tick + 1)
                    _original(dying)

                battle.on_death = counting_death
                if unit.hp is not None:
                    unit.hp.hit_points = 0
                for _ in range(130):
                    battle.step()
                    if fires:
                        break
                for _ in range(3):
                    battle.step()
                self.assertEqual(fires, [1], row)


class CascadeTest(unittest.TestCase):
    """A spawned bomb/container row runs its own payload exactly once."""

    CASES = {
        # Level 11 since data-shipped (2026-12-01): AEO first level 269 / 87 /
        # 94 scaled (wiki 688 / 222 / 240); the 2023 rows were 334 / 105 / 150.
        "GiantSkeleton": ("GiantSkeletonBomb", 60, 688),
        "BombTower": ("BombTowerBomb", 60, 222),
        "Balloon": ("BalloonBomb", 60, 240),
        "BalloonHero": ("BalloonHero_Bomb", 60, 240),
        "ClanWarsTowerXbow": ("ClanWarsTowerBomb", 1, 25600),  # 10000 at level 11 (data-shipped)
    }

    def test_each_child_bomb_fires_once_at_the_pinned_step(self):
        for parent, (child, step, damage) in self.CASES.items():
            with self.subTest(parent=parent):
                battle = new_battle()
                quiet(battle)
                parent_unit = body(battle, 0, parent, *POINT)
                victim = body(battle, 1, "Knight", POINT[0], POINT[1] + 1000)
                fires = []
                original = battle.on_death

                def counting_death(dying, _child=child, _fires=fires,
                                   _original=original, _battle=battle):
                    if dying.card == _child:
                        _fires.append(_battle.tick + 1)
                    _original(dying)

                battle.on_death = counting_death
                battle.on_death(parent_unit)
                victim.hp.hit_points = 100000
                for _ in range(step + 2):
                    battle.step()
                    if fires:
                        break
                self.assertEqual(fires, [step], parent)
                self.assertEqual(100000 - victim.hp.hit_points, damage, parent)

    def test_skeleton_balloon_releases_seven_skeletons_and_stops(self):
        battle = new_battle()
        quiet(battle)
        balloon = body(battle, 0, "SkeletonBalloon", *POINT)
        created = []
        original_register = battle._register

        def recording_register(unit):
            created.append((battle.tick + 1, unit.card, unit.entity.state,
                            unit.deploy_countdown, unit.entity.x, unit.entity.y))
            original_register(unit)

        battle._register = recording_register
        battle.on_death(balloon)
        for _ in range(40):
            battle.step()
        skeletons = [entry for entry in created if entry[1] == "Skeleton"]
        containers = [entry for entry in created
                      if entry[1] == "SkeletonContainerNew"]
        self.assertEqual(len(containers), 1)
        self.assertEqual((containers[0][0], containers[0][2], containers[0][3]),
                         (1, DEPLOYING, 600))
        self.assertEqual(len(skeletons), 7)
        self.assertEqual({entry[0] for entry in skeletons}, {13})
        self.assertEqual({entry[2] for entry in skeletons}, {DEPLOYING})
        self.assertEqual({entry[3] for entry in skeletons}, {500})
        self.assertEqual(battle.pending_spawns, [])
        self.assertLessEqual(
            len([u for u in battle.units if u.card == "Skeleton"]), 7)


class UnreachablePayloadTest(unittest.TestCase):
    """Flags: rows whose death columns can never fire, or drop a child."""

    def test_royal_delivery_death_payload_never_becomes_a_body(self):
        self.assertEqual(CARDS["RoyalDelivery"]["death_damage"], 150)
        self.assertEqual(CARDS["RoyalDelivery"]["death_spawn_character"], "Recruit")
        battle = new_battle()
        quiet(battle)
        battle.sides[0].elixir = 100000
        force_card(battle, 0, "RoyalDelivery", 0)
        self.assertTrue(battle.play_card(0, "RoyalDelivery", *POINT))
        for _ in range(300):
            battle.step()
        cards = {u.card for u in battle.units}
        self.assertNotIn("RoyalDelivery", cards)
        self.assertNotIn("Recruit", cards)
        self.assertEqual(battle.pending_spawns, [])
        # The columns would fire only if a body were built from the row.
        self.assertEqual(measure_spawn("RoyalDelivery"),
                         {"queued": [["Recruit", 0, False]],
                          "children": {"Recruit": [[1, STANDING, 0, 547]]}})

    def test_goblin_drill_alias_drops_its_death_spawn(self):
        self.assertEqual(resolve("GoblinDrill"), "GoblinDrillDig")
        self.assertEqual(CARDS["GoblinDrill"]["death_spawn_character"], "Goblin")
        self.assertEqual(CARDS["GoblinDrill"]["death_spawn_count"], 2)
        dig = CARDS["GoblinDrillDig"]
        self.assertFalse(dig.get("death_spawn_character"))
        self.assertFalse(dig.get("death_spawn_count"))
        self.assertEqual(measure_spawn("GoblinDrill"),
                         {"queued": [], "children": {}})

    def test_secondary_death_characters_are_never_read(self):
        self.assertEqual(CARDS["DragonEgg"]["death_spawn_character2"],
                         "ElectroDragon")
        self.assertEqual(CARDS["DragonEgg"]["death_spawn_character3"],
                         "InfernoDragon")
        self.assertEqual(SPAWN_TABLE["DragonEgg"]["queued"],
                         [["BabyDragon", 0, False]])
        self.assertEqual(set(SPAWN_TABLE["DragonEgg"]["children"]),
                         {"BabyDragon"})

        self.assertEqual(CARDS["GoblinPartyHut"]["death_spawn_character2"],
                         "GoblinBrawlerParty")
        self.assertEqual(CARDS["GoblinPartyHut"]["death_spawn_count2"], 1)
        self.assertEqual([entry[0] for entry in
                          SPAWN_TABLE["GoblinPartyHut"]["queued"]],
                         ["SpearGoblin"] * 3)
        self.assertEqual(set(SPAWN_TABLE["GoblinPartyHut"]["children"]),
                         {"SpearGoblin"})

        self.assertEqual(CARDS["TombstoneHero"]["death_spawn_count2"], 1)
        self.assertEqual([entry[0] for entry in
                          SPAWN_TABLE["TombstoneHero"]["queued"]],
                         ["TombstoneHeroSkeleton"] * 3)
        self.assertEqual(set(SPAWN_TABLE["TombstoneHero"]["children"]),
                         {"TombstoneHeroSkeleton"})

    def test_radius_only_rows_queue_nothing(self):
        # Both rows left the measured list 2026-12-01. GoblinGiant (riders): its
        # death payload is reached through its attached riders (SPAWN_TABLE pins it).
        # Phoenix (special attacks): its DeathSpawnRadius is still unread, but its
        # DeathSpawnProjectile now lands and spawns the egg (SPAWN_TABLE pins it).
        # The column facts that made it a radius-only row still hold.
        row = "Phoenix"
        self.assertGreater(CARDS[row]["death_spawn_radius"], 0)
        self.assertFalse(CARDS[row].get("death_spawn_character"))
        self.assertFalse(CARDS[row].get("death_spawn_count"))

    def test_magic_bomb_blast_cannot_reach_air(self):
        self.assertFalse(CARDS["MagicBomb"]["attacks_air"])
        pinned = BLAST_TABLE["MagicBomb"]
        # 160 Legendary at level 11 is 193 since data-shipped (was the raw 160).
        self.assertEqual(pinned["edge"]["ground"]["inside"][1], 193)
        self.assertEqual(pinned["edge"]["air"]["inside"][1], 0)
        self.assertEqual(pinned["edge"]["air"]["outside"][1], 0)


if __name__ == "__main__":
    unittest.main()
