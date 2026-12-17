"""Evo Electro Giant (ElectroGiant_EV1): a level-draining pulse every 6 seconds.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__electro_giant_ev1.toml, ~/.crforge/tables/16.635.8):

* Cycles: 1 (spells_evolved ElectroGiant_EV1 DarkElixirCost 1), cost 7.
* Stats: the base Electro Giant's (HP 1544, damage 72, reflect 75/38 crown, stun
  500 ms); the reflect is the base card's and is not handled here.
* ``ElectroGiant_EV1_Starting_Action`` (ActionGroup, SubActionsDelay 250) starts
  ``ElectroGiant_EV1_Pulse_Attack_Interval`` 250 ms after placement: an
  ActionInterval of 6000 ms whose counter starts at 2500 (StartCounterAt),
  PauseTag COMBAT_DISABLED, AffectedByHitSpeed. Each step takes half the
  hit-speed rate off the counter (50 normally, 65 under Rage's 130), nothing
  while stunned. So the first pulse comes 250 + 2500 ms after placement and then
  one every 6000 ms of un-stunned time.
* Each firing spawns ``ElectroGiant_EV1_Pulse_AEO``: FollowParent, LifeDuration
  550, HitSpeed 50, OneHitPerTarget, Radius 1 growing to MaxRadius 6000 over its
  life (crforge AreaEffectEntity.radiusNow: big - countdown * (big - small) /
  life), Filter CommonAreaDamageFilter (enemies, air and ground), stays after the
  Giant dies.
* A hit deals 0 damage (``ActionTakeDamage`` BaseDamage 0) and, unless the victim
  is a crown tower (``ExecuteIfTrue = "!is_crown_tower"``), lists
  ``ElectroGiant_EV1_Pulse_Debuff`` for 999999 ms. The debuff stacks; its start
  and each stack run ``ElectroGiant_EV1_Reduce_Level_Action``: the victim's level
  drops by 1 (``ElectroGiant_EV1_Delevel_Amount`` = -1) while it is at least 1
  step above its rarity's first level (``character_level >= 1``). Removing the
  debuff would give the levels back; at 999999 ms it lasts the whole match.
* A level change (crforge WorldEntity.changeLevel): damage is the new level's from
  the next hit; the maximum becomes the new level's; the hit points keep their
  share of the old maximum (hundred-thousandths, truncated), never below 1.

crforge ElectroGiantEvolutionTest pins the counter step (50, Rage 65), one level
per pulse on an enemy Musketeer with full hit points falling to the new maximum,
and a crown tower left alone.
"""

import sys

from ._evo_f_kit import (TICK_MS, _rarity, add_effect, alive, card_damage, card_hitpoints, enemies,
                         evo_state, is_tower, spawn_evolved, stunned, touches)
from ..battle import ALL_CARDS, CARDS
from ..evolution import evolved_row

CARD = "ElectroGiant"
EVOLVED_ROW = "ElectroGiant_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects

START_DELAY_MS = 250
START_COUNTER_MS = 2500
INTERVAL_MS = 6000
PULSE_LIFE_MS = 550
PULSE_MIN_RADIUS = 1
PULSE_MAX_RADIUS = 6000
DELEVEL_AMOUNT = -1
MIN_LEVEL = 1  # the rarity's first level; "character_level >= 1" counts steps above it


class Pulse:
    """The growing pulse: follows its Giant, stays after it dies (StayAfterParentDies)."""

    def __init__(self, side, x, y, now_ms, parent=None):
        self.side = side
        self.x = x
        self.y = y
        self.born_ms = now_ms
        self.countdown_ms = PULSE_LIFE_MS
        self.hit_ids = set()
        self.parent = parent

    def tick(self, battle):
        if self.countdown_ms <= 0:
            return False
        if self.parent is not None and alive(self.parent):
            self.x, self.y = self.parent.entity.x, self.parent.entity.y
        self.countdown_ms -= TICK_MS
        radius = self.radius()
        for victim in enemies(battle, self.side):
            if victim.id in self.hit_ids:
                continue
            if touches(victim, self.x, self.y, radius):
                self.hit_ids.add(victim.id)
                apply_debuff(battle, victim)
        return self.countdown_ms > 0

    def radius(self):
        big, small, life = PULSE_MAX_RADIUS, PULSE_MIN_RADIUS, PULSE_LIFE_MS
        t = big - self.countdown_ms * (big - small) // life
        return min(t, big) if t > small else small


class ElectroGiantState:
    def __init__(self):
        self.delay_ms = START_DELAY_MS
        self.counter_ms = None  # None until the interval has started
        self.pulses = []
        self.fired_ms = []


def _state(unit):
    return evo_state(unit, ElectroGiantState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    _state(unit)


def counter_step(battle, unit):
    """The interval step: half the hit-speed rate percent, 0 while stunned."""
    if stunned(battle, unit):
        return 0
    rate = int(round(unit.attack_multiplier() * 100))
    return rate // 2 if rate >= 1 else 0


def change_level(battle, unit, delta):
    """crforge WorldEntity.changeLevel for a troop or building (never a crown tower)."""
    if delta == 0 or is_tower(unit):
        return
    new_level = unit.level + delta
    # An evolved body's row (GoblinDrill_EV1) is not in the generated tables: without
    # evolved_row its maximum became 0.
    data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or evolved_row(unit.row) or {}
    rarity = _rarity(unit.row)
    unit.level = new_level
    unit.damage = card_damage(data.get("damage", 0), new_level, rarity)
    hp = unit.hp
    if hp is None:
        return
    old_maximum = hp.maximum
    maximum = card_hitpoints(data.get("hitpoints", 0), new_level, rarity)
    hp.maximum = maximum
    hp.team_pools = [maximum, maximum]
    share = hp.hit_points * 100000 // old_maximum if old_maximum else 0
    rescaled = maximum * share // 100000
    hp.hit_points = max(hp.hit_points if delta >= 1 else 1, rescaled)
    if hp.shield_maximum >= 1:
        shield_base = data.get("shield_hitpoints", 0) or 0
        old_shield_maximum = hp.shield_maximum
        shield_maximum = card_hitpoints(shield_base, new_level, rarity)
        hp.shield_maximum = shield_maximum
        if hp.shield >= 1:
            shield_share = hp.shield * 100000 // old_shield_maximum
            hp.shield = max(hp.shield if delta >= 1 else 1,
                            shield_maximum * shield_share // 100000)


def apply_debuff(battle, victim):
    """One listing or stacking of the pulse debuff: one level down while allowed."""
    if is_tower(victim):
        return
    if victim.level - 1 >= MIN_LEVEL:
        change_level(battle, victim, DELEVEL_AMOUNT)
        victim.evo_delevel = getattr(victim, "evo_delevel", 0) - DELEVEL_AMOUNT


def remove_debuff(battle, victim):
    """OnRemoveAction: the levels taken come back (never reached at 999999 ms)."""
    taken = getattr(victim, "evo_delevel", 0)
    if taken:
        change_level(battle, victim, taken)
        victim.evo_delevel = 0


def _fire(battle, unit, state):
    pulse = Pulse(unit.side, unit.entity.x, unit.entity.y, battle.time_ms, parent=unit)
    state.pulses.append(add_effect(battle, pulse))
    state.fired_ms.append(battle.time_ms)
    return pulse


def on_tick(battle, unit):
    state = _state(unit)
    if alive(unit):
        if state.counter_ms is None:
            state.delay_ms -= TICK_MS
            if state.delay_ms <= 0:
                state.counter_ms = START_COUNTER_MS
        else:
            step = counter_step(battle, unit)
            if step >= 1:
                state.counter_ms -= step
                if state.counter_ms <= 0:
                    state.counter_ms += INTERVAL_MS
                    _fire(battle, unit, state)
    # Pulses are battle effects (_evo_f_kit.tick_effects).
    state.pulses = [p for p in state.pulses if p.countdown_ms > 0]


def register(registry):
    registry.register(CARD, sys.modules[__name__])
