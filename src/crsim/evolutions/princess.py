"""Evolved Princess (Princess_EV1): her volleys alternate between an icy volley and a plain one,
the icy volley first. The icy volley's arrow hits a 3000 radius, slows what it hits and leaves a
5.5 s slowing area.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__princess_ev1.toml):

- Cycles: 2. Base Princess stats.
- ``Princess_EV1_starting_actions``: attack count = 0. ``OnStartingAttackAction =
  Princess_EV1_select_attack_sequence``: entry 1 (special) when ``count % reload_frequency == 0``
  (``Princess_EV1_reload_frequency`` DefaultValue 2), else entry 0.
- Only the volley's first arrow (``CustomFirstProjectile``) has an ``OnStartingAction``: run on the
  shooter, raise the count by 1, then 50 ms later re-select the entry
  (``Princess_EV1_increase_attack_count_group``, SubActionsDelay [0, 50]).
- Entry 0 first arrow ``Princess_EV1_Projectile`` = PrincessProjectile (damage 66 -> 168 at
  level 11, radius 2000).
- Entry 1 first arrow ``Princess_EV1_FreezeProjectile`` = PrincessProjectile with ``Radius 3000``,
  ``TargetBuff IceWizardSlowDown`` for ``BuffTime 1000`` and ``SpawnAreaEffectObject
  Princess_EV1_projectile_aeo``: radius 3000, LifeDuration 5500, HitSpeed 300, buff
  IceWizardSlowDown 1000 ms capped to the area's time (``CapBuffTimeToAreaEffectTime``), its own
  damage child cleared (``SpawnAreaEffectObject = ""``).
- IceWizardSlowDown (ice_wizard.toml): SpeedMultiplier -30, HitSpeedMultiplier -30,
  SpawnSpeedMultiplier -30.

crforge PrincessEvolutionTest: first arrows of the volleys go special, plain, special, plain.

Real-game cross-check: fandom Princess/Evolution and guides: "icy arrow that slows enemies in
the area"; one guide says "first attack and every third after" while the row's reload frequency
is 2 (every other volley). The table wins; listed as an open question in the hooks doc.
"""

from ..combat import buff_multiplier
from ..combat import within_circle_shape
from ._evo_h_util import TICK_MS, alive, mark_evolved, scaled_common

CARD = "Princess"
EVOLVED_ROW = "Princess_EV1"
CYCLES = 2
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies
UNIT_TICK_PHASE = "end"  # evolution-core: evo-h: per body after the step

RELOAD_FREQUENCY = 2
PLAIN, SPECIAL = 0, 1
FIRST_ARROW = {PLAIN: "Princess_EV1_Projectile", SPECIAL: "Princess_EV1_FreezeProjectile"}
# evolution-core hands this projectile's impact to on_freeze_impact.
FREEZE_PROJECTILE = FIRST_ARROW[SPECIAL]
RESELECT_DELAY_MS = 50
PLAIN_RADIUS = 2000
FREEZE_RADIUS = 3000
ARROW_DAMAGE_BASE = 66
SLOW_BUFF = "IceWizardSlowDown"
SLOW_PERCENT = -30
SLOW_TIME_MS = 1000
AREA_RADIUS = 3000
AREA_LIFE_MS = 5500
AREA_HIT_SPEED_MS = 300


def _state(princess):
    state = getattr(princess, "princess_evo", None)
    if state is None:
        state = princess.princess_evo = {"count": 0, "entry": SPECIAL, "reselect": [],
                                         "areas": []}
    return state


def select_entry(count):
    return SPECIAL if count % RELOAD_FREQUENCY == 0 else PLAIN


def on_deploy(battle, princess):
    mark_evolved(princess, EVOLVED_ROW)
    state = _state(princess)
    state["count"] = 0
    state["entry"] = select_entry(0)


def on_starting_attack(battle, princess):
    """Picks the entry the volley about to start uses; answers its first arrow's row."""
    state = _state(princess)
    state["entry"] = select_entry(state["count"])
    return FIRST_ARROW[state["entry"]]


def current_first_arrow(princess):
    return FIRST_ARROW[_state(princess)["entry"]]


def on_attack(battle, princess, target=None):
    """The volley's first arrow started: the count rises at once (run on the shooter), and
    the entry is re-selected 50 ms later. It runs even if the Princess has died
    (``AbortIfInstigatorDies = false``)."""
    state = _state(princess)
    state["count"] += 1
    state["reselect"].append(battle.time_ms + RESELECT_DELAY_MS)


def arrow_damage(princess):
    return scaled_common(ARROW_DAMAGE_BASE, princess.level)


def arrow_radius(entry):
    return FREEZE_RADIUS if entry == SPECIAL else PLAIN_RADIUS


def _enemies_in(battle, side, x, y, radius):
    return [u for u in battle.units
            if not u.dead and not u.removed and u.side != side and u.hp is not None
            and within_circle_shape(u.entity, x, y, radius)]


def _slow(unit, until_ms):
    unit.apply_status(SLOW_BUFF, until_ms, buff_multiplier(SLOW_PERCENT),
                      buff_multiplier(SLOW_PERCENT))


def on_freeze_impact(battle, princess, x, y):
    """The icy arrow lands: its 3000 radius victims get the 1000 ms slow (the damage is the
    arrow's own area hit), and the 5.5 s slowing area is made at the point."""
    now = battle.time_ms
    for unit in _enemies_in(battle, princess.side, x, y, FREEZE_RADIUS):
        _slow(unit, now + SLOW_TIME_MS)
    _state(princess)["areas"].append({"x": x, "y": y, "start_ms": now,
                                      "end_ms": now + AREA_LIFE_MS, "next_ms": now})


def on_tick(battle, princess):
    state = _state(princess)
    now = battle.time_ms
    for due in [d for d in state["reselect"] if d <= now]:
        state["reselect"].remove(due)
        state["entry"] = select_entry(state["count"])
    for area in list(state["areas"]):
        while area["next_ms"] <= now and area["next_ms"] <= area["end_ms"]:
            until = min(area["next_ms"] + SLOW_TIME_MS, area["end_ms"])
            for unit in _enemies_in(battle, princess.side, area["x"], area["y"], AREA_RADIUS):
                _slow(unit, until)
            area["next_ms"] += AREA_HIT_SPEED_MS
        if area["next_ms"] > area["end_ms"]:
            state["areas"].remove(area)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_starting_attack=on_starting_attack, on_attack=on_attack,
                      on_tick=on_tick, on_freeze_impact=on_freeze_impact)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_starting_attack", "on_attack",
           "on_tick", "on_freeze_impact", "select_entry", "arrow_damage", "arrow_radius",
           "register", "alive", "TICK_MS"]
