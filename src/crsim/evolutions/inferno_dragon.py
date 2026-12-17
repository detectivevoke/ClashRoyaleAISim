"""Evolved Inferno Dragon (InfernoDragon_EV1): a four-stage beam driven by an attack count
that is kept across targets and only decays after 7 s without an attack.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__inferno_dragon_ev1.toml):

- Cycles: 2. Other stats are the base InfernoDragon's
  (hit speed 400).
- ``AttackSequence = [0, 1, 2, 3]`` with ``AttackSequenceMode = Manual``: only the actions move
  the index, so a retarget does NOT restart the ramp (the base dragon's HITTIME ramp does).
  Entry damages 14 / 47 / 165 / 330 (35 / 120 / 422 / 844 at level 11, Common table).
- ``OnAttackAction``: ``AttackCount = min(50, AttackCount + 1)``, then reset the decay counter.
- ``OnStartingAttackAction``: reset the decay counter to ``DecayTime = 7000``.
- ``OnStartingAction = InfernoDragon_EV1_ConstantTicker`` every 50 ms, in order:
  1. UpdateDecayCounter, only while ``UNIT_CUSTOM_TAG_1`` is up: counter -= 50 (floor 0); at 0
     the count drops to 0 (``DoAttackDecay``: every branch writes 0) and the counter resets.
  2. UpdateAttackSequence: index 0 while count < 4, 1 while < 9, 2 while < 49, else 3; raises
     ``UNIT_CUSTOM_TAG_1`` for 50 ms when count >= 4.
  3. CheckCombatDisabled: while ``COMBAT_DISABLED`` (stun / freeze) the count is set to 0.
- So hits 1-4 deal entry 0, hits 5-9 entry 1, hits 10-49 entry 2, the 50th on entry 3
  (crforge BattleInfernoDragonEvoTest: "a count reached by a hit is read from the hit after the
  next tick's set").

Real-game cross-check: Supercell "Inferno Dragon Evolution" notes / fandom Inferno Dragon/Evolution:
"keeps its beam's damage level when it changes target; the damage resets if it stops attacking
for a while". Row numbers win.
"""

from ._evo_h_util import TICK_MS, alive, mark_evolved, scaled

CARD = "InfernoDragon"
EVOLVED_ROW = "InfernoDragon_EV1"
CYCLES = 2
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies
UNIT_TICK_PHASE = "end"  # evolution-core: evo-h: per body after the step

STAGE_DAMAGE = (14, 47, 165, 330)
STAGE_BOUNDS = (4, 9, 49)
COUNT_CAP = 50
DECAY_TIME_MS = 7000
TAG_COUNT = 4  # UNIT_CUSTOM_TAG_1 is raised while the count is at least this


def _state(unit):
    state = getattr(unit, "inferno_evo", None)
    if state is None:
        state = unit.inferno_evo = {"count": 0, "decay_ms": 0, "index": 0, "tag": False}
    return state


def stage_of(count):
    index = 0
    for bound in STAGE_BOUNDS:
        if count >= bound:
            index += 1
    return index


def stage_damage(unit, index=None):
    """The beam damage of the current (or a given) entry at the dragon's level."""
    if index is None:
        index = _state(unit)["index"]
    return scaled(STAGE_DAMAGE[index], unit)


def combat_disabled(battle, unit):
    return unit.stun_until_ms > battle.time_ms


def on_deploy(battle, unit):
    mark_evolved(unit, EVOLVED_ROW)
    _state(unit)


def on_starting_attack(battle, unit):
    _state(unit)["decay_ms"] = DECAY_TIME_MS


def on_attack(battle, unit, target=None):
    state = _state(unit)
    state["count"] = min(COUNT_CAP, state["count"] + 1)
    state["decay_ms"] = DECAY_TIME_MS


def on_tick(battle, unit):
    if not alive(unit):
        return
    state = _state(unit)
    if state["tag"]:
        state["decay_ms"] = max(0, state["decay_ms"] - TICK_MS)
        if state["decay_ms"] == 0:
            state["count"] = 0
            state["decay_ms"] = DECAY_TIME_MS
    state["index"] = stage_of(state["count"])
    state["tag"] = state["count"] >= TAG_COUNT
    if combat_disabled(battle, unit):
        state["count"] = 0


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_attack=on_attack, on_starting_attack=on_starting_attack,
                      on_tick=on_tick, attack_damage=stage_damage)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_attack", "on_starting_attack",
           "on_tick", "stage_of", "stage_damage", "register"]
