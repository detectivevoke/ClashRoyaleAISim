"""Evo Lumberjack (RageBarbarian_EV1): the death rage plus an untouchable ghost.

Real-game rule (16.635.8 shipped rows, src/crsim/data/tables/
csv_logic__characters__rage_barbarian_evo.toml, rage_barbarian.toml,
ragebottle.toml; cycle count from ~/.crforge/tables/16.635.8/spells_evolved.json):

* Cycles: DarkElixirCost 2 (every third play is evolved), ManaCost 4.
* The evolved body is the base Lumberjack (EXT.RageBarbarian_EV1 clones
  CHARACTER.RageBarbarian with no stat column changed: 256 damage at level 11,
  800 ms hit speed); only its death differs.
* Death: DeathAreaEffect RageBarbarianEvoDummyForSpawn drops
  RageBarbarianBottleEvo where it died. The bottle deploys for its 500 ms
  (BUILDING.RageBarbarianBottle DeployTime), then breaks into
  BarbarianRageEvoAeO (EXT of AEO.BarbarianRage): radius 3000, life 5500 ms, a
  Rage buff (130% move/hit/spawn speed, BUFF.Rage) of 1000 ms every 300 ms on
  friendly troops, capped to the area's remaining life; the area's
  SpawnAreaEffectObject BarbarianRageDamage hits enemies once with
  DAMAGE_TYPE.RageDamage (70 base / 18 to crown towers: 179 / 46 at level 11).
* The same rage area's OnStartingAction spawns RageBarbarianEvoGhost at its
  centre (UseDeploy: the ghost deploys for the Lumberjack's 1000 ms). The ghost
  is the Lumberjack with 1 HP, CrownTowerDamagePercent -50 (256 -> 128 on a
  tower), NO_DAMAGE, invisible, IgnoreBuff Rage.
* The ghost dies when its life controller buff (5500 ms) runs out, or as soon
  as it no longer carries a Rage: ActionLumberjackGhostWaitUntilLooseBuff swaps
  every Rage it is given for RageDummyBuff, so it lives while it stands in a
  friendly rage (its own, a Rage spell, an Evo Elite Barbarian trail) and dies
  the step the last one lapses (crforge LumberjackGhostWait.java,
  BattleRageBarbarianEvoTest).

Not modelled: the bottle as a body (a building with no hit points that stands
deploying for 500 ms; nothing can hit it), the portal effects, Hovering, and the
ghost's invisibility as a separate state (it is untargetable and immune instead,
which is what NO_DAMAGE plus the renewed spawn immunity give).

Engine hooks this module needs are in the development notes.
"""

import functools
import os
import tomllib

from ..battle import TICK_MS, Unit, Zone, _stat, _rarity
from ..card_data_all import CARDS as ALL_CARDS
from ..shared_tables import install_row, remove_installed

CARD = "RageBarbarian"
EVOLVED_SPELL = "RageBarbarian_EV1"
EVOLVED_ROW = "RageBarbarian_EV1"
GHOST_ROW = "RageBarbarianEvoGhost"
# The rows this module adds to the shared tables at run time: its battle's overlay
# (evolution.activate_rows, the development notes R4-9).
RUNTIME_ROWS = {"cards": (EVOLVED_ROW, GHOST_ROW)}
# spells_evolved.json (16.635.8) RageBarbarian_EV1: DarkElixirCost 2, ManaCost 4.
CYCLES = 2
TICK_PHASE = "after_zones"  # evolution-core: after the zones have ticked and before the units do
MANA_COST = 4
RAGE_AREA_CARD = "BarbarianRage"

_TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "data", "tables")
# A body that is never damageable again: past any battle's end.
_FOREVER_MS = 1 << 62


@functools.lru_cache(maxsize=None)
def _table(name):
    with open(os.path.join(_TABLES, "csv_logic__characters__%s.toml" % name), "rb") as handle:
        return tomllib.load(handle)


def shipped():
    """The numbers this evolution reads from the shipped 16.635.8 rows."""
    base = _table("rage_barbarian")
    evo = _table("rage_barbarian_evo")
    bottle = _table("ragebottle")
    area = base["AEO"]["BarbarianRage"]
    ghost = evo["EXT"]["RageBarbarianEvoGhost"]
    rage = bottle["BUFF"]["Rage"]
    damage = bottle["DAMAGE_TYPE"]["RageDamage"]
    return {
        "death_area_effect": evo["EXT"]["RageBarbarian_EV1"]["DeathAreaEffect"],
        "bottle_deploy_ms": base["BUILDING"]["RageBarbarianBottle"]["DeployTime"],
        "rage_radius": area["Radius"],
        "rage_life_ms": area["LifeDuration"],
        "rage_buff_ms": area["BuffTime"],
        "rage_period_ms": area["HitSpeed"],
        "rage_cap_to_area": bool(area.get("CapBuffTimeToAreaEffectTime")),
        "rage_speed_percent": rage["SpeedMultiplier"],
        "rage_hit_speed_percent": rage["HitSpeedMultiplier"],
        "rage_damage_radius": base["AEO"]["BarbarianRageDamage"]["Radius"],
        "rage_damage_base": damage["BaseDamage"],
        "rage_tower_damage_base": damage["TowerDamage"],
        "ghost_hitpoints": ghost["Hitpoints"],
        "ghost_crown_percent": ghost["CrownTowerDamagePercent"],
        "ghost_life_ms": evo["ACTION"]["add_buff_for_count_lifetime"]["SpawnTime"],
        "ghost_ignores": tuple(ghost.get("IgnoreBuff", ())),
    }


def ensure_rows():
    """Adds the evolved and ghost character rows to the engine's row table.

    The generator does not emit *_EV1 rows yet (CONTENT_PLAN.md §1.1 step 1);
    until it does, they are derived here from the base row exactly as the
    shipped EXT rows derive them. Idempotent.
    """
    numbers = shipped()
    base = ALL_CARDS[CARD]
    if EVOLVED_ROW not in ALL_CARDS:
        row = dict(base)
        row["death_area_effect"] = numbers["death_area_effect"]
        install_row(ALL_CARDS, EVOLVED_ROW, row)
    if GHOST_ROW not in ALL_CARDS:
        row = dict(base)
        row["hitpoints"] = numbers["ghost_hitpoints"]
        row.pop("hitpoints_per_level", None)
        row["crown_tower_damage_percent"] = numbers["ghost_crown_percent"]
        row["hovering"] = True
        row["death_spawn_character"] = None
        row["death_spawn_count"] = 0
        install_row(ALL_CARDS, GHOST_ROW, row)


def remove_rows():
    """Takes out the rows ensure_rows added, so whole-table pins see the
    generated tables only (tests call it on teardown)."""
    remove_installed(ALL_CARDS, {EVOLVED_ROW, GHOST_ROW})


class RageArea(Zone):
    """A friendly Rage area whose buff never outlasts the area.

    CapBuffTimeToAreaEffectTime: each application lasts the row's BuffTime or
    the area's remaining life, whichever is shorter.
    """

    def __init__(self, battle, side, card, x, y, spell, level, attacker, cap_to_area):
        self._battle = battle
        self._cap = cap_to_area
        self._buff_time = 0
        super().__init__(side, card, x, y, spell, level, _rarity(card), attacker,
                         battle.time_ms)

    @property
    def buff_time(self):
        if not self._cap:
            return self._buff_time
        return max(0, min(self._buff_time, self.until_ms - self._battle.time_ms))

    @buff_time.setter
    def buff_time(self, value):
        self._buff_time = value


def make_rage_area(battle, side, x, y, level, attacker, radius, life_ms, buff_ms,
                   period_ms, card=RAGE_AREA_CARD):
    """Puts a friendly Rage area on the field and applies its first buff now."""
    numbers = shipped()
    spell = {
        "radius": radius,
        "life_duration": life_ms,
        "buff": "Rage",
        "buff_time": buff_ms,
        "hit_speed": period_ms,
        "only_own_troops": True,
        "hits_air": True,
        "hits_ground": True,
        "buff_data": {
            "speed_multiplier": numbers["rage_speed_percent"],
            "hit_speed_multiplier": numbers["rage_hit_speed_percent"],
            "hit_frequency": 0,
        },
    }
    zone = RageArea(battle, side, card, x, y, spell, level, attacker,
                    numbers["rage_cap_to_area"])
    battle.zones.append(zone)
    zone.tick(battle, battle.time_ms)
    return zone


def _state(battle):
    state = getattr(battle, "_evo_lumberjack", None)
    if state is None:
        state = {"pending": [], "ghosts": {}}
        battle._evo_lumberjack = state
    return state


class _Ghost:
    __slots__ = ("unit", "dies_at_ms", "armed", "dummy_until_ms")

    def __init__(self, unit, dies_at_ms):
        self.unit = unit
        self.dies_at_ms = dies_at_ms
        self.armed = False
        self.dummy_until_ms = 0


def make_untouchable(unit):
    """NO_DAMAGE and the renewed spawn immunity: nothing targets or hurts it."""
    entity = unit.entity
    bits = entity.flag_bits
    entity.targetable = 0
    entity.flags |= getattr(bits, "untargetable", 0) | getattr(bits, "no_damage", 0)
    unit.spawn_immune = True
    unit.spawn_immune_until_ms = _FOREVER_MS


def spawn_ghost(battle, side, x, y, level):
    """RageBarbarianEvoGhost at the rage's centre, deploying for its row's time."""
    ensure_rows()
    numbers = shipped()
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, CARD, level=level,
                row_override=GHOST_ROW)
    # A row override normally marks a hero body; the ghost carries no ability.
    unit.hero_form = False
    unit.ability_charges = 0
    make_untouchable(unit)
    battle._register(unit)
    # The life controller buff is applied as the ghost starts and is gone the
    # step its whole 50 ms steps have run: (5500 + 49) // 50 - 1 = 109 steps on
    # (crforge BattleRageBarbarianEvoTest.aGhostAloneDiesWithItsLifeControllerBuff).
    life_steps = (numbers["ghost_life_ms"] + TICK_MS - 1) // TICK_MS - 1
    _state(battle)["ghosts"][unit.id] = _Ghost(unit, battle.time_ms + life_steps * TICK_MS)
    return unit


def drop_rage(battle, side, x, y, level, attacker, ghost):
    """The bottle breaks: the rage area, its one enemy hit, and (evolved) the ghost."""
    numbers = shipped()
    zone = make_rage_area(battle, side, x, y, level, attacker,
                          numbers["rage_radius"], numbers["rage_life_ms"],
                          numbers["rage_buff_ms"], numbers["rage_period_ms"])
    rarity = _rarity(RAGE_AREA_CARD)
    damage = _stat(numbers["rage_damage_base"], level, rarity, 1)
    tower_damage = _stat(numbers["rage_tower_damage_base"], level, rarity, 1)
    battle.deal_area_damage(attacker, x, y, numbers["rage_damage_radius"], damage,
                            tower_damage, battle._new_id(), True, True)
    made = spawn_ghost(battle, side, x, y, level) if ghost else None
    return zone, made


def on_death(battle, unit, include_base=False):
    """Runs once, as a Lumberjack dies: the bottle is dropped where it stood.

    ``include_base`` also drops the base Lumberjack's bottle (rage, no ghost),
    which the engine does not model today either; the default keeps the base
    card unchanged.
    """
    state = _state(battle)
    if unit.row == GHOST_ROW:
        state["ghosts"].pop(unit.id, None)
        return
    evolved = unit.row == EVOLVED_ROW
    if not evolved and not (include_base and unit.row == CARD):
        return
    due = battle.time_ms + shipped()["bottle_deploy_ms"]
    state["pending"].append((due, unit.side, unit.entity.x, unit.entity.y, unit.level,
                             unit, evolved))
    # The evolved bottle replaces the base Lumberjack's (evolution-core skips the row's
    # death columns, so main's base bottle is not dropped a second time).
    return evolved


def _take_rage(unit):
    """Swaps the Rage a friendly area gave the ghost for the dummy it lives on."""
    until = 0
    for key in [k for k in unit.status_buffs
                if k == "Rage" or (isinstance(k, tuple) and k[0] == "Rage")]:
        until = max(until, unit.status_buffs.pop(key)[0])
    if until:
        unit._refresh_status()
    return until


def on_tick(battle):
    """Once a step, after the zones have ticked and before the units do."""
    state = _state(battle)
    now = battle.time_ms
    if state["pending"]:
        due = [entry for entry in state["pending"] if entry[0] <= now]
        state["pending"] = [entry for entry in state["pending"] if entry[0] > now]
        for _, side, x, y, level, attacker, evolved in due:
            drop_rage(battle, side, x, y, level, attacker, evolved)
    for unit_id, ghost in list(state["ghosts"].items()):
        unit = ghost.unit
        if unit.dead or unit.removed:
            del state["ghosts"][unit_id]
            continue
        until = _take_rage(unit)
        if until:
            ghost.armed = True
            ghost.dummy_until_ms = max(ghost.dummy_until_ms, until)
        if now >= ghost.dies_at_ms or (ghost.armed and now >= ghost.dummy_until_ms):
            del state["ghosts"][unit_id]
            battle.on_death(unit)


def ghosts(battle):
    """The live ghosts this module tracks."""
    return [g.unit for g in _state(battle)["ghosts"].values()]


def register(registry):
    """Registers the evolution with evolution-core's registry."""
    registry.register(CARD, evolved_spell=EVOLVED_SPELL, evolved_row=EVOLVED_ROW,
                      cycles=CYCLES, mana_cost=MANA_COST, ensure_rows=ensure_rows,
                      on_death=on_death, on_tick=on_tick)
