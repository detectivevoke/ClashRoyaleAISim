"""The eight champion abilities, plugged into abilities.register.

Numbers are the shipped 16.635.8 rows (src/crsim/data/tables/*.toml) at the
row's own rarity column ("Common" on every ability, AEO and buff row here), so
a level-11 value is the base x 2.56, truncated (scaling.py). Real-game sources
per effect are in the development notes section 2.3 and the development notes;
crforge @ 1f4243c4 is cited for implementation detail only.

Buff multipliers follow the engine's reading of the shipped percent columns
(combat.buff_multiplier): a positive value is the share of normal (Rage 135 is
1.35x), a negative one the cut (-25 is 0.75x).
"""

from . import abilities
from . import state as S

ARENA_WIDTH = 18000
ARENA_HEIGHT = 32000
EDGE = 250
FOREVER_MS = 10 ** 9


def _stat(base, level):
    """A Common-rarity row value at a level (every row used here is Common)."""
    from .battle import _stat as stat
    from .scaling import COMMON
    return stat(base, level, COMMON, 1)


def _buff(percent):
    from .combat import buff_multiplier
    return buff_multiplier(percent)


def _forward(side):
    """+1 along y for side 0 (it attacks up the arena), -1 for side 1."""
    return 1 if (side & 1) == 0 else -1


def _clamp(value, low, high):
    return max(low, min(high, value))


def _live_enemies(battle, side):
    for other in battle.units:
        if other.side != side and not other.dead and not other.removed:
            yield other


def _within(entity, x, y, radius):
    from .combat import within_circle_shape
    return within_circle_shape(entity, x, y, radius)


def _hit(battle, attacker, target, damage, hit_id=None):
    """One direct hit through the battle's damage entry; True when it killed."""
    from .battle import UnitDamageQueries
    from .combat import DamageApplication
    if target.hp is None or target.dead:
        return False
    if hit_id is None:
        hit_id = battle._new_id()
    queries = UnitDamageQueries(target, attacker, hit_id)
    result = DamageApplication.damage(target.hp, damage, 0, 0, 0, queries)
    if result.died:
        battle.on_death(target)
    return bool(result.died)


def _reset_target(unit):
    from .targeting import reference_setter_set
    selection = getattr(unit, "selection", None)
    if selection is None:
        return
    reference_setter_set(unit.target, None, False, False, False, selection,
                         getattr(selection, "outcome", None))


def _relocate(unit, x, y):
    """Moves a unit to a point at once: its route and its target are dropped."""
    from .lane import lane as assign_lane
    from .route import Route
    battle = unit.battle
    entity = unit.entity
    x = _clamp(x, EDGE, ARENA_WIDTH - EDGE)
    y = _clamp(y, EDGE, ARENA_HEIGHT - EDGE)
    entity.x = entity.prev_x = x
    entity.y = entity.prev_y = y
    entity.lane = assign_lane(battle.tile_map, x, y, -1, 0)
    unit.movement.route = Route()
    _reset_target(unit)
    _dirty(battle)


def _off_water(battle, x, y):
    """Relocation.relocate: the point, or the nearest one off the water."""
    from .relocation import relocate
    packed = relocate(battle.grid.width, battle.grid.height, x, y, -1, battle.grid.water)
    return packed & 0xFFFF, packed >> 16


def _dirty(battle):
    system = getattr(battle, "abilities", None)
    if system is not None:
        system.dirty = True


# -- invisibility (ArcherQueenRapid, BossBandit_ability_buff) ------------------

def _set_invisible(unit, until_ms):
    """A buff's Invisible: character and tower askers refuse the unit until then.

    The Ghost's port (battle._tick_unit, CharacterEntity.accepts): a projectile,
    an area effect and no asker still reach it; an area query reaches it only
    when the row sets AllowAreaDmgWhenInvisible.
    """
    from .targeting import TYPE_CHARACTER
    battle = unit.battle
    unit.invisible_until_ms = max(getattr(unit, "invisible_until_ms", 0), until_ms)
    if getattr(unit, "_ability_invisible_installed", False):
        return
    previous = unit.view.acceptance
    from .battle import ALL_CARDS, CARDS
    row = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
    allow_area = bool(row.get("allow_area_dmg_when_invisible"))

    def accepts(asker, area_query, unit=unit, previous=previous):
        if battle.time_ms < unit.invisible_until_ms:
            if area_query:
                return allow_area
            if asker is not None and asker.type == TYPE_CHARACTER:
                other = battle.views.get(id(asker))
                if not (other is not None and other.entity.building
                        and (other.hp is None or other.hp.hit_points <= 0)):
                    return False
        if previous is None:
            return True
        return previous(asker, area_query)

    unit.view.acceptance = accepts
    unit._ability_invisible_installed = True


def invisible(unit):
    return unit.battle.time_ms < getattr(unit, "invisible_until_ms", 0)


# -- Golden Knight: Dashing Dash -----------------------------------------------
# [ABILITY.GoldenKnightChain] 1 elixir, CastTime 0, TriggerDelay 0,
# RefundUntilDelivered. [BUFF.GoldenKnightCharge] SpeedMultiplier 200 while the
# ability is pending; [SHAPE.GoldenKnight_Charge_Shape] Circle r 5000 with
# WaitForTarget over GroundCharacterTargets (enemy characters, buildings and
# towers included, flying/jumping/invisible/hidden excluded). The first target
# starts ActionAbilityDelivered and ActionDashingAttackChain (DashCount 10 on
# the character row, chained by movement.chain_dash, stopped at a crown tower).

GK_SHAPE_RADIUS = 5000
GK_CHARGE = "GoldenKnightCharge"
GK_CHARGE_SPEED = 200


def _gk_target_in_shape(battle, unit):
    from .entity import has_flag
    x, y = unit.entity.x, unit.entity.y
    for other in _live_enemies(battle, unit.side):
        if other.hp is None or other.entity.air or invisible(other):
            continue
        if other.entity.targetable == 0 or has_flag(other.entity, "HIDDEN"):
            continue
        if other.entity.state == S.SPAWN_PATHFIND:
            continue
        if _within(other.entity, x, y, GK_SHAPE_RADIUS):
            return True
    return False


def _gk_trigger(ctx):
    unit = ctx.unit
    unit.apply_status(GK_CHARGE, FOREVER_MS, _buff(GK_CHARGE_SPEED), 1.0)
    ctx.set_pending(True)
    _gk_poll(ctx)


def _gk_poll(ctx):
    from .movement import start_dashing_attack_chain
    unit = ctx.unit
    battle = ctx.battle
    if unit.dead:
        return
    if _gk_target_in_shape(battle, unit) and start_dashing_attack_chain(unit):
        ctx.deliver()
        ctx.set_pending(False)
        unit.status_buffs.pop(GK_CHARGE, None)
        unit._refresh_status()
        unit.gk_chain_started_ms = battle.time_ms
        return
    ctx.schedule(abilities.TICK_MS, _gk_poll)


# -- Archer Queen: Cloaking Cape ------------------------------------------------
# [ABILITY.ArcherQueenRapid] 1 elixir, CastTime 933, TriggerDelay 200,
# Buff ArcherQueenRapid for BuffTime 3500: Invisible, HitSpeedMultiplier 280,
# SpeedMultiplier -25.

AQ_BUFF = "ArcherQueenRapid"


def _aq_trigger(ctx):
    unit = ctx.unit
    ability = ctx.ability
    until = ctx.battle.time_ms + ability.buff_time_ms
    unit.apply_status(AQ_BUFF, until, _buff(-25), _buff(280))
    _set_invisible(unit, until)


# -- Skeleton King: Soul Summoning ---------------------------------------------
# [ABILITY.SkeletonKing] 2 elixir, CastTime 933, TriggerDelay 500,
# ResurrectBaseCount 6, SpawnLimit 16. Souls: SkeletonKing_OnTroopDied over the
# filter skeletonking_resurrectable (either team, characters, not buildings,
# not clones, not IgnoreResurrect), only while the king is the active champion
# with a charge left; a soul counts when it arrives, ConstantFlightDuration 1450.
# [AEO.SkeletonKingGraveyard] follows him (StayAfterParentDies): Radius 3500,
# SpawnMinRadius 2500, SpawnInitialDelay 250, SpawnInterval 250, SpawnTime 400,
# SpawnCharacter SkeletonKingSkeleton, SpawnClones true.

SK_BASE = 6
SK_LIMIT = 16
SK_SOUL_FLIGHT_MS = 1450
SK_RADIUS = 3500
SK_MIN_RADIUS = 2500
SK_FIRST_MS = 250
SK_INTERVAL_MS = 250
SK_DEPLOY_MS = 400
SK_SKELETON = "SkeletonKingSkeleton"


def _soul_source(unit):
    from .battle import ALL_CARDS, CARDS
    if unit.kind != "troop" or getattr(unit, "is_clone", False):
        return False
    if unit.entity.building:
        return False
    row = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
    return not row.get("ignore_resurrect")


@abilities.on_unit_gone
def _sk_count_soul(system, dead):
    if not _soul_source(dead):
        return
    for (side, name), slot in system.slots.items():
        if name != "SkeletonKing" or slot.unit is None or slot.unit.dead:
            continue
        if slot.charges == 0:
            continue
        king = slot.unit
        # The death was seen on the step after it happened.
        fire = system.battle.time_ms - abilities.TICK_MS + SK_SOUL_FLIGHT_MS

        def arrive(king=king, slot=slot):
            if slot.unit is king and slot.charges != 0:
                king.sk_souls = getattr(king, "sk_souls", 0) + 1

        system.schedule(fire, arrive, owner=king)


def skeleton_count(unit):
    return min(SK_LIMIT, SK_BASE + getattr(unit, "sk_souls", 0))


def _sk_trigger(ctx):
    king = ctx.unit
    battle = ctx.battle
    count = skeleton_count(king)
    king.sk_souls = 0  # SpawnCountResetAction
    king.sk_summoned = []
    system = ctx.system
    centre = [king.entity.x, king.entity.y]
    level = king.level

    def spawn_one(index):
        from .battle import ALL_CARDS
        from .fixedmath import rotate1024
        if not king.dead:
            centre[0], centre[1] = king.entity.x, king.entity.y
        collision = ALL_CARDS[SK_SKELETON].get("collision_radius", 500)
        span = max(1, SK_RADIUS - collision - SK_MIN_RADIUS)
        angle = battle.random.next(360)
        distance = SK_MIN_RADIUS + battle.random.next(span)
        vec = [distance, 0]
        rotate1024(vec, angle)
        x = _clamp(centre[0] + vec[0], EDGE, ARENA_WIDTH - EDGE)
        y = _clamp(centre[1] + vec[1], EDGE, ARENA_HEIGHT - EDGE)
        before = len(battle.units)
        battle._spawn(king.side, SK_SKELETON, x, y, level=level, deploy_ms=SK_DEPLOY_MS)
        for made in battle.units[before:]:
            battle._mark_clone(made)  # SpawnClones = true
            made.sk_summon = True
            made.sk_spawn_distance = distance
            king.sk_summoned.append(made)
        _dirty(battle)

    for index in range(count):
        fire_ms = battle.time_ms + SK_FIRST_MS + SK_INTERVAL_MS * index
        system.schedule(fire_ms, lambda i=index: spawn_one(i),
                        owner=king, keep_after_death=True)


# -- Mighty Miner: Explosive Escape ----------------------------------------------
# [ABILITY.MightyMinerLaneSwitch] 1 elixir, CastTime 933, TriggerDelay 500,
# SwitchLanes, ActivationSpawnCharacter MightyMinerBomb. [BUILDING.MightyMinerBomb]
# DeployTime 1000, no hit points, DeathAreaEffect MightyMinerExplosion:
# Radius 3000, BaseDamage 130 (332 at level 11), Pushback 1800, air and ground
# (CommonAreaDamageFilter). No CrownTowerDamagePercent column: full damage.

MM_BOMB_DEPLOY_MS = 1000
MM_RADIUS = 3000
MM_DAMAGE = 130
MM_PUSH = 1800


def _mm_trigger(ctx):
    unit = ctx.unit
    battle = ctx.battle
    bomb_x, bomb_y = unit.entity.x, unit.entity.y
    level = unit.level
    unit.mm_bomb = (bomb_x, bomb_y)

    def explode():
        damage = _stat(MM_DAMAGE, level)
        outcome = battle.deal_area_damage(unit, bomb_x, bomb_y, MM_RADIUS, damage,
                                          damage, battle._new_id(), True, True)
        if outcome is not None:
            for victim in outcome.victims:
                target = battle.view_unit(victim)
                if target is not None and not target.dead:
                    battle._push_unit(target, bomb_x, bomb_y, MM_PUSH)
        unit.mm_exploded_ms = battle.time_ms

    ctx.schedule(MM_BOMB_DEPLOY_MS, lambda _ctx: explode(), keep_after_death=True)
    _relocate(unit, ARENA_WIDTH - bomb_x, bomb_y)


# -- Monk: Pensive Protection --------------------------------------------------
# [ABILITY.Deflect] 1 elixir, CastTime 700, TriggerDelay 700,
# AbilityStateDuration 4000. [BUFF.ShieldBoostMonk] DamageReduction 65,
# IgnorePushBack, SpawnTime 4000. [AEO.Deflect] Radius 1500, LifeDuration 4000,
# DeflectProjectilesEnabled: enemy projectiles entering it fly back at their
# shooter; a spell's goes to the nearest enemy crown tower (wiki Monk).

MONK_DURATION_MS = 4000
MONK_REDUCTION = 65
MONK_DEFLECT_RADIUS = 1500


def _monk_trigger(ctx):
    from .movement import set_flag_now
    unit = ctx.unit
    battle = ctx.battle
    until = battle.time_ms + MONK_DURATION_MS
    unit.damage_reduction_percent = MONK_REDUCTION
    unit.damage_reduction_until_ms = until
    unit.deflect_until_ms = until
    set_flag_now(unit.entity, "NO_PUSHBACK", True)
    set_flag_now(unit.entity, "DEFLECTING_PROJECTILES", True)

    def end(_ctx):
        set_flag_now(unit.entity, "NO_PUSHBACK", False)
        set_flag_now(unit.entity, "DEFLECTING_PROJECTILES", False)
        unit.damage_reduction_percent = 0

    ctx.schedule(MONK_DURATION_MS, end)


def _nearest_enemy_crown_tower(battle, side, x, y):
    best = None
    best_squared = None
    for other in _live_enemies(battle, side):
        if other.kind not in ("king", "princess"):
            continue
        squared = (other.entity.x - x) ** 2 + (other.entity.y - y) ** 2
        if best_squared is None or squared < best_squared:
            best, best_squared = other, squared
    return best


@abilities.on_tick
def _monk_deflect(system):
    battle = system.battle
    now = battle.time_ms
    monks = [u for u in battle.units
             if not u.dead and now < getattr(u, "deflect_until_ms", 0)]
    if not monks:
        return
    for projectile in battle.projectiles:
        if projectile.dead or getattr(projectile, "deflected", False) or projectile.rolling:
            continue
        owner = projectile.owner
        owner_side = getattr(projectile, "side", None)
        if owner_side is None:
            owner_side = owner.side if owner is not None else None
        for monk in monks:
            if owner_side is None or owner_side == monk.side:
                continue
            dx = projectile.x - monk.entity.x
            dy = projectile.y - monk.entity.y
            if dx * dx + dy * dy > MONK_DEFLECT_RADIUS * MONK_DEFLECT_RADIUS:
                continue
            _deflect(battle, projectile, monk)
            break


# globals DEFLECTED_PRJ_TOWERS_DMG_MUL 25; spells (DEFLECTED_SPELL_TOWERS_DMG_MUL) and
# units keep 100. Real games: 43 a level-16 Princess arrow of 173 (PRO_REPLAY_CHECK.md).
DEFLECTED_TOWER_PERCENT = 25


def _deflect(battle, projectile, monk):
    old_target = projectile.target
    if old_target is not None:
        entity = old_target.entity
        entity.pending_damage_amount = max(0, entity.pending_damage_amount
                                           - projectile.damage)
    shooter = projectile.owner
    projectile.deflected = True
    projectile.owner = monk
    if hasattr(projectile, "side"):
        projectile.side = monk.side
    if not getattr(projectile, "spell_card", None):
        projectile.deflected_tower_percent = DEFLECTED_TOWER_PERCENT
    if getattr(projectile, "spell_card", None) or shooter is None or shooter.dead \
            or shooter.kind == "king" and projectile.radius >= 1:
        tower = _nearest_enemy_crown_tower(battle, monk.side, monk.entity.x, monk.entity.y)
        projectile.target = None
        projectile.homing = False
        if tower is not None:
            projectile.target_x, projectile.target_y = tower.entity.x, tower.entity.y
        return
    projectile.target = shooter.view
    projectile.homing = True
    projectile.target_x, projectile.target_y = shooter.entity.x, shooter.entity.y


# -- Boss Bandit: Getaway Grenade ------------------------------------------------
# [ABILITY.BossBandit_ability] 1 elixir, CastTime 933, TriggerDelay 200,
# Cooldown 3000, MaxCharges 2. OnActivationAction BossBandit_ability_warp_group:
# [BUFF.BossBandit_ability_buff] Invisible for SpawnTime 1000;
# [ACTION.BossBandit_ability_action] WarpDelay 700 then
# [ACTION.BossBandit_ability_warp] WarpY -6000 (back toward its own side),
# ResetTarget.

BB_INVISIBLE_MS = 1000
BB_WARP_DELAY_MS = 700
BB_WARP_Y = -6000


def _bb_trigger(ctx):
    unit = ctx.unit
    battle = ctx.battle
    _set_invisible(unit, battle.time_ms + BB_INVISIBLE_MS)

    def warp(_ctx):
        before = unit.entity.y
        y = before + _forward(unit.side) * BB_WARP_Y
        _relocate(unit, unit.entity.x, y)
        unit.bb_warp = (before, unit.entity.y)
        unit.bb_warped_ms = battle.time_ms

    ctx.schedule(BB_WARP_DELAY_MS, warp)


# -- Little Prince: Royal Rescue -------------------------------------------------
# [ABILITY.ChampGuardianAbility] 3 elixir, CastTime 944, TriggerDelay 50.
# [ACTION.LittlePrinceWaitGuard] NO_MOVE for 1500, then the AEO
# DummySpawnLittlePrinceGuard at his point; [ACTION.Spawn_ChampionGuardCharge]
# ActionDelay 850: ChampionGuard (DeployTime 300, JumpSpeed 400) appears
# AppearBehindAtDistance 2000 behind that point and, on its deploy's last step,
# charges to the point TargetRadius 4000 ahead; the AEO ChampionGuardCleave
# follows it: Radius 2500, OneHitPerTarget, PushBackDamage 125 (320 at level 11),
# Pushback 2500 (PushbackAll), over PassiveForcedHitGroundCharacters. The guard
# stays as a troop.

LP_WAIT_MS = 1500
LP_GUARD_DELAY_MS = 850
LP_BEHIND = 2000
LP_AHEAD = 4000
LP_GUARD_DEPLOY_MS = 300
LP_CHARGE_SPEED = 400
LP_CLEAVE_RADIUS = 2500
LP_CLEAVE_DAMAGE = 125
LP_PUSH = 2500
LP_GUARD = "ChampionGuard"


def _lp_trigger(ctx):
    from .movement import set_flag_now
    prince = ctx.unit
    battle = ctx.battle
    system = ctx.system
    set_flag_now(prince.entity, "NO_MOVE", True)

    def release(_ctx):
        set_flag_now(prince.entity, "NO_MOVE", False)
        point = (prince.entity.x, prince.entity.y)
        prince.lp_guard_point = point
        system.schedule(battle.time_ms + LP_GUARD_DELAY_MS,
                        lambda: _lp_spawn_guard(system, prince, point),
                        owner=prince, keep_after_death=True)

    ctx.schedule(LP_WAIT_MS, release)


def _lp_spawn_guard(system, prince, point):
    battle = system.battle
    forward = _forward(prince.side)
    x = point[0]
    y = _clamp(point[1] - forward * LP_BEHIND, EDGE, ARENA_HEIGHT - EDGE)
    # CharacterSpawns.spawnGuard (CharacterSpawns.java:874-884 @
    # 1f4243c4aec474199ba83edc329b651686c350c6) relocates the point behind off the
    # water: a Little Prince on the far bank calls his guard on land, not in the
    # river (docs/FUZZ.md F5).
    x, y = _off_water(battle, x, y)
    before = len(battle.units)
    battle._spawn(prince.side, LP_GUARD, x, y, level=prince.level,
                  deploy_ms=LP_GUARD_DEPLOY_MS)
    made = battle.units[before:]
    if not made:
        return
    guard = made[0]
    prince.lp_guard = guard
    _dirty(battle)
    goal = (point[0], _clamp(point[1] + forward * LP_AHEAD, EDGE, ARENA_HEIGHT - EDGE))
    hit = set()
    damage = _stat(LP_CLEAVE_DAMAGE, prince.level)
    # The charge starts on the deploy's last step.
    start = battle.time_ms + LP_GUARD_DEPLOY_MS - abilities.TICK_MS

    def step():
        if guard.dead:
            return
        guard.entity.state = S.CASTING
        guard.cast_until_ms = FOREVER_MS
        guard.deploy_countdown = 0
        gx, gy = guard.entity.x, guard.entity.y
        dx, dy = goal[0] - gx, goal[1] - gy
        length = int((dx * dx + dy * dy) ** 0.5)
        if length <= LP_CHARGE_SPEED:
            guard.entity.x, guard.entity.y = goal
        else:
            guard.entity.x = gx + dx * LP_CHARGE_SPEED // length
            guard.entity.y = gy + dy * LP_CHARGE_SPEED // length
        _dirty(battle)
        _lp_cleave(battle, guard, hit, damage)
        if (guard.entity.x, guard.entity.y) == goal:
            # A dash that stops on a cell it may not stand on is moved to the
            # nearest cell off the water (CharacterEntity.java:2248-2262 @
            # 1f4243c4aec474199ba83edc329b651686c350c6).
            guard.entity.x, guard.entity.y = _off_water(battle, *goal)
            guard.entity.state = S.MOVING
            guard.cast_until_ms = 0
            guard.lp_charge_done_ms = battle.time_ms
            return
        system.schedule(battle.time_ms + abilities.TICK_MS, step, owner=guard)

    system.schedule(start, step, owner=guard)


def _lp_cleave(battle, guard, hit, damage):
    from .entity import has_flag
    gx, gy = guard.entity.x, guard.entity.y
    for other in list(_live_enemies(battle, guard.side)):
        if other.id in hit or other.hp is None or other.entity.air:
            continue
        if other.entity.building or other.kind in ("king", "princess"):
            continue
        if has_flag(other.entity, "HIDDEN") or other.entity.state == S.SPAWN_PATHFIND:
            continue
        if not _within(other.entity, gx, gy, LP_CLEAVE_RADIUS):
            continue
        hit.add(other.id)
        if not _hit(battle, guard, other, damage):
            battle._push_unit(other, gx, gy, LP_PUSH, lift_gates=True)


# -- Goblinstein: Lightning Link ---------------------------------------------------
# [ABILITY.goblinstein_ability] 2 elixir, CastTime 933, TriggerDelay 50.
# [ACTION.goblinstein_ability_action] (on AOE_goblinstein_ability following the
# doctor): once the doctor's cast ends, a tether to the monster for
# TetherDuration 3500, TetherWidth 2000, TetherDamage 37 (94 at level 11),
# TetherCrownTowerDamage 9 (23), a damage pass every TetherHitInterval 500 over
# areadamage_filter (enemy characters, air and ground, towers included).
# crforge GoblinsteinRun / SegmentTests.withinSegment for the geometry.

GS_DURATION_MS = 3500
GS_WIDTH = 2000
GS_DAMAGE = 37
GS_CROWN_DAMAGE = 9
GS_INTERVAL_MS = 500
GS_DOCTOR = "goblinstein_doctor"
GS_MONSTER = "Goblinstein"


@abilities.on_new_unit
def _gs_connect(system, unit):
    if unit.row != GS_DOCTOR:
        return
    monster = None
    for other in system.battle.units:
        if (other.side == unit.side and other.row == GS_MONSTER and other.id < unit.id
                and not getattr(other, "is_clone", False)):
            monster = other
    unit.gs_monster = monster


def _circle_near_segment(cx, cy, r, ax, ay, bx, by, width):
    dx, dy = bx - ax, by - ay
    length_squared = dx * dx + dy * dy
    nx, ny = ax, ay
    if length_squared:
        t = dx * (cx - ax) + dy * (cy - ay)
        t = max(min(t, length_squared), 0)
        nx = t * dx // length_squared + ax
        ny = t * dy // length_squared + ay
    reach = (width + r) * (width + r)
    return (cy - ny) ** 2 + (cx - nx) ** 2 <= reach


def _box_near_segment(left, bottom, right, top, ax, ay, bx, by, width):
    if bottom <= ay <= top and left <= ax <= right:
        return True
    if bottom <= by <= top and left <= bx <= right:
        return True
    dx, dy = bx - ax, by - ay
    length_squared = dx * dx + dy * dy
    px, py = bx, by
    if length_squared == 0:
        px, py = ax, ay
    else:
        mx, my = (right + left) // 2, (top + bottom) // 2
        s = (dx * (mx - ax) + dy * (my - ay)) * 1000 // length_squared
        if s < 0:
            px, py = ax, ay
        elif s <= 1000:
            px, py = s * dx // 1000 + ax, s * dy // 1000 + ay
    qx = _clamp(px, left, right)
    qy = _clamp(py, bottom, top)
    return (px - qx) ** 2 + (py - qy) ** 2 <= width * width


def within_tether(entity, ax, ay, bx, by, width=GS_WIDTH):
    r = entity.collision_radius
    if entity.building:
        return _box_near_segment(entity.x - r, entity.y - r, entity.x + r, entity.y + r,
                                 ax, ay, bx, by, width)
    return _circle_near_segment(entity.x, entity.y, r, ax, ay, bx, by, width)


def _gs_trigger(ctx):
    doctor = ctx.unit
    battle = ctx.battle
    system = ctx.system
    doctor.gs_passes = []

    def wait_cast(_ctx):
        if abilities._casting(doctor):
            ctx.schedule(abilities.TICK_MS, wait_cast)
            return
        doctor.gs_tether_start_ms = battle.time_ms
        tether(0)

    def tether(elapsed):
        if doctor.dead:
            return
        if elapsed % GS_INTERVAL_MS == 0:
            _gs_pass(battle, doctor)
        if elapsed + abilities.TICK_MS < GS_DURATION_MS:
            system.schedule(battle.time_ms + abilities.TICK_MS,
                            lambda: tether(elapsed + abilities.TICK_MS),
                            owner=doctor)

    ctx.schedule(abilities.TICK_MS, wait_cast)


def _gs_pass(battle, doctor):
    monster = getattr(doctor, "gs_monster", None)
    if monster is None:
        return
    ax, ay = doctor.entity.x, doctor.entity.y
    bx, by = monster.entity.x, monster.entity.y
    damage = _stat(GS_DAMAGE, doctor.level)
    crown = _stat(GS_CROWN_DAMAGE, doctor.level)
    hits = []
    for other in list(_live_enemies(battle, doctor.side)):
        if other.hp is None:
            continue
        from .entity import has_flag, untouchable
        if has_flag(other.entity, "HIDDEN") or untouchable(other.entity, True):
            continue
        if not within_tether(other.entity, ax, ay, bx, by):
            continue
        amount = crown if other.kind in ("king", "princess") else damage
        hits.append((other.id, amount))
        _hit(battle, doctor, other, amount)
    doctor.gs_passes.append((battle.time_ms, hits))


# -- registration --------------------------------------------------------------

abilities.register("GoldenKnightChain", _gk_trigger)
abilities.register("ArcherQueenRapid", _aq_trigger)
abilities.register("SkeletonKing", _sk_trigger)
abilities.register("MightyMinerLaneSwitch", _mm_trigger)
abilities.register("Deflect", _monk_trigger)
abilities.register("BossBandit_ability", _bb_trigger)
abilities.register("ChampGuardianAbility", _lp_trigger)
abilities.register("goblinstein_ability", _gs_trigger)
