"""Evolved Minion Horde (MinionHorde_EV1): each minion's first loss of hit points makes it a
ghost for 3 s: no damage taken, invisible to troops and buildings, 33% slower and 33% slower
hitting. Once per minion.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__minion_horde_ev1.toml):

- Cycles: 1. Six minions, base Minion stats (the projectile
  ``MinionHorde_EV1_spit`` is ``MinionSpit`` unchanged).
- ``OnDamageTakenAction = MinionHorde_EV1_OnDamage_Group`` (instigator = self), gated by
  ``MinionHorde_EV1_has_taken_damage == 0``: applies ``MinionHorde_EV1_GhostBuff`` for
  ``SpawnTime = 3000`` ms and sets the variable to 1.
- ``MinionHorde_EV1_GhostBuff``: ``Invisible = true``, ``GameTagsToSet = NO_DAMAGE,
  UNIT_CUSTOM_TAG_1``, ``SpeedMultiplier = -33``, ``HitSpeedMultiplier = -33``, ``NotCloned``.

crforge MinionHordeEvolutionTest (16.402.18): the buff follows the first loss within a tick, is
listed once and taken off once, lasts (3000 + 49) / 50 ticks, nothing lands on the ghost and a
later hit lands again.

Real-game cross-check: Supercell / fandom Minion Horde Evolution "Horde Immunity": "after taking
its first hit each Minion becomes briefly invisible and invincible, but slower". One guide says
50% slower attack; the row's -33 wins.
"""

from ..combat import buff_multiplier
from ..targeting import TYPE_CHARACTER
from ._evo_h_util import alive, mark_evolved

CARD = "MinionHorde"
EVOLVED_ROW = "MinionHorde_EV1"
CYCLES = 1
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies
UNIT_TICK_PHASE = "end"  # evolution-core: evo-h: per body after the step

GHOST_BUFF = "MinionHorde_EV1_GhostBuff"
GHOST_TIME_MS = 3000
SPEED_PERCENT = -33
HIT_SPEED_PERCENT = -33


def _state(minion):
    state = getattr(minion, "minion_horde_evo", None)
    if state is None:
        state = minion.minion_horde_evo = {"has_taken_damage": 0, "ghost_until_ms": 0}
    return state


def is_ghost(battle, minion):
    return _state(minion)["ghost_until_ms"] > battle.time_ms


def damage_forbidden(battle, minion):
    """NO_DAMAGE while the ghost buff lasts."""
    return is_ghost(battle, minion)


def _acceptance(battle, minion, previous):
    def accepts(asker, area_query):
        if is_ghost(battle, minion):
            # Invisible: a character asker (troop, building, tower) is refused; a projectile, an
            # area or no asker is let through (damage is refused separately by NO_DAMAGE).
            if not area_query and asker is not None and asker.type == TYPE_CHARACTER:
                return False
        return True if previous is None else previous(asker, area_query)
    return accepts


def on_deploy(battle, minion):
    mark_evolved(minion, EVOLVED_ROW)
    _state(minion)
    minion.view.acceptance = _acceptance(battle, minion, minion.view.acceptance)


def on_damage_taken(battle, minion, amount):
    """After a hit has taken hit points off the minion."""
    state = _state(minion)
    if amount < 1 or state["has_taken_damage"] != 0 or not alive(minion):
        return
    state["has_taken_damage"] = 1
    until = battle.time_ms + GHOST_TIME_MS
    state["ghost_until_ms"] = until
    minion.apply_status(GHOST_BUFF, until, buff_multiplier(SPEED_PERCENT),
                        buff_multiplier(HIT_SPEED_PERCENT))


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_damage_taken=on_damage_taken, damage_forbidden=damage_forbidden)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_damage_taken", "damage_forbidden",
           "is_ghost", "register"]
