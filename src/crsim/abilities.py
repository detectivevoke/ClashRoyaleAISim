"""The shared champion and hero ability system.

Real-game rules:

* An ability costs its row's ``ManaCost`` in whole elixir, taken when the command
  runs (shipped ``[ABILITY.*]`` rows under ``src/crsim/data/tables``).
* Since the 2026-08-04 balance update every champion and hero ability is
  single-use per deployment (``MaxCharges = 1``), except Boss Bandit's: 2 charges,
  ``Cooldown = 3000`` ms. Supercell, "final August balance changes":
  "all abilities, except for Boss Bandit ... will now be single-use".
* A command is refused (nothing paid, nothing changed) when the side's king is
  dead, the unit is not the followed copy of its champion, the unit is
  casting or holding its ability pending, the cooldown runs, no charge
  is left, the unit is a clone, its ability is disabled, the whole elixir is below
  the cost, or the effect's own precondition finds no target. crforge
  ``unit/AbilityCommand.java`` gates, traced on client 16.635.1, in its order.
  A deploying champion or hero is NOT refused: the client's command has no
  deploy gate and its button state ``ChampionDeploying`` sits with ``Ready``
  below ``ERR_START`` (``unit/ChampionController.java``), so the press pays and
  the use waits pending until the body lands (review-4 R4-4).
* Refunds: a row with ``RefundUntilDelivered`` (Golden Knight, several heroes)
  gives its cost back when the unit leaves the battle before the effect reports
  delivery; any other row opens a refund window of ``RefundWindow`` (else
  ``TriggerDelay``) that counts down 50 ms a step only while the unit casts, and
  gives the cost back once if the unit is gone while it is open
  (``ChampionController.update/abilityPaid``).
* Re-deploy follow: a champion card cycles normally. The ability follows the
  newest copy of the row on its side, its charges refilled and its cooldown
  cleared; older copies fight on without an ability (wiki "Basics of Battle";
  ``ChampionController.cardPlayed/follow``).
* Deck rule (March 2026 deck slots): at most one champion, and at most two hero
  or champion cards in all (``deck_violations``).

The module is engine-agnostic: :class:`AbilitySystem` takes the ``Battle`` and
works on it through its public pieces (``units``, ``sides``, ``time_ms``,
``_spawn``). The battle calls :meth:`AbilitySystem.tick` once a step and routes
``activate_ability`` through :meth:`AbilitySystem.activate`; see
`the development notes`.

Other agents plug effects in with :func:`register`::

    from crsim import abilities
    abilities.register("Knight_hero_Ability", on_trigger, can_activate=None)

``on_trigger(ctx)`` runs at the row's ``TriggerDelay``; ``ctx`` is the
:class:`Activation` (unit, battle, row, scheduler helpers, ``deliver()``).
A unit whose ability row has no registered effect is not handled here
(:meth:`AbilitySystem.activate` answers ``None``), so the battle's legacy path
keeps today's behaviour for it.
"""

import glob
import os
import tomllib

TICK_MS = 50
SCALE = 10000  # elixir ten-thousandths, match_side.SCALE

_TABLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tables")


class AbilityRow:
    """One shipped ``[ABILITY.*]`` row, the columns the system reads."""

    __slots__ = ("name", "mana_cost", "cast_ms", "trigger_ms", "cooldown_ms",
                 "max_charges", "refund_window_ms", "refund_until_delivered",
                 "state_duration_ms", "buff", "buff_time_ms", "area_effect_object",
                 "activation_spawn_character", "switch_lanes", "on_activation_action",
                 "source")

    def __init__(self, name, row, source):
        self.name = name
        self.source = source
        self.mana_cost = int(row.get("ManaCost", 0) or 0)
        self.cast_ms = int(row.get("CastTime", 0) or 0)
        self.trigger_ms = int(row.get("TriggerDelay", 0) or 0)
        # An absent Cooldown is 0 (crforge ChampionController.assign reads the
        # row's Cooldown; StatsTags.Cooldown is a UI tag only).
        self.cooldown_ms = int(row.get("Cooldown", 0) or 0)
        self.max_charges = int(row.get("MaxCharges", 0) or 0)
        window = int(row.get("RefundWindow", 0) or 0)
        self.refund_window_ms = window if window > 0 else self.trigger_ms
        self.refund_until_delivered = bool(row.get("RefundUntilDelivered", False))
        self.state_duration_ms = int(row.get("AbilityStateDuration", 0) or 0)
        self.buff = row.get("Buff")
        self.buff_time_ms = int(row.get("BuffTime", 0) or 0)
        self.area_effect_object = row.get("AreaEffectObject")
        self.activation_spawn_character = row.get("ActivationSpawnCharacter")
        self.switch_lanes = bool(row.get("SwitchLanes", False))
        self.on_activation_action = row.get("OnActivationAction")

    def __repr__(self):
        return ("AbilityRow(%s: %d elixir, cast %d, trigger %d, cooldown %d, charges %d)"
                % (self.name, self.mana_cost, self.cast_ms, self.trigger_ms,
                   self.cooldown_ms, self.max_charges))


_LOADED = None


def _load():
    """Reads every [ABILITY.*] row and every unit row's Ability column once."""
    global _LOADED
    if _LOADED is not None:
        return _LOADED
    abilities = {}
    unit_ability = {}
    champions = set()
    tables = {}
    for path in sorted(glob.glob(os.path.join(_TABLES, "*.toml"))):
        with open(path, "rb") as stream:
            document = tomllib.load(stream)
        base = os.path.basename(path)
        tables[base] = document
        for name, row in (document.get("ABILITY") or {}).items():
            if isinstance(row, dict):
                abilities[name] = AbilityRow(name, row, base)
        for section in ("CHARACTER", "EXT", "BUILDING"):
            for name, row in (document.get(section) or {}).items():
                if isinstance(row, dict) and row.get("Ability"):
                    unit_ability[name] = row["Ability"]
    for unit_row, ability_name in unit_ability.items():
        ability = abilities.get(ability_name)
        # A champion: a non-hero table's unit whose ability counts charges.
        # GiantBuffer (automatic buff), MegaMonk and SuperHogRider_Terry (event
        # rows) publish no MaxCharges and are not champions.
        if (ability is not None and ability.max_charges >= 1
                and "hero_form" not in ability.source):
            champions.add(unit_row)
    _LOADED = (abilities, unit_ability, frozenset(champions), tables)
    return _LOADED


def ability_rows():
    """Every shipped [ABILITY.*] row, by name."""
    return _load()[0]


def ability_row(name):
    return _load()[0].get(name)


def table(basename):
    """A parsed shipped table, e.g. ``csv_logic__characters__monk.toml``."""
    return _load()[3][basename]


def champion_rows():
    """The champion unit rows: ArcherQueen, BossBandit, GoldenKnight, ..."""
    return _load()[2]


def ability_of_row(unit_row):
    """The ability row a unit row names, following hero forms; None for none."""
    abilities, unit_ability = _load()[0], _load()[1]
    seen = set()
    row = unit_row
    while row is not None and row not in seen:
        seen.add(row)
        name = unit_ability.get(row)
        if name is not None and name in abilities:
            return abilities[name]
        try:
            from .card_data_all import HERO_FORMS
        except ImportError:
            return None
        row = HERO_FORMS.get(row)
    return None


# -- the registry ---------------------------------------------------------------

class _Effect:
    __slots__ = ("on_trigger", "can_activate")

    def __init__(self, on_trigger, can_activate):
        self.on_trigger = on_trigger
        self.can_activate = can_activate


EFFECTS = {}


def register(row_name, on_trigger, can_activate=None):
    """Plugs an effect into the system.

    ``row_name`` is the ability row (``"GoldenKnightChain"``) or a unit row that
    names one (``"GoldenKnight"``). ``on_trigger(ctx)`` runs at the row's
    TriggerDelay; ``can_activate(battle, unit)`` is an optional precondition, a
    False answer refusing the command as "no target" before anything is paid.
    """
    name = row_name
    if name not in ability_rows():
        ability = ability_of_row(row_name)
        if ability is None:
            raise KeyError("no shipped ability row for %r" % (row_name,))
        name = ability.name
    EFFECTS[name] = _Effect(on_trigger, can_activate)
    return name


def registered(row_name):
    return row_name in EFFECTS


# -- refusal codes ------------------------------------------------------------

OK = "ok"
KING_GONE = "king_gone"
NO_UNIT = "no_unit"
NOT_FOLLOWED = "not_followed"
DEPLOYING = "deploying"  # no longer returned: a deploying body holds its use (R4-4)
CASTING = "casting"
PENDING = "pending"
COOLDOWN = "cooldown"
NO_CHARGES = "no_charges"
CLONE = "clone"
DISABLED = "disabled"
ELIXIR = "elixir"
NO_TARGET = "no_target"


class Slot:
    """One side's slot for one ability row: the followed copy, charges, cooldown."""

    __slots__ = ("side", "ability", "unit", "charges", "cooldown_until_ms",
                 "refund_window_ms", "paid", "pending")

    def __init__(self, side, ability):
        self.side = side
        self.ability = ability
        self.unit = None
        self.charges = 0
        self.cooldown_until_ms = 0
        self.refund_window_ms = 0
        self.paid = 0
        self.pending = False


class Activation:
    """One use of an ability, handed to the effect at its trigger."""

    def __init__(self, system, unit, ability, slot, time_ms):
        self.system = system
        self.battle = system.battle
        self.unit = unit
        self.ability = ability
        self.slot = slot
        self.time_ms = time_ms
        self.delivered = False
        self.carried_cost = 0

    @property
    def side(self):
        return self.unit.side

    def schedule(self, delay_ms, fn, keep_after_death=False):
        """Runs ``fn(ctx)`` ``delay_ms`` after now (the battle's current time)."""
        return self.system.schedule(self.battle.time_ms + delay_ms,
                                    lambda: fn(self), owner=self.unit,
                                    keep_after_death=keep_after_death)

    def deliver(self):
        """ActionAbilityDelivered: a RefundUntilDelivered cost is no longer refundable."""
        self.delivered = True
        self.carried_cost = 0

    def set_pending(self, on):
        """ABILITY_PENDING: the unit holds its ability (Golden Knight waiting for a target)."""
        self.slot.pending = bool(on) and self.slot.unit is self.unit
        self.unit.ability_pending = bool(on)


def _copy_callable(fn, memo):
    """A deep copy of a closure: its cells (and defaults) copied through ``memo``
    so a forked battle's queued action acts on the fork's objects."""
    import copy
    import types
    if not isinstance(fn, types.FunctionType):
        return copy.deepcopy(fn, memo)
    if not fn.__closure__ and not fn.__defaults__:
        return fn
    if id(fn) in memo:
        return memo[id(fn)]
    # The clone is memoised before its cells are filled, so a closure that
    # reaches itself (a self-rescheduling action) ends instead of recursing.
    cells = None
    if fn.__closure__:
        cells = tuple(types.CellType() for _ in fn.__closure__)
    clone = types.FunctionType(fn.__code__, fn.__globals__, fn.__name__, None, cells)
    clone.__kwdefaults__ = fn.__kwdefaults__
    memo[id(fn)] = clone
    if fn.__defaults__:
        clone.__defaults__ = tuple(_copy_callable(value, memo) for value in fn.__defaults__)
    for cell, source in zip(cells or (), fn.__closure__ or ()):
        try:
            cell.cell_contents = _copy_callable(source.cell_contents, memo)
        except ValueError:      # an unbound cell stays unbound
            pass
    return clone


class AbilitySystem:
    """A battle's ability slots, refunds and timed actions."""

    def __init__(self, battle):
        self.battle = battle
        # Built-in effects (champions) register on first use of the system.
        from . import champion_abilities  # noqa: F401  (registers on import)
        from . import hero_abilities  # noqa: F401  (registers on import)
        # The other twelve hero effects (hero_abilities registers none of their
        # rows, the development notes R4-7).
        from . import hero_abilities_more  # noqa: F401  (registers on import)
        self.slots = {}           # (side, ability name) -> Slot
        # unit id -> unit, live units seen. Filled only once a champion/hero
        # body is followed (a slot exists): before that no death can matter, so
        # a step costs one id comparison (see _discover).
        self.known = {}
        self._scan_from = 0       # the battle's next_id at the last look
        self.activations = []     # open Activation records
        self._queue = []          # [fire_ms, seq, fn, owner, keep]
        self._seq = 0
        self.last_refusal = None
        self.log = []             # (time_ms, side, ability, event, amount)
        self.dirty = False        # an effect moved or spawned a body this step

    def __deepcopy__(self, memo):
        """A fork (Bridge.fork deep-copies the battle) re-binds the queued
        actions: they are closures over the battle's units and records, which a
        plain deepcopy would share with the source battle."""
        import copy
        clone = AbilitySystem.__new__(AbilitySystem)
        memo[id(self)] = clone
        for key, value in self.__dict__.items():
            if key == "_queue":
                value = [[e[0], e[1], _copy_callable(e[2], memo),
                          copy.deepcopy(e[3], memo), e[4]] for e in value]
            elif key == "hero_due":
                value = [(copy.deepcopy(ctx, memo), _copy_callable(fn, memo))
                         for ctx, fn in value]
            else:
                value = copy.deepcopy(value, memo)
            setattr(clone, key, value)
        return clone

    # -- the scheduler ---------------------------------------------------------

    def schedule(self, fire_ms, fn, owner=None, keep_after_death=False):
        """Queues ``fn()`` for the first tick at or after ``fire_ms``.

        An owned action is dropped once its owner is dead, unless
        ``keep_after_death`` (StayAfterParentDies, AbortIfInstigatorDies=false).
        Same-time actions run in the order they were queued.
        """
        self._seq += 1
        entry = [fire_ms, self._seq, fn, owner, keep_after_death]
        self._queue.append(entry)
        return entry

    def cancel(self, entry):
        if entry in self._queue:
            self._queue.remove(entry)

    def pending_actions(self):
        return len(self._queue)

    def _run_due(self):
        now = self.battle.time_ms
        guard = 0
        while True:
            due = [e for e in self._queue if e[0] <= now]
            if not due:
                return
            due.sort(key=lambda e: (e[0], e[1]))
            entry = due[0]
            self._queue.remove(entry)
            owner, keep = entry[3], entry[4]
            if owner is not None and not keep and (owner.dead or owner.removed):
                continue
            entry[2]()
            guard += 1
            if guard > 10000:
                raise RuntimeError("ability scheduler runaway")

    # -- discovery, follow and deaths -------------------------------------------

    def ability_of(self, unit):
        """The unit's ability row when the unit is a champion or hero body."""
        if unit.kind not in ("troop", "building"):
            return None
        row = unit.row
        if row in champion_rows() or getattr(unit, "hero_form", False):
            return ability_of_row(row)
        return None

    def _discover(self):
        """Follows new champion/hero bodies; reports units that left since the last look."""
        battle = self.battle
        if not self.slots:
            # No champion or hero body yet: look only at bodies made since the
            # last look. Battle._register appends in id order (ids come from
            # Battle._new_id), so they sit at the end of battle.units.
            start = self._scan_from
            self._scan_from = battle.next_id
            if start == self._scan_from:
                return
            fresh = []
            for unit in reversed(battle.units):
                if unit.id < start:
                    break
                fresh.append(unit)
            for unit in reversed(fresh):
                if unit.dead or unit.removed or unit.id in self.known:
                    continue
                if self.ability_of(unit) is None:
                    continue
                self.known[unit.id] = unit
                self.on_new_unit(unit)
            if self.slots:
                # From now on every death counts (Skeleton King's souls).
                for unit in battle.units:
                    if not unit.dead and not unit.removed:
                        self.known.setdefault(unit.id, unit)
            return
        self._scan_from = battle.next_id
        gone = []
        for unit in self.battle.units:
            if unit.id in self.known:
                continue
            if unit.dead or unit.removed:
                continue
            self.known[unit.id] = unit
            self.on_new_unit(unit)
        for unit_id, unit in list(self.known.items()):
            if unit.dead or unit.removed:
                del self.known[unit_id]
                gone.append(unit)
        for unit in gone:
            self.on_unit_gone(unit)

    def on_new_unit(self, unit):
        ability = self.ability_of(unit)
        if ability is None or ability.name not in EFFECTS:
            return
        if getattr(unit, "is_clone", False):
            # Clone copies never get the ability (AbilityCommand CLONE gate).
            unit.ability_charges = 0
            return
        slot = self.slots.get((unit.side, ability.name))
        if slot is None:
            slot = Slot(unit.side, ability)
            self.slots[(unit.side, ability.name)] = slot
        if slot.unit is not None and slot.unit is not unit:
            slot.unit.ability_charges = 0
        # follow(): charges refilled, cooldown cleared.
        slot.unit = unit
        slot.charges = ability.max_charges
        slot.cooldown_until_ms = 0
        slot.pending = False
        unit.ability_charges = ability.max_charges
        unit.ability_cooldown_until_ms = 0
        unit.ability_pending = False
        for listener in _NEW_UNIT_LISTENERS:
            listener(self, unit)

    def on_unit_gone(self, unit):
        for listener in _DEATH_LISTENERS:
            listener(self, unit)
        for record in list(self.activations):
            if record.unit is not unit:
                continue
            if record.carried_cost and not record.delivered:
                self._refund(record.slot, record.carried_cost, "refund_undelivered")
                record.carried_cost = 0
            self.activations.remove(record)
        for slot in self.slots.values():
            if slot.unit is unit:
                if slot.refund_window_ms >= 1:
                    self._refund(slot, slot.paid, "refund_window")
                    slot.refund_window_ms = 0
                slot.pending = False

    def _refund(self, slot, amount, event):
        if amount < 1:
            return
        from .battle import MAX_MANA
        self.battle.sides[slot.side].gain(amount * SCALE, MAX_MANA)
        self.log.append((self.battle.time_ms, slot.side, slot.ability.name, event, amount))

    # -- the step --------------------------------------------------------------

    def tick(self):
        """One battle step: follow/death bookkeeping, refund windows, due actions.

        The battle calls it after the step's spawns, spells and zones and its
        spatial-index rebuild, before the unit visits. With no champion or hero
        body seen yet and nothing queued, it returns after one id comparison.
        """
        self._discover()
        if not self.slots and not self._queue:
            return
        for slot in self.slots.values():
            if slot.refund_window_ms >= 1 and slot.unit is not None:
                if _casting(slot.unit):
                    slot.refund_window_ms -= TICK_MS
        self.dirty = False
        self._start_deferred_casts()
        self._run_due()
        for listener in _TICK_LISTENERS:
            listener(self)
        if self.dirty:
            # An effect moved or made a body after the step's index rebuild.
            self.battle._rebuild_index()
            self.dirty = False

    def after_units(self):
        """The step's end, after the unit pass: the hero runs and due hero
        effects (hero_abilities). Nothing runs before a body is followed."""
        if not self.slots:
            return
        for listener in _AFTER_UNITS_LISTENERS:
            listener(self)

    # -- the command -----------------------------------------------------------

    def find(self, unit_id):
        for unit in self.battle.units:
            if unit.id == unit_id and not unit.removed:
                return unit
        return None

    def gates(self, unit):
        """The refusal code for a command naming ``unit``, or OK."""
        battle = self.battle
        if unit is None or unit.dead:
            return NO_UNIT
        king = battle.find_king(unit.side)
        if king is None or king.dead or (king.hp is not None and king.hp.hit_points < 1):
            return KING_GONE
        ability = self.ability_of(unit)
        if ability is None:
            return NO_UNIT
        if getattr(unit, "is_clone", False):
            return CLONE
        slot = self.slots.get((unit.side, ability.name))
        if slot is None or slot.unit is not unit:
            return NOT_FOLLOWED
        # crforge AbilityCommand.gates order (traced on client 16.635.1):
        # cooldown, charges, pending, clone (above: a clone is never followed
        # here), disabled, elixir. No deploy gate: a deploying champion passes
        # and its paid use waits for the body to land (activate). CASTING and
        # NO_TARGET are this engine's own, last.
        if battle.time_ms < slot.cooldown_until_ms:
            return COOLDOWN
        if slot.charges == 0:
            return NO_CHARGES
        if slot.pending or getattr(unit, "ability_pending", False):
            return PENDING
        from .entity import has_flag
        if has_flag(unit.entity, "ABILITY_DISABLED"):
            return DISABLED
        if battle.sides[unit.side].whole_elixir() < ability.mana_cost:
            return ELIXIR
        if _casting(unit):
            return CASTING
        if not _deploying(unit) and not self._precondition(unit, ability):
            return NO_TARGET
        return OK

    def _precondition(self, unit, ability):
        """The effect's own can_activate, True when it has none."""
        effect = EFFECTS.get(ability.name)
        if effect is None or effect.can_activate is None:
            return True
        return bool(effect.can_activate(self.battle, unit))

    def handles(self, unit):
        """Whether the command for this unit belongs to this system."""
        if unit is None:
            return False
        ability = self.ability_of(unit)
        return ability is not None and ability.name in EFFECTS

    def activate(self, unit_id):
        """Runs an ability command. True/False, or None when not this system's unit."""
        self._discover()
        unit = self.find(unit_id)
        if not self.handles(unit):
            self.last_refusal = None
            return None
        code = self.gates(unit)
        self.last_refusal = None if code == OK else code
        if code != OK:
            return False
        battle = self.battle
        ability = self.ability_of(unit)
        slot = self.slots[(unit.side, ability.name)]
        now = battle.time_ms
        if ability.mana_cost >= 1:
            battle.sides[unit.side].spend(ability.mana_cost * SCALE)
        slot.paid = ability.mana_cost
        record = Activation(self, unit, ability, slot, now)
        if ability.refund_until_delivered:
            slot.refund_window_ms = 0
            record.carried_cost = ability.mana_cost
        else:
            slot.refund_window_ms = ability.refund_window_ms
        self.activations.append(record)
        slot.cooldown_until_ms = now + ability.cooldown_ms
        if slot.charges > 0:
            slot.charges -= 1
        unit.ability_charges = slot.charges
        unit.ability_cooldown_until_ms = slot.cooldown_until_ms
        self.log.append((now, unit.side, ability.name, "activated", ability.mana_cost))
        if _deploying(unit):
            # crforge CharacterEntity.requestAbility: with the gate shut (the
            # body still deploys, its targeting off) the paid use is left
            # pending, the cooldown paused, and cast on the first step the body
            # has landed (_start_deferred_casts).
            record.set_pending(True)
            unit.ability_deferred = record
            return True
        self._start_cast(record)
        return True

    def _start_cast(self, record):
        """The cast of a paid use: the casting state, then the trigger."""
        battle = self.battle
        unit = record.unit
        ability = record.ability
        now = battle.time_ms
        unit.ability_trigger_until_ms = now + ability.trigger_ms
        if getattr(unit, "hero_form", False):
            # The engine's 1200 speed-budget window over the cast, as the legacy
            # hero path set it (Battle.activate_ability).
            unit.ability_until_ms = now + ability.cast_ms
        # The cast's end (now for CastTime 0, which sets no CASTING state).
        unit.cast_until_ms = now + ability.cast_ms
        if ability.cast_ms > 0:
            from . import state as S
            unit.entity.state = S.CASTING
        effect = EFFECTS[ability.name]
        # TriggerDelay 0 fires in the command's own step; the battle's tick for
        # that step has not run yet when a command is given between steps.
        self.schedule(now + ability.trigger_ms, lambda: effect.on_trigger(record),
                      owner=unit)

    def _start_deferred_casts(self):
        """Casts every use paid while its body deployed, once the body has landed.

        crforge's state visit turns a pending request into the cast on the
        first visit its gate opens; here that is the first step whose tick sees
        the body out of DEPLOYING. An effect with a precondition waits pending
        until it holds (crforge's dash-only gate waits for its reference the
        same way). The cooldown was paused while pending: it runs from the cast.
        """
        for slot in self.slots.values():
            unit = slot.unit
            record = getattr(unit, "ability_deferred", None) if unit is not None else None
            if record is None:
                continue
            if unit.dead or unit.removed:
                unit.ability_deferred = None
                continue
            if _deploying(unit) or not self._precondition(unit, record.ability):
                continue
            unit.ability_deferred = None
            record.set_pending(False)
            if record.ability.cooldown_ms:
                slot.cooldown_until_ms = self.battle.time_ms + record.ability.cooldown_ms
                unit.ability_cooldown_until_ms = slot.cooldown_until_ms
            self._start_cast(record)


def _deploying(unit):
    """The body still deploys (or waits to): its ability gate is shut."""
    from . import state as S
    return unit.entity.state in (S.DEPLOYING, S.WAITING_TO_DEPLOY)


def _casting(unit):
    from . import state as S
    return (unit.entity.state == S.CASTING
            and unit.battle.time_ms < getattr(unit, "cast_until_ms", 0))


# -- listeners the effect modules use ------------------------------------------

_NEW_UNIT_LISTENERS = []
_DEATH_LISTENERS = []
_TICK_LISTENERS = []
_AFTER_UNITS_LISTENERS = []


def on_new_unit(fn):
    """``fn(system, unit)`` for every newly followed champion/hero body."""
    _NEW_UNIT_LISTENERS.append(fn)
    return fn


def on_unit_gone(fn):
    """``fn(system, unit)`` once for every unit that died or left."""
    _DEATH_LISTENERS.append(fn)
    return fn


def on_tick(fn):
    """``fn(system)`` once a step, after the due actions."""
    _TICK_LISTENERS.append(fn)
    return fn


def after_units(fn):
    """``fn(system)`` once a step after the unit pass, once a body is followed."""
    _AFTER_UNITS_LISTENERS.append(fn)
    return fn


# -- damage reduction (Monk), read by the battle's damage entry ----------------

def modify_damage(unit, amount):
    """A hit's amount after the unit's damage reduction.

    crforge BuffComponent.damageReduction: ``(100 - percent) * amount / 100``,
    truncated. The caller floors it at 1 (combat.DamageApplication).
    """
    percent = getattr(unit, "damage_reduction_percent", 0) or 0
    until = getattr(unit, "damage_reduction_until_ms", 0)
    if percent and unit.battle.time_ms < until:
        amount = (100 - percent) * amount // 100
    # Hero Valkyrie's spin: [BUFF.ValkyrieHero_Damage_Reduction_Buff]
    # DamageReduction 15 (hero_abilities.damage_after_reduction).
    taken = getattr(unit, "damage_taken_percent", 100)
    if taken != 100:
        amount = amount * taken // 100
    return amount


# -- deck rule ----------------------------------------------------------------

def champion_row_of_card(card):
    """The champion unit row a card summons, or None."""
    from .card_data_all import SPAWN_ALL, resolve
    rows = champion_rows()
    row = resolve(card)
    if row in rows:
        return row
    for child in (SPAWN_ALL.get(card) or {}).get("children", ()) or ():
        name = resolve(child[0])
        if name in rows:
            return name
    return None


def deck_violations(deck, heroes=()):
    """Why a deck breaks the March-2026 slot rules; an empty list when it is legal.

    Every deck has one Hero slot and one Wild slot (Evo, Hero or Champion), so a
    deck carries at most one champion and at most two hero or champion cards
    (Supercell, March update 2026; crforge Standard1v1Battle.deckChampions refuses
    more than 2).
    """
    problems = []
    champions = [card for card in deck if champion_row_of_card(card)]
    hero_cards = [card for card in deck if card in set(heroes)]
    if len(champions) > 1:
        problems.append("more than one champion: %s" % ", ".join(champions))
    if len(champions) + len(hero_cards) > 2:
        problems.append("more than two hero/champion cards: %s"
                        % ", ".join(champions + hero_cards))
    return problems
