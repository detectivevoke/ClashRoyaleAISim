"""Evolved Wall Breakers (Wallbreakers_EV1): killed, they leave a runner.

Real game (benchmark): "Barrel Walkers" - the evolved Wall Breakers roll in on
a barrel of explosives; destroying the barrel does not stop them: the barrel
explodes (it "kills almost all swarms") and the Wall Breakers keep running
with their dynamite at lower stats, so the full damage needs the barrel stage
to connect. Two cycles. Sources: RoyaleAPI "Wall Breakers Evolution -
February 2024 (Season 56)", Sportskeeda "Wall Breakers Evolution release date,
ability", MobileMatters Wall Breakers Evolution guide, Clash Royale Wiki.
Confidence: high for the mechanic, the numbers are the shipped rows'.

Shipped rows (src/crsim/data/tables/csv_logic__characters__wallbreaker_ev1.toml,
16.635.8):
  [EXT.Wallbreaker_EV1] Base Wallbreaker (Kamikaze, TargetOnlyBuildings,
    129 HP), Projectile WallbreakerProjectile_EV1 (the base 118 at 100%),
    OnKilledAction WallBreaker_EV1_SpawnMini.
  [ACTION.WallBreaker_EV1_SpawnMini] ActionSpawn CharacterType
    Wallbreaker_mini at its point; NextAction: ActionSpawn ProjectileType
    WallbreakerBarrelExplosion_EV1 from its point.
  [PROJECTILE.WallbreakerBarrelExplosion_EV1] Damage 75, Radius 2000, air
    and ground, OnlyEnemies, CrownTowerDamagePercent -50, Speed 600.
  [CHARACTER.Wallbreaker_mini] 64 HP, Kamikaze, TargetOnlyBuildings,
    Projectile WallbreakerMiniProjectile (72, r 1500), Speed 120.
  spells_evolved Wallbreakers_EV1: DarkElixirCost 2, ManaCost 2, 2 bodies.

crforge BattleWallBreakerEvoTest: only a kill runs the action (a Wall
Breaker that dies by its own attack on a tower leaves nothing); the barrel
launches from the death point, aimed at it, at no target. Level 11: body
330 HP / 302 hit, barrel 192 (96 to crown towers), runner 163 HP / 184 hit.

Data gap: card_data_all's generated Wallbreaker_mini row lacks the row's
Kamikaze, TargetOnlyBuildings and AreaDamageRadius columns; spawn_runner
restores them on the body (fix belongs in the table generator).
"""

import sys

from ..battle import Projectile
from . import _evo_i_support as evo

CARD = "Wallbreakers"
EVOLVED_ROW = "Wallbreaker_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

RUNNER_ROW = "Wallbreaker_mini"
RUNNER_AREA_RADIUS = 1500
BARREL_ROW = "WallbreakerBarrelExplosion_EV1"
BARREL_DAMAGE = 75
BARREL_RADIUS = 2000
BARREL_CROWN_PERCENT = -50


def barrel_damage_at(level):
    return evo.scaled(BARREL_DAMAGE, level, evo.DAMAGE)


def on_deploy(battle, unit):
    evo.mark_evolved(unit, EVOLVED_ROW)


def spawn_runner(battle, side, x, y, level):
    """The Wallbreaker_mini, with the row's columns the generated table lost."""
    runner = evo.spawn_unit(battle, side, RUNNER_ROW, x, y, level, deploy_ms=0)
    runner.kamikaze = True
    runner.area_radius = RUNNER_AREA_RADIUS
    config = runner.config.copy(target_only_buildings=True,
                                area_damage_radius=RUNNER_AREA_RADIUS)
    runner.config = config
    runner.target.config = config
    runner.view.config = config
    return runner


def launch_barrel(battle, unit, x, y):
    """WallBreaker_EV1_SpawnMini.NextAction: the barrel, aimed at its own start."""
    barrel = Projectile(battle._new_id(), unit, BARREL_ROW, x, y, x, y, target=None,
                        level=unit.level, rarity=evo.RARITY)
    barrel.homing = False
    battle.projectiles.append(barrel)
    return barrel


def on_death(battle, unit, killed=True):
    """OnKilledAction: a kill only; a Kamikaze self-destruct runs nothing."""
    if not killed:
        return None
    x, y = unit.entity.x, unit.entity.y
    runner = spawn_runner(battle, unit.side, x, y, unit.level)
    barrel = launch_barrel(battle, unit, x, y)
    return runner, barrel


def register(registry):
    registry.register(CARD, sys.modules[__name__])
