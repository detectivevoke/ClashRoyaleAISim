"""Evolved P.E.K.K.A (Pekka_EV1): each kill sends a soul to the P.E.K.K.A that heals it.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__pekka_ev1.toml):

- Cycles: 1 (``DarkElixirCost``, the development notes §1.2 row 34). Stats are the base Pekka's.
- ``OnKilledDoneAction = PekkaEV1_OnKill``: on each kill the victim's hit points and shield are
  written to the action context, read at level index 10 (card level 11) from the victim's ROW, not
  from what it had left (``PekkaEV1_WriteVictimHp``, ``HitpointsLevelIndex = 10``).
- ``PekkaEV1_SoulDrain``: a soul flies for ``ConstantFlightDuration = 700`` ms; on arrival
  ``PekkaEV1_Heal`` picks one buff by ``hp + shield``: below 990 HealMin (1320/s), below 1990
  HealMed (2500/s), else HealMax (4740/s).
- Each buff lasts ``SpawnTime = 50`` ms, ``HitFrequency = 50``, ``AllowedOverHealPerc = 150``: one
  heal of ``HealPerSecond * 50 / 1000`` at the P.E.K.K.A's level (Common table), and the heal may
  lift it to 150% of its maximum. At level 11 that is 168 / 320 / 606.

crforge (implementation detail only): battle/action/SoulDrain.java (end tick = start + 700/50),
battle/action/WriteInstigatorInfoToContext.java (row hit points at the level index, a crown tower
by the tower rule), unit/BuffComponent.overTime (heal = atLevel(HPS) * period / 1000),
test BattlePekkaEvoTest (Knight -> HealMed, Skeleton -> HealMin, damaged Giant -> HealMax, the buff
carried exactly 700/50 steps after the kill, overheal above max and at most 3/2 of it).

Real-game cross-check: Supercell, "Rune Giant balance change and P.E.K.K.A evolution fix"
(Jan 2025) confirms tiers by the defeated troop's hit points (small tier below 990 HP);
Supercell "May balance changes" gives a 160-577 heal range per kill. The shipped 16.635.8 rows
give 168-606 at level 11 here; the table is the build this engine runs, so it wins (open question
in the hooks doc).
"""

from ..battle import _rarity, _stat
from ._evo_h_util import TICK_MS, alive, mark_evolved, scaled_common

CARD = "Pekka"
EVOLVED_ROW = "Pekka_EV1"
CYCLES = 1
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies
UNIT_TICK_PHASE = "end"  # evolution-core: evo-h: per body after the step

SOUL_FLIGHT_MS = 700
VICTIM_LEVEL = 11  # HitpointsLevelIndex 10
BUFF_TIME_MS = 50
HIT_FREQUENCY_MS = 50
OVER_HEAL_PERCENT = 150
# (upper bound on victim hp + shield, buff row, HealPerSecond at the first level)
TIERS = (
    (990, "PekkaEV1_HealMin", 1320),
    (1990, "PekkaEV1_HealMed", 2500),
    (None, "PekkaEV1_HealMax", 4740),
)


def victim_context_hitpoints(victim):
    """(hit points, shield) of the victim's row at card level 11, as
    PekkaEV1_WriteVictimHp writes them: the row's values, not what the victim had left.
    A crown tower is read by the tower rule (princess mode 6, king mode 4)."""
    from ._evo_h_util import row_of
    row = row_of(victim)
    rarity = _rarity(victim.card)
    if victim.kind == "princess":
        mode = 6
    elif victim.kind == "king":
        mode = 4
    else:
        mode = 2
    hitpoints = _stat(row.get("hitpoints", 0) or 0, VICTIM_LEVEL, rarity, mode)
    shield = row.get("shield_hitpoints", 0) or 0
    if shield:
        curve = row.get("shield_hitpoints_per_level")
        shield = (curve[min(VICTIM_LEVEL - 1, len(curve) - 1)] if curve
                  else _stat(shield, VICTIM_LEVEL, rarity, 2))
    return hitpoints, shield


def heal_tier(total):
    """The (buff row, HealPerSecond) PekkaEV1_Heal picks for hp + shield."""
    for bound, buff, per_second in TIERS:
        if bound is None or total < bound:
            return buff, per_second
    raise AssertionError("unreachable")


def heal_amount(pekka, per_second):
    """The heal one takedown gives: the buff's one 50 ms hit of HealPerSecond, at the
    P.E.K.K.A's level.

    Real game (benchmark): 430 / 819 / 1551 at level 11 (Supercell, Feb 2026 balance, +5%).
    One Common level scaling of the shipped HealPerSecond gives 168 / 320 / 606, exactly
    real / 2.56 (the level-1 -> 11 factor): the heal is scaled a second time, the way the
    buff's own level applies on top of the row's (docs/REAL_EVOLUTIONS.md). Other levels
    follow the same rule (medium confidence: only level 11 is published).
    """
    per_hit = scaled_common(per_second, pekka.level) * HIT_FREQUENCY_MS // 1000
    return scaled_common(per_hit, pekka.level)


def _state(pekka):
    state = getattr(pekka, "pekka_evo", None)
    if state is None:
        state = pekka.pekka_evo = {"souls": [], "buff": None, "heals": []}
    return state


def on_deploy(battle, unit):
    mark_evolved(unit, EVOLVED_ROW)
    _state(unit)


def on_kill(battle, pekka, victim):
    """OnKilledDoneAction: a soul leaves the victim for the P.E.K.K.A."""
    if not alive(pekka) or victim is None:
        return
    hitpoints, shield = victim_context_hitpoints(victim)
    buff, per_second = heal_tier(hitpoints + shield)
    _state(pekka)["souls"].append({
        "arrive_ms": battle.time_ms + SOUL_FLIGHT_MS,
        "buff": buff,
        "amount": heal_amount(pekka, per_second),
        "victim": victim.card,
    })


def on_tick(battle, pekka):
    """Lands arrived souls (the buff is listed on arrival) and deals each buff's one heal a
    hit frequency later. A dead P.E.K.K.A drops its souls."""
    state = _state(pekka)
    if not alive(pekka):
        state["souls"].clear()
        state["buff"] = None
        return
    now = battle.time_ms
    for soul in [s for s in state["souls"] if s["arrive_ms"] <= now]:
        state["souls"].remove(soul)
        state["buff"] = (soul["buff"], now + BUFF_TIME_MS)
        state["heals"].append((now + HIT_FREQUENCY_MS, soul["amount"]))
    for due in [h for h in state["heals"] if h[0] <= now]:
        state["heals"].remove(due)
        pekka.take_heal(due[1], OVER_HEAL_PERCENT)
    if state["buff"] is not None and state["buff"][1] < now:
        state["buff"] = None


def carried_buff(pekka):
    buff = _state(pekka)["buff"]
    return buff[0] if buff else None


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_kill=on_kill, on_tick=on_tick)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_kill", "on_tick", "register",
           "heal_tier", "heal_amount", "victim_context_hitpoints", "carried_buff", "TICK_MS"]
