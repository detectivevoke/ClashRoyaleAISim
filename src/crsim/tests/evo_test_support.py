"""Scene helpers for the evolution tests. No Battle subclass and no hook: every test runs
on the real ``Battle``, whose evolution runtime dispatches the modules' hooks
. This replaces the former test-local harnesses
(evo_hooks.py, _evo_h_harness.py, evo_i_harness.py).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402

# Tower-free middle of the arena: out of every crown tower's reach.
MID_X = 9000


def evo_battle(*args, **kwargs):
    """A real Battle with its evolution passes on (a test that makes an evolved body or a
    module effect by hand, instead of through an evolved play)."""
    battle = Battle(*args, **kwargs)
    battle.evolution.activate()
    return battle


def deploy_evolved(battle, module, side, x, y, level=11, deploy_ms=None):
    """The base card's body made the evolved one (its module's on_deploy runs), as an
    evolved play makes it."""
    before = len(battle.units)
    battle._spawn(side, module.CARD, x, y, level=level, deploy_ms=deploy_ms)
    return battle.evolution.adopt(battle.units[before], module.CARD)


def spawn(battle, side, card, x, y, **kwargs):
    before = set(id(u) for u in battle.units)
    battle._spawn(side, card, x, y, **kwargs)
    made = [u for u in battle.units if id(u) not in before]
    return made[-1] if made else None


def hold(unit):
    """Stuns a unit for the whole test so it neither moves nor attacks."""
    unit.stun_until_ms = 10 ** 9


def step_until(battle, predicate, ticks):
    for n in range(ticks):
        if predicate():
            return n
        battle.step()
    return ticks if predicate() else -1


def run(battle, ticks):
    for _ in range(ticks):
        battle.step()


def tower(battle, side, slot):
    return next(u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot)


def silence_towers(battle):
    """Princess and king towers that never fire (crforge's towersAttack=false)."""
    for unit in battle.units:
        if unit.kind in ("princess", "king"):
            unit.target.targeting_component_active = False
            unit.hold_fire = True
            # A held tower wakes on damage (Battle._tick_unit); -1 keeps the
            # "hit points fell" test false and the countdown unarmed.
            unit.activation_delay_ms = -1
            unit.last_hp_seen = -1


def still(unit):
    """A body that never walks (crforge setActive(MOVEMENT_SLOT, false))."""
    unit.entity.movement_active = False
    unit.target.movement_component_active = False
    unit.speed_config.speed = 0
    return unit


def blind(unit):
    """A body that never picks a target, so it never attacks."""
    unit.target.targeting_component_active = False
    return unit
