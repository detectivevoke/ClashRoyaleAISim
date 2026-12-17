"""Evolved Musketeer (Musketeer_EV1): three long-range snipe shots at enemies in her lane.

Real-game rule, 16.635.8 rows (src/crsim/data/tables/csv_logic__characters__musketeer_ev1.toml):

- Cycles: 2. Base Musketeer stats (range 6000, hit 1000 ms).
- ``AttackSequence = [0, 1]``, mode None: entry 0 = ``Musketeer_EV1_normal_projectile``
  (MusketeerProjectile, 85 -> 217 at level 11), entry 1 = ``Musketeer_EV1_snipe_projectile``
  with ``CustomRange = 30000``: ``Damage = ["%", 180]`` (153 -> 391 at level 11), ``Speed = 2650``.
- ``OnStartingAction``: after 550 ms (SubActionsDelay [550, 0]) the ``ActionMusketeerSnipe`` run
  starts: ``AmmoCount = 3``, ``SnipeSideClip = 1250``, ``LockedTargetSnipeSideClip = 1500``,
  ``SnipeMaxRange = 30000``, ``SnipeMinRange = 6000``, ``SnipeTargetFilter =
  default_targets_no_towers``, ``IgnorePendingDamageTargets = true``.

The run (crforge battle/action/MusketeerSnipe.java, PARTIAL, held by tv_replay_023 and
evo_musketeer_vs_musketeer), ported here step for step:

- Each step: targeting off -> hold nothing, index 0. No rounds -> index 0, finish. Otherwise read
  and clear the lock mark; unless LOCK_TARGET / a target-locking buff / a stun, look for a
  candidate; with the mark read and the candidate the held target, take it again (index 1, mark);
  else with a candidate and no reference in the row's own reach (Range + radius), take the
  candidate (index 1, mark, held). A step that took nothing drops the held target, index 0.
- Look: keep the last candidate while valid, across the lane within the side clip + its radius
  (1500 for the held target, 1250 otherwise) and farther than (6000 + own radius); else list the
  box (half width 1500, half length 30000) nearest first, less those within the minimum range
  (squared distance less their radius squared below (6000 + own radius)^2), and take the first
  valid one inside the side clip.
- A landed hit while holding a target raises LOCK_TARGET for the next step and spends a round;
  the last round drops the target and sets index 0.

Real-game cross-check: fandom Musketeer/Evolution "Long Shot": range 30 tiles, i.e. the whole
arena; RoyaleAPI Musketeer Evolution blog (Nov 2024). The 3 rounds and 180% are the rows'.
"""

from ..battle import ALL_PROJECTILES
from ..targeting import MODE_TAKE, reference_setter_set
from ..targeting_config import NONE_ENTRY, AttackSequenceEntry
from ._evo_h_util import TICK_MS, alive, mark_evolved, row_of, scaled

CARD = "Musketeer"
EVOLVED_ROW = "Musketeer_EV1"
CYCLES = 2
TICK_AFTER_DEATH = True  # evolution-core: its per-body tick runs on after the body dies

START_DELAY_MS = 550
AMMO = 3
SIDE_CLIP = 1250
LOCKED_SIDE_CLIP = 1500
MAX_RANGE = 30000
MIN_RANGE = 6000
SNIPE_DAMAGE_PERCENT = 180
SNIPE_SPEED = 2650
NORMAL, SNIPE = 0, 1
PROJECTILE_BASE_DAMAGE = 85  # MusketeerProjectile
SNIPE_PROJECTILE = "Musketeer_EV1_snipe_projectile"
# The two entries of the row's AttackSequenceList: entry 1 carries CustomRange 30000. The
# body's targeting config gets them (on_deploy), so AttackRange.attack_range reads the snipe
# range from the entry while the run holds the index at 1 (crforge
# owner.setAttackSequenceIndex); every other unit keeps its one-entry config: no cost.
SNIPE_ENTRY = AttackSequenceEntry(range_override=MAX_RANGE)

# The rows ensure_rows put into the shared tables (remove_rows takes them out).
_ADDED = []


def _state(unit):
    state = getattr(unit, "musketeer_evo", None)
    if state is None:
        state = unit.musketeer_evo = {"start_ms": None, "rounds": AMMO, "locked": False,
                                      "held": None, "candidate": None, "index": NORMAL,
                                      "finished": False, "lock_target": False, "shots": 0}
    return state


def normal_damage(unit):
    return scaled(PROJECTILE_BASE_DAMAGE, unit)


def snipe_damage(unit):
    return scaled(PROJECTILE_BASE_DAMAGE * SNIPE_DAMAGE_PERCENT // 100, unit)


def attack_range(unit):
    """The range the current entry gives: 30000 for the snipe entry, else the row's."""
    if _state(unit)["index"] == SNIPE:
        return MAX_RANGE
    return row_of(unit).get("range", 0) or 0


def ensure_rows():
    """Adds the snipe shot (``Musketeer_EV1_snipe_projectile``: MusketeerProjectile's row,
    Damage 180% = 153 at level 1, 391 at level 11; Speed 2650) to the projectile table
    until the generator emits it. Idempotent."""
    if SNIPE_PROJECTILE not in ALL_PROJECTILES:
        from ..evolution import evolved_projectile
        ALL_PROJECTILES[SNIPE_PROJECTILE] = dict(evolved_projectile(SNIPE_PROJECTILE))
        _ADDED.append((ALL_PROJECTILES, SNIPE_PROJECTILE))


def remove_rows():
    """Takes out the rows ensure_rows added (tests call it on teardown)."""
    while _ADDED:
        table, name = _ADDED.pop()
        table.pop(name, None)


def _install_sequence(unit):
    """Gives the body the row's two attack-sequence entries (mode None: the index only
    moves when the run sets it)."""
    t = unit.target
    if t.config.attack_sequence_length >= 2:
        return
    config = t.config.copy(attack_sequence_length=2, attack_sequence_step_ids=[0, 1],
                           attack_sequence_entries=[NONE_ENTRY, SNIPE_ENTRY])
    t.config = config
    unit.config = config
    unit.view.config = config
    previous = t.reference_listener

    def notice(reference, unit=unit, previous=previous):
        # The setter's notice: a stored reference other than the held target (or none)
        # puts the index back to the normal entry.
        held = _state(unit)["held"]
        if held is None or reference is None or reference is not held.view:
            _set_index(unit, NORMAL)
        if previous is not None:
            previous(reference)

    t.reference_listener = notice


def _set_index(unit, index):
    _state(unit)["index"] = index
    unit.target.attack_sequence_index = index


def _take(unit, other):
    """The unit takes ``other`` as its reference through the setter, with its re-check."""
    selection = getattr(unit, "selection", None)
    reference_setter_set(unit.target, other.view, False, False, False, selection,
                         getattr(selection, "outcome", None))


def _drop_reference(unit):
    """Drops the reference as it stands: no setter, the pending-damage keep cleared."""
    t = unit.target
    t.reference = None
    t.kept_by_pending_damage_check = False


def _valid(battle, unit, other):
    if other is None or other.dead or other.removed or other.side == unit.side:
        return False
    if other.kind in ("king", "princess"):  # default_targets_no_towers
        return False
    if other.hp is None or not other.view.hit_points_present or not other.entity.targetable:
        return False
    if not other.view.accepts_attacker(unit.entity, False):
        return False
    selection = getattr(unit, "selection", None)
    # The validator in its take mode (IgnorePendingDamageTargets): it also refuses a
    # target the damage already in flight kills, and a layer the unit cannot hit.
    return selection is None or selection.validate(other.view, MODE_TAKE)


def _across(unit, other, held):
    clip = LOCKED_SIDE_CLIP if other is held else SIDE_CLIP
    return abs(other.entity.x - unit.entity.x) < clip + other.entity.collision_radius


def _d2(unit, other):
    dx = other.entity.x - unit.entity.x
    dy = other.entity.y - unit.entity.y
    return dx * dx + dy * dy


def candidates(battle, unit):
    """The box's objects nearest first, less those inside the minimum range."""
    reach = MIN_RANGE + unit.entity.collision_radius
    found = []
    for other in battle.units:
        if not _valid(battle, unit, other):
            continue
        r = other.entity.collision_radius
        if abs(other.entity.x - unit.entity.x) > LOCKED_SIDE_CLIP + r:
            continue
        if abs(other.entity.y - unit.entity.y) > MAX_RANGE + r:
            continue
        if max(0, _d2(unit, other) - r * r) < reach * reach:
            continue
        found.append(other)
    found.sort(key=lambda o: _d2(unit, o))
    return found


def look(battle, unit):
    state = _state(unit)
    held = state["held"]
    candidate = state["candidate"]
    reach = MIN_RANGE + unit.entity.collision_radius
    if (candidate is not None and _valid(battle, unit, candidate)
            and _across(unit, candidate, held) and _d2(unit, candidate) > reach * reach):
        return candidate
    state["candidate"] = None
    for other in candidates(battle, unit):
        if _across(unit, other, held):
            state["candidate"] = other
            break
    return state["candidate"]


def _in_row_reach(unit, other):
    reach = (row_of(unit).get("range", 0) or 0) + unit.entity.collision_radius \
        + other.entity.collision_radius
    return _d2(unit, other) <= reach * reach


def reference_unit(battle, unit):
    reference = unit.target.reference
    return battle.view_unit(reference) if reference is not None else None


def on_deploy(battle, unit):
    mark_evolved(unit, EVOLVED_ROW)
    ensure_rows()
    _install_sequence(unit)
    _state(unit)["start_ms"] = battle.time_ms + START_DELAY_MS


def select_projectile(battle, unit, target):
    """The snipe entry fires the snipe shot; the normal entry the row's own."""
    if _state(unit)["index"] == SNIPE:
        return SNIPE_PROJECTILE
    return None


def on_tick(battle, unit, targeting_on=None):
    """One step of the snipe run. A target it takes becomes the unit's reference through
    the targeting setter, then the snipe entry's index is set (crforge order: take, then
    setAttackSequenceIndex(1)); the taken unit is answered, else None. Every other step
    drops the held target's reference as it stands (no setter) and sets the index to 0."""
    state = _state(unit)
    if state["finished"] or state["start_ms"] is None or battle.time_ms < state["start_ms"]:
        return None
    if not alive(unit):
        return None
    if targeting_on is None:
        targeting_on = bool(getattr(unit.target, "targeting_component_active", True))
    lock_target = state["lock_target"]
    state["lock_target"] = False
    if not targeting_on:
        state["held"] = None
        _set_index(unit, NORMAL)
        return None
    if state["rounds"] <= 0:
        _set_index(unit, NORMAL)
        state["finished"] = True
        return None
    was_locked = state["locked"]
    state["locked"] = False
    taken = None
    stunned = unit.stun_until_ms > battle.time_ms
    if not lock_target and not stunned:
        candidate = look(battle, unit)
        if was_locked and state["held"] is not None and state["held"] is candidate:
            taken = state["held"]
        elif candidate is not None:
            reference = reference_unit(battle, unit)
            if reference is None or not _in_row_reach(unit, reference):
                taken = candidate
                state["held"] = candidate
        if taken is not None:
            # host.take (the setter, its re-check and its notice), then the index.
            _take(unit, taken)
            _set_index(unit, SNIPE)
            state["locked"] = True
            # The close: a step that took a target ends here (LOCK_TARGET was not
            # carried, or the look would have been skipped).
            return taken
    held = state["held"]
    if held is not None:
        _drop_reference(unit)
    state["held"] = None
    _set_index(unit, NORMAL)
    return None


def on_attack(battle, unit, target=None):
    """A landed hit (the shot's launch) while a target is held spends a round."""
    state = _state(unit)
    if state["held"] is None:
        return
    state["lock_target"] = True
    state["rounds"] -= 1
    state["shots"] += 1
    if state["rounds"] == 0:
        _drop_reference(unit)
        state["held"] = None
        _set_index(unit, NORMAL)


def on_object_left(battle, unit, gone):
    state = _state(unit)
    if state["held"] is gone:
        state["held"] = None
        state["candidate"] = None
    elif state["candidate"] is gone:
        state["candidate"] = None


def register(registry):
    registry.register(CARD, evolved_row=EVOLVED_ROW, cycles=CYCLES, on_deploy=on_deploy,
                      on_tick=on_tick, on_attack=on_attack, select_projectile=select_projectile,
                      on_object_left=on_object_left, ensure_rows=ensure_rows)


__all__ = ["CARD", "EVOLVED_ROW", "CYCLES", "on_deploy", "on_tick", "on_attack",
           "on_object_left", "candidates", "look", "snipe_damage", "normal_damage",
           "attack_range", "select_projectile", "ensure_rows", "remove_rows", "register",
           "TICK_MS"]
