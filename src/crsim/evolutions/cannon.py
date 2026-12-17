"""Evo Cannon (``Cannon_EV1``): a nine-bomb barrage on deploy.

Real-game rule:

* Cycles 2 (``spells_evolved.Cannon_EV1.DarkElixirCost``), mana cost 3. The body is the base
  Cannon's (``EXT.Cannon_EV1`` sets no stat: HP 322 base / 824 at level 11, life 30 s).
* ``OnStartingAction`` -> ``Cannon_EV1_barrage`` (``ActionCannonBarrage``): as the Cannon is
  placed, 9 bombs are aimed at fixed half-tile points: across the arena at the absolute offsets
  (3, 13, 23, 33, 2, 10, 18, 26, 34) x 500, wherever the Cannon stands, and ahead of it toward the
  enemy at (3, 3, 3, 3, 17, 17, 17, 17, 17) x 500 from its y (crforge ``CannonBarrageRun``,
  ``TILE = 500``; turned for the top side, ``BattleBuildingEvoTest.aTopSideBarrageFallsAheadOfIt``).
  A bomb that would fall off the arena ends the barrage (the earlier bombs stand).
* Each bomb is an area effect whose life is its crosshair's and its fall time: ``_slow`` 1300 ms,
  ``_fast`` 1100 ms, ``_JULIO`` 1200 ms, in the row's order
  (slow, fast, fast, slow, slow, JULIO, fast, JULIO, slow). The bomb lands when it ends.
* The bomb (``Cannon_EV1_barrage_projectile``): radius 2000, enemies only, air and ground,
  pushback 1000 (``AlwaysApplyPushback``), and ``TargetBuff`` ``Cannon_EV1_barrage_damage_buff``:
  ``DamagePerSecond`` 102 with ``HitFrequency -1`` (one hit) -> **261** at level 11,
  ``CrownTowerDamagePerHit`` 21 -> **53**. The 261 matches the 2026-10-05 balance note
  "Evo Cannon barrage 281 -> 261".

Sources: Supercell 2026-10-05 balance note; ``src/crsim/data/tables/csv_logic__characters__cannon_ev1.toml``;
``~/.crforge/tables/16.635.8`` (spells_evolved, characters, projectiles, character_buffs,
area_effect_objects); crforge ``battle/action/CannonBarrage.java``, ``CannonProjectileSpawn.java``,
``unit/CannonBarrageRun.java``, ``BattleWorld.barrageAreaEffect`` / ``cannonBomb``.

Timing note: this module lands bomb *i* exactly ``life_i`` ms after the barrage is made (the
crosshair's lifetime, which is what a player sees). crforge's plumbing (area effect admitted at the
closing cleanup, the drop on its first update, a fall of ``80000 / (life / 50)`` per step) may land
it one or two ticks later; no trace pins it here. See the development notes.
"""

from ..battle import HEIGHT, WIDTH, _stat
from ..scaling import COMMON
from ..tilemap import CELL_UNITS

CARD = "Cannon"
EVOLVED_ROW = "Cannon_EV1"
CYCLES = 2
MANA_COST = 3

TILE = 500
HORIZONTAL_OFFSETS = (3, 13, 23, 33, 2, 10, 18, 26, 34)
VERTICAL_OFFSETS = (3, 3, 3, 3, 17, 17, 17, 17, 17)
_LIFE = {"slow": 1300, "fast": 1100, "JULIO": 1200}
BOMB_KINDS = ("slow", "fast", "fast", "slow", "slow", "JULIO", "fast", "JULIO", "slow")
BOMB_LIFE_MS = tuple(_LIFE[k] for k in BOMB_KINDS)

BOMB_RADIUS = 2000
BOMB_PUSHBACK = 1000
BOMB_BASE_DAMAGE = 102
BOMB_BASE_CROWN_DAMAGE = 21

TICK_MS = 50
_STATE = "evo_cannon"
_PENDING = "_evo_cannon_bombs"


def bomb_damage(level):
    """A bomb's damage to troops and buildings: 261 at level 11."""
    return _stat(BOMB_BASE_DAMAGE, level, COMMON, 1)


def bomb_crown_damage(level):
    """A bomb's damage to a crown tower: 53 at level 11."""
    return _stat(BOMB_BASE_CROWN_DAMAGE, level, COMMON, 1)


def bomb_points(side, cannon_y):
    """The barrage's bomb points, in row order, up to the first one off the arena.

    x is the absolute offset times 500 across the arena; y is the Cannon's y plus the vertical
    offset times 500, forward for side 0 and backward (toward the bottom) for side 1.
    """
    points = []
    for across, ahead in zip(HORIZONTAL_OFFSETS, VERTICAL_OFFSETS):
        x = across * TILE
        v = ahead * TILE
        y = cannon_y + (v if side == 0 else -v)
        if not (0 <= x <= WIDTH * CELL_UNITS and 0 <= y <= HEIGHT * CELL_UNITS):
            break  # a bomb off the arena ends the barrage
        points.append((x, y))
    return points


def _pending(battle):
    pending = getattr(battle, _PENDING, None)
    if pending is None:
        pending = []
        setattr(battle, _PENDING, pending)
    return pending


def is_evolved(unit):
    return getattr(unit, _STATE, None) is not None


def on_deploy(battle, unit):
    """Starts the barrage as the evolved Cannon is placed: nine bombs aimed, each on its timer."""
    setattr(unit, _STATE, {"barrage_tick": battle.tick})
    pending = _pending(battle)
    for index, (x, y) in enumerate(bomb_points(unit.side, unit.entity.y)):
        life = BOMB_LIFE_MS[index]
        pending.append({
            "index": index,
            "fire_tick": battle.tick + life // TICK_MS,
            "x": x,
            "y": y,
            "side": unit.side,
            "level": unit.level,
            "owner": unit,
            "life_ms": life,
        })


def _area_owner(battle, side, fallback):
    """Who the area's victims are validated against: the side's king tower, as the engine owns a
    spell's projectile (``Battle._spawn``), since the area hits air and ground whatever its maker
    attacks (the barrel and the Cannon attack ground only)."""
    king = battle.find_king(side)
    return king if king is not None else fallback


def _fire(battle, bomb):
    x, y = bomb["x"], bomb["y"]
    level = bomb["level"]
    area_owner = _area_owner(battle, bomb["side"], bomb["owner"])
    outcome = battle.deal_area_damage(area_owner, x, y, BOMB_RADIUS, bomb_damage(level),
                                      bomb_crown_damage(level), battle._new_id(), True, True)
    for victim in outcome.victims:
        target = battle.view_unit(victim)
        if target is not None and not target.dead and not target.entity.building:
            battle._push_unit(target, x, y, BOMB_PUSHBACK)
    bomb["fired_tick"] = battle.tick
    bomb["victims"] = [battle.view_unit(v) for v in outcome.victims]
    fired = getattr(battle, "evo_cannon_fired", None)
    if fired is None:
        fired = []
        battle.evo_cannon_fired = fired
    fired.append(bomb)


def on_tick(battle):
    """Runs at the start of a step: lands every bomb whose time has come, in row order."""
    pending = _pending(battle)
    if not pending:
        return
    due = [b for b in pending if b["fire_tick"] <= battle.tick]
    if not due:
        return
    pending[:] = [b for b in pending if b["fire_tick"] > battle.tick]
    for bomb in due:
        _fire(battle, bomb)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_tick=on_tick)
