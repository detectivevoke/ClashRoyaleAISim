"""Evo Electro Dragon (electro_dragon_ev1): a chain that keeps hopping until the next attack.

Real-game rule, from the shipped 16.635.8 rows (src/crsim/data/tables/
csv_logic__characters__electro_dragon_ev1.toml, ~/.crforge/tables/16.635.8):

* Cycles: 1 (spells_evolved ElectroDragon_EV1 DarkElixirCost 1), cost 5.
* Stats: the base Electro Dragon's (HP 410, hit speed 2100, range 3500, flying).
* The attack sequence's ``DoAttackAction`` is ``electro_dragon_ev1_attack``
  (ActionChainProjectileAttack) in place of the base launch:
  - Projectiles, one per hop, the last for every later hop:
    ``lightning_1`` (75 damage, ZapFreeze stun 500 ms, speed 2000),
    ``lightning_1_continued`` twice (the same), then ``lightning_2`` (25 damage,
    no stun, speed 400) for hop 4 onward.
  - ChainRange 4000 (centre to centre); ChainTargets per hop, the last for later
    hops: default (towers allowed), default, ``default_targets_no_towers`` from
    the third hop on; all include invisible units.
  - MaxChainLength -1 (no limit), RepeatTargets, DeprioritizeRepeatTargets,
    MaximumTargetsToRememberForRepeatChecks 2: a search first skips the two last
    targets; finding nobody it asks again skipping only the previous one.
  - The run ends when the dragon attacks again, when it dies, or when a search
    finds nobody.
* So the first three hops equal the base chain (3 targets, 75 + stun each); the
  evolved part is the endless 25-damage bounce after them.

crforge ChainProjectileAttack.java (javadoc) gives the step order: the first hop
is launched on the run's first step; each later search runs on the step the run
finds the previous hop's projectile gone, and a target found is hopped to at once.
Projectile speeds are in the engine's units per 50 ms tick (Projectile.speed).
"""

import sys

from ._evo_f_kit import (add_effect, alive, card_damage, deal, distance, evo_state, flagged,
                         is_tower, spawn_evolved)

CARD = "ElectroDragon"
EVOLVED_ROW = "electro_dragon_ev1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: evo-f: per body after the step, then _evo_f_kit.tick_effects
# The chain stands in for the base launch (the hook skips launch_projectile).
REPLACES_LAUNCH = True

# (row, base damage, stun ms, speed per tick)
HOP_PROJECTILES = (
    ("electro_dragon_ev1_lightning_1", 75, 500, 2000),
    ("electro_dragon_ev1_lightning_1_continued", 75, 500, 2000),
    ("electro_dragon_ev1_lightning_1_continued", 75, 500, 2000),
    ("electro_dragon_ev1_lightning_2", 25, 0, 400),
)
HOP_FILTERS_ALLOW_TOWERS = (True, True, False)
CHAIN_RANGE = 4000
MAX_REMEMBERED = 2


class Shot:
    def __init__(self, row, damage, stun_ms, speed, x, y, target):
        self.row = row
        self.damage = damage
        self.stun_ms = stun_ms
        self.speed = speed
        self.x = x
        self.y = y
        self.target = target
        self.done = False

    def advance(self, battle, owner):
        if not alive(self.target):
            self.done = True
            return
        tx, ty = self.target.entity.x, self.target.entity.y
        if distance(self.x, self.y, tx, ty) <= self.speed:
            self.x, self.y = tx, ty
            self.done = True
            _impact(battle, owner, self)
            return
        d = distance(self.x, self.y, tx, ty)
        self.x += (tx - self.x) * self.speed // d
        self.y += (ty - self.y) * self.speed // d


def _impact(battle, owner, shot):
    victim = shot.target
    deal(battle, owner, victim, shot.damage)
    if shot.stun_ms and alive(victim):
        victim.stun_until_ms = max(victim.stun_until_ms, battle.time_ms + shot.stun_ms)
    battle_log = getattr(battle, "evo_chain_log", None)
    if battle_log is not None:
        battle_log.append((battle.time_ms, victim.id, shot.damage, shot.row))


class ChainRun:
    def __init__(self, owner, cause):
        self.owner = owner
        self.side = owner.side
        self.level = owner.level
        self.cause = cause
        self.x, self.y = owner.entity.x, owner.entity.y
        self.hops = 0
        self.remembered = []
        self.previous = None
        self.shot = None
        self.timer = -1
        self.started = False
        self.ended = False
        self.targets = []  # every target hopped to, in order

    def end(self):
        self.ended = True
        return False

    def tick(self, battle):
        if self.ended:
            return False
        state = getattr(self.owner, "evo_state", None)
        if not alive(self.owner) or state is None or state.run is not self:
            return self.end()
        if not self.started:
            self.started = True
            if not alive(self.cause):
                return self.end()
            self._hop(self.cause)
        else:
            if self.shot is not None:
                if self.shot.done:
                    self.shot = None
                    self.timer = 0
                else:
                    self.x, self.y = self.shot.target.entity.x, self.shot.target.entity.y
            if self.timer >= 0 and self.shot is None:
                self.timer = -1
                found = self._search()
                if found is None:
                    return self.end()
                self._hop(found)
        if self.shot is not None and not self.shot.done:
            self.shot.advance(battle, self.owner)
        return True

    def _hop(self, target):
        row, base, stun_ms, speed = HOP_PROJECTILES[min(self.hops, len(HOP_PROJECTILES) - 1)]
        damage = card_damage(base, self.level)
        start_x, start_y = (self.owner.entity.x, self.owner.entity.y) if self.hops == 0 \
            else (self.x, self.y)
        self.shot = Shot(row, damage, stun_ms, speed, start_x, start_y, target)
        self.x, self.y = target.entity.x, target.entity.y
        self.remembered.append(target.id)
        if len(self.remembered) > MAX_REMEMBERED:
            self.remembered.pop(0)
        self.previous = target.id
        self.hops += 1
        self.targets.append(target.id)

    def _candidates(self, battle, excluded):
        allow_towers = HOP_FILTERS_ALLOW_TOWERS[min(self.hops, len(HOP_FILTERS_ALLOW_TOWERS) - 1)]
        best = None
        best_d2 = None
        for unit in battle.units:
            if not alive(unit) or unit.side == self.side or unit.id in excluded:
                continue
            if is_tower(unit) and not allow_towers:
                continue
            if flagged(unit, "UNTARGETABLE"):
                continue
            dx = unit.entity.x - self.x
            dy = unit.entity.y - self.y
            d2 = dx * dx + dy * dy
            if d2 > CHAIN_RANGE * CHAIN_RANGE:
                continue
            if best is None or d2 < best_d2:
                best, best_d2 = unit, d2
        return best

    def _search(self, battle=None):
        battle = battle or self.owner.battle
        found = self._candidates(battle, set(self.remembered))
        if found is None:
            found = self._candidates(battle, {self.previous})
        return found


class ElectroDragonState:
    def __init__(self):
        self.run = None
        self.runs = 0


def _state(unit):
    return evo_state(unit, ElectroDragonState)


def spawn(battle, side, x, y, level=None, **kwargs):
    unit = spawn_evolved(battle, side, CARD, EVOLVED_ROW, x, y, level=level, **kwargs)
    on_deploy(battle, unit)
    return unit


def on_deploy(battle, unit):
    _state(unit)


def on_attack(battle, unit, target):
    """The attack: a new chain run from the dragon at ``target``; the old run ends."""
    state = _state(unit)
    if state.run is not None:
        state.run.ended = True
    state.run = add_effect(battle, ChainRun(unit, target))
    state.runs += 1
    return state.run


def on_tick(battle, unit):
    _state(unit)


def register(registry):
    registry.register(CARD, sys.modules[__name__])
