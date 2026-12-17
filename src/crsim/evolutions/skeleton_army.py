"""Evolved Skeleton Army (SkeletonArmy_EV1): General Gerry and his ghosts.

Real game (benchmark): the evolved army is 15 Skeletons plus a shielded
Skeleton General that spawns behind the swarm. While the General lives, a
Skeleton that dies comes back as a ghost that cannot be targeted; killing the
General removes the ghosts. General: 81 HP and an 81 shield at level 11.
Two cycles. Sources: Supercell "October update 2025" / "New season: Rock
Rule" ("General Gerry"), RoyaleAPI "Skeleton Army Evolution 2025 October"
(81 HP, 81 shield), PocketGamer / HighGround evolution guides. Confidence:
high (the shipped 32 base is exactly 81 at level 11).

Shipped rows (src/crsim/data/tables/csv_logic__characters__skeleton_army_ev1.toml,
16.635.8):
  spells_evolved SkeletonArmy_EV1: SummonCharacter SkeletonArmy_EV1_Soldier
    x15, SummonRadius 400, SummonCharactersList [SkeletonArmy_EV1_General] at
    offset (0, 1000) (negated for the bottom side: behind the army), IsAGroup,
    DarkElixirCost 2, ManaCost 3.
  [EXT.SkeletonArmy_EV1_Soldier] Base Skeleton, OnDeathAction
    SkeletonArmy_EV1_Check_General_Alive: ActionRunActionIfUnitGroupContains
    general -> SkeletonArmy_EV1_Spawn_Spectral (ActionSpawnToLocation,
    AddToSourceGroup), else only the death effect.
  [EXT.SkeletonArmy_EV1_General] Base General_Base (32 HP, ShieldHitpoints 32,
    Damage 32, Range 1600, Mass 2), OnDeathAction
    SkeletonArmy_EV1_Kill_All_Spectrals (ActionKill on the group's spectrals).
  [EXT.SkeletonArmy_EV1_Spectral] Base Soldier: Hitpoints 1, Speed 60,
    GameTagsToSet NO_DAMAGE, an Invisible buff for 999999 ms, IgnoreClone,
    IgnoreResurrect.

crforge BattleSkeletonArmyEvoTest: soldiers then the general in one group; a
soldier killed while the general is in the group leaves a spectral where it
stood; no spectral once the general is dead.

Modelling notes: the spectral is made with no deploy time (the action row
publishes none); Invisible + NO_DAMAGE are the engine's UNTARGETABLE, HIDDEN
and NO_DAMAGE tags (nothing targets it and area hits pass it by). The
formation is battle.play_card's single-group ring for 15 at radius 400; the
card publishes no SummonDeployDelay, so every body is made on the play tick.
"""

import sys

from ..fixedmath import div_or_zero, sine1024
from ..lane import lane as assign_lane
from . import _evo_i_support as evo

CARD = "SkeletonArmy"
EVOLVED_ROW = "SkeletonArmy_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

SOLDIER_CARD = "Skeleton"
GENERAL_CARD = "SkeletonArmy_EV1_General_Base"
SOLDIERS = 15
SUMMON_RADIUS = 400
GENERAL_OFFSET = (0, 1000)
GENERAL_SHIELD = 32
SPECTRAL_HITPOINTS = 1
SPECTRAL_SPEED = 60


class Army:
    """One play's group: its general, soldiers and the spectrals made so far."""

    def __init__(self):
        self.general = None
        self.soldiers = []
        self.spectrals = []

    def general_alive(self):
        return self.general is not None and not self.general.dead


def general_shield_at(level):
    return evo.scaled(GENERAL_SHIELD, level, evo.HITPOINTS)


def formation(battle, side, x, y, count=SOLDIERS, radius=SUMMON_RADIUS):
    """Each soldier's point: battle.play_card's single-group ring (crforge
    Formation.java:79-98,142-157), with count >= 7 spiralling out."""
    lane = assign_lane(battle.tile_map, x, y, -1, 0)
    reflect = lane == (1 if count in (2, 3) else 2)
    shift = {2: 90, 3: 180, 4: 45, 5: 180}.get(count, 0)
    points = []
    for index in range(count):
        child_radius = radius
        if count >= 3:
            sine = div_or_zero(90, count)
            denominator = div_or_zero(sine1024(sine) * 1000, 1024)
            child_radius = div_or_zero(child_radius * 577, denominator)
        if count >= 7:
            child_radius = div_or_zero(child_radius * ((3 * index) % 7), 6)
        angle = div_or_zero(360 * index, count) + shift
        dx = div_or_zero(sine1024(angle + 180) * child_radius, 1024)
        dy = div_or_zero(sine1024(angle + 90) * child_radius, 1024)
        if side == 0:
            dy = -dy
        if reflect:
            dx = -dx
        points.append((x + dx, y + dy))
    return points


def _mark(unit, army, role):
    # No module reference on the body (the former evolution_hooks attribute): a
    # Bridge.fork / checkpoint deep-copies the battle, and a module cannot be copied.
    # evolution-core dispatches this body's hooks (on_death) through its evolution.
    from ..evolution import registered
    unit.evolution = registered(CARD)
    unit._evo_i_army = army
    unit._evo_i_role = role
    unit.evolved = True
    return unit


def deploy(battle, side, x, y, level):
    """The evolved play: 15 soldiers in their ring, then the general behind."""
    army = Army()
    for px, py in formation(battle, side, x, y):
        soldier = evo.spawn_unit(battle, side, SOLDIER_CARD, px, py, level)
        soldier.row = "SkeletonArmy_EV1_Soldier"
        army.soldiers.append(_mark(soldier, army, "soldier"))
    dx, dy = GENERAL_OFFSET
    if side == 0:
        dx, dy = -dx, -dy
    general = evo.spawn_unit(battle, side, GENERAL_CARD, x + dx, y + dy, level)
    general.row = "SkeletonArmy_EV1_General"
    if general.hp is not None:
        shield = general_shield_at(level)
        general.hp.shield_maximum = shield
        general.hp.shield = shield
    army.general = _mark(general, army, "general")
    return army


def spawn_spectral(battle, army, side, x, y, level):
    """SkeletonArmy_EV1_Spawn_Spectral: an untargetable, undamageable ghost."""
    spectral = evo.spawn_unit(battle, side, SOLDIER_CARD, x, y, level, deploy_ms=0)
    spectral.row = "SkeletonArmy_EV1_Spectral"
    spectral.hp.maximum = SPECTRAL_HITPOINTS
    spectral.hp.hit_points = SPECTRAL_HITPOINTS
    spectral.hp.team_pools = [SPECTRAL_HITPOINTS, SPECTRAL_HITPOINTS]
    spectral.speed_config.speed = SPECTRAL_SPEED
    for tag in ("UNTARGETABLE", "HIDDEN", "NO_DAMAGE"):
        evo.add_flag(spectral.entity, tag)
    army.spectrals.append(_mark(spectral, army, "spectral"))
    return spectral


def kill_spectrals(battle, army):
    """SkeletonArmy_EV1_Kill_All_Spectrals (ActionKill on each)."""
    for spectral in list(army.spectrals):
        if spectral.dead:
            continue
        spectral.hp.hit_points = 0
        battle.on_death(spectral)


def on_death(battle, unit, killed=True):
    army = getattr(unit, "_evo_i_army", None)
    if army is None:
        return None
    if unit._evo_i_role == "general":
        kill_spectrals(battle, army)
        return None
    # Soldier and spectral share SkeletonArmy_EV1_Check_General_Alive.
    if army.general_alive():
        return spawn_spectral(battle, army, unit.side, unit.entity.x, unit.entity.y,
                              unit.level)
    return None


# evolution-core: the evolved play is this deploy, not the plain formation.
on_play = deploy


def register(registry):
    registry.register(CARD, sys.modules[__name__])

