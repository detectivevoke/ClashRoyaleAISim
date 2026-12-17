"""Evo Dart Goblin (BlowdartGoblin_EV1): darts that stack a spreading poison.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__blowdart_goblin_evo.toml, ~/.crforge/tables/16.635.8):

* Cycles: 2 (spells_evolved BlowdartGoblin_EV1 DarkElixirCost 2), cost 3.
* Stats: the base Dart Goblin's (HP 102, dart 56, hit speed 800, range 6500).
* ``blowdart_goblin_evo_select_projectile`` (ActionBlowdartGoblinEvoDartSelect)
  picks each dart: the first dart at a target with no poison controller of this
  goblin is the special dart and lists the controller; later darts are special
  when they reach the next stack's count. Special darts differ only in visuals.
* ``blowdart_evo_darts_controller`` (ActionBlowdartGoblinEvoController) on the
  target: StackAmountChecks [1, 4, 7], MaxStacks 3, so darts 1, 4 and 7 raise the
  poison to stacks 1, 2 and 3. Once a dart has hit, it drops a poison cloud on the
  target at once and every SpawnInterval 1000 ms after, for Duration 999999 ms
  (the target's whole life) or CrownTowerDuration 3000 ms on a crown tower, the
  time put back by every dart.
* The clouds (``BlowDartPoisonAeO_base/mid/fullDamage``, one per stack): Radius
  1500, LifeDuration 1000, a hit every 250 ms from 250 ms, CommonAreaDamageFilter
  (enemies, air and ground, buildings and towers).
* Each cloud hit starts or refreshes ``blowdart_aeo_evo_poison``
  (ActionBlowdartGoblinEvoDamage) on the victim: DamageList [25, 50, 120] by stack
  (card-damage scaled at the goblin's level: 64 / 128 / 307 at level 11), dealt
  once every HitSpeed 1000 ms of the run's clock while the run lasts (Duration
  1000 ms, put back by each cloud hit), the higher stack's amount winning; on a
  crown tower CrownDamageDamageMultiplier 25% (16 / 32 / 76).

crforge BlowdartDartSelectRun, BlowdartControllerRun and BlowdartDamageRun (held by
evo_blowdartgoblin_vs_musketeer) give the counting, the drop timer and the damage
clock.
"""

import sys

from ._evo_f_kit import (TICK_MS, add_effect, alive, card_damage, deal, evo_state, is_tower,
                         spawn_evolved, touches)

CARD = "BlowdartGoblin"
EVOLVED_ROW = "BlowdartGoblin_EV1"
CYCLES = 2
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects

SPECIAL_PROJECTILE = "BlowdartGoblinEvoProjectile_Special"
PROJECTILE = "BlowdartGoblinEvoProjectile"
STACK_AMOUNT_CHECKS = (1, 4, 7)
MAX_STACKS = 3
SPAWN_INTERVAL_MS = 1000
DURATION_MS = 999999
CROWN_TOWER_DURATION_MS = 3000
CLOUD_RADIUS = 1500
CLOUD_LIFE_MS = 1000
CLOUD_HIT_SPEED_MS = 250
CLOUD_HIT_OFFSET_MS = 250
DAMAGE_LIST = (25, 50, 120)
DAMAGE_HIT_SPEED_MS = 1000
DAMAGE_DURATION_MS = 1000
CROWN_DAMAGE_PERCENT = 25


def _registry(battle, name):
    table = getattr(battle, name, None)
    if table is None:
        table = {}
        setattr(battle, name, table)
    return table


class Controller:
    """BlowdartControllerRun: the poison controller of one goblin on one target."""

    def __init__(self, battle, target, thrower, by_dart):
        self.target = target
        self.thrower = thrower
        self.thrower_id = thrower.id
        self.side = thrower.side
        self.level = thrower.level
        self.darts = 1
        self.stack = 0
        self.maxed = False
        self.timer = 0
        self.left_ms = self.duration()
        self.active = False
        self.counts_hits = False
        self.ended = False
        self.clouds = []
        self._stack_step()
        if by_dart:
            self.active = True
            self.counts_hits = True
            self.drop(battle)

    def duration(self):
        return CROWN_TOWER_DURATION_MS if is_tower(self.target) else DURATION_MS

    def level_index(self):
        return min((1 if self.maxed else 0) + self.stack - 1, len(DAMAGE_LIST) - 1)

    def next_dart_special(self):
        return not self.maxed and self.darts + 1 >= STACK_AMOUNT_CHECKS[self.stack]

    def count_dart(self):
        self.darts += 1
        self._stack_step()

    def _stack_step(self):
        if self.maxed or self.darts < STACK_AMOUNT_CHECKS[self.stack]:
            return
        self.stack += 1
        if alive(self.thrower):
            self.level = self.thrower.level
        if self.stack >= MAX_STACKS:
            self.stack -= 1
            self.maxed = True

    def retrigger_by_dart(self, battle):
        if self.counts_hits:
            self.darts += 1
        if not self.active:
            self.active = True
            self.drop(battle)
        if self.left_ms <= 0:
            self.drop(battle)
        self.left_ms = self.duration()
        self._stack_step()

    def drop(self, battle):
        index = self.level_index()
        cloud = add_effect(battle, Cloud(self.side, self.target.entity.x, self.target.entity.y,
                                         self.level, index, self.thrower_id))
        self.clouds.append(cloud)
        return cloud

    def tick(self, battle):
        if self.ended:
            return False
        if not alive(self.target):
            return self._end(battle)
        self.clouds = [c for c in self.clouds if not c.ended]
        if not self.active:
            return True
        self.left_ms -= TICK_MS
        if self.left_ms <= 0:
            self.timer = 0
            if not self.clouds:
                return self._end(battle)
            return True
        self.timer += TICK_MS
        if self.timer - SPAWN_INTERVAL_MS >= 0:
            self.timer -= SPAWN_INTERVAL_MS
            self.drop(battle)
        return True

    def _end(self, battle):
        self.ended = True
        _registry(battle, "evo_dart_controllers").pop((self.target.id, self.thrower_id), None)
        return False


class Cloud:
    """One poison area (BlowDartPoisonAeO_*)."""

    def __init__(self, side, x, y, level, level_index, thrower_id):
        self.side = side
        self.x = x
        self.y = y
        self.level = level
        self.level_index = level_index
        self.thrower_id = thrower_id
        self.age_ms = 0
        self.ended = False

    def tick(self, battle):
        if self.ended:
            return False
        self.age_ms += TICK_MS
        if self.age_ms > CLOUD_LIFE_MS:
            self.ended = True
            return False
        if self.age_ms >= CLOUD_HIT_OFFSET_MS and (self.age_ms - CLOUD_HIT_OFFSET_MS) % CLOUD_HIT_SPEED_MS == 0:
            for victim in list(battle.units):
                if alive(victim) and victim.side != self.side and touches(victim, self.x, self.y,
                                                                         CLOUD_RADIUS):
                    poison(battle, victim, self)
        return True


def poison_amount(level, level_index, victim):
    amount = card_damage(DAMAGE_LIST[level_index], level)
    if is_tower(victim):
        amount = amount * CROWN_DAMAGE_PERCENT // 100
    return amount


class DamageRun:
    """BlowdartDamageRun: the poison on one victim from one goblin's clouds."""

    def __init__(self, victim, thrower_id, attacker_side):
        self.victim = victim
        self.thrower_id = thrower_id
        self.side = attacker_side
        self.amount = 0
        self.clock_ms = 0
        self.left_ms = DAMAGE_DURATION_MS
        self.ended = False
        self.dealt = []  # (time_ms, amount)

    def raise_to(self, amount):
        if amount > self.amount:
            self.amount = amount

    def tick(self, battle):
        if self.ended or not alive(self.victim):
            return self._end(battle)
        self.clock_ms += TICK_MS
        self.left_ms -= TICK_MS
        if self.clock_ms % DAMAGE_HIT_SPEED_MS == 0:
            deal(battle, None, self.victim, self.amount)
            self.dealt.append((battle.time_ms, self.amount))
        if self.left_ms <= 0:
            return self._end(battle)
        return True

    def _end(self, battle):
        self.ended = True
        _registry(battle, "evo_dart_poison").pop((self.victim.id, self.thrower_id), None)
        return False


def poison(battle, victim, cloud):
    runs = _registry(battle, "evo_dart_poison")
    key = (victim.id, cloud.thrower_id)
    amount = poison_amount(cloud.level, cloud.level_index, victim)
    run = runs.get(key)
    if run is None or run.ended:
        run = add_effect(battle, DamageRun(victim, cloud.thrower_id, cloud.side))
        runs[key] = run
    else:
        run.left_ms = DAMAGE_DURATION_MS
    run.raise_to(amount)
    return run


def controller_on(battle, target, thrower):
    return _registry(battle, "evo_dart_controllers").get((target.id, thrower.id))


def select_projectile(battle, goblin, target):
    """The dart choice at launch: the projectile row this dart uses."""
    controllers = _registry(battle, "evo_dart_controllers")
    key = (target.id, goblin.id)
    controller = controllers.get(key)
    if controller is None or controller.ended:
        controllers[key] = add_effect(battle, Controller(battle, target, goblin, by_dart=False))
        return SPECIAL_PROJECTILE
    special = controller.next_dart_special()
    controller.count_dart()
    return SPECIAL_PROJECTILE if special else PROJECTILE


def on_dart_hit(battle, goblin, target):
    """A dart's hit on its target: starts or re-triggers the controller there."""
    if not alive(target):
        return None
    controllers = _registry(battle, "evo_dart_controllers")
    key = (target.id, goblin.id)
    controller = controllers.get(key)
    if controller is None or controller.ended:
        controller = add_effect(battle, Controller(battle, target, goblin, by_dart=True))
        controllers[key] = controller
    else:
        controller.retrigger_by_dart(battle)
    return controller


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    evo_state(unit, dict)


def on_tick(battle, unit):
    pass


def register(registry):
    registry.register(CARD, sys.modules[__name__])
