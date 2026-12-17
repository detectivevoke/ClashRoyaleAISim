"""Evo Elite Barbarians (AngryBarbarians_EV1): a thrown spear that lays a rage trail.

Real-game rule (16.635.8 shipped rows, src/crsim/data/tables/
csv_logic__characters__angry_barbarian_evo.toml; cycle count from
~/.crforge/tables/16.635.8/spells_evolved.json):

* Cycles: DarkElixirCost 1 (every second play is evolved), ManaCost 6.
* Two bodies, AngryBarbarian_EV1 (LoadTime 850) and AngryBarbarian_EV1_2
  (LoadTime 900), at x offsets -700/+700 (mirrored for the top side). Both are
  the base Elite Barbarian otherwise: 1341 HP and a 384 melee hit at level 11,
  1400 ms hit speed, range 1200.
* The spear is loaded as the body starts (AngryBarbarian_EV1_as_ranged in the
  starting group). Every 50 ms the body checks its current target with
  target_in_range (centre distance <= r + both collision radii):
  - loaded, not within 3000, within 5000 -> ranged attack (sequence index 1:
    CustomRange 4500, projectile AngryBarbarian_EV1_RangedProjectile);
  - while ranged, within 3000 or not loaded -> back to melee (index 0).
* The spear (EXT of ArcherArrow): 86 base -> 220 at level 11, speed 600,
  homing. As it starts it runs AngryBarbarian_EV1_as_melee on the thrower:
  unloaded, melee, and a 5000 ms reload interval that follows hit speed
  (Rage shortens it), after which the spear is loaded again.
* The spear lays AngryBarbarian_EV1_RageAEO 200 ms after it is thrown and then
  every 160 ms in flight, and one more where it lands (OnTargetReachedAction):
  radius 1000, life 2000 ms, a 1000 ms Rage (130%) every 300 ms on friendly
  troops, capped to the area's life.

Not modelled: ActionResetTarget after the throw (the thrower keeps its target),
the ready-indicator effects, and the spear's arc (Gravity 70 is visual).

Engine hooks this module needs are in the development notes.
"""

import functools
import os
import tomllib

from ..battle import Unit
from ..card_data_all import CARDS as ALL_CARDS
from ..card_data_all import PROJECTILES as ALL_PROJECTILES
from . import lumberjack
from ..shared_tables import install_row, remove_installed

CARD = "AngryBarbarians"
BASE_ROW = "AngryBarbarian"
EVOLVED_SPELL = "AngryBarbarians_EV1"
EVOLVED_ROW = "AngryBarbarian_EV1"
EVOLVED_ROWS = ("AngryBarbarian_EV1", "AngryBarbarian_EV1_2")
SPEAR = "AngryBarbarian_EV1_RangedProjectile"
# The rows this module adds to the shared tables at run time: its battle's overlay
# (evolution.activate_rows, the development notes R4-9).
RUNTIME_ROWS = {"cards": EVOLVED_ROWS, "projectiles": (SPEAR,)}
RAGE_AREA_CARD = "AngryBarbarian_EV1_RageAEO"
# spells_evolved.json (16.635.8) AngryBarbarians_EV1: DarkElixirCost 1, ManaCost 6.
CYCLES = 1
TICK_PHASE = "after_zones"  # evolution-core: its pass runs after the zones
MANA_COST = 6

_TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "tables")


@functools.lru_cache(maxsize=None)
def _table():
    path = os.path.join(_TABLES, "csv_logic__characters__angry_barbarian_evo.toml")
    with open(path, "rb") as handle:
        return tomllib.load(handle)


def shipped():
    """The numbers this evolution reads from the shipped 16.635.8 rows."""
    t = _table()
    ext, action = t["EXT"], t["ACTION"]
    summon = t["SPELL_EVOLVED"][EVOLVED_SPELL]
    ranged = ext[EVOLVED_ROW]["AttackSequenceList"][1]
    spear = ext[SPEAR]
    trail = action["AngryBarbarian_EV1_RageTrail"]
    start = action["AngryBarbarian_EV1_RangedProjectile_starting_actions"]
    area = ext[RAGE_AREA_CARD]
    return {
        "bodies": tuple(summon["SummonCharactersList"]),
        "offsets_x": tuple(summon["SummonCharactersOffsetsX"]),
        "offsets_mirrored": bool(summon["CharactersOffsetsXMirrored"]),
        "load_times": (ext[EVOLVED_ROWS[0]]["LoadTime"], ext[EVOLVED_ROWS[1]]["LoadTime"]),
        "melee_damage_base": ext[EVOLVED_ROW]["AttackSequenceList"][0]["Damage"],
        "min_range": t["VARIABLE"]["AngryBarbarian_EV1_min_range"]["DefaultValue"],
        "max_check_range": 5000,  # target_in_range(5000) in the two range conditions
        "custom_range": ranged["CustomRange"],
        "spear_damage_base": spear["Damage"],
        "spear_speed": spear["Speed"],
        "spear_gravity": spear["Gravity"],
        "reload_ms": action["AngryBarbarian_EV1_timer_action"]["Interval"],
        "reload_start_ms": action["AngryBarbarian_EV1_timer_action"]["StartCounterAt"],
        "reload_follows_hit_speed": bool(
            action["AngryBarbarian_EV1_timer_action"]["AffectedByHitSpeed"]),
        "trail_first_ms": start["SubActionsDelay"][0],
        "trail_interval_ms": trail["Interval"],
        "rage_radius": area["Radius"],
        "rage_life_ms": area["LifeDuration"],
    }


def ensure_rows():
    """Adds the two evolved bodies and the spear to the engine's row tables.

    Derived from the base rows as the shipped EXT rows derive them (the
    generator does not emit *_EV1 rows yet). The bodies leave out the spear as
    their row projectile: they start in melee, and this module switches the
    projectile on for the ranged attack. Idempotent.
    """
    numbers = shipped()
    base = ALL_CARDS[BASE_ROW]
    for row, load in zip(EVOLVED_ROWS, numbers["load_times"]):
        if row not in ALL_CARDS:
            data = dict(base)
            data["load_time"] = load
            install_row(ALL_CARDS, row, data)
    if SPEAR not in ALL_PROJECTILES:
        data = dict(ALL_PROJECTILES["ArcherArrow"])
        data.pop("damage_per_level", None)
        data["damage"] = numbers["spear_damage_base"]
        data["speed"] = numbers["spear_speed"]
        data["gravity"] = numbers["spear_gravity"]
        data["homing"] = True
        install_row(ALL_PROJECTILES, SPEAR, data)


def remove_rows():
    """Takes out the rows ensure_rows added, so whole-table pins see the
    generated tables only (tests call it on teardown)."""
    remove_installed(ALL_CARDS, set(EVOLVED_ROWS))
    remove_installed(ALL_PROJECTILES, {SPEAR})


class _Spear:
    __slots__ = ("loaded", "ranged", "counter", "melee_cfg", "ranged_cfg")

    def __init__(self, unit):
        numbers = shipped()
        self.loaded = True
        self.ranged = False
        self.counter = 0
        self.melee_cfg = unit.target.config
        self.ranged_cfg = self.melee_cfg.copy(range=numbers["custom_range"],
                                              has_projectile=True)


def _state(battle):
    state = getattr(battle, "_evo_elite_barbarians", None)
    if state is None:
        state = {"bodies": {}, "spears": []}
        battle._evo_elite_barbarians = state
    return state


def spear_state(battle, unit):
    """The body's spear bookkeeping (made on first use)."""
    bodies = _state(battle)["bodies"]
    found = bodies.get(unit.id)
    if found is None:
        found = bodies[unit.id] = _Spear(unit)
    return found


def _set_mode(unit, spear, ranged):
    """ActionSetAttackSequenceIndex: 1 is the spear, 0 the melee hit."""
    if spear.ranged == ranged:
        return
    config = spear.ranged_cfg if ranged else spear.melee_cfg
    unit.config = config
    unit.target.config = config
    unit.view.config = config
    unit.projectile = SPEAR if ranged else None
    spear.ranged = ranged
    if not ranged:
        # ResetRealHitStarted on AngryBarbarian_EV1_set_melee_attack.
        unit.target.hit_started = False


def target_in_range(unit, reach):
    """The table's target_in_range: centre distance <= reach + both radii."""
    reference = unit.target.reference
    if reference is None:
        return False
    target = reference.entity
    dx = target.x - unit.entity.x
    dy = target.y - unit.entity.y
    limit = target.collision_radius + reach + unit.entity.collision_radius
    return dx * dx + dy * dy <= limit * limit


def spawn_bodies(battle, side, x, y, level=None, deploy_ms=None, wait_ms=0):
    """The evolved play's two bodies at their listed offsets (a test helper;
    evolution-core owns the real evolved play)."""
    ensure_rows()
    numbers = shipped()
    made = []
    for row, offset in zip(numbers["bodies"], numbers["offsets_x"]):
        if side == 1 and numbers["offsets_mirrored"]:
            offset = -offset
        unit = Unit(battle, battle._new_id(), side, "troop", x + offset, y, BASE_ROW,
                    level=level if level is not None else 11, row_override=row,
                    deploy_ms=deploy_ms, wait_ms=wait_ms)
        unit.hero_form = False
        unit.ability_charges = 0
        battle._register(unit)
        # evolution-core adopts the body (its hooks are dispatched) and runs on_deploy.
        battle.evolution.adopt(unit, CARD)
        made.append(unit)
    return made


def on_deploy(battle, unit):
    """The starting group: the spear is loaded and the body starts in melee."""
    if unit.row in EVOLVED_ROWS:
        spear_state(battle, unit)


def _reload_rate(battle, unit):
    """The interval's rate: 100 normally, the hit-speed percent under a buff."""
    if not shipped()["reload_follows_hit_speed"]:
        return 100
    if unit.stun_until_ms > battle.time_ms:
        return 0
    return int(round(unit.attack_multiplier() * 100))


def _lay_rage(battle, side, x, y, level, attacker):
    numbers = shipped()
    rage = lumberjack.shipped()
    return lumberjack.make_rage_area(battle, side, x, y, level, attacker,
                                     numbers["rage_radius"], numbers["rage_life_ms"],
                                     rage["rage_buff_ms"], rage["rage_period_ms"],
                                     card=RAGE_AREA_CARD)


def on_tick(battle):
    """Once a step, after the zones and before the units: reload, mode, trail."""
    state = _state(battle)
    throwers = [unit for unit in battle.units if unit.row in EVOLVED_ROWS]
    if not throwers and not state["spears"]:
        return
    numbers = shipped()
    now = battle.time_ms
    for unit in throwers:
        if unit.dead or unit.removed:
            continue
        spear = spear_state(battle, unit)
        if not spear.loaded:
            # ActionInterval: the counter falls by rate / 2 a 50 ms step.
            spear.counter -= _reload_rate(battle, unit) // 2
            if spear.counter <= 0:
                spear.loaded = True
        # AngryBarbarian_EV1_continuous_range_check, every 50 ms.
        near = target_in_range(unit, numbers["min_range"])
        if spear.loaded and not near and target_in_range(unit, numbers["max_check_range"]):
            _set_mode(unit, spear, True)
        elif spear.ranged and (near or not spear.loaded):
            _set_mode(unit, spear, False)
    for flight in list(state["spears"]):
        projectile = flight["projectile"]
        if projectile.dead:
            continue
        while now >= flight["next_trail_ms"]:
            _lay_rage(battle, flight["side"], projectile.x, projectile.y,
                      flight["level"], flight["owner"])
            flight["next_trail_ms"] += numbers["trail_interval_ms"]


def on_attack(battle, unit, target):
    """After a launch: a thrown spear starts its trail and sends the thrower to melee."""
    if unit.row not in EVOLVED_ROWS:
        return
    projectile = next((p for p in reversed(battle.projectiles)
                       if p.owner is unit and p.name == SPEAR and not p.dead), None)
    if projectile is None:
        return
    numbers = shipped()
    state = _state(battle)
    state["spears"].append({
        "projectile": projectile, "owner": unit, "side": unit.side, "level": unit.level,
        "next_trail_ms": battle.time_ms + numbers["trail_first_ms"],
    })
    # AngryBarbarian_EV1_run_on_shooter -> AngryBarbarian_EV1_as_melee.
    spear = spear_state(battle, unit)
    spear.loaded = False
    spear.counter = numbers["reload_start_ms"]
    _set_mode(unit, spear, False)


def on_projectile_impact(battle, projectile):
    """OnTargetReachedAction: one more rage area where the spear lands."""
    if projectile.name != SPEAR:
        return
    state = _state(battle)
    for flight in list(state["spears"]):
        if flight["projectile"] is projectile:
            state["spears"].remove(flight)
            _lay_rage(battle, flight["side"], projectile.x, projectile.y,
                      flight["level"], flight["owner"])
            return


def on_death(battle, unit):
    if unit.row in EVOLVED_ROWS:
        _state(battle)["bodies"].pop(unit.id, None)


def register(registry):
    """Registers the evolution with evolution-core's registry."""
    registry.register(CARD, evolved_spell=EVOLVED_SPELL, evolved_row=EVOLVED_ROW,
                      evolved_rows=EVOLVED_ROWS, cycles=CYCLES, mana_cost=MANA_COST,
                      ensure_rows=ensure_rows, on_deploy=on_deploy, on_tick=on_tick,
                      on_attack=on_attack, on_projectile_impact=on_projectile_impact,
                      on_death=on_death)
