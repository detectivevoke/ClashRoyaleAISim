"""Evo Mega Knight: every second attack is an uppercut that knocks the target 4 tiles home.

Real-game rule (the development notes 1.3.2; the 16.635.8 rows in
src/crsim/data/tables/csv_logic__characters__mega_knight_ev1.toml; community guides after the
August 2026 balance change: the uppercut "triggers on every other attack", knock-back 4 tiles
toward the target's crown tower, same distance for every troop weight; cycles 1):

* Cycles 1 (``DarkElixirCost`` of ``MegaKnight_EV1``, 16.635.8 ``spells_evolved``).
* Stats are the base Mega Knight's (``EXT`` of ``CHARACTER.MegaKnight``; resolved row Hitpoints
  1560, Damage 105, the appear splash ``MegaKnight_EV1_appear`` is ``EXT`` of
  ``MegaKnightAppear``): HP 3993, melee 268, deploy splash 430 at level 11.
* ``OnAttackAction`` runs on each attack with a target: the counter becomes
  ``(c + 1) % 2`` and the uppercut runs when it is 0 - the 2nd, 4th, ... attack.
* The uppercut (``ActionMegaKnightUppercut``): the target, if it has a movement component and
  no ``NO_PUSHBACK`` tag, is pushed 4000 (``PushBackStrength``, ``IgnorePushbackChecks``) away
  from a point 50 behind it (``PushRadiusDirectionalOffset`` default) on the line from the
  nearest tower of its own side - so toward that tower. Then ``MegaKnight_EV1_uppercut_target``
  runs on the target from the next tick: ``ActionKnockback`` 900 ms, height 8000 (the target is
  an air unit while more than 149 ms are left, and carries
  DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS until it lands) and, 1000 ms after the group
  starts, a 400 ms ``NO_MOVE_ALLOW_ATTRACT`` root.
* While the uppercut run is listed the Mega Knight carries ``NO_ATTACK, NO_MOVE_ALLOW_ATTRACT``
  (``GameTagsToSet``). The run waits ``DashFollowUpDelay`` (default 1000 ms) after the push and
  ends early when the Mega Knight has no target or attacks another one in range. The follow-up
  dash is off (``DoFollowUpJump=false``).

crforge (implementation detail) @ 1f4243c4: battle/action/MegaKnightUppercut.java,
unit/UppercutRun.java, action/Knockback.java, unit/KnockbackRun.java (``arc``),
data/ActionRows.java:2497-2521 (column defaults), unit/WorldEntity.java:2900-2930 (the attack
action is scheduled per hit with its target).

Engine limits, recorded in the development notes: the push is this engine's coordinate
write (``Battle._push_unit``), not crforge's pushback flight; LOCK_TARGET for the step after the
push is not modelled.
"""

from ..entity import has_flag
from ..fixedmath import isqrt

CARD = "MegaKnight"
EVOLVED_ROW = "MegaKnight_EV1"
CYCLES = 1
UNIT_TICK_PHASE = "end"  # evolution-core: per body after the step, with the step's tick

PUSH_STRENGTH = 4000            # PushBackStrength
PUSH_OFFSET = 50                # PushRadiusDirectionalOffset (crforge default)
FOLLOW_UP_DELAY_MS = 1000       # DashFollowUpDelay (crforge default)
KNOCK_MS = 900                  # MegaKnight_EV1_uppercut_send_flying Duration
KNOCK_HEIGHT = 8000             # ... Height
AIR_UNTIL = 149                 # KnockbackRun.AIR_UNTIL
ROOT_DELAY_TICKS = 1000 // 50   # SubActionsDelay of MegaKnight_EV1_uppercut_root
ROOT_TICKS = 400 // 50          # MegaKnight_EV1_uppercut_root ActionDuration
STEP_MS = 50


class MegaKnightEvoState:
    """The uppercut counter, the uppercut run on the Mega Knight and the knocks it started."""

    __slots__ = ("counter", "attack_index", "run", "uppercuts")

    def __init__(self):
        self.counter = 0
        self.attack_index = 0
        self.run = None
        self.uppercuts = 0


class _UppercutRun:
    __slots__ = ("target", "pushed", "delay", "finished")

    def __init__(self, target):
        self.target = target
        self.pushed = False
        self.delay = 0
        self.finished = False


class KnockState:
    """One knock on a victim: KnockbackRun's counter and height, and the root after it."""

    __slots__ = ("start_tick", "counter", "height", "landed", "root_from", "root_until",
                 "air_before", "pushed_from", "pushed_to")

    def __init__(self, start_tick, air_before):
        self.start_tick = start_tick
        self.counter = KNOCK_MS
        self.height = 0
        self.landed = False
        # The group starts on start_tick; the root starts 1000 ms later for 400 ms.
        self.root_from = start_tick + ROOT_DELAY_TICKS
        self.root_until = self.root_from + ROOT_TICKS - 1
        self.air_before = air_before
        self.pushed_from = None
        self.pushed_to = None


def _bit(entity, name):
    return getattr(entity.flag_bits, name.lower(), 0)


def _raise(entity, *names):
    for name in names:
        entity.flags |= _bit(entity, name)


def _lower(entity, *names):
    for name in names:
        entity.flags &= ~_bit(entity, name)


def _divide_by_100(x, magic):
    product = x * magic
    if magic >= 0x80000000:
        product = x * (magic - 0x100000000)
    return (product >> 37) + (1 if product < 0 else 0)


def arc(duration, top, counter, previous):
    """KnockbackRun.arc: the height one update pushes, half the duration up and half down."""
    half = duration // 2
    den = half if half > 1 else 1
    steps = (den * 0x51EB851F) >> 36
    per = 0 if steps == 0 else top // steps
    if den >= counter:
        q = _toward_zero_div((den - counter) * 100, den)
        step = _divide_by_100((q * 2 + 10) * per, 0xAE147AE1)
    else:
        q = _toward_zero_div((duration - counter) * 100, den)
        step = _divide_by_100((190 - q * 2) * per, 0x51EB851F)
    return step + previous


def _toward_zero_div(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def push_point(battle, mk, target):
    """UppercutRun.pushTarget's point: 50 behind the target on the line from its nearest tower."""
    tx, ty = target.entity.x, target.entity.y
    best = None
    vx = vy = 0
    towers = [u for u in battle.units
              if u.kind == "princess" and u.side == target.side and not u.dead]
    king = next((u for u in battle.units
                 if u.kind == "king" and u.side != mk.side and not u.dead), None)
    if king is not None:
        towers.append(king)
    for tower in towers:
        dx = tx - tower.entity.x
        dy = ty - tower.entity.y
        squared = (dx * dx + dy * dy) & 0xFFFFFFFF
        if best is None or best > squared:
            best, vx, vy = squared, dx, dy
    if best is None or best < 1:
        return tx, ty
    root = isqrt(best)
    return (_toward_zero_div(PUSH_OFFSET * vx, root) + tx,
            _toward_zero_div(vy * PUSH_OFFSET, root) + ty)


def on_deploy(battle, unit):
    """Makes a placed Mega Knight body the evolved one."""
    unit.row = EVOLVED_ROW
    unit.evo_state = MegaKnightEvoState()


def on_attack(battle, unit, target):
    """One attack's OnAttackAction, with the hit's target (a Unit), or None for none."""
    state = getattr(unit, "evo_state", None)
    if state is None or target is None:
        return
    state.counter = (state.counter + 1) % 2
    # MegaKnight_EV1_select_attack_sequence: index 0 when the counter is 0, else 1. Both
    # entries deal 105, so the index changes no damage.
    state.attack_index = 0 if state.counter == 0 else 1
    if state.counter % 2 != 0:
        return
    if not target.entity.movement_component or target.kind in ("king", "princess"):
        return                       # UppercutRun: no movement component ends the run at once
    if state.run is not None and not state.run.finished:
        return                       # one run at a time on the unit
    state.run = _UppercutRun(target)
    state.uppercuts += 1
    _raise(unit.entity, "NO_ATTACK", "NO_MOVE_ALLOW_ATTRACT")


def _push(battle, unit, run, tick):
    target = run.target
    if target.dead or not target.entity.movement_component:
        return False
    if has_flag(target.entity, "NO_PUSHBACK"):
        return False                 # OnlyRunActionOnPushback: nothing runs on the target
    px, py = push_point(battle, unit, target)
    pushed_from = (target.entity.x, target.entity.y)
    battle._push_unit(target, px, py, PUSH_STRENGTH, lift_gates=True)
    knocks = battle.__dict__.setdefault("evo_knocks", {})
    knock = KnockState(tick + 1, target.entity.air)
    knock.pushed_from = pushed_from
    knock.pushed_to = (target.entity.x, target.entity.y)
    knocks[target.id] = (target, knock)
    # The knock's start raises FORCE_IS_AIR and DISABLE_PHYSICAL... for the tick it starts on.
    target.entity.air = True
    _raise(target.entity, "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS")
    return True


def _hold(battle, unit, run):
    reference = unit.target.reference
    current = battle.view_unit(reference) if reference is not None else None
    if current is None or current.dead:
        return True
    if current is not run.target:
        from ..targeting import RangeTest
        if RangeTest.reference_in_range(unit.target, reference, 0):
            return True
    run.delay -= STEP_MS
    return run.delay <= 0


def _step_knocks(battle, tick):
    knocks = battle.__dict__.get("evo_knocks")
    if not knocks:
        return
    for key, (victim, knock) in list(knocks.items()):
        if victim.dead:
            del knocks[key]
            continue
        entity = victim.entity
        if not knock.landed and tick >= knock.start_tick:
            # KnockbackRun.update: the tags for the next tick, the arc, the landing.
            entity.air = True if knock.counter > AIR_UNTIL else knock.air_before
            if entity.movement_component:
                knock.height = arc(KNOCK_MS, KNOCK_HEIGHT, knock.counter, knock.height)
                entity.z = max(0, knock.height)
            if knock.counter <= 0:
                knock.landed = True
                entity.air = knock.air_before
                entity.z = 0
                _lower(entity, "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS")
            knock.counter -= STEP_MS
        # The root holds from root_from to root_until; tags raised at the end of a tick act on
        # the next one.
        if knock.root_from - 1 <= tick < knock.root_until:
            _raise(entity, "NO_MOVE_ALLOW_ATTRACT")
        elif tick >= knock.root_until:
            _lower(entity, "NO_MOVE_ALLOW_ATTRACT")
            if knock.landed:
                del knocks[key]


def on_tick(battle, unit, tick):
    """The end of battle tick ``tick``: the uppercut run's step and every knock's step."""
    state = getattr(unit, "evo_state", None)
    if state is not None and not unit.dead:
        run = state.run
        if run is not None and run.finished:
            # A run that finished in its own step stays listed, tags and all, to the next pass.
            state.run = None
            _lower(unit.entity, "NO_ATTACK", "NO_MOVE_ALLOW_ATTRACT")
        elif run is not None:
            if not run.pushed:
                run.pushed = True
                if _push(battle, unit, run, tick):
                    run.delay = FOLLOW_UP_DELAY_MS
                else:
                    run.finished = True
            elif _hold(battle, unit, run):
                run.finished = True
            if run.finished is False:
                _raise(unit.entity, "NO_ATTACK", "NO_MOVE_ALLOW_ATTRACT")
    _step_knocks(battle, tick)


def register(registry):
    """Registers the evolution with evolution-core's registry."""
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES,
                      on_deploy=on_deploy, on_attack=on_attack, on_tick=on_tick)
