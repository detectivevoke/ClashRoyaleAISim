"""The twelve hero abilities hero_abilities.py does not cover, on the ability system.

Heroes: Ice Golem, Ice Wizard, Electro Wizard, Berserker, Wizard, Balloon,
Barbarian Barrel, Bowler, Dark Prince, Magic Archer, Tombstone and Goblins.

Every effect registers through ``abilities.register(row, on_trigger,
can_activate)`` at import, keyed by the hero's shipped ``[ABILITY.*]`` row, so
the elixir, the single charge, the cast and the refund rules are
``abilities.py``'s. This module only owns what an ability does once its
TriggerDelay fires, and the few hero bodies whose ability button is not on the
card's own body (the Tombstone's monster, the Goblins' banner).

Lasting effects are runs: objects with ``step(battle)`` returning False when
done, advanced once a battle step by an ``abilities.on_tick`` listener (after
the step's due actions). A run is held on the AbilitySystem, so it survives its
unit's death when the row says StayAfterParentDies.

Sources, by authority:
* Supercell notes: final August balance changes 2026 (AUG, 2026-08-04/26) and
  October balance changes 2026 (OCT, 2026-10-06/19).
* clashroyale.fandom.com hero pages (WIKI), read 2026-12-01.
* The live 16.635.8 rows, src/crsim/data/tables/
  csv_logic__characters__hero_form__*.toml (ROW). Every constant names its row.
Where the wiki or the notes give a level-11 number that the row's base does not
produce, the real number wins and is scaled to other levels by the Common curve
(``_real``); the row's base is kept beside it.

Level 11 numbers this module plays (tests: test_hero_abilities_more.py):
  Ice Golem       3 blasts of 69 (tower 5), r 4 tiles, -30% for 2 s       (AUG, WIKI)
  Ice Wizard      cube 266 HP, freeze 46 (tower 38) r 2.5 tiles, then -30% 2 s (OCT)
  Electro Wizard  3 s surge: 128 a hit, 3.6x hit speed; no recovery       (OCT 10-19)
  Berserker       bear 3.5 s: 167 a hit, 3x hit speed, 1.5x speed, unkillable (AUG)
  Wizard          3.5 s flight, 1.5x speed; airborne bolt 261 + 43 r 4 tiles (WIKI)
  Balloon         Skeletrooper 473 HP onto the closest ground enemy in 6.5 tiles,
                  landing 263 (tower 27) r 2 tiles                        (WIKI, ROW)
  Barb Barrel     re-roll 3 tiles: 116 (tower 58), heals 50% of missing HP (WIKI)
  Bowler          rooted 7.3 s; 3 siege shots 508 (tower 254) r 2 tiles, 11.5 tiles (WIKI)
  Dark Prince     rhino 1356 HP; dismount blast 307 r 3 tiles, no tower damage (WIKI)
  Magic Archer    3.5 tiles back, decoy 271 HP 7 s, triple shot 48 each   (WIKI)
  Tombstone       Tomb Queen 4224 HP, 422 a hit, 7-tile sight             (AUG)
  Goblins         banner 5 s; 2 goblins (202 HP) with a 1 s deploy        (AUG, WIKI)
"""

from . import abilities
from . import state as S
# hero_abilities registers its own rows and listeners at import; it registers
# none of this module's rows.
from . import hero_abilities  # noqa: F401
from .champion_abilities import (_buff, _forward, _hit, _relocate, _reset_target,
                                 _set_invisible, _stat)

TICK_MS = 50
ARENA_WIDTH = 18000
ARENA_HEIGHT = 32000
RUNS_ATTR = "hero_more_runs"


# ---------------------------------------------------------------------------
# shared helpers
# ---------------------------------------------------------------------------

def _real(value_at_11, level):
    """A real-game level-11 number at ``level`` by the Common card curve."""
    if level == 11:
        return value_at_11
    return value_at_11 * _stat(100000, level) // _stat(100000, 11)


def alive(unit):
    return (unit is not None and not unit.dead and not unit.removed
            and unit.hp is not None and unit.hp.hit_points > 0)


def is_tower(unit):
    return unit.kind in ("king", "princess")


def enemies(battle, side):
    for other in battle.units:
        if other.side != side and alive(other):
            yield other


def within(unit, x, y, radius):
    from .combat import within_circle_shape
    return within_circle_shape(unit.entity, x, y, radius)


def dist2(ax, ay, bx, by):
    return (ax - bx) * (ax - bx) + (ay - by) * (ay - by)


def tag(unit, name, on=True):
    """Sets or clears a game tag now (live and pending words)."""
    entity = unit.entity
    bit = getattr(entity.flag_bits, name.lower(), 0)
    if on:
        entity.flags |= bit
        entity.pending_flags |= bit
    else:
        entity.flags &= ~bit
        entity.pending_flags &= ~bit


def targetable(unit):
    from .entity import has_flag
    return not has_flag(unit.entity, "UNTARGETABLE") and getattr(unit.entity, "targetable", 1)


def spawn(battle, side, row, x, y, level=11, deploy_ms=None):
    """Makes one body of ``row`` at a point; returns it (None when nothing was made)."""
    before = {u.id for u in battle.units}
    x = max(250, min(ARENA_WIDTH - 250, x))
    y = max(250, min(ARENA_HEIGHT - 250, y))
    battle._spawn(side, row, x, y, level=level, deploy_ms=deploy_ms)
    made = [u for u in battle.units if u.id not in before]
    system = getattr(battle, "abilities", None)
    if system is not None:
        system.dirty = True
    for unit in made:
        if unit.row == row:
            return unit
    return made[-1] if made else None


def area(battle, attacker, x, y, radius, damage, tower_damage, air=True, ground=True):
    """One area hit; returns the units it reached."""
    outcome = battle.deal_area_damage(attacker, x, y, radius, damage, tower_damage,
                                      battle._new_id(), air, ground)
    hit = []
    if outcome is not None:
        for victim in outcome.victims:
            unit = battle.view_unit(victim)
            if unit is not None:
                hit.append(unit)
    return hit


def remove_quietly(unit):
    """Takes a body off the board without its death actions (data change)."""
    unit.dead = True
    if unit.hp is not None:
        unit.hp.hit_points = 0


class Run:
    """A lasting effect. ``step`` answers False once done."""

    def __init__(self, unit):
        self.unit = unit
        self.done = False

    def step(self, battle):  # pragma: no cover - overridden
        return False


def add_run(battle, run):
    system = battle.abilities
    runs = getattr(system, RUNS_ATTR, None)
    if runs is None:
        runs = []
        setattr(system, RUNS_ATTR, runs)
    runs.append(run)
    return run


def runs_of(battle, kind=None, unit=None):
    runs = getattr(getattr(battle, "abilities", None), RUNS_ATTR, None) or []
    return [r for r in runs if (kind is None or isinstance(r, kind))
            and (unit is None or r.unit is unit) and not r.done]


@abilities.on_tick
def _tick_runs(system):
    runs = getattr(system, RUNS_ATTR, None)
    if runs:
        battle = system.battle
        for run in list(runs):
            if run.done or not run.step(battle):
                run.done = True
                if run in runs:
                    runs.remove(run)


# ---------------------------------------------------------------------------
# Ice Golem: Snowstorm ([ABILITY.IceGolemiteHero_Ability] 2 elixir, cast 0,
# trigger 0, RefundWindow 50)
# ---------------------------------------------------------------------------

IG_RADIUS = 4000           # [SHAPE.IceGolemiteHero_AEO_Shape] Radius
IG_LIFE_MS = 3000          # [AEO.IceGolemiteHero_Damage_AEO] LifeDuration
IG_HIT_MS = 1500           # HitSpeed: blasts at 0, 1500, 3000 ms (3, WIKI "3 waves")
IG_DAMAGE = 27             # [DAMAGE_TYPE.IceGolemiteHero_AEO_Damage] BaseDamage (69, AUG)
IG_TOWER_DAMAGE = 2        # TowerDamage (5)
IG_SLOW = -30              # [BUFF.IceGolemiteHero_Slow_Buff_Base] Speed/HitSpeed -30
IG_SLOW_MS = 2000          # [ACTION.IceGolemiteHero_Select_Slow_Buff] SpawnTime
IG_SLOW_NAME = "IceGolemiteHero_Slow"


class Snowstorm(Run):
    """Two areas that follow the golem (FollowParent) and outlive him
    (StayAfterParentDies): a damage blast every 1500 ms over 3000 ms (the
    lifetime's last step included, 3 blasts), and a slow that every 50 ms gives
    the enemies inside -30% speed and hit speed for 2 s. AUG: the old third
    blast froze; now it slows like the others."""

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.start = battle.time_ms
        self.x, self.y = unit.entity.x, unit.entity.y
        self.blasts = 0
        self.side = unit.side
        self.level = unit.level

    def step(self, battle):
        if alive(self.unit):
            self.x, self.y = self.unit.entity.x, self.unit.entity.y
        age = battle.time_ms - self.start
        if age > IG_LIFE_MS:
            return False
        if age >= self.blasts * IG_HIT_MS:
            self.blasts += 1
            area(battle, self.unit, self.x, self.y, IG_RADIUS, _stat(IG_DAMAGE, self.level),
                 _stat(IG_TOWER_DAMAGE, self.level))
        multiplier = _buff(IG_SLOW)
        for other in enemies(battle, self.side):
            if within(other, self.x, self.y, IG_RADIUS):
                other.apply_status(IG_SLOW_NAME, battle.time_ms + IG_SLOW_MS,
                                   multiplier, multiplier)
        return True


def _ice_golem(ctx):
    add_run(ctx.battle, Snowstorm(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Ice Wizard: Frozen Cube ([ABILITY.IceWizardHero_ability] 2 elixir, cast 0,
# trigger 0, RefundUntilDelivered)
# ---------------------------------------------------------------------------

IW_CUBE = "IceWizardHero_IceCube"   # Hitpoints 104 (266), LifeTime 5000, DeployTime 1000
IW_CUBE_LIFE_MS = 5000              # [ACTION.IceWizardHero_cube_lifetime_timer] Interval
IW_FREEZE_RADIUS = 2500             # [AEO.IceWizardHero_FreezeAeo] Radius
IW_FREEZE_DAMAGE = 18               # BaseDamage (46 at 11; OCT "89 -> 46")
IW_FREEZE_TOWER = 15                # TowerDamage (38)
IW_EMPTY_KILL_MS = 2000             # [ACTION.IceWizardHero_cube_wait_to_kill] delay
IW_SLOW = -30                       # [BUFF.IceWizardHero_SlowBuff]
IW_SLOW_MS = 2000                   # [ACTION.IceWizardHero_spawn_slow_buff] SpawnTime
IW_AHEAD = 1000                     # PosY + (radius + 1000) * team_y_direction
IW_SPAWN_DELAY_MS = 150             # 100 (ability_actions) + 50 (the dummy AEO's life)
IW_CHILL_BUFFS = ("IceWizardSlowDown", "IceWizardHeroSlow", "IceWizardHeroCold",
                  "IceWizardCold")


def _chilled(unit):
    """FILTER.IceWizardHero_resolver_filter: buffed by the hero's cold or slow.
    The engine keys every Ice Wizard slow by IceWizardSlowDown, so a regular
    Ice Wizard's chill also counts here (the closest the status table allows)."""
    now = unit.battle.time_ms
    for key, entry in unit.status_buffs.items():
        name = key[0] if isinstance(key, tuple) else key
        if entry[0] > now and str(name) in IW_CHILL_BUFFS:
            return True
    return False


def _iw_target(battle, wizard):
    """IceWizardHero_target_resolver: the closest chilled enemy character (Global)."""
    best = None
    for other in enemies(battle, wizard.side):
        if other.kind != "troop" or not targetable(other) or not _chilled(other):
            continue
        d = dist2(other.entity.x, other.entity.y, wizard.entity.x, wizard.entity.y)
        if best is None or d < best[0]:
            best = (d, other)
    return None if best is None else best[1]


class FrozenCube(Run):
    """The cube's freeze: every enemy in r 2500 when it lands takes 46 and is
    frozen while the cube stands (ControlledByParent); when the cube goes (5 s,
    or 2 s after nothing frozen is left) each one gets -30% for 2 s."""

    def __init__(self, battle, cube, side, level):
        super().__init__(cube)
        self.side = side
        self.start = battle.time_ms
        self.frozen = []
        self.empty_since = None
        x, y = cube.entity.x, cube.entity.y
        hit = area(battle, cube, x, y, IW_FREEZE_RADIUS, _stat(IW_FREEZE_DAMAGE, level),
                   _stat(IW_FREEZE_TOWER, level), True, True)
        for other in hit:
            if other.side != side and alive(other):
                self.frozen.append(other)
        self._hold(battle)

    def _hold(self, battle):
        for other in self.frozen:
            if alive(other):
                other.stun_until_ms = max(other.stun_until_ms, battle.time_ms + TICK_MS)

    def _release(self, battle):
        multiplier = _buff(IW_SLOW)
        for other in self.frozen:
            if alive(other):
                other.stun_until_ms = min(other.stun_until_ms, battle.time_ms)
                other.apply_status("IceWizardHero_SlowBuff", battle.time_ms + IW_SLOW_MS,
                                   multiplier, multiplier)
        self.frozen = []

    def step(self, battle):
        cube = self.unit
        now = battle.time_ms
        if alive(cube) and now - self.start >= IW_CUBE_LIFE_MS:
            cube.hp.hit_points = 0
        if not alive(cube):
            self._release(battle)
            return False
        self.frozen = [o for o in self.frozen if alive(o)]
        if not self.frozen:
            if self.empty_since is None:
                self.empty_since = now
            elif now - self.empty_since >= IW_EMPTY_KILL_MS:
                cube.hp.hit_points = 0
        self._hold(battle)
        return True


def _iw_drop_cube(battle, side, level, target):
    """Places the cube (radius + 1000) ahead of the target in the target's own
    direction of travel, adjacent when that point is off the board."""
    radius = target.entity.collision_radius
    direction = _forward(target.side)
    x = target.entity.x
    y = target.entity.y + (radius + IW_AHEAD) * direction
    if not (0 < y < ARENA_HEIGHT) or battle.grid.water(x // 500, y // 500):
        y = target.entity.y + radius * direction
    cube = spawn(battle, side, IW_CUBE, x, y, level=level)
    if cube is not None:
        add_run(battle, FrozenCube(battle, cube, side, level))
    return cube


class CubePending(Run):
    """ABILITY_PENDING until a chilled enemy exists, then the cube 150 ms later.
    If the wizard dies while pending, the cube still drops on the closest
    chilled enemy (OnDeathAction) and the ability counts as delivered."""

    def __init__(self, ctx):
        super().__init__(ctx.unit)
        self.ctx = ctx
        self.target = None
        self.drop_at = None
        self.side = ctx.unit.side
        self.level = ctx.unit.level
        ctx.set_pending(True)

    def finish(self, battle):
        target = self.target if alive(self.target) else _iw_target(battle, self.unit)
        if target is not None:
            _iw_drop_cube(battle, self.side, self.level, target)
            self.ctx.deliver()
        self.ctx.set_pending(False)
        return False

    def step(self, battle):
        if not alive(self.unit):
            return False  # the death listener resolved it
        if self.drop_at is None:
            self.target = _iw_target(battle, self.unit)
            if self.target is not None:
                self.drop_at = battle.time_ms + IW_SPAWN_DELAY_MS
            return True
        if battle.time_ms >= self.drop_at:
            return self.finish(battle)
        return True


@abilities.on_unit_gone
def _iw_on_death(system, unit):
    for run in runs_of(system.battle, CubePending, unit):
        run.finish(system.battle)
        run.done = True


def _ice_wizard(ctx):
    add_run(ctx.battle, CubePending(ctx))


# ---------------------------------------------------------------------------
# Electro Wizard: Overcharge ([ABILITY.ElectroWizardHero_Ability] 2 elixir,
# cast 450, trigger 250, RefundWindow 400)
# ---------------------------------------------------------------------------

EW_MS = 3000            # [ACTION.ElectroWizardHero_Apply_Ability_Buff] SpawnTime
EW_DAMAGE = 50          # [CHARACTER.ElectroWizardHero] AttackSequenceList[1] Damage (128)
EW_HIT_SPEED = 360      # HitSpeedMultiplier (3.6x)
EW_BUFF = "ElectroWizardHero_Ability_Buff"
# OCT (2026-10-19): the attack delay after the ability was removed, so the
# rows' 500 ms ElectroWizardHero_Recovery_Buff (NO_ATTACK) is not played.


class Overcharge(Run):
    def __init__(self, battle, unit):
        super().__init__(unit)
        self.until = battle.time_ms + EW_MS
        self.normal = unit.damage
        unit.damage = _stat(EW_DAMAGE, unit.level)
        unit.apply_status(EW_BUFF, self.until, 1.0, _buff(EW_HIT_SPEED))

    def step(self, battle):
        if not alive(self.unit):
            return False
        if battle.time_ms >= self.until:
            self.unit.damage = self.normal
            return False
        return True


def _electro_wizard(ctx):
    add_run(ctx.battle, Overcharge(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Berserker: bear form ([ABILITY.BerserkerHeroAbility] 3 elixir, cast 1450,
# trigger 100, RefundWindow 150)
# ---------------------------------------------------------------------------

BK_MS = 3500                 # [ACTION.BerserkerHero_spawn_buff] SpawnTime (4 -> 3.5 s, AUG)
BK_SPEED = 150               # [BUFF.BerserkerHero_buff] SpeedMultiplier
BK_HIT_SPEED = 300           # HitSpeedMultiplier
BK_DAMAGE_PERCENT = 164      # DamageMultiplier
BK_BASE_DAMAGE = 40          # the Berserker's damage (102 at 11); the shipped
                             # Berserker row publishes none. 102 x 1.64 = 167 (AUG/WIKI).
BK_BUFF = "BerserkerHero_buff"


class BearForm(Run):
    def __init__(self, battle, unit):
        super().__init__(unit)
        self.until = battle.time_ms + BK_MS
        self.normal = unit.damage
        unit.damage = _stat(BK_BASE_DAMAGE, unit.level) * BK_DAMAGE_PERCENT // 100
        unit.apply_status(BK_BUFF, self.until, _buff(BK_SPEED), _buff(BK_HIT_SPEED))
        tag(unit, "UNKILLABLE", True)
        unit.bear_form = True

    def end(self):
        self.unit.damage = self.normal
        tag(self.unit, "UNKILLABLE", False)
        self.unit.bear_form = False

    def step(self, battle):
        if self.unit.dead or self.unit.removed:
            return False
        if battle.time_ms >= self.until:
            self.end()
            return False
        return True


def _berserker(ctx):
    add_run(ctx.battle, BearForm(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Wizard: Fiery Flight ([ABILITY.WizardHeroAbility] 1 elixir, cast 950,
# trigger 200)
# ---------------------------------------------------------------------------

WZ_TOTAL_MS = 3500          # [ACTION.WizardHero_ground_to_air] TotalDuration
WZ_TRANSITION_MS = 200      # TransitionDuration (up, and down at the end)
WZ_HEIGHT = 3500            # FlyingHeight
WZ_SPEED = 150              # [BUFF.WizardHeroAbilityBuff] SpeedMultiplier, SpawnTime 3500
WZ_PROJECTILE = "WizardHeroAbilityProjectile"   # Damage 102 (261)
WZ_AEO_RADIUS = 4000        # [AEO.WizardHero_DamageAEO] / MiniTornadoAEO Radius
WZ_AEO_DAMAGE = 17          # [AEO.WizardHero_DamageAEO] BaseDamage (43)
WZ_AEO_OFFSET_Y = 1000      # OffsetY
WZ_BUFF = "WizardHeroAbilityBuff"


class FieryFlight(Run):
    """Up in 200 ms (no attack), the air version from 200 ms to 3300 ms, down
    by 3500 ms. In the air the Wizard is a flying body and shoots
    WizardHeroAbilityProjectile (261); each one that lands makes the 43-damage
    area and the mini tornado 1000 ahead of the impact."""

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.start = battle.time_ms
        self.ground_projectile = unit.projectile
        self.phase = "up"
        # Keyed by the battle's projectile id, never id(): the run's state is
        # deep-copied as is by Bridge.fork, where every projectile is a new
        # object.
        self.watch = {}
        unit.apply_status(WZ_BUFF, self.start + WZ_TOTAL_MS, _buff(WZ_SPEED), 1.0)
        tag(unit, "NO_ATTACK", True)

    def _air(self, on):
        unit = self.unit
        unit.entity.air = on
        unit.entity.z = WZ_HEIGHT if on else 0
        unit.projectile = WZ_PROJECTILE if on else self.ground_projectile
        unit.wizard_flying = on

    def _impacts(self, battle):
        live = {p.id: p for p in battle.projectiles
                if p.owner is self.unit and p.name == WZ_PROJECTILE}
        for key, p in list(self.watch.items()):
            if key not in live:
                del self.watch[key]
                y = p.y + WZ_AEO_OFFSET_Y * _forward(self.unit.side)
                damage = _stat(WZ_AEO_DAMAGE, self.unit.level)
                area(battle, self.unit, p.x, y, WZ_AEO_RADIUS, damage, damage)
        for key, p in live.items():
            self.watch[key] = p

    def step(self, battle):
        unit = self.unit
        age = battle.time_ms - self.start
        if unit.dead or unit.removed:
            return False
        if self.phase == "up" and age >= WZ_TRANSITION_MS:
            self.phase = "air"
            self._air(True)
            tag(unit, "NO_ATTACK", False)
        if self.phase == "air" and age >= WZ_TOTAL_MS - WZ_TRANSITION_MS:
            self.phase = "down"
            self._air(False)
            tag(unit, "NO_ATTACK", True)
        if self.phase == "down" and age >= WZ_TOTAL_MS:
            tag(unit, "NO_ATTACK", False)
            self._impacts(battle)
            return bool(self.watch)
        self._impacts(battle)
        return True


def _wizard(ctx):
    add_run(ctx.battle, FieryFlight(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Balloon: Skeletrooper ([ABILITY.BalloonHero_Ability] 2 elixir, cast 0,
# trigger 0, RefundUntilDelivered)
# ---------------------------------------------------------------------------

BL_RANGE = 6500             # [SHAPE.BalloonHero_Skeletrooper_Range_Shape] Radius
BL_TROOPER = "SkeletonTrooper"   # Hitpoints 185 (473), Damage 80 (204), crown -90%
BL_TROOPER_DEPLOY_MS = 500  # [PROJECTILE.BalloonHero_Skeletrooper_Projectile] SpawnCharacterDeployTime
BL_LANDING_RADIUS = 2000    # [AEO.SkeletonTrooper_Landing_AEO] Radius, ground only
BL_LANDING = 263            # WIKI landing damage at 11 (ROW BaseDamage 90 gives 230)
BL_LANDING_TOWER = 27       # WIKI (ROW TowerDamage 10 gives 25)
BL_SPAWN_DELAY_MS = 50      # [ACTION.BalloonHero_Ability_Activation_Group] spawner delay
BL_RAMP_START_MS = 50       # [ACTION.BalloonHero_Skeletrooper_Speed_Up_Interval]
BL_RAMP_MS = 150


def _ln(x):
    import math
    return math.log(x)


def _bl_target(battle, balloon):
    """BalloonHero_Skeletrooper_Spawn_Target_Resolver: the closest enemy ground
    character (no towers, no flyers) within 6500, then the highest hit points."""
    best = None
    for other in enemies(battle, balloon.side):
        if is_tower(other) or other.entity.air or not targetable(other):
            continue
        if other.entity.building or other.kind == "building":
            continue
        if not within(other, balloon.entity.x, balloon.entity.y, BL_RANGE):
            continue
        d = dist2(other.entity.x, other.entity.y, balloon.entity.x, balloon.entity.y)
        key = (d, -other.hp.hit_points)
        if best is None or key < best[0]:
            best = (key, other)
    return None if best is None else best[1]


class Skeletrooper(Run):
    """The trooper rides a homing projectile whose speed ramps every 150 ms
    (SpeedOverride logX10000(max(5, v - 1)) / 80, v += 2), lands as a
    SkeletonTrooper with a 500 ms deploy and its landing blast. With no target
    in range it drops under the Balloon (BalloonHero_Failsafe_Spawn)."""

    def __init__(self, ctx, target):
        balloon = ctx.unit
        super().__init__(balloon)
        self.ctx = ctx
        self.side = balloon.side
        self.level = balloon.level
        self.target = target
        self.x, self.y = balloon.entity.x, balloon.entity.y
        self.start = ctx.battle.time_ms + BL_SPAWN_DELAY_MS
        self.ramp = 0
        self.next_ramp = self.start + BL_RAMP_START_MS
        self.speed = 0

    def land(self, battle):
        trooper = spawn(battle, self.side, BL_TROOPER, self.x, self.y, level=self.level,
                        deploy_ms=BL_TROOPER_DEPLOY_MS)
        area(battle, trooper or self.unit, self.x, self.y, BL_LANDING_RADIUS,
             _real(BL_LANDING, self.level), _real(BL_LANDING_TOWER, self.level),
             air=False, ground=True)
        self.ctx.deliver()
        self.trooper = trooper
        return False

    def step(self, battle):
        now = battle.time_ms
        if now < self.start:
            return True
        if self.target is None:
            return self.land(battle)
        while now >= self.next_ramp:
            self.ramp += 2
            self.next_ramp += BL_RAMP_MS
            self.speed = int(_ln(max(5, self.ramp - 1)) * 10000) // 80
        if alive(self.target):
            self.tx, self.ty = self.target.entity.x, self.target.entity.y
        elif not hasattr(self, "tx"):
            self.tx, self.ty = self.x, self.y
        from .fixedmath import isqrt
        dx, dy = self.tx - self.x, self.ty - self.y
        d = isqrt(dx * dx + dy * dy)
        if d <= max(self.speed, 1):
            self.x, self.y = self.tx, self.ty
            return self.land(battle)
        self.x += dx * self.speed // d
        self.y += dy * self.speed // d
        return True


def _balloon(ctx):
    target = _bl_target(ctx.battle, ctx.unit)
    add_run(ctx.battle, Skeletrooper(ctx, target))


# ---------------------------------------------------------------------------
# Barbarian Barrel: Re-roll ([ABILITY.BarbLogHeroAbility] 1 elixir, cast 950,
# trigger 50, RefundWindow 400)
# ---------------------------------------------------------------------------

BB_SPAWN_DELAY_MS = 350     # [ACTION.BarbLogHero_spawn_reroll] SpawnDelay
BB_OFFSET_Y = -1000         # OffsetY: the barrel starts a tile behind him
BB_RANGE = 3000             # [EXT.BarbLogHeroProjectileReRolling] ProjectileRange
BB_SPEED = 200              # Speed (units a step)
BB_HALF_WIDTH = 1300        # ProjectileRadius
BB_HALF_DEPTH = 600         # ProjectileRadiusY
BB_DAMAGE = 116             # WIKI second roll at 11 (ROW BarbLogProjectileRolling 84)
BB_CROWN_PERCENT = -50      # CrownTowerDamagePercent (58)
BB_HEAL_PERCENT = 50        # [VARIABLE.BarbLog_hero_heal_percent]
BB_REDEPLOY_MS = 1000       # DeployDuration
BB_ROLL_TAGS = ("NO_ATTACK", "UNTARGETABLE", "NO_DAMAGE",
                "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS")


class ReRoll(Run):
    def __init__(self, battle, unit):
        super().__init__(unit)
        self.start = battle.time_ms + BB_SPAWN_DELAY_MS
        self.rolling = False
        self.hit = set()
        self.travelled = 0
        self.redeploy_until = None
        self.direction = _forward(unit.side)

    def _begin(self, battle):
        unit = self.unit
        missing = unit.hp.maximum - unit.hp.hit_points
        unit.hp.hit_points += missing * BB_HEAL_PERCENT // 100
        for name in BB_ROLL_TAGS:
            tag(unit, name, True)
        _reset_target(unit)
        self.x = unit.entity.x
        self.y = unit.entity.y + BB_OFFSET_Y * self.direction
        self.rolling = True

    def _sweep(self, battle):
        damage = _real(BB_DAMAGE, self.unit.level)
        tower = damage * (100 + BB_CROWN_PERCENT) // 100
        for other in list(enemies(battle, self.unit.side)):
            if other.id in self.hit or other.entity.air:
                continue
            r = other.entity.collision_radius
            if (abs(other.entity.x - self.x) <= BB_HALF_WIDTH + r
                    and abs(other.entity.y - self.y) <= BB_HALF_DEPTH + r):
                self.hit.add(other.id)
                _hit(battle, self.unit, other, tower if is_tower(other) else damage)

    def step(self, battle):
        unit = self.unit
        now = battle.time_ms
        if not alive(unit):
            return False
        if now < self.start:
            return True
        if not self.rolling and self.redeploy_until is None:
            self._begin(battle)
        if self.rolling:
            unit.stun_until_ms = max(unit.stun_until_ms, now + TICK_MS)
            self._sweep(battle)
            step = min(BB_SPEED, BB_RANGE - self.travelled)
            self.y += step * self.direction
            self.travelled += step
            unit.entity.x, unit.entity.y = self.x, max(250, min(ARENA_HEIGHT - 250, self.y))
            unit.entity.prev_x, unit.entity.prev_y = unit.entity.x, unit.entity.y
            if self.travelled >= BB_RANGE:
                self._sweep(battle)
                self.rolling = False
                for name in BB_ROLL_TAGS:
                    tag(unit, name, False)
                self.redeploy_until = now + BB_REDEPLOY_MS
                unit.stun_until_ms = max(unit.stun_until_ms, self.redeploy_until)
                _relocate(unit, unit.entity.x, unit.entity.y)
            return True
        return now < self.redeploy_until


def _barb_barrel(ctx):
    add_run(ctx.battle, ReRoll(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Bowler: Siege ([ABILITY.BowlerHeroAbility] 2 elixir, cast 2500, trigger 200)
# ---------------------------------------------------------------------------

BW_SETUP_MS = 2300          # BrowlerHero_siege_attack / ResetTarget delay, NO_ATTACK 2300
BW_ROOT_MS = 7300           # [ACTION.BowlerHero_spawn_ability_buff] SpawnTime
BW_RANGE = 11500            # AttackSequenceList[1] CustomRange / CustomSightRange
BW_HIT_MS = 2500 * 100 // 130   # the Bowler's HitSpeed 2500 at HitSpeedMultiplier 130
BW_SHOTS = 3                # WIKI "3 long-range shots"
BW_PROJECTILE = "BowlerHero_SiegeProjectile"    # Speed 400, Radius 2000, ground
BW_DAMAGE = 508             # WIKI at 11 (ROW Damage 150 gives 384)
BW_CROWN_PERCENT = -50      # CrownTowerDamagePercent (254)
BW_RADIUS = 2000
BW_ROOT = "BowlerHero_ability_buff"


def _bw_target(battle, bowler):
    best = None
    for other in enemies(battle, bowler.side):
        if other.entity.air or not targetable(other):
            continue
        if not within(other, bowler.entity.x, bowler.entity.y, BW_RANGE):
            continue
        d = dist2(other.entity.x, other.entity.y, bowler.entity.x, bowler.entity.y)
        if best is None or d < best[0]:
            best = (d, other)
    return None if best is None else best[1]


class Siege(Run):
    """Rooted (-100% speed) for 7.3 s and NO_ATTACK for the first 2.3 s; from
    2.3 s the siege attack: a shot every 2500 / 1.3 ms at the closest ground
    target within 11.5 tiles, 3 in all, each a 2-tile area of 508 (254 on a
    crown tower). His own boulder is not thrown during the siege."""

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.start = battle.time_ms
        self.next_shot = self.start + BW_SETUP_MS
        self.shots = 0
        tag(unit, "NO_ATTACK", True)
        unit.apply_status(BW_ROOT, self.start + BW_ROOT_MS, 0.0, 1.0)

    def _shoot(self, battle, target):
        from .battle import Projectile
        unit = self.unit
        tx, ty = target.entity.x, target.entity.y
        shot = Projectile(battle._new_id(), unit, BW_PROJECTILE, unit.entity.x,
                          unit.entity.y, tx, ty, target=None, level=unit.level)
        shot.damage = _real(BW_DAMAGE, unit.level)
        shot.crown_percent = BW_CROWN_PERCENT
        shot.radius = BW_RADIUS
        shot.hits_air, shot.hits_ground = False, True
        battle.projectiles.append(shot)
        self.shots += 1

    def step(self, battle):
        unit = self.unit
        now = battle.time_ms
        if not alive(unit):
            return False
        if now >= self.start + BW_ROOT_MS or self.shots >= BW_SHOTS:
            if now >= self.start + BW_ROOT_MS:
                tag(unit, "NO_ATTACK", False)
                _reset_target(unit)
                return False
        if self.shots < BW_SHOTS and now >= self.next_shot:
            target = _bw_target(battle, unit)
            if target is not None:
                self._shoot(battle, target)
                self.next_shot = now + BW_HIT_MS
        return True


def _bowler(ctx):
    add_run(ctx.battle, Siege(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Dark Prince: Dismount ([ABILITY.DarkPrinceHero_Ability] 3 elixir, cast 2000,
# trigger 50)
# ---------------------------------------------------------------------------

DP_MOUNT = "DarkPrinceHero_Mount"   # Hitpoints 530 (1356), DeployTime 1000, buildings only
DP_WARP_STEP = 200          # [ACTION.DarkPrinceHero_Ability_WarpBack] WarpY -200 a step
DP_WARP_MS = 500            # while WARP_TIME < 500, +50 a step: 10 steps, 2000 back
DP_BLAST_DELAY_MS = 500     # [ACTION.DarkPrinceHero_Mount_OnSpawn_Group] projectile delay
DP_BLAST_RADIUS = 3000      # [PROJECTILE.DarkPrinceHero_Mount_Spawn_Damage] Radius
DP_BLAST_DAMAGE = 120       # Damage (307), ground only, CrownTowerDamagePercent -100
DP_BLAST_PUSH = 1500        # Pushback


class Dismount(Run):
    def __init__(self, battle, unit):
        super().__init__(unit)
        self.start = battle.time_ms
        self.side = unit.side
        self.level = unit.level
        self.warped = 0
        self.mount = spawn(battle, unit.side, DP_MOUNT, unit.entity.x, unit.entity.y,
                           level=unit.level)
        self.blasted = False
        tag(unit, "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS", True)

    def step(self, battle):
        now = battle.time_ms
        prince = self.unit
        if self.warped < DP_WARP_MS and alive(prince):
            self.warped += TICK_MS
            _relocate(prince, prince.entity.x,
                      prince.entity.y - DP_WARP_STEP * _forward(self.side))
            if self.warped >= DP_WARP_MS:
                tag(prince, "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS", False)
        if not self.blasted and now - self.start >= DP_BLAST_DELAY_MS:
            self.blasted = True
            mount = self.mount
            if mount is not None and not mount.dead:
                x, y = mount.entity.x, mount.entity.y
                hit = area(battle, mount, x, y, DP_BLAST_RADIUS,
                           _stat(DP_BLAST_DAMAGE, self.level), 0, air=False, ground=True)
                for other in hit:
                    if other.side != self.side and alive(other):
                        battle._push_unit(other, x, y, DP_BLAST_PUSH)
        return not self.blasted or self.warped < DP_WARP_MS


def _dark_prince(ctx):
    add_run(ctx.battle, Dismount(ctx.battle, ctx.unit))


# ---------------------------------------------------------------------------
# Magic Archer: Decoy and triple shot ([ABILITY.EliteArcherHero_Ability]
# 2 elixir, cast 950, trigger 250)
# ---------------------------------------------------------------------------

MA_DECOY = "EliteArcherHero_Dummy"   # Hitpoints 106 (271), DeployTime 1000, NO_ATTACK
MA_DECOY_LIFE_MS = 7000     # [ACTION.EliteArcherHero_Dummy_Duration] Interval
MA_WARP_DELAY_MS = 50       # [ACTION.EliteArcherHero_Ability_Action] WarpDelay (+50 group delay)
MA_WARP_Y = -3500           # [ACTION.EliteArcherHero_Ability_Warp] WarpY
MA_INVISIBLE_MS = 100       # [ACTION.EliteArcherHero_Ability_Spawn_Buff] SpawnTime
MA_TRIPLE_MS = 7000         # [ACTION.EliteArcherHero_Enable_Triple_Shot] ActionDuration
MA_ARROW_DAMAGE = 48        # WIKI at 11 (ROW Damage 18 gives 46)
MA_ARROW_RADIUS = 1000      # ProjectileRadius
MA_ARROW_RANGE = 13500      # ProjectileRange
MA_ARROW_SPEED = 1100       # [EXT.EliteArcherHero_Ability_Power_Shot_Projectile_Middle] Speed
MA_SIDE_SPEED = 1000        # the two parallel arrows' Speed
MA_ARROW_GAP = 1500         # [ACTION.EliteArcherHero_Triple_Shot_Action] ProjectileDistance
MA_ARROW = "EliteArcherHero_arrow_projectile"


class PiercingArrow(Run):
    """A non-homing arrow that hits every enemy body it passes within 1000
    once, until it has flown 13500."""

    def __init__(self, archer, x, y, ux, uy, speed, damage):
        super().__init__(archer)
        self.side = archer.side
        self.x, self.y = x, y
        self.ux, self.uy = ux, uy   # unit direction x1000
        self.speed = speed
        self.damage = damage
        self.flown = 0
        self.hit = set()

    def step(self, battle):
        for other in list(enemies(battle, self.side)):
            if other.id in self.hit or not targetable(other):
                continue
            if within(other, self.x, self.y, MA_ARROW_RADIUS):
                self.hit.add(other.id)
                _hit(battle, self.unit, other, self.damage)
        if self.flown >= MA_ARROW_RANGE:
            return False
        self.x += self.ux * self.speed // 1000
        self.y += self.uy * self.speed // 1000
        self.flown += self.speed
        return 0 <= self.x <= ARENA_WIDTH and 0 <= self.y <= ARENA_HEIGHT


class TripleShot(Run):
    """Waits up to 7 s for the archer's next arrow and turns it into three
    parallel piercing arrows (the middle one at 1100, the sides at 1000, 1500
    apart), 48 each."""

    def __init__(self, battle, unit):
        super().__init__(unit)
        self.until = battle.time_ms + MA_TRIPLE_MS
        # The battle's projectile ids, never id(): a fork deep-copies this set
        # while every projectile becomes a new object.
        self.seen = {p.id for p in battle.projectiles}

    def step(self, battle):
        from .fixedmath import isqrt
        archer = self.unit
        if not alive(archer) or battle.time_ms >= self.until:
            return False
        for shot in list(battle.projectiles):
            if shot.id in self.seen or shot.owner is not archer or shot.name != MA_ARROW:
                continue
            battle.projectiles.remove(shot)
            if shot.target is not None:
                entity = shot.target.entity
                entity.pending_damage_amount = max(0, entity.pending_damage_amount - shot.damage)
            dx = shot.target_x - archer.entity.x
            dy = shot.target_y - archer.entity.y
            d = isqrt(dx * dx + dy * dy) or 1
            ux, uy = dx * 1000 // d, dy * 1000 // d
            damage = _real(MA_ARROW_DAMAGE, archer.level)
            sx, sy = archer.entity.x, archer.entity.y
            add_run(battle, PiercingArrow(archer, sx, sy, ux, uy, MA_ARROW_SPEED, damage))
            for sign in (-1, 1):
                ox = -uy * MA_ARROW_GAP * sign // 1000
                oy = ux * MA_ARROW_GAP * sign // 1000
                add_run(battle, PiercingArrow(archer, sx + ox, sy + oy, ux, uy,
                                              MA_SIDE_SPEED, damage))
            archer.triple_shot_fired_ms = battle.time_ms
            return False
        self.seen = {p.id for p in battle.projectiles}
        return True


def _magic_archer(ctx):
    battle, archer = ctx.battle, ctx.unit
    decoy = spawn(battle, archer.side, MA_DECOY, archer.entity.x, archer.entity.y,
                  level=archer.level)
    if decoy is not None:
        tag(decoy, "NO_ATTACK", True)

        def expire(_ctx, decoy=decoy):
            if alive(decoy):
                decoy.hp.hit_points = 0
        abilities_system = battle.abilities
        abilities_system.schedule(battle.time_ms + MA_DECOY_LIFE_MS, lambda: expire(None),
                                  owner=decoy)
    archer.magic_archer_decoy = decoy
    _set_invisible(archer, battle.time_ms + TICK_MS + MA_INVISIBLE_MS)

    def warp(_ctx):
        _relocate(archer, archer.entity.x, archer.entity.y + MA_WARP_Y * _forward(archer.side))

    ctx.schedule(TICK_MS + MA_WARP_DELAY_MS, warp)
    add_run(battle, TripleShot(battle, archer))


# ---------------------------------------------------------------------------
# Tombstone: Tomb Queen ([ABILITY.Tombstone_hero_Ability] 5 elixir, cast 0,
# trigger 0; the button is on TombstoneHero_Monster_Passive)
# ---------------------------------------------------------------------------

TB_PASSIVE = "TombstoneHero_Monster_Passive"
TB_ACTIVE = "TombstoneHero_Monster_Active"   # Hitpoints 1650 (4224), Damage 165 (422), Sight 7000
TB_TOMB = "TombstoneHero"
TB_WINDOW_MS = 1500         # [ACTION.Tombstone_hero_Ability_Timer] Intervals
TB_SELF_DESTRUCT_MS = 1000  # [ACTION.Tombstone_hero_Ability_Timer_Ended_group] delay
TB_KILL_MS = 100            # [ACTION.Tombstone_hero_kill_group] SubActionsDelay
TB_STAND_MS = 2000          # [ACTION.Tombstone_hero_Monster_StandStill] SpawnTime
TB_SKELETON = "TombstoneHeroSkeleton"
# [ACTION.TombstoneHero_Monster_DeathSpawn_1..4] RelativeX/Y in tiles, DeployTime 500
TB_DEATH_SPAWNS = ((1000, 0), (-1000, 0), (-1000, -2000), (1000, -2000))
TB_DEATH_DEPLOY_MS = 500


def _follow(battle, body):
    """Makes the ability system follow a body the hero makes later (the passive
    monster, the banner): it becomes the hero's ability body (its slot)."""
    body.hero_form = True
    system = battle.abilities
    system.known[body.id] = body
    system.on_new_unit(body)


def tomb_placed(battle, tomb, passive):
    """The button works as soon as the tombstone stands: Tombstone_hero_kill_check
    destroys a tombstone whose Queen is active, and recorded real games use the ability
    from one second after the play on (docs/AI.md)."""
    passive.tomb_queen = {"opened": None, "tomb": tomb}
    _follow(battle, passive)


def _tomb_fell(battle, tomb):
    """Tombstone_hero_tombstone_check_death: the passive monster's button is
    LimitedAvailability for 1500 ms; 1000 ms after that it self-destructs unless
    the ability was cast (Tombstone_hero_Ability_Timer_Ended_group)."""
    for unit in battle.units:
        state = getattr(unit, "tomb_queen", None)
        if (unit.row != TB_PASSIVE or unit.dead or unit.removed or state is None
                or state["tomb"] is not tomb):
            continue
        state["opened"] = battle.time_ms

        def expire(unit=unit):
            if not unit.dead:
                remove_quietly(unit)
        battle.abilities.schedule(battle.time_ms + TB_WINDOW_MS + TB_SELF_DESTRUCT_MS,
                                  expire, owner=unit)


def _tomb_can_activate(battle, unit):
    state = getattr(unit, "tomb_queen", None)
    if state is None:
        return False
    if state["opened"] is None:
        tomb = state["tomb"]
        return alive(tomb) and tomb.entity.state not in (S.DEPLOYING, S.WAITING_TO_DEPLOY)
    return battle.time_ms - state["opened"] < TB_WINDOW_MS


def _tombstone(ctx):
    battle, passive = ctx.battle, ctx.unit
    queen = spawn(battle, passive.side, TB_ACTIVE, passive.entity.x, passive.entity.y,
                  level=passive.level, deploy_ms=0)
    tomb = passive.tomb_queen["tomb"]
    remove_quietly(passive)
    if alive(tomb):
        # Tombstone_hero_kill_group: no more skeletons, destroyed 100 ms later.
        tomb.spawn_interval = 0
        tomb.spawn_child = None

        def fall():
            if alive(tomb):
                tomb.hp.hit_points = 0
        battle.abilities.schedule(battle.time_ms + TB_KILL_MS, fall, owner=tomb)
    if queen is not None:
        queen.apply_status("Tombstone_hero_Monster_StandStillBuff",
                           battle.time_ms + TB_STAND_MS, 0.0, 0.0)
        queen.tomb_queen_active = True
    ctx.deliver()


@abilities.on_unit_gone
def _tomb_queen_death(system, unit):
    if not getattr(unit, "tomb_queen_active", False) or getattr(unit, "is_clone", False):
        return
    if unit.hp is not None and unit.hp.hit_points > 0:
        return
    battle = system.battle
    back = _forward(unit.side)
    for dx, dy in TB_DEATH_SPAWNS:
        spawn(battle, unit.side, TB_SKELETON, unit.entity.x + dx,
              unit.entity.y + dy * back, level=unit.level, deploy_ms=TB_DEATH_DEPLOY_MS)


# ---------------------------------------------------------------------------
# Goblins: banner ([ABILITY.GoblinHero_Ability] 1 elixir, cast 500, trigger 500;
# the button is on GoblinHero_Flag_Building)
# ---------------------------------------------------------------------------

GB_GOBLIN = "GoblinHero"
GB_FLAG = "GoblinHero_Flag_Building"
GB_WINDOW_MS = 5000         # [ACTION.GoblinHero_Flag_Building_Timer] Intervals
GB_FADE_MS = 1500           # [ACTION.GoblinHero_Flag_About_To_Disappears_Group] kill delay
GB_DUMMY = "Goblin_dummy"   # Goblin, DeployTime 1000 (202 HP at 11)
GB_WAVE = ((1000, 500, 0), (-1000, 500, 200))   # (dx toward the middle, dy ahead, delay)
GB_FLAG_KILL_MS = 450       # [ACTION.GoblinHero_Ability_Activated_Group] self-destruct


def _goblin_fell(battle, unit):
    """GoblinHero_Check_Last_Goblin_To_Fall: the last hero goblin of a side
    leaves the banner where it fell."""
    if getattr(unit, "is_clone", False):
        return
    if any(u.row == GB_GOBLIN and u.side == unit.side and alive(u) for u in battle.units):
        return
    # Goblins killed in one hit (a Fireball) all fall on one tick: only one of
    # them is the last to fall, so one banner a tick per side.
    if any(u.row == GB_FLAG and u.side == unit.side
           and getattr(u, "goblin_flag_opened", None) == battle.time_ms
           for u in battle.units):
        return
    flag = spawn(battle, unit.side, GB_FLAG, unit.entity.x, unit.entity.y,
                 level=unit.level, deploy_ms=0)
    if flag is None:
        return
    for name in ("NO_DAMAGE", "UNTARGETABLE", "NO_CHECKCOLLISIONS"):
        tag(flag, name, True)
    flag.goblin_flag_opened = battle.time_ms
    _follow(battle, flag)

    def fade():
        if not flag.dead and not getattr(flag, "goblin_flag_cast", False):
            remove_quietly(flag)
    battle.abilities.schedule(battle.time_ms + GB_WINDOW_MS + GB_FADE_MS, fade, owner=flag)


def _goblin_can_activate(battle, flag):
    opened = getattr(flag, "goblin_flag_opened", None)
    return opened is not None and battle.time_ms - opened < GB_WINDOW_MS


def _goblins(ctx):
    battle, flag = ctx.battle, ctx.unit
    flag.goblin_flag_cast = True
    toward_middle = -1 if flag.entity.x > ARENA_WIDTH // 2 else 1
    ahead = _forward(flag.side)
    x0, y0 = flag.entity.x, flag.entity.y
    for dx, dy, delay in GB_WAVE:
        def make(_ctx, dx=dx, dy=dy):
            spawn(battle, flag.side, GB_DUMMY, x0 + dx * toward_middle, y0 + dy * ahead,
                  level=flag.level)
        ctx.schedule(delay, make, keep_after_death=True)
    ctx.schedule(GB_FLAG_KILL_MS, lambda _ctx: remove_quietly(flag), keep_after_death=True)
    ctx.deliver()


# ---------------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------------

ABILITIES = {
    # [ABILITY.*] row: (hero body row, on_trigger, can_activate)
    "IceGolemiteHero_Ability": ("IceGolemiteHero", _ice_golem, None),
    "IceWizardHero_ability": ("IceWizardHero", _ice_wizard, None),
    "ElectroWizardHero_Ability": ("ElectroWizardHero", _electro_wizard, None),
    "BerserkerHeroAbility": ("BerserkerHero", _berserker, None),
    "WizardHeroAbility": ("WizardHero", _wizard, None),
    "BalloonHero_Ability": ("BalloonHero", _balloon, None),
    "BarbLogHeroAbility": ("BarbLogBarbarianHero", _barb_barrel, None),
    "BowlerHeroAbility": ("BowlerHero", _bowler, None),
    "DarkPrinceHero_Ability": ("DarkPrinceHero", _dark_prince, None),
    "EliteArcherHero_Ability": ("EliteArcherHero", _magic_archer, None),
    "Tombstone_hero_Ability": (TB_PASSIVE, _tombstone, _tomb_can_activate),
    "GoblinHero_Ability": (GB_FLAG, _goblins, _goblin_can_activate),
}


# ---------------------------------------------------------------------------
# The "smaller reads" hero_abilities.py's effects leave on units
#: played here, before the unit pass, from the
# ability system's tick, which runs only once a champion or hero body is
# followed. Only followed hero bodies are visited, so a battle with no hero
# pays nothing.
# ---------------------------------------------------------------------------

HURL_NAME = "GiantHero_hurled"
NO_MOVE_NAME = "HeroAbility_NoMove"
NO_MOVE_MULTIPLIER = 0.001   # rounds to a 0% speed budget; > 0 so it is not a stun


def _hero_runs(unit):
    from .hero_abilities import RUNS_ATTR as H_RUNS
    return getattr(unit, H_RUNS, None) or ()


def _install_on_hit(unit):
    """Mini P.E.K.K.A's OnHitTargetAction: each landed hit speeds the pancake
    timer (hero_abilities.mini_pekka_on_hit). Wraps this one body's hit sink."""
    from . import hero_abilities as H
    queries = unit.hit_queries
    if getattr(queries, "_mini_pekka_wrapped", False):
        return
    original = queries.deal_damage

    def deal_damage(target, damage, hit_id, direction_x, direction_y):
        original(target, damage, hit_id, direction_x, direction_y)
        if target is not None:
            H.mini_pekka_on_hit(unit.battle, unit)
    queries.deal_damage = deal_damage
    queries._mini_pekka_wrapped = True


@abilities.on_new_unit
def _on_followed(system, unit):
    if unit.row == "MiniPekkaHero":
        _install_on_hit(unit)


def _read_timers(battle, unit):
    now = battle.time_ms
    # no_attack_until_ms: [BUFF.ValkyrieHero_Forbid_Attack_After_Whirlwind_Buff]
    # (400 ms), GiantHero_Slap_Stop_Moving_And_Attacking (800 ms).
    if unit.__dict__.get("no_attack_until_ms", 0) > now:
        if not unit.__dict__.get("_timer_no_attack"):
            tag(unit, "NO_ATTACK", True)
            unit._timer_no_attack = True
    elif unit.__dict__.get("_timer_no_attack"):
        tag(unit, "NO_ATTACK", False)
        unit._timer_no_attack = False
    # no_move_until_ms: NO_MOVE (Giant 800 ms): a zero speed budget, not a stun.
    until = unit.__dict__.get("no_move_until_ms", 0)
    if until > now and unit.__dict__.get("_timer_no_move") != until:
        unit.apply_status(NO_MOVE_NAME, until, NO_MOVE_MULTIPLIER, 1.0)
        unit._timer_no_move = until


def _read_taunt(battle, knight):
    """Knight's ActionTaunt: the forced reference is put back before the taunted
    unit's own pass, every step while it holds (ValidDuration 4000)."""
    from .hero_abilities import TriumphantTaunt
    for run in _hero_runs(knight):
        if isinstance(run, TriumphantTaunt) and not run.done and alive(knight):
            for other, until in list(run.taunted.values()):
                if alive(other) and battle.time_ms < until:
                    run._force(other)


def _read_hurl(battle, giant):
    """Giant's ActionKnockback: the thrown victim is in the air for the
    1500 ms flight, out of reach of ground-only attackers."""
    from .hero_abilities import HeroicHurl
    for run in _hero_runs(giant):
        if not isinstance(run, HeroicHurl):
            continue
        victim = run.victim
        if victim is None or victim.dead:
            continue
        flying = victim.__dict__.get("hurled_until_ms", 0) > battle.time_ms
        if flying and not victim.__dict__.get("_hurl_air"):
            victim._hurl_air = (victim.entity.air,)
            victim.entity.air = True
        elif not flying and victim.__dict__.get("_hurl_air"):
            victim.entity.air = victim._hurl_air[0]
            victim._hurl_air = None


@abilities.on_tick
def _hero_reads(system):
    battle = system.battle
    for slot in system.slots.values():
        unit = slot.unit
        if unit is None or unit.dead or not getattr(unit, "hero_form", False):
            continue
        _read_timers(battle, unit)
        if unit.row == "KnightHero":
            _read_taunt(battle, unit)
        elif unit.row == "GiantHero":
            _read_hurl(battle, unit)


# -- the engine's two entries --------------

HERO_DEATH_ROWS = frozenset((GB_GOBLIN, TB_TOMB))


def on_hero_body_death(battle, unit):
    """Battle.on_death calls this for a HERO_DEATH_ROWS body."""
    if unit.row == GB_GOBLIN:
        _goblin_fell(battle, unit)
    elif unit.row == TB_TOMB and getattr(unit, "hero_form", False):
        _tomb_fell(battle, unit)


def ability_body_id(battle, unit_id):
    """The body an ability command goes to: the hero Tombstone's passive monster
    (its [ABILITY.Tombstone_hero_Ability]) and a hero goblin's banner. Any other
    id is returned unchanged."""
    unit = None
    for other in battle.units:
        if other.id == unit_id:
            unit = other
            break
    if unit is None:
        return unit_id
    if unit.row == TB_TOMB or (unit.row == GB_GOBLIN):
        want = TB_PASSIVE if unit.row == TB_TOMB else GB_FLAG
        for other in battle.units:
            if other.row == want and other.side == unit.side and not other.dead:
                return other.id
    return unit_id


def register_all():
    for row, (_, on_trigger, can_activate) in ABILITIES.items():
        abilities.register(row, on_trigger, can_activate)


register_all()
