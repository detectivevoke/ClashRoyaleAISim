"""Evolved Hunter: beside its shotgun, a net on its own cooldown that snares the
nearest enemy troop for 3 s and pulls an air troop to the ground.

Real-game rule (16.635.8 rows, src/crsim/data/tables/
csv_logic__characters__hunter_ev1.toml; spells_evolved.json Hunter_EV1):

* Cycles: DarkElixirCost 2. Cost 4, as the base.
* Body: the base Hunter row (346 HP base, 885 at level 11; 10 pellets, range
  4000). Its projectile becomes Hunter_EV1_shotgun_projectile, whose Base is
  HunterProjectile with only visual columns changed, so the shot is unchanged.
* ActionHunterNetAttack (Hunter_EV1_net_attack, OnStartingAction):
  InitialCooldown 1000, Cooldown 5000, Range 4000 (plus the Hunter's 600
  collision radius), TrapCastTime 200, ProjectileStartExtraRadius 200,
  TargetFilter default_character_targets_no_buildings, Projectile
  Hunter_EV1_bear_trap_projectile (speed 600, homing, OnlyEnemies, no damage).
  ForbidNetShotIfAttackWithin / ForbidNetShotIfAttackedIn take the loader's 200.
  The step logic is crforge HunterNetAttack.Run.update
  @ 1f4243c4aec474199ba83edc329b651686c350c6: nothing while the owner carries
  NO_ATTACK or a buff scales the step below 1 (a stun); a running cast, then the
  cooldown, then a new cast at the nearest target in range.
* On the net's hit (Hunter_EV1_apply_net): Hunter_EV1_air_to_ground
  (ActionAirToGround, TransitionDuration 200, TotalDuration 3000) and a snare
  buff for 3000 ms with SpeedMultiplier / HitSpeedMultiplier /
  SpawnSpeedMultiplier -100 (the small / medium / large rows differ only in the
  net's drawn size). An air unit descends for 200 ms, is held on the ground for
  2600 ms, and climbs for 200 ms (crforge AirToGroundRun).

Community description: the evolved Hunter "throws a net that immobilises the
nearest enemy troop and pulls air troops to the ground" (RoyaleAPI / wiki card
text TID_SPELL_INFO_EVO_HUNTER, via search snippet; medium confidence on the
wording, numbers from the rows).
"""

from . import _evo_g_common as common
from .. import state as S

CARD = "Hunter"
EVOLVED_ROW = "Hunter_EV1"
CYCLES = 2
TICK_PHASE = "after_projectiles"  # evolution-core: its nets step after the projectiles
SHOTGUN_PROJECTILE = "Hunter_EV1_shotgun_projectile"
NET_PROJECTILE = "Hunter_EV1_bear_trap_projectile"

INITIAL_COOLDOWN_MS = 1000
COOLDOWN_MS = 5000
RANGE = 4000
CAST_MS = 200
START_EXTRA_RADIUS = 200
FORBID_IF_ATTACK_WITHIN_MS = 200
FORBID_IF_ATTACKED_IN_MS = 200
NET_SPEED = 600
SNARE_MS = 3000
SNARE_BUFF = "Hunter_EV1_bear_trap_snare"
AIR_TO_GROUND_TOTAL_MS = 3000
AIR_TO_GROUND_TRANSITION_MS = 200
STEP = 100


class NetState:
    """The net attack's run on one evolved Hunter."""

    def __init__(self):
        self.cooldown_ms = INITIAL_COOLDOWN_MS
        self.cast_ms = 0
        self.target = None
        self.shots = []


def on_deploy(battle, unit):
    unit.evo_row = EVOLVED_ROW
    # The evolved shotgun row only restyles HunterProjectile: same numbers.
    unit.evo_hunter = NetState()


def _no_attack(unit):
    return (unit.entity.flags & getattr(unit.entity.flag_bits, "no_attack", 0)) != 0


def _targeting_on(unit):
    return unit.entity.state not in (S.DEPLOYING, S.WAITING_TO_DEPLOY)


def _held(unit):
    return getattr(unit, "evo_g_captor", None) is not None


def _untargetable(unit):
    return (unit.entity.flags & getattr(unit.entity.flag_bits, "untargetable", 0)) != 0


def _find(battle, hunter):
    """The nearest enemy troop within Range plus the Hunter's radius."""
    x = hunter.entity.x
    y = hunter.entity.y
    reach = RANGE + hunter.entity.collision_radius
    found = common.enemies_in_circle(battle, hunter.side, x, y, reach,
                                     buildings=False, towers=False)
    ordered = []
    for unit in found:
        if _untargetable(unit):
            continue
        d = (unit.entity.x - x) ** 2 + (unit.entity.y - y) ** 2
        at = 0
        while at < len(ordered) and d >= ordered[at][0]:
            at += 1
        ordered.insert(at, (d, unit))
    for _, unit in ordered:
        if not _held(unit):
            return unit
    return None


class Net:
    """The flying net: homing at its target; on arrival, the snare and the pull."""

    def __init__(self, battle, hunter, target):
        dx = target.entity.x - hunter.entity.x
        dy = target.entity.y - hunter.entity.y
        length = common.distance(target.entity.x, target.entity.y,
                                 hunter.entity.x, hunter.entity.y)
        reach = hunter.entity.collision_radius + START_EXTRA_RADIUS
        if length:
            self.x = hunter.entity.x + dx * reach // length
            self.y = hunter.entity.y + dy * reach // length
        else:
            self.x, self.y = hunter.entity.x, hunter.entity.y
        self.side = hunter.side
        self.target = target
        self.born_ms = battle.time_ms
        self.done = False
        self.hit_ms = None

    def tick(self, battle):
        if battle.time_ms <= self.born_ms:
            return
        if not common.alive(self.target):
            self.done = True
            return
        self.x, self.y, arrived = common.step_toward(
            self.x, self.y, self.target.entity.x, self.target.entity.y, NET_SPEED)
        if arrived:
            self.hit_ms = battle.time_ms
            apply_net(battle, self.target)
            self.done = True


class Grounding:
    """ActionAirToGround on one air unit: down 200 ms, held, up 200 ms."""

    def __init__(self, battle, unit):
        self.unit = unit
        self.start_ms = battle.time_ms
        self.done = False
        self.air_z = unit.entity.z

    def tick(self, battle):
        unit = self.unit
        if not common.alive(unit):
            self.done = True
            return
        elapsed = battle.time_ms - self.start_ms
        held_from = AIR_TO_GROUND_TRANSITION_MS
        held_to = AIR_TO_GROUND_TOTAL_MS - AIR_TO_GROUND_TRANSITION_MS
        if held_from <= elapsed < held_to:
            unit.entity.air = False
            unit.entity.z = 0
        else:
            unit.entity.air = True
            if elapsed < held_from:
                unit.entity.z = self.air_z * (held_from - elapsed) // held_from
            else:
                climbed = min(elapsed - held_to, AIR_TO_GROUND_TRANSITION_MS)
                unit.entity.z = self.air_z * climbed // AIR_TO_GROUND_TRANSITION_MS
        if elapsed >= AIR_TO_GROUND_TOTAL_MS:
            unit.entity.air = True
            unit.entity.z = self.air_z
            unit.evo_hunter_grounded = None
            self.done = True


def apply_net(battle, unit):
    """Hunter_EV1_apply_net: the 3000 ms snare, and the pull of an air unit."""
    common.freeze(battle, unit, SNARE_BUFF, SNARE_MS)
    if unit.entity.air and getattr(unit, "evo_hunter_grounded", None) is None:
        grounding = Grounding(battle, unit)
        unit.evo_hunter_grounded = grounding
        common.effects(battle, CARD).append(grounding)


def _shoot(battle, hunter, target):
    net = Net(battle, hunter, target)
    common.effects(battle, CARD).append(net)
    hunter.evo_hunter.shots.append(net)
    return True


def step_hunter(battle, hunter):
    """One 50 ms step of the net attack (HunterNetAttack.Run.update)."""
    run = getattr(hunter, "evo_hunter", None)
    if run is None or not common.alive(hunter):
        return
    if _no_attack(hunter):
        return
    scaled = hunter._scale_attack_time(STEP)
    if scaled < 1:
        return
    step = scaled >> 1
    if run.target is not None and not common.alive(run.target):
        run.target = None
    if run.cast_ms >= 1:
        run.cast_ms = max(0, run.cast_ms - step)
        if run.cast_ms > 0:
            return
        if run.target is None:
            run.target = _find(battle, hunter)
            if run.target is None:
                return
        if _shoot(battle, hunter, run.target):
            run.cooldown_ms = COOLDOWN_MS
            run.target = None
        return
    if run.cooldown_ms >= 1:
        run.cooldown_ms = max(0, run.cooldown_ms - step)
        return
    if _targeting_on(hunter):
        load_time = hunter.config.load_time if hasattr(hunter.config, "load_time") else 0
        loaded = load_time - hunter.target.load_timer_ms
        if loaded <= FORBID_IF_ATTACKED_IN_MS:
            return
        hit_speed = hunter.config.hit_speed if hasattr(hunter.config, "hit_speed") else 0
        time = hunter.target.attack_timer_ms
        whole = 0 if hit_speed == 0 else int(time / hit_speed) * hit_speed
        if hit_speed + (whole - time) <= FORBID_IF_ATTACK_WITHIN_MS:
            return
    run.target = _find(battle, hunter)
    if run.target is None:
        return
    run.cast_ms = max(CAST_MS, 1)


def on_tick(battle):
    """Steps every evolved Hunter's net attack, then the nets and the pulls."""
    for unit in common.units_having(battle.units, "evo_hunter"):
        step_hunter(battle, unit)
    common.tick_effects(battle, CARD)


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_tick=on_tick)
