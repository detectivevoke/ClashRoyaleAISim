"""Evolved Tesla: an expanding stun ring on deploy and on every resurface.

Real-game rule:
- On deploy (OnStartingAction) and on each resurface (OnAppearAction) the Tesla spawns
  ``Tesla_EV1_AppearStun``, an area whose radius grows from 1 to 6000 over 1500 ms.
- Each enemy (ground and air) is hit once, on the first update whose radius reaches it, and
  then gets ``Tesla_EV1_WithDamage`` for 500 ms: speed, hit speed and spawn speed -100 (a stun)
  plus one hit of 148 damage at level 11, 53 to crown towers.
- Cycles: 2. The evolved body has the base Tesla's stats (EXT Base BUILDING.Tesla).

Shipped rows: src/crsim/data/tables/csv_logic__characters__tesla_ev1.toml
- ``[AEO.Tesla_EV1_AppearStun]`` Radius 1, MaxRadius 6000, LifeDuration 1500, HitSpeed 50,
  OneHitPerTarget, Filter CommonAreaDamageFilter, OnHitAction Tesla_EV1_SpawnBuff;
- ``[ACTION.Tesla_EV1_SpawnBuff]`` SpawnTime 500 (buff time);
- ``[BUFF.Tesla_EV1_WithDamage]`` DamagePerSecond 58 with HitFrequency -1 (one hit),
  CrownTowerDamagePerHit 21, Speed/HitSpeed/SpawnSpeedMultiplier -100.
Common curve, level 11: 58 -> 148, 21 -> 53.

Implementation detail from crforge @ 1f4243c4 (port target only):
- AreaEffectEntity.radiusNow: ``max - countdown * (max - min) / life``, truncated, clamped
  to [min, max]; the countdown drops 50 ms before each update.
- Hit test (BattleWorld.shapeQuery): a building when its square comes within the radius,
  anything else when its centre is strictly within radius + collision radius
  (combat.within_circle_shape is the same test).
- The hit action is scheduled on the update that reaches the target; the buff lands on the
  next tick (BattleBuildingEvoTest: reached on 20, crown damage and stun from 21 for 10 ticks).

Tick convention: a ring made on battle tick ``t0`` updates on ticks t0+1, t0+2, ... with
update number k = tick - t0; target reached on update k is damaged and stunned on tick k+1.

Real-game sources: Supercell May 2026 balance notes (Pulse Damage 174 -> 148); RoyaleAPI
"Tesla Evolution - March 2024 (Season 57)" (6-tile pulse, hits air and ground, stun);
Sportskeeda / Mobile Matters evolution guides (6-tile radius, cycles 2).
"""

from ..battle import TICK_MS, UnitDamageQueries, _rarity, _stat
from ..combat import DamageApplication, within_circle_shape
from ..scaling import CARD_DAMAGE

CARD = "Tesla"
CYCLES = 2
EVOLVED_ROW = "Tesla_EV1"
RING_ROW = "Tesla_EV1_AppearStun"
BUFF_ROW = "Tesla_EV1_WithDamage"

RING_MIN_RADIUS = 1
RING_MAX_RADIUS = 6000
RING_LIFE_MS = 1500
BUFF_TIME_MS = 500
BUFF_DAMAGE = 58           # DamagePerSecond, one hit (HitFrequency -1)
BUFF_CROWN_DAMAGE = 21     # CrownTowerDamagePerHit

_RINGS = "evo_tesla_rings"


def radius_now(countdown, minimum=RING_MIN_RADIUS, maximum=RING_MAX_RADIUS,
               life=RING_LIFE_MS):
    """crforge AreaEffectEntity.radiusNow with Java's truncating division."""
    if maximum == 0 or life == 0:
        return minimum
    product = countdown * (maximum - minimum)
    quotient = abs(product) // life
    t = maximum - (quotient if product >= 0 else -quotient)
    return min(t, maximum) if t > minimum else minimum


class AppearRing:
    """One Tesla_EV1_AppearStun area: where it stands, whom it reached and what is due."""

    def __init__(self, battle, source):
        self.source = source
        self.side = source.side
        self.level = source.level
        self.x = source.entity.x
        self.y = source.entity.y
        self.born_tick = battle.tick
        self.countdown = RING_LIFE_MS
        self.hit = set()          # unit ids already reached
        self.reached = {}         # unit id -> tick it was reached
        self.due = []             # (tick, unit) buffs to land

    @property
    def done(self):
        return self.countdown < 0 and not self.due

    def damage(self, crown_tower):
        base = BUFF_CROWN_DAMAGE if crown_tower else BUFF_DAMAGE
        return _stat(base, self.level, _rarity(CARD), CARD_DAMAGE)

    def update(self, battle):
        """One tick: land the buffs due now, then grow and collect newly reached enemies."""
        now = battle.tick
        landing = [unit for tick, unit in self.due if tick <= now]
        self.due = [(tick, unit) for tick, unit in self.due if tick > now]
        for unit in landing:
            land_buff(battle, self, unit)
        if self.countdown < 0 or now <= self.born_tick:
            return
        self.countdown -= TICK_MS
        radius = radius_now(self.countdown)
        for unit in battle.units:
            if unit.id in self.hit or unit.dead or unit.removed or unit.side == self.side:
                continue
            if not within_circle_shape(unit.entity, self.x, self.y, radius):
                continue
            self.hit.add(unit.id)
            self.reached[unit.id] = now
            self.due.append((now + 1, unit))


def land_buff(battle, ring, unit):
    """Tesla_EV1_WithDamage: the one hit (crown share on a tower) and the 500 ms stun."""
    if unit.dead or unit.removed or unit.hp is None:
        return
    crown = unit.kind in ("king", "princess")
    amount = ring.damage(crown)
    result = DamageApplication.over_time(
        unit.hp, amount, UnitDamageQueries(unit, ring.source, battle._new_id()))
    # -100 speed and hit speed: the engine's stun path (Unit.apply_status).
    unit.apply_status(BUFF_ROW, battle.time_ms + BUFF_TIME_MS, 0.0, 0.0)
    if getattr(result, "died", False):
        battle.on_death(unit)


def rings(battle):
    """The live rings kept on the battle."""
    found = getattr(battle, _RINGS, None)
    if found is None:
        found = []
        setattr(battle, _RINGS, found)
    return found


def spawn_ring(battle, unit):
    ring = AppearRing(battle, unit)
    rings(battle).append(ring)
    return ring


def on_deploy(battle, unit):
    """OnStartingAction: the ring as the evolved Tesla is placed."""
    unit.evo_tesla_hidden = is_hidden(unit)
    return spawn_ring(battle, unit)


def on_appear(battle, unit):
    """OnAppearAction: the ring again each time the Tesla resurfaces."""
    return spawn_ring(battle, unit)


def is_hidden(unit):
    """Whether the Tesla is underground. The engine has no hide state yet; the hide hook
    is to set ``unit.hidden``."""
    return bool(getattr(unit, "hidden", False))


def on_tick(battle, unit):
    """Per-tick watch of one evolved Tesla: a hidden -> visible change fires on_appear."""
    was = getattr(unit, "evo_tesla_hidden", False)
    now = is_hidden(unit)
    unit.evo_tesla_hidden = now
    if was and not now and not unit.dead:
        return on_appear(battle, unit)
    return None


def tick_rings(battle):
    """Advances every ring one update; call once per battle tick, after the zones."""
    live = rings(battle)
    for ring in list(live):
        ring.update(battle)
    live[:] = [ring for ring in live if not ring.done]


def register(registry):
    """Registers the evolved Tesla with the evolution registry."""
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick, on_battle_tick=tick_rings)
