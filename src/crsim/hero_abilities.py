"""Hero abilities as effect functions.

Each ability is a plain function ``effect(battle, unit, now_ms)`` that runs when
the ability's [ABILITY.*] row fires its OnActivationAction (the command plus the
row's TriggerDelay). It returns a ``HeroRun`` when the ability lasts beyond that
moment, else None. A run is listed on the unit (``unit.hero_ability_runs``) and
``tick_all(battle)`` advances every listed run once per battle step; the engine
hook calls it after the unit pass, which is where
the real game runs a unit's action holder: after the unit's own movement
(measured on the scripted_ladder warp below).

``register_all(registry)`` plugs the effects into the ability registry that
src/crsim/abilities.py owns (``registry.register(row_name, effect_fn)``), keyed
by the [ABILITY.*] row name. The charge, elixir, cast and refund rules are that
module's; this module only owns what an ability does once it fires.

Real-game sources
-----------------
* Shipped rows: src/crsim/data/tables/csv_logic__characters__hero_form__*.toml
  (identical to src/crsim/data/hero_forms/*). Every number below names its row.
* The scripted_ladder recording (src/crsim/tests/data/replays/scripted_ladder.*):
  Hero Mega Minion id 5000006 warps on ticks 307-310 and back on 382-384, id
  5000075 on 1824-1827; its double spit takes 422 off the Mega Knight on 1829.
* Supercell's final August balance notes (2026-08-04, updated 08-26) and the
  Fandom wiki Heroes page (read 2026-12-01), as the development notes 2.4 lists.
* crforge @ 1f4243c4 for implementation detail only: battle/unit/WarpRun.java,
  battle/action/{MegaMinionHeroAbility,SetIndicatorOnTarget,Interval,Taunt,
  DoPushbackFromInstigator,Knockback,SetCharacterLevel,TimerQuest}.java.
"""

from .entity import has_flag
from .fixedmath import div_or_zero, guarded_sum_of_squares, normalize

TICK_MS = 50
ARENA_WIDTH = 18000  # 36 cells of 500 (battle.WIDTH * battle.CELL_UNITS)

RUNS_ATTR = "hero_ability_runs"


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------

def level_stat(unit, base, mode=1):
    """A row number scaled to the unit's level by the engine's own card curve."""
    from .battle import _rarity, _stat
    return _stat(base, unit.level, _rarity(unit.row), mode)


def alive(unit):
    return (unit is not None and not unit.dead and not unit.removed
            and unit.hp is not None and unit.hp.hit_points > 0)


def enemies(battle, unit):
    """Live enemy bodies with hit points, in battle (id) order."""
    for other in battle.units:
        if other.side != unit.side and alive(other):
            yield other


def is_tower(unit):
    return unit.kind in ("king", "princess")


def dist2(a, b):
    return guarded_sum_of_squares(a.entity.x - b.entity.x, a.entity.y - b.entity.y)


def in_circle(other, x, y, radius):
    from .combat import within_circle_shape
    return within_circle_shape(other.entity, x, y, radius)


def tag(unit, name, on=True):
    """Sets or clears a game tag on the unit now (this engine has no pass that
    promotes entity.pending_flags, so the live word is written as well)."""
    entity = unit.entity
    bit = getattr(entity.flag_bits, name.lower(), 0)
    if on:
        entity.flags |= bit
        entity.pending_flags |= bit
    else:
        entity.flags &= ~bit
        entity.pending_flags &= ~bit


def list_run(unit, run):
    runs = getattr(unit, RUNS_ATTR, None)
    if runs is None:
        runs = []
        setattr(unit, RUNS_ATTR, runs)
    runs.append(run)
    return run


def tick_all(battle, units=None):
    """Advances every listed run once; a finished run is dropped.

    Called once per battle step, after the unit pass. A run listed during this
    call (an effect fired from inside another run) first steps on the next call.
    ``units`` limits the look to those bodies (the ability system's hero bodies).
    """
    for unit in list(battle.units if units is None else units):
        runs = getattr(unit, RUNS_ATTR, None)
        if not runs:
            continue
        for run in list(runs):
            if run.done or not run.tick(battle):
                run.done = True
                runs.remove(run)


class HeroRun:
    """One lasting ability effect on one unit. ``tick`` returns False when done."""

    # RefundUntilDelivered rows (Valkyrie, Giant): the ability registry refunds
    # the cost if the unit leaves the battle while this is still False.
    delivered = True

    def __init__(self, unit):
        self.unit = unit
        self.done = False
        self.steps = 0

    def tick(self, battle):
        self.steps += 1
        if not alive(self.unit):
            return self.on_owner_gone(battle)
        return self.step(battle)

    def on_owner_gone(self, battle):
        return False

    def step(self, battle):  # pragma: no cover - overridden
        return False


# ---------------------------------------------------------------------------
# A. Hero Mega Minion "Wounding Warp" ([ABILITY.MegaMinion_Teleport_Ability])
# ---------------------------------------------------------------------------

# [ACTION.MegaMinion_hero_teleport_action] / [ACTION.MegaMinion_hero_return_action]
WARP_SPEED = 1500         # Speed: the top speed, units a step
WARP_ACCELERATION = 400   # Acceleration
# [ACTION.MegaMinion_hero_ability_action]
RETURN_DELAY_MS = 3500    # ReturnDelay
# [ACTION.MegaMinion_hero_start_actions]: the mark starts 1500 ms after the start
MARK_START_MS = 1500
# [ACTION.MegaMinion_hero_mark_target] DelayBeforeSearchForNextTarget
MARK_RESEARCH_MS = 1000
# [BUFF.MegaMinion_hero_Damage_Buff] via [ACTION.MegaMinion_hero_DamageBuff_Spawn]
DAMAGE_BUFF_MS = 500
# Real game: warp damage 399 at level 11 (Supercell final August balance changes
# 2026-08-04, "Warp damage 373 -> 399"; wiki warpdmg_11 = 399), so 156 base on
# the Common curve (x 2.56). The shipped row [EXT.MegaMinionSpit_DoubleDamage]
# still says 165 (422), which is what the crforge-made scripted_ladder
# recording shows; the real game is the benchmark (docs/REAL_ABILITIES.md 7).
DOUBLE_SPIT_DAMAGE = 156
# [ACTION.MegaMinion_hero_first_hit] ExecuteIfTrue target_in_range(1600)
FIRST_HIT_RANGE = 1600
# The recording lands the instant double spit two ticks after the arrival
# (arrival 310 -> Mega Knight -422 on 312 together with a Minion's 107;
# arrival 1827 -> -422 on 1829): the instant hit fires on the next step and
# the spit (MegaMinionSpit Speed 1000) lands on the one after.
FIRST_HIT_DELAY_STEPS = 2
# Measured: the hand-over sees the finished warp gone two steps after the
# arrival (crforge: a finished singleton run stays listed through the pass),
# so the return's first step is arrival + 2 + ReturnDelay/50 = arrival + 72
# (310 -> 382 in the recording).
WAIT_START_STEPS = 2


class WarpFlight:
    """crforge WarpRun.update, line for line: one flying warp to a point or a unit.

    The speed starts at 0. Each step, a followed target moves the destination;
    while the squared distance left exceeds the squared braking distance
    (``n*v - n*a*(n-1)/2`` with ``n`` the steps to stop) the speed grows by the
    acceleration up to the top, else it shrinks by it, not below 0. At speed 0,
    or with the destination nearer than one step, the unit is placed on the
    destination (the arrival); otherwise it moves one step of that length
    (``FixedMath.normalize``, truncating) toward it.
    """

    def __init__(self, dest_x, dest_y, target=None, top=WARP_SPEED,
                 acceleration=WARP_ACCELERATION):
        self.target = target
        self.dest_x = dest_x
        self.dest_y = dest_y
        self.top = top
        self.acceleration = acceleration
        self.speed = 0
        self.arrived = False

    def step(self, x, y):
        """One step from (x, y): returns (x, y, arrived)."""
        if self.target is not None:
            if alive(self.target):
                self.dest_x = self.target.entity.x
                self.dest_y = self.target.entity.y
            else:
                # A leave notice drops the target: fly on to the last destination.
                self.target = None
        acc = self.acceleration
        cur = self.speed
        vec = [self.dest_x - x, self.dest_y - y]
        left = guarded_sum_of_squares(vec[0], vec[1])
        steps = div_or_zero(cur + acc - 1, acc)
        brake = steps * cur - div_or_zero(steps * acc * (steps - 1), 2)
        brake = brake * brake
        if left > brake:
            nxt = cur + acc if cur + acc < self.top else self.top
        else:
            nxt = max(cur - acc, 0)
        self.speed = nxt
        if nxt == 0 or left < nxt * nxt:
            self.arrived = True
            return self.dest_x, self.dest_y, True
        normalize(vec, nxt)
        return x + vec[0], y + vec[1], False


def warp_tags_on(unit, on):
    """WarpRun raises these for the next step while the unit flies."""
    for name in ("NO_ATTACK", "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS",
                 "NO_DAMAGE", "UNTARGETABLE", "WARP"):
        tag(unit, name, on)


def mega_minion_target(battle, unit):
    """[TARGET_RESOLVER.MegaMinion_hero_target_resolver]: a Global shape, filter
    default_targets_no_towers, RESOLVER_STRATEGY_LOWEST_MAX_HP (maximum hit
    points plus maximum shield) then RESOLVER_STRATEGY_FURTHEST_TARGET; the
    first left in id order wins (SetIndicatorOnTarget's census).
    """
    candidates = [other for other in enemies(battle, unit)
                  if not is_tower(other) and other.entity.targetable
                  and not has_flag(other.entity, "UNTARGETABLE")]
    if not candidates:
        return None
    lowest = min(c.hp.maximum + c.hp.shield_maximum for c in candidates)
    candidates = [c for c in candidates
                  if c.hp.maximum + c.hp.shield_maximum == lowest]
    furthest = max(dist2(c, unit) for c in candidates)
    candidates = [c for c in candidates if dist2(c, unit) == furthest]
    return sorted(candidates, key=lambda c: c.id)[0]


class MegaMinionMark(HeroRun):
    """[ACTION.MegaMinion_hero_mark_target] (ActionSetIndicatorOnTarget).

    Starts MARK_START_MS after the hero's start. Without a target it searches on
    its first step, then whenever its counter (+50 a step without a target,
    reset to 0 by a pick) reaches DelayBeforeSearchForNextTarget; a target is
    kept until it leaves the battle (no range or validity test). With no target
    the hero carries ABILITY_DISABLED (``ability_disabled``). Stops once the
    hero has returned from its warp (``MegaMinion_has_returned``).
    """

    def __init__(self, unit, start_delay_ms=MARK_START_MS):
        super().__init__(unit)
        self.delay_ms = start_delay_ms
        self.target = None
        self.counter = -1
        self.has_returned = False

    @property
    def ability_disabled(self):
        return self.target is None

    def step(self, battle):
        if self.has_returned:
            return False
        if self.delay_ms > 0:
            self.delay_ms -= TICK_MS
            return True
        if self.target is not None and not alive(self.target):
            self.target = None
        if self.target is None and (self.counter == -1 or self.counter >= MARK_RESEARCH_MS):
            picked = mega_minion_target(battle, self.unit)
            if picked is not None:
                self.target = picked
                self.counter = 0
        if self.target is None:
            self.counter = max(self.counter, 0) + TICK_MS
        return True


def mega_minion_on_start(battle, unit):
    """The hero's OnStartingAction (MegaMinion_hero_start_actions): the mark."""
    return list_run(unit, MegaMinionMark(unit))


def find_run(unit, kind):
    for run in getattr(unit, RUNS_ATTR, None) or ():
        if isinstance(run, kind) and not run.done:
            return run
    return None


class WoundingWarp(HeroRun):
    """[ACTION.MegaMinion_hero_ability_action] (ActionMegaMinionHeroAbility) and
    its two warps: fly to the marked target, wait, fly back to the origin.
    """

    FLYING, WAITING, RETURNING = 1, 2, 3

    def __init__(self, unit, target, origin):
        super().__init__(unit)
        self.target = target
        self.origin = origin
        x, y = ((target.entity.x, target.entity.y) if target is not None
                else origin)
        self.flight = WarpFlight(x, y, target=target)
        self.state = self.FLYING
        self.arrival_step = None
        self.hit_step = None
        self.damage_buff_until_step = None
        self.first_hit_damage = None
        self.track = []

    def _fly(self, battle):
        e = self.unit.entity
        x, y, arrived = self.flight.step(e.x, e.y)
        e.x, e.y = x, y
        self.track.append((x, y))
        warp_tags_on(self.unit, not arrived)
        return arrived

    def step(self, battle):
        if self.hit_step is not None and self.steps == self.hit_step:
            self._first_hit(battle)
        if self.state == self.FLYING:
            if self._fly(battle):
                self.arrival_step = self.steps
                self._on_teleport(battle)
                self.state = self.WAITING
            return True
        if self.state == self.WAITING:
            if self.steps < self.arrival_step + WAIT_START_STEPS:
                return True
            target_gone = self.target is None or not alive(self.target)
            waited = (self.steps - self.arrival_step - WAIT_START_STEPS) * TICK_MS
            if target_gone or waited >= RETURN_DELAY_MS:
                self.flight = WarpFlight(self.origin[0], self.origin[1])
                self.state = self.RETURNING
                # The return is listed and stepped in the same pass.
                return self._return_step(battle)
            return True
        if self.state == self.RETURNING:
            return self._return_step(battle)
        return False

    def _return_step(self, battle):
        if self._fly(battle):
            mark = find_run(self.unit, MegaMinionMark)
            if mark is not None:
                mark.has_returned = True  # MegaMinion_hero_on_return
            return self.hit_step is not None and self.steps < self.hit_step
        return True

    def _on_teleport(self, battle):
        """[ACTION.MegaMinion_hero_on_teleport_group]: the 500 ms double-damage
        buff and, with the target within 1600, the instant hit.

        ForceKeepTargetAfterWarp: the unit's reference becomes the target.
        """
        self.damage_buff_until_step = self.steps + DAMAGE_BUFF_MS // TICK_MS
        target = self.target
        if target is None or not alive(target):
            return
        try:
            from .targeting import reference_setter_set
            reference_setter_set(self.unit.target, target.view)
        except Exception:  # an engine without the setter keeps its own target
            pass
        if dist2(self.unit, target) <= FIRST_HIT_RANGE * FIRST_HIT_RANGE:
            self.hit_step = self.steps + FIRST_HIT_DELAY_STEPS

    def _first_hit(self, battle):
        target = self.target
        if target is None or not alive(target):
            return
        damage = level_stat(self.unit, DOUBLE_SPIT_DAMAGE)
        self.first_hit_damage = damage
        e = self.unit.entity
        self.unit.hit_queries.deal_damage(target.view, damage, battle._new_id(),
                                          target.entity.x - e.x, target.entity.y - e.y)


def wounding_warp(battle, unit, now_ms=None):
    """The effect: warp at the marked target (or, with no mark listed, the
    resolver's pick now). Refused (None) with no target: ABILITY_DISABLED.
    """
    mark = find_run(unit, MegaMinionMark)
    target = mark.target if mark is not None else mega_minion_target(battle, unit)
    if target is None or not alive(target):
        return None
    origin = (unit.entity.x, unit.entity.y)
    return list_run(unit, WoundingWarp(unit, target, origin))


# ---------------------------------------------------------------------------
# D. Hero Valkyrie "Wild Whirlwind" ([ABILITY.ValkyrieHero_Ability])
# ---------------------------------------------------------------------------

# SpeedMultiplier is the share of normal speed, as the engine reads Rage's 135
# and as the Golden Knight's SpeedMultiplier 200 shows in the real game (Medium
# 60 -> Very Fast 120: 2.0x; wiki Dashing Dash table). So 200 is 2.0x and 250
# is 2.5x, not +200% / +250% (docs/REAL_ABILITIES.md item 5).
VALK_CHARGE_SPEED = 2.0        # [BUFF.ValkyrieHero_Charge] SpeedMultiplier 200
VALK_CHAIN_SPEED = 2.5         # [BUFF.ValkyrieHero_AttackChain] SpeedMultiplier 250
VALK_SEARCH_RADIUS = 5500      # [SHAPE.ValkyrieHero_Charge_Shape] Radius
VALK_INTERVAL_MS = 250         # [ACTION.ValkyrieHero_Spawn_AEO_Interval] Interval
VALK_MAX_SPIN_MS = 3500        # [VARIABLE.ValkyrieHero_Max_SpinDuration] DefaultValue
VALK_RADIUS = 2500             # [AEO.ValkyrieHero_AEO] Radius
VALK_DAMAGE = 38               # [AEO.ValkyrieHero_AEO] BaseDamage (level 11: 97)
VALK_TOWER_DAMAGE = 19         # TowerDamage (level 11: 48)
VALK_DAMAGE_REDUCTION = 15     # [BUFF.ValkyrieHero_Damage_Reduction_Buff]
VALK_NO_ATTACK_MS = 400        # [ACTION.ValkyrieHero_Apply_Forbid_Attack_After_Whirlwind]
FOREVER_MS = 99999             # the rows' SpawnTime 99999


def ground_enemy(unit):
    return not unit.entity.air


class WildWhirlwind(HeroRun):
    """Pending (+200% speed) until an enemy is within 5500, then the whirlwind:
    an AEO every 250 ms around her (97 / tower 48, enemy ground), +250% speed,
    15% damage reduction, until 3500 ms of spin; then 400 ms without attacks.

    The first AEO fires on the chain's first step (Interval's counter starts at
    0 and fires at or below 0). Delivered (RefundUntilDelivered) at the trigger.
    """

    PENDING, SPINNING, DONE = 0, 1, 2

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.delivered = False
        self.state = self.PENDING
        self.spin_ms = 0
        self.interval_counter = 0
        self.pulses = 0
        self.pulse_steps = []
        self.no_attack_until_ms = 0

    def step(self, battle):
        now = battle.time_ms
        unit = self.unit
        if self.state == self.PENDING:
            # SubActionsDelay 50: the charge buff is listed from the next step.
            unit.apply_status("ValkyrieHero_Charge", now + FOREVER_MS, VALK_CHARGE_SPEED)
            closest = None
            for other in enemies(battle, unit):
                if other.entity.air:
                    continue
                if in_circle(other, unit.entity.x, unit.entity.y, VALK_SEARCH_RADIUS):
                    if closest is None or dist2(other, unit) < dist2(closest, unit):
                        closest = other
            if closest is None:
                return True
            self.delivered = True  # ValkyrieHero_ability_delivered
            unit.damage_taken_percent = 100 - VALK_DAMAGE_REDUCTION
            unit.apply_status("ValkyrieHero_AttackChain", now + FOREVER_MS, VALK_CHAIN_SPEED)
            tag(unit, "NO_ATTACK", True)
            self.state = self.SPINNING
        if self.state == self.SPINNING:
            self.interval_counter -= TICK_MS * unit.spawn_rate_percent() // 100 \
                if hasattr(unit, "spawn_rate_percent") else TICK_MS
            if self.interval_counter <= 0:
                self.interval_counter += VALK_INTERVAL_MS
                self._pulse(battle)
                self.spin_ms += VALK_INTERVAL_MS  # ValkyrieHero_Update_Timer
            if self.spin_ms >= VALK_MAX_SPIN_MS:
                self._finish(battle)
                return False
            return True
        return False

    def _pulse(self, battle):
        unit = self.unit
        damage = level_stat(unit, VALK_DAMAGE)
        tower = level_stat(unit, VALK_TOWER_DAMAGE)
        battle.deal_area_damage(unit, unit.entity.x, unit.entity.y, VALK_RADIUS,
                                damage, tower, battle._new_id(), False, True)
        self.pulses += 1
        self.pulse_steps.append(self.steps)

    def _finish(self, battle):
        unit = self.unit
        now = battle.time_ms
        # AliveIfTrue spin < max: the charge, chain and reduction buffs end.
        for name in ("ValkyrieHero_Charge", "ValkyrieHero_AttackChain"):
            unit.status_buffs.pop(name, None)
        unit._refresh_status()
        unit.damage_taken_percent = 100
        tag(unit, "NO_ATTACK", False)
        self.no_attack_until_ms = now + VALK_NO_ATTACK_MS
        unit.no_attack_until_ms = self.no_attack_until_ms
        self.state = self.DONE


def wild_whirlwind(battle, unit, now_ms=None):
    return list_run(unit, WildWhirlwind(battle, unit))


def damage_after_reduction(unit, damage):
    """The damage a hit deals after the unit's DamageReduction buff."""
    percent = getattr(unit, "damage_taken_percent", 100)
    return damage * percent // 100


# ---------------------------------------------------------------------------
# C. Hero Knight "Triumphant Taunt" ([ABILITY.Knight_hero_Ability])
# ---------------------------------------------------------------------------

KNIGHT_SHIELD = 200            # [EXT.KnightHero] ShieldHitpoints (level 11: 512)
KNIGHT_TAUNT_RADIUS = 6500     # [AEO.Knight_hero_TauntAEO] Radius
KNIGHT_TAUNT_AEO_MS = 1100     # LifeDuration, FollowBehaviour FollowParent
KNIGHT_TAUNT_MS = 4000         # [ACTION.Knight_hero_ApplyTaunt] ValidDuration / CrownTowerDuration
KNIGHT_SELF_BUFF_MS = 5000     # [ACTION.Knight_hero_ApplySelfBuff] SpawnTime


def knight_on_start(battle, unit):
    """[ACTION.Knight_hero_SetShieldZero]: the hero starts with an empty shield."""
    if unit.hp is not None:
        unit.hp.shield = 0


def can_attack(attacker, victim):
    cfg = attacker.config
    if victim.entity.air:
        return bool(getattr(cfg, "attacks_air", False))
    return bool(getattr(cfg, "attacks_ground", True))


class TriumphantTaunt(HeroRun):
    """The taunt area: r 6500 around the Knight for 1100 ms, each enemy once
    (OneHitPerTarget). A taunted unit's reference is forced onto the Knight for
    4000 ms (crown towers too, CrownTowerDuration 4000), while it can attack him.
    """

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.aeo_steps_left = KNIGHT_TAUNT_AEO_MS // TICK_MS
        self.taunted = {}   # unit id -> (unit, until_ms)
        self.self_buff_until_ms = battle.time_ms + KNIGHT_SELF_BUFF_MS
        self._sweep(battle)

    def _sweep(self, battle):
        knight = self.unit
        for other in enemies(battle, knight):
            if other.id in self.taunted:
                continue
            if not in_circle(other, knight.entity.x, knight.entity.y, KNIGHT_TAUNT_RADIUS):
                continue
            if has_flag(other.entity, "WARP"):  # ExecuteIfTrue !WARP
                continue
            if not can_attack(other, knight):
                continue
            self.taunted[other.id] = (other, battle.time_ms + KNIGHT_TAUNT_MS)
            other.taunted_by = (knight.id, battle.time_ms + KNIGHT_TAUNT_MS)
            self._force(other)

    def _force(self, other):
        from .targeting import reference_setter_set
        if other.target.reference is not self.unit.view:
            reference_setter_set(other.target, self.unit.view)

    def on_owner_gone(self, battle):
        for other, _ in self.taunted.values():
            other.taunted_by = None
        return False

    def step(self, battle):
        now = battle.time_ms
        if self.aeo_steps_left > 0:
            self.aeo_steps_left -= 1
            if self.aeo_steps_left > 0:
                self._sweep(battle)
        for key, (other, until) in list(self.taunted.items()):
            if not alive(other) or now >= until:
                other.taunted_by = None
                del self.taunted[key]
                continue
            self._force(other)
        return bool(self.taunted) or self.aeo_steps_left > 0


def triumphant_taunt(battle, unit, now_ms=None):
    """ActionSetShield 100% (512 at level 11), the self buff and the taunt area."""
    if unit.hp is not None:
        maximum = unit.hp.shield_maximum or level_stat(unit, KNIGHT_SHIELD, 2)
        unit.hp.shield_maximum = maximum
        unit.hp.shield = maximum
    return list_run(unit, TriumphantTaunt(battle, unit))


# ---------------------------------------------------------------------------
# Hero Musketeer "Trusty Turret" ([ABILITY.Musketeer_hero_Ability])
# ---------------------------------------------------------------------------

TURRET_ROW = "MusketeerTurret"   # [BUILDING.MusketeerTurret] Hitpoints 600 (1536), LifeTime 10000
# Real game: "a turret 3 tiles forward of the Musketeer" (wiki). The row's
# [ACTION.Musketeer_hero_SpawnDummyBuilding] RelativeY 5 is in tiles-like units,
# not game units (5 game units put it on her feet); the wiki's 3 tiles is taken
# (docs/REAL_ABILITIES.md item 6; RelativeY 5 as half-tiles also gives ~3).
TURRET_OFFSET_Y = 1500
TURRET_DEPLOY_MS = 1000          # [BUILDING.MusketeerTurret] DeployTime, UseDeploy
KNOCKBACK_DAMAGE = 80            # [PROJECTILE.MusketeerTurret_KnockBack] Damage (204)
KNOCKBACK_RADIUS = 2000          # Radius
KNOCKBACK_PUSH = 1000            # Pushback


def trusty_turret(battle, unit, now_ms=None):
    """Spawns MusketeerTurret just in front of the Musketeer (RelativeY 5 toward
    the enemy) with its 1000 ms deploy, and the turret's starting knockback:
    80 base damage to enemy ground units within 2000, pushed 1000 away.

    The rows place a dummy building whose OnStartingAction spawns the turret,
    whose OnStartingAction spawns the knockback; both are read as firing as the
    body is made, so all three happen at the trigger (confidence: medium).
    """
    from .battle import ALL_CARDS
    if TURRET_ROW not in ALL_CARDS:
        return None
    direction = 1 if unit.side == 0 else -1
    x = unit.entity.x
    y = unit.entity.y + TURRET_OFFSET_Y * direction
    before = {u.id for u in battle.units}
    battle._spawn(unit.side, TURRET_ROW, x, y, level=unit.level, deploy_ms=TURRET_DEPLOY_MS)
    turret = next((u for u in battle.units if u.id not in before and u.row == TURRET_ROW), None)
    damage = level_stat(unit, KNOCKBACK_DAMAGE)
    victims = [o for o in enemies(battle, unit) if ground_enemy(o)
               and in_circle(o, x, y, KNOCKBACK_RADIUS)]
    battle.deal_area_damage(turret or unit, x, y, KNOCKBACK_RADIUS, damage, damage,
                            battle._new_id(), False, True)
    for other in victims:
        if alive(other):
            battle._push_unit(other, x, y, KNOCKBACK_PUSH)
    unit.hero_turret = turret
    return None


# ---------------------------------------------------------------------------
# Hero Giant "Heroic Hurl" ([ABILITY.GiantHero_Ability])
# ---------------------------------------------------------------------------

GIANT_REACH = 2500              # [SHAPE.GiantHero_Slap_Shape] Radius
GIANT_PUSH = 23000              # [ACTION.GiantHero_Slap_Pushback] PushbackStrength
GIANT_PUSH_DELAY_MS = 400       # PushbackDelay
GIANT_STOP_MS = 800             # [ACTION.GiantHero_Slap_Stop_Moving_And_Attacking]
GIANT_FLIGHT_MS = 1500          # [ACTION.GiantHero_Slap_Knockback] Duration
GIANT_STUN_MS = 2000            # [ACTION.GiantHero_Slap_Apply_Stun] SpawnTime
GIANT_LANDING_RADIUS = 1000     # [SHAPE.GiantHero_LandingAEO_Shape] Radius
GIANT_LANDING_DAMAGE = 53       # [AEO.GiantHero_LandingAEO] BaseDamage (level 11: 135)
GIANT_RETRY_MS = 400            # [ACTION.GiantHero_Reenable_Ability] SubActionsDelay


class HeroicHurl(HeroRun):
    """Waits for an enemy character (not a building or tower) within 2500, takes
    the one with the highest current HP plus shield, stops the Giant 800 ms,
    and after 400 ms throws it 23000 across the arena width, away from the
    Giant's half (ToHorizontalCenterFromInstigator), clamped into the arena.
    The thrown unit flies 1500 ms, is stunned 2000 ms, and its landing makes a
    r 1000 area of 53 base damage (the Giant's side, ground filter).
    A refused push (NO_PUSHBACK) re-arms the search 400 ms later.
    """

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.delivered = False
        self.victim = None
        self.push_step = None
        self.land_step = None
        self.retry_step = None
        self.landed_at = None

    def _pick(self, battle):
        giant = self.unit
        best = None
        for other in enemies(battle, giant):
            if is_tower(other) or other.entity.building:
                continue
            if not in_circle(other, giant.entity.x, giant.entity.y, GIANT_REACH):
                continue
            score = other.hp.hit_points + other.hp.shield
            if best is None or score > best[0]:
                best = (score, other)
        return best[1] if best else None

    def on_owner_gone(self, battle):
        # AbortIfInstigatorDies = false: a throw already started lands.
        if self.land_step is not None:
            return self._land_if_due(battle)
        return False

    def step(self, battle):
        giant = self.unit
        if self.retry_step is not None:
            if self.steps < self.retry_step:
                return True
            self.retry_step = None
        if self.victim is None:
            victim = self._pick(battle)
            if victim is None:
                return True
            self.victim = victim
            self.delivered = True  # GiantHero_ability_delivered
            giant.no_move_until_ms = battle.time_ms + GIANT_STOP_MS
            giant.no_attack_until_ms = battle.time_ms + GIANT_STOP_MS
            self.push_step = self.steps + GIANT_PUSH_DELAY_MS // TICK_MS
            return True
        if self.land_step is None:
            if self.steps < self.push_step:
                return True
            return self._push(battle)
        return self._land_if_due(battle)

    def _push(self, battle):
        victim = self.victim
        if (not alive(victim) or has_flag(victim.entity, "NO_PUSHBACK")
                or has_flag(victim.entity, "UNTARGETABLE")):
            self.victim = None
            self.retry_step = self.steps + GIANT_RETRY_MS // TICK_MS
            return True
        giant_left = self.unit.entity.x < ARENA_WIDTH // 2
        r = victim.entity.collision_radius
        x = victim.entity.x + (GIANT_PUSH if giant_left else -GIANT_PUSH)
        victim.entity.x = max(r, min(ARENA_WIDTH - r, x))
        victim.stun_until_ms = max(victim.stun_until_ms, battle.time_ms + GIANT_STUN_MS)
        victim.hurled_until_ms = battle.time_ms + GIANT_FLIGHT_MS
        self.land_step = self.steps + GIANT_FLIGHT_MS // TICK_MS
        return True

    def _land_if_due(self, battle):
        if self.steps < self.land_step:
            return True
        victim = self.victim
        x, y = victim.entity.x, victim.entity.y
        self.landed_at = (x, y)
        damage = level_stat(self.unit, GIANT_LANDING_DAMAGE)
        battle.deal_area_damage(self.unit, x, y, GIANT_LANDING_RADIUS, damage, damage,
                                battle._new_id(), False, True)
        return False


def heroic_hurl(battle, unit, now_ms=None):
    return list_run(unit, HeroicHurl(battle, unit))


# ---------------------------------------------------------------------------
# Hero Mini P.E.K.K.A "Breakfast Boost" ([ABILITY.MiniPekkHeroAbility])
# ---------------------------------------------------------------------------

PANCAKE_INTERVAL_MS = 22000     # [ACTION.MiniPekkaHero_run_timer_continuous] Intervals
PANCAKE_HIT_BONUS_MS = 8000     # AmountToIncreaseOnUpgradeBarList (a step with a hit tag)
PANCAKE_START_DELAY_MS = 1000   # StartTimerDelay
PANCAKE_MAX = 3                 # MaxResets
LEVEL_UP_BY_STACKS = (1, 2, 3, 5)   # [ACTION.MiniPekka_hero_select_level]
HEAL_PERCENT = 30               # [VARIABLE.MiniPekka_hero_heal_percent] DefaultValue
HIT_TAG_MS = 50                 # [ACTION.MiniPekka_hero_attack_spawn_tag] SpawnTime


class PancakeTimer(HeroRun):
    """ActionMiniPekkaHeroQuest (crforge TimerQuest): after a 1000 ms start
    delay, +50 progress a step, or +8000 on a step while the hit tag (50 ms
    after each hit) holds; at 22000 one pancake (max 3) and the interval is
    taken off. Stops once the ability is cast.
    """

    def __init__(self, unit):
        super().__init__(unit)
        self.delay_ms = PANCAKE_START_DELAY_MS
        self.progress = 0
        self.stacks = 0
        self.hit_tag_steps = 0
        self.stopped = False

    def note_hit(self):
        """OnHitTargetAction -> MiniPekkaHero_buff_for_tag (UNIT_CUSTOM_TAG_1, 50 ms)."""
        self.hit_tag_steps = HIT_TAG_MS // TICK_MS

    def step(self, battle):
        if self.stopped:
            return False
        if self.delay_ms >= 1:
            self.delay_ms -= TICK_MS
            return True
        if self.stacks >= PANCAKE_MAX:
            return True
        if self.hit_tag_steps > 0:
            self.progress += PANCAKE_HIT_BONUS_MS
            self.hit_tag_steps -= 1
        else:
            self.progress += TICK_MS
        if self.progress >= PANCAKE_INTERVAL_MS:
            self.stacks = min(PANCAKE_MAX, self.stacks + 1)
            self.progress -= PANCAKE_INTERVAL_MS
        return True


def mini_pekka_on_start(battle, unit):
    return list_run(unit, PancakeTimer(unit))


def mini_pekka_on_hit(battle, unit, now_ms=None):
    timer = find_run(unit, PancakeTimer)
    if timer is not None:
        timer.note_hit()


def set_unit_level(unit, level):
    """crforge CharacterEntity.changeLevel: the maximum and damage of the new
    level, the hit points keeping their share of the maximum.
    """
    from .battle import ALL_CARDS, CARDS, _rarity, _stat
    data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
    rarity = _rarity(unit.row)
    unit.level = level
    if unit.hp is not None and data.get("hitpoints"):
        old_max = unit.hp.maximum
        new_max = _stat(data["hitpoints"], level, rarity, 2)
        unit.hp.hit_points = unit.hp.hit_points * new_max // old_max
        unit.hp.maximum = new_max
        unit.view.hit_points = new_max
    if data.get("damage"):
        unit.damage = _stat(data["damage"], level, rarity, 1)


def breakfast_boost(battle, unit, now_ms=None):
    """Level +1/+2/+3/+5 for 0/1/2/3 pancakes, then a heal of 30% of the
    missing hit points ((max_hp - hp) * 30 / 100), and the timer stops.
    """
    timer = find_run(unit, PancakeTimer)
    stacks = timer.stacks if timer is not None else 0
    set_unit_level(unit, unit.level + LEVEL_UP_BY_STACKS[min(stacks, PANCAKE_MAX)])
    if unit.hp is not None:
        heal = (unit.hp.maximum - unit.hp.hit_points) * HEAL_PERCENT // 100
        unit.hp.hit_points = min(unit.hp.maximum, unit.hp.hit_points + heal)
    if timer is not None:
        timer.stopped = True
    return None


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------

# [ABILITY.*] row -> (hero character row, effect, on-start hook or None)
ABILITIES = {
    "MegaMinion_Teleport_Ability": ("MegaMinionHero", wounding_warp, mega_minion_on_start),
    "ValkyrieHero_Ability": ("ValkyrieHero", wild_whirlwind, None),
    "Knight_hero_Ability": ("KnightHero", triumphant_taunt, knight_on_start),
    "Musketeer_hero_Ability": ("MusketeerHero", trusty_turret, None),
    "GiantHero_Ability": ("GiantHero", heroic_hurl, None),
    "MiniPekkHeroAbility": ("MiniPekkaHero", breakfast_boost, mini_pekka_on_start),
}

EFFECTS_BY_HERO_ROW = {hero: effect for hero, effect, _ in ABILITIES.values()}
ON_START_BY_HERO_ROW = {hero: start for hero, _, start in ABILITIES.values() if start}


def register_all(registry, by="ability"):
    """Plugs every effect in: ``registry.register(row_name, effect_fn)``.

    ``by="ability"`` keys by the [ABILITY.*] row name, ``by="hero"`` by the
    hero character row. A plain dict is filled the same way.
    """
    for ability_row, (hero_row, effect, _) in ABILITIES.items():
        key = ability_row if by == "ability" else hero_row
        if hasattr(registry, "register"):
            registry.register(key, effect)
        else:
            registry[key] = effect
    return registry


def on_unit_start(battle, unit):
    """The hero's OnStartingAction runs (the mark, the shield reset, the timer)."""
    start = ON_START_BY_HERO_ROW.get(unit.row)
    if start is not None:
        return start(battle, unit)
    return None


# ---------------------------------------------------------------------------
# The shared ability system (abilities.py): every hero ability pays its row's
# ManaCost and has its row's MaxCharges (1 on every hero row: single-use since
# Supercell's final August balance changes, 2026-08-04).
# ---------------------------------------------------------------------------

# Nine hero effects and the Ice Golemite's Snowstorm live in
# hero_abilities_more, which registers them itself. This module used to register
# the same rows first (no-op placeholders and a single Ice Golemite pulse), so an
# import-order change would have switched them back.
# GoblinHero and TombstoneHero: their ability sits on a body the hero makes
# later (GoblinHero_Flag_Building, TombstoneHero_Monster_Passive), which
# hero_abilities_more follows.


def _mega_minion_can_activate(battle, unit):
    """ABILITY_DISABLED while the mark holds no target (MegaMinionMark)."""
    mark = find_run(unit, MegaMinionMark)
    target = mark.target if mark is not None else mega_minion_target(battle, unit)
    return target is not None and alive(target)


CAN_ACTIVATE = {
    "MegaMinion_Teleport_Ability": _mega_minion_can_activate,
}


def _queue_effect(effect):
    """The system's trigger: the effect runs at the end of that step, after the
    unit pass (the recorded warp's first step is the step after the trigger)."""
    def on_trigger(ctx):
        due = getattr(ctx.system, "hero_due", None)
        if due is None:
            due = ctx.system.hero_due = []
        due.append((ctx, effect))
    return on_trigger


def _hero_bodies(system):
    bodies = getattr(system, "hero_bodies", None)
    if bodies is None:
        bodies = system.hero_bodies = []
    return bodies


def _on_new_hero(system, unit):
    if not getattr(unit, "hero_form", False):
        return
    _hero_bodies(system).append(unit)
    on_unit_start(system.battle, unit)


def _after_units(system):
    """Advances the hero runs, then fires the hero effects due this step, then
    reports deliveries of RefundUntilDelivered rows (Valkyrie, Giant, ...)."""
    battle = system.battle
    bodies = _hero_bodies(system)
    if bodies:
        tick_all(battle, bodies)
        bodies[:] = [u for u in bodies
                     if not (u.dead or u.removed) or getattr(u, RUNS_ATTR, None)]
    due = getattr(system, "hero_due", None)
    pending = getattr(system, "hero_undelivered", None)
    if due:
        system.hero_due = []
        for ctx, effect in due:
            run = effect(battle, ctx.unit, battle.time_ms) if alive(ctx.unit) else None
            if not ctx.ability.refund_until_delivered:
                continue
            if run is None or getattr(run, "delivered", True):
                ctx.deliver()
            else:
                if pending is None:
                    pending = system.hero_undelivered = []
                pending.append((ctx, run))
    if pending:
        for ctx, run in list(pending):
            if run.delivered:
                ctx.deliver()
                pending.remove((ctx, run))
            elif run.done or not alive(ctx.unit):
                pending.remove((ctx, run))


def register_with_system():
    """Registers every hero ability row with abilities.py (the cost, the single
    charge, the cast and the refunds are that module's)."""
    from . import abilities
    for row, (_, effect, _) in ABILITIES.items():
        abilities.register(row, _queue_effect(effect), CAN_ACTIVATE.get(row))
    abilities.on_new_unit(_on_new_hero)
    abilities.after_units(_after_units)


register_with_system()
