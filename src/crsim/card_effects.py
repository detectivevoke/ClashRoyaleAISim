"""Live battle content the core engine does not model yet.

The real game is the benchmark. Every number here is read from the shipped 16.635.8 rows
(``src/crsim/data/tables``; ``~/.crforge/tables/16.635.8`` for the resolved ``spells_*``
columns the repo does not ship) and checked against the real-game sources named beside it.
Values are scaled with the engine's own rule (``battle._stat``: every row re-based on the
Common curve, level 11 = x2.56).

The content:

- **Void** (``DarkMagic``, 5 elixir): three strikes; each strike counts the enemies in its
  circle and hits every one of them with the tier that count picks (1 / 2-4 / 5+).
- **Vines**: picks the enemy with the most hit points + shield at 900, 1150 and 1400 ms,
  snares it for 2000 ms (no move, no attack), deals 2 hits, pulls an air unit down.
- **Goblin Curse**: every 50 ms for 6 s refreshes a damage-over-time buff with a -15% slow
  on every enemy in its circle, and the curse on every enemy troop; a cursed troop that dies
  leaves a Goblin for the caster.
- **Spirit Empress** (``MergeMaiden``): a variant card; at 6+ elixir it is played as the
  flying ``MergeMaiden_Mounted`` for 6, otherwise as the ground ``MergeMaiden_Normal`` for 3.
- **Ronin**: parries an enemy melee hit once every 3.5 s: takes 0, stuns the attacker for
  500 ms at +50 ms and hits it back for 2x the hit at +300 ms.
- **Mirror**: never in the opening hand (``OmitFromStartingHand``). That rule is
  battle.py's own (``OMIT_FROM_STARTING_HAND`` / ``_omitted_from_opening``, which also
  covers the Elixir Collector); it is not duplicated here.
- **Event-only cards** (Warmth, Wizard Trio, Rocket Silo, Party Rocket): refused on the
  ladder, so nothing is spent or cycled.

``CardEffects`` holds the state and the rules as plain methods that take the battle's
units. Every Battle owns one (``battle.card_effects``) and calls it through the hooks in
battle.py that the development notes lists; each hook is gated by a cheap check, so a
battle without these cards does no extra per-tick work.
"""

import os

from .combat import DamageApplication, within_circle_shape
from .match_side import VariantItem
from .scaling import COMMON

TICK_MS = 50

# -- Void (DarkMagic) -------------------------------------------------------------------
# Rows: SPELL_OTHER.DarkMagic (ManaCost 5, resolved spells_other) and AEO.DarkMagicAOE
# (data/tables/csv_logic__characters__dark_magic.toml): Radius 2500, LifeDuration 4000,
# an ActionLaserBall 500 ms after the start with FirstHitDelay 1000, HitFrequency 1000,
# MaxUnitPerActionList [1, 4]. Each strike spawns a 100 ms buff that deals one hit of
# DamagePerSecond * HitFrequency(100) / 1000: lv3 272, lv2 120, lv1 60 base; crown tower
# CrownTowerDamagePerHit 38 / 20 / 14 base.
# Real game: wiki Void (rev 2026-11-06) level 11: 1 target 696 (crown 97), 2-4 targets 307
# (crown 51), 5+ targets 153 (crown 35), 3 hits; Supercell 2026-10-19 notes "2-4 target
# damage 296 -> 307"; Supercell 2026-08-04 rework to 5 elixir.
VOID_CARD = "DarkMagic"
VOID_RADIUS = 2500
# The laser ball starts 500 ms after the area effect and first fires 1000 ms after that,
# then every 1000 ms while the 4000 ms area effect lives: 1500, 2500, 3500.
VOID_STRIKE_MS = (1500, 2500, 3500)
# The strike's buff deals its one hit two ticks later (crforge
# docs/battle-core-assumptions.md, Dark Magic: "deals one hit two ticks later").
VOID_HIT_DELAY_MS = 100
# (max targets for this tier, damage per hit base, crown tower per hit base)
VOID_TIERS = ((1, 272, 38), (4, 120, 20), (None, 60, 14))

# -- Vines ------------------------------------------------------------------------------
# Rows (data/tables/csv_logic__characters__vines.toml): AEO.Vines_AeO Radius 2500,
# HitSpeedOffset 900, HitSpeed 250, LifeDuration 1400, MaximumTargets 1,
# HitBiggestTargets, OneHitPerTarget; Vines_Apply_Snare_* SpawnTime 2000;
# BUFF.Vines_Trap_Snare_Base DamagePerSecond 60, CrownTowerDamagePerHit 14, HitFrequency
# 1000, Speed/HitSpeed/SpawnSpeedMultiplier -100; ACTION.Vines_Air_To_Ground TotalDuration
# 2000. ManaCost 3 (resolved spells_other).
# Real game: wiki Vines (rev 2026-11-09): 3 elixir, deploy 0.9 s, duration 2 s, radius
# 2.5, 3 targets, "Single: 306 (153x2), Triple: 918 (153x2x3)". The data's 2.0 s is used
# over the older wiki prose's 2.5 s.
VINES_CARD = "Vines"
VINES_RADIUS = 2500
VINES_PICK_MS = (900, 1150, 1400)
VINES_HOLD_MS = 2000
VINES_HIT_FREQUENCY_MS = 1000
VINES_DAMAGE_BASE = 60
VINES_CROWN_BASE = 14

# -- Goblin Curse -----------------------------------------------------------------------
# Rows (data/tables/csv_logic__characters__goblin_curse.toml): AEO.GoblinCurseBase
# Radius 3000, LifeDuration 6000, HitSpeed 50, OnHitAction GoblinCurseCreateBuffs (both
# buffs, SpawnTime 100); BUFF.GoblinCurse DeathSpawn GoblinCurseGoblin (EXT of
# CHARACTER.Goblin) x1, DeathSpawnIsEnemy, DeathSpawnSameLocation, IgnoreBuildings;
# BUFF.GoblinCurseDamage DamagePerSecond 14, CrownTowerDamagePerHit 4, HitFrequency 1000,
# SpeedMultiplier -15, EnableStacking. ManaCost 2 (resolved spells_other).
# Real game: wiki Goblin Curse: 2 elixir, 6 s, radius 3, curse damage 35/s (crown 10/s),
# total 210 (crown 60) at level 11; the Goblin 202 HP, 120 damage.
# Damage amplification: neither BUFF.GoblinCurse nor BUFF.GoblinCurseDamage carries a
# DamageMultiplier column in 16.635.8 and the wiki page lists none, so the live
# amplification is 0%. The hook reads it from this constant so a data change is one edit.
GOBLIN_CURSE_CARD = "GoblinCurse"
GOBLIN_CURSE_RADIUS = 3000
GOBLIN_CURSE_LIFE_MS = 6000
GOBLIN_CURSE_HIT_SPEED_MS = 50
GOBLIN_CURSE_BUFF_MS = 100
GOBLIN_CURSE_DPS_BASE = 14
GOBLIN_CURSE_CROWN_BASE = 4
GOBLIN_CURSE_FREQUENCY_MS = 1000
GOBLIN_CURSE_SPEED = 0.85
GOBLIN_CURSE_AMPLIFICATION_PERCENT = 0
GOBLIN_CURSE_CHILD = "Goblin"

# -- Spirit Empress (MergeMaiden) -------------------------------------------------------
# Row: SPELL_OTHER.MergeMaiden (data/tables/csv_logic__characters__merge_maiden.toml),
# a LogicSpellVariantData with Options MergeMaiden_Mounted (AvailableManaTrigger 6000) and
# MergeMaiden_Normal (3000). crforge LadderMatch.java:73-79: the first option whose
# trigger the elixir reaches, else the last. Real game: wiki Spirit Empress - Air Form
# cost 6, Ground Form cost 3.
SPIRIT_EMPRESS_SPELLINGS = frozenset(("MergeMaiden", "mergemaiden", "Spirit Empress",
                                      "spiritempress"))
# (elixir trigger and cost, row)
SPIRIT_EMPRESS_OPTIONS = ((6, "MergeMaiden_Mounted"), (3, "MergeMaiden_Normal"))

# -- Ronin ------------------------------------------------------------------------------
# Rows (data/tables/csv_logic__characters__ronin.toml): ACTION.ronin_parry (ActionCounter)
# Cooldown 3500, DefenseScalar 0, DeployActive, IncludedFilter ronin_parry_included;
# ronin_reflect_target_group SubActionsDelay [50, 300, 150]: the stun buff (SpawnTime 500,
# HitSpeed -95, Speed -100), then ActionTakeDamage AddedDamage = damage * 2 (Reflected,
# NoScaling). AttackerRangeThreshold is unset, so crforge's default 1800 applies
# (ActionRows.java:4007), and CounterFlying is unset (an air attacker is never parried).
# crforge CharacterEntity.counterHost: only a character, building or tower source, never a
# projectile or area effect. Real game: wiki Ronin "Parry Damage 200%, Parry Cooldown
# 3.5 sec, Target Melee"; 1779 HP, 371 damage at level 11.
RONIN_ROW = "Ronin"
RONIN_PARRY_COOLDOWN_MS = 3500
RONIN_DEFENSE_SCALAR = 0
RONIN_STUN_DELAY_MS = 50
RONIN_STUN_MS = 500
RONIN_REFLECT_DELAY_MS = 300
RONIN_REFLECT_PERCENT = 200
RONIN_RANGE_THRESHOLD = 1800
RONIN_ALWAYS_PARRIED = frozenset(("ThreeMusketeer_Rework_Character_1",
                                  "ThreeMusketeer_Rework_Character_2",
                                  "ThreeMusketeer_Rework_Character_3"))

# -- Event-only cards -------------------------------------------------------------------
# NotVisible = true in the resolved 16.635.8 rows: spells_other.WarmSpell,
# spells_other.GoblinPartyRocket, spells_characters.TriWizards,
# spells_buildings.GoblinRocketSilo. Real game: wiki Warmth (Snowstorm events), Wizard
# Trio (temporary event card 2024-05-27), Rocket Silo ("replaced or removed"), Party
# Rocket (event). Keyed by the card rows and every spelling the catalogue resolves to
# them.
EVENT_ONLY_ROWS = frozenset(("WarmSpell", "GoblinPartyRocket", "TriWizards", "TriWizard",
                             "GoblinRocketSilo"))
EVENT_ONLY_SPELLINGS = frozenset(("Warmth", "warmth", "WarmSpell", "warmspell",
                                  "Wizard Trio", "wizardtrio", "TriWizards", "triwizards",
                                  "Rocket Silo", "rocketsilo", "GoblinRocketSilo",
                                  "goblinrocketsilo", "Party Rocket", "partyrocket",
                                  "GoblinPartyRocket", "goblinpartyrocket"))


def _stat(base, level):
    # Imported lazily: battle imports nothing from here, and the engine's own scaling rule
    # is the one place a level is applied.
    from .battle import _stat as battle_stat
    return battle_stat(base, level, COMMON, 1)


def is_event_only(card):
    """Whether a card is an event-only row the ladder never deals (NotVisible)."""
    if card in EVENT_ONLY_SPELLINGS or card in EVENT_ONLY_ROWS:
        return True
    from .card_data_all import resolve
    return resolve(card) in EVENT_ONLY_ROWS


def spirit_empress_option(elixir):
    """The Spirit Empress option a play at this whole elixir takes: (index, cost, row).

    The first option whose trigger the elixir reaches, else the last (LadderMatch). The
    cost check is the caller's: below 3 the last option is still refused for its cost.
    """
    for index, (trigger, row) in enumerate(SPIRIT_EMPRESS_OPTIONS):
        if elixir >= trigger:
            return index, trigger, row
    index = len(SPIRIT_EMPRESS_OPTIONS) - 1
    trigger, row = SPIRIT_EMPRESS_OPTIONS[index]
    return index, trigger, row


def void_tier(count):
    """(damage base, crown base) of one Void strike on a circle holding ``count`` enemies."""
    for limit, damage, crown in VOID_TIERS:
        if limit is None or count <= limit:
            return damage, crown
    raise AssertionError("unreachable")


def _goblin_curse_ignorers():
    """The character rows whose IgnoreBuff lists GoblinCurse, read from the shipped tables.

    The generator keeps only the first IgnoreBuff entry (VoodooCurse), so card_data_all
    cannot answer this; the rows are read here instead.
    """
    import tomllib
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tables")
    found = set()
    try:
        names = sorted(os.listdir(here))
    except OSError:
        return frozenset()
    for name in names:
        if not name.endswith(".toml"):
            continue
        try:
            with open(os.path.join(here, name), "rb") as handle:
                data = tomllib.load(handle)
        except (OSError, ValueError):
            continue
        for section in ("CHARACTER", "EXT", "BUILDING"):
            for row, columns in (data.get(section) or {}).items():
                if not isinstance(columns, dict):
                    continue
                ignore = columns.get("IgnoreBuff")
                if isinstance(ignore, str):
                    ignore = [ignore]
                if ignore and "GoblinCurse" in ignore:
                    found.add(row)
    return frozenset(found)


GOBLIN_CURSE_IGNORERS = _goblin_curse_ignorers()


class _Curse:
    """One unit's live Goblin Curse instances."""

    __slots__ = ("cursed_until_ms", "caster_side", "level", "damage_until_ms",
                 "next_hit_ms", "damage", "crown")

    def __init__(self):
        self.cursed_until_ms = -1
        self.caster_side = None
        self.level = 11
        self.damage_until_ms = -1
        self.next_hit_ms = None
        self.damage = 0
        self.crown = 0


class CardEffects:
    """The state and the rules of the content above, for one battle."""

    # The spell rows whose cast this module takes over from the generic instant path.
    CAST_ROWS = frozenset((VOID_CARD, VINES_CARD, GOBLIN_CURSE_CARD))

    def __init__(self, battle, ladder=True):
        self.battle = battle
        # Event-only rows are refused only on the ladder; an event battle may allow them.
        self.ladder = ladder
        self.jobs = []          # (due_ms, order, callable)
        self._order = 0
        self.curses = {}        # unit id -> _Curse
        self.parry_ready_ms = {}
        self.grounded = {}      # unit id -> (until_ms, air, z)
        self.goblin_curse_zones = []

    # -- scheduling ---------------------------------------------------------------------

    def schedule(self, due_ms, method, *args):
        """Queues ``self.<method>(*args)`` for ``due_ms``.

        A job is data (a method name and its arguments), not a closure, so a deep copy of
        the battle (Bridge.fork) copies the job's units with it and stepping the fork
        never touches the original.
        """
        self._order += 1
        self.jobs.append((due_ms, self._order, method, args))

    def tick(self):
        """Runs every job due by now, in due-then-scheduled order, then the curse zones."""
        now = self.battle.time_ms
        while True:
            due = [job for job in self.jobs if job[0] <= now]
            if not due:
                break
            due.sort(key=lambda job: (job[0], job[1]))
            first = due[0]
            self.jobs.remove(first)
            getattr(self, first[2])(*first[3])
        self._tick_goblin_curses(now)
        self._tick_grounded(now)

    # -- helpers ------------------------------------------------------------------------

    def _enemies_in(self, side, x, y, radius):
        found = []
        for unit in self.battle.units:
            if unit.dead or unit.removed or unit.side == side or unit.hp is None:
                continue
            if not unit.entity.targetable or getattr(unit, "underground", False):
                continue
            if within_circle_shape(unit.entity, x, y, radius):
                found.append(unit)
        return found

    def _hit(self, unit, amount, attacker):
        """One over-time hit (a buff's hit) on a unit; runs its death."""
        from .battle import UnitDamageQueries
        if unit.dead or unit.removed or unit.hp is None or amount < 1:
            return
        self.battle.hit_id += 1
        result = DamageApplication.over_time(
            unit.hp, amount, UnitDamageQueries(unit, attacker, self.battle.hit_id))
        if result.died:
            self.battle.on_death(unit)

    @staticmethod
    def _crown(unit):
        return unit.kind in ("king", "princess")

    # -- plays --------------------------------------------------------------------------

    def before_play(self, side, card, x, y, delay_ms=0):
        """A play this module decides: True/False, or None to leave it to the engine."""
        battle = self.battle
        if getattr(battle, "_mirror_replay", False):
            return None
        if self.ladder and is_event_only(card):
            return False
        if card in SPIRIT_EMPRESS_SPELLINGS:
            return self._play_spirit_empress(side, card, x, y, delay_ms)
        return None

    def _play_spirit_empress(self, side, card, x, y, delay_ms):
        battle = self.battle
        match_side = battle.sides[side]
        index = battle._deck_index(side, card)
        if index < 0 or match_side.hand.slot_of(index) < 0:
            return False
        elixir = match_side.whole_elixir()
        option, cost, row = spirit_empress_option(elixir)
        if elixir < cost:
            return False
        # The engine's placement (crforge CardPlacement.place through the card's deploy
        # mask): refused, or moved to the nearest legal tile.
        from .deploy_mask import OK, board_from_battle, place
        placement = place(side, card, x, y, board_from_battle(battle))
        if placement.code != OK:
            return False
        x, y = placement.x, placement.y
        match_side.play_variant(VariantItem(index, option, match_side.deck[index], cost, 0))
        battle.plays.append((battle.time_ms + delay_ms, side, card, x, y))
        level = battle._level(side, card)
        # Field 11 names the card played (Unit.played_card), as Battle.play_card does;
        # 7-10 are _tick_spawns' defaults.
        battle.pending_spawns.append((battle.time_ms + delay_ms, side, row, x, y, level, 0,
                                      None, None, False, False, card))
        return True

    # -- casts --------------------------------------------------------------------------

    def cast(self, side, card, x, y, level):
        """Starts a spell this module owns, on the tick the engine would cast it."""
        if card == VOID_CARD:
            self._cast_void(side, x, y, level)
        elif card == VINES_CARD:
            self._cast_vines(side, x, y, level)
        elif card == GOBLIN_CURSE_CARD:
            self._cast_goblin_curse(side, x, y, level)
        else:
            raise ValueError("not a card_effects spell: %r" % (card,))

    def _cast_void(self, side, x, y, level):
        now = self.battle.time_ms
        for offset in VOID_STRIKE_MS:
            self.schedule(now + offset, "_void_strike", side, x, y, level)

    def _void_strike(self, side, x, y, level):
        targets = self._enemies_in(side, x, y, VOID_RADIUS)
        if not targets:
            return
        damage_base, crown_base = void_tier(len(targets))
        damage = _stat(damage_base, level)
        crown = _stat(crown_base, level)
        attacker = self.battle.find_king(side)
        due = self.battle.time_ms + VOID_HIT_DELAY_MS
        for unit in targets:
            amount = crown if self._crown(unit) else damage
            self.schedule(due, "_hit", unit, amount, attacker)

    def _cast_vines(self, side, x, y, level):
        now = self.battle.time_ms
        picked = set()
        for offset in VINES_PICK_MS:
            self.schedule(now + offset, "_vines_pick", side, x, y, level, picked)

    def _vines_pick(self, side, x, y, level, picked):
        candidates = [u for u in self._enemies_in(side, x, y, VINES_RADIUS)
                      if u.id not in picked]
        if not candidates:
            return None
        # HitBiggestTargets: the most hit points plus shield, an equal score to the lower id.
        unit = min(candidates, key=lambda u: (-(u.hp.hit_points + u.hp.shield), u.id))
        picked.add(unit.id)
        self.snare(unit, level, self.battle.find_king(side))
        return unit

    def snare(self, unit, level, attacker):
        """Vines' hold on one unit: 2000 ms of no movement or attack, 2 hits, air pulled down."""
        now = self.battle.time_ms
        until = now + VINES_HOLD_MS
        unit.stun_until_ms = max(unit.stun_until_ms, until)
        amount = _stat(VINES_CROWN_BASE if self._crown(unit) else VINES_DAMAGE_BASE, level)
        for k in range(1, VINES_HOLD_MS // VINES_HIT_FREQUENCY_MS + 1):
            self.schedule(now + k * VINES_HIT_FREQUENCY_MS, "_hit", unit, amount, attacker)
        if unit.entity.air or unit.id in self.grounded:
            previous = self.grounded.get(unit.id)
            air, z = (previous[1], previous[2]) if previous else (True, unit.entity.z)
            self.grounded[unit.id] = (until, air, z)
            unit.entity.air = False
            unit.entity.z = 0

    def _tick_grounded(self, now):
        for unit_id, (until, air, z) in list(self.grounded.items()):
            if now < until:
                continue
            del self.grounded[unit_id]
            for unit in self.battle.units:
                if unit.id == unit_id and not unit.dead:
                    unit.entity.air = air
                    unit.entity.z = z

    def _cast_goblin_curse(self, side, x, y, level):
        # The area effect is admitted at the cast tick's cleanup and first updates on the
        # next tick, then every HitSpeed while it lives.
        start = self.battle.time_ms + TICK_MS
        self.goblin_curse_zones.append({
            "side": side, "x": x, "y": y, "level": level,
            "next_ms": start, "until_ms": start + GOBLIN_CURSE_LIFE_MS - TICK_MS,
            "attacker": self.battle.find_king(side),
        })

    def _tick_goblin_curses(self, now):
        live = []
        for zone in self.goblin_curse_zones:
            while zone["next_ms"] <= now and zone["next_ms"] <= zone["until_ms"]:
                self._goblin_curse_hit(zone, zone["next_ms"])
                zone["next_ms"] += GOBLIN_CURSE_HIT_SPEED_MS
            if zone["next_ms"] <= zone["until_ms"]:
                live.append(zone)
        self.goblin_curse_zones = live
        if not self.curses:
            return
        # The damage buff's hits: the first one HitFrequency after the instance starts.
        keep = {}
        for unit in list(self.battle.units):
            curse = self.curses.get(unit.id)
            if curse is None or unit.dead or unit.removed:
                continue
            keep[unit.id] = curse
            while (curse.next_hit_ms is not None and curse.next_hit_ms <= now
                   and curse.next_hit_ms <= curse.damage_until_ms):
                amount = curse.crown if self._crown(unit) else curse.damage
                curse.next_hit_ms += GOBLIN_CURSE_FREQUENCY_MS
                self._hit(unit, amount, self.battle.find_king(curse.caster_side))
                if unit.dead:
                    break
            if curse.damage_until_ms < now:
                curse.next_hit_ms = None
                if curse.cursed_until_ms < now:
                    # Spent: a later zone hit starts a fresh instance exactly as this
                    # one would restart, so dropping it changes nothing.
                    del keep[unit.id]
        # Only live, unspent curses stay, so the battle's per-tick gate (an empty
        # ``curses``) turns off again once every curse has run out.
        self.curses = keep

    def _goblin_curse_hit(self, zone, now):
        side = zone["side"]
        until = now + GOBLIN_CURSE_BUFF_MS
        damage = _stat(GOBLIN_CURSE_DPS_BASE, zone["level"]) * GOBLIN_CURSE_FREQUENCY_MS // 1000
        crown = _stat(GOBLIN_CURSE_CROWN_BASE, zone["level"])
        for unit in self._enemies_in(side, zone["x"], zone["y"], GOBLIN_CURSE_RADIUS):
            curse = self.curses.setdefault(unit.id, _Curse())
            # GoblinCurseDamage: a fresh instance counts its first hit HitFrequency on; a
            # refresh keeps the instance and its count.
            if curse.next_hit_ms is None or curse.damage_until_ms < now:
                curse.next_hit_ms = now + GOBLIN_CURSE_FREQUENCY_MS
            curse.damage_until_ms = until
            curse.damage = damage
            curse.crown = crown
            curse.caster_side = side
            curse.level = zone["level"]
            unit.apply_status("GoblinCurseDamage", until, GOBLIN_CURSE_SPEED, 1.0,
                              stacking=True, source=id(zone))
            # GoblinCurse (the morph): IgnoreBuildings, and not on a row whose IgnoreBuff
            # lists it.
            if unit.entity.building or unit.row in GOBLIN_CURSE_IGNORERS:
                continue
            curse.cursed_until_ms = until

    def cursed(self, unit):
        curse = self.curses.get(unit.id)
        return curse is not None and curse.cursed_until_ms >= self.battle.time_ms

    def before_death(self, unit):
        """A cursed troop's death leaves a Goblin for the caster, where it stood."""
        if unit.dead or not self.cursed(unit):
            return
        curse = self.curses[unit.id]
        self.battle.pending_spawns.append(
            (self.battle.time_ms, curse.caster_side, GOBLIN_CURSE_CHILD,
             unit.entity.x, unit.entity.y, curse.level, 0))

    # -- direct hits --------------------------------------------------------------------

    def direct_hit(self, attacker, target, damage):
        """The amount a direct hit of ``attacker`` on ``target`` deals after this content."""
        if target is None or attacker is None or target.dead:
            return damage
        if target.row == RONIN_ROW and self._parries(target, attacker):
            return self._parry(target, attacker, damage)
        if GOBLIN_CURSE_AMPLIFICATION_PERCENT and self.cursed(target):
            return damage * (100 + GOBLIN_CURSE_AMPLIFICATION_PERCENT) // 100
        return damage

    def _parries(self, ronin, attacker):
        now = self.battle.time_ms
        if attacker.side == ronin.side or attacker.dead:
            return False
        if self.parry_ready_ms.get(ronin.id, 0) > now:
            return False
        if attacker.row not in RONIN_ALWAYS_PARRIED:
            if attacker.entity.air:
                return False
            # The row's Range, as crforge reads attacker.getData().range().
            if (attacker.config.range or 0) > RONIN_RANGE_THRESHOLD:
                return False
        # Its hit speed must step: a stunned Ronin does not parry.
        if ronin.stun_until_ms > now:
            return False
        return True

    def _parry(self, ronin, attacker, damage):
        now = self.battle.time_ms
        self.parry_ready_ms[ronin.id] = now + RONIN_PARRY_COOLDOWN_MS
        reflected = damage * RONIN_REFLECT_PERCENT // 100
        self.schedule(now + RONIN_STUN_DELAY_MS, "_parry_stun", attacker)
        self.schedule(now + RONIN_REFLECT_DELAY_MS, "_hit", attacker, reflected, ronin)
        return damage * RONIN_DEFENSE_SCALAR // 100

    def _parry_stun(self, attacker):
        if not attacker.dead:
            attacker.stun_until_ms = max(attacker.stun_until_ms,
                                         self.battle.time_ms + RONIN_STUN_MS)
