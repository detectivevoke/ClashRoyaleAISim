"""Shared helpers for the evolutions built by evo-i (Royal Hogs, Royal Recruits,
Skeleton Army, Valkyrie, Wall Breakers, Wizard, Zap).

Nothing here edits the battle's code: every helper takes the Battle / Unit it
needs and works through the battle's existing entry points (``_spawn``,
``deal_area_damage``, ``_push_unit``, ``Zone``, ``Projectile``).

Timing convention: the battle calls an evolution's ``on_tick`` and this
module's ``run_due`` at the start of a step, before the step's passes, with
``battle.time_ms`` already the time of the tick about to run (docs/hooks/
evo_*.md). An effect detected during tick k (a shield that broke, a hit-point
threshold crossed) therefore runs at the start of tick k + 1, as crforge runs
an action queued with 0 ticks on the holder's next pending pass.
"""

from ..battle import TICK_MS, _stat
from ..combat import crown_tower_damage
from ..evolution import add_kit_tick
from ..scaling import COMMON

# Every evolved row these modules read is "Common" in the shipped 16.635.8
# tables (src/crsim/data/tables/csv_logic__characters__*_ev1.toml and their
# Base rows), so its numbers scale on the Common curve, the same curve
# battle.Unit uses for the base rows.
RARITY = COMMON

# _stat modes: 1 = damage, 2 = hit points / shield.
DAMAGE = 1
HITPOINTS = 2


def scaled(base, level, mode=DAMAGE):
    """A level-1 table number at a card level, on the Common curve."""
    return _stat(base, level, RARITY, mode)


def mark_evolved(unit, row):
    """Tags a body as the evolved row. ``unit.card`` stays the base card (the
    vision class and card id are unchanged, the development notes §1.1 step 5)."""
    unit.evolved = True
    unit.row = row
    return unit


def spawn_unit(battle, side, card, x, y, level, deploy_ms=None):
    """Makes one body now through the battle's own spawn path and returns it."""
    before = len(battle.units)
    battle._spawn(side, card, x, y, level=level, deploy_ms=deploy_ms)
    return battle.units[before]


def add_flag(entity, name):
    entity.flags |= getattr(entity.flag_bits, name.lower(), 0)


def clear_flag(entity, name):
    entity.flags &= ~getattr(entity.flag_bits, name.lower(), 0)


# -- delayed actions ----------------------------------------------------------

def schedule(battle, at_ms, action):
    """Queues ``action()`` to run at the first hook call at or after ``at_ms``."""
    queue = battle.__dict__.setdefault("_evo_i_queue", [])
    battle.__dict__["_evo_i_seq"] = battle.__dict__.get("_evo_i_seq", 0) + 1
    queue.append((at_ms, battle.__dict__["_evo_i_seq"], action))


def run_due(battle):
    """Runs every queued action whose time has come, in time then queue order."""
    queue = battle.__dict__.get("_evo_i_queue")
    if not queue:
        return
    now = battle.time_ms
    due = sorted(entry for entry in queue if entry[0] <= now)
    if not due:
        return
    battle.__dict__["_evo_i_queue"] = [entry for entry in queue if entry[0] > now]
    for _, _, action in due:
        action()


def pending(battle):
    return list(battle.__dict__.get("_evo_i_queue", ()))


# evolution-core runs the queue once per step, at its start, before the bodies' ticks.
add_kit_tick("start", run_due)


# -- hits ---------------------------------------------------------------------

def area_hit(battle, attacker, x, y, radius, damage, tower_damage,
             hits_air=True, hits_ground=True):
    """One area hit through the battle's area pass; returns the units it hit."""
    outcome = battle.deal_area_damage(attacker, x, y, radius, damage, tower_damage,
                                      battle._new_id(), hits_air, hits_ground)
    found = []
    if outcome is None:
        return found
    for victim in outcome.victims:
        unit = battle.view_unit(victim)
        if unit is not None:
            found.append(unit)
    return found


def tower_share(percent, damage):
    return crown_tower_damage(percent, damage)


def on_each_attack(unit, callback):
    """Calls ``callback()`` once after each hit the unit deals.

    The OnAttackAction rows (Valkyrie_EV1, RoyalHog_EV1) run on the attack, once
    a hit whatever it reaches. A melee hit reaches deal_damage and an area melee
    hit (Valkyrie's SelfAsAoeCenter) reaches area_damage, so both are wrapped on
    this one unit's hit queries; one hit id fires once.
    """
    queries = unit.hit_queries
    deal = queries.deal_damage
    area = queries.area_damage
    last = {"id": None}

    def fire(hit_id):
        if hit_id is not None and hit_id == last["id"]:
            return
        last["id"] = hit_id
        callback()

    def deal_damage(target, damage, hit_id, direction_x, direction_y):
        deal(target, damage, hit_id, direction_x, direction_y)
        fire(hit_id)

    def area_damage(x, y, radius, damage, tower_damage, hit_id):
        area(x, y, radius, damage, tower_damage, hit_id)
        fire(hit_id)

    queries.deal_damage = deal_damage
    queries.area_damage = area_damage


# -- shields ------------------------------------------------------------------

def watch_shield(unit):
    """Starts watching a unit's shield for its break."""
    unit._evo_i_shield_up = unit.hp is not None and unit.hp.shield >= 1


def shield_broke(unit):
    """True once, on the first check after a watched shield has gone to 0.

    The ShieldLostAction rows (Wizard_EV1, Recruit_EV1) run when the shield
    breaks, whatever broke it, including a kill that only takes the shield
    (crforge BattleShieldLostTest). The excess past the shield is lost in
    combat._subtract, so the body is still alive here.
    """
    if not getattr(unit, "_evo_i_shield_up", False):
        return False
    if unit.hp is not None and unit.hp.shield >= 1:
        return False
    unit._evo_i_shield_up = False
    return True


__all__ = [
    "TICK_MS", "RARITY", "DAMAGE", "HITPOINTS", "scaled", "mark_evolved", "spawn_unit",
    "add_flag", "clear_flag", "schedule", "run_due", "pending", "area_hit",
    "tower_share", "on_each_attack", "watch_shield", "shield_broke",
]
