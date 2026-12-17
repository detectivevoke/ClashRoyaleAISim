"""Card evolutions: the cycle count, the evolved play, the evolved body and a registry.

The real-game rule:

- A deck card in an evolution-capable slot (the Evo slot, or the Wild slot holding an
  evolution) keeps a per-match count that starts at 0.
- A play while the count is below the evolved row's ``DarkElixirCost`` is plain and adds
  one; a play once the count has reached it is played as the evolved row and the count
  goes back to 0. With a cost of 1 every 2nd play is evolved, with 2 every 3rd.
- The evolved play costs the evolved row's ``ManaCost`` (the base cost on all 45 rows).
- A card in both the evolution and the hero slot is always played as its hero form; that
  play resets the count, so it never evolves.
- An evolved Mirror repeats the last card as that card's evolved row, at the Mirror's level
  plus ``MIRROR_EVO_LEVEL_OFFSET`` (1, globals.json), for the Mirror's cost plus the
  evolved row's; after a card without an evolved row it repeats as a plain Mirror does.

The counting itself is ``match_side.MatchSide`` (ported from crforge MatchSide/
LadderMatch @ 1f4243c4). This module adds what the battle needs around it:

- ``EVOLVED_SPELLS``/``evolved_spell``: the 45 live ``spells_evolved`` rows
  (``evolutions/table.py``), by base card;
- ``match_card``/``check_slot_flags``/``evolve_side``: deck cards that carry their evolved
  row and the deck's slot flags;
- ``decide``: the play decision a deck index carries now;
- ``evolved_row``/``evolved_projectile``: an evolved character or projectile row, resolved
  from the shipped ``[EXT.*]`` rows under ``data/tables`` onto their ``Base`` row;
- ``Evolution``/``register``/``registered``: the registry other modules add evolution
  behaviours to (see ``evolutions/cheap.py`` for the pattern);
- ``EvolutionRuntime``: the per-battle object the battle hooks call
 .

An evolved body keeps its base row as ``unit.card`` (so ``card_id`` and the vision class
are unchanged) and the ``*_EV1`` row as ``unit.row``; ``unit.evolved`` is True. An evolved
play is recorded in ``EvolutionRuntime.plays`` and its log/event line carries
``evolved: true``.
"""

import os
import re
import sys
import tomllib
from collections import namedtuple

from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import PROJECTILES as ALL_PROJECTILES
from .card_data_all import resolve as resolve_card_row
from .evolutions.table import EVOLVED_SPELL_ROWS, EvolvedSpell
from .fixedmath import guarded_sum_of_squares, isqrt
from .match_side import EVOLUTION_SLOT, EVOLVED, HERO, HERO_SLOT, MatchCard

__all__ = (
    "EVOLUTION_SLOT", "HERO_SLOT", "EVOLVED", "HERO", "MIRROR_EVO_LEVEL_OFFSET",
    "MAX_EVOLUTION_SLOTS", "EvolvedSpell", "EVOLVED_SPELLS", "evolved_spell",
    "match_card", "check_slot_flags", "evolve_side", "PlayDecision", "decide",
    "evolved_row", "evolved_projectile", "base_row_of", "table_section",
    "Evolution", "register", "unregister", "registered", "registry",
    "EvolutionRuntime",
)

# globals.json MIRROR_EVO_LEVEL_OFFSET (16.635.8): the level an evolved Mirror adds.
MIRROR_EVO_LEVEL_OFFSET = 1
# Since 2026-03-16 a deck has one Evo slot and one Wild slot that may hold an evolution
# (Supercell, March update 2026), so at most two of its cards carry the evolution flag.
MAX_EVOLUTION_SLOTS = 2
# globals.json PROTECTION_CAP_PERCENTAGE (16.635.8): the most a DamageReduction takes off.
PROTECTION_CAP_PERCENT = 100
TICK_MS = 50

# -- the evolved spells ----------------------------------------------------------

EVOLVED_SPELLS = {row.card: row for row in EVOLVED_SPELL_ROWS}
_BY_SPELL = {row.spell: row for row in EVOLVED_SPELL_ROWS}


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


_BY_NORM = {_norm(row.card): row for row in EVOLVED_SPELL_ROWS}
# A deck may name a card by its summoned row ("Skeleton" in the Hog Cycle deck is the
# Skeletons card: card_data.SPAWN["Skeleton"] places 3). A row that two live evolutions
# summon is given to the card whose own spawn is that row; a row another card without a
# live evolution also summons (Minion: Minions and Minion Horde) is not a card name.
_ROW_PREFERENCE = {"Skeleton": "Skeletons"}
_ROW_EXCLUDED = frozenset(("Minion",))


def _by_row():
    rows = {}
    for row in EVOLVED_SPELL_ROWS:
        rows.setdefault(resolve_card_row(row.card), []).append(row)
    out = {}
    for name, found in rows.items():
        if name in _ROW_EXCLUDED:
            continue
        if len(found) == 1:
            out[name] = found[0]
        elif name in _ROW_PREFERENCE:
            out[name] = EVOLVED_SPELLS[_ROW_PREFERENCE[name]]
    return out


_BY_ROW = _by_row()


def evolved_spell(card):
    """The live evolved spell of a card, by its spell name, a display spelling or its
    summoned row; None for a card with no live evolution."""
    if card is None:
        return None
    name = getattr(card, "name", card)
    found = EVOLVED_SPELLS.get(name) or _BY_SPELL.get(name) or _BY_NORM.get(_norm(name))
    if found is not None:
        return found
    row = resolve_card_row(name)
    # The shipped-rows catalogue points a reworked card at its new row (Furnace ->
    # Furnace_rework); its evolution is still keyed by the card's old summoned row.
    return (_BY_ROW.get(name) or _BY_ROW.get(row)
            or _BY_ROW.get(_REWORKED_FROM.get(row)))


# A reworked card's new row -> the row its live evolution (spells_evolved) names.
_REWORKED_FROM = {"Furnace_rework": "FirespiritHut",
                  "ThreeMusketeer_Rework": "ThreeMusketeer"}


# -- deck cards and slot flags ---------------------------------------------------

def match_card(name, cost, **kwargs):
    """A deck's MatchCard that carries its evolved row (as MatchCard.EVO_FORM) when the card
    has a live one, so MatchSide counts and decides for it."""
    spell = evolved_spell(name)
    evolved = ()
    if spell is not None:
        evolved = (MatchCard(spell.spell, spell.mana_cost,
                             dark_elixir_cost=spell.dark_elixir_cost,
                             form=MatchCard.EVO_FORM),)
    return MatchCard(name, cost, evolved_spells=evolved, **kwargs)


def check_slot_flags(flags, deck_size=None):
    """A deck's slot flags, checked: one int per card, at most MAX_EVOLUTION_SLOTS evolution
    flags (the Evo and the Wild slot). Returns them as a list."""
    flags = [int(flag) for flag in flags]
    if deck_size is not None and len(flags) != deck_size:
        raise ValueError("a deck's slot flags are one for each card (%d for %d)"
                         % (len(flags), deck_size))
    if any(flag < 0 or flag & ~(EVOLUTION_SLOT | HERO_SLOT) for flag in flags):
        raise ValueError("a slot flag is EVOLUTION_SLOT, HERO_SLOT, both or 0: %r" % (flags,))
    evolutions = sum(1 for flag in flags if flag & EVOLUTION_SLOT)
    if evolutions > MAX_EVOLUTION_SLOTS:
        raise ValueError("a deck has at most %d evolution slots, not %d"
                         % (MAX_EVOLUTION_SLOTS, evolutions))
    return flags


def evolve_side(match_side, slot_flags):
    """Gives a MatchSide built with plain cards its evolved rows and its slot flags.

    The deck keeps its order, names and costs (the deal reads neither the evolved rows nor
    the flags), and every count starts at 0.
    """
    flags = check_slot_flags(slot_flags, len(match_side.deck))
    match_side.deck = [match_card(card.name, card.cost,
                                  force_to_starting_hand=card.force_to_starting_hand,
                                  omit_from_starting_hand=card.omit_from_starting_hand,
                                  elixir_production_stop_time_ms=card.elixir_production_stop_time_ms,
                                  mirror=card.mirror, variant=card.variant,
                                  mirror_uses_root_spell=card.mirror_uses_root_spell)
                       for card in match_side.deck]
    match_side.slot_flags = flags
    match_side.evolution_counts = [0] * len(flags)
    return match_side


PlayDecision = namedtuple("PlayDecision", ("index", "field", "evolved", "spell", "count", "cost"))


def decide(match_side, index):
    """What a play of the deck card at ``index`` is now: its item's field (0 plain, EVOLVED,
    HERO), whether it is evolved, the evolved spell, the count before it and its cost."""
    item = match_side.item(index)
    evolved = item.field == EVOLVED
    spell = evolved_spell(match_side.deck[index].name) if evolved else None
    return PlayDecision(index, item.field, evolved, spell, item.count, item.cost)


# -- evolved rows from the shipped tables ------------------------------------------

_TABLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tables")
_SECTIONS = None


def _sections():
    global _SECTIONS
    if _SECTIONS is None:
        found = {}
        for name in sorted(os.listdir(_TABLES)):
            if not name.endswith(".toml"):
                continue
            with open(os.path.join(_TABLES, name), "rb") as handle:
                data = tomllib.load(handle)
            for kind, rows in data.items():
                if not isinstance(rows, dict):
                    continue
                for row_name, row in rows.items():
                    if isinstance(row, dict):
                        found.setdefault((kind, row_name), row)
        _SECTIONS = found
    return _SECTIONS


def table_section(kind, name):
    """A raw ``[KIND.name]`` section of the shipped tables (``EXT``, ``BUFF``, ``ACTION``,
    ``AEO``, ``PROJECTILE``, ``VARIABLE``, ...), or None."""
    return _sections().get((kind, name))


def _snake(key):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key).lower()


def _apply(base, value):
    """A column of an EXT row on its base: ``["%", p]`` is p percent of the base,
    truncated; ``["=", v]`` is v; anything else replaces the base."""
    if (isinstance(value, list) and len(value) == 2 and value[0] in ("%", "=")
            and isinstance(value[1], (int, float))):
        if value[0] == "=":
            return value[1]
        if isinstance(base, (int, float)) and not isinstance(base, bool):
            return int(base * value[1] // 100)
        return base
    return value


# The per-level curves a changed base column makes stale: Unit and Projectile scale the
# base column, so the curve is dropped rather than kept wrong.
_CURVES = {"hitpoints": "hitpoints_per_level", "damage": "damage_per_level"}
_ROW_CACHE = {}
_PROJECTILE_CACHE = {}


def _resolve_ext(name, kind_tables, own_kind, cache):
    if name in cache:
        return cache[name]
    ext = table_section("EXT", name)
    raw = table_section(own_kind, name)
    if ext is None and raw is None:
        cache[name] = None
        return None
    if ext is not None:
        base_ref = ext.get("Base", "")
        base_kind, _, base_name = base_ref.partition(".")
        base = _base_row(base_kind, base_name, kind_tables, cache)
        if base is None:
            raise KeyError("%s's Base %r has no row" % (name, base_ref))
        row = dict(base)
        row["base"] = base_name
        for key, value in ext.items():
            if key == "Base":
                continue
            column = _snake(key)
            row[column] = _apply(row.get(column), value)
            if column in _CURVES and row[column] != base.get(column):
                row.pop(_CURVES[column], None)
    else:
        row = {_snake(key): value for key, value in raw.items()}
    row["name"] = name
    cache[name] = row
    return row


def _base_row(kind, name, kind_tables, cache):
    for table in kind_tables:
        found = table.get(name) or table.get(resolve_card_row(name))
        if found:
            return found
    if kind == "PROJECTILE":
        return _resolve_ext(name, (ALL_PROJECTILES,), "PROJECTILE", _PROJECTILE_CACHE)
    return _resolve_ext(name, (ALL_CARDS,), kind or "CHARACTER", cache)


def evolved_row(name):
    """An evolved character or building row (``Knight_EV1``) as the engine's stats dict:
    its ``Base`` row with the EXT columns applied (snake_case), plus ``base`` (the base
    row's name) and ``name``. None when no shipped table names the row."""
    if name in ALL_CARDS and table_section("EXT", name) is None:
        return dict(ALL_CARDS[name], name=name, base=name)
    return _resolve_ext(name, (ALL_CARDS,), "CHARACTER", _ROW_CACHE)


def evolved_projectile(name):
    """A projectile row by name: the generated one, else an EXT row of the shipped tables
    resolved onto its Base (``Archer_EV1_ArrowDoubleDamage``, ``BombSkeletonProjectile_2_EV1``)."""
    if name in ALL_PROJECTILES:
        return ALL_PROJECTILES[name]
    return _resolve_ext(name, (ALL_PROJECTILES,), "PROJECTILE", _PROJECTILE_CACHE)


def base_row_of(name):
    """The base row an evolved row extends (``Knight_EV1`` -> ``Knight``)."""
    row = evolved_row(name)
    return None if row is None else row.get("base", name)


def buff_row(name):
    """A ``[BUFF.name]`` row of the shipped tables, with its columns as published."""
    return table_section("BUFF", name) or {}


# -- the registry ----------------------------------------------------------------

class Evolution:
    """One evolution's behaviour. Subclass it, set ``card`` (the base card's spell name,
    a key of EVOLVED_SPELLS) and override the hooks it needs; ``register`` it.

    Every hook receives the battle's EvolutionRuntime ``rt`` (``rt.battle`` is the battle)
    and is called only for the units this evolution owns: bodies of ``rows()``. Defaults
    do nothing, so an evolution with no override is "rows only": the evolved body with
    its evolved stats and nothing else.
    """

    card = None

    # A registered evolution is a shared singleton (per-unit state lives in the runtime):
    # a forked battle (Bridge.fork's deep copy) must keep pointing at the registered one.
    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    @property
    def spell(self):
        return EVOLVED_SPELLS[self.card]

    def rows(self):
        """The evolved character rows this evolution drives."""
        summon = self.spell.summon_character
        return (summon,) if summon else ()

    # play
    def play_entries(self, rt, decision, entries):
        """The pending spawn entries of an evolved play, rewritten to the evolved rows.
        The default replaces each entry whose name is the base of the summoned row."""
        return rt.default_play_entries(self.spell, entries, self.rows())

    # bodies
    def on_spawn(self, rt, unit):
        pass

    def before_visit(self, rt, unit):
        pass

    def after_visit(self, rt, unit):
        pass

    # combat
    def damage_taken(self, rt, unit, amount):
        return amount

    def hit_allowed(self, rt, unit):
        pass

    def hit_counted(self, rt, unit, target):
        pass

    def attack_action(self, rt, unit, target):
        pass

    def launch(self, rt, unit, target):
        """Fires the unit's shot; True when this evolution fired it."""
        return False

    def projectile_impact(self, rt, unit, projectile):
        pass

    def on_death(self, rt, unit):
        """The unit's death; True replaces the row's own death columns (death spawn)."""
        return False

    def on_cast(self, rt, projectile):
        """An evolved spell play's cast projectile, in the tick it is cast."""

    def battle_tick(self, rt):
        """Once per battle step, at its start, for every registered evolution."""

    # -- the wider hook set ----------------
    # Listener flags: the battle asks the runtime only when some registered evolution
    # listens (EvolutionRuntime keeps the lists), so these cost nothing otherwise.
    listens_impacts = False
    listens_deaths = False

    def models_play(self, spell):
        """Whether an evolved play of ``spell`` is modelled by this evolution."""
        return True

    def phase_tick(self, rt, phase):
        """Once per step at ``phase`` ("start", "after_zones", "after_projectiles", "end")."""
        if phase == "start":
            self.battle_tick(rt)

    def unit_phase_tick(self, rt, unit, phase):
        """Per live body at ``phase`` ("start" or "end"; "visit" is before_visit)."""

    def attack_start(self, rt, unit):
        """A hit of the unit starts (its target let it through)."""

    def on_kill(self, rt, unit, victim):
        """The unit's direct hit killed ``victim``."""

    def projectile_hit(self, rt, owner, target, projectile):
        """A single-target shot of the unit has dealt its damage to ``target``."""

    def any_impact(self, rt, projectile):
        """Any projectile has landed (only for evolutions with listens_impacts)."""

    def after_death(self, rt, unit, killed):
        """After the unit's death columns ran (killed: its hit points reached 0)."""

    def troop_destroyed(self, rt, listener, dead):
        """Another body died while ``listener`` lives (only with listens_deaths)."""

    def child_spawned(self, rt, unit, child):
        """The unit's own spawner made ``child`` in its visit."""

    def damage_forbidden(self, rt, unit):
        return False

    def hit_points_taken(self, rt, unit, amount):
        pass

    def attack_damage(self, rt, unit, base):
        """The damage of the unit's hit, or None for the row's."""
        return None

    def projectile_name(self, rt, unit, target):
        """The projectile row the unit launches at ``target``, or None for its own."""
        return None

    def instant_cast(self, rt, spell):
        """An evolved instant spell's cast (``spell``: side, x, y, level, card); True
        replaces the plain spell."""
        return False


# The hook names of the function form, and the Evolution method each becomes:
#   on_deploy(battle, unit)          -> on_spawn          (an evolved body is made)
#   on_tick(battle, unit[, tick])    -> before_visit / unit_phase_tick (per evolved body)
#   on_tick(battle) / on_battle_tick(battle) -> phase_tick (each step, once)
#       the module's TICK_PHASE / UNIT_TICK_PHASE pick the point in the step
#   on_attack(battle, unit, target)  -> attack_action     (each hit not cancelled)
#   on_attack_start / on_starting_attack(battle, unit)   -> attack_start
#   on_hit / on_dart_hit             -> hit_counted / projectile_hit
#   on_kill(battle, unit, victim)    -> on_kill
#   on_impact(battle, projectile[, target]) or (battle, side, x, y, level)
#                                    -> projectile_impact (a shot of an evolved body lands)
#   on_projectile_impact(battle, projectile) -> any_impact (every impact)
#   on_freeze_impact(battle, unit, x, y)     -> projectile_impact of FREEZE_PROJECTILE
#   on_death(battle, unit) -> bool   -> on_death          (True: base death columns skipped)
#   on_death(battle, unit, killed=)  -> after_death       (after the death columns)
#   on_troop_destroyed / on_object_left(battle, unit, dead) -> troop_destroyed
#   on_child_spawned(battle, unit, child) -> child_spawned
#   on_cast(battle, projectile | spell)   -> on_cast / instant_cast
#   damage_forbidden(battle, unit), on_damage_taken(battle, unit, amount),
#   attack_damage(unit), select_projectile(battle, unit, target), first_arrow(unit)
HOOK_NAMES = ("on_deploy", "on_tick", "on_battle_tick", "on_attack", "on_hit", "on_impact",
              "on_death", "on_cast",
              "on_attack_start", "on_starting_attack", "on_kill", "on_dart_hit",
              "on_projectile_impact", "on_freeze_impact", "on_damage_taken",
              "damage_forbidden", "attack_damage", "attack_range", "on_object_left",
              "on_child_spawned", "on_troop_destroyed", "on_shield_lost", "on_appear",
              "select_projectile", "first_arrow", "on_play")
# Hooks a module may name that no battle point calls (the module drives them from its own
# tick, or its config carries them: the evolved Musketeer's snipe range is its config's
# attack-sequence entry, read by targeting.AttackRange): accepted, listed as not live.
UNWIRED_HOOKS = frozenset(("attack_range", "on_shield_lost", "on_appear"))
META_NAMES = ("evolved_row", "evolved_rows", "evolved_spell", "cycles", "mana_cost",
              "ensure_rows")
TICK_PHASES = ("start", "after_zones", "after_projectiles", "end")
UNIT_TICK_PHASES = ("visit", "start", "end")

# Shared helper kits' own per-step passes (_evo_f_kit.tick_effects, _evo_i_support.run_due),
# by phase; a kit adds itself once with add_kit_tick.
_KIT_TICKS = {phase: [] for phase in TICK_PHASES}


def add_kit_tick(phase, function):
    """Runs ``function(battle)`` once per step at ``phase`` while evolutions are live."""
    if function not in _KIT_TICKS[phase]:
        _KIT_TICKS[phase].append(function)


def _arity(function):
    import inspect
    try:
        parameters = inspect.signature(function).parameters.values()
    except (TypeError, ValueError):
        return 2
    return sum(1 for p in parameters
               if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty)


def _takes(function, name):
    import inspect
    try:
        return name in inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False


class HookEvolution(Evolution):
    """An Evolution built from plain hook functions (the ``register(card, ...)`` forms).

    The functions take the battle, not the runtime (``rt.battle``). ``on_tick`` with one
    parameter is a battle-level tick, with two a per-body tick.
    """

    def __init__(self, card, evolved_row=None, cycles=None, hooks=None, evolved_rows=(),
                 evolved_spell=None, mana_cost=None, ensure_rows=None, module=None):
        self.card = card
        spell = EVOLVED_SPELLS[card]
        if cycles is not None and cycles != spell.dark_elixir_cost:
            raise ValueError("%s: cycles %r, but spells_evolved says %d"
                             % (card, cycles, spell.dark_elixir_cost))
        if mana_cost is not None and mana_cost != spell.mana_cost:
            raise ValueError("%s: mana_cost %r, but spells_evolved says %d"
                             % (card, mana_cost, spell.mana_cost))
        if evolved_spell is not None and evolved_spell != spell.spell:
            raise ValueError("%s: evolved_spell %r, but spells_evolved says %r"
                             % (card, evolved_spell, spell.spell))
        self.evolved_row = evolved_row or spell.summon_character
        rows = [self.evolved_row] if self.evolved_row else []
        rows += [row for row in (evolved_rows or ()) if row and row not in rows]
        self._rows = tuple(rows)
        self.hooks = {name: fn for name, fn in (hooks or {}).items() if fn is not None}
        unknown = set(self.hooks) - set(HOOK_NAMES)
        if unknown:
            raise KeyError("%s: unknown evolution hooks %s (canonical: %s)"
                           % (card, sorted(unknown), ", ".join(HOOK_NAMES)))
        # Rows the generator does not emit yet: the module adds them when its body is
        # made (never at registration, which every battle runs; whole-table pins).
        self.ensure_rows = ensure_rows
        if module is None:
            for fn in self.hooks.values():
                module = sys.modules.get(getattr(fn, "__module__", None) or "")
                if module is not None:
                    break
        self.module = module
        tick_phase = getattr(module, "TICK_PHASE", "start")
        unit_phase = getattr(module, "UNIT_TICK_PHASE", "visit")
        if tick_phase not in TICK_PHASES or unit_phase not in UNIT_TICK_PHASES:
            raise ValueError("%s: tick phases %r / %r" % (card, tick_phase, unit_phase))
        self.tick_phase = tick_phase
        self.unit_tick_phase = unit_phase
        self.tick_after_death = bool(getattr(module, "TICK_AFTER_DEATH", False))
        tick = self.hooks.get("on_tick")
        self._unit_tick = tick if tick is not None and _arity(tick) >= 2 else None
        self._unit_tick_takes_tick = self._unit_tick is not None and _arity(tick) >= 3
        self._battle_ticks = [fn for fn in (self.hooks.get("on_battle_tick"),
                                            tick if self._unit_tick is None else None) if fn]
        impact = self.hooks.get("on_impact")
        self._impact_arity = _arity(impact) if impact is not None else 0
        death = self.hooks.get("on_death")
        self._death_after = death is not None and _takes(death, "killed")
        self.listens_impacts = "on_projectile_impact" in self.hooks
        self.listens_deaths = ("on_troop_destroyed" in self.hooks
                               or "on_object_left" in self.hooks)
        self._freeze = getattr(module, "FREEZE_PROJECTILE", None)
        self.live_hooks = tuple(sorted(set(self.hooks) - UNWIRED_HOOKS))
        self.unwired_hooks = tuple(sorted(set(self.hooks) & UNWIRED_HOOKS))

    def rows(self):
        return self._rows

    def play_entries(self, rt, decision, entries):
        fn = self.hooks.get("on_play")
        if fn is None or not entries:
            return Evolution.play_entries(self, rt, decision, entries)
        # The module makes the evolved play's bodies itself (Evo Skeleton Army's soldiers
        # and general), at the tick the plain bodies would have been made, on the point
        # the play was placed at.
        battle = rt.battle
        first = entries[0]
        when, side, level = first[0], first[1], first[5] if len(first) > 5 else None
        _, _, _, x, y = battle.plays[-1]
        if level is None:
            level = battle._level(side, self.card)
        rt.schedule(max(0, when - battle.time_ms), lambda: fn(battle, side, x, y, level))
        return []

    def _call(self, name, *args, **kwargs):
        fn = self.hooks.get(name)
        return None if fn is None else fn(*args, **kwargs)

    def on_spawn(self, rt, unit):
        self._call("on_deploy", rt.battle, unit)

    def before_visit(self, rt, unit):
        if self._unit_tick is not None and self.unit_tick_phase == "visit":
            # A tick may take a reference itself (the evolved Musketeer's snipe: the
            # targeting setter, then the attack-sequence index of its 30000-range entry,
            # evolutions/musketeer.py); its answer is informational.
            self._unit_tick(rt.battle, unit)

    def unit_phase_tick(self, rt, unit, phase):
        if self._unit_tick is not None and self.unit_tick_phase == phase:
            if self._unit_tick_takes_tick:
                self._unit_tick(rt.battle, unit, rt.battle.tick - 1)
            else:
                self._unit_tick(rt.battle, unit)

    def phase_tick(self, rt, phase):
        if phase == self.tick_phase:
            for fn in self._battle_ticks:
                fn(rt.battle)

    def attack_action(self, rt, unit, target):
        # The function form takes the target body (the combat chain hands a view).
        if target is not None and not hasattr(target, "battle"):
            target = rt.battle.view_unit(target)
        self._call("on_attack", rt.battle, unit, target)

    def attack_start(self, rt, unit):
        self._call("on_starting_attack", rt.battle, unit)
        self._call("on_attack_start", rt.battle, unit)

    def hit_counted(self, rt, unit, target):
        self._call("on_hit", rt.battle, unit, target)

    def on_kill(self, rt, unit, victim):
        self._call("on_kill", rt.battle, unit, victim)

    def projectile_hit(self, rt, owner, target, projectile):
        self._call("on_dart_hit", rt.battle, owner, target)

    def projectile_impact(self, rt, unit, projectile):
        if self._freeze is not None and projectile.name == self._freeze and unit is not None:
            self._call("on_freeze_impact", rt.battle, unit, projectile.x, projectile.y)
        if not self._impact_arity:
            return
        if self._impact_arity >= 5:
            side = getattr(projectile, "side", unit.side if unit is not None else 0)
            level = getattr(projectile, "spell_level", None) or getattr(projectile, "level", 11)
            self._call("on_impact", rt.battle, side, projectile.x, projectile.y, level)
        elif self._impact_arity == 3:
            target = projectile.target
            found = rt.battle.view_unit(target) if target is not None else None
            self._call("on_impact", rt.battle, projectile, found)
        else:
            self._call("on_impact", rt.battle, projectile)

    def any_impact(self, rt, projectile):
        self._call("on_projectile_impact", rt.battle, projectile)

    def on_death(self, rt, unit):
        if self._death_after:
            return False
        return bool(self._call("on_death", rt.battle, unit))

    def after_death(self, rt, unit, killed):
        if self._death_after:
            self._call("on_death", rt.battle, unit, killed=killed)

    def troop_destroyed(self, rt, listener, dead):
        self._call("on_troop_destroyed", rt.battle, listener, dead)
        self._call("on_object_left", rt.battle, listener, dead)

    def child_spawned(self, rt, unit, child):
        self._call("on_child_spawned", rt.battle, unit, child)

    def damage_forbidden(self, rt, unit):
        return bool(self._call("damage_forbidden", rt.battle, unit))

    def hit_points_taken(self, rt, unit, amount):
        self._call("on_damage_taken", rt.battle, unit, amount)

    def attack_damage(self, rt, unit, base):
        fn = self.hooks.get("attack_damage")
        return None if fn is None else fn(unit)

    def projectile_name(self, rt, unit, target):
        fn = self.hooks.get("select_projectile")
        if fn is not None and target is not None:
            return fn(rt.battle, unit, target)
        fn = self.hooks.get("first_arrow")
        return None if fn is None else fn(unit)

    def on_cast(self, rt, projectile):
        self._call("on_cast", rt.battle, projectile)

    def instant_cast(self, rt, spell):
        if "on_cast" not in self.hooks:
            return False
        self._call("on_cast", rt.battle, spell)
        return True


_REGISTRY = {}
_BY_EVOLVED_ROW = {}


def register(evolution, module=None, **kwargs):
    """Registers an evolution under its card, replacing an earlier one of that card.

    Three forms, all the same registry:

    - ``register(EvolutionSubclass)`` or ``register(instance)``: the class form (returns the
      argument, so it works as a class decorator);
    - ``register(card, evolved_row=..., cycles=..., on_deploy=..., on_tick=..., ...)``: hook
      functions by their canonical names (HOOK_NAMES);
    - ``register(card, module)``: an object (a module) whose attributes are those hooks,
      with optional EVOLVED_ROW and CYCLES.
    """
    if isinstance(evolution, str):
        if module is not None:
            hooks = {name: getattr(module, name, None) for name in HOOK_NAMES}
            for meta, attribute in (("evolved_row", "EVOLVED_ROW"), ("cycles", "CYCLES"),
                                    ("evolved_rows", "EVOLVED_ROWS"),
                                    ("evolved_spell", "EVOLVED_SPELL"),
                                    ("mana_cost", "MANA_COST")):
                kwargs.setdefault(meta, getattr(module, attribute, None))
            kwargs.setdefault("ensure_rows", getattr(module, "ensure_rows", None))
        else:
            hooks = {name: kwargs.pop(name) for name in list(kwargs) if name not in META_NAMES}
        if evolution not in EVOLVED_SPELLS:
            # A display or deck spelling of the card ("Furnace" is FirespiritHut).
            found = evolved_spell(evolution)
            if found is None:
                raise KeyError("%r is not a live evolution (spells_evolved 16.635.8)"
                               % (evolution,))
            evolution = found.card
        instance = HookEvolution(evolution, kwargs.get("evolved_row"), kwargs.get("cycles"),
                                 hooks, evolved_rows=kwargs.get("evolved_rows") or (),
                                 evolved_spell=kwargs.get("evolved_spell"),
                                 mana_cost=kwargs.get("mana_cost"),
                                 ensure_rows=kwargs.get("ensure_rows"),
                                 module=module if not isinstance(module, dict) else None)
    else:
        instance = evolution() if isinstance(evolution, type) else evolution
    if instance.card not in EVOLVED_SPELLS:
        raise KeyError("%r is not a live evolution (spells_evolved 16.635.8)" % (instance.card,))
    unregister(instance.card)
    _REGISTRY[instance.card] = instance
    for row in instance.rows():
        _BY_EVOLVED_ROW[row] = instance
        EVOLVED_BODY_ROWS.add(row)
    _relist()
    return instance if isinstance(evolution, str) else evolution


class _Registry:
    """The object a module's ``register(registry)`` function receives."""

    @staticmethod
    def register(evolution, module=None, **kwargs):
        return register(evolution, module, **kwargs)

    @staticmethod
    def unregister(card):
        unregister(card)

    @staticmethod
    def registered(name):
        return registered(name)


REGISTRY = _Registry()


def unregister(card):
    old = _REGISTRY.pop(card, None)
    if old is not None:
        for row in old.rows():
            if _BY_EVOLVED_ROW.get(row) is old:
                del _BY_EVOLVED_ROW[row]
                if row not in _SUMMONED_ROWS:
                    EVOLVED_BODY_ROWS.discard(row)
    _relist()


_IMPACT_LISTENERS = []
_DEATH_LISTENERS = []


def _relist():
    _IMPACT_LISTENERS[:] = [_REGISTRY[card] for card in sorted(_REGISTRY)
                            if _REGISTRY[card].listens_impacts]
    _DEATH_LISTENERS[:] = [_REGISTRY[card] for card in sorted(_REGISTRY)
                           if _REGISTRY[card].listens_deaths]
    _TICKERS.clear()


# Phase -> what the registered evolutions run there, in card order: (function, True) for a
# function of the battle, (bound phase_tick, False) for an evolution with its own.
_TICKERS = {}


def _ticks_at(evolution, phase):
    """The entries that stand for ``evolution.phase_tick(rt, phase)``; none when it would
    do nothing, as for most evolutions."""
    method = getattr(evolution.phase_tick, "__func__", None)
    if method is HookEvolution.phase_tick:
        return [(fn, True) for fn in evolution._battle_ticks if phase == evolution.tick_phase]
    if method is Evolution.phase_tick and (
            phase != "start" or getattr(evolution.battle_tick, "__func__", None)
            is Evolution.battle_tick):
        return []
    return [(evolution.phase_tick, False)]


def _tickers(phase):
    found = _TICKERS.get(phase)
    if found is None:
        found = _TICKERS[phase] = [entry for card in sorted(_REGISTRY)
                                   for entry in _ticks_at(_REGISTRY[card], phase)]
    return found


def registered(name):
    """The Evolution registered for a base card or for an evolved row it drives."""
    _ensure_builtin()
    spell = evolved_spell(name)
    if spell is not None and spell.card in _REGISTRY:
        return _REGISTRY[spell.card]
    found = _BY_EVOLVED_ROW.get(name)
    if found is None and name in _SUMMONED_ROWS:
        # A live evolution's summoned row its module does not name (SkeletonArmy's
        # soldier, GoblinDrill's dig) is still that evolution's body.
        found = _REGISTRY.get(_SUMMONED_ROWS[name].card)
    return found


def registry():
    """The registered evolutions, by base card."""
    _ensure_builtin()
    return dict(_REGISTRY)


_BUILTIN_LOADED = False


def _ensure_builtin():
    global _BUILTIN_LOADED
    if not _BUILTIN_LOADED:
        _BUILTIN_LOADED = True
        from .evolutions import load_builtin
        load_builtin()


# Every live evolution's summoned row: a body of one is an evolved body whether or not a
# behaviour is registered for it.
_SUMMONED_ROWS = {row.summon_character: row for row in EVOLVED_SPELL_ROWS
                  if row.summon_character}
# Every row name ``EvolutionRuntime.owns`` may answer yes for: the summoned rows and the
# rows registered evolutions drive. ``Battle._spawn`` tests membership here first, so a
# battle that never queues an evolved row pays one set lookup per spawn.
EVOLVED_BODY_ROWS = set(_SUMMONED_ROWS)


def remove_runtime_rows():
    """Takes out every row an evolution module added to the shared tables at run time
    (ensure_rows / install_rows), so whole-table pins see the generated tables only. Tests
    that make evolved bodies call it on teardown."""
    from . import evolutions as _package
    _package.load_builtin()
    import pkgutil
    for info in pkgutil.iter_modules(_package.__path__):
        module = sys.modules.get("%s.%s" % (_package.__name__, info.name))
        for name in ("remove_rows", "remove_summon_rows"):
            remove = getattr(module, name, None)
            if callable(remove):
                remove()


# -- the per-battle row overlay ---------------------------------
#
# A few modules derive rows the generator does not emit yet (their RUNTIME_ROWS) and add
# them to the shared tables the first time a battle needs them. Left there, every later
# battle in the process (an RL worker's next episode) would see them. Each battle owns
# the rows it made instead: they are in the shared tables only while that battle is the
# active one (activate_rows, called when a battle is made, steps, plays, or spawns an
# evolved body), and are put away into ``battle.runtime_rows`` when another battle runs.

_GENERATED_ROWS = {"cards": frozenset(ALL_CARDS), "projectiles": frozenset(ALL_PROJECTILES)}
_ROW_TABLES = {"cards": ALL_CARDS, "projectiles": ALL_PROJECTILES}
_managed_cache = None
# Lower-case on purpose: bridge._shared_constants shares every UPPER-case module global
# with a fork, and a battle must never be shared.
_active_battle = [None]


def _managed_rows():
    """((kind, name), ...) every runtime row a module may add (its RUNTIME_ROWS), less the
    ones the generator already ships."""
    global _managed_cache
    if _managed_cache is None:
        _ensure_builtin()
        from . import evolutions as _package
        import pkgutil
        names = []
        for info in sorted(pkgutil.iter_modules(_package.__path__), key=lambda i: i.name):
            module = sys.modules.get("%s.%s" % (_package.__name__, info.name))
            for kind, rows in sorted(getattr(module, "RUNTIME_ROWS", {}).items()):
                names.extend((kind, name) for name in rows
                             if name not in _GENERATED_ROWS[kind])
        _managed_cache = tuple(names)
    return _managed_cache


def _held_rows():
    return {(kind, name): _ROW_TABLES[kind][name] for kind, name in _managed_rows()
            if name in _ROW_TABLES[kind]}


def sync_rows(battle):
    """Records in ``battle.runtime_rows`` the runtime rows it holds now, when it is the
    active battle (Bridge.fork, before copying it)."""
    if _active_battle[0] is battle:
        battle.runtime_rows = _held_rows()


def activate_rows(battle):
    """Makes ``battle`` the one whose runtime rows are in the shared tables: the active
    battle's rows are put away into its ``runtime_rows`` and ``battle``'s are put back."""
    active = _active_battle[0]
    if active is battle:
        return
    from .shared_tables import install_row, remove_installed
    held = _held_rows()
    if active is not None:
        active.runtime_rows = held
        for kind, name in held:
            # Through shared_tables, so its record of installed rows stays bounded.
            remove_installed(_ROW_TABLES[kind], {name})
            _ROW_TABLES[kind].pop(name, None)
    # Rows added while no battle was active (a test's direct ensure_rows) stay, as the
    # new battle's own.
    for (kind, name), row in getattr(battle, "runtime_rows", {}).items():
        install_row(_ROW_TABLES[kind], name, row)
    _active_battle[0] = battle


def is_evolved_row(name):
    """Whether a row is an evolved body (a live evolution's summoned row or a row a
    registered evolution drives): Unit must not take it for a hero form."""
    _ensure_builtin()
    return isinstance(name, str) and (name in _SUMMONED_ROWS or name in _BY_EVOLVED_ROW)


# -- the per-battle runtime --------------------------------------------------------

_InstantCast = namedtuple("InstantCast", ("side", "card", "x", "y", "level", "when"))

EvolvedPlay = namedtuple("EvolvedPlay", ("tick", "time_ms", "side", "card", "field",
                                         "evolved", "spell", "modelled"))


class EvolutionRuntime:
    """What one battle keeps for its evolutions, and the calls its hooks make.

    The battle owns one as ``battle.evolution``; the development notes lists where
    each method is called from. Nothing here runs unless a deck carries an evolution flag
    or an evolved row is spawned, so a battle without evolutions behaves as before.
    """

    def __init__(self, battle):
        _ensure_builtin()
        self.battle = battle
        self.plays = []
        self.unmodelled = []
        self._units = {}
        self._scheduled = []
        self._play_groups = {}
        self._mirror_evolved = None
        self._casts = []
        self._instants = []
        self._kept = []
        self._kept_ids = set()

    # -- the play ------------------------------------------------------------

    def play_card(self, base_play, side, card, x, y, delay_ms=0):
        """A card play through ``base_play`` (Battle.play_card's own body), evolved when the
        card's count has reached its cost: the bodies it queues become the evolved rows."""
        battle = self.battle
        replaying = bool(getattr(battle, "_mirror_replay", False))
        if replaying:
            spell = self._mirror_evolved
            if spell is None:
                return base_play(side, card, x, y, delay_ms)
            return self._evolved_play(base_play, None, spell, side, card, x, y, delay_ms)
        index = battle._deck_index(side, card)
        if index < 0:
            return base_play(side, card, x, y, delay_ms)
        match_side = battle.sides[side]
        decision = decide(match_side, index)
        row = card if card == "Mirror" else resolve_card_row(card)
        if row == "Mirror":
            return self._mirror_play(base_play, match_side, decision, side, card, x, y, delay_ms)
        if not decision.evolved:
            return base_play(side, card, x, y, delay_ms)
        return self._evolved_play(base_play, decision, decision.spell, side, card, x, y,
                                  delay_ms)

    def _evolved_play(self, base_play, decision, spell, side, card, x, y, delay_ms):
        battle = self.battle
        battle._evo_on = True
        evolution = registered(spell.card)
        before = len(battle.pending_spawns)
        before_spells = len(battle.pending_spells)
        placed = base_play(side, card, x, y, delay_ms)
        if not placed:
            return placed
        for entry in battle.pending_spells[before_spells:]:
            # An evolved instant spell (Evo Zap): matched by instant_cast in _tick_spells.
            self.note_instant(spell, entry)
        entries = battle.pending_spawns[before:]
        if evolution is not None:
            rewritten = evolution.play_entries(self, decision, entries)
        else:
            rewritten = self.default_play_entries(spell, entries)
        # A play is modelled when a registered behaviour handles it or its bodies became the
        # evolved rows; an evolved spell with no behaviour yet plays as the plain card.
        modelled = (evolution is not None and evolution.models_play(spell)) or (
            bool(spell.summon_character) and rewritten != list(entries))
        battle.pending_spawns[before:] = rewritten
        if not spell.summon_character:
            # An evolved projectile spell (Goblin Barrel, Snowball): its cast is matched by
            # cast_made in Battle._spawn's spell branch and handed to on_cast.
            for entry in rewritten:
                self.note_cast(spell, entry[1], entry[2], entry[3], entry[4])
        if decision is not None:
            self.plays.append(EvolvedPlay(battle.tick, battle.time_ms + delay_ms, side, card,
                                          decision.field, True, spell.spell, modelled))
        if not modelled:
            self.unmodelled.append(spell.spell)
        return placed

    def _mirror_play(self, base_play, match_side, decision, side, card, x, y, delay_ms):
        # crforge LadderMatch.mirrorItem @ 1f4243c4: an evolved Mirror repeats a last card
        # with an evolved row as that row (at MIRROR_EVO_LEVEL_OFFSET, equal here to the
        # plain MIRROR_LEVEL_OFFSET), and any other last card as a plain Mirror does; its own
        # count resets either way. A plain Mirror after an evolved play repeats the card.
        last = match_side.last_played_copy
        spell = evolved_spell(last.name) if (decision.evolved and last is not None) else None
        self._mirror_evolved = spell
        try:
            placed = base_play(side, card, x, y, delay_ms)
        finally:
            self._mirror_evolved = None
        if placed and decision.evolved:
            # Battle.play_card's MirrorItem carries field 0, so MatchSide.play_mirror left
            # the reached count as it was; an evolved Mirror's play resets it.
            match_side.evolution_counts[decision.index] = 0
            self.plays.append(EvolvedPlay(self.battle.tick, self.battle.time_ms + delay_ms,
                                          side, card, decision.field, True,
                                          EVOLVED_SPELLS["Mirror"].spell, True))
        return placed

    def default_play_entries(self, spell, entries, rows=()):
        """Replaces each queued body of the card's base row with its evolved row.

        The evolved row is the spell's SummonCharacter; a troop evolution whose
        spells_evolved row names none (Giant, Elite Barbarians: the base card's own
        summon is kept) uses the rows its registered evolution drives."""
        summon = spell.summon_character
        if summon:
            candidates = (summon,)
        elif not (spell.projectile or spell.area_effect_object):
            candidates = tuple(row for row in rows if self.owns(row))
        else:
            candidates = ()
        if not candidates:
            return list(entries)
        bases = []
        for row in candidates:
            base = base_row_of(row)
            if base is not None and base not in (b for b, _ in bases):
                bases.append((base, row))
        out = []
        for entry in entries:
            name = entry[2]
            resolved = resolve_card_row(name)
            for base, row in bases:
                if name == base or resolved == base:
                    entry = entry[:2] + (row,) + entry[3:]
                    break
            out.append(entry)
        return out

    # -- bodies --------------------------------------------------------------

    def owns(self, name):
        """Whether a queued body name is an evolved row this runtime makes."""
        if not isinstance(name, str):
            return False
        if name in _SUMMONED_ROWS or name in _BY_EVOLVED_ROW:
            return evolved_row(name) is not None
        return False

    def owns_ext(self, name):
        """Whether a row the generated tables lack is a shipped EXT row this runtime can
        build (an evolved body's own spawn, Witch_EV1_Healing_Skeleton)."""
        if not isinstance(name, str) or table_section("EXT", name) is None:
            return False
        if resolve_card_row(name) in ALL_CARDS:
            # An alias of a generated row (SkeletonContainerNew): the plain spawn path.
            return False
        try:
            return evolved_row(name) is not None
        except KeyError:
            return False

    def evolution_of(self, unit):
        return getattr(unit, "evolution", None)

    def activate(self):
        """Turns the battle's evolution passes on (a play or an evolved body does it
        itself; a test that drives a module's effect by hand calls this)."""
        self.battle._evo_on = True

    def adopt(self, unit, card=None):
        """Makes an existing body the evolved one of ``card`` (default its own card):
        its evolution's hooks run for it from now on and its on_deploy runs now. The
        body keeps the row it was built from (a module test's base body)."""
        evolution = registered(card or unit.card)
        if evolution is None:
            raise KeyError("no registered evolution for %r" % (card or unit.card,))
        unit.evolved = True
        unit.evolution = evolution
        rows = evolution.rows()
        unit.evolved_row = getattr(evolution, "evolved_row", None) or (rows[0] if rows else None)
        self.activate()
        evolution.on_spawn(self, unit)
        return unit

    def spawn_unit(self, side, row, x, y, level=None, wait_ms=0, deploy_ms=None,
                   fly_from=None, spawn_immune=False, group=None):
        """Makes one evolved body: a Unit built from the evolved row, with the base row as
        its card. ``group`` is the spawn group it joins (a row with GroupMaxSize)."""
        from . import battle as B
        battle = self.battle
        activate_rows(battle)
        owner = registered(row)
        ensure = getattr(owner, "ensure_rows", None)
        if ensure is not None:
            # The module's own rows (until the generator emits them); remove_runtime_rows
            # takes them out again.
            ensure()
        data = evolved_row(row)
        if data is None:
            raise KeyError("no shipped row for the evolved body %r" % (row,))
        base = data.get("base", row)
        if level is None:
            level = battle._level(side, base)
        # A SpawnAttach base keeps its riders on the evolved body (Evo Goblin Giant's
        # two Spear Goblins: SpearGoblinGiant_EV1 is SpearGoblinGiant with only the
        # prestige skins blanked), made before it as Battle._spawn makes them.
        from . import riders as _riders
        made_riders = (_riders.make_riders(battle, side, base, x, y, level, deploy_ms)
                       if wait_ms <= 0 and base != row and _riders.rider_spec(base) is not None
                       else [])
        unit = self.build_unit(row, side, x, y, level, wait_ms=wait_ms, deploy_ms=deploy_ms)
        tunnelled = battle._tunnel_from_king(unit, side, x, y)
        if fly_from is not None:
            from_x, from_y = fly_from
            unit.entity.prev_x = from_x
            unit.entity.prev_y = from_y
            unit.entity.x = from_x
            unit.entity.y = from_y
            unit.movement.target_x = x
            unit.movement.target_y = y
            unit.movement.block_countdown = isqrt(guarded_sum_of_squares(x - from_x,
                                                                         y - from_y)) // 250
            unit.movement.pushback_budget = 250
        if spawn_immune:
            unit.spawn_immune = True
            unit.spawn_immune_until_ms = battle.time_ms + 2 * TICK_MS
        battle._register(unit)
        if made_riders:
            _riders.attach(unit, made_riders)
        if tunnelled:
            battle._start_tunnel(unit)
        battle._evo_on = True
        self._join_group(unit, data, group)
        if unit.evolution is not None:
            unit.evolution.on_spawn(self, unit)
        return unit

    def build_unit(self, row, side, x, y, level, wait_ms=0, deploy_ms=None):
        """The Unit of an evolved row, not registered and its on_spawn not run."""
        from . import battle as B
        data = evolved_row(row)
        base = data.get("base", row)
        inserted = row not in B.ALL_CARDS
        if inserted:
            B.ALL_CARDS[row] = data
        try:
            unit = B.Unit(self.battle, self.battle._new_id(), side,
                          "building" if data.get("is_building") else "troop",
                          x, y, row, level=level, row_override=row, wait_ms=wait_ms,
                          deploy_ms=deploy_ms)
        finally:
            if inserted:
                del B.ALL_CARDS[row]
        unit.card = base
        unit.entity.name = base
        unit.evolved = True
        unit.evolved_row = row
        unit.evolution = registered(row)
        return unit

    def _join_group(self, unit, data, group):
        if not (data.get("group_max_size") or 0):
            return
        if group is None:
            # The bodies of one card play are one group (crforge's card group chain).
            key = (unit.side, unit.evolved_row, self.battle.tick)
            group = self._play_groups.setdefault(key, [])
        group.append(unit)
        self.state(unit)["group"] = group

    def group_size(self, unit):
        """How many bodies the unit's group holds: a dead one counts until it is removed."""
        group = self.state(unit).get("group")
        if group is None:
            return 0
        return sum(1 for member in group if not member.removed)

    def state(self, unit):
        """The evolution's own per-unit state."""
        found = self._units.get(unit.id)
        if found is None:
            found = {}
            self._units[unit.id] = found
        return found

    # -- the tick ------------------------------------------------------------

    def schedule(self, delay_ms, action):
        """Runs ``action()`` at the start of the first tick ``delay_ms`` or more from now."""
        self._scheduled.append((self.battle.time_ms + delay_ms, len(self._scheduled), action))

    def begin_tick(self):
        """The start of a battle step (phase "start")."""
        self.phase("start")

    def phase(self, phase):
        """One point of the step (TICK_PHASES). At "start": the kits' passes, every
        registered evolution's battle tick (card order), the scheduled actions due, then
        each live evolved body's "start" tick. At "end" (after the step): each body's
        "end" tick, the battle ticks, then the kits. Elsewhere: the battle ticks."""
        battle = self.battle
        if phase == "start":
            for function in _KIT_TICKS["start"]:
                function(battle)
        if phase == "end":
            self._unit_phase("end")
        for tick, plain in _tickers(phase):
            if plain:
                tick(battle)
            else:
                tick(self, phase)
        if phase == "start":
            if self._scheduled:
                now = battle.time_ms
                due = sorted(entry for entry in self._scheduled if entry[0] <= now)
                self._scheduled = [entry for entry in self._scheduled if entry[0] > now]
                for _, _, action in due:
                    action()
            self._unit_phase("start")
        elif phase != "end":
            for function in _KIT_TICKS[phase]:
                function(battle)
        if phase == "end":
            for function in _KIT_TICKS["end"]:
                function(battle)

    def _unit_phase(self, phase):
        for unit in list(self.battle.units):
            evolution = unit.evolution
            if evolution is None:
                continue
            if getattr(evolution, "tick_after_death", False):
                if unit.id not in self._kept_ids:
                    self._kept_ids.add(unit.id)
                    self._kept.append(unit)
                continue
            if not unit.dead and not unit.removed:
                evolution.unit_phase_tick(self, unit, phase)
        for unit in list(self._kept):
            # An evolution whose per-body tick outlives the body (Evo P.E.K.K.A drops
            # its souls, Evo Royal Ghost's summons still come; TICK_AFTER_DEATH).
            unit.evolution.unit_phase_tick(self, unit, phase)

    def before_visit(self, unit):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.before_visit(self, unit)

    def after_visit(self, unit):
        evolution = self.evolution_of(unit)
        if evolution is not None and not unit.removed:
            evolution.after_visit(self, unit)

    # -- combat --------------------------------------------------------------

    def damage_taken(self, unit, amount):
        evolution = self.evolution_of(unit)
        if evolution is None:
            return amount
        return evolution.damage_taken(self, unit, amount)

    def hit_allowed(self, unit):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.hit_allowed(self, unit)

    def hit_counted(self, attacker, target):
        evolution = self.evolution_of(attacker) if attacker is not None else None
        if evolution is not None:
            evolution.hit_counted(self, attacker, target)

    def attack_action(self, unit, target):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.attack_action(self, unit, target)

    def launch(self, unit, target):
        evolution = self.evolution_of(unit)
        return bool(evolution is not None and evolution.launch(self, unit, target))

    def death(self, unit):
        """An evolved body's death; True when its evolution replaces the death columns."""
        evolution = self.evolution_of(unit)
        return bool(evolution is not None and evolution.on_death(self, unit))

    def after_death(self, unit, killed):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.after_death(self, unit, killed)

    def troop_destroyed(self, dead):
        """Any body's death: every live evolved body whose evolution listens hears it."""
        if not _DEATH_LISTENERS:
            return
        for listener in list(self.battle.units):
            evolution = listener.evolution
            if (evolution is not None and evolution.listens_deaths and listener is not dead
                    and not listener.dead):
                evolution.troop_destroyed(self, listener, dead)

    def attack_start(self, unit):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.attack_start(self, unit)

    def killed(self, unit, victim):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.on_kill(self, unit, victim)

    def projectile_hit(self, owner, target, projectile):
        evolution = self.evolution_of(owner)
        if evolution is not None:
            evolution.projectile_hit(self, owner, target, projectile)

    def any_impact(self, projectile):
        for evolution in _IMPACT_LISTENERS:
            evolution.any_impact(self, projectile)

    def child_spawned(self, unit, child):
        evolution = self.evolution_of(unit)
        # A played Evo Witch spawns Witch_EV1_Healing_Skeleton: its body's card is
        # "Skeleton" and its row is the spawn character, so match either.
        spawn_child = getattr(unit, "spawn_child", None)
        if evolution is not None and spawn_child in (child.card, child.row):
            evolution.child_spawned(self, unit, child)

    def damage_forbidden(self, unit):
        evolution = self.evolution_of(unit)
        return bool(evolution is not None and evolution.damage_forbidden(self, unit))

    def hit_points_taken(self, unit, amount):
        evolution = self.evolution_of(unit)
        if evolution is not None:
            evolution.hit_points_taken(self, unit, amount)

    def attack_damage(self, unit, base):
        evolution = self.evolution_of(unit)
        return None if evolution is None else evolution.attack_damage(self, unit, base)

    def projectile_name(self, unit, target):
        evolution = self.evolution_of(unit)
        return None if evolution is None else evolution.projectile_name(self, unit, target)

    def note_instant(self, spell, entry):
        """An evolved play's queued instant spell (a pending_spells entry)."""
        self._instants.append((spell, entry[:5]))

    def instant_cast(self, side, card, x, y, level, when):
        """An instant spell is cast; True when an evolved play's evolution replaced it."""
        for index, (spell, key) in enumerate(self._instants):
            if key == (when, side, card, x, y):
                del self._instants[index]
                evolution = registered(spell.card)
                if evolution is None:
                    return False
                cast = _InstantCast(side, card, x, y, level, when)
                return bool(evolution.instant_cast(self, cast))
        return False

    def note_cast(self, spell, side, row, x, y):
        """An evolved spell play's queued cast, matched by ``cast_made`` when it is cast."""
        self._casts.append((spell, side, row, x, y))

    def cast_made(self, side, row, x, y, projectiles):
        """A cast's projectiles, just added; an evolved play's go to its on_cast."""
        for index, (spell, c_side, c_row, c_x, c_y) in enumerate(self._casts):
            if (c_side, c_row, c_x, c_y) == (side, row, x, y):
                del self._casts[index]
                evolution = registered(spell.card)
                if evolution is not None:
                    for projectile in projectiles:
                        projectile.evolved = True
                        projectile.evolution = evolution
                        evolution.on_cast(self, projectile)
                return True
        return False

    def projectile_impact(self, projectile):
        owner = projectile.owner
        evolution = self.evolution_of(owner) if owner is not None else None
        if evolution is None:
            evolution = getattr(projectile, "evolution", None)
        if evolution is not None:
            evolution.projectile_impact(self, owner, projectile)

    # -- helpers for evolutions ----------------------------------------------

    def launch_as(self, unit, target, projectile_name):
        """Fires the unit's shot with another projectile row; returns the projectile."""
        battle = self.battle
        kept = unit.projectile
        unit.projectile = projectile_name
        count = len(battle.projectiles)
        try:
            battle.launch_projectile(unit, target)
        finally:
            unit.projectile = kept
        made = battle.projectiles[count:]
        for projectile in made:
            self.dress_projectile(projectile, projectile_name, unit.level)
        return made[-1] if made else None

    def dress_projectile(self, projectile, name, level):
        """Gives a Projectile the columns of a row the generated table may lack (an EXT
        projectile), at a level; the pending damage it registered follows its damage."""
        from .battle import _rarity, _stat
        row = evolved_projectile(name)
        if row is None:
            raise KeyError("no projectile row %r" % (name,))
        before = projectile.damage
        projectile.speed = row.get("speed", 600) or 600
        projectile.radius = row.get("radius", 0) or 0
        projectile.homing = bool(row.get("homing", False))
        projectile.pushback = row.get("pushback", 0) or 0
        projectile.crown_percent = row.get("crown_tower_damage_percent", 0) or 0
        projectile.hits_air = bool(row.get("aoe_to_air", False))
        projectile.hits_ground = bool(row.get("aoe_to_ground", True))
        projectile.damage = _stat(row.get("damage", 0), level, _rarity(row.get("base", name)),
                                  row.get("damage_mode", 1) or 1)
        projectile.evolved_row = row
        target = projectile.target
        if target is not None and projectile.damage != before:
            entity = target.entity
            entity.pending_damage_amount = max(
                0, entity.pending_damage_amount + projectile.damage - before)
        return projectile
