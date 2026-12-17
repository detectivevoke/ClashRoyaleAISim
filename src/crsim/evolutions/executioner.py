"""Evo Executioner (AxeMan_EV1): a stronger axe close to the Executioner, with a push.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__axeman_ev1.toml, ~/.crforge/tables/16.635.8):

* Cycles: 1 (spells_evolved AxeMan_EV1 DarkElixirCost 1), cost 5.
* Stats: the base Executioner's (HP 500, hit speed 900, range 4500).
* The axe (``AxeMan_EV1_Projectile_Strong1``) is the base ping-pong axe: speed
  550, Radius/ProjectileRadius 1000, ProjectileRange 7000, air and ground,
  enemies only, PingpongVisualTime 1500. Its controller
  ``AxeMan_EV1_Projectile_Controller`` (ActionExecutionerEvoProjectile) sets each
  hit's damage:
  - **strong, 94 base**, when the target's distance from the axe's start, less the
    target's collision radius, is below StrongDamageRange 2500;
  - otherwise **70 base** (the base axe's damage);
  both scaled at the axe's level (Common table: 179 and 240 at level 11).
* A strong hit while the axe is in the first half of its sweep (ping-pong time
  below PingpongVisualTime / 2 = 750 ms, the way out) pushes the target 1000
  away from the axe's start (FirstStrongHitPushback).

crforge ExecutionerRun.java (traced against evo_axeman_vs_musketeer) gives the
edge-distance rule, the level scaling and the push gate.

The engine has no ping-pong axe yet: AxeMan's ``AxeManProjectile`` lands as one
radius-1000 hit at the target. This module carries a small axe model (``Axe``):
out along the throw to 7000, then back to the Executioner, each enemy hit once per
leg, speed in the engine's units per 50 ms tick.
"""

import sys

from ._evo_f_kit import (TICK_MS, add_effect, alive, card_damage, deal, distance, evo_state,
                         spawn_evolved, touches)

CARD = "AxeMan"
EVOLVED_ROW = "AxeMan_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects
REPLACES_LAUNCH = True

DAMAGE = 70
STRONG_DAMAGE = 94
STRONG_DAMAGE_RANGE = 2500
FIRST_STRONG_HIT_PUSHBACK = 1000
AXE_SPEED = 550
AXE_RADIUS = 1000
AXE_RANGE = 7000
PINGPONG_VISUAL_MS = 1500


def edge_distance(start_x, start_y, victim):
    return distance(start_x, start_y, victim.entity.x, victim.entity.y) - victim.entity.collision_radius


def is_strong(start_x, start_y, victim):
    return edge_distance(start_x, start_y, victim) < STRONG_DAMAGE_RANGE


def hit_damage(level, start_x, start_y, victim):
    """The controller's damage for one hit, at the axe's level."""
    base = STRONG_DAMAGE if is_strong(start_x, start_y, victim) else DAMAGE
    return card_damage(base, level)


def strike(battle, owner, level, start_x, start_y, victim, pingpong_ms):
    """One axe hit: the damage by distance, and the push of a strong hit on the way out."""
    strong = is_strong(start_x, start_y, victim)
    amount = hit_damage(level, start_x, start_y, victim)
    half = PINGPONG_VISUAL_MS // 2
    if strong and pingpong_ms < half and alive(victim):
        battle._push_unit(victim, start_x, start_y, FIRST_STRONG_HIT_PUSHBACK)
    deal(battle, owner, victim, amount)
    return amount, strong


class Axe:
    def __init__(self, owner, target_x, target_y):
        self.owner = owner
        self.side = owner.side
        self.level = owner.level
        self.start_x, self.start_y = owner.entity.x, owner.entity.y
        self.x, self.y = self.start_x, self.start_y
        d = distance(self.start_x, self.start_y, target_x, target_y) or 1
        self.out_x = self.start_x + (target_x - self.start_x) * AXE_RANGE // d
        self.out_y = self.start_y + (target_y - self.start_y) * AXE_RANGE // d
        self.returning = False
        self.elapsed_ms = 0
        self.hit_out = set()
        self.hit_back = set()
        self.log = []  # (time_ms, victim id, damage, strong, leg)
        self.done = False

    def _hits(self, battle):
        hit = self.hit_back if self.returning else self.hit_out
        for unit in battle.units:
            if not alive(unit) or unit.side == self.side or unit.id in hit:
                continue
            if touches(unit, self.x, self.y, AXE_RADIUS):
                hit.add(unit.id)
                amount, strong = strike(battle, self.owner, self.level, self.start_x,
                                        self.start_y, unit, self.elapsed_ms)
                self.log.append((battle.time_ms, unit.id, amount, strong,
                                 "back" if self.returning else "out"))

    def tick(self, battle):
        if self.done:
            return False
        if self.returning:
            if alive(self.owner):
                gx, gy = self.owner.entity.x, self.owner.entity.y
            else:
                gx, gy = self.start_x, self.start_y
        else:
            gx, gy = self.out_x, self.out_y
        d = distance(self.x, self.y, gx, gy)
        if d <= AXE_SPEED:
            self.x, self.y = gx, gy
        else:
            self.x += (gx - self.x) * AXE_SPEED // d
            self.y += (gy - self.y) * AXE_SPEED // d
        self._hits(battle)
        self.elapsed_ms += TICK_MS
        if d <= AXE_SPEED:
            if self.returning:
                self.done = True
                return False
            self.returning = True
        return True


class ExecutionerState:
    def __init__(self):
        self.axes = []


def _state(unit):
    return evo_state(unit, ExecutionerState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    _state(unit)


def on_attack(battle, unit, target):
    """The throw: one evolved axe toward the target's point."""
    if target is None:
        return None
    axe = add_effect(battle, Axe(unit, target.entity.x, target.entity.y))
    _state(unit).axes.append(axe)
    return axe


def on_tick(battle, unit):
    _state(unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
