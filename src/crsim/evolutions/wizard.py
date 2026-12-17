"""Evolved Wizard (Wizard_EV1): a fire shield that blasts when it breaks.

Real game (benchmark): the evolved Wizard deploys with a shield; when the
shield is destroyed it explodes, damaging and knocking back nearby enemies.
One cycle, so every second Wizard is evolved. Supercell cut the shield
192 -> 176 at level 11 (RoyaleAPI season balance notes); 176 is exactly the
shipped 69 on the Common curve at level 11, so the shipped row is current.
Sources: RoyaleAPI "Wizard Evolution - May 2024 (Season 59)"
(royaleapi.com/blog/wizard-evolution-2024-may), Destructoid / MobileMatters
evolution guides ("pushed back three tiles"); confidence high for the
mechanic and the shield, medium for the blast damage (sources disagree; the
shipped 110 base is used).

Shipped rows (src/crsim/data/tables/csv_logic__characters__wizard_ev1.toml,
16.635.8):
  [EXT.Wizard_EV1] Base Wizard, ShieldHitpoints 69, ShieldLostAction
    Wizard_EV1_ShieldLost, Projectile Wizard_EV1_Projectile (the base
    chr_wizardProjectile with new effects only: same 119 damage, r 1500).
  [AEO.Wizard_EV1_ShieldLostExplosion] Radius 3000, Pushback 3000,
    BaseDamage 110, LifeDuration 1, CommonAreaDamageFilter (enemy ground and
    air, towers included, no crown-tower share).
  spells_evolved Wizard_EV1: DarkElixirCost 1, ManaCost 5.

Level 11: shield 176, blast 281, HP 755 (base row).
crforge: BattleShieldLostTest (the action runs on the break, the excess past
the shield is lost, a kill with the shield up breaks only the shield).
"""

import sys

from . import _evo_i_support as evo

CARD = "Wizard"
EVOLVED_ROW = "Wizard_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "start"  # evolution-core: evo-i: per body at the start of the step, after run_due

SHIELD_HITPOINTS = 69
BLAST_DAMAGE = 110
BLAST_RADIUS = 3000
BLAST_PUSHBACK = 3000


def shield_at(level):
    return evo.scaled(SHIELD_HITPOINTS, level, evo.HITPOINTS)


def blast_damage_at(level):
    return evo.scaled(BLAST_DAMAGE, level, evo.DAMAGE)


def on_deploy(battle, unit):
    """Turns a Wizard body into the evolved row: the shield goes on full."""
    evo.mark_evolved(unit, EVOLVED_ROW)
    if unit.hp is not None:
        shield = shield_at(unit.level)
        unit.hp.shield_maximum = shield
        unit.hp.shield = shield
    evo.add_flag(unit.entity, "HAS_SHIELD")
    evo.watch_shield(unit)


def on_shield_lost(battle, unit):
    """Wizard_EV1_ShieldLostAoE: the blast where the Wizard stands."""
    evo.clear_flag(unit.entity, "HAS_SHIELD")
    damage = blast_damage_at(unit.level)
    x, y = unit.entity.x, unit.entity.y
    victims = evo.area_hit(battle, unit, x, y, BLAST_RADIUS, damage, damage)
    for victim in victims:
        if not victim.dead:
            battle._push_unit(victim, x, y, BLAST_PUSHBACK)
    return victims


def on_tick(battle, unit):
    if evo.shield_broke(unit):
        on_shield_lost(battle, unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
