"""Tower troops: each player's princess-slot selection and the tower level it stands at.

A player picks one tower troop (a support card) before the battle; it stands on both
princess-slot towers, and the king tower is unchanged. Sources, in the order
the development notes ranks them:

1. Real game: the Clash Royale wiki's Tower Princess / Cannoneer / Dagger Duchess / Royal Chef
   stat tables.
2. The shipped 16.635.8 tables: ``support_cards`` (selection -> StatCharacter, Rarity,
   SpawnGroup), ``support_rarities`` (RelativeLevel, LevelCount), ``spawn_groups`` (placement)
   and the character rows in ``data/tables/csv_logic__characters__{princesstower,cannoneer,
   dagger_duchess,chef_tower}.toml``.
3. crforge @ 1f4243c4 ``SideSetup.towerLevel`` (crforge's docs/environment.md "Side setups"), which runs
   these rows; measured with ``tools/crforge_oracle.py`` (see the tests).

Level. The princess slots stand at the tower troop's own level, not the king's. The level is
counted from 1 across all rarities and must lie within the selection's rarity:
``RelativeLevel + 1 .. RelativeLevel + LevelCount`` (Princess 1-16, Cannoneer 6-16, Dagger
Duchess and Royal Chef 9-16). Every tower-troop row declares the Common rarity, so the stats
are packed on the Common table at that absolute level.

Scaling. Hit points scale on the tower curve for every tower troop. Damage scales on the
tower curve only where the projectile row sets ``DamageScalingMode = "PrincessTower"``
(Tower Princess, Royal Chef); the Cannoneer's and the Dagger Duchess's projectiles set no
mode and scale like a card's. That is the shipped data and it reproduces the wiki exactly:
Cannoneer 320 at level 11 (tower curve would give 272), Dagger Duchess 107.

Current real-game stats (settled 2026-12-01; test_tower_troops.CurrentRealGameStats pins them
at every level): Princess 3052 HP / 109 per 0.8 s, Cannoneer 2616 / 320 per 2.2 s, Dagger Duchess
2768 / 107 per 0.5 s burst, Royal Chef 2703 / 109 per 1.0 s, all range 7.5; King Tower 4824 /
109 per 1.0 s, range 7.0 (level 11). Real footage matches every non-Princess full HP read
(Chef 16 = 4302, Duchess 15/16 = 4013/4406, Cannoneer 14/15/16 = 3456/3792/4164). Royal Chef
hit-point history at level 11: 2834 in the pre-release build (creator previews published
2024-12-12, e.g. YouTube INj52zO7M3A / FugnB1anRc4: the footage's "2834"), cut to 2703 before
launch (emergency adjustment announced 2024-12-12); +8 % to 2921 in May 2025; -7 % back to 2703
on 2025-10-24 (Supercell "October Balance Changes"). So 2834 is neither the live value nor an
event (event modes double the towers: Princess 11 = 6104); the table stays at 2703. The
Season 90 WIP (posted 2026-11-20, due ~2026-12-07) only slows the Chef's cooking (first cook
7 -> 15 s, attacking 38 -> 76 s) and is not live; this module keeps the live 7 s / 23 s / 38 s.

This module keeps the battle-facing logic out of battle.py: ``tower_slot`` answers what the
tower-construction loop builds, ``configure_tower`` finishes a built tower, and the runs that
need a per-tick update (Dagger Duchess charges, Royal Chef cooking) are driven by
``TowerTroopRuns``.
"""

from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import PROJECTILES as ALL_PROJECTILES
from .scaling import (CARD_DAMAGE, COMMON, KING_HITPOINTS, STANDARD, TOWER_DAMAGE,
                      TOWER_HITPOINTS, PackedLevel, scale)

# --- The support cards (shipped support_cards / support_rarities, 16.635.8) ------------------


class TowerTroop:
    """One selectable support card: the row it puts on both princess slots and its levels."""

    __slots__ = ("name", "princess_row", "king_row", "rarity", "relative_level",
                 "level_count")

    def __init__(self, name, princess_row, king_row, rarity, relative_level, level_count):
        self.name = name
        self.princess_row = princess_row
        self.king_row = king_row
        self.rarity = rarity
        self.relative_level = relative_level
        self.level_count = level_count

    @property
    def min_level(self):
        """The lowest level the selection's rarity takes, counted from 1."""
        return self.relative_level + 1

    @property
    def max_level(self):
        """The highest level the selection's rarity takes, counted from 1."""
        return self.relative_level + self.level_count

    def __repr__(self):
        return "TowerTroop(%r)" % (self.name,)


# support_rarities: Common 0/16, Epic 5/11, Legendary 8/8 (RelativeLevel / LevelCount).
# The Royal Chef's spawn group puts ChefTowerKing on the king slot; that row is EXT Base
# KingTower with the cooking action added (chef_tower.toml), so its stats are the KingTower's.
PRINCESS = "King_PrincessTowers"
CANNONEER = "King_CannonTowers"
DAGGER_DUCHESS = "King_KnifeTowers"
ROYAL_CHEF = "King_ChefTowers"

TOWER_TROOPS = {
    PRINCESS: TowerTroop(PRINCESS, "PrincessTower", "KingTower", "Common", 0, 16),
    CANNONEER: TowerTroop(CANNONEER, "Cannoneer", "KingTower", "Epic", 5, 11),
    DAGGER_DUCHESS: TowerTroop(DAGGER_DUCHESS, "DaggerDuchess", "KingTower", "Legendary", 8, 8),
    ROYAL_CHEF: TowerTroop(ROYAL_CHEF, "ChefTower", "KingTower", "Legendary", 8, 8),
}

# The shipped GoblinQueen_SpawnAbility row is NotInUse; it is refused, not built.
NOT_IN_USE = frozenset({"GoblinQueen_SpawnAbility"})

DEFAULT_SELECTION = PRINCESS
DEFAULT_SELECTIONS = (DEFAULT_SELECTION, DEFAULT_SELECTION)

# Plain names a caller may use for a selection, besides the support-card names above: the
# in-game names, the characters' rows, and the vision detector's tower classes
# (vision/harness/class_map.py TOWERS, dataset_classes.py "royal-chef"). Matched after
# ``_plain`` drops case, spaces, hyphens and underscores, so "Dagger Duchess",
# "dagger-duchess-tower" and "DAGGER_DUCHESS" all name King_KnifeTowers. The Princess's row
# name "PrincessTower" stays refused (test_unknown_and_not_in_use_selections_are_refused):
# a selection names the support card or the troop, not the KingTower-paired row.
_PLAIN_NAMES = {
    PRINCESS: ("Tower Princess", "Princess", "queen-tower", "Queen Tower"),
    CANNONEER: ("Cannoneer", "cannoneer-tower", "Cannon Towers"),
    DAGGER_DUCHESS: ("Dagger Duchess", "dagger-duchess-tower", "Knife Towers"),
    ROYAL_CHEF: ("Royal Chef", "royal-chef", "Royal Chef Tower", "Chef Tower",
                 "Chef Towers"),
}


def _plain(name):
    return "".join(ch for ch in name.lower() if ch not in " -_")


ALIASES = {}
for _name, _plains in _PLAIN_NAMES.items():
    ALIASES[_plain(_name)] = _name
    for _p in _plains:
        ALIASES[_plain(_p)] = _name
del _name, _plains, _p


def selection_name(selection):
    """The support-card name a selection names (plain names accepted), or the input unchanged
    when it names none (``tower_troop`` then refuses it)."""
    if isinstance(selection, str) and selection not in TOWER_TROOPS:
        return ALIASES.get(_plain(selection), selection)
    return selection


def tower_troop(selection):
    """The support card a selection names; raises ValueError for one the battle does not build.

    A selection is a support-card name (``King_KnifeTowers``), a ``TowerTroop``, None (the
    Princess) or a plain name (``ALIASES``: "Dagger Duchess", "dagger-duchess-tower", ...).
    """
    if selection is None:
        selection = DEFAULT_SELECTION
    if isinstance(selection, TowerTroop):
        return selection
    if selection in NOT_IN_USE:
        raise ValueError("tower troop %r is NotInUse in the shipped support_cards table"
                         % (selection,))
    troop = TOWER_TROOPS.get(selection_name(selection))
    if troop is None:
        raise ValueError("unknown tower troop %r; one of %s"
                         % (selection, ", ".join(sorted(TOWER_TROOPS))))
    return troop


def _as_level(level, what):
    """A level as an int; ValueError for a float, a bool or anything not an integer."""
    import operator
    if isinstance(level, bool):
        raise ValueError("%s level must be an integer, got %r" % (what, level))
    try:
        return operator.index(level)
    except TypeError:
        raise ValueError("%s level must be an integer, got %r" % (what, level)) from None


# The King Tower (KingTower row, Common table) takes levels 1..16 in the real game; since the
# 2026-05-26 update its level follows the player's card-level thresholds, apart from the
# tower troop's own level, so a battle takes the two separately (``king_levels`` /
# ``tower_levels``).
KING_ROW = "KingTower"
KING_MIN_LEVEL = 1
KING_MAX_LEVEL = 16


def check_king_level(level):
    """Raises ValueError when a king level is not an integer in 1..16; returns it."""
    level = _as_level(level, "king")
    if not KING_MIN_LEVEL <= level <= KING_MAX_LEVEL:
        raise ValueError("the King Tower takes levels %d..%d, got %d"
                         % (KING_MIN_LEVEL, KING_MAX_LEVEL, level))
    return level


def check_level(selection, level):
    """Raises ValueError when a level is outside the selection's rarity (support_rarities)."""
    troop = tower_troop(selection)
    level = _as_level(level, "tower")
    if not troop.min_level <= level <= troop.max_level:
        raise ValueError("%s (%s) takes tower levels %d..%d, got %d"
                         % (troop.name, troop.rarity, troop.min_level, troop.max_level, level))
    return level


def resolve(tower_troops=None, tower_levels=None, king_levels=(11, 11)):
    """Both sides' (TowerTroop, tower level), defaulting to the Princess at the king's level.

    The default keeps every existing battle as it was: the Princess at ``king_levels``.
    The king levels are checked too (``check_king_level``: an integer in 1..16 per side),
    whether or not the princess slots borrow them.
    """
    kings = tuple(king_levels)
    if len(kings) != 2:
        raise ValueError("king_levels names one entry per side")
    for king in kings:
        check_king_level(king)
    selections = tuple(tower_troops) if tower_troops is not None else DEFAULT_SELECTIONS
    levels = tuple(tower_levels) if tower_levels is not None else kings
    if len(selections) != 2 or len(levels) != 2:
        raise ValueError("tower_troops and tower_levels name one entry per side")
    out = []
    for side in range(2):
        troop = tower_troop(selections[side])
        out.append((troop, check_level(troop, levels[side])))
    return tuple(out)


def tower_slot(tower_troops, tower_levels, king_levels, side, kind):
    """What the tower-construction loop builds on one slot: ``(row, level)``.

    ``kind`` is "princess" or "king". The king keeps its own level; the princess slots take
    the selection's row at the tower level.
    """
    troop, level = resolve(tower_troops, tower_levels, king_levels)[side]
    if kind == "king":
        return troop.king_row, check_king_level(king_levels[side])
    return troop.princess_row, level


# --- Stats -------------------------------------------------------------------------------


def _row(name):
    row = ALL_CARDS.get(name)
    if row is None:
        raise KeyError("no shipped row %r" % (name,))
    return row


def damage_mode(projectile):
    """The scaling mode of a tower projectile's damage: the tower curve only for
    ``DamageScalingMode = "PrincessTower"`` (generated as ``damage_mode`` 5)."""
    row = ALL_PROJECTILES.get(projectile, {})
    return TOWER_DAMAGE if row.get("damage_mode") == TOWER_DAMAGE else CARD_DAMAGE


def princess_stats(selection, level):
    """``(hit points, shot damage)`` of a selection's princess-slot tower at a tower level."""
    troop = tower_troop(selection)
    check_level(troop, level)
    row = _row(troop.princess_row)
    packed = PackedLevel.from_level(level, COMMON)
    hp = scale(STANDARD, row["hitpoints"], packed, TOWER_HITPOINTS, COMMON)
    projectile = row["projectile"]
    base = ALL_PROJECTILES[projectile]["damage"]
    return hp, scale(STANDARD, base, packed, damage_mode(projectile), COMMON)


def king_stats(level):
    """``(hit points, shot damage)`` of the King Tower at a king level (both on the king
    curves: KING_HITPOINTS, and KingProjectile's damage mode KING_DAMAGE)."""
    level = check_king_level(level)
    row = _row(KING_ROW)
    packed = PackedLevel.from_level(level, COMMON)
    hp = scale(STANDARD, row["hitpoints"], packed, KING_HITPOINTS, COMMON)
    projectile = ALL_PROJECTILES[row["projectile"]]
    return hp, scale(STANDARD, projectile["damage"], packed, projectile["damage_mode"], COMMON)


# --- Dagger Duchess: the charge counter (BUILDING.DaggerDuchess.OnStartingAction) ----------

# dagger_duchess.toml: ActionBurstAttack MaxChargeCount 8, RechargeTime 900, RechargeIncrement
# 1, AttackSequenceIndices [2, 0, 1, 0, 1, 0, 1, 0], DepletedAttackSequenceIndex 3; the
# building's AttackSequenceList HitSpeedMultiplier [100, 100, 70, 90], AttackSequenceMode None.
DUCHESS_MAX_CHARGES = 8
DUCHESS_RECHARGE_MS = 900
DUCHESS_RECHARGE_INCREMENT = 1
DUCHESS_SEQUENCE_INDICES = (2, 0, 1, 0, 1, 0, 1, 0)
DUCHESS_DEPLETED_INDEX = 3
DUCHESS_HIT_SPEED_MULTIPLIERS = (100, 100, 70, 90)

STEP_MS = 50


class BurstAttack:
    """The Dagger Duchess's charge counter, a line-for-line port of crforge
    battle/action/BurstAttack.java (Run) @ 1f4243c4.

    It starts full. A landed hit that ends an attack spends one charge (``attack_ended``);
    the hit that spends the last one marks the run depleted. Each step (``update``): while the
    tower attacks (targeting on, attack timer above 0) or holds every charge the recharge timer
    is cleared; otherwise it takes the 50 ms step scaled as the attack timer is, and past the
    recharge time the charges rise by the increment, clearing the mark at two or more. With
    no charge the tower carries NO_ATTACK. With targeting on it sets the attack sequence index:
    the depleted index while marked, else ``indices[charges - 1]`` (``indices[0]`` at one charge
    or none), whose entry sets the hit speed (100, 100, 70 or 90 percent of the step).

    ``host`` answers ``targeting_active()``, ``attack_timer_ms()``, ``time_step(ms)``,
    ``set_attack_sequence_index(i)`` and ``set_no_attack(flag)``.
    """

    def __init__(self, host, max_charges=DUCHESS_MAX_CHARGES, recharge_ms=DUCHESS_RECHARGE_MS,
                 increment=DUCHESS_RECHARGE_INCREMENT, indices=DUCHESS_SEQUENCE_INDICES,
                 depleted_index=DUCHESS_DEPLETED_INDEX):
        self.host = host
        self.max_charges = max_charges
        self.recharge_time_ms = recharge_ms
        self.increment = increment
        self.indices = tuple(indices)
        self.depleted_index = depleted_index
        self.charges = max_charges
        self.recharge_ms = 0
        self.depleted = False

    def update(self):
        host = self.host
        active = host.targeting_active()
        attacking = active and host.attack_timer_ms() > 0
        if attacking or self.charges >= self.max_charges:
            self.recharge_ms = 0
        else:
            self.recharge_ms += host.time_step(STEP_MS)
            if self.recharge_ms > self.recharge_time_ms:
                raised = self.charges + self.increment
                self.charges = min(self.max_charges, raised)
                if self.charges >= 2:
                    self.depleted = False
                self.recharge_ms = (self.recharge_ms - self.recharge_time_ms
                                    if raised < self.max_charges else 0)
        host.set_no_attack(self.charges == 0)
        if not active or not self.indices:
            return
        if self.depleted:
            index = self.depleted_index
        else:
            at = min(self.charges - 1, len(self.indices) - 1) if self.charges > 1 else 0
            index = self.indices[at]
        host.set_attack_sequence_index(index)

    def attack_ended(self):
        if self.charges <= 0:
            return
        self.charges -= 1
        self.depleted = self.depleted_index > 0 and self.charges == 0


class UnitBurstHost:
    """What a BurstAttack run reads of and does to a battle tower (crforge
    WorldEntity.burstAttackHost).

    NO_ATTACK: crforge's run sets the tag in its step and the tower reads it when the next
    step's tags are folded in. Here the runs update before ``Battle.step`` (TowerTroopRuns),
    which is that next step, so the tag goes straight onto the tower's flags. Measured against
    crforge (a Giant walking into the left Duchess, tools/crforge_oracle.py driver): the
    landed-hit gaps are 9, 10, 9, 10, 9, 10, 14 then 30, 30, 31, 31 ... in both engines; a
    tag held back one more step gives 32, 32, 33, 33 instead.
    """

    def __init__(self, unit):
        self.unit = unit

    def targeting_active(self):
        return bool(self.unit.target.targeting_component_active)

    def attack_timer_ms(self):
        return self.unit.target.attack_timer_ms

    def time_step(self, step_ms):
        return self.unit._scale_attack_time(step_ms)

    def set_attack_sequence_index(self, index):
        if 0 <= index < self.unit.target.config.attack_sequence_length:
            self.unit.target.attack_sequence_index = index

    def set_no_attack(self, flag):
        entity = self.unit.entity
        bit = getattr(entity.flag_bits, "no_attack", 0)
        if flag:
            entity.flags |= bit
        else:
            entity.flags &= ~bit


def _duchess_config(config):
    from .targeting_config import AttackSequenceEntry
    entries = [AttackSequenceEntry(hit_speed_multiplier=m)
               for m in DUCHESS_HIT_SPEED_MULTIPLIERS]
    return config.copy(attack_sequence_length=len(entries),
                       attack_sequence_step_ids=list(range(len(entries))),
                       attack_sequence_entries=entries)


_LISTENING_QUERIES = {}


def _listening_hit_queries(unit, run):
    """The unit's hit queries, also telling ``run`` of every landed hit that ends an attack
    (HitApplication's attackEnded notice, which a listed charge counter hears)."""
    base = type(unit.hit_queries)
    cls = _LISTENING_QUERIES.get(base)
    if cls is None:
        class ListeningHitQueries(base):
            burst_run = None

            def hit_listeners(self):
                return True

            def attack_ended(self):
                self.burst_run.attack_ended()

        cls = _LISTENING_QUERIES[base] = ListeningHitQueries
    queries = cls(unit)
    queries.burst_run = run
    return queries


# --- Royal Chef: cooking and the level-up pancake (chef_tower.toml) ---------------------

# ACTION.ChefTower_CookingAction (ActionChefTower), run by the king EXT.ChefTowerKing.
CHEF_START_COOKING_DELAY_MS = 7000
CHEF_CONTRIBUTION_NEEDED = 23000
CHEF_BAR_SCALE = 20
CHEF_CONTRIBUTION_BASELINE = 600
CHEF_CONTRIBUTION_IDLE = 200
CHEF_CONTRIBUTION_ATTACKING = 0
CHEF_CONTRIBUTION_DESTROYED = 0
CHEF_MIN_CURRENT_HP_THRESHOLD = 0
CHEF_MIN_MAX_HP_THRESHOLD = 2
CHEF_MIN_CURRENT_HP_PERCENT = 33
CHEF_DEPRIORITIZE_BUFFED = True
CHEF_PANCAKE_THROW_DELAY_MS = 250
CHEF_PANCAKE_START_OFFSET = 200
CHEF_PANCAKE_THROW_DELAY_THRESHOLD_MS = 500
CHEF_WAIT_PANCAKE_THROW_AFTER_ATTACK_MS = 100
# FinishWhenBothTowersLost is not in the row; crforge's loader default is true.
CHEF_FINISH_WHEN_BOTH_TOWERS_LOST = True
PANCAKE = "ChefTower_pancake_projectile"
SPATULA = "ChefTower_spatula_projectile"
LEVEL_BUFF = "ChefTower_increase_level_buff"
# The state a cooking candidate is skipped in (SPAWN_PATHFIND).
_SKIPPED_STATE = 6
NONE = -1

# The Chef's two projectiles (EXT Base PROJECTILE.MusketeerProjectile, chef_tower.toml) are
# emitted by tools/generate_card_data.py into card_data_all. The spatula's DamageScalingMode
# "PrincessTower" is damage_mode 5 (TOWER_DAMAGE).


class ChefCooking:
    """The Royal Chef's cooking run on its king, a port of crforge
    battle/action/ChefCooking.java (Run) @ 1f4243c4.

    Each step: through the start delay it only counts down. A throw waiting counts down and
    goes on the step that finds 50 or less, choosing the target again if it left; it starts
    the pancake from the chosen tower and takes a full bar off. Otherwise the bar gains the
    baseline plus each princess tower's idle or attacking contribution, scaled as the tower's
    hit speed is, plus the destroyed contribution per tower short of two; a full bar
    (23000 x 20) instead tries a throw. With no tower left the run finishes.

    The target is the friendly troop with the fewest pancakes, then the most hit points
    (shields counted), skipping state 6, a maximum at most the scaled 2, current hit points at
    most the scaled 0 or under 33 percent of the maximum. The tower is an idle one before an
    attacking one, then the nearer. ``host`` is a ``BattleCookingHost`` or any object with its
    methods.
    """

    def __init__(self, host):
        self.host = host
        self.full = CHEF_CONTRIBUTION_NEEDED * CHEF_BAR_SCALE
        self.delay_ms = CHEF_START_COOKING_DELAY_MS
        self.bar = 0
        self.tower_id = NONE
        self.throw_ms = -1
        self.target_id = NONE
        self.finished = False
        self.thrown = []

    def update(self):
        if self.finished:
            return
        host = self.host
        if self.delay_ms >= 1:
            self.delay_ms -= STEP_MS
            return
        if self.throw_ms >= 0:
            old = self.throw_ms
            self.throw_ms = old - STEP_MS
            if old > STEP_MS:
                return
            if self.target_id == NONE:
                self.target_id = self.choose_target()
                if self.target_id == NONE:
                    return
            self.throw_ms = -1
            if not host.found(self.tower_id):
                return
            self.thrown.append(host.throw_at(self.tower_id, self.target_id,
                                             CHEF_PANCAKE_START_OFFSET))
            self.bar -= self.full
            return
        add = CHEF_CONTRIBUTION_BASELINE
        towers = host.towers()
        for tower in towers:
            contribution = (CHEF_CONTRIBUTION_ATTACKING if host.attacking(tower)
                            else CHEF_CONTRIBUTION_IDLE)
            add += host.scaled(tower, contribution)
        count = len(towers)
        if count == 0 and CHEF_FINISH_WHEN_BOTH_TOWERS_LOST:
            self.finished = True
            return
        if self.bar >= self.full:
            self._try_throw()
            return
        self.bar = self.bar + add + CHEF_CONTRIBUTION_DESTROYED * (2 - count)

    def object_left(self, left_id):
        if left_id == self.target_id:
            self.target_id = NONE

    def _try_throw(self):
        host = self.host
        target = self.choose_target()
        if target == NONE:
            return
        tower = self.choose_tower(target)
        if tower == NONE or not host.found(tower):
            return
        if not host.throw_allowed(tower, CHEF_WAIT_PANCAKE_THROW_AFTER_ATTACK_MS,
                                  CHEF_PANCAKE_THROW_DELAY_THRESHOLD_MS):
            return
        self.target_id = target
        self.tower_id = tower
        self.throw_ms = CHEF_PANCAKE_THROW_DELAY_MS

    def choose_target(self):
        host = self.host
        best = NONE
        best_current = 0
        best_buffs = 0x7FFFFFFF
        for id_ in host.candidates():
            if host.state(id_) == _SKIPPED_STATE or not host.has_hit_points(id_):
                continue
            maximum = host.maximum(id_)
            if maximum <= host.scaled_threshold(id_, CHEF_MIN_MAX_HP_THRESHOLD):
                continue
            current = host.current(id_)
            if current <= host.scaled_threshold(id_, CHEF_MIN_CURRENT_HP_THRESHOLD):
                continue
            if current * 100 // maximum < CHEF_MIN_CURRENT_HP_PERCENT:
                continue
            buffs = host.buff_count(id_)
            if CHEF_DEPRIORITIZE_BUFFED and buffs > best_buffs:
                continue
            if current > best_current or (CHEF_DEPRIORITIZE_BUFFED and buffs < best_buffs):
                best = id_
                best_current = current
                best_buffs = buffs
        return best

    def choose_tower(self, target):
        host = self.host
        best = NONE
        best_distance = 0x7FFFFFFF
        best_attacking = True
        for tower in host.towers():
            distance = host.squared_distance(tower, target)
            attacking = host.attacking(tower)
            if ((distance < best_distance and attacking == best_attacking)
                    or (not attacking and best_attacking)):
                best = tower
                best_distance = distance
                best_attacking = attacking
        return best


class Pancake:
    """A pancake in flight: homing at the pancake row's speed from its start point; on arrival
    it gives the target one level-up buff. Moved as Battle._tick_projectiles moves a homing
    shot.

    It flies in ``TowerTroopRuns.pancakes``, not ``battle.projectiles``: the runs move it at the
    top of the step, the order measured against crforge, and ``_tick_projectiles`` would move it
    again. Observers read it through ``projectiles_in_view`` instead; for them it carries a
    projectile's ``id`` / ``owner`` / ``name`` / ``dead`` / ``damage``. Its id is negative (the
    throwing king's side and a per-king count), so it takes nothing from the battle's id
    stream and never collides with a unit's or a shot's.
    """

    name = PANCAKE
    damage = 0

    def __init__(self, target, x, y, thrown_tick, owner=None, id_=0):
        self.target = target
        self.x = x
        self.y = y
        self.speed = ALL_PROJECTILES[PANCAKE]["speed"]
        self.thrown_tick = thrown_tick
        self.landed = False
        self.landed_tick = None
        self.owner = owner
        self.id = id_

    @property
    def dead(self):
        return self.landed

    def advance(self, battle):
        from .fixedmath import div_or_zero, guarded_sum_of_squares, isqrt
        target = self.target
        if target.dead or target.removed:
            self.landed = True
            return
        tx, ty = target.entity.x, target.entity.y
        dx, dy = tx - self.x, ty - self.y
        distance = isqrt(guarded_sum_of_squares(dx, dy))
        if distance <= self.speed:
            self.x, self.y = tx, ty
            self.landed = True
            self.landed_tick = battle.tick + 1
            target.pancakes = getattr(target, "pancakes", 0) + 1
            set_level(target, target.level + 1)
        else:
            self.x += div_or_zero(dx * self.speed, distance)
            self.y += div_or_zero(dy * self.speed, distance)


def set_level(unit, level):
    """A unit's level change, as crforge WorldEntity.changeLevel @ 1f4243c4 makes it: damage
    and maximum hit points at the new level, the current hit points keeping their share
    (never lowered on a rise, never below 1 on a fall), the decay step worked out again."""
    from .battle import ALL_CARDS as _ALL, CARDS as _CARDS, _rarity, _stat
    from .evolution import evolved_row
    from .hit_points import HitPoints
    delta = level - unit.level
    if delta == 0:
        return
    if unit.kind in ("king", "princess"):
        raise NotImplementedError("changing a crown tower's level is not established")
    data = _CARDS.get(unit.card) or _ALL.get(unit.row) or evolved_row(unit.row) or {}
    rarity = _rarity(unit.row)
    unit.level = level
    unit.damage = _stat(data.get("damage", 0), level, rarity, 1)
    hp = unit.hp
    if hp is None:
        return
    old_maximum = hp.maximum
    maximum = _stat(data.get("hitpoints", 0), level, rarity, 2)
    hp.maximum = maximum
    hp.team_pools = [maximum, maximum]
    if unit.life_time > 0:
        hp.decay_step = HitPoints.decay_step_of(maximum, unit.life_time)
        unit.decay_step = hp.decay_step
    share = hp.hit_points * 100000 // old_maximum
    rescaled = maximum * share // 100000
    hp.hit_points = max(hp.hit_points if delta >= 1 else 1, rescaled)


class BattleCookingHost:
    """What a cooking run asks of the battle around its king (crforge TowerEntity.cookingHost).
    Objects are named by their battle units' ids."""

    def __init__(self, battle, king):
        self.battle = battle
        self.king = king
        self.thrown_count = 0

    def _unit(self, id_):
        for unit in self.battle.units:
            if unit.id == id_ and not unit.removed:
                return unit
        return None

    def towers(self):
        return [u.id for u in self.battle.units
                if u.kind == "princess" and u.side == self.king.side
                and not u.dead and not u.removed]

    def attacking(self, tower_id):
        from . import state as S
        return self._unit(tower_id).entity.state == S.ATTACKING

    def scaled(self, tower_id, contribution):
        return self._unit(tower_id)._scale_attack_time(contribution)

    def candidates(self):
        """friendly_troops_for_chef_giant_buffer: the king's team's characters that are not
        buildings, hidden, without hit points, the king or princess towers, nor tagged
        NO_GIANTBUFFER_CHEF_ENCHANTMENT; in the battle's unit order."""
        from .entity import has_flag
        out = []
        for u in self.battle.units:
            if u.side != self.king.side or u.dead or u.removed or u.hp is None:
                continue
            e = u.entity
            if e.building or e.crown_tower or not e.targetable:
                continue
            if has_flag(e, "UNTARGETABLE") or has_flag(e, "NO_GIANTBUFFER_CHEF_ENCHANTMENT"):
                continue
            out.append(u.id)
        return out

    def found(self, id_):
        unit = self._unit(id_)
        return unit is not None and not unit.dead

    def state(self, id_):
        return self._unit(id_).entity.state

    def has_hit_points(self, id_):
        return self._unit(id_).hp is not None

    def maximum(self, id_):
        hp = self._unit(id_).hp
        return hp.maximum + hp.shield_maximum

    def current(self, id_):
        hp = self._unit(id_).hp
        return hp.hit_points + hp.shield

    def scaled_threshold(self, id_, base):
        from .battle import _rarity, _stat
        unit = self._unit(id_)
        return _stat(base, unit.level, _rarity(unit.row), 2)

    def buff_count(self, id_):
        return getattr(self._unit(id_), "pancakes", 0)

    def squared_distance(self, tower_id, id_):
        a, b = self._unit(tower_id).entity, self._unit(id_).entity
        return min((a.x - b.x) ** 2 + (a.y - b.y) ** 2, 0x7FFFFFFF)

    def throw_allowed(self, tower_id, wait_after_attack_ms, threshold_ms):
        from . import state as S
        tower = self._unit(tower_id)
        t = tower.target
        if not t.targeting_component_active or tower.entity.state != S.ATTACKING:
            return True
        config = t.config
        if config.load_time - t.load_timer_ms <= wait_after_attack_ms:
            return False
        hit_speed = config.hit_speed
        attack_time = t.attack_timer_ms
        return hit_speed - (attack_time - attack_time // hit_speed * hit_speed) > threshold_ms

    def throw_at(self, tower_id, target_id, start_offset):
        from .fixedmath import div_or_zero, isqrt
        tower = self._unit(tower_id).entity
        target = self._unit(target_id)
        dx = target.entity.x - tower.x
        dy = target.entity.y - tower.y
        length = isqrt(dx * dx + dy * dy)
        if length != 0:
            dx = div_or_zero(start_offset * dx, length)
            dy = div_or_zero(dy * start_offset, length)
        self.thrown_count += 1
        id_ = -(1 + self.king.side + 2 * self.thrown_count)
        return Pancake(target, tower.x + dx, tower.y + dy, self.battle.tick + 1,
                       owner=self.king, id_=id_)


def configure_tower(unit, selection):
    """Finishes a built crown tower for its selection (a no-op for the Princess and the
    Cannoneer). A Dagger Duchess slot gets its four-entry attack sequence and its charge
    counter (``unit.burst_run``); a Royal Chef king gets its cooking run
    (``unit.cooking_run``). ``TowerTroopRuns`` updates both each step."""
    troop = tower_troop(selection)
    unit.tower_troop = troop.name
    if troop.name == DAGGER_DUCHESS and unit.kind == "princess":
        config = _duchess_config(unit.target.config)
        unit.config = config
        unit.target.config = config
        unit.view.config = config
        unit.burst_run = BurstAttack(UnitBurstHost(unit))
        unit.hit_queries = _listening_hit_queries(unit, unit.burst_run)
    if troop.name == ROYAL_CHEF and unit.kind == "king":
        unit.cooking_run = ChefCooking(BattleCookingHost(unit.battle, unit))
    return unit


# --- The per-step runs ------------------------------------------------------------------


class TowerTroopRuns:
    """The tower-troop runs that need a per-step update, for one battle.

    ``Battle.step`` calls ``update`` at the top of each tick (after the game-over return,
    before the tick's passes): pancakes in flight move, then the Duchess counters and the
    Chef's cooking. ``battle.tick`` during an update is the tick the step is about to
    produce, minus one; a pancake's ``thrown_tick``/``landed_tick`` name the tick produced
    by that step. ``Battle`` builds one only when a tower carries a run (``for_battle``), so
    a Princess/Cannoneer battle pays nothing per tick.
    """

    def __init__(self, battle):
        self.battle = battle
        self.pancakes = []
        self.landed = []
        # Crown towers are built once, so the units carrying a run are fixed.
        self.hosts = [u for u in battle.units
                      if getattr(u, "burst_run", None) is not None
                      or getattr(u, "cooking_run", None) is not None]

    @classmethod
    def for_battle(cls, battle):
        """The battle's runs, or None when no tower carries one (Princess, Cannoneer)."""
        runs = cls(battle)
        return runs if runs.hosts else None

    def update(self):
        battle = self.battle
        if self.pancakes:
            for pancake in self.pancakes:
                pancake.advance(battle)
            self.landed.extend(p for p in self.pancakes if p.landed)
            self.pancakes = [p for p in self.pancakes if not p.landed]
        alive = None
        for unit in self.hosts:
            if unit.dead or unit.removed:
                continue
            run = getattr(unit, "burst_run", None)
            if run is not None:
                run.update()
            cooking = getattr(unit, "cooking_run", None)
            if cooking is not None:
                if cooking.target_id != NONE:
                    if alive is None:
                        alive = {u.id for u in battle.units if not u.dead and not u.removed}
                    if cooking.target_id not in alive:
                        cooking.object_left(cooking.target_id)
                before = len(cooking.thrown)
                cooking.update()
                self.pancakes.extend(cooking.thrown[before:])

    def step(self, **kwargs):
        """Kept for callers written before the hook: ``Battle.step`` updates the runs."""
        self.battle.step(**kwargs)


def pancakes_in_flight(battle):
    """The Royal Chef pancakes flying in ``battle`` (an empty list without a Chef)."""
    runs = getattr(battle, "tower_troop_runs", None)
    return list(runs.pancakes) if runs is not None else []


def projectiles_in_view(battle):
    """What an observer sees flying: ``battle.projectiles`` plus the pancakes in flight.

    A battle without tower-troop runs answers ``battle.projectiles`` itself (no copy).
    """
    runs = getattr(battle, "tower_troop_runs", None)
    if runs is None or not runs.pancakes:
        return battle.projectiles
    return list(battle.projectiles) + list(runs.pancakes)

