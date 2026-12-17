# Ported from crforge core/src/main/java/org/crforge/core/battle/ and
#   org/crforge/core/battle/match/LadderMatch.java
# Combat, targeting, movement and grid rules are the ported modules of this package.
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""A fixed 50 ms tick battle for the standard 1v1 arena.

The tick order follows the reference: advance the timeline, rebuild the per-tick spatial
index and cost overlay, run each entity's targeting then movement then state and hit-point
visits in id order, advance projectiles, clean up the dead, check the win rules and the
tiebreaker, and finally let the kings refill their hands and regenerate elixir.
"""

import math

from . import evolution as _evolution
from . import globals as G
from . import special_attacks
from . import state as S
from ._cext import movement_setup as _c_movement_setup
from ._cext import movement_visit as _c_movement_visit
from ._cext import overlay_build as _c_overlay_build
from ._cext import step_setup as _c_step_setup
from ._cext import targeting_visit as _c_targeting_visit
from ._cext import undecided as _c_undecided
from ._cext import units_settled as _c_units_settled
from ._cext import units_tick as _c_units_tick
from ._cext import units_undecayed as _c_units_undecayed
from . import abilities as _abilities
from .battle_random import BattleRandom
from .card_data import CARDS, COST, PROJECTILES, SPAWN
from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import HERO_BY_BASE, HERO_CARDS, HERO_CARD_PROJECTILES, HERO_GROUP_CARDS
from .card_data_all import PROJECTILES as ALL_PROJECTILES
from .card_data_all import CARD_RARITY
from .card_data_all import SPAWN_ALL
from .card_data_all import SPELLS as ALL_SPELLS
from .card_data_all import SPELL_CARDS
from .card_data_all import cost as all_card_cost
from .card_data_all import resolve as resolve_card_row
from .card_effects import RONIN_ROW, CardEffects, is_event_only
from .card_effects import SPIRIT_EMPRESS_SPELLINGS
from .cell_costs import standard as standard_costs
from .cell_grid import CellGrid
from .combat import Area, AreaDamage, AreaQueries, DamageApplication, DamageQueries, HitQueries
from .combat import (apply_projectile_buff, buff_multiplier, crown_tower_damage,
                     hit_application_apply)
from .combat import apply_buff, projectile_freezes
from .combat import within_circle_shape
from .deck_shuffle import order as deck_order
from .deploy import select as initial_delay
from .formation import offset as formation_offset
from .card_aliases import play_row as alias_play_row
from .card_aliases import hero_card, shipped_card
from .deploy_mask import OK as DEPLOY_OK
from .deploy_mask import board_from_battle as deploy_board
from .deploy_mask import card_rules as deploy_card_rules
from .deploy_mask import legal as deploy_legal
from .deploy_mask import place as deploy_place
from .entity import DEFAULT_FLAGS, GridEntity, SpatialIndex, SpatialQuery, has_flag, untouchable
from .fixedmath import (angle_of_vector, div, div_or_zero, guarded_distance,
                        guarded_sum_of_squares, isqrt, normalize, rotate1024, sine1024)
from .footprint_overlay import build_overlay
from . import riders
from .grid_search import search as grid_search
from .hit_points import HitPoints
from .lane import lane as assign_lane
from .match_side import SCALE, MatchCard, MatchSide, MirrorItem
from .movement import (
    MovementChain, MovementConfig, MovementGlobals, MovementQueries, MovementRequests,
    MovementState, MovementGates, MovementVisit, NeighbourQuery, SpeedBudget, SpeedConfig,
    SpeedGlobals, ReferencePoint, route_retention_affects,
)
from .reference_endpoint import select_endpoint_in_bounds
from .relocation import relocate as relocate_position
from .route import Route
from .scaling import card_level_floor
from .scaling import (CHAMPION, COMMON, EPIC, EXPERIMENTAL, LEGENDARY, PackedLevel, RARE,
                      STANDARD as SCALING_GLOBALS, scale)
from .targeting import (
    MODE_TAKE, AttackRange, RangeTest, ReferenceValidator, SelectionChain, StateSetter,
    TargetView, TargetingOutcome, TargetingState, TargetingVisit, ValidatorQueries,
    clear_reference,
)
from .targeting_config import STANDARD_1V1 as targeting_globals, TargetingConfig
from .targeting_config import NONE_ENTRY
from .tilemap import CELL_UNITS, standard_1v1
from .timeline import DEFAULT_TIMELINE, Timeline
from . import tower_troops as tower_troops_mod

_MISSING = object()

# Every row the hero registry names as some base's hero form (Unit.hero_form).
_HERO_ROWS = frozenset(HERO_BY_BASE.values())

WIDTH = 36
HEIGHT = 64
# crforge's projectile kind band (EntityHolder.add: kind * IDS_PER_KIND + count).
PROJECTILE_ID_BAND = 4000000
TICK_MS = 50
MAX_MANA = 10
# Arrows' MultipleProjectiles (crforge reads it from spells_other; the shipped
# tables here do not carry the column). ProjectileChain.java: "wave of ten".
ARROWS_PER_WAVE = 10
# The Goblin Hut's life state, from the shipped [ACTION.goblin_hut_life_time_controller]
# (data/tables/csv_logic__characters__goblin_hut_rework.toml): ActionDelay 1000,
# SpawnInterval 2200, SpawnData SpearGoblin_Dummy (EXT of SpearGoblin, DeployTime 500),
# SpawnNumber 1, SpawnOffset 1200, SingleDeployOffsetAngle 20.
# A morph's starting area (the Goblin Drill's surfacing hit): radius, BaseDamage,
# TowerDamage, Pushback of [AEO.GoblinDrillDamageArea]
# (data/tables/csv_logic__characters__goblindrilldig.toml), except TowerDamage: the
# shipped 16.635.8 row says 8 (20 at level 11), but the live game removed it (Supercell
# balance notes, 4 Aug 2026: Goblin Drill "Tower Spawn Damage Removed"), so the surfacing
# hit deals no crown tower damage. The real game is the benchmark.
MORPH_STARTING_AREAS = {"GoblinDrill": (2000, 33, 0, 1000)}

# The BuffWhenNotAttacking rows whose buff is Invisible = true: the Royal
# Ghost's Invisibility and the Suspicious Bush's BushInvisibility
# ([BUFF.BushInvisibility] Invisible = true in
# data/tables/csv_logic__characters__suspicious_bush.toml).
INVISIBLE_BUFFS = ("Invisibility", "BushInvisibility")


def _invisibility_restore_ms(row):
    """A row's invisibility countdown after a hit, or 0 when it never hides.

    A row with no BuffWhenNotAttackingTime (the Suspicious Bush) takes its buff
    back one visit after a hit, as crforge's HIT_NOT_ATTACKING_MS countdown does.
    """
    if row.get("buff_when_not_attacking") not in INVISIBLE_BUFFS:
        return 0
    return (row.get("buff_when_not_attacking_time") or 0) or TICK_MS
HUT_LIFE_ROWS = frozenset(("GoblinHut_Rework",))
# The hero rows whose death runs hero_abilities_more.on_hero_body_death
# (GoblinHero_Check_Last_Goblin_To_Fall; the Tombstone hero's fall opening its
# passive monster's button). Which card a hero play summons is the generated
# HERO_CARDS (SPELL_HERO.Goblins_hero SummonCharacter = GoblinHero, x4 per
# HERO_GROUP_CARDS; SPELL_HERO.BarbLog_hero Projectile = BarbLogHeroProjectile).
_HERO_DEATH_ROWS = frozenset(("GoblinHero", "TombstoneHero"))
# A hero card's body made by its spell's impact, not by the play itself: the
# hero Barbarian Barrel's roll leaves BarbLogBarbarianHero
# ([EXT.BarbLogHeroProjectileRolling] SpawnCharacter). It is a hero form (it
# owns BarbLogHeroAbility) although its spawn names it directly.
_HERO_IMPACT_BODIES = frozenset(HERO_CARDS[card] for card in HERO_CARD_PROJECTILES)
HUT_ACTION_DELAY_MS = 1000
HUT_SPAWN_INTERVAL_MS = 2200
HUT_SPAWN_ROW = "SpearGoblin"
HUT_SPAWN_DEPLOY_MS = 500
HUT_SPAWN_OFFSET = 1200
HUT_SINGLE_DEPLOY_OFFSET_ANGLE = 20
# The global MIRROR_LEVEL_OFFSET LadderMatch reads (crforge
# docs/battle-core-assumptions.md: 1, not capped): a Mirror plays the card it
# repeats one level above its own.
MIRROR_LEVEL_OFFSET = 1
# Rows whose shipped AttackSequence order cycles their hits (mode 1), as
# (level-one damage, MeleePushback, IsMeleePushbackAll) per step, from the
# shipped csv_logic__characters__monk.toml: Damage 55, VariableDamage2 55,
# VariableDamage3 165, MeleePushback3 1800, IsMeleePushbackAll3. The generated
# card_data_all row drops the AttackSequence order.
ATTACK_SEQUENCES = {"Monk": ((55, 0, False), (55, 0, False), (165, 1800, True))}
# LOGIC_BATTLE_START_COOLDOWN: the shipped client global (globals.json, 4500;
# 7000 for 2v2), so real-game data, not a crforge invention. crforge's
# LadderMatch.gate refuses every play before it (code 0x16,
# LadderMatch.java:1040-1043 @ 1f4243c4). play_card enforces it when the battle
# is built with start_cooldown=True (the default is off: most unit tests play
# on tick 0); Bridge turns it on by default. Real game: NamuWiki notes the
# start-of-battle lock since a 24 Apr 2018 patch, and every recorded first play
# (real_ladder 268, knight 200, scripted_ladder 169) is after tick 90
# (docs/MATCH_RULES.md M8).
START_COOLDOWN_MS = 4500
# Cards the opening hand never holds: the client's OmitFromStartingHand column
# (read by crforge CardRecords; the tables shipped here drop it). Real game: the
# Elixir Collector since the 12 May 2018 balance update and the Mirror since
# 20 Jun 2018 "will never appear" in the opening hand (CR wiki card histories;
# docs/MATCH_RULES.md M19). deck_shuffle.order holds them back past the first four.
OMIT_FROM_STARTING_HAND = frozenset(("Mirror", "ElixirCollector"))

# Tower positions, in game units (500 per cell).
TOWER_POSITIONS = {
    0: {"king": (9000, 3000), "left": (3500, 6500), "right": (14500, 6500)},
    1: {"king": (9000, 29000), "left": (3500, 25500), "right": (14500, 25500)},
}

# The eight cards of the 2.8 Hog Cycle deck, in the order the client lists them.
HOG_CYCLE_2_8 = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
                 "FireballSpell", "LogProjectileRolling")

# The spells whose effect outlives the cast: Poison, Tornado and Earthquake tick
# damage and a debuff on an enemy zone; Rage keeps buffing its owner's troops as
# long as the zone lives (life_duration 6000 against a 2000 ms buff). Heal and
# HealSpirit are the shipped area effects whose buff carries heal_per_second, and
# Clone/GlobalClone are the rows whose buff carries clone; all four are handled
# by Zone rather than as a one-tick instant.
# The death area effects the generated rows do not carry yet (the card data has
# no DeathAreaEffect column). From src/crsim/data/tables/
# csv_logic__characters__rage_barbarian.toml: the Lumberjack (RageBarbarian)
# dies into the 50 ms area effect RageBarbarianDummyForSpawn, whose
# OnStartingAction rage_barbarian_spawn_bottle spawns a RageBarbarianBottle
# (a 500 ms deploy building with no hit points); the bottle's death makes the
# BarbarianRage area effect: Rage for the own troops. Real game: a dead
# Lumberjack drops a Rage spell (CR wiki "Lumberjack").
DEATH_SPAWN_ACTIONS = {"RageBarbarian": "RageBarbarianBottle"}
# The Ice Golem's row names DeathAreaEffect FreezeIceGolemite (tables/
# csv_logic__characters__icegolemite.toml:12, the Super Ice Golem's likewise):
# a 1 s enemy area carrying the IceWizardSlowDown buff. Real game: the Ice
# Golem's death nova slows nearby enemies (CR wiki "Ice Golem").
DEATH_AREA_EFFECTS = {"RageBarbarianBottle": "BarbarianRage",
                      "IceGolemite": "FreezeIceGolemite",
                      "SuperIceGolemite": "SuperFreezeIceGolemite"}
# A dummy death area effect whose starting action is a group of spawns to a
# location: row -> ((child, RelativeX, RelativeY, part delay ms), ...), from
# [AEO.SuspiciousBush_DummyAEO] / [ACTION.SuspiciousBush_SpawnBushGoblin*]
# (data/tables/csv_logic__characters__suspicious_bush.toml: SubActionsDelay
# [675, 625], RelativeX -1 / 1, UseDeploy).
DEATH_LOCATION_SPAWNS = {
    "SuspiciousBush": (("BushGoblin", -1, 0, 675), ("BushGoblin", 1, 0, 625)),
}

ZONE_SPELLS = frozenset(("Poison", "Tornado", "Earthquake", "Rage",
                         "Heal", "HealSpirit", "Clone", "GlobalClone"))


def _carries_buff(unit, name):
    """Whether a unit's live buff list holds the named buff (crforge
    BuffComponent.carries): a timed status entry, keyed by name or by
    (name, source) for a stacking row."""
    if unit is None:
        return False
    now = unit.battle.time_ms
    for key, entry in unit.status_buffs.items():
        if (key == name or (isinstance(key, tuple) and key[0] == name)) and entry[0] > now:
            return True
    return False


def _drop_reference_on_hit(owner):
    """crforge HitQueue.referenceDrop (:1122-1140): a unit that ranks a buff's
    carriers lower (DeprioritizeTargetsWithBuff) drops its reference when its hit
    lands, so its next visit chooses again with the priority rule. The Ram Rider's
    bola thus moves on to a troop it has not snared yet."""
    config = getattr(owner, "config", None)
    if (not getattr(config, "ignore_targets_with_buff", False)
            or not getattr(config, "deprioritize_targets_with_buff", False)):
        return
    if (owner.dead or owner.target.reference is None
            or not owner.target.targeting_component_active):
        return
    clear_reference(owner.target, owner.entity, TargetingOutcome())


# The published rarity rows, by the name the data spells them with.
_RARITIES = {
    "Common": COMMON, "Rare": RARE, "Epic": EPIC, "Legendary": LEGENDARY,
    "Champion": CHAMPION, "Experimental": EXPERIMENTAL,
}


def _rarity(name):
    """The rarity crforge's own tables give a card, projectile row or row name.

    Deliberately NOT the client card catalogue's rarity. The checked-in
    recordings are crforge's output, and they scale LavaHound (client: Legendary)
    with the Common table: at level 16 its HP is 5721, which only the Common curve
    produces. Making the rarity "correct" against the client catalogue broke the
    LavaHound HP from the first tick, so the declared column is authoritative.
    """
    for key in (name, resolve_card_row(name)):
        for source in (CARDS, ALL_CARDS, ALL_PROJECTILES, ALL_SPELLS):
            row = source.get(key)
            if not row:
                continue
            declared = row.get("rarity")
            if declared in _RARITIES:
                return _RARITIES[declared]
    return COMMON


# Line bodies that pierce along their path. The Executioner's axe and the Mega
# Cannon's shot carry the same columns but are handled (or not fired)
# elsewhere. The Bowler's boulders roll here, and the Magic Archer's arrows fly
# here: real game, the arrow passes through every unit in its line for 11 tiles
# (wiki Magic Archer, "Projectile Range 11", 135 at level 11).
LINE_BODY_PROJECTILES = frozenset({"BowlerProjectile", "BowlerHeroProjectile",
                                   "EliteArcherArrow", "EliteArcherArrow_Chess",
                                   "EliteArcherHero_arrow_projectile",
                                   "SuperEliteArcherArrow"})
# Shots that carry their row's SpawnAreaEffectObject with them as a following buff
# area (Battle._attach_following_area). The other rows with one (GoblinMorphProjectile,
# SuperWitchProjectile, HealSpiritProjectile) have their own paths.
FOLLOWING_AREA_PROJECTILES = frozenset({"SuperArcherChargeArrow"})


def box_overlap(entity, x, y, half_width, half_height):
    """Whether the entity's square overlaps the travelling box centred at (x, y).

    Ported from crforge ShapeTests.boxOverlap
    (core/src/main/java/org/crforge/core/pathfinding/index/ShapeTests.java:117-135
    @ 1f4243c4aec474199ba83edc329b651686c350c6). The entity is a square of its
    collision radius; the box is [x - half_width, x + half_width] by
    [y - half_height, y + half_height]. The near sides are inclusive and the far
    sides are strict, so a victim whose far surface is exactly on the box's far
    edge is outside. The old test, ``abs(delta) <= half + radius``, was inclusive
    on both far edges and reached one unit too far.
    """
    reach = entity.collision_radius
    if entity.x + reach < x - half_width:
        return False
    if entity.y + reach < y - half_height:
        return False
    if entity.x - reach >= x + half_width:
        return False
    return entity.y - reach < y + half_height


def _level_index(level, rarity):
    return PackedLevel.from_level(level, rarity)


def _stat(base, level, rarity, mode):
    if base is None or base == 0:
        return 0
    return scale(SCALING_GLOBALS, base, _level_index(level, rarity), mode, rarity)


def _omitted_from_opening(name):
    """True for a card the opening hand never holds (OMIT_FROM_STARTING_HAND)."""
    try:
        return resolve_card_row(name) in OMIT_FROM_STARTING_HAND
    except (KeyError, TypeError, ValueError):
        return name in OMIT_FROM_STARTING_HAND


# The Little Prince's attack-speed ramp, from its 16.635.8 table
# (data/tables/csv_logic__characters__little_prince.toml): LP_OnAttack counts
# every attack (min 99) and sets LP_GraceTimer to 300; LP_ConstantTicker takes
# 50 off the grace every 50 ms while the unit moves and zeroes the count when
# the grace runs out; at 3 attacks BUFF.LittlePrinceLvl1 (HitSpeedMultiplier
# 200) and from 6 BUFF.LittlePrinceLvlMax (300) speed the attack up. Real game
# (Little Prince card page): hit speed 1.2 s, then 0.6 s, then 0.4 s.
# Rows -> ((attack count reached, hit-speed multiplier), ...), grace ms.
ATTACK_RAMPS = {"LittlePrince": (((6, 3.0), (3, 2.0)), 300)}
RAMP_BUFF = "LittlePrinceRamp"

# A close attack a ranged row switches to (the reworked Three Musketeers'
# bayonet). Its 16.635.8 table (csv_logic__characters__three_musketeer_rework
# .toml) selects attack 1, ThreeMusketeer_Rework_Bayonet_Attack (an
# ActionTakeDamage on the target, no projectile), when
# "target_in_range(ThreeMusketeer_Rework_melee_range) && target_is_ground",
# the range variable defaulting to 1600; otherwise the ranged shot. The table
# carries no damage number for the bayonet: 123 is the base that scales to
# the real game's 314 at level 11 (Three Musketeers card page, melee
# dmg_11 314). Rows -> (reach beyond both radii, base damage).
MELEE_SECOND_ATTACKS = {"ThreeMusketeer_Rework": (1600, 123)}

# A second weapon that marks a target in a ring and fires a projectile at the
# mark (crforge battle/action/TargetIndicatorAttack.java @
# 1f4243c4aec474199ba83edc329b651686c350c6). The columns are the Goblin
# Machine's ACTION.goblin_machine_rocket (its OnStartingAction) in
# data/tables/csv_logic__characters__goblin_machine.toml: LoadTime 1500,
# AttackDelay 1000, AttackCooldown 4000, Range 5000, MinimumRange 2500,
# Projectile GoblinMachineRocketProjectile (Damage 119, Radius 1500,
# CrownTowerDamagePercent -50). Real game (Goblin Machine page, level 11):
# rocket 304 damage, 152 to crown towers, radius 1.5, range 2.5-5 tiles.
TARGET_INDICATOR_ATTACKS = {
    "GoblinMachine": {"projectile": "GoblinMachineRocketProjectile", "load": 1500,
                      "delay": 1000, "cooldown": 4000, "range": 5000, "minimum": 2500},
}


def _shift_toward_zero(value):
    """A value scaled by 1024 brought back down, truncating toward zero."""
    return (value + (1023 if value < 0 else 0)) >> 10


class Unit:
    """One thing on the arena: a troop, a placed building or a crown tower."""

    # The attributes every tick reads, side by side in the object; the rest, and what the
    # evolutions and abilities add, live in its dict.
    __slots__ = (
        "entity", "removed", "dead", "hp", "ramp", "rocket", "hold_fire", "kind", "side",
        "selection", "target", "movement", "movement_config", "movement_queries",
        "speed_config", "underground", "stun_until_ms", "status_buffs", "slow_until_ms",
        "slow_multiplier", "hit_speed_multiplier", "ability_until_ms",
        "invisibility_restore_ms", "decay_step", "card", "row", "hut_life", "spawn_child",
        "hide_time_ms", "hide_due", "last_hp_seen", "activation_delay_ms", "deploy_countdown",
        "__dict__", "__weakref__")

    # Damage modifiers a champion/hero effect sets on its body (Monk's shield,
    # Hero Valkyrie's spin; abilities.modify_damage). Class defaults let the
    # damage entry skip the call for every other unit (tests/test_zero_cost_hooks).
    damage_reduction_percent = 0
    damage_taken_percent = 100
    # An evolved body (crsim.evolution.EvolutionRuntime.spawn_unit) sets these; every
    # other unit reads the class defaults, so the battle's evolution hooks are one
    # attribute test for a unit that is not evolved.
    evolved = False
    evolution = None

    def __init__(self, battle, id_, side, kind, x, y, card, level=11, active=True,
                 row_override=None, wait_ms=0, deploy_ms=None):
        self.battle = battle
        self.id = id_
        self.side = side
        self.kind = kind
        self.card = card
        # The card a formation body was played from (Skeleton Army for its
        # Skeletons), so a consumer can name the play's card; None when the
        # body's own row is the card (or it was not played).
        self.played_card = None
        self.row = row_override or resolve_card_row(card)
        # A split hero is built from its own character rows (Tombstone's dummy,
        # hero and passive monster), so the passed card can equal the row. Only
        # the row HERO_BY_BASE names as a card's hero form is a hero body; the
        # visual dummy and the passive monster are not champions and carry no
        # ability charge. Ported from crforge CardRecords.card / DeployCard.Listed
        # @ 1f4243c4aec474199ba83edc329b651686c350c6.
        # An evolved row (Knight_EV1, Cannon_EV1) is a row override but not a
        # hero form: it carries no ability charge. The test is the hero registry
        # alone, never card != row: a formation body (SkeletonArmy's Skeleton), a
        # rider's host (RamRider's Ram) or a clone passes a row that is not its
        # card and is no hero.
        self.hero_form = (row_override is not None
                          and not _evolution.is_evolved_row(row_override)
                          and row_override in _HERO_ROWS)
        self.cast_until_ms = 0
        self.ability_until_ms = 0
        # TriggerDelay is when the activation action fires inside the cast; the
        # ability rows in data/hero_forms publish it per hero (0 to 500 ms).
        self.ability_trigger_until_ms = 0
        # Every shipped hero ability row publishes MaxCharges=1 (data/hero_forms/
        # csv_logic__characters__hero_form__*.toml, [ABILITY.*]); the charge is per
        # deployed hero body, not per champion slot.
        self.ability_charges = 1 if self.hero_form else 0
        self.ability_cooldown_until_ms = 0
        self.wait_countdown = wait_ms
        self.level = level
        self.dead = False
        self.removed = False

        data = CARDS.get(card) or ALL_CARDS.get(self.row)
        if data is None:
            raise KeyError("no shipped stats for card %r (row %r)" % (card, self.row))
        rarity = _rarity(self.row)
        is_tower = kind in ("king", "princess")
        radius = data.get("collision_radius", 500)
        is_building = kind in ("king", "princess", "building") or bool(data.get("is_building"))

        entity = GridEntity()
        entity.id = id_
        entity.side = side
        entity.name = card
        entity.x = x
        entity.y = y
        entity.collision_radius = radius
        entity.lane = assign_lane(battle.tile_map, x, y, -1, 0)
        # crforge UnitRecords.loadedMass @ 1f4243c4aec474199ba83edc329b651686c350c6:
        # a row whose Mass is zero loads (r*r/250)*r/62500 in Java int order,
        # clamped to 1..20. King (r 1400) and Princess (r 1000) load 20, a
        # Cannon or BombTower (r 600) 13, a Tesla (r 500) 8.
        entity.mass = data.get("mass", 0) or max(
            1, min(20, (radius * radius // 250) * radius // 62500))
        entity.building = is_building
        entity.crown_tower = is_tower
        entity.king_candidate = 1 if kind == "king" else 0
        entity.targetable = (0 if self.row in ("TombstoneHero_visual_dummy",
                                               "TombstoneHero_broken_visual_dummy",
                                               "TombstoneHero_Monster_Passive")
                             else 1)
        if self.row in ("TombstoneHero_visual_dummy",
                        "TombstoneHero_broken_visual_dummy",
                        "TombstoneHero_Monster_Passive"):
            # The tombstone hero table gives these two rows the game tags
            # NO_DAMAGE, UNTARGETABLE, DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS,
            # NO_CHECKCOLLISIONS (the dummy adds NO_BUFFS); they are scenery, not
            # bodies. The recording's dummy keeps 2559997 HP for its whole life
            # and neither row is ever moved.
            bits = entity.flag_bits
            entity.flags |= (bits.no_damage | bits.untargetable
                             | bits.disable_physical_interactions_with_objects
                             | bits.no_checkcollisions
                             | bits.no_giantbuffer_chef_enchantment)
            if self.row != "TombstoneHero_Monster_Passive":
                entity.flags |= bits.no_buffs
            # This engine's spatial index and route search only filter on the
            # collision radius, not on NO_CHECKCOLLISIONS, so the row's 1000 would
            # still deflect a nearby Minion (measured at tick 192). The tag's
            # effect here is that the scenery is not a collision body at all.
            entity.collision_radius = 0
        entity.state = S.STANDING
        entity.movement_component = not is_building
        entity.movement_active = not is_building and active
        if not is_tower:
            # crforge CharacterEntity.createView (CharacterEntity.java:2116-2118
            # @ 1f4243c4) seeds the facing at creation: side 0 forward (+y),
            # side 1 (-y).  The port seeded it only on the first movement
            # visit, so a deploying unit faced (0, 0) and a neighbour's
            # avoidance counted it as a blocker: in real_ladder the Goblin Gang
            # goblin 5000012 steered away from the still-deploying 5000013 on
            # tick 660, where the recording walks on and pushes it.
            entity.dir_x = 0
            entity.dir_y = 256 if side == 0 else -256
        entity.air =bool(data.get("flying_height", 0))
        # crforge CharacterEntity.createView @ 1f4243c4aec474199ba83edc329b651686c350c6
        # creates every body at its row's FlyingHeight: an air unit keeps that
        # height for life, a ground row stands at 0.  The contact passes compare
        # the live height (getZTotal), so an air unit and a ground unit pass
        # through each other for avoidance and pushing.
        entity.z = data.get("flying_height", 0) or 0
        entity.occludes = is_building

        # A row may omit any of these columns (support towers, visual dummies,
        # unattackable buildings). Reading them with a default keeps Unit
        # constructible instead of raising KeyError; sight falls back to range, so
        # a row without a sight column is still coherent.
        attack_range = data.get("range", 0) or 0
        sight_range = data.get("sight_range", attack_range) or attack_range
        hit_speed = data.get("hit_speed", 1000) or 0
        load_time = data.get("load_time", 0) or 0
        if is_tower:
            # The recorded tower shots start at the row range plus the victim's
            # radius; the tower's own collision radius is not added here.
            config = TargetingConfig.tower(card, attack_range, sight_range, 900,
                                           hit_speed, load_time, kind == "king")
        else:
            config = TargetingConfig.for_unit(
                attack_range, sight_range, radius, hit_speed,
                load_time, bool(data.get("attacks_ground", True)),
                bool(data.get("attacks_air", False)),
                minimum_range=data.get("minimum_range", 0) or 0)
            if data.get("target_only_troops"):
                config = config.copy(target_only_troops=True)
            if is_building:
                # A placed building carries its row's building flag in the target
                # view as well as on the entity: crforge builds a character's
                # config with isBuilding(data.building()) (CharacterEntity.java:
                # 2292-2303 @ 1f4243c4aec474199ba83edc329b651686c350c6), so a
                # Cannon takes the building branches (no sight clip, no range
                # extension to keep a target, no attack reset on a lost target).
                # Only the towers were flagged before.
                config = config.copy(is_building=True)
            if data.get("target_only_buildings"):
                config = config.copy(target_only_buildings=True)
        if data.get("projectile"):
            config = config.copy(has_projectile=True)
        if data.get("area_damage_radius"):
            config = config.copy(area_damage_radius=data["area_damage_radius"])
        if data.get("crown_tower_damage_percent"):
            config = config.copy(crown_tower_damage_percent=data["crown_tower_damage_percent"])
        # A cycling attack sequence (crforge UnitRecords.attackSequence: an
        # AttackSequence order without a list, mode 1): each step's damage and
        # MeleePushback, the third replacing the row's attack. Real game: the
        # Monk's every third hit is a combo, 422 at level 11 with a knockback
        # (wiki Monk combo_11 422).
        self.sequence_pushbacks = ()
        # A cursing buff's (until_ms, buff row, level), or None (Battle._apply_curse).
        self.curse = None
        sequence = ATTACK_SEQUENCES.get(self.row)
        if sequence is not None and not is_tower:
            config = config.copy(
                attack_sequence_mode=1, attack_sequence_length=len(sequence),
                attack_sequence_step_ids=list(range(len(sequence))),
                attack_sequence_entries=[NONE_ENTRY] * len(sequence),
                attack_sequence_damages=[step[0] for step in sequence])
            self.sequence_pushbacks = tuple((step[1], step[2]) for step in sequence)
        if (data.get("multiple_targets") or 0) >= 2 and not is_tower:
            # MultipleTargets / AllTargetsHit (crforge UnitRecords.load into
            # UnitData; TargetingVisit._apply_hits reads them): each hit also
            # lands on the next-best targets, and with AllTargetsHit a missing
            # extra target is the main one again. Real game: the Electro Wizard's
            # two bolts hit two enemies, or both hit a lone one (CR wiki
            # dmg_hits 2). They were never copied into the config, so it hit one.
            config = config.copy(
                multiple_targets=data["multiple_targets"],
                all_targets_hit=bool(data.get("all_targets_hit")),
                remember_multiple_targets=bool(data.get("remember_multiple_targets")))
        if data.get("ignore_targets_with_buff") and not is_tower:
            # crforge CharacterEntity.java:2338-2339: the row's IgnoreTargetsWithBuff /
            # DeprioritizeTargetsWithBuff (Ram Rider: BolaSnare, deprioritized), read by
            # TargetPriority.priority. Real game: the Ram Rider throws her bola at a
            # troop that is not snared yet before one that is.
            config = config.copy(
                ignore_targets_with_buff=True,
                deprioritize_targets_with_buff=bool(data.get("deprioritize_targets_with_buff")))
        target = TargetingState()
        target.owner = entity
        target.config = config
        target.movement_component_active = entity.movement_active
        target.globals = battle.targeting_globals
        if not active and kind == "king":
            target.targeting_component_active = False
        view = TargetView(entity, config)
        # crforge TargetView.isCrownTowerTarget answers the entity's own crown-tower
        # flag; the area and direct-hit paths read it to choose the tower damage
        # share. Leaving it False made every spell take the ordinary branch, so a
        # Fireball dealt no damage to a crown tower at all.
        view.crown_tower_target = bool(is_tower)
        # crforge WorldEntity.java:329-330: every entity carries a buff component,
        # which TargetPriority.priority asks about.
        view.buff_component_present = True
        view.hit_points = _stat(data.get("hitpoints", 0), level, rarity,
                                (4 if kind == "king" else 6) if is_tower else 2)
        view.hit_points_present = view.hit_points > 0

        self.entity = entity
        self.view = view
        self.target = target
        self.config = config
        self.movement = MovementState.for_side(side, x, y)
        self.speed_config = SpeedConfig(speed=data.get("speed", 0) or 0,
                                        jump_speed=data.get("jump_speed", 0) or 0)
        self.spawn_pathfind_speed = data.get("spawn_pathfind_speed", 0) or 0
        self.speed_config.spawn_pathfind_speed = self.spawn_pathfind_speed
        self.movement_config = MovementConfig.for_ground_unit()
        # JumpEnabled is its own row column, not a restatement of JumpHeight
        # (crforge UnitRecords.load @ 1f4243c4aec474199ba83edc329b651686c350c6
        # reads JumpEnabled into UnitData.jumpEnabled). Keep the published
        # height/speed, but only an enabled row jumps: MegaKnight (3000, False)
        # and SuperHogRider_Terry (30000, False) walk.
        jump_height = data.get("jump_height") or 0
        # The row's JumpHeight, read by the Log corridor's dasher spare.
        self.row_jump_height = jump_height
        if jump_height or data.get("jump_enabled"):
            self.movement_config = self.movement_config.with_jump(
                bool(data.get("jump_enabled")), jump_height)
        if data.get("flying_height"):
            # FlyDirectPaths is its own row column (crforge UnitRecords.load reads
            # it into UnitData.flyDirectPaths; WaypointSelector.java:68 @
            # 1f4243c4aec474199ba83edc329b651686c350c6).  Hard-coding False sent
            # every flyer through the route search, so a direct-path flyer such as
            # SkeletonBalloon stopped at buildings instead of flying at its target.
            self.movement_config = self.movement_config.with_flight(
                data["flying_height"], bool(data.get("fly_direct_paths", False)))
        self.hp = HitPoints(view.hit_points) if view.hit_points > 0 else None
        if self.hp is not None:
            # crforge WorldEntity.java:357-360 @
            # 1f4243c4aec474199ba83edc329b651686c350c6 starts a body's shield
            # full at its row's ShieldHitpoints for the level, by the card
            # hit-points rule (shieldAt, :1566-1577). A row that publishes a
            # per-level curve reads it; otherwise the base scales like the
            # row's hit points.
            shield = data.get("shield_hitpoints", 0) or 0
            if shield > 0:
                curve = data.get("shield_hitpoints_per_level")
                if curve:
                    shield = curve[min(max(level - 1, 0), len(curve) - 1)]
                else:
                    shield = _stat(shield, level, rarity, 2)
                if shield > 0:
                    self.hp.shield_maximum = shield
                    self.hp.shield = shield
        self.damage = _stat(data.get("damage", 0), level, rarity,
                            (3 if kind == "king" else 5) if is_tower else 1)
        self.projectile = CUSTOM_FIRST_PROJECTILE.get(self.row) or data.get("projectile")
        self.area_radius = data.get("area_damage_radius", 0) or 0
        # AreaEffectOnHit: each direct hit makes this area effect where the unit
        # stands (crforge UnitData.areaEffectOnHit and WorldEntity.directHitDealt
        # @ 1f4243c4aec474199ba83edc329b651686c350c6). BattleHealer is the only
        # shipped 16.635.8 row that sets it, and its BattleHealerHeal buff is the
        # attack heal; the effect is a hit product, not a cast zone.
        self.heal_on_hit = data.get("area_effect_on_hit")
        self.heal_on_hit_row = ALL_SPELLS.get(self.heal_on_hit, {}) if self.heal_on_hit else {}
        self.heal_on_hit_radius = self.heal_on_hit_row.get("radius", 0) or 0
        # SpawnAreaObject / OnStartingAction (Battle Healer's spawn heal): the
        # area effect the unit makes as it starts (Battle._start_area_object).
        self.start_area_object = data.get("spawn_area_object") or None
        ignored = data.get("ignore_buff") or ()
        self.ignore_buffs = (ignored,) if isinstance(ignored, str) else tuple(ignored)
        # ReflectedAttack* (Electro Giant): a hit on this unit strikes back at
        # the attacker in reach (Battle._reflect). None for every other row.
        self.reflect_buff = data.get("reflected_attack_buff") or None
        # Attacks this unit has made: the key a reflecting unit deals its
        # damage once per (crforge WorldEntity.getAttackCount).
        self.attack_count = 0
        # An attack-speed ramp (ATTACK_RAMPS): its count and grace timer.
        self.ramp = ATTACK_RAMPS.get(self.row)
        # A marked second weapon (TARGET_INDICATOR_ATTACKS), not for a clone:
        # its load, its cooldown (-1 before it starts) and its one attack
        # ([time, mark or None, projectile or None]).
        self.rocket = TARGET_INDICATOR_ATTACKS.get(self.row)
        melee = MELEE_SECOND_ATTACKS.get(self.row)
        self.melee_reach = melee[0] if melee else 0
        self.melee_damage = _stat(melee[1], level, rarity, 1) if melee else 0
        self.melee_now = False
        self.rocket_load_ms = 0
        self.rocket_cooldown_ms = -1
        self.rocket_attack = None
        self.ramp_count = 0
        self.ramp_grace_ms = 0
        self.kamikaze = bool(data.get("kamikaze", False))
        self.deploy_countdown = (data.get("deploy_time", 0) or 0
                                 if deploy_ms is None else max(0, deploy_ms))
        self.life_time = data.get("life_time", 0) or 0
        self.life_elapsed = 0
        self.decay_step = 0
        if self.life_time > 0 and self.hp is not None:
            self.decay_step = HitPoints.decay_step_of(self.hp.maximum, self.life_time)
            self.hp.decay_step = self.decay_step
        self.attack_forbidden = False
        # A king is dormant until damage or a lost princess wakes it: -1 is the
        # sentinel for "not yet woken", and on_death overwrites it with 3300.
        self.activation_delay_ms = -1 if (kind == "king" and not active) else 0
        self.last_hp_seen = self.hp.hit_points if self.hp else 0
        self.stun_until_ms = 0
        # An area buff's timed status, keyed by buff name: (until_ms, movement
        # multiplier, hit-speed multiplier). `slow_multiplier` and
        # `hit_speed_multiplier` are the products of the live entries, kept on
        # the unit because the movement and attack passes read them every tick.
        self.slow_until_ms = 0
        self.slow_multiplier = 1.0
        self.hit_speed_multiplier = 1.0
        self.status_buffs = {}
        # A clone made by the Clone card: its row is the original's, but the
        # clone flag keeps it out of a second Clone and out of a healing area
        # (crforge AreaEffectEntity.buffReaches refuses a clone a heal buff).
        self.is_clone = False
        self.spawn_interval = data.get("spawn_interval", 0) or 0
        self.spawn_child = data.get("spawn_character")
        self.spawn_count = data.get("spawn_number", 0) or 0
        self.spawn_pause = data.get("spawn_pause_time", 0) or 0
        self.spawn_elapsed = 0
        # A row that hides while it does not attack (the Tesla): its hide
        # counter (Battle._hide_visit) and whether it stands hidden now.
        self.hide_time_ms = ((data.get("hide_time_ms", 0) or 0)
                             if data.get("hides_when_not_attacking") else 0)
        self.up_time_ms = data.get("up_time_ms", 0) or 0
        self.hide_counter_ms = 0
        self.hidden = False
        # Set by the unit's visit; the hide step runs after every visit (Battle.step).
        self.hide_due = False
        # The Goblin Hut's life state (Battle._hut_life_visit), None for any
        # other row: [elapsed ms, timer ms, target unit, lost, count, begun].
        self.hut_life = [0, 0, None, False, 0, False] if self.row in HUT_LIFE_ROWS else None
        if self.hide_time_ms:
            # CharacterEntity.accepts: while hidden no asker takes or keeps it.
            # An area's victim query is let through here; the area collection
            # itself passes a hidden victim by (BattleAreaQueries.untouchable)
            # unless the area reaches hidden units.
            view.acceptance = (lambda asker, area_query, unit=self:
                               area_query or not unit.hidden)
        self.chain = None
        self.hold_fire = not active and kind == "king"
        self.underground = self.spawn_pathfind_speed > 0 and kind == "troop"
        self.underground_had_route = False
        if wait_ms > 0:
            entity.state = S.WAITING_TO_DEPLOY
        elif self.deploy_countdown > 0:
            entity.state = S.DEPLOYING
        if self.underground:
            entity.state = S.SPAWN_PATHFIND
            entity.flags |= getattr(entity.flag_bits, "untargetable", 0)
            self.deploy_countdown = 0
        self._setup_queries()

    def surface_in_place(self, hit=True):
        """Brings a tunnelling body up where it stands, as its arrival does.

        For a body observed on its tile (Bridge.inject): it has already
        tunnelled there, so it leaves SPAWN_PATHFIND, untargetable cleared, and
        starts its deploy on the spot - the same end state as the arrival in
        Battle._tick_unit (crforge EntityStateVisit.arrival). Without it the
        injected body had no explicit destination and stayed underground.

        A tunnel whose row morphs on arrival (the Goblin Drill's dig) becomes
        that building here too, as Battle._morph_on_arrival makes it; the
        surfacing hit lands only when `hit` (a body seen at its first frame).
        Returns the unit that now stands there: itself, or the morph.
        """
        if not self.underground:
            return self
        self.underground = False
        entity = self.entity
        entity.flags &= ~getattr(entity.flag_bits, "untargetable", 0)
        data = CARDS.get(self.card) or ALL_CARDS.get(self.row) or {}
        self.deploy_countdown = data.get("deploy_time", 0) or 0
        entity.state = S.DEPLOYING if self.deploy_countdown > 0 else S.MOVING
        if data.get("spawn_pathfind_morph"):
            return self.battle._morph_on_arrival(self, data["spawn_pathfind_morph"], hit=hit)
        return self

    def _setup_queries(self):
        battle = self.battle
        self.selection = SelectionChain(battle.index, self.target, HEIGHT,
                                        validator_queries=BattleValidatorQueries(battle))
        self.selection.register(self.view)
        self.selection.set_hit_sink(self._hit_sink)
        self.selection.set_state_setter(StateSetter.guarded())
        # Rage has to shorten a troop's attack timer, not just its walk. The
        # chain already scales the per-tick attack step, which is the only way
        # hit_speed is consumed.
        self.selection.set_time_scaler(self._scale_attack_time)
        ranked = ((ALL_CARDS.get(self.row) or {}).get("ignore_targets_with_buff")
                  if self.config.ignore_targets_with_buff else None)
        if ranked:
            # crforge WorldEntity.java:331-337: a row that ranks a buff's carriers
            # lower asks each candidate's buff list for it.
            self.selection.set_deprioritizing_buff_carrier(
                lambda candidate, ranked=ranked: _carries_buff(battle.view_unit(candidate), ranked))
        self.movement_queries = UnitMovementQueries(self)
        self.hit_queries = UnitHitQueries(self)

    # -- timed area buffs ------------------------------------------------------

    def apply_status(self, name, until_ms, speed_multiplier=1.0, hit_speed_multiplier=1.0,
                     stacking=False, source=None):
        """Records one area buff. A buff whose multipliers are neutral does nothing.

        A row with enable_stacking keeps one instance per source (the zone that
        applied it), so a second cast from another zone lists a second instance.
        A row without it refreshes the single instance of its name whatever the
        source. That is crforge BuffComponent.apply (lines 371-404): same name
        and same source under stacking, otherwise same name alone.
        """
        if until_ms <= self.battle.time_ms:
            return
        if speed_multiplier <= 0 or hit_speed_multiplier <= 0:
            # A -100 multiplier is a freeze: reuse the stun path rather than
            # zeroing a product (a zero would also erase any other buff).
            self.stun_until_ms = max(self.stun_until_ms, until_ms)
            return
        if (speed_multiplier == 1.0 and hit_speed_multiplier == 1.0):
            return
        key = (name, source) if stacking else name
        self.status_buffs[key] = (until_ms, speed_multiplier, hit_speed_multiplier)
        self._refresh_status()

    def _refresh_status(self):
        now = self.battle.time_ms
        for name in [n for n, entry in self.status_buffs.items() if entry[0] <= now]:
            del self.status_buffs[name]
        if not self.status_buffs:
            self.slow_until_ms = 0
            self.slow_multiplier = 1.0
            self.hit_speed_multiplier = 1.0
            return
        # crforge SpeedBudget.speedModifier keeps the largest boost and the
        # largest slow, not their product: two 15% slows still move at 85%.
        boost = 1.0
        slow = 1.0
        hit_boost = 1.0
        hit_slow = 1.0
        until = 0
        for buff_until, buff_speed, buff_hit in self.status_buffs.values():
            if buff_speed >= 1.0:
                boost = max(boost, buff_speed)
            else:
                slow = min(slow, buff_speed)
            if buff_hit >= 1.0:
                hit_boost = max(hit_boost, buff_hit)
            else:
                hit_slow = min(hit_slow, buff_hit)
            until = max(until, buff_until)
        self.slow_until_ms = until
        self.slow_multiplier = boost * slow
        self.hit_speed_multiplier = hit_boost * hit_slow

    def status_multiplier(self):
        """The live movement multiplier (1.0 when no area buff is on the unit)."""
        self._refresh_status()
        return self.slow_multiplier

    def attack_multiplier(self):
        """The live hit-speed multiplier (Rage 1.35, slows 1.0 today)."""
        self._refresh_status()
        return self.hit_speed_multiplier

    def speed_step(self, base):
        """A time step scaled by the movement-speed buffs, in crforge's integers.

        Ported from BuffComponent.speed / scale / extremes / keep
        (BuffComponent.java:991-993, 1052-1077 @ 1f4243c4): divOrZero(divOrZero(
        boost * base, 100) * keep(slow), 100), the largest boost from 100 and the
        largest slow, each the row's integer percent (the float multipliers are
        rounded back to it). A freeze is the stun path, not a buff here.
        """
        self._refresh_status()
        boost = 100
        slow = 0
        for _, buff_speed, _ in self.status_buffs.values():
            percent = int(round(buff_speed * 100))
            if percent >= 100:
                boost = max(boost, percent)
            else:
                slow = max(slow, 100 - percent)
        keep = max(min(100 - slow, 100), 0)
        return div_or_zero(div_or_zero(boost * base, 100) * keep, 100)

    def spawn_rate_percent(self):
        """The spawner's time percent, in crforge's integers: 100 with no buff.

        Ported from BuffComponent.spawnRate (BuffComponent.java:1043-1049) @
        1f4243c4aec474199ba83edc329b651686c350c6: divOrZero(keep(slow) *
        boost, 100), with the largest boost (from 100) and keep(slow) = 100 -
        the largest slow, each an integer percent. The buffs are stored as
        float multipliers, so each is rounded back to the row's percent before
        the integer arithmetic; the float product truncated (0.29 * 100 is
        28.999..., read as 28, where crforge has 29).
        """
        self._refresh_status()
        boost = 100
        keep = 100
        for _, _, buff_hit in self.status_buffs.values():
            percent = int(round(buff_hit * 100))
            if percent >= 100:
                boost = max(boost, percent)
            else:
                keep = min(keep, percent)
        return keep * boost // 100

    def _scale_attack_time(self, base_ms):
        # A stun leaves the attack step at 0, as a -100 hit-speed row does in
        # crforge BuffComponent.hitSpeed (BuffComponent.java:991-998, the 50 ms
        # step scaled to 0) @ 1f4243c4aec474199ba83edc329b651686c350c6, and
        # AttackTimerAdvance.advance (AttackTimerAdvance.java:88-93) returns on
        # a step below 1 without touching the attack timer. The wind-up is
        # therefore held across the stun, not discarded. The movement budget
        # already reads the same stun window in UnitMovementQueries.speed_budget.
        if self.stun_until_ms > self.battle.time_ms:
            return 0
        multiplier = self.attack_multiplier()
        if multiplier == 1.0:
            return base_ms
        return base_ms * int(round(multiplier * 100)) // 100

    def take_heal(self, amount, over_heal_percent=0):
        """One heal of a buff's heal over time.

        Ported from crforge core/src/main/java/org/crforge/core/pathfinding/combat/Healing.java
        @ 1f4243c4aec474199ba83edc329b651686c350c6: an amount below one does
        nothing, a live shield takes the whole heal up to its maximum, and the
        hit points rise to the larger of the current hit points and the maximum
        unless a positive over-heal share replaces that cap.
        """
        if self.hp is None or amount < 1:
            return
        if self.hp.shield >= 1:
            self.hp.shield = min(self.hp.shield_maximum, self.hp.shield + amount)
            return
        before = self.hp.hit_points
        if before < 1:
            return
        cap = max(before, self.hp.maximum)
        if self.kind == "king" and before < self.hp.maximum:
            cap -= 1
        elif over_heal_percent >= 1:
            cap = self.hp.maximum * over_heal_percent // 100
        self.hp.hit_points = min(cap, before + amount)


    def _hit_sink(self, target, sequence_index, extra, last):
        return hit_application_apply(self.target, target, self.hit_queries,
                                     sequence_index, last)

    def to_dict(self):
        return {
            "id": self.id, "side": self.side, "kind": self.kind, "card": self.card,
            "x": self.entity.x, "y": self.entity.y,
            "hp": self.hp.hit_points if self.hp else 0,
            "max_hp": self.hp.maximum if self.hp else 0,
            "radius": self.entity.collision_radius,
        }


class UnitMovementQueries(MovementQueries):
    """The movement answers the battle gives one unit."""

    def __init__(self, unit):
        self.unit = unit
        self.battle = unit.battle

    def search(self, start_col, start_row, goal_col, goal_row, adjust):
        grid = self.battle.grid
        result = grid_search(grid, standard_costs(), self.unit.entity.state,
                             self.unit.entity.lane,
                             1 if (self.unit.entity.air or self.unit.movement_config.jump_enabled) else 0,
                             0, start_col, start_row, goal_col, goal_row, adjust)
        return result.route

    def endpoint(self, reference_col, reference_row, radius):
        grid = self.battle.grid
        reference = self.unit.target.reference
        target_x = reference.x() if reference is not None else reference_col * CELL_UNITS + CELL_UNITS // 2
        target_y = reference.y() if reference is not None else reference_row * CELL_UNITS + CELL_UNITS // 2
        # select_endpoint with avoidance_rule_flag=1, flying_no_water=air,
        # ground_avoid_buildings=1 and the stock every-cell acceptance: the water
        # rank applies to a ground unit only and the overlay rank never does.
        tile_map = grid.tile_map
        return select_endpoint_in_bounds(
            WIDTH, HEIGHT, self.unit.entity.x, self.unit.entity.y,
            reference_col, reference_row, radius,
            not self.unit.entity.air, False, target_x, target_y,
            tile_map._bits, tile_map.width, grid.current, WIDTH)

    def relocate(self, x, y):
        # GridMovementQueries.relocate (GridMovementQueries.java:250-254 @
        # 1f4243c4aec474199ba83edc329b651686c350c6): no reference row (-1) and
        # the grid's water test as the callable; the port passed the CellGrid
        # itself, which relocation.relocate calls.
        return relocate_position(WIDTH, HEIGHT, x, y, -1, self.unit.battle.grid.water)

    def cell_test(self, world_x, world_y):
        col = div_or_zero(world_x, CELL_UNITS)
        row = div_or_zero(world_y, CELL_UNITS)
        if 0 <= col < WIDTH and 0 <= row < HEIGHT:
            return self.unit.battle.grid.water(col, row)
        return 0

    def speed_budget(self):
        if self.unit.ability_until_ms > self.battle.time_ms:
            return 1200
        if self.unit.stun_until_ms > self.battle.time_ms:
            return 0
        budget = SpeedBudget.speed_budget(self.unit.entity, self.unit.speed_config,
                                          self.battle.movement_globals, self)
        multiplier = self.unit.status_multiplier()
        if multiplier != 1.0:
            budget = budget * int(round(multiplier * 100)) // 100
        return budget

    # crforge GridMovementQueries.speedInputs (GridMovementQueries.java:280-296 @
    # 1f4243c4aec474199ba83edc329b651686c350c6) hands the budget and the gates the
    # targeting component's dash wind-up, resume delay and special-load byte, and
    # says the component is present only while it is on. The base answers 0 for
    # all three, so a MegaKnight walked through its 900 ms dash wind-up.
    def _targeting_on(self):
        target = self.unit.target
        return target is not None and target.targeting_component_active

    def dash_windup(self):
        return self.unit.target.dash_windup_ms if self._targeting_on() else 0

    def resume_delay_ms(self):
        return self.unit.target.resume_delay_ms if self._targeting_on() else 0

    def special_load_pending(self):
        return 1 if self._targeting_on() and self.unit.target.special_load_pending else 0

    def _neighbour_unit(self, other):
        # BattleWorld.unitStateOf (BattleWorld.java:1324-1326): only a character
        # has a grid state; a crown tower answers none.
        unit = self.battle.views.get(id(other))
        if unit is None or unit.kind in ("king", "princess"):
            return None
        return unit

    def neighbour_avoidance_blend(self, other):
        # GridMovementQueries.java:419-422.
        unit = self._neighbour_unit(other)
        return 0 if unit is None else unit.movement.avoidance_blend

    def neighbour_special_load_pending(self, other):
        # GridMovementQueries.java:429-432.
        unit = self._neighbour_unit(other)
        return 1 if unit is not None and unit.target.special_load_pending else 0

    def facing_gate(self):
        return MovementGates.facing_gate(self.unit.entity, self)

    def avoidance_gate(self):
        return MovementGates.avoidance_gate(self.unit.entity, self)

    def push_gate(self):
        return MovementGates.push_gate(self.unit.entity, self.unit.speed_config, self)

    def route_request(self):
        return 1 if self.unit.entity.state in (
            S.SPAWN_PATHFIND, S.INGAME_PATHFIND, S.MOVING, S.ROUTE_FOLLOWING_ALTERNATE) else 0

    def attack_range(self):
        return AttackRange.attack_range(self.unit.target)

    def farther(self):
        return 0

    def owner_side(self):
        return self.unit.side

    def air(self):
        return 1 if self.unit.entity.air else 0

    def ground(self):
        return 0 if self.unit.entity.air else 1

    def reference_available(self):
        return 1 if self.unit.target.reference is not None else 0

    def reference_in_range(self):
        reference = self.unit.target.reference
        if reference is None:
            return 0
        return 1 if RangeTest.reference_in_range(self.unit.target, reference, 0) else 0

    def grid_width(self):
        return WIDTH

    def entity_view(self):
        return self.unit.entity

    def special_waypoint(self):
        # Ported from crforge core/src/main/java/org/crforge/core/pathfinding/
        # GridMovementQueries.java:357-365 @
        # 1f4243c4aec474199ba83edc329b651686c350c6: a direct-path flyer aims
        # attackRange() short of its reference, on the line from the reference
        # to where the unit stands. A unit standing on the reference takes the
        # line along the arena's length (toward[1] = 1).
        reference = self.unit.target.reference
        if reference is None:
            return [self.unit.target.last_reference_x,
                    self.unit.target.last_reference_y]
        reference_x = reference.x()
        reference_y = reference.y()
        owner = self.unit.entity
        toward = [owner.x - reference_x, owner.y - reference_y]
        if guarded_distance(toward[0], toward[1]) == 0:
            toward[1] = 1
        normalize(toward, self.attack_range())
        return [reference_x + toward[0], reference_y + toward[1]]


def _searched_route(unit, goal_col, goal_row, compare):
    """The nodes of the route prepare_route would store for a searched goal; changes nothing.

    For the C movement visit: movement.prepare_route from its ``queries.search`` on.
    ``compare``: the goal is the held route's, so that route may be kept.
    """
    battle = unit.battle
    grid = battle.grid
    entity = unit.entity
    found = unit.movement_queries.search(div(entity.x, CELL_UNITS), div(entity.y, CELL_UNITS),
                                         goal_col, goal_row, 1)
    nodes = []
    previous = -1
    for node in found.to_array():
        if node != previous:
            nodes.append(node)
        previous = node
    held = unit.movement.route
    if (compare and battle.movement_globals.same_path_epsilon >= 1 and held.size() > 0
            and not route_retention_affects(grid.current, grid.previous, held, Route.of(*nodes))):
        return held.to_array()
    return nodes


if _c_movement_setup is not None:
    _c_movement_setup(DEFAULT_FLAGS, UnitMovementQueries, Route, _searched_route)
    _c_step_setup(GridEntity, frozenset(
        name for table in (CARDS, ALL_CARDS) for name, row in table.items()
        if row.get("mana_collect_amount")))
# The visits units_tick runs inside: it only stands in for these two.
_C_VISITS = (_c_targeting_visit, _c_movement_visit)


class BattleNeighbours(NeighbourQuery):
    """The entities near a point, from the battle's per-tick spatial index."""

    def __init__(self, battle):
        super().__init__(lambda x, y, radius: [])
        self.battle = battle

    def near(self, x, y, radius):
        found = self.battle.index.query(SpatialQuery(x, y, radius, 0, False, False, 0, -1))
        if found is None:
            return []
        result = [entity for entity in found]
        self.battle.index.release(found)
        return result


class UnitMovementRequests(MovementRequests):
    """Applies the movement chain's state requests to the unit."""

    def __init__(self, unit):
        self.unit = unit

    def request_state(self, state_):
        self.unit.entity.state = state_

    def dash_landed(self):
        pass

    def charge_completed(self):
        pass


class UnitHitQueries(HitQueries):
    """Where one of a unit's hits goes."""

    def __init__(self, unit):
        self.unit = unit
        self.battle = unit.battle

    def damage(self):
        unit = self.unit
        if unit.evolution is not None:
            # An evolution that sets its own hit damage (Evo Inferno Dragon's stages).
            found = self.battle.evolution.attack_damage(unit, None)
            if found is not None:
                return found
        if unit.melee_reach:
            unit.melee_now = self._in_melee()
            if unit.melee_now:
                return unit.melee_damage
        return unit.damage

    def _in_melee(self):
        """The bayonet's test: a ground target within the reach beyond both radii."""
        unit = self.unit
        reference = unit.target.reference
        if reference is None:
            return False
        other = reference.entity
        if other.air:
            return False
        reach = unit.melee_reach + unit.entity.collision_radius + other.collision_radius
        return guarded_sum_of_squares(other.x - unit.entity.x,
                                      other.y - unit.entity.y) <= reach * reach

    def entry_decides_projectile(self):
        return bool(self.unit.melee_reach)

    def entry_fires(self):
        return not self.unit.melee_now

    def sequence_damage(self, base):
        unit = self.unit
        if unit.evolution is not None:
            found = self.battle.evolution.attack_damage(unit, base)
            if found is not None:
                return found
        return HitQueries.sequence_damage(self, base)

    def next_hit_id(self):
        self.battle.hit_id += 1
        return self.battle.hit_id

    def owner_movement_on(self):
        return self.unit.entity.movement_active

    def hit_allowed(self):
        # crforge CharacterEntity.hitAllowed @ 1f4243c4aec474199ba83edc329b651686c350c6:
        # a hit its target lets through starts the BuffWhenNotAttacking countdown,
        # and the same state visit takes the Invisibility buff off the carrier, so
        # the Ghost is targetable from the tick its own hit lands.
        unit = self.unit
        restore = getattr(unit, "invisibility_restore_ms", -1)
        if restore < 0:
            row = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
            restore = _invisibility_restore_ms(row)
            unit.invisibility_restore_ms = restore
        if restore:
            unit.invisibility_timer_ms = restore
        if unit.evolution is not None:
            self.battle.evolution.hit_allowed(unit)
            self.battle.evolution.attack_start(unit)

    def run_attack_action(self, target):
        if self.unit.evolution is not None:
            self.battle.evolution.attack_action(self.unit, target)

    def attack_counted(self):
        unit = self.unit
        unit.attack_count += 1
        if unit.ramp is not None:
            unit.battle._ramp_attack(unit)

    def deal_damage(self, target, damage, hit_id, direction_x, direction_y):
        if target is None:
            return
        unit = self.battle.view_unit(target)
        if unit is None or unit.dead:
            return
        if self.battle._hit_hook:
            # A Ronin's parry decides the amount first (card_effects.direct_hit);
            # only the direct-hit path is parried, never a projectile or area.
            damage = self.battle.card_effects.direct_hit(self.unit, unit, damage)
        queries = UnitDamageQueries(unit, self.unit, hit_id, reflectable=True)
        result = DamageApplication.damage(unit.hp, damage, 0, direction_x, direction_y, queries)
        if result.died:
            self.battle.on_death(unit)
            if self.unit.evolution is not None:
                # The evolved attacker's direct hit killed (Evo P.E.K.K.A).
                self.battle.evolution.killed(self.unit, unit)
        # WorldEntity.directHitDealt makes the row's AreaEffectOnHit once this
        # one direct hit has been dealt; an area hit makes none. This engine has
        # no shipped row with both a projectile and AreaEffectOnHit, so the
        # direct-hit path is the only one that can reach it.
        if self.unit.heal_on_hit:
            self.battle._heal_on_hit(self.unit)

    def launch_projectiles(self, t, target, sequence_index, special):
        if self.unit.evolution is not None and self.battle.evolution.launch(self.unit, target):
            return
        # The Hunter's volley and the Fisherman's hook (src/crsim/special_attacks.py,
        # the development notes); every other row pays one set lookup.
        if ((self.unit.row in special_attacks.LAUNCH_ROWS
                 or (self.unit.evolved
                     and self.unit.card in special_attacks.LAUNCH_ROWS))
                and special_attacks.on_launch(self.battle, self.unit, target,
                                              sequence_index, special)):
            return
        self.battle.launch_projectile(self.unit, target)

    def step_pushback(self, target):
        # crforge WorldEntity.hitQueries().stepPushback (WorldEntity.java:739-752
        # @ 1f4243c4): the attack sequence step's MeleePushback moves a target
        # with a movement component away from the attacker, its
        # IsMeleePushbackAll lifting the gates; a building or tower stays.
        pushes = self.unit.sequence_pushbacks
        if not pushes or target is None:
            return
        index = self.unit.target.attack_sequence_index
        if index < 0 or index >= len(pushes):
            return
        distance, lift = pushes[index]
        if distance < 1:
            return
        victim = self.battle.view_unit(target)
        if (victim is None or victim.kind != "troop" or victim.speed_config.speed < 1
                or not victim.entity.movement_active):
            return
        self.battle._push_unit(victim, self.unit.entity.x, self.unit.entity.y,
                               distance, lift_gates=lift)

    def hit_ended(self):
        # crforge CharacterEntity.hitEnded @ 1f4243c4aec474199ba83edc329b651686c350c6:
        # a Kamikaze row destroys itself at the end of its hit, after the
        # direct hit or the launch; the death slot then runs in the same pass,
        # which is where BattleRam leaves its two Barbarians. A row with a
        # KamikazeTime instead only marks its hit ended and drains its whole
        # hit points over that time (CharacterEntity.kamikazeDrain), its hits
        # still landing. Its own self-kill is queued as the killing hit, so a
        # Kamikaze row never runs a second death.
        unit = self.unit
        # hitStarted is set by HitApplication.apply for every hit it runs and
        # cleared when the target changes, so a bare end with no hit behind it
        # is not the end of a hit and must not destroy the row.
        if not unit.kamikaze or unit.dead or not unit.target.hit_started:
            return
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        drain_ms = data.get("kamikaze_time", 0) or 0
        if drain_ms > 0 and unit.hp is not None:
            visits = max(1, drain_ms // TICK_MS)
            share = max(1, unit.hp.maximum // visits)
            # One drain step per 50 ms visit, as CharacterEntity.kamikazeDrain
            # queues it; HitPoints.decay keeps the carry and runs on_death at
            # the last step.
            unit.decay_step = share * 100
            unit.hp.decay_step = unit.decay_step
            return
        self.battle.on_death(unit)

    def skips_end_of_discarded_hit(self):
        # LOGIC_SKIP_KAMIKAZE_ON_DISCARDED_HIT is set in the shipped 16.635.8
        # globals.json. A hit discarded for distance (the target left the
        # attack range during the wind-up) skips hitEnded, so a Kamikaze unit
        # whose hit landed nothing lives on (crforge HitApplication.apply
        # @ 1f4243c4aec474199ba83edc329b651686c350c6). The 16.402 rule always
        # ended the hit; this engine reads the shipped tables.
        return True

    def area_damage(self, x, y, radius, damage, tower_damage, hit_id):
        self.battle.deal_area_damage(self.unit, x, y, radius, damage, tower_damage, hit_id,
                                     reflectable=True)


class UnitDamageQueries(DamageQueries):
    def __init__(self, target_unit, attacker, hit_id, reflectable=False,
                 passes_hidden=False):
        self.target_unit = target_unit
        self.attacker = attacker
        self.hit_id = hit_id
        self.passes_hidden = passes_hidden
        # True only for a hit of a unit's own attack (its melee hit or its own
        # projectile): the hits a reflecting unit strikes back at. A spell, an
        # area effect and a reflected hit itself are never struck back.
        self.reflectable = reflectable

    def hidden(self):
        # crforge WorldEntity damage queries (WorldEntity.java:1258-1263): the
        # damage entry refuses a hidden entity (a Tesla underground) unless the
        # hit passes hidden units (an area effect with AffectsHidden).
        return (not self.passes_hidden
                and self.target_unit.entity.flags & self.target_unit.entity.flag_bits.hidden != 0)

    def before_subtraction(self):
        # Reached only for a hit that lands on hit points of 1 or more, the
        # reflect's own precondition (crforge HitQueue.reflect).
        if self.reflectable and self.target_unit.reflect_buff:
            self.target_unit.battle._reflect(self.target_unit, self.attacker)

    def crown_tower_target(self):
        return self.target_unit.kind in ("king", "princess")

    def immune(self):
        # BattleWorld.DEATH_SPAWN_IMMUNE_FIRST_TICK: a death spawn's child
        # refuses damage on the tick it is made (CharacterEntity.accepts
        # @ 1f4243c4aec474199ba83edc329b651686c350c6). The flag expires at the
        # tick's end, so it is never a permanent immunity.
        return bool(getattr(self.target_unit, "spawn_immune", False)
                    and self.target_unit.battle.time_ms
                    < self.target_unit.spawn_immune_until_ms)

    def battle_tick(self):
        return self.target_unit.battle.tick

    def hit_counted(self):
        attacker = self.attacker
        if attacker is not None and getattr(attacker, "evolution", None) is not None:
            self.target_unit.battle.evolution.hit_counted(attacker, self.target_unit)

    def hit_points_taken(self, amount):
        target = self.target_unit
        if target.evolution is not None:
            target.battle.evolution.hit_points_taken(target, amount)

    def damage_forbidden(self):
        target = self.target_unit
        if target.evolution is None:
            return False
        return target.battle.evolution.damage_forbidden(target)

    def modify_damage(self, damage):
        # A buff's DamageReduction (Monk's ShieldBoostMonk), abilities.py. Only a
        # unit an effect marked pays the call (tests/test_zero_cost_hooks.py).
        target = self.target_unit
        if target.damage_reduction_percent or target.damage_taken_percent != 100:
            damage = _abilities.modify_damage(target, damage)
        if target.evolution is None:
            return damage
        # An evolution's own reduction (Evo Knight's while not attacking).
        return target.battle.evolution.damage_taken(target, damage)


# CustomFirstProjectile, which the generated rows do not carry yet: the first
# projectile of each hit's volley in place of the row's Projectile. From
# src/crsim/data/tables/csv_logic__characters__princess.toml: the Princess
# launches MultipleProjectiles = 5 of PrincessProjectileDeco (no damage, no
# radius) and the first of them is CustomFirstProjectile = PrincessProjectile
# (66 base -> 168 at level 11, radius 2000). The volley's other four arrows
# are decoration, so the one modelled launch is the custom first one (crforge
# ProjectileLauncher.java:97 @ 1f4243c4). Real game: the Princess deals 168
# area damage per volley (CR wiki dmg_11 168, splash radius 2); the deco
# projectile made her deal none.
CUSTOM_FIRST_PROJECTILE = {"Princess": "PrincessProjectile"}

# The HitBiggestTargets area effects a spell card makes, from the battle table
# (src/crsim/data/tables/csv_logic__characters__lightning.toml, [AEO.Lightning]):
# HitSpeedOffset 500, HitSpeed 500, LifeDuration 1500, Radius 3500, Projectile
# LighningSpell, OneHitPerTarget, MaximumTargets 1, no damage of its own. The
# generated Lightning row is the client's (hit_speed 460, damage 660 and no
# projectile), which made the card one instant 1689 hit on everything in its
# radius; the table is the battle authority.
BOLT_AREAS = {"Lightning": {"hit_speed_offset": 500, "hit_speed": 500, "life": 1500,
                            "radius": 3500, "projectile": "LighningSpell"}}

# A spell dropped from the sky onto its point after its deploy time, not flown
# from the King Tower. RoyalDelivery's [AEO.RoyalDeliveryArea]
# (src/crsim/data/tables/csv_logic__characters__royaldeliveryarea.toml) drops
# RoyalDeliveryProjectile on its own point (TargetProjectiles = false); the
# card's deploy time is 3 s (CR wiki "Royal Delivery": Deploy Time 3 sec,
# real_game_stats.json). The projectile is made on its point when the play
# resolves (a direct _spawn too) and waits this long (Projectile.delay_ms)
# before it lands: 3000 ms after the play's tick. It used to fly from the King
# at 5000 a tick and land 100-150 ms after the cast.
DROPPED_SPELL_DELAY_MS = {"RoyalDelivery": 3000 - TICK_MS}


def _spell_deploy_ms(card):
    """The wait before an instant spell acts: its summoned bottle's deploy time.

    Rage summons RageBottle (src/crsim/data/tables/
    csv_logic__characters__ragebottle.toml: a building, DeployTime 500), and
    the Rage area effect (with its RageDamage) is made when the bottle lands.
    Real game: Rage has a 0.5 s deploy time (CR wiki). The zone started at the
    cast, boosting from 50 ms. Only a summoned building with a deploy time
    delays: Heal's HealSpirit is a character card of its own.
    """
    child = (ALL_SPELLS.get(card) or {}).get("summon_character")
    if not child:
        return 0
    data = ALL_CARDS.get(child) or {}
    if not data.get("is_building"):
        return 0
    return data.get("deploy_time", 0) or 0


# crforge ProjectileEntity.HOP_DELAY_MS: a chained hop waits this long before it flies on.
HOP_DELAY_MS = 150


class Projectile:
    """A shot in flight: homing shots track their target, spells fly to a fixed point."""

    deflected_tower_percent = 100    # champion_abilities._deflect: 25 for a unit's shot

    def tower_share(self, damage):
        """What a crown tower takes of ``damage``."""
        return (crown_tower_damage(self.crown_percent, damage)
                * self.deflected_tower_percent // 100)

    def __init__(self, id_, owner, name, x, y, target_x, target_y, target=None,
                 level=None, rarity=None):
        self.id = id_
        self.owner = owner
        self.name = name
        self.x = x
        self.y = y
        # The launch point: a hit that lands exactly on its victim pushes it
        # along the flight direction instead (see Battle._push_unit).
        self.origin_x = x
        self.origin_y = y
        self.target_x = target_x
        self.target_y = target_y
        self.target = target
        self.dead = False
        data = PROJECTILES.get(name) or ALL_PROJECTILES.get(name, {})
        self.speed = data.get("speed", 600) or 600
        self.radius = data.get("radius", 0) or 0
        self.homing = bool(data.get("homing", False))
        self.pushback = data.get("pushback", 0) or 0
        self.crown_percent = data.get("crown_tower_damage_percent", 0) or 0
        self.rolling = name == "LogProjectileRolling"
        # A row with a ProjectileRange travels a line (Bowler boulder, Mega
        # Cannon): its push follows the travel direction, as the Log's does.
        self.line = (data.get("projectile_range", 0) or 0) > 1
        # A rolling line body (Bowler boulder): it flies to the point its
        # ProjectileRange from the launcher toward the target and hits every
        # ground unit its body (ProjectileRadius) passes, once each. Real game
        # (CR wiki/Sportskeeda "Bowler"): the boulder rolls through its target
        # and damages and knocks back everything behind it, ~7 tiles long.
        # crforge ProjectileData.homingLike + ProjectileEntity.aim +
        # ProjectileFlight cellPass per step @ 1f4243c4.
        self.pierce = name in LINE_BODY_PROJECTILES
        self.body_radius = data.get("projectile_radius", 0) or 0
        self.projectile_range = data.get("projectile_range", 0) or 0
        self.range = data.get("range", 0) or 0
        self.radius_y = data.get("radius_y", 0) or 0
        self.travelled = 0
        self.hit_ids = set()
        self.stun_ms = data.get("buff_time", 0) or 0
        # Where the flight started (a spawned fan turns from the start-to-aim
        # line), a hop's or a spawn's wait, and the flying body of a row that
        # flies to a point and hits what it passes (FirecrackerExplosion).
        self.start_x = x
        self.start_y = y
        self.delay_ms = 0
        self.piercing = False
        # A spell fired from the king is still the card's level and rarity; the
        # caller passes them. A troop's projectile owner is the troop, whose
        # level is its card level.
        if level is None:
            level = owner.level if owner is not None else 11
        rarity = _rarity(name) if rarity is None else rarity
        damage_mode = ALL_PROJECTILES.get(name, {}).get("damage_mode", data.get("damage_mode", 1))
        self.damage = _stat(data.get("damage", 0), level, rarity, damage_mode)
        self.hits_air = bool(data.get("aoe_to_air", False))
        self.hits_ground = bool(data.get("aoe_to_ground", True))
        # A spell cast from the king (set by the cast sites): its hits are not
        # an attack, so a reflecting unit does not strike back at them.
        self.cast = False
        # A boomerang (PingpongVisualTime, the Executioner's axe): it sweeps
        # out to its aim and back on its time, hitting what its body passes
        # (Battle._sweep_pingpong). 0 for every other row.
        self.pingpong_ms = data.get("pingpong_visual_time", 0) or 0
        self.body_radius = data.get("projectile_radius", 0) or 0
        # The widening of a line body's first pass (BattleWorld.registrationPass).
        self.start_extra_radius = data.get("projectile_start_extra_radius", 0) or 0

    def to_dict(self):
        return {"id": self.id, "kind": "projectile", "card": self.name,
                "player": self.owner.side if self.owner else -1,
                "x": self.x, "y": self.y}


class Zone:
    """A persistent area spell: Poison, Tornado, Earthquake, Rage or a Heal.

    The row publishes the whole effect on the buff: the damage is
    buff_data.damage_per_second at buff_data.hit_frequency, the heal is
    heal_per_second at the same frequency, the debuff is buff_data's multipliers
    over buff_time, and Rage has no damage at all. The zone lives for the row's
    life_duration and refreshes its buff on the damage cadence (Rage on the
    row's hit_speed, which is its only cadence). A heal's last application
    leaves an instance that heals for buff_time after the zone's life, so the
    zone keeps a tail for that long and heals in it.
    """

    def __init__(self, side, card, x, y, spell, level, rarity, attacker, now_ms):
        self.side = side
        self.card = card
        self.x = x
        self.y = y
        self.attacker = attacker
        self.radius = spell.get("radius", 0) or 0
        self.life_ms = spell.get("life_duration", 0) or 0
        self.until_ms = now_ms + self.life_ms
        buff = spell.get("buff_data") or {}
        frequency = buff.get("hit_frequency", 0) or 0
        self.hit_frequency = frequency
        damage_per_second = _stat(buff.get("damage_per_second", 0), level, rarity, 1)
        # crforge BuffComponent.damagePerSecond / crownTowerDamage
        # (BuffComponent.java:850-875 @ 1f4243c4aec474199ba83edc329b651686c350c6):
        # the level's damage per second is rounded down to a multiple of the
        # hits in a second, and a crown tower's share is taken of that per-second
        # number (rounded up) before it is cut to one hit. Taking the share of
        # the per-hit damage instead gave Tornado 26 a tick at level 11
        # (84 x 30% rounded up); the real (wiki Cards table) and crforge number
        # is 25 (153 x 30% -> 46 a second, x 550 ms).
        if 1 <= frequency <= 1000:
            step = 1000 // frequency
            damage_per_second = damage_per_second // step * step
        self.damage = damage_per_second * frequency // 1000 if frequency else 0
        self.tower_damage = (crown_tower_damage(
            buff.get("crown_tower_damage_percent", 0) or 0, damage_per_second)
            * frequency // 1000) if frequency else 0
        # A building takes the row's building share (Earthquake 350) on top of
        # the plain number every other victim takes.
        self.building_percent = buff.get("building_damage_percent", 0) or 0
        self.speed_multiplier = buff_multiplier(buff.get("speed_multiplier", 0))
        self.hit_speed_multiplier = buff_multiplier(buff.get("hit_speed_multiplier", 0))
        # crforge BuffPush.push: the pull is AttractPercentage hundredths of
        # percent of the carrier's configured speed, scaled by PushSpeedFactor
        # and weakened by a positive PushMassFactor. The angles are the window
        # of a moving area effect; this one does not move, so they are read but
        # never exclude a static Tornado's victims.
        self.attract_percentage = buff.get("attract_percentage", 0) or 0
        self.lateral_push_percentage = buff.get("lateral_push_percentage", 0) or 0
        self.push_mass_factor = buff.get("push_mass_factor", 0) or 0
        self.push_speed_factor = buff.get("push_speed_factor", 0) or 0
        self.attract_min_angle = buff.get("attract_min_angle", 0) or 0
        self.attract_max_angle = buff.get("attract_max_angle", 0) or 0
        self.pulls = bool(self.attract_percentage or self.lateral_push_percentage)
        self.buff_name = spell.get("buff") or card
        self.buff_time = spell.get("buff_time", 0) or 0
        self.only_own = bool(spell.get("only_own_troops"))
        self.hits_air = spell.get("hits_air", True)
        self.hits_ground = spell.get("hits_ground", True)
        self.affects_hidden = bool(spell.get("affects_hidden"))
        self.enable_stacking = bool(buff.get("enable_stacking"))
        self.source_key = id(self)
        self.next_damage_ms = now_ms + frequency if self.damage and frequency else None
        self.buff_period = frequency or (spell.get("hit_speed", 0) or 0) or TICK_MS
        has_buff = (self.speed_multiplier != 1.0 or self.hit_speed_multiplier != 1.0)
        self.next_buff_ms = now_ms if has_buff else None
        # The heal is dealt once per hit frequency, the first one frequency
        # after the instance is applied (BuffInstance.countHit). The last
        # application is on the zone's final tick, so its instance heals for
        # buff_time more.
        heal_per_second = _stat(buff.get("heal_per_second", 0), level, rarity, 1)
        self.heal = heal_per_second * frequency // 1000 if (frequency and heal_per_second) else 0
        self.over_heal = buff.get("allowed_over_heal_perc", 0) or 0
        self.heal_until_ms = (self.until_ms + self.buff_time) if self.heal else self.until_ms
        self.next_heal_ms = now_ms + frequency if (self.heal and frequency) else None
        # A one-hit heal area (HitSpeed 0, the Heal Spirit's impact area): it
        # hits once, on its first update, and each troop it lists then keeps
        # its buff for buff_time wherever it walks (crforge AreaEffectEntity.
        # filterHitDue: "a row without a HitSpeed hits once, on the step of its
        # offset"). Set by Battle._impact_area_effect; the targets are listed on
        # the zone's first tick.
        self.one_hit = False
        self.fixed_targets = None

    def tick(self, battle, now_ms):
        if self.one_hit and self.fixed_targets is None:
            self.fixed_targets = battle._zone_targets(self)
            self.next_heal_ms = now_ms + self.hit_frequency if self.heal else None
            self.heal_until_ms = now_ms + self.buff_time
        if now_ms <= self.until_ms:
            while (self.next_damage_ms is not None and self.next_damage_ms <= now_ms
                   and self.next_damage_ms <= self.until_ms):
                battle._zone_damage_tick(self)
                self.next_damage_ms += self.hit_frequency
            while (self.next_buff_ms is not None and self.next_buff_ms <= now_ms
                   and self.next_buff_ms <= self.until_ms):
                battle._zone_buff_tick(self)
                self.next_buff_ms += self.buff_period
            if self.pulls:
                battle._zone_pull_tick(self)
        while (self.next_heal_ms is not None and self.next_heal_ms <= now_ms
               and self.next_heal_ms <= self.heal_until_ms):
            battle._zone_heal_tick(self)
            self.next_heal_ms += self.hit_frequency


class Battle:
    """The 1v1 match: entities, projectiles, elixir, hand and the win rules."""

    # abilities.champion_rows(), read once (a class attribute: forks share it).
    _champion_rows = None

    def __init__(self, decks=None, levels=None, seed=0x12345678, king_levels=(11, 11),
                 heroes=None, id_base=0, card_levels=None, player_words=None,
                 start_cooldown=False, tower_troops=None, tower_levels=None,
                 slot_flags=None, event_cards=False):
        if Battle._champion_rows is None:
            Battle._champion_rows = _abilities.champion_rows()
        decks = decks or (HOG_CYCLE_2_8, HOG_CYCLE_2_8)
        # The new-card rules (card_effects: Void, Vines, Goblin Curse, Spirit
        # Empress, Ronin's parry, event-only cards). Event cards are refused on
        # the ladder (NotVisible rows); an event battle passes event_cards=True.
        # Every hook below is gated by a cheap check, so a battle without
        # these cards does no extra per-tick work.
        self.card_effects = CardEffects(self, ladder=not event_cards)
        # play_card asks card_effects first only if a deck holds a card it
        # decides (an event-only card on the ladder, the Spirit Empress).
        self._play_hook = any(
            name in SPIRIT_EMPRESS_SPELLINGS or (not event_cards and is_event_only(name))
            for deck in decks for name in deck)
        # A direct hit asks card_effects only once a Ronin exists (_register).
        self._hit_hook = False
        # Opt-in battle-start deploy lock (see START_COOLDOWN_MS); off by
        # default because most unit tests play a card on tick 0.
        self.start_cooldown = bool(start_cooldown)
        self.tile_map = standard_1v1()
        self.grid = CellGrid(self.tile_map, G.PATHFINDING_DYNAMIC_OCCLUSIONS,
                             G.PATHFINDING_BUILDING_COST)
        self.index = SpatialIndex(WIDTH, HEIGHT)
        self.targeting_globals = targeting_globals
        self.movement_globals = MovementGlobals.for_standard_arena(WIDTH)
        self.speed_globals = SpeedGlobals()
        self.timeline = Timeline(DEFAULT_TIMELINE)
        self.random = BattleRandom(seed)
        self.units = []
        # Set by _register when a champion or hero body joins: the next step
        # lets the ability system follow it (see step, AbilitySystem._discover).
        self._ability_wake = False
        # Bumped whenever the live roster changes (a unit registered or removed),
        # so _wire_chain can skip a chain already wired against this roster.
        self.roster_version = 0
        self.views = {}
        self.projectiles = []
        self.zones = []
        self.bolt_areas = []
        self.pending_area_objects = []
        # Reflected hits waiting for the tick's drain (Battle._drain_reflects).
        self.pending_reflects = []
        self.next_id = id_base + 1
        # Every launched shot is numbered in its own kind band, outside the
        # entity ids: crforge EntityHolder.add numbers an entity kind *
        # IDS_PER_KIND + count, and the recordings number shots from 4000000
        # (real_ladder: the Flying Machine's first three shots are 4000000-2)
        # while units start at 5000000.
        self._shot_ids = PROJECTILE_ID_BAND - 1
        self.hit_id = 0
        self.tick = 0
        self.time_ms = 0
        self.game_over = False
        self.winner = None
        self.end_delay_ms = 0
        self.tiebreaker = False
        self.damage_held = False
        self.attack_timers_held = False
        self.plays = []
        self.pending_spawns = []
        # special_attacks' per-battle state; made by its first bullet, hook or fireball.
        self.special_attacks_state = None
        self.pending_spells = []
        self.crowns_lost = [0, 0]
        levels = levels or (11, 11)
        self.levels = levels
        self.card_levels = card_levels or ({}, {})
        self.heroes = set(heroes or ())
        # Card evolutions (crsim.evolution, the development notes). The runtime's
        # play hook runs only when a deck carries an evolution slot flag (_evo_plays);
        # its tick, impact and cast hooks only once an evolved body or cast has been
        # made (_evo_on, set by the runtime). Per-unit hooks test unit.evolution. With
        # no flag and no evolved row nothing here runs.
        self.evolution = _evolution.EvolutionRuntime(self)
        # The rows evolution modules derived for this battle while another battle ran
        # (evolution.activate_rows); a new battle starts from the generated tables.
        self.runtime_rows = {}
        _evolution.activate_rows(self)
        self._evo_plays = False
        self._evo_on = False

        # The reference setup hands each player's data over before the deal and
        # draws once for the one choice it lists (ReplayScenario's two
        # addPlayerData calls, NO_EMOTES_CHOICES); each shuffle then adds that
        # scenario avatar's accountID.lo to its draw (LadderMatch).  Without
        # player words the historical seed path is kept (no player-data draws,
        # draw + side), so every existing seeded run deals as it did.
        if player_words is not None:
            for _ in range(2):
                self.random.next(1)

        # Each side's king, princesses and match state.
        self.sides = []
        for side in range(2):
            # A deck card's cost comes from the curated table when it has one and
            # from the shipped tables otherwise; falling back to 0 made every
            # non-Hog card free to play.
            # A card with a live evolution carries its evolved row (MatchCard
            # evolved_spells), so MatchSide counts its plays when its slot is flagged.
            cards = [_evolution.match_card(name, COST.get(name, all_card_cost(name)),
                                           omit_from_starting_hand=_omitted_from_opening(name))
                     for name in decks[side]]
            flags = slot_flags[side] if slot_flags is not None else None
            flags = (_evolution.check_slot_flags(flags, len(cards)) if flags is not None
                     else [0] * len(cards))
            if any(flag & _evolution.EVOLUTION_SLOT for flag in flags):
                self._evo_plays = True
            side_state = MatchSide(cards, DEFAULT_TIMELINE.starting_elixir, flags)
            draw = self.random.next(0x0FFFFFFF)
            word = side if player_words is None else player_words[side]
            side_state.hand.deal(deck_order(cards, draw + word))
            self.sides.append(side_state)

        # Each side's King Tower, kept after it falls: it is a spell's source.
        self._kings = [None, None]
        # Each side's tower troop (support card) stands on both princess slots at its
        # own tower level; the defaults (the Princess at the king's level) keep every
        # existing battle as it was. See tower_troops.py and the development notes §3.1.
        self.tower_troops = tower_troops_mod.resolve(tower_troops, tower_levels, king_levels)
        for side in range(2):
            positions = TOWER_POSITIONS[side]
            for slot in ("left", "right", "king"):
                kind = "princess" if slot != "king" else "king"
                x, y = positions[slot]
                row, level = tower_troops_mod.tower_slot(tower_troops, tower_levels,
                                                         king_levels, side, kind)
                # The row is passed as its own override: the card catalogue resolves
                # "Cannoneer"/"DaggerDuchess" to their support-card names, not the row.
                unit = Unit(self, self._new_id(), side, kind, x, y, row, level,
                            active=(kind != "king"), row_override=row)
                unit.slot = slot
                tower_troops_mod.configure_tower(unit, self.tower_troops[side][0])
                self._register(unit)
                if kind == "king":
                    self._kings[side] = unit
        self._rebuild_index()
        # Dagger Duchess charge counters and Royal Chef cooking (tower_troops.py); None
        # when no tower carries a run, so the default Princess battle pays nothing per tick.
        self.tower_troop_runs = tower_troops_mod.TowerTroopRuns.for_battle(self)
        # Champion/hero ability slots, refunds and timed effects (abilities.py).
        self.abilities = _abilities.AbilitySystem(self)

    def new_projectile_id(self):
        """The next id of the projectile band (see ``_shot_ids``)."""
        self._shot_ids += 1
        return self._shot_ids

    def _new_id(self):
        id_ = self.next_id
        self.next_id += 1
        return id_

    def _register(self, unit):
        self.units.append(unit)
        if unit.kind in ("troop", "building") and (unit.row in self._champion_rows
                                                    or unit.hero_form):
            # AbilitySystem.ability_of's test, inlined so a battle without
            # champions or heroes never calls into abilities.py per step.
            self._ability_wake = True
        self.roster_version += 1
        if unit.row == RONIN_ROW:
            self._hit_hook = True
        self.views[id(unit.entity)] = unit
        self.selection_chain = getattr(self, "selection_chain", None)
        for chain in self._all_chains():
            chain.register(unit.view)
            # crforge WorldEntity.registerCandidates
            # (core/src/main/java/org/crforge/core/battle/unit/WorldEntity.java:642-668
            # @ 1f4243c4aec474199ba83edc329b651686c350c6): only the princess towers
            # are registerTower candidates; the opposing king "fills the side's tower
            # slot: it seeds the selection and is no candidate" (:650-654), so it is
            # registered as a view and as the seed only.
            if unit.kind == "princess" and unit.side != chain.state.owner.side:
                chain.register_tower(unit.view)
        if unit.kind == "king":
            for chain in self._all_chains():
                if chain.state.owner.side != unit.side and unit.slot == "king":
                    chain.seed = unit.view
        self._wire_chain(unit.selection, unit.side)
        if unit.row in special_attacks.REGISTER_ROWS:
            special_attacks.on_register(self, unit)
        elif unit.row in special_attacks.HALF_HEALTH_FORMS:
            special_attacks.state(self).halves.append([unit, None])
        if unit.start_area_object and not unit.is_clone:
            self._start_area_object(unit)

    def _start_area_object(self, unit):
        """The area effect a unit's row makes as the unit starts.

        crforge CharacterEntity.start / startOnAdmission (CharacterEntity.java:
        1396-1430 @ 1f4243c4aec474199ba83edc329b651686c350c6) schedule the
        row's OnStartingAction for a placed or spawned character; the Battle
        Healer's (ACTION.BattleHealerSpawnHeal, ExecuteIfTrue "!is_clone") makes
        BattleHealerSpawnHealArea where she stands, for her side and level.
        The action has no delay, so the area effect is admitted on the next
        tick, as the hit heal's is.

        Real game (Battle Healer card page, level 11): spawn healing 200,
        four pulses of 50 a quarter second apart, to friendly troops. The heal
        stops with the area's 1000 ms life (four pulses); the buff tail an
        ordinary heal zone keeps would double it.
        """
        name = unit.start_area_object
        row = ALL_SPELLS.get(name)
        if not row:
            return
        zone = Zone(unit.side, name, unit.entity.x, unit.entity.y, row,
                    unit.level, _rarity(name), unit, self.time_ms + TICK_MS)
        zone.heal_until_ms = zone.until_ms
        self.zones.append(zone)

    def _all_chains(self):
        return [u.selection for u in self.units if u.selection is not None]

    def _wire_chain(self, chain, side):
        """Gives a chain every live view, the opposing towers and the king seed."""
        # Every step below is idempotent for an unchanged roster: register is a
        # dict store under the same key, register_tower is guarded and the seed
        # is the same king view. Only _register and _cleanup change what it adds
        # (both bump roster_version), so a chain wired at this version is done.
        if chain.wired_roster == self.roster_version:
            return
        chain.wired_roster = self.roster_version
        for unit in self.units:
            if unit.removed:
                continue
            chain.register(unit.view)
            if unit.kind == "princess" and unit.side != side:
                if unit.view not in chain.registered_towers:
                    chain.register_tower(unit.view)
            if unit.kind == "king" and unit.side != side:
                # crforge WorldEntity.registerCandidates: the King fills the side's
                # tower slot - it seeds the selection and is never a candidate
                # itself, so the x-rule can only choose a princess.
                chain.seed = unit.view

    def view_unit(self, view):
        return self.views.get(id(view.entity))

    def _rebuild_index(self):
        self.index.rebuild([u.entity for u in self.units
                            if not u.removed and u.entity.collision_radius >= 1])

    # -- elixir, hand and placement ------------------------------------------

    def whole_elixir(self, side):
        return self.sides[side].whole_elixir()

    def _cost(self, card):
        # Not COST.get(card, all_card_cost(card)): that evaluated the fallback on
        # every call (the env asks several times per step per hand card).
        value = COST.get(card, _MISSING)
        return all_card_cost(card) if value is _MISSING else value

    def _level(self, side, card):
        """A card's own level, falling back to the side's default level.

        The level table is keyed by the gamedata card spelling.  A caller may
        name the card by that spelling, by a display alias, or by the resolved
        body row; try the caller's spelling first, then the resolved row, then
        any alias that resolves to it, before the side default.
        """
        levels = self.card_levels[side]
        if isinstance(card, str):
            if card in levels:
                return levels[card]
            row = resolve_card_row(card)
            if row in levels:
                return levels[row]
            spellings = getattr(self, "_level_spellings", None)
            if spellings is None:
                from .card_data_all import ALIASES
                spellings = {}
                for spelling, target in ALIASES.items():
                    spellings.setdefault(target, []).append(spelling)
                self._level_spellings = spellings
            for spelling in spellings.get(row, ()):
                if spelling in levels:
                    return levels[spelling]
        return self.levels[side]

    def can_play(self, side, card):
        # Hand legality at the card's own cost. The Mirror's item cost (its
        # cost plus the repeated card's) is checked by play_card, as crforge's
        # LadderMatch refuses it at play time; see play_cost. With the
        # battle-start lock on, nothing is playable before it ends (the gate
        # play_card applies), so a legality mask built on can_play agrees.
        if (getattr(self, "start_cooldown", False)
                and self.tick < START_COOLDOWN_MS // TICK_MS):
            return False
        # A card outside the deck has no index (-1). Hand.slot_of(-1) would match
        # an EMPTY (-1) slot while the hand refills, so -1 is refused here
        # (fuzz F7, docs/FUZZ.md).
        index = self._deck_index(side, card)
        cost = self._option_cost(side, card)
        return (index >= 0 and cost < 99
                and self.sides[side].whole_elixir() >= cost
                and self.sides[side].hand.slot_of(index) >= 0)

    def _option_cost(self, side, card):
        """The card's own cost, or for a card whose option follows the elixir held
        (the Spirit Empress: 6 mounted at 6+, else 3 on foot, card_effects
        spirit_empress_option) the option a play now would take. play_card's hook
        charges the option, so can_play and play_cost must agree with it (fuzz S4
        illegal_play_accepted|not_playable_now: a 3-elixir MergeMaiden play was
        accepted while can_play read the catalogue's 6)."""
        if self._play_hook:
            from .card_effects import SPIRIT_EMPRESS_SPELLINGS, spirit_empress_option
            if card in SPIRIT_EMPRESS_SPELLINGS:
                return spirit_empress_option(self.sides[side].whole_elixir())[1]
        return self._cost(card)

    def play_cost(self, side, card):
        """What a play of ``card`` would charge now, or None if it is refused outright.

        Every card charges its own cost except the Mirror, which charges its
        cost plus the side's last card's, capped at MAX_MANA, and is refused
        with nothing to repeat (the rule ``play_card`` applies). ``can_play``
        stays the hand-legality check at the card's own cost.
        """
        row = card if card in SPELL_CARDS else resolve_card_row(card)
        if row == "Mirror":
            # The Mirror repeats the copy of the last card the king's visit
            # made (MatchSide.lastPlayedCopy), as play_card does.
            last = self.sides[side].last_played_copy
            if last is None:
                return None
            return min(self._cost(last.name) + self._cost(card), MAX_MANA)
        return self._option_cost(side, card)

    def _deck_index(self, side, card):
        """The deck index a card is played from, accepting a row name or a display name.

        Legality is a property of the card in the hand, not of the first deck
        occurrence: a deck may repeat a card's name, and its first matching index
        can be in the queue while another copy sits in a slot. The hand is read
        first, in slot order, so several copies in hand play the lowest slot. A
        card that is not in the hand falls back to the first matching deck index;
        ``can_play`` still refuses it because ``Hand.slot_of`` answers -1.

        A deck slot is identified by its card first: a deck card whose own name
        is the requested one wins, in the hand and then in the deck. A row name
        or another alias matches only when no deck card carries the requested
        name. Two different cards that summon the same row (Minions and
        MinionHorde, Skeletons and SkeletonArmy, Lightning and GlobalLightning)
        are therefore distinct slots; matching by row made playing one charge
        and cycle the other (fuzz F9, docs/FUZZ.md).
        """
        deck = self.sides[side].deck
        slots = [index for index in self.sides[side].hand.slots if index >= 0]
        for index in slots:
            if deck[index].name == card:
                return index
        for i, match_card in enumerate(deck):
            if match_card.name == card:
                return i
        # A display name, client key or vision key ("Skeleton Army",
        # "skeleton-army") names its shipped card, which identifies the slot
        # before any row does.
        shipped = shipped_card(card)
        if shipped and shipped != card:
            for index in slots:
                if deck[index].name == shipped:
                    return index
            for i, match_card in enumerate(deck):
                if match_card.name == shipped:
                    return i
        if shipped:
            # A deck card spelled another way ("HealSpirit" for the shipped Heal)
            # is the same card.
            for index in slots:
                if shipped_card(deck[index].name) == shipped:
                    return index
            for i, match_card in enumerate(deck):
                if shipped_card(match_card.name) == shipped:
                    return i
        if shipped == card:
            # A shipped card the deck does not hold is not in the deck, even when a
            # deck card summons its row: GlobalLightning with Lightning in the deck
            # (fuzz S4 illegal_play_accepted|card_not_in_deck, seed 180) played and
            # charged the Lightning slot. Only a row name or an unshipped alias
            # ("Minion", "LighningSpell") falls through to the row match below.
            return -1
        wanted = {card, resolve_card_row(card)}
        for index in slots:
            match_card = deck[index]
            if match_card.name in wanted or resolve_card_row(match_card.name) in wanted:
                return index
        for i, match_card in enumerate(deck):
            if match_card.name in wanted or resolve_card_row(match_card.name) in wanted:
                return i
        return -1

    def can_place_troop(self, side, x, y, card=None):
        """The deployment-area rule, in game units.

        With a card, crforge's rule (deploy_mask.legal): the map check on the
        raw point, then a legal tile within 30 rings of the card's deploy mask.
        Without one, the legacy card-blind raw-point rule.
        """
        if card is not None:
            return deploy_legal(side, card, x, y, deploy_board(self))
        # The raw point, not its cell: div_or_zero truncates toward zero, so x or y in
        # (-500, 0) read as cell 0 and the point was legal (docs/FUZZ.md F8). The
        # card-aware rule above keeps crforge's MapCheck, whose x >= -499 is accepted
        # and then moved onto the arena by the placement search.
        if not (0 <= x < WIDTH * CELL_UNITS and 0 <= y < HEIGHT * CELL_UNITS):
            return False
        col = x // CELL_UNITS
        row = y // CELL_UNITS
        if self.grid.water(col, row):
            return False
        for unit in self.units:
            if unit.kind not in ("king", "princess", "building") or unit.dead:
                continue
            dx = unit.entity.x - x
            dy = unit.entity.y - y
            reach = unit.entity.collision_radius + 500
            if dx * dx + dy * dy < reach * reach:
                return False
        if side == 0:
            if row <= 1 and (col <= 10 or col >= 25):
                return False
            if row >= 30:
                return False
            if row >= 28 and (col <= 1 or col >= 34):
                return False
        else:
            if row >= 62 and (col <= 10 or col >= 25):
                return False
            if row <= 33:
                return False
            if row >= 34 and row <= 35 and (col <= 1 or col >= 34):
                return False
        return True

    def play_card(self, side, card, x, y, delay_ms=0):
        """Pays for and cycles a card, then queues its units or spell; a card whose
        evolution count has reached its cost is played as its evolved row."""
        if _evolution._active_battle[0] is not self:
            _evolution.activate_rows(self)
        if self._evo_plays:
            return self.evolution.play_card(self._play_card, side, card, x, y, delay_ms)
        return self._play_card(side, card, x, y, delay_ms)

    def _play_card(self, side, card, x, y, delay_ms=0):
        """Pays for and cycles a card, then queues its units or spell."""
        # The Mirror's repeated card re-enters this method before its effect is
        # resolved. The Mirror has already paid for and cycled itself, and the
        # repeated card is not in the hand, so the gates below do not apply.
        replaying = bool(getattr(self, "_mirror_replay", False))
        if (self.start_cooldown and not replaying
                and self.tick < START_COOLDOWN_MS // TICK_MS):
            # LadderMatch.gate: refused with START_COOLDOWN (0x16) while the
            # tick is below the start cooldown, 4500 ms = 90 ticks.
            return False
        if self._play_hook and not replaying:
            # card_effects decides an event-only card (refused on the ladder
            # before anything is spent) and the Spirit Empress (checked against
            # the option's cost, 3 or 6, not the catalogue's 6). None leaves the
            # play to the path below; a Mirror's replay is never intercepted.
            decided = self.card_effects.before_play(side, card, x, y, delay_ms)
            if decided is not None:
                return decided
        if not replaying and not self.can_play(side, card):
            return False
        # A Mirror's repeat is played at its item's level, not the card's own.
        mirror_level = getattr(self, "_mirror_replay_level", None) if replaying else None
        play_level = mirror_level if mirror_level is not None else self._level(side, card)
        # A card never plays below its real rarity's first level (Epic 6,
        # Legendary 9, Champion 11): the shipped rows are all labelled Common, so
        # without the floor a low side level kept scaling them down the Common
        # curve (scaling.card_level_floor; CARD_RARITY is the card catalogue's).
        play_level = card_level_floor(play_level, CARD_RARITY.get(shipped_card(card) or ""))
        # A spell card is already its own row. Resolving it through the summon
        # alias turns Rage into its dropped bottle (RageBottle) and Lightning
        # into GlobalLightning, neither of which is a playable spell row.
        row = card if card in SPELL_CARDS else resolve_card_row(card)
        if (row not in CARDS and row not in ALL_CARDS and row not in PROJECTILES
                and row not in SPELL_CARDS):
            # A spelling whose alias lands on a stat-less row ("Royal Recruits"
            # and "royal-recruits" -> SkeletonWarriors_SpookyChess) places its
            # card's own row: card_aliases.play_row, the bridge's resolution.
            try:
                row = alias_play_row(card)
            except KeyError:
                return False
            if (row not in CARDS and row not in ALL_CARDS and row not in PROJECTILES
                    and row not in SPELL_CARDS):
                return False
        if not replaying and row == "Mirror":
            # Ported from crforge core/src/main/java/org/crforge/core/battle/
            # match/LadderMatch.java:1119-1171, MatchSide.java:388-398 and
            # MirrorItem.java @ 1f4243c4aec474199ba83edc329b651686c350c6.
            # The Mirror repeats the side's last card at the point it is played,
            # for the Mirror's ManaCost plus the repeated card's, at most
            # MAX_MANA. A Mirror never replaces the last card, so a Mirror after
            # a Mirror repeats the same card again. With nothing to repeat the
            # play is refused before anything is spent or cycled.
            #
            # LadderMatch.mirrorItem reads MatchSide.lastPlayedCopy(), the copy
            # of the last card the king's visit makes at the end of each step
            # (MatchSide.visit), not lastPlayed: a card played in the same step
            # as the Mirror is not yet what the Mirror repeats.
            last = self.sides[side].last_played_copy
            if last is None:
                return False
            cost = min(self._cost(last.name) + self._cost(card), MAX_MANA)
            if self.sides[side].whole_elixir() < cost:
                return False
            index = self._deck_index(side, card)
            # The item's level: the Mirror's level field plus the global
            # MIRROR_LEVEL_OFFSET (1), floored at 0 and not capped
            # (LadderMatch.mirrorItem:1154-1159); the repeated card is placed at
            # item.level() = levelField + 1, one level above the Mirror's.
            mirror_level_field = self._level(side, card) - 1
            level_field = max(mirror_level_field + MIRROR_LEVEL_OFFSET, 0)
            item = MirrorItem(index, last, mirror_level_field, level_field, cost, 0, 0)
            self._mirror_replay = True
            self._mirror_replay_level = level_field + 1
            try:
                # Resolve the repeated card through this same method so a spell,
                # projectile, building or formation takes exactly its normal
                # path, at the item's level.
                placed = self.play_card(side, last.name, x, y, delay_ms)
            finally:
                self._mirror_replay = False
                self._mirror_replay_level = None
            # Standard1v1Battle.runMirror pays through place()'s callback, which
            # runs only when the placement placed the play: a repeated troop
            # refused by its placement spends nothing and cycles nothing.
            # MatchSide.play_mirror charges the item's cost, starts the repeated
            # card's production stop, cycles the Mirror and deliberately leaves
            # last_played alone.
            if placed:
                self.sides[side].play_mirror(item)
                self.plays.append((self.time_ms + delay_ms, side, card, x, y))
            return placed
        # crforge CardPlacement.place: the map check on the raw point, then the
        # card's deploy mask and the nearest-legal search; the play lands on the
        # point found (a spell on its clamped tile centre) or is refused. A
        # Mirror's repeat re-enters here with replaying set, so the repeated
        # card is placed through its own mask too.
        placement = deploy_place(side, card, x, y, deploy_board(self))
        if placement.code != DEPLOY_OK:
            return False
        if (not (0 <= x < WIDTH * CELL_UNITS and 0 <= y < HEIGHT * CELL_UNITS)
                and deploy_card_rules(card).spell):
            # A spell skips crforge's map check and its search clamps the point
            # into the arena, so crforge accepts a spell aimed off the arena. The
            # real client cannot aim one there (the drag is bounded by the arena)
            # and the bridge's inject already refuses such points; the engine
            # refuses it too, before anything is spent (fuzz F6, docs/FUZZ.md).
            # A Mirror's repeated spell re-enters here, so a refused repeat
            # leaves the Mirror unpaid as well.
            return False
        x, y = placement.x, placement.y
        if (row in SPELL_CARDS and not ALL_SPELLS.get(row, {}).get("projectile")
                and row not in ("FireballSpell", "LogProjectileRolling")):
            # An instant spell is still paid for and cycles its slot; returning
            # before `sides.play` made Zap, Arrows, Freeze and Rocket free and
            # left the hand untouched.
            index = self._deck_index(side, card)
            if not replaying:
                self.sides[side].play(index)
                self.plays.append((self.time_ms + delay_ms, side, card, x, y))
            entry = (self.time_ms + delay_ms + _spell_deploy_ms(row), side, row, x, y)
            if mirror_level is not None:
                # An optional sixth field carries the Mirror item's level to
                # the cast; an ordinary cast reads the card's own at its tick.
                entry += (mirror_level,)
            self.pending_spells.append(entry)
            return True
        index = self._deck_index(side, card)
        if not replaying:
            self.sides[side].play(index)
            self.plays.append((self.time_ms + delay_ms, side, card, x, y))
        # A projectile spell lands on the placed point: it is never spread into
        # a formation nor clamped into the deploy column (placement.interval is
        # None for a spell).
        if (row in SPELL_CARDS or row in ("FireballSpell", "LogProjectileRolling")
                or row in PROJECTILES):
            self.pending_spawns.append((self.time_ms + delay_ms, side, row, x, y,
                                        play_level, 0))
            return True
        self._cast_card_projectile(side, row, x, y, play_level)
        # The formation is the CARD's: a display name, client key or vision key
        # ("Skeleton Army", "three-musketeers") names the shipped card through
        # card_aliases.shipped_card before falling back to the body row, whose
        # own entry is a single body (or the Skeletons card's three).
        spawn = (SPAWN.get(card) or SPAWN_ALL.get(card)
                 or SPAWN_ALL.get(shipped_card(card) or "") or SPAWN.get(row)
                 or SPAWN_ALL.get(row) or {"count": 1, "radius": 0, "delay": 0})
        count = spawn.get("count", 1) or 1
        radius = spawn.get("radius", 0) or 0
        groups = spawn.get("children")
        if groups is None:
            groups = [(card, count, 0)]
        # crforge CardPlacement.java:187-190 falls back to the first child's own
        # spawn radius and then its collision radius when the card publishes no
        # summonRadius. Minions ships 0, and the fallback (500) is what places
        # its three bodies 1000 units apart in the recording.
        first_data = CARDS.get(groups[0][0]) or ALL_CARDS.get(groups[0][0]) or {}
        if not radius:
            radius = (first_data.get("spawn_radius", 0) or 0
                      or first_data.get("collision_radius", 0) or 0)
        spacing = spawn.get("delay", 0) or 0
        # SummonDeployDelaySecond staggers the second group (InitialDelay.select:
        # the Rascal Girls 100 ms apart after the boy) and SummonWidth lays the
        # formation on a line (Formation.java:144-151: Royal Recruits, Royal Hogs).
        second_spacing = spawn.get("delay_second", 0) or 0
        width = spawn.get("width", 0) or 0
        # crforge CardPlacement.java:173-215 and Formation.java @ 1f4243c4: the
        # formation takes the first group's count as primaryCount and the first
        # row's spawn_angle_shift as the whole formation's turn.
        angle_shift = first_data.get("spawn_angle_shift", 0) or 0
        origin_lane = assign_lane(self.tile_map, x, y, -1, 0)
        interval = placement.interval
        secondary = sum(children for _, children, _ in groups[1:]) if len(groups) > 1 else 0
        primary = groups[0][1] if groups else count
        offset = 0
        # SPELL_HERO.Goblins_hero summons GoblinHero (SummonCharacter) where the
        # plain card summons Goblin; the hero body carries the banner's
        # OnDeathAction.
        hero = self._hero_key(card, side) if self.heroes else None
        hero_child = HERO_CARDS[hero] if hero in HERO_GROUP_CARDS else None
        for name, children, extra_delay in groups:
            if hero_child is not None:
                name = hero_child
            child_data = CARDS.get(name) or ALL_CARDS.get(name) or {}
            flying = (child_data.get("flying_height", 0) or 0) > 0
            for i in range(children):
                index = offset + i
                # crforge Formation.offset (formation.py, shared with
                # fold_formation so a folded play cannot drift from this one).
                dx, dy = formation_offset(index, primary, secondary, radius, width,
                                          side, origin_lane, angle_shift)
                px = x + dx
                py = y + dy
                if interval is not None and not flying:  # CardPlacement.java:210-212
                    py = min(py, interval[1]) if py > interval[0] else interval[0]
                # CardPlacement.java:213-214: every created child is held in from
                # the arena edges by CREATION_INSET on both axes.
                px = min(max(px, 250), WIDTH * 500 - 250)
                py = min(max(py, 250), HEIGHT * 500 - 250)
                # crforge InitialDelay.select: every child is created on the play
                # tick and waits in WAITING_TO_DEPLOY for its turn; the old port
                # delayed the child's *creation* instead, so a staggered unit was
                # absent (and untargetable) for the first ticks of the play.
                _, wait_ms = initial_delay(
                    index, primary, first_data.get("deploy_time", 0) or 0, spacing,
                    second_spacing, bool(first_data.get("is_building", False)), 0)
                # Field 11 names the card played (Unit.played_card); 7-10 are
                # _tick_spawns' defaults.
                self.pending_spawns.append((self.time_ms + delay_ms,
                                            side, name, px, py, play_level,
                                            wait_ms if wait_ms > 0 else 0,
                                            None, None, False, False, card))
            offset += children
        return True

    # -- projectiles and damage -----------------------------------------------

    def _cast_card_projectile(self, side, card, x, y, level):
        """A troop card's own projectile, cast as the card is played.

        Ported from crforge BattleWorld.castSpell / castProjectiles
        (BattleWorld.java:1845-1890 and the troop branch near 2071-2076 @
        1f4243c4): a troop card whose row names a Projectile (the Mega
        Knight's MegaKnightAppear, the Royal Delivery's) casts it from its
        side's King Tower at the card's level, starting from the placed point
        less five times the king's collision radius along the length, whichever
        side plays, aimed at the point, before the play makes its units. Real
        game: the Mega Knight deals 430 area damage as he lands (level 11).
        The flight height and cast delay are not modelled (as for every spell).
        """
        spell = ALL_SPELLS.get(card) or {}
        name = spell.get("projectile")
        if not name or card in SPELL_CARDS:
            return
        king = self.find_king(side) or self._kings[side]
        if king is None:
            return
        row = ALL_PROJECTILES.get(name, {})
        rarity = _rarity(card)
        base = spell.get("damage")
        if base is None:
            base = row.get("damage", 0)
        start_y = y - 5 * (king.entity.collision_radius or 0)
        # Not an entity id: crforge numbers projectiles in their own kind band
        # (EntityHolder.add: kind * IDS_PER_KIND + count), so the scripted_ladder
        # recording numbers the Mega Knight right after the unit played before
        # it. Taking an id from the entity counter shifted every later id and
        # moved the replay's princess tower HP at tick 504.
        projectile = Projectile(self.new_projectile_id(), king, name, x, start_y, x, y,
                                level=level, rarity=rarity)
        projectile.homing = False
        projectile.cast = True
        projectile.damage = _stat(base, level, rarity, row.get("damage_mode", 1) or 1)
        if spell.get("radius") is not None:
            projectile.radius = spell["radius"]
        if spell.get("speed") is not None:
            projectile.speed = spell["speed"]
        projectile.side = side
        self.projectiles.append(projectile)

    def _projectile_target_buff(self, unit, projectile, owner):
        """Applies a projectile row's TargetBuff to a unit it reached.

        Only a freeze buff (speed or hit speed -100: ZapFreeze on Electro
        Dragon, Electro Spirit, Zappies, Lightning; Freeze on Ice Spirits;
        goblinstein's doctor) stops the target, through the stun path for the
        row's BuffTime: that path is what the crforge recordings were matched
        with. Any other buff goes on as a buff (combat.apply_projectile_buff):
        Ice Wizard / Giant Snowball / Fisherman slow (IceWizardSlowDown),
        Ram Rider's BolaSnare. A curse or a charm (Witch Mother's VoodooCurse,
        Super Mini PEKKA's PancakesCurse, Super Elite Archer's charm) has no
        multiplier this engine models and does nothing here: it used to fall
        back to the stun path, which froze a Witch Mother's target for 5 s and,
        through the stun gate, reset Inferno ramps and Sparky charges.
        Real game: only Zap-like buffs stun (CR wiki Ice Wizard, Mother Witch).
        """
        if projectile_freezes(projectile.name):
            unit.stun_until_ms = self.time_ms + projectile.stun_ms
        else:
            apply_projectile_buff(unit, projectile.name, owner)

    def _apply_curse(self, unit, projectile, owner):
        """Puts a projectile's cursing TargetBuff on a troop; True when it is one.

        A TargetBuff with a DeathSpawn (VoodooCurse: VoodooHog, DeathSpawnIsEnemy,
        count 1, IgnoreBuildings) marks the carrier for its BuffTime; should it
        die cursed, the spawn is made for the curser's side (_curse_spawn).
        Real game: a troop Mother Witch hexes and that dies within 5 s becomes a
        Cursed Hog for her side (wiki Mother Witch, "Curse Duration 5 sec").
        """
        row = ALL_PROJECTILES.get(projectile.name) or {}
        buff = row.get("target_buff_data") or {}
        if not buff.get("death_spawn"):
            return False
        if unit.kind != "troop" or (buff.get("ignore_buildings") and unit.entity.building):
            return True
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        if data.get("ignore_buff") == buff.get("name"):
            return True
        time_ms = row.get("buff_time", 0) or 0
        level = owner.level if owner is not None else 11
        unit.curse = (self.time_ms + time_ms, buff, level)
        return True

    def _curse_spawn(self, unit):
        """CharacterSpawns.buffDeathSpawns for a troop dying cursed.

        The child stands in front of the dying troop, both collision radii
        away toward its enemy, made at the curse's level for the dying troop's
        opponent (DeathSpawnIsEnemy), and deploys for its own deploy time.
        """
        curse = getattr(unit, "curse", None)
        if curse is None or unit.kind != "troop":
            return
        until_ms, buff, level = curse
        if self.time_ms > until_ms:
            return
        child = buff["death_spawn"]
        child_row = CARDS.get(child) or ALL_CARDS.get(resolve_card_row(child)) or {}
        side = unit.side ^ 1 if buff.get("death_spawn_is_enemy") else unit.side
        reach = unit.entity.collision_radius + (child_row.get("collision_radius", 0) or 0)
        x = unit.entity.x
        y = unit.entity.y + (reach if unit.side == 0 else -reach)
        col = div_or_zero(x, CELL_UNITS)
        row = div_or_zero(y, CELL_UNITS)
        if not (0 <= row < HEIGHT) or self.grid.water(col, row):
            y = unit.entity.y
        y = max(250, min(HEIGHT * CELL_UNITS - 250, y))
        deploy_ms = child_row.get("deploy_time", 0) or 0
        for _ in range(buff.get("death_spawn_count", 1) or 1):
            self.pending_spawns.append((self.time_ms, side, child, x, y, level, 0,
                                        deploy_ms, None, False, unit.is_clone))

    def _attach_following_area(self, unit, projectile):
        """The buff area a shot carries with it (its row's SpawnAreaEffectObject).

        The Super Archers' SuperArcherChargeArrow carries SuperArcherChargePull
        (FollowBehaviour FollowParent, StayAfterParentDies, r 3000, 1050 ms): its
        SuperArcherTornado buff burns 200 dps (Legendary, at the archer's level)
        on a 500 ms frequency, -50% to crown towers, and pulls enemies toward it
        (AttractPercentage 450). Real game: the Super Archers' charged arrow drags
        and damages the troops around it. Modelled as a Zone that rides the arrow
        while it flies and stays where it landed; without it the arrow (Damage 0)
        dealt nothing.
        """
        row = PROJECTILES.get(projectile.name) or ALL_PROJECTILES.get(projectile.name) or {}
        name = row.get("spawn_area_effect_object")
        spell = ALL_SPELLS.get(name) if name else None
        if not spell:
            return
        zone = Zone(unit.side, spell.get("buff") or name, projectile.x, projectile.y, spell,
                    unit.level, _rarity(unit.row), unit, self.time_ms)
        zone.row = name
        zone.follow_projectile = projectile
        self.zones.append(zone)

    def launch_projectile(self, unit, target):
        if target is None:
            return
        view = target
        tx = view.x()
        ty = view.y()
        start_x = unit.entity.x
        start_y = unit.entity.y
        dx = tx - start_x
        dy = ty - start_y
        length = isqrt(guarded_sum_of_squares(dx, dy))
        if length:
            start_x += div_or_zero(dx * 300, length)
            start_y += div_or_zero(dy * 300, length)
        name = unit.projectile
        if unit.evolution is not None:
            # An evolution that picks the shot (Evo Dart Goblin, Evo Princess).
            chosen = self.evolution.projectile_name(unit, self.view_unit(view))
            if chosen:
                name = chosen
        # A shot is numbered in its own kind band, not from the entity counter
        # (see new_projectile_id).
        projectile = Projectile(self.new_projectile_id(), unit,
                                name if name in ALL_PROJECTILES or name in PROJECTILES
                                else unit.projectile,
                                start_x, start_y, tx, ty, target=view)
        # A row the generator does not emit yet flies as the unit's own shot.
        projectile.name = name
        if projectile.pierce and length and projectile.projectile_range >= 1:
            # crforge ProjectileEntity.aim: the aim is the row's range from the
            # launcher toward the hit position, and the target is forgotten.
            toward = [dx, dy]
            normalize(toward, projectile.projectile_range)
            projectile.target_x = unit.entity.x + toward[0]
            projectile.target_y = unit.entity.y + toward[1]
            projectile.target = None
        self.projectiles.append(projectile)
        if projectile.name in FOLLOWING_AREA_PROJECTILES:
            self._attach_following_area(unit, projectile)
        if projectile.pierce and projectile.target is None:
            # BattleWorld.registrationPass: a line body's first pass runs where
            # it starts, its body widened by the row's ProjectileStartExtraRadius
            # (the Magic Archer's 400 reaches a body standing at his bow).
            self._line_pass(projectile, projectile.start_extra_radius)
        if projectile.pingpong_ms >= 1 and projectile.body_radius >= 1:
            self._launch_pingpong(unit, projectile, tx, ty)
            return
        if projectile.target is None:
            # A line body has forgotten its target, so its landing releases nothing:
            # what it added stayed for good. A Knight that four Bowler boulders had been
            # aimed at kept 1156 damage "on its way", and no tower shot at it again.
            return
        target_entity = view.entity
        # crforge WorldEntity.addPendingDamage
        # (core/src/main/java/org/crforge/core/battle/unit/WorldEntity.java:1474-1492
        # @ 1f4243c4aec474199ba83edc329b651686c350c6) and
        # ProjectileEntity.registerPending (:1359-1373): a homing shot adds its damage
        # and raises the pending duration to its flight time - the distance from where
        # it stands to the target over its speed per 50 ms - rounded up to 50 ms and
        # capped at 1000. A flat 1000 ms sentinel kept every flight over the
        # validator's 600 ms gate, so a doomed target was never dropped.
        flight_ms = div_or_zero(
            isqrt(guarded_sum_of_squares(tx - start_x, ty - start_y)) * TICK_MS,
            projectile.speed)
        rounded_ms = (flight_ms + 49) // 50 * 50
        target_entity.pending_damage_amount += projectile.damage
        target_entity.pending_damage_duration_ms = min(
            max(target_entity.pending_damage_duration_ms, rounded_ms), 1000)

    def _launch_pingpong(self, unit, projectile, tx, ty):
        """Aims a boomerang and holds its launcher's targeting until it is back.

        Ported from crforge ProjectileEntity.launch/place/aim and
        ProjectileFlight.sweep/arrive (core/src/main/java/org/crforge/core/
        battle/projectile/ @ 1f4243c4aec474199ba83edc329b651686c350c6). The
        axe is a body that flies to a point (ProjectileRadius 1000, a range,
        no homing): its aim is ProjectileRange (7000) from the launcher toward
        the target, held to at least MinDistance from its start, and it
        forgets the target. The launcher's targeting visit is suspended with a
        resume delay of PingpongVisualTime (1500 ms), and the sweep advances by
        the launcher's buffed 50 ms step fixed at launch.

        Real game (Executioner card page): hit speed 0.9 s plus Axe Time 1.5 s,
        one throw every 2.4 s, hitting on the way out and back.
        """
        vec = [tx - unit.entity.x, ty - unit.entity.y]
        if projectile.range >= 1:
            normalize(vec, projectile.range)
        projectile.target_x = unit.entity.x + vec[0]
        projectile.target_y = unit.entity.y + vec[1]
        row = ALL_PROJECTILES.get(projectile.name) or {}
        least = row.get("min_distance", 0) or 0
        if least:
            vec = [projectile.target_x - projectile.x, projectile.target_y - projectile.y]
            if isqrt(guarded_sum_of_squares(vec[0], vec[1])) < least:
                normalize(vec, least)
                projectile.target_x = projectile.x + vec[0]
                projectile.target_y = projectile.y + vec[1]
        projectile.target = None
        projectile.start_x = projectile.x
        projectile.start_y = projectile.y
        projectile.pingpong_time = 0
        projectile.pingpong_step = unit._scale_attack_time(TICK_MS)
        t = unit.target
        t.visit_suspended = True
        t.resume_delay_elapsed_ms = 0
        t.resume_delay_ms = projectile.pingpong_ms

    def _sweep_pingpong(self, projectile):
        """One step of a boomerang (crforge ProjectileFlight.fly/sweep/arrive).

        Once its time is up it lands back at its start and lets its
        launcher's targeting go on (WorldEntity.pingpongReturned); its arrival
        hits nothing. Otherwise its time moves on by its step and it stands at
        the start plus sin(180 * share of the time) of the way to the aim, so
        it reaches the aim halfway and is back at the end. On the step that
        crosses halfway it does not move but forgets what it has hit, so it
        hits everything again on the way back. Each step its body hits what it
        covers where it stood before the step.
        """
        total = projectile.pingpong_ms
        if projectile.pingpong_time >= total:
            projectile.x, projectile.y = projectile.start_x, projectile.start_y
            projectile.dead = True
            owner = projectile.owner
            if owner is not None and not owner.dead and not owner.removed:
                owner.target.visit_suspended = False
            return
        before = projectile.pingpong_time
        half = total >> 1
        after = before + projectile.pingpong_step
        projectile.pingpong_time = after
        if after >= half and before < half:
            projectile.hit_ids.clear()
            return
        x, y = projectile.x, projectile.y
        sine = sine1024(div_or_zero(after * 180, total))
        projectile.x = projectile.start_x + _shift_toward_zero(
            sine * (projectile.target_x - projectile.start_x))
        projectile.y = projectile.start_y + _shift_toward_zero(
            sine * (projectile.target_y - projectile.start_y))
        self._body_pass(projectile, x, y)

    def _body_pass(self, projectile, x, y):
        """A flying body's hits where it stands (crforge BattleWorld.cellPass and
        HitQueue.travellingHit): every enemy its circle covers, once per entry
        in its hit list, with the row's air/ground filters; an untouchable one
        is listed and spared."""
        owner = projectile.owner
        side = owner.side if owner is not None else getattr(projectile, "side", -1)
        radius = projectile.body_radius
        for unit in list(self.units):
            if unit.dead or unit.removed or unit.hp is None or unit.side == side:
                continue
            if unit.id in projectile.hit_ids:
                continue
            entity = unit.entity
            if not within_circle_shape(entity, x, y, radius):
                continue
            if untouchable(entity, True) or has_flag(entity, "UNTARGETABLE"):
                projectile.hit_ids.add(unit.id)
                continue
            if has_flag(entity, "HIDDEN"):
                continue
            if entity.air and not projectile.hits_air:
                continue
            if not entity.air and not projectile.hits_ground:
                continue
            projectile.hit_ids.add(unit.id)
            if unit.kind in ("king", "princess"):
                damage = projectile.tower_share(projectile.damage)
            else:
                damage = projectile.damage
            queries = UnitDamageQueries(unit, owner, self._new_id(),
                                        reflectable=not projectile.cast)
            result = DamageApplication.damage(unit.hp, damage, 0, entity.x - x,
                                              entity.y - y, queries)
            if result.died:
                self.on_death(unit)

    def deal_area_damage(self, attacker, x, y, radius, damage, tower_damage, hit_id,
                         hits_air=True, hits_ground=True, chain=None, reflectable=False,
                         reaches_hidden=False):
        views = [u.view for u in self.units if not u.removed and not u.dead]
        area = Area(x, y, radius, damage, tower_damage, hit_id, 0, False,
                    hits_air, hits_ground, False)
        queries = BattleAreaQueries(self, attacker, reflectable, reaches_hidden)
        outcome = AreaDamage.damage(attacker.target, views, area, queries, chain=chain)
        return outcome

    def on_death(self, unit):
        # A death slot runs once. A Kamikaze unit's self-kill and the tick's
        # cleanup can both reach the death in the same pass; a second run
        # would spawn its death children twice and count a tower's crown
        # twice (crforge HitQueue.kamikazeKill queues one kill for the drain,
        # and EntityDeaths runs the slot at that one death).
        if unit.dead:
            return
        if self.card_effects.curses:
            # A troop under a Goblin Curse leaves a Goblin for the caster.
            self.card_effects.before_death(unit)
        killed = unit.hp is not None and unit.hp.hit_points < 1
        unit.dead = True
        unit.view.hit_points_present = False
        unit.entity.alive = False
        if unit.kind == "king":
            # crforge derives a side's crowns from the enemy's towers: three once
            # the king is dead, however many princess towers still stand
            # (LadderMatch.crowns, LadderMatch.java:899-918
            # @ 1f4243c4aec474199ba83edc329b651686c350c6). Assign, never add, so
            # princesses already felled are not counted twice.
            self.crowns_lost[unit.side] = 3
        elif unit.kind == "princess":
            # One crown a princess, capped at two while the king stands; a king
            # felled earlier in the same tick already made the side three.
            if self.crowns_lost[unit.side] < 2:
                self.crowns_lost[unit.side] += 1
            king = self.find_king(unit.side)
            if king is not None:
                king.activation_delay_ms = 3300
        for chain in self._all_chains():
            if chain.state.reference is unit.view:
                chain.state.reference = None
        # An evolution may replace an evolved body's death columns (Evo Skeleton
        # Barrel drops its containers instead of the base death spawn).
        if self._evo_on:
            # Live evolved bodies that listen for deaths (Evo Witch, Evo Musketeer).
            self.evolution.troop_destroyed(unit)
        if unit.evolution is not None:
            if self.evolution.death(unit):
                return
            self._death_columns(unit)
            # An evolution whose death runs after the row's own (on_death(killed=)).
            self.evolution.after_death(unit, killed)
            return
        self._death_columns(unit)

    def _death_columns(self, unit):
        """The death slot's row columns: mana, area effect, death spawn and damage."""
        # crforge's death slot pays the row's ManaOnDeath before its area effect,
        # death damage and death spawn (EntityDeaths.deathSlot, 359-400).
        self._death_mana(unit)
        self._death_area_effect(unit)
        if unit.row in _HERO_DEATH_ROWS:
            # The last hero goblin leaves the banner; a hero Tombstone's fall
            # opens the passive monster's button (hero_abilities_more, 1c).
            from . import hero_abilities_more
            hero_abilities_more.on_hero_body_death(self, unit)
        # EntityDeaths.deathSlot: the buffs' death spawns follow the area effect.
        self._curse_spawn(unit)
        self._death_location_spawns(unit)
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        if unit.evolved and unit.row != unit.card:
            # An evolved body dies by its own row's death columns (Evo Goblin Drill's
            # dig surfaces as GoblinDrill_EV1); unit.card stays the base card.
            data = _evolution.evolved_row(unit.row) or data
        children = data.get("death_spawn_count", 0) or 0
        child = data.get("death_spawn_character")
        # Naming a death character implies one of it: Balloon, BalloonHero and the
        # Capturable*/egg rows publish a character with a zero count, and the
        # character used to be dropped.
        if child and not children:
            children = 1
        if children and child:
            radius = data.get("death_spawn_radius", 0) or 0
            deploy = data.get("death_spawn_deploy_time", 0) or 0
            self._queue_children(unit, child, children, radius, deploy,
                                 push_back=bool(data.get("death_spawn_pushback")),
                                 immune=True)
        # A bomb row carries its blast on the death columns. These rows have no
        # hitpoints column at all, so they are never targeted and only reach here
        # through _cleanup's token check below.
        blast = data.get("death_damage", 0) or 0
        if blast:
            # The blast is a base at the unit's level like any other damage
            # (crforge DeathDamage / the death AEO scale on CARD_DAMAGE with the
            # AEO's rarity). It used to be dealt raw: Balloon 94 (real 240 at
            # level 11), Golem 88 (225), Giant Skeleton 269 (688).
            death_rarity = data.get("death_damage_rarity")
            rarity = (_RARITIES[death_rarity] if death_rarity in _RARITIES
                      else _rarity(unit.row or unit.card))
            blast = _stat(blast, unit.level, rarity, 1)
            radius = data.get("death_damage_radius", 0) or 0
            tower_blast = crown_tower_damage(
                data.get("crown_tower_damage_percent", 0) or 0, blast)
            outcome = self.deal_area_damage(
                unit, unit.entity.x, unit.entity.y, radius, blast, tower_blast,
                self._new_id(), True, True)
            push = data.get("death_push_back", 0) or 0
            if push and outcome is not None:
                for victim in outcome.victims:
                    target = self.view_unit(victim)
                    if target is not None and not target.dead:
                        self._push_unit(target, unit.entity.x, unit.entity.y, push)
        # A DeathSpawnProjectile (the Phoenix's fireball) after the death spawn, as
        # crforge EntityDeaths.deathProjectiles runs it; once, behind the dead guard.
        if unit.row in special_attacks.DEATH_ROWS:
            special_attacks.on_death(self, unit)
        # After the death slot, the death handler pays the killer's side.
        self._death_reward(unit)
        # A parent that leaves lets its riders go: each runs its death slot where
        # it rode (crforge CharacterEntity.parentRemoved, EntityDeaths.parentLeft).
        if getattr(unit, "riders", None):
            riders.release_riders(self, unit)

    def _collect_elixir(self, unit, entity):
        """One visit of a collector's elixir block (see the call site)."""
        if unit.dead or unit.side not in (0, 1):
            return
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        amount = data.get("mana_collect_amount", 0) or 0
        if amount <= 0:
            return
        if entity.state == S.DEPLOYING and unit.deploy_countdown > TICK_MS:
            return
        period = data.get("mana_generate_time_ms", 0) or 0
        timer = getattr(unit, "collector_timer_ms", 0)
        if unit.stun_until_ms <= self.time_ms:
            timer += unit.spawn_rate_percent() // 2
        if timer < period:
            unit.collector_timer_ms = timer
            return
        side = self.sides[unit.side]
        if amount + side.whole_elixir() > MAX_MANA:
            unit.collector_timer_ms = min(timer, period)
            return
        unit.collector_timer_ms = timer - period
        side.gain(amount * SCALE, MAX_MANA)

    def _death_mana(self, unit):
        """The death slot's ManaOnDeath payout to the dying object's own side.

        Ported from crforge EntityDeaths.deathMana (EntityDeaths.java:406-422
        @ 1f4243c4): the row's ManaOnDeath in whole elixir, whatever killed it,
        up to the cap with the excess wasted. The Elixir Collector's row pays 1.
        """
        if unit.side not in (0, 1):
            return
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        amount = data.get("mana_on_death", 0) or 0
        if amount >= 1:
            self.sides[unit.side].gain(amount * SCALE, MAX_MANA)

    def _death_reward(self, unit):
        """The death handler's reward to the side that killed the unit.

        Ported from crforge EntityDeaths.deathReward (EntityDeaths.java:182-194
        @ 1f4243c4): the row's ManaOnDeathForOpponent is in thousandths of an
        elixir and is paid, ten times over in ten-thousandths, to the killing
        side, after the death slot. Real game: the Elixir Golem gives its
        opponent 1 elixir, each Elixir Golemite 0.5 and each Elixir Blob 0.5
        (4 in all). Only a kill pays: a body whose hit points are spent, killed
        by the other side (no 1v1 card damages its own side's golems).
        """
        if unit.side not in (0, 1) or unit.hp is None or unit.hp.hit_points > 0:
            return
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        amount = (data.get("mana_on_death_for_opponent", 0) or 0) * 10
        if amount >= 1:
            self.sides[1 - unit.side].gain(amount, MAX_MANA)

    def _death_area_effect(self, unit):
        """The death slot's area effect (EntityDeaths.deathSlot, 377-393 @ 1f4243c4).

        Only the rows in DEATH_SPAWN_ACTIONS / DEATH_AREA_EFFECTS: a spawning
        area effect is reduced to its spawned character, made on the dying
        object with its own deploy; a buff area effect becomes a Zone named
        after the buff it carries (BarbarianRage -> "Rage").
        """
        row = unit.row if unit.row in DEATH_SPAWN_ACTIONS or unit.row in DEATH_AREA_EFFECTS \
            else unit.card
        child = DEATH_SPAWN_ACTIONS.get(row)
        if child:
            deploy = (ALL_CARDS.get(child) or {}).get("deploy_time", 0) or 0
            self._queue_children(unit, child, 1, 0, deploy)
        effect = DEATH_AREA_EFFECTS.get(row)
        if effect:
            spell = ALL_SPELLS.get(effect)
            if spell:
                zone = Zone(unit.side, spell.get("buff") or effect, unit.entity.x,
                            unit.entity.y, spell, unit.level, _rarity(effect), unit,
                            self.time_ms)
                zone.row = effect
                self.zones.append(zone)
                self._area_object_damage(unit, unit.entity.x, unit.entity.y, spell,
                                         unit.level, _rarity(unit.row))

    def _death_location_spawns(self, unit):
        """The Suspicious Bush's dummy death area effect and its spawn group.

        Ported from crforge Group (each part scheduled at the group's delay plus
        its own SubActionsDelay entry) and SpawnPerform.locationX/locationY
        (RelativeX * 500, mirrored for side 0) @ 1f4243c4. The area effect is
        made where the bush dies; its OnStartingAction runs on the next tick, and
        each BushGoblin then comes at its part's delay, deploying for its row's
        DeployTime (UseDeploy). Real game: when the Suspicious Bush breaks, two
        Bush Goblins pop out beside it.
        """
        parts = DEATH_LOCATION_SPAWNS.get(unit.row) or DEATH_LOCATION_SPAWNS.get(unit.card)
        if not parts or unit.side not in (0, 1):
            return
        step = CELL_UNITS if unit.side != 0 else -CELL_UNITS
        for child, relative_x, relative_y, delay in parts:
            x = unit.entity.x + relative_x * step
            y = unit.entity.y - relative_y * step
            x = max(250, min(WIDTH * CELL_UNITS - 250, x))
            y = max(250, min(HEIGHT * CELL_UNITS - 250, y))
            deploy = (ALL_CARDS.get(child) or {}).get("deploy_time", 0) or 0
            self.pending_spawns.append((self.time_ms + TICK_MS + delay, unit.side, child,
                                        x, y, unit.level, 0, deploy, None, False,
                                        unit.is_clone))

    def _area_object_damage(self, attacker, x, y, spell, level, rarity):
        """The one-tick damage area effect a buff area effect spawns.

        A row's SpawnAreaEffectObject naming a damage-only area effect of one
        millisecond (Rage -> RageDamage, BarbarianRage -> BarbarianRageDamage;
        both OnlyEnemies, AffectsHidden) lands its damage once where the parent
        is made, at the parent's level, with its own crown-tower share. Real
        game: Rage deals damage on cast (Supercell June 2026 notes: crown tower
        54 -> 45). Other spawned objects (buffs, morphs) are not modelled here.
        """
        name = spell.get("spawn_area_effect_object")
        child = ALL_SPELLS.get(name) if name else None
        if not child or attacker is None or child.get("buff"):
            return
        base = child.get("damage", 0) or 0
        if base <= 0 or (child.get("life_duration", 0) or 0) > TICK_MS:
            return
        damage = _stat(base, level, rarity, 1)
        tower_damage = crown_tower_damage(child.get("crown_tower_damage_percent", 0) or 0,
                                          damage)
        self.deal_area_damage(attacker, x, y, child.get("radius", 0) or 0, damage,
                              tower_damage, self._new_id(),
                              child.get("hits_air", True), child.get("hits_ground", True))

    def _spawn_area_object(self, unit, data):
        """A troop's SpawnAreaObject: the one-tick area effect it makes as it is placed.

        ElectroWizardZap (159 base, radius 2500 -> the wiki's 3 tiles reach a
        body's edge, ZapFreeze 500 ms) and IceWizardCold (69 base, radius 3000,
        a -35% slow for 1000 ms), each OnlyEnemies, -100 to crown towers. The
        effect is levelled SpawnAreaObjectLevelIndex (8) below its body: the
        base is the TOML's first level and the card was a Legendary, whose
        first level is 9. Real game (CR wiki, level 11): the Electro Wizard's
        spawn zap deals 192 and stuns; the Ice Wizard's spawn deals 84 and
        slows (this engine's level-3 Common scaling gives 83: a 1-point data
        delta for the data owner). The row was never read, so neither card
        did anything on deploy.
        """
        name = data["spawn_area_object"]
        spell = ALL_SPELLS.get(name)
        if not spell or unit.dead:
            return
        # The level index re-bases a legacy row's base (the card rarity's first
        # level). A row read from the shipped AEO table (it carries the table's
        # Rarity, data-shipped 2026-12) is already Common-rebased, so it plays at
        # the body's level: ElectroWizardZap 75 -> 192 and IceWizardCold 33 -> 84
        # at level 11, the real game's numbers (CR wiki); the index gave 90 / 39.
        if spell.get("rarity"):
            level = unit.level
        else:
            level = max(1, unit.level - (data.get("spawn_area_object_level_index") or 0))
        damage = _stat(spell.get("damage", 0) or 0, level, _rarity(unit.card), 1)
        tower_damage = crown_tower_damage(spell.get("crown_tower_damage_percent", 0) or 0,
                                          damage)
        outcome = self.deal_area_damage(unit, unit.entity.x, unit.entity.y,
                                        spell.get("radius", 0) or 0, damage, tower_damage,
                                        self._new_id(), spell.get("hits_air", True),
                                        spell.get("hits_ground", True))
        buff = spell.get("buff")
        time_ms = spell.get("buff_time", 0) or 0
        if buff and time_ms and outcome is not None:
            for victim in outcome.victims:
                target = self.view_unit(victim)
                if target is not None and not target.dead:
                    apply_buff(target, buff, time_ms, unit)

    def _is_dead_token(self, unit):
        """A row with no hitpoints that carries a death payload dies on arrival.

        The bomb rows and the Skeleton Barrel's container publish no hitpoints
        column, so nothing could ever damage them; crforge treats them as bodies
        that expire at once and run their death columns.
        """
        if unit.hp is not None:
            return unit.hp.hit_points <= 0
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        return bool(data.get("death_damage") or data.get("death_spawn_character")
                    or data.get("death_spawn_count")
                    or unit.row in DEATH_AREA_EFFECTS or unit.card in DEATH_AREA_EFFECTS)

    def _queue_children(self, unit, child, count, radius, deploy, push_back=False,
                        spawn_children=False, immune=False, in_front=False, turn=None):
        """Queues spawned units on the ring a death spawn or a spawner uses.

        Ported from crforge SpawnPlacement.ring and CharacterSpawns.deathSpawnRow
        @ 1f4243c4aec474199ba83edc329b651686c350c6. Every child is created on the
        death tick: ``deploy`` is a DEPLOYING countdown, not a delay before the
        body exists, and a zero deploy with hit points means the child starts
        walking at once. With ``push_back`` the child is made on the dying object
        and flies 250 units a tick to its ring point. ``immune`` marks the child a
        death spawn, which BattleWorld.DEATH_SPAWN_IMMUNE_FIRST_TICK protects for
        its first tick in play (CharacterSpawns.java:805-807).

        ``in_front`` (a spawner's firing with no ring, CharacterSpawns.liveSpawn)
        stands each child the spawner's collision radius plus its own toward
        the enemy, at the first quarter turn SpawnPassable accepts
        (SpawnPlacement.position); ``turn`` overrides the ring's turn.
        """
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
        child_row = CARDS.get(child) or ALL_CARDS.get(resolve_card_row(child)) or {}
        child_hp = child_row.get("hitpoints", 0) or 0
        if turn is None:
            turn = data.get("spawn_angle_shift", 0) or 0

        def toward_zero(value):
            return (value + 1023) >> 10 if value < 0 else value >> 10

        for index in range(count):
            if radius:
                angle = (count - 1 - index) * 360 // count + turn
                x = unit.entity.x + toward_zero(sine1024(angle + 90) * radius)
                y = unit.entity.y + toward_zero(sine1024(angle) * radius)
            elif in_front:
                child_radius = child_row.get("collision_radius", 0) or 0
                x, y = self._in_front(
                    unit.entity.x, unit.entity.y,
                    (unit.entity.collision_radius or 0) + child_radius,
                    unit.side & 1, child_radius)
            else:
                x = unit.entity.x
                y = unit.entity.y
            x = max(250, min(WIDTH * CELL_UNITS - 250, x))
            y = max(250, min(HEIGHT * CELL_UNITS - 250, y))
            # A child without hit points and with a deploy time deploys for its
            # own row; an explicit death deploy time wins; anything else walks now.
            deploy_ms = 0
            if child_hp <= 0 and (child_row.get("deploy_time", 0) or 0) >= 1:
                deploy_ms = child_row["deploy_time"]
            if deploy > 0:
                deploy_ms = deploy
            if spawn_children:
                deploy_ms = 0
            fly_from = (unit.entity.x, unit.entity.y) if radius and push_back else None
            # A clone's child is a clone: CharacterSpawns.cloneSpawn
            # (core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java:
            # 1738-1748 @ 1f4243c4aec474199ba83edc329b651686c350c6) marks the
            # spawner's source and sets the child to 1 hit point. The flag rides
            # on the queue entry so both the spawner and the death-spawn paths
            # reach it.
            self.pending_spawns.append((self.time_ms, unit.side, child, x, y,
                                        unit.level, 0, deploy_ms, fly_from, immune,
                                        unit.is_clone))

    def _in_front(self, x, y, reach, team, child_radius):
        """SpawnPlacement.position with no ring (SpawnPlacement.java @ 1f4243c4):
        ``reach`` toward the enemy (negated for team 1), mirrored along the
        width right of the arena's middle, at the first quarter turn the
        SpawnPassable test accepts (the unit square below-left of the point,
        inside the arena and off the water); else one unit right of the
        source. special_attacks.in_front is the same rule for its own rows;
        this copy keeps the spawner path out of that module (zero-cost hooks).
        """
        half = (WIDTH * CELL_UNITS) >> 1
        r = child_radius if child_radius < 1 else 1
        for degrees in (0, 90, 180, 270):
            offset = [0, reach]
            rotate1024(offset, degrees)
            if x > half:
                offset[0] = -offset[0]
            if team == 1:
                offset[1] = -offset[1]
            px, py = offset[0] + x, offset[1] + y
            low_x, low_y, high_x, high_y = px - r, py - r, px + r, py + r
            if (low_x < 0 or low_y < 0 or high_x >= WIDTH * CELL_UNITS
                    or high_y >= HEIGHT * CELL_UNITS):
                continue
            if any(column >= WIDTH or row_ >= HEIGHT or self.grid.water(column, row_)
                   for column in range(low_x // CELL_UNITS, (high_x - 1) // CELL_UNITS + 1)
                   for row_ in range(low_y // CELL_UNITS, (high_y - 1) // CELL_UNITS + 1)):
                continue
            return px, py
        return x + 1, y

    def _queue_impact_children(self, projectile, x, y):
        """Queues the characters a spell projectile's impact spawns.

        Ported from crforge CharacterSpawns.impactSpawn and
        ProjectileFlight.impact @ 1f4243c4aec474199ba83edc329b651686c350c6.
        The projectile row's SpawnCharacter/SpawnCharacterCount/
        SpawnCharacterDeployTime are read at the impact point: a single child
        stands on it, several take the card formation widened to their own
        collision radius, each is held 250 units inside the arena, and the
        impact's deploy time is the child's DEPLOYING countdown. The child joins
        the live list at the tick's closing cleanup, so it is first visited on the
        next tick (CharacterSpawns.java:454-525). A row whose named child has no
        body row is not expressible here and makes nothing.
        """
        data = PROJECTILES.get(projectile.name) or ALL_PROJECTILES.get(projectile.name, {})
        name = data.get("spawn_character")
        if not name:
            return
        # An EXT row names a Base instead of repeating its columns:
        # data/tables/csv_logic__characters__goblinbarrelspell.toml has
        # [EXT.BarrelGoblin] Base = "CHARACTER.Goblin". crforge derives the
        # tables, so its CharacterData already carries what the row inherits
        # (UnitRecords.java:248-249 @ 1f4243c4aec474199ba83edc329b651686c350c6);
        # this generated table keeps only the Base row, so follow the one EXT
        # link by hand. It is the only SpawnCharacter of any shipped projectile
        # that has no row of its own.
        ext_base = {"BarrelGoblin": "Goblin"}
        # One impact makes its children once. A projectile can only land once,
        # but an explicit re-entry (a second _impact on the same body) must not
        # double the published count.
        if getattr(projectile, "impact_spawn_done", False):
            return
        projectile.impact_spawn_done = True
        child = CARDS.get(name) or ALL_CARDS.get(resolve_card_row(name)) or {}
        if not child:
            name = ext_base.get(name, name)
            child = CARDS.get(name) or ALL_CARDS.get(resolve_card_row(name)) or {}
        # crforge ProjectileRecords.java:135 turns a named character into at
        # least one even when SpawnCharacterCount is absent or zero.
        count = data.get("spawn_character_count", 0) or 1
        if not child or (child.get("hitpoints", 0) or 0) <= 0:
            # impactSpawn refuses such a row (CharacterSpawns.java:446-453); a
            # missing row is the same absence here, so no body is made.
            return
        deploy = data.get("spawn_character_deploy_time", 0) or 0
        side = projectile.side
        level = projectile.spell_level
        lane = assign_lane(self.tile_map, x, y, -1, 0)
        for index in range(count):
            dx = dy = 0
            if count > 1:
                # Formation.offset with one group: the ring widened by
                # 577 / (sine1024(90/count) * 1000 / 1024), turned by the
                # child's spawn angle shift and the count-specific turn, then
                # mirrored on the reflected lane (Formation.java:79-98,152-157).
                radius = child.get("collision_radius", 0) or 0
                slots = count
                shift = child.get("spawn_angle_shift", 0) or 0
                reflect = lane == (1 if slots in (2, 3) else 2)
                shift += {2: 90, 3: 180, 4: 45, 5: 180}.get(slots, 0)
                if slots >= 3:
                    sine = div_or_zero(90, count)
                    denominator = div_or_zero(sine1024(sine) * 1000, 1024)
                    radius = div_or_zero(radius * 577, denominator)
                angle = div_or_zero(360 * index, slots) + shift
                dx = div_or_zero(sine1024(angle + 180) * radius, 1024)
                dy = div_or_zero(sine1024(angle + 90) * radius, 1024)
                if side == 0:
                    dy = -dy
                if reflect:
                    dx = -dx
            px = max(250, min(WIDTH * CELL_UNITS - 250, x + dx))
            py = max(250, min(HEIGHT * CELL_UNITS - 250, y + dy))
            if not child.get("flying_height"):
                # CharacterSpawns.impactSpawn (CharacterSpawns.java:505-522 @
                # 1f4243c4aec474199ba83edc329b651686c350c6) moves a child on the
                # ground off the water with Relocation.relocate, any row. Real game:
                # a Goblin Barrel or Royal Delivery aimed at the river lands its
                # goblins or recruit on the bank, never in the water
                # (docs/FUZZ.md F5).
                packed = relocate_position(WIDTH, HEIGHT, px, py, -1, self.grid.water)
                px, py = packed & 0xFFFF, packed >> 16
            self.pending_spawns.append((self.time_ms, side, name, px, py, level, 0,
                                        deploy))

    def _hero_key(self, card, side):
        """The HERO_CARDS key of `card` when `heroes` declares it for `side`.

        `heroes` may hold any spelling of the card (``Goblins``, ``goblins``,
        ``Barbarian Barrel``, an id), declared for both sides, or a ``(side,
        card)`` pair declared for that side only (the fold's per-team ability
        lines). A body row (``Goblin``) is never a hero card, so Goblin Gang's
        and the Goblin Barrel's goblins stay plain when hero Goblins are
        declared. Callers guard with ``if self.heroes`` so a battle without
        heroes pays nothing. None when the card is not a declared hero.
        """
        key = hero_card(card)
        if key is None:
            return None
        for name in self.heroes:
            if isinstance(name, tuple):
                if name[0] != side:
                    continue
                name = name[1]
            if name == key or hero_card(name) == key:
                return key
        return None

    def activate_ability(self, unit_id):
        """Starts a hero's ability from its shipped [ABILITY.*] row.

        Per row in src/crsim/data/hero_forms/csv_logic__characters__hero_form__*.toml:
        CastTime is the casting duration, TriggerDelay the delay before the
        OnActivationAction fires, Cooldown the cooldown a use starts (absent is
        0) and MaxCharges the charges (1 on every shipped hero row). The old code
        used a flat 400 ms cast, 300 ms window and 1000 ms cooldown for all.

        The rows carry no AbilityStateDuration (absent, so 0). This engine uses
        ability_until_ms as the 1200 speed-budget window; it is pinned to the
        cast window here instead of the old flat 300 ms, because the flat value
        had no column behind it.

        The first hit of IceGolemiteHero's damage and slow area effects is
        expressible with the existing deal_area_damage/apply_status helpers and
        fires here (its ability row has CastTime=0, TriggerDelay=0). The other
        rows' effects need an action/spawn/buff system this method does not own.
        """
        # A champion, or a hero whose effect is registered, runs through the
        # shared ability system (abilities.py); None leaves the legacy path.
        # The Golden Knight's old path (a 13 s cooldown, no cast) is gone: its
        # ability is single-use since Supercell's 2026-08-04 notes, and the
        # system reads CastTime from [ABILITY.GoldenKnightChain] (0 in the
        # shipped 16.635.8 row).
        if self.heroes:
            # A command naming the hero Tombstone or a hero goblin goes to the
            # body that owns the ability: the passive monster / the banner.
            from . import hero_abilities_more
            unit_id = hero_abilities_more.ability_body_id(self, unit_id)
        handled = self.abilities.activate(unit_id)
        if handled is not None:
            return handled
        from .card_data_all import HERO_FORMS
        # (CastTime, TriggerDelay, Cooldown, MaxCharges), in ms / charges.
        rows = {
            "BalloonHero": (0, 0, 0, 1),
            "BarbLogBarbarianHero": (950, 50, 0, 1),
            "BerserkerHero": (1450, 100, 0, 1),
            "BowlerHero": (2500, 200, 0, 1),
            "DarkPrinceHero": (2000, 50, 0, 1),
            "ElectroWizardHero": (450, 250, 0, 1),
            "EliteArcherHero": (950, 250, 0, 1),
            "GiantHero": (0, 0, 0, 1),
            "GoblinHero": (500, 500, 0, 1),
            "IceGolemiteHero": (0, 0, 0, 1),
            "IceWizardHero": (0, 0, 0, 1),
            "KnightHero": (1200, 150, 0, 1),
            "MegaMinionHero": (250, 200, 1000, 1),
            "MiniPekkaHero": (950, 200, 0, 1),
            "MusketeerHero": (950, 200, 0, 1),
            "TombstoneHero": (0, 0, 0, 1),
            "ValkyrieHero": (0, 0, 0, 1),
            "WizardHero": (950, 200, 0, 1),
        }
        for unit in self.units:
            if unit.id != unit_id or not unit.hero_form or unit.dead:
                continue
            # A split hero's secondary forms (BerserkerHero_BearForm,
            # WizardHero_air, BarbLogBarbarianHeroNaked, ...) inherit the base
            # hero row's ability through HERO_FORMS.
            row = unit.row
            seen = set()
            while row not in rows and row not in seen:
                seen.add(row)
                row = HERO_FORMS.get(row)
                if row is None:
                    break
            ability = rows.get(row)
            if ability is None:
                return False
            cast_ms, trigger_ms, cooldown_ms, max_charges = ability
            if (unit.ability_charges < 1
                    or self.time_ms < unit.ability_cooldown_until_ms):
                return False
            unit.ability_charges = min(unit.ability_charges, max_charges) - 1
            unit.ability_cooldown_until_ms = self.time_ms + cooldown_ms
            unit.entity.state = S.CASTING
            unit.cast_until_ms = self.time_ms + cast_ms
            unit.ability_until_ms = self.time_ms + cast_ms
            unit.ability_trigger_until_ms = self.time_ms + trigger_ms
            # IceGolemiteHero: AEO.IceGolemiteHero_Damage_AEO (BaseDamage 27,
            # TowerDamage 2, Radius 4000, HitSpeed 1500 over LifeDuration 3000)
            # and AEO.IceGolemiteHero_Slow_AEO (SpeedMultiplier -30,
            # HitSpeedMultiplier -30, buff SpawnTime 2000). Only the first hit is
            # applied; the repeat at 1500 ms needs a scheduled area effect.
            if row == "IceGolemiteHero":
                rarity = _rarity(unit.row)
                damage = _stat(27, unit.level, rarity, 1)
                tower_damage = _stat(2, unit.level, rarity, 1)
                self.deal_area_damage(unit, unit.entity.x, unit.entity.y, 4000,
                                      damage, tower_damage, self._new_id(), True, True)
                for other in self.units:
                    if (other.side == unit.side or other.dead or other.removed
                            or other.hp is None):
                        continue
                    if within_circle_shape(other.entity, unit.entity.x,
                                           unit.entity.y, 4000):
                        other.apply_status("IceGolemiteHero_Slow",
                                           self.time_ms + 2000, 0.7, 0.7)
            return True
        return False

    def find_king(self, side):
        for unit in self.units:
            if unit.kind == "king" and unit.side == side and not unit.removed:
                return unit
        return None

    def _push_unit(self, unit, from_x, from_y, distance, lift_gates=False, heading=None,
                   along=False):
        """Pushes a unit away from a point by the row's distance, as the grid allows.

        crforge moves a travelling hit's victim the row's Pushback, capped only by
        PushbackRequest.MAX_PUSHBACK_LENGTH (40000); the mass is not read
        (crforge's docs/battle-core-assumptions.md:809). The port divided by mass, so a
        Giant or Golem was under-pushed. The request's gates are Ported from
        crforge core/src/main/java/org/crforge/core/pathfinding/move/
        PushbackRequest.java:82-101 @ 1f4243c4aec474199ba83edc329b651686c350c6:
        the row's IgnorePushback (UnitRecords.java:546), a buff's
        IgnorePushBack (CharacterEntity.java:376-378), and the NO_PUSHBACK
        tag, unless the caller lifts them for a PushbackAll hit.
        """
        # Real game: buildings and crown towers never move, not even for a
        # PushbackAll hit (The Log) - a Fireball or Log leaves a Cannon in place
        # (test_real_engagements_2.KnockbackTest).
        if unit.dead or unit.entity.building or unit.entity.mass <= 0:
            return
        if not lift_gates:
            data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
            if data.get("ignore_pushback"):
                return
            if unit.entity.flags & unit.entity.flag_bits.no_pushback != 0:
                return
            now = self.time_ms
            for key, entry in unit.status_buffs.items():
                # A stacking buff is keyed (name, source); the name is first.
                name = key[0] if isinstance(key, tuple) else key
                if entry[0] > now and "pushback" in str(name).lower().replace("_", ""):
                    return
        dx = unit.entity.x - from_x
        dy = unit.entity.y - from_y
        length = isqrt(guarded_sum_of_squares(dx, dy))
        if heading is not None and (along or length == 0):
            # A line projectile (Bowler boulder) pushes every victim along its
            # travel direction, and a hit centred on its victim pushes it along
            # the shot's heading. Real game: the boulder knocks troops away from
            # the Bowler; the radial push left a centred target in place and
            # pulled one past the impact point back toward the Bowler.
            dx, dy = heading
            length = isqrt(guarded_sum_of_squares(dx, dy))
        if length == 0:
            return
        move = max(0, min(distance, 40000))
        nx, ny = self._inside_arena(unit.entity.x + div_or_zero(dx * move, length),
                                    unit.entity.y + div_or_zero(dy * move, length))
        if not self.grid.water(nx // CELL_UNITS, ny // CELL_UNITS):
            unit.entity.x = nx
            unit.entity.y = ny

    @staticmethod
    def _inside_arena(x, y):
        """A displaced point held on the arena, each axis on its own.

        The direct displacements (_push_unit, _zone_pull_tick) used to test the
        target's cell with div_or_zero, which truncates toward zero, so any point in
        (-500, 0) read as cell 0 and was accepted: a Fireball left a Golden Knight at
        x = -389 (docs/FUZZ.md F8). crforge's flight goes through GridMove, which
        stops each axis at the arena's edge cell instead; the real game keeps every
        unit on the arena. So the point is clamped per axis, as GridMove's edge snap
        is, and the step along the edge is kept.
        """
        return (min(max(x, 0), WIDTH * CELL_UNITS - 1),
                min(max(y, 0), HEIGHT * CELL_UNITS - 1))

    def _travel_candidate(self, projectile, unit):
        """Whether a travelling body may hit the unit now (crforge HitQueue.travellingHit gates)."""
        if unit.dead or unit.hp is None:
            return False
        if unit.side == (projectile.owner.side if projectile.owner else -1):
            return False
        if unit.entity.air and not projectile.hits_air:
            return False
        if not unit.entity.air and not projectile.hits_ground:
            return False
        if unit.id in projectile.hit_ids:
            return False
        # A travelling hit spares what crforge's untouchable and hidden tests
        # refuse: an entity carrying UNTARGETABLE (tunnelling, or shielded by a
        # dash immunity) and one carrying HIDDEN. crforge lists both as hit and
        # lets the damage drain refuse them (HitQueue.java:1270-1275,
        # WorldEntity.java:1259-1271 @ 1f4243c4aec474199ba83edc329b651686c350c6),
        # so The Log neither damages nor pushes them. A tunnelling Miner is in
        # this group: its queued hit is refused at the drain as well.
        # The dash immunity is entity.untouchable (CharacterEntity.java:
        # 3228-3234), not the UNTARGETABLE tag, which only the tombstone
        # hero's scenery rows carry (kept: they are NO_DAMAGE too).
        if (untouchable(unit.entity, True) or has_flag(unit.entity, "UNTARGETABLE")
                or has_flag(unit.entity, "HIDDEN")):
            projectile.hit_ids.add(unit.id)
            return False
        # A ground body does not reach a jumping unit until it lands
        # (HitQueue.java:1282-1284); it is spared without being listed.
        if not projectile.hits_air and unit.entity.state == S.JUMPING:
            return False
        # Nor a dasher whose row has a jump height: it is off the ground
        # while it dashes, as the Mega Knight in its jump
        # (HitQueue.java:1285-1291 @ 1f4243c4). Real game: a jumping Mega
        # Knight is airborne and the Log rolls under him.
        if (not projectile.hits_air and unit.entity.state == S.DASHING
                and getattr(unit, "row_jump_height", 0) >= 1):
            return False
        return True

    def _travel_hit(self, projectile, unit):
        """Lands a travelling body's hit on one unit: damage once, then the push."""
        projectile.hit_ids.add(unit.id)
        # Only a crown tower takes the row's crown-tower share; a troop or
        # a building takes the plain damage. The share used to be applied
        # to every victim, so The Log dealt 123 instead of 614 to a troop.
        if unit.kind in ("king", "princess"):
            damage = projectile.tower_share(projectile.damage)
        else:
            damage = projectile.damage
        queries = UnitDamageQueries(unit, projectile.owner, projectile.id,
                                    reflectable=not projectile.cast)
        result = DamageApplication.damage(unit.hp, damage, 0, 0, 0, queries)
        if result.died:
            self.on_death(unit)
        # The rolling Log's row is PushbackAll, which lifts every gate
        # (crforge HitQueue.java:1320-1322,
        # PushbackRequest.java:85-91 @
        # 1f4243c4aec474199ba83edc329b651686c350c6): a Giant's
        # IgnorePushback still recoils from it.
        if projectile.pierce:
            # The boulder pushes along its roll, away from the Bowler (see
            # _push_unit); the Log's PushbackAll push is radial from its body.
            self._push_unit(unit, projectile.x, projectile.y, projectile.pushback,
                            heading=(projectile.target_x - projectile.origin_x,
                                     projectile.target_y - projectile.origin_y),
                            along=True)
        else:
            self._push_unit(unit, projectile.x, projectile.y,
                            projectile.pushback, lift_gates=projectile.rolling)

    def _tick_rolling(self, projectile):
        """One step of The Log's rolling ground band."""
        dx = projectile.target_x - projectile.x
        dy = projectile.target_y - projectile.y
        length = isqrt(guarded_sum_of_squares(dx, dy))
        if length == 0:
            projectile.dead = True
            return
        step = min(projectile.speed, length)
        projectile.x += div_or_zero(dx * step, length)
        projectile.y += div_or_zero(dy * step, length)
        projectile.travelled += step
        vertical = abs(dy) >= abs(dx)
        # crforge's body box: Radius is the half-width ACROSS the arena and
        # RadiusY the half-height ALONG it (BattleWorld.cellPass,
        # ProjectileFlight.java:558-565). The port had them swapped, so the
        # corridor was 1200 wide across the lane and 3900 thick along it.
        across = projectile.radius or projectile.radius_y
        along = projectile.radius_y or projectile.radius
        width, height = (across, along) if vertical else (along, across)
        for unit in list(self.units):
            if not self._travel_candidate(projectile, unit):
                continue
            # crforge's boxOverlap adds the victim's collision radius on both
            # axes (ShapeTests.java:117-135) and is asymmetric at the edges: the
            # near sides are inclusive, the far sides strict. The box test used
            # to apply |delta| <= half + reach on both far edges, so a Knight at
            # +2450 across, a Princess at +2950 across and a Knight 1100 past
            # the endpoint took a hit the reference refuses.
            if box_overlap(unit.entity, projectile.x, projectile.y, width, height):
                self._travel_hit(projectile, unit)
        if projectile.travelled >= projectile.range or length <= projectile.speed:
            projectile.dead = True
            # The roll's end is its impact: the row's SpawnCharacter stands
            # where it stopped (crforge ProjectileFlight.impact ->
            # CharacterSpawns.impactSpawn). BarbLogProjectileRolling names a
            # Barbarian with SpawnCharacterDeployTime 1000; The Log names none.
            # Real game: the Barbarian Barrel releases a Barbarian at the end
            # of its roll.
            if getattr(projectile, "spell_card", None):
                self._queue_impact_children(projectile, projectile.x, projectile.y)

    def _spawn_impact_projectiles(self, parent, row):
        """The projectiles an impact launches beyond its aim, fanned about the line it came.

        Ported from crforge BattleWorld.impactProjectile (BattleWorld.java:2172-2196 @
        1f4243c4): max(SpawnCount, 1) children, each aimed along the parent's
        start-to-aim line turned by SpawnRadius * step / count degrees (steps
        from -count/2), stretched to the child's ProjectileRange from the
        parent's aim (ProjectileEntity.aim), at the parent's level. A child
        that flies to a point (a ProjectileRadius and a range, not homing:
        ProjectileData.homingLike) is a flying body that hits what it passes;
        its first pass runs at once, its body widened by the row's
        ProjectileStartExtraRadius. Only such children are modelled (the Log's
        rolling child is cast directly; FireWall and the evolved Bomber's
        bounce are not fired by any card). Real game: the Firecracker's shot
        bursts into 5 sparks of 64 damage (level 11) flying on behind its
        target; a target at the burst takes every spark (CR wiki Firecracker).
        """
        name = row["spawn_projectile"]
        child = ALL_PROJECTILES.get(name) or {}
        reach = child.get("projectile_range", 0) or 0
        body = child.get("projectile_radius", 0) or 0
        if reach < 1 or body < 1 or child.get("homing"):
            return
        owner = parent.owner
        level = owner.level if owner is not None else 11
        fan = max(child.get("spawn_count", 0) or 0, 1)
        spread = child.get("spawn_radius", 0) or 0
        step = -(fan >> 1)
        extra = child.get("projectile_start_extra_radius", 0) or 0
        for _ in range(fan):
            vec = [parent.x - parent.start_x, parent.y - parent.start_y]
            if vec[0] == 0 and vec[1] == 0:
                vec = [0, 1 if (owner is None or owner.side == 0) else -1]
            rotate1024(vec, int(spread * step / fan))
            normalize(vec, reach)
            spark = Projectile(self._new_id(), owner, name, parent.x, parent.y,
                               parent.x + vec[0], parent.y + vec[1], level=level)
            spark.piercing = True
            spark.body = body
            spark.side = owner.side if owner is not None else getattr(parent, "side", 0)
            self._piercing_pass(spark, body + extra)
            self.projectiles.append(spark)
            step += 1

    def _chain_hop(self, projectile, row):
        """A hopping projectile under its count hops on to the nearest enemy it has not hit.

        Ported from crforge ProjectileFlight.impact / BattleWorld.chainTarget /
        ProjectileEntity.hop (ProjectileFlight.java:550-555, BattleWorld.java:
        3573-3596, ProjectileEntity.java:847-870 @ 1f4243c4): the launch and
        each hop count one hit, ChainedHitCount in all; the next target is the
        nearest of this tick's characters, in the order they joined, strictly
        inside ChainedHitRadius of where it landed - the first of equals - of
        the other side, not untargetable or hidden, with hit points, and not
        hit by this chain before. The hop is relaunched from where it stands
        at the same level and damage, registers its damage on the next target
        and waits HOP_DELAY_MS (150) before it flies on. A launcher that has
        left (the Electro Spirit dies at its launch) still owns it. Real game:
        Electro Dragon's bolt chains to 3 targets, the Electro Spirit's zap
        jumps on to nearby enemies (CR wiki).
        """
        hits = getattr(projectile, "chained_hits", 1)
        if hits >= (row.get("chained_hit_count") or 0):
            return
        ids = getattr(projectile, "chain_ids", None)
        if ids is None:
            first = self.view_unit(projectile.target) if projectile.target is not None else None
            ids = {first.id} if first is not None else set()
        owner = projectile.owner
        side = owner.side if owner is not None else getattr(projectile, "side", 0)
        radius = row["chained_hit_radius"]
        best = None
        best_d = radius
        x = projectile.x
        y = projectile.y
        for unit in self.units:
            if (unit.side == side or unit.hp is None or unit.dead or unit.removed
                    or unit.id in ids):
                continue
            entity = unit.entity
            if has_flag(entity, "UNTARGETABLE") or has_flag(entity, "HIDDEN"):
                continue
            d = isqrt(guarded_sum_of_squares(x - entity.x, y - entity.y))
            if d < best_d:
                best_d = d
                best = unit
        if best is None:
            return
        view = best.view
        hop = Projectile(self._new_id(), owner, projectile.name, x, y,
                         view.x(), view.y(), target=view)
        hop.damage = projectile.damage
        hop.delay_ms = HOP_DELAY_MS
        hop.chained_hits = hits + 1
        hop.chain_ids = ids | {best.id}
        flight_ms = div_or_zero(best_d * TICK_MS, hop.speed)
        entity = best.entity
        entity.pending_damage_amount += hop.damage
        entity.pending_damage_duration_ms = min(
            max(entity.pending_damage_duration_ms, (flight_ms + HOP_DELAY_MS + 49) // 50 * 50),
            1000)
        self.projectiles.append(hop)

    def _piercing_pass(self, projectile, radius):
        """A flying body's hit on every enemy its circle covers, once each (HitQueue.travellingHit)."""
        side = projectile.side
        x = projectile.x
        y = projectile.y
        hits_air = projectile.hits_air
        hits_ground = projectile.hits_ground
        for unit in list(self.units):
            if unit.dead or unit.hp is None or unit.side == side or unit.removed:
                continue
            if unit.id in projectile.hit_ids:
                continue
            entity = unit.entity
            if (hits_air if entity.air else hits_ground) is False:
                continue
            if not within_circle_shape(entity, x, y, radius):
                continue
            if (untouchable(entity, True) or has_flag(entity, "UNTARGETABLE")
                    or has_flag(entity, "HIDDEN")):
                projectile.hit_ids.add(unit.id)
                continue
            projectile.hit_ids.add(unit.id)
            damage = projectile.damage
            if unit.kind in ("king", "princess"):
                damage = projectile.tower_share(damage)
            queries = UnitDamageQueries(unit, projectile.owner, projectile.id)
            result = DamageApplication.damage(unit.hp, damage, 0, 0, 0, queries)
            if result.died:
                self.on_death(unit)

    def _tick_piercing(self, projectile):
        """One step of a flying body to its point, hitting what its body covers."""
        dx = projectile.target_x - projectile.x
        dy = projectile.target_y - projectile.y
        distance = isqrt(guarded_sum_of_squares(dx, dy))
        if distance <= projectile.speed:
            projectile.x = projectile.target_x
            projectile.y = projectile.target_y
            projectile.dead = True
        else:
            projectile.x += div_or_zero(dx * projectile.speed, distance)
            projectile.y += div_or_zero(dy * projectile.speed, distance)
        self._piercing_pass(projectile, projectile.body)

    def _line_pass(self, projectile, extra=0):
        """The body's hit pass at its position: every unit its ProjectileRadius
        circle (widened by ``extra``) touches (crforge BattleWorld.cellPass, a
        circle query of the ProjectileRadius with no RadiusY) takes the hit once."""
        for unit in list(self.units):
            if not self._travel_candidate(projectile, unit):
                continue
            if within_circle_shape(unit.entity, projectile.x, projectile.y,
                                   projectile.body_radius + extra):
                self._travel_hit(projectile, unit)

    def _tick_line(self, projectile):
        """One step of a rolling line body (Bowler boulder).

        crforge ProjectileFlight: a projectile that flies to a point advances
        its speed toward its aim and runs the hit pass after every step; on
        arrival it stands on the aim and runs the pass once more
        (ProjectileFlight.java:255-268, 531-534 @ 1f4243c4). The impact's
        Radius circle (1800) is not dealt: its areaImpact only reruns the pass.
        """
        dx = projectile.target_x - projectile.x
        dy = projectile.target_y - projectile.y
        remaining = isqrt(guarded_sum_of_squares(dx, dy))
        if remaining <= projectile.speed:
            projectile.x = projectile.target_x
            projectile.y = projectile.target_y
            self._line_pass(projectile)
            projectile.dead = True
            return
        projectile.x += div_or_zero(dx * projectile.speed, remaining)
        projectile.y += div_or_zero(dy * projectile.speed, remaining)
        self._line_pass(projectile)

    def _tick_projectiles(self):
        for projectile in list(self.projectiles):
            if projectile.dead:
                continue
            if projectile.delay_ms:
                projectile.delay_ms -= TICK_MS
                continue
            if projectile.rolling:
                self._tick_rolling(projectile)
                continue
            if projectile.piercing:
                self._tick_piercing(projectile)
                continue
            if projectile.pierce and projectile.target is None:
                self._tick_line(projectile)
                continue
            if projectile.pingpong_ms and hasattr(projectile, "pingpong_time"):
                self._sweep_pingpong(projectile)
                continue
            target = projectile.target
            if projectile.homing and target is not None:
                projectile.target_x = target.x()
                projectile.target_y = target.y()
            dx = projectile.target_x - projectile.x
            dy = projectile.target_y - projectile.y
            distance = isqrt(guarded_sum_of_squares(dx, dy))
            if distance <= projectile.speed:
                projectile.x = projectile.target_x
                projectile.y = projectile.target_y
                self._impact(projectile)
                projectile.dead = True
            else:
                projectile.x += div_or_zero(dx * projectile.speed, distance)
                projectile.y += div_or_zero(dy * projectile.speed, distance)
        self.projectiles = [p for p in self.projectiles if not p.dead]

    def _impact(self, projectile):
        self._land(projectile)
        if self._evo_on:
            # A shot of an evolved body (or an evolved cast) has landed, then the
            # evolutions that watch every impact (Evo Firecracker, Elite Barbarians).
            self.evolution.projectile_impact(projectile)
            self.evolution.any_impact(projectile)

    def _land(self, projectile):
        owner = projectile.owner
        if projectile.radius >= 1:
            tower_damage = projectile.tower_share(projectile.damage)
            # An arrow of a chain lands on its ring point, inside the chain's
            # circle, and hits no victim its wave has hit.
            chain = getattr(projectile, "arrow_chain", None)
            if chain is not None:
                projectile.x, projectile.y = projectile.ring_point
            outcome = self.deal_area_damage(owner, projectile.x, projectile.y, projectile.radius,
                                            projectile.damage, tower_damage, projectile.id,
                                            projectile.hits_air, projectile.hits_ground,
                                            chain=chain, reflectable=not projectile.cast)
            if projectile.pushback:
                for victim in outcome.victims:
                    unit = self.view_unit(victim)
                    if unit is not None:
                        self._push_unit(unit, projectile.x, projectile.y, projectile.pushback,
                                        heading=(projectile.x - projectile.origin_x,
                                                 projectile.y - projectile.origin_y),
                                        along=projectile.line)
            if projectile.stun_ms:
                for victim in outcome.victims:
                    unit = self.view_unit(victim)
                    # The area hit's TargetBuff is a buff too (see the
                    # single-target branch): ice_wizardProjectile is an area
                    # projectile (Radius 1500).
                    if unit is not None:
                        self._projectile_target_buff(unit, projectile, owner)
        else:
            target = projectile.target
            if target is None or owner is None:
                return
            unit = self.view_unit(target)
            if unit is None or unit.dead:
                return
            # A cursing TargetBuff (a buff with a death spawn: Mother Witch's
            # VoodooCurse) goes on before the damage (ApplyBuffBeforeDamage),
            # so her killing shot already turns the victim.
            self._apply_curse(unit, projectile, owner)
            queries = UnitDamageQueries(unit, owner, projectile.id,
                                        reflectable=not projectile.cast)
            damage = projectile.damage
            if unit.kind in ("king", "princess"):
                # A single-target shot's crown-tower share (the area branch
                # above already applies it): LighningSpell's -75 (Lightning's
                # bolts).
                damage = projectile.tower_share(damage)
            result = DamageApplication.damage(unit.hp, damage, 0, 0, 0, queries)
            if owner.evolution is not None:
                # A single-target shot of an evolved body has hit (Evo Dart Goblin).
                self.evolution.projectile_hit(owner, unit, projectile)
            # A projectile row's TargetBuff is a buff, not a stun (crforge
            # ProjectileFlight's hit); only a freeze buff stuns
            # (_projectile_target_buff).
            if projectile.stun_ms:
                self._projectile_target_buff(unit, projectile, owner)
            if result.died:
                self.on_death(unit)
            elif getattr(owner, "target", None) is not None:
                _drop_reference_on_hit(owner)
        if projectile.target is not None:
            entity = projectile.target.entity
            entity.pending_damage_amount = max(0, entity.pending_damage_amount - projectile.damage)
            entity.pending_damage_duration_ms = max(0, entity.pending_damage_duration_ms - TICK_MS)
        row = ALL_PROJECTILES.get(projectile.name)
        if row is not None:
            if row.get("spawn_projectile") and not projectile.rolling:
                self._spawn_impact_projectiles(projectile, row)
            if (row.get("chained_hit_radius") or 0) >= 1:
                self._chain_hop(projectile, row)
        # The impact's character spawn (ProjectileFlight.java:535-538): the
        # projectile row's children are made around the point it landed on.
        if getattr(projectile, "spell_card", None):
            self._queue_impact_children(projectile, projectile.x, projectile.y)
        elif isinstance(owner, Unit) and owner.kind != "king" and owner.kind != "princess":
            # A unit's own shot spawns its row's character too: the Barbarian
            # Launcher's BarbarianLauncherProjectile lands a Barbarian
            # (SpawnCharacterDeployTime 200) for the launcher's side and level.
            row = PROJECTILES.get(projectile.name) or ALL_PROJECTILES.get(projectile.name, {})
            if row.get("spawn_character"):
                projectile.side = owner.side
                projectile.spell_level = owner.level
                self._queue_impact_children(projectile, projectile.x, projectile.y)
        self._impact_area_effect(projectile)

    def _impact_area_effect(self, projectile):
        """The heal area a projectile's impact makes (SpawnAreaEffectObject).

        Ported from crforge ProjectileFlight.java:540-541 and
        BattleWorld.impactAreaEffect @ 1f4243c4: the row's area effect is made
        where the projectile landed, for its side and at its level. Only the heal
        areas are played here: HealSpiritProjectile -> HealSpirit (16.635.8
        csv_logic__characters__healspirit.toml: radius 2500, HitSpeed 0, buff
        HealSpiritBuff 157/s at 250 ms for 1000 ms, friendly troops only). Real
        game: the Heal Spirit's jump heals friendly troops in 2.5 tiles for 400
        at level 11 in 4 pulses over 1 s (CR wiki "Heal Spirit"). The other
        rows' impact areas are not modelled here.
        """
        data = PROJECTILES.get(projectile.name) or ALL_PROJECTILES.get(projectile.name, {})
        name = data.get("spawn_area_effect_object")
        spell = ALL_SPELLS.get(name) if name else None
        if not spell or not (spell.get("buff_data") or {}).get("heal_per_second"):
            return
        owner = projectile.owner
        if owner is None:
            return
        zone = Zone(owner.side, spell.get("buff") or name, projectile.x, projectile.y, spell,
                    owner.level, _rarity(name), owner, self.time_ms)
        zone.row = name
        zone.one_hit = (spell.get("hit_speed", 0) or 0) == 0
        self.zones.append(zone)

    # -- the tick --------------------------------------------------------------

    def step(self, dt=1 / 20, continue_after_end=False):
        # Inline test, no call while this battle is already the active one (zero-cost
        # hooks): another battle's runtime evolution rows are put away.
        if _evolution._active_battle[0] is not self:
            _evolution.activate_rows(self)
        if self.game_over and not continue_after_end:
            return
        # Duchess counters and Chef cooking/pancakes update before the tick's passes: the
        # order measured against crforge (tower_troops.UnitBurstHost, CONTENT_PLAN §3.1.1).
        if self.tower_troop_runs is not None:
            self.tower_troop_runs.update()
        self.timeline.set_crowns_equal(self.crowns_equal())
        self.timeline.advance(self.tick)
        self.time_ms = self.tick * TICK_MS

        evolution = self.evolution if self._evo_on else None
        if evolution is not None:
            evolution.begin_tick()
        self._tick_spawns()
        self._tick_spells()
        self._tick_zones()
        effects = self.card_effects
        if effects.jobs or effects.goblin_curse_zones or effects.curses or effects.grounded:
            # Void / Vines / Goblin Curse / Ronin jobs, after the zones and
            # before the unit passes, so a snare or stun they set is seen by
            # this tick's movement and attack. Idle battles skip the call.
            effects.tick()
        if self._evo_on:
            self.evolution.phase("after_zones")
        self._rebuild_index()
        abilities = self.abilities
        if abilities.slots or abilities._queue or self._ability_wake:
            # AbilitySystem.tick returns at once with no slot, nothing queued
            # and no new champion/hero body: skip the call (zero-cost hook).
            self._ability_wake = False
            abilities.tick()
        if _c_overlay_build is None or not _c_overlay_build(self.grid, self.units):
            footprints = [u.entity for u in self.units
                          if u.entity.occludes_cells() and not u.removed]
            build_overlay(self.grid, footprints)
            # BattleWorld.java:1362-1363 @ 1f4243c4aec474199ba83edc329b651686c350c6
            # publishes this build's per-side flags before the entity passes. Route
            # preparation reads only change_flags, so without the copy a placed
            # building would never invalidate a held route.
            self.grid.change_flags = list(self.grid.changed)

        if evolution is None and self._evo_on:
            # The first evolved body was made by this step's spawns.
            evolution = self.evolution
        snapshot = list(self.units)
        in_c = (_c_units_tick is not None
                and _C_VISITS == (_c_targeting_visit, _c_movement_visit))
        if in_c:
            # The loop below (crsim/_cext).
            _c_units_tick(self, snapshot, G.ADD_CHARACTER_RANGE_TO_RADIUS,
                          G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER,
                          G.EXTRA_SIGHT_RANGE_TO_BUILDING, G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS,
                          evolution)
        for unit in () if in_c else snapshot:
            if unit.removed or unit.dead:
                continue
            if evolution is not None and unit.evolution is not None:
                evolution.before_visit(unit)
                if unit.dead or unit.removed:
                    continue
                made = len(self.units)
                self._tick_unit(unit)
                for child in self.units[made:]:
                    # The unit's own spawner made a child in its visit (Evo Witch).
                    evolution.child_spawned(unit, child)
                evolution.after_visit(unit)
                continue
            self._tick_unit(unit)
        # The hide handler is part of the state visit, which crforge runs from
        # each entity's post-hook, after every entity's component visits
        # (EntityHolder.tick, EntityHolder.java:425-462 @ 1f4243c4): an attacker
        # visited after a Tesla in the same tick still sees it hidden. The
        # real_ladder recording agrees: the Tesla rises on tick 633 and the
        # Flying Machine stops to attack it on 634 (it stopped on 633 when the
        # hide ran inside the Tesla's own visit).
        for unit in snapshot:
            if unit.hide_due:
                unit.hide_due = False
                if not unit.dead:
                    self._hide_visit(unit, unit.entity)
        self._tick_projectiles()
        if self.pending_reflects:
            self._drain_reflects()
        if self._evo_on:
            self.evolution.phase("after_projectiles")
        self._tick_decay()
        self._cleanup()
        if self.special_attacks_state is not None:
            # This module's bullets, hooks, fireballs and eggs: a projectile launched
            # in tick T takes its first step in T+1; a body it kills goes at the
            # second cleanup below.
            special_attacks.end_of_tick(self)
        self._check_win()
        self._cleanup()
        for side in range(2):
            self.sides[side].visit(self.timeline, MAX_MANA)
        # Hero ability runs step after the unit pass (the real game's action
        # holder runs after the unit's own movement: the recorded warp steps on
        # MOVING ticks carry one movement step), then due hero effects fire
        #.
        if self.abilities.slots:
            self.abilities.after_units()
            # A hero effect that kills (champion_abilities._hit -> on_death, the
            # Goblinstein doctor's tether; hero_abilities_more.remove_quietly) runs
            # after the step's cleanups, so the body stayed listed dead for a tick
            # (fuzz S4 dead_unit_on_board|goblinstein_doctor / SuspiciousBush). The
            # same cleanup takes it off the board on its death tick.
            if any(u.dead and not u.removed for u in self.units):
                self._cleanup()
        self.grid.swap()
        self.tick += 1
        self.time_ms = self.tick * TICK_MS
        if self._evo_on:
            # After the step, with the clock on the next tick (the evo-f/h/witch
            # per-body ticks and the evo-f effects pass).
            self.evolution.phase("end")

    def _ramp_attack(self, unit):
        """One attack of a ramping unit: count it, refresh the grace, and set
        the hit-speed buff its count has reached (ATTACK_RAMPS)."""
        steps, grace = unit.ramp
        unit.ramp_count = min(99, unit.ramp_count + 1)
        unit.ramp_grace_ms = grace
        for reached, multiplier in steps:
            if unit.ramp_count >= reached:
                unit.status_buffs[RAMP_BUFF] = (10 ** 12, 1.0, multiplier)
                unit._refresh_status()
                return

    def _tick_ramp(self, unit):
        """The ramp's 50 ms ticker: the grace runs down while the unit walks,
        and when it is out the count and the buff are dropped."""
        if unit.entity.state == S.MOVING and unit.ramp_grace_ms > 0:
            unit.ramp_grace_ms = max(0, unit.ramp_grace_ms - TICK_MS)
        if unit.ramp_grace_ms == 0 and unit.ramp_count > 0:
            unit.ramp_count = 0
            if unit.status_buffs.pop(RAMP_BUFF, None) is not None:
                unit._refresh_status()

    def _rocket_find(self, unit, columns):
        """The ring finder (TargetIndicatorAttack.ringFind/inRing): the enemy
        bodies within Range beyond both radii (a building by its square) whose
        centre is at least MinimumRange beyond both radii, the nearest by
        squared distance, the earlier of equals."""
        e = unit.entity
        outer = columns["range"] + e.collision_radius
        inner = columns["minimum"] + e.collision_radius
        best, best_d = None, None
        for other in self.units:
            if (other.side == unit.side or other.dead or other.removed
                    or other.hp is None):
                continue
            oe = other.entity
            if (not oe.targetable or untouchable(oe, True) or has_flag(oe, "HIDDEN")
                    or has_flag(oe, "UNTARGETABLE")):
                continue
            if oe.state in (S.WAITING_TO_DEPLOY, S.SPAWN_PATHFIND):
                continue
            if not within_circle_shape(oe, e.x, e.y, outer):
                continue
            r = oe.collision_radius
            d = guarded_sum_of_squares(oe.x - e.x, oe.y - e.y)
            if d < (r + inner) * (r + inner):
                continue
            if best_d is None or d < best_d:
                best, best_d = other, d
        return best

    def _tick_rocket(self, unit):
        """One 50 ms step of a marked second weapon (TargetIndicatorAttack.Run.step).

        The load grows by the unit's buffed step while its targeting is on; a
        stun or the targeting off (deploying) ends the attack and puts a started
        cooldown back to 0. Past LoadTime, with no attack and the cooldown out
        or never started, the finder starts one; the mark is made at the
        target's point on the same step, the projectile is fired at the mark
        AttackDelay later, the cooldown restarts at the shot, and the attack
        ends the step after.
        """
        columns = unit.rocket
        rate = unit._scale_attack_time(TICK_MS)
        state = unit.entity.state
        active = (unit.target.targeting_component_active
                  and state not in (S.WAITING_TO_DEPLOY, S.DEPLOYING, S.SPAWN_PATHFIND))
        if active:
            unit.rocket_load_ms += rate
        if not active or unit.stun_until_ms > self.time_ms or unit.attack_forbidden:
            unit.rocket_attack = None
            if unit.rocket_cooldown_ms >= 0:
                unit.rocket_cooldown_ms = 0
            return
        if unit.rocket_load_ms <= columns["load"]:
            return
        if (unit.rocket_attack is None
                and (unit.rocket_cooldown_ms < 0
                     or unit.rocket_cooldown_ms >= columns["cooldown"])):
            if self._rocket_find(unit, columns) is not None:
                unit.rocket_attack = [0, None, None]
            else:
                unit.rocket_cooldown_ms = -1
        attack = unit.rocket_attack
        if attack is not None:
            if attack[1] is None:
                found = self._rocket_find(unit, columns)
                if found is None:
                    unit.rocket_attack = attack = None
                else:
                    attack[1] = (found.entity.x, found.entity.y)
            elif attack[2] is None or attack[2].dead:
                if attack[0] >= columns["delay"] + TICK_MS:
                    unit.rocket_attack = attack = None
                elif attack[0] >= columns["delay"] and attack[2] is None:
                    mark_x, mark_y = attack[1]
                    projectile = Projectile(self._new_id(), unit, columns["projectile"],
                                            unit.entity.x, unit.entity.y, mark_x, mark_y)
                    projectile.homing = False
                    self.projectiles.append(projectile)
                    attack[2] = projectile
                    unit.rocket_cooldown_ms = 0
        if attack is not None:
            attack[0] += rate
        if unit.rocket_cooldown_ms >= 0:
            unit.rocket_cooldown_ms += rate

    def _tick_unit(self, unit):
        # No per-visit _wire_chain: _register wires a new chain in full and adds
        # every new view (and tower, and king seed) to every live chain, and
        # _cleanup unregisters a removed unit from all of them, so the chains are
        # already current here.
        entity = unit.entity
        if unit.ramp is not None:
            self._tick_ramp(unit)
        if unit.rocket is not None and not unit.is_clone:
            self._tick_rocket(unit)
        # entity.attached is a slot read: zero cost while no rider card is in play.
        attached = entity.attached and riders.is_attached(unit)
        if attached:
            # An apply on the parent is handed on to its riders.
            riders.share_parent_buffs(unit)
        if entity.state == S.CASTING and self.time_ms < unit.cast_until_ms:
            return
        if entity.state == S.CASTING:
            entity.state = S.MOVING
        if entity.state == S.WAITING_TO_DEPLOY:
            unit.wait_countdown = max(0, unit.wait_countdown - TICK_MS)
            if unit.wait_countdown == 0:
                entity.state = S.DEPLOYING if unit.deploy_countdown > 0 else S.MOVING
                if getattr(unit, "riders_pending", False):
                    # A unit that waited its turn makes its riders now, after it.
                    unit.riders_pending = False
                    riders.attach(unit, riders.make_riders(
                        self, unit.side, unit.row, entity.x, entity.y, unit.level))
            return
        if entity.state == S.CASTING:
            entity.state = S.MOVING
        if unit.hold_fire:
            current = unit.hp.hit_points if unit.hp else 0
            if current < unit.last_hp_seen and unit.activation_delay_ms < 0:
                unit.activation_delay_ms = 3300
            unit.last_hp_seen = current
            if unit.activation_delay_ms > 0:
                unit.activation_delay_ms = max(0, unit.activation_delay_ms - TICK_MS)
            if unit.activation_delay_ms == 0 and current > 0:
                unit.hold_fire = False
                unit.target.targeting_component_active = True
            return
        # A row whose BuffWhenNotAttacking names Invisibility (Ghost) carries the
        # buff while it is out of combat. Ported from crforge
        # CharacterEntity.startNotAttacking / notAttackingSection / hitAllowed @
        # 1f4243c4aec474199ba83edc329b651686c350c6: the buff is applied at
        # creation for START_BUFF_TIME_MS (an absent StartWithBuffWhenNotAttacking
        # loads true), a hit that lands starts BuffWhenNotAttackingTime, and the
        # buff returns once that countdown runs out while the unit is not
        # attacking. Invisibility is a buff, not a tag: accepts() refuses a
        # character or tower asker, lets a projectile, an area effect and no
        # asker through, and lets an area's damage through when the row sets
        # AllowAreaDmgWhenInvisible (the Ghost does, src/crsim/data/tables/
        # csv_logic__characters__ghost.toml:3), so the port installs the target
        # view's acceptance answer rather than raising a flag.
        buff_time = getattr(unit, "invisibility_restore_ms", -1)
        if buff_time < 0:
            row = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
            buff_time = _invisibility_restore_ms(row)
            unit.invisibility_restore_ms = buff_time
            if buff_time:
                from .targeting import TYPE_CHARACTER
                allow_area = bool(row.get("allow_area_dmg_when_invisible"))
                battle = self

                def accepts(asker, area_query, unit=unit, allow_area=allow_area):
                    if getattr(unit, "invisibility_timer_ms", 0) != 0:
                        return True
                    if area_query:
                        return allow_area
                    if asker is None or asker.type != TYPE_CHARACTER:
                        return True
                    # A building without hit points (a bomb or a bottle) is let
                    # through, as CharacterEntity.buildingWithoutHitPoints does.
                    other = battle.views.get(id(asker))
                    return bool(other is not None and other.entity.building
                                and (other.hp is None or other.hp.hit_points <= 0))

                unit.view.acceptance = accepts
        if buff_time:
            timer = getattr(unit, "invisibility_timer_ms", None)
            if timer is None:
                # Created carrying the buff: invisible from the first visit.
                timer = 0
            elif timer > 0 and entity.state != S.ATTACKING:
                # The countdown runs only while the unit is out of combat: a
                # reference inside its attack range holds it (the row's
                # BuffWhenNotAttackingUseAttackRange is absent, which the loader
                # reads as true). At zero the buff is applied again.
                reference = unit.target.reference
                holding = False
                if reference is not None:
                    holding = RangeTest.reference_in_range(unit.target, reference, 0)
                if not holding:
                    timer = max(0, timer - TICK_MS)
            unit.invisibility_timer_ms = timer
        # The lifetime decay is the hit-points component's third-pass visit.
        # Ported from crforge CharacterEntity.HitPointsComponent.visit
        # @ 1f4243c4aec474199ba83edc329b651686c350c6
        # (CharacterEntity.java:5895-5900): it returns at once, taking no decay
        # step, when the hit points are spent or the state is DEPLOYING,
        # WAITING_TO_DEPLOY or SPAWN_PATHFIND. A building therefore loses no
        # hit points during its deploy countdown or tunnel, and its lifetime
        # decay starts on the first visit after it deploys.
        if (unit.decay_step and unit.hp is not None and not unit.dead
                and entity.state not in (S.DEPLOYING, S.WAITING_TO_DEPLOY,
                                         S.SPAWN_PATHFIND)):
            if unit.hp.decay():
                self.on_death(unit)
                return
        # The elixir block of a collector, ported from crforge
        # CharacterEntity.collectElixir (CharacterEntity.java:5738-5768, run from
        # the state visit's "elixir" call, EntityStateVisit.java:306-307 @
        # 1f4243c4): from the visit that ends the deploy, its timer gains half
        # the spawn rate a visit (50 ms, none under a stun, more under Rage);
        # at the row's ManaGenerateTimeMs it pays its side the row's
        # ManaCollectAmount, unless that would take the whole elixir above
        # MAX_MANA, in which case the timer is held at the period and it tries
        # again next visit. Real game: the Elixir Collector pumps 1 elixir per
        # interval for its lifetime (CR wiki "Elixir Collector").
        self._collect_elixir(unit, entity)
        if unit.hut_life is not None:
            self._hut_life_visit(unit)
        # The spawner's timer, ported from crforge CharacterEntity.spawner()
        # @ 1f4243c4aec474199ba83edc329b651686c350c6. A stun holds the timer.
        # At or past the wait it fires: one child per firing for a row with a
        # SpawnInterval, or the whole SpawnNumber at once for one without; the
        # next firing is the interval away within the wave, or the pause away
        # once the wave is made. The timer starts at the row's SpawnStartTime
        # (CharacterEntity.java:650) and only runs from the visit that ends the
        # deploy: EntityStateVisit block 11 returns while the countdown is above
        # zero, so the deploy-ending visit is the spawner's first. A limited row
        # spends one firing each time and, past its limit, leaves with no death
        # handler when the row destroys it there (PhoenixEgg).
        if unit.spawn_child and unit.spawn_count and not unit.dead:
            data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row, {})
            limit = data.get("spawn_limit", 0) or 0
            left = getattr(unit, "spawns_left", None)
            if left is None:
                left = limit
                unit.spawns_left = left
            # CharacterEntity.spawner()'s due gate (CharacterEntity.java:5786):
            # with firings left it needs a time between firings
            # (interval + pause >= 1); with none left only an unlimited row with
            # such a time fires. A row with neither an interval nor a pause
            # (GoblinGiant, Ram: their riders are SpawnAttach children made by the
            # card play, not by this block) never fires here.
            cycle = unit.spawn_interval + unit.spawn_pause
            due = cycle >= 1 if left > 0 else (limit <= 0 and cycle > 0)
            if limit >= 1 and left <= 0:
                if (data.get("destroy_at_limit")
                        and not getattr(unit, "destroyed_at_limit", False)):
                    unit.destroyed_at_limit = True
                    # crforge's DestroyAtLimit asks the tick's closing cleanup to
                    # remove it, with no death slot and no death handler.
                    unit.dead = True
            elif not due:
                pass
            elif entity.state != S.DEPLOYING or unit.deploy_countdown <= TICK_MS:
                # The spawner block is reached only from the deploy-ending
                # visit (block 11 returns while the countdown is above zero);
                # the timer starts there at SpawnStartTime.
                if unit.stun_until_ms <= self.time_ms:
                    # The timer's step is the row's spawn rate, as
                    # CharacterEntity.spawner() takes spawnRate()/2 off it:
                    # BuffComponent.spawnRate() (1039-1048) @
                    # 1f4243c4aec474199ba83edc329b651686c350c6 keeps the
                    # largest spawn boost times what the largest slow leaves.
                    # Rage is 135 -> 1.35 (67 ms of a 50 ms tick), Freeze's
                    # -100 is a stun (apply_status) and Poison/Earthquake's 0
                    # is neutral. The shipped buff rows publish the same spawn
                    # and hit-speed multiplier (all 72 of them), so the live
                    # hit-speed aggregate is the spawn aggregate. The rate is
                    # crforge's integer percent (spawn_rate_percent), and the
                    # step is spawnRate() / 2, truncating.
                    rate = unit.spawn_rate_percent()
                    unit.spawn_elapsed += rate // 2
                made = getattr(unit, "spawn_wave_made", 0)
                wait = getattr(unit, "spawn_next_wait", None)
                if wait is None:
                    wait = data.get("spawn_start_time", 0) or 0
                if unit.spawn_elapsed >= wait:
                    whole_wave = not unit.spawn_interval
                    count = unit.spawn_count if whole_wave else 1
                    # A row that sets SpawnCharacterWithDeploy gives each child
                    # its own deploy time, as CharacterSpawns.liveSpawn's
                    # startDeploying does; every other row's children are made
                    # walking at once.
                    with_deploy = bool(data.get("spawn_character_with_deploy"))
                    child_deploy = 0
                    if with_deploy:
                        child_row = (CARDS.get(unit.spawn_child)
                                     or ALL_CARDS.get(resolve_card_row(unit.spawn_child)) or {})
                        child_deploy = child_row.get("deploy_time", 0) or 0
                    before = len(self.pending_spawns)
                    # CharacterEntity.spawner (CharacterEntity.java:5797-5801 @
                    # 1f4243c4): a row with a SpawnInterval fires one child with
                    # radius 0, which CharacterSpawns.liveSpawn stands in front
                    # (the spawner's collision radius plus the child's toward
                    # the enemy); a whole-wave row stands its wave on its own
                    # SpawnRadius ring (0 is in front too), turned by
                    # ringTurn: the row's SpawnAngleShift plus the angle it
                    # faces, or 0 with no shift. The port stood every child on
                    # a 500 ring. Recorded (scripted_ladder): the hero
                    # tombstone at (3500, 9500) makes its first skeleton at
                    # (3529, 11086), 1500 ahead, then pushed.
                    ring = 0 if unit.spawn_interval else (data.get("spawn_radius", 0) or 0)
                    shift = data.get("spawn_angle_shift", 0) or 0
                    ring_turn = (shift + angle_of_vector(entity.dir_x, entity.dir_y)
                                 if shift else 0)
                    self._queue_children(
                        unit, unit.spawn_child, count, ring, child_deploy,
                        spawn_children=not with_deploy, in_front=not ring,
                        turn=ring_turn)
                    # liveSpawn makes its children inside the firing visit and
                    # the holder registers each one for that tick's closing
                    # cleanup, so they are in the frame of the firing tick and
                    # get no visit until the next. _queue_children stages them
                    # on pending_spawns, which _tick_spawns would admit a tick
                    # late; dispense just these now (the unit loop's snapshot
                    # keeps them out of this tick's visits, as they are in
                    # crforge), and make a child with a speed MOVING at once as
                    # CharacterEntity.spawned does.
                    born = self.pending_spawns[before:]
                    del self.pending_spawns[before:]
                    for entry in born:
                        when_, side_, child_, cx, cy, level_, wait_ = entry[:7]
                        deploy_ = entry[7] if len(entry) > 7 else None
                        fly_from_ = entry[8] if len(entry) > 8 else None
                        immune_ = entry[9] if len(entry) > 9 else False
                        clone_ = entry[10] if len(entry) > 10 else False
                        first_made = len(self.units)
                        self._spawn(side_, child_, cx, cy, level=level_, wait_ms=wait_,
                                    deploy_ms=deploy_, fly_from=fly_from_,
                                    spawn_immune=immune_)
                        if clone_:
                            # liveSpawn's cloneSpawn (CharacterSpawns.java:232,
                            # 1738-1748): a clone spawner's child is a 1-HP
                            # clone, marked after its own deploy setup, as
                            # _tick_spawns marks a queued one.
                            for clone_child in self.units[first_made:]:
                                self._mark_clone(clone_child)
                        made_unit = self.units[-1]
                        if (made_unit.card == child_ and made_unit.deploy_countdown == 0
                                and made_unit.speed_config.speed > 0):
                            made_unit.entity.state = S.MOVING
                        # liveSpawn hands each child to addRegistered, whose
                        # registration visit runs its components now.
                        self._registration_visit(made_unit)
                    if limit >= 1:
                        unit.spawns_left = left - 1
                    overshoot = unit.spawn_elapsed - wait
                    made += count
                    if made >= unit.spawn_count:
                        made = 0
                        wait = unit.spawn_pause
                    else:
                        wait = unit.spawn_interval
                    # crforge carries the timer's overshoot into the next wait
                    # (CharacterEntity.spawner: spawnTimer = spawnTimer + next
                    # > 1 ? spawnTimer + next : 1). With the timer read as
                    # wait - elapsed, that is elapsed = min(overshoot, wait - 1).
                    # Both recordings confirm it: the hero's skeletons land at
                    # 1766, 1775 (+9), 1845 (+70), 1855 (+10) in real_ladder
                    # and 211, 220, 290, 300 in scripted_ladder; re-arming from
                    # 0 put every wave after the first one tick late.
                    unit.spawn_elapsed = max(0, min(overshoot, wait - 1))
                    unit.spawn_wave_made = made
                    unit.spawn_next_wait = wait
        if entity.state == S.DEPLOYING:
            unit.deploy_countdown = max(0, unit.deploy_countdown - TICK_MS)
            entity.pending_damage_duration_ms = max(0, entity.pending_damage_duration_ms - TICK_MS)
            if unit.deploy_countdown == 0:
                # ResumeHelper.resume asks for MOVING only when the row has a
                # movement component, which UnitData.hasMovementComponent() says
                # is a speed of at least 1; every other row stands. The Tombstone
                # hero's passive monster (speed 0) is the recording's example:
                # it is STANDING on the tick its deploy ends, not MOVING.
                entity.state = (S.MOVING if unit.speed_config.speed > 0
                                else S.STANDING)
                # (The port used to deal the row's melee damage around a
                # SpawnPushback row - the Mega Knight - as its deploy ended.
                # crforge has no such hit: SpawnPushback is only a push as the
                # unit enters its deploy (BattleWorld.spawnPush), which a card
                # play's empty command-pass index never finds anyone for. The
                # Mega Knight's landing damage is its card's MegaKnightAppear
                # projectile, cast by play_card: _cast_card_projectile.)
        else:
            entity.pending_damage_duration_ms = max(0, entity.pending_damage_duration_ms - TICK_MS)
            # A stun holds the attack timer through the zero attack step in
            # _scale_attack_time (AttackTimerAdvance.java:88-93 returns without
            # touching the timer). It must not set attack_block_timer_ms: that
            # block's expiry calls clear_attack (TargetingVisit.java:139-145),
            # which discards an in-progress wind-up; crforge's combat gate
            # leaves the held attack time alone (WorldEntity.java:1328-1361).

            # Targeting: run once with a fresh chain answer and outcome.
            self._targeting_visit(unit, entity)
            # crforge DefaultTargetSelection.java:56-60/194-195 reads elapsedMs as
            # the time before this tick's state visit adds its step, so the
            # lane-restriction window (elapsed < 500, the first ten walking
            # visits) must see the pre-step value. Adding the step here, after
            # the visit, keeps a fresh unit on its lane through elapsed 450 and
            # opens the window at 500; incrementing before the visit shifted the
            # boundary one tick early.
            entity.delay += TICK_MS
        if unit.hide_time_ms:
            # Run as the state visit's post-hook, after every unit's visit
            # (see step).
            unit.hide_due = True

        # Movement. A deploying unit keeps a zero speed budget, so only the push
        # pass displaces it; crforge runs the route follower for it all the same.
        self._movement_visit(unit, entity, attached)
        if unit.underground and entity.state == S.SPAWN_PATHFIND:
            if unit.movement.route.size() > 0:
                unit.underground_had_route = True
            elif unit.underground_had_route:
                # crforge EntityStateVisit.arrival (EntityStateVisit.java:362-405
                # @ 1f4243c4aec474199ba83edc329b651686c350c6): a unit that runs
                # out of route while pathfinding is placed on its explicit
                # destination, then starts its deploy countdown. The cell centre
                # the route ended on is not the placed point.
                if unit.movement.explicit_x >= 0 and unit.movement.explicit_y >= 0:
                    entity.x = unit.movement.explicit_x
                    entity.y = unit.movement.explicit_y
                # The arrival clears the explicit destination
                # (EntityStateVisit.java:391-393 @ 1f4243c4). Kept, the route
                # search went on steering the surfaced Miner back to the tile it
                # was played on, so it rocked in place instead of walking on.
                # Real game: the Miner walks on at Fast (90) after surfacing.
                unit.movement.explicit_x = -1
                unit.movement.explicit_y = -1
                row_data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
                unit.underground = False
                entity.flags &= ~getattr(entity.flag_bits, "untargetable", 0)
                entity.state = S.DEPLOYING
                unit.deploy_countdown = row_data.get("deploy_time", 0) or 0
                # It also faces down the arena for side 0 and up it for side 1
                # when the row has a deploy time (EntityStateVisit.arrival,
                # SPAWN_PATHFIND branch).
                if unit.deploy_countdown:
                    entity.dir_x = 0
                    entity.dir_y = 256 if unit.side == 0 else -256
                if row_data.get("spawn_pathfind_morph"):
                    self._morph_on_arrival(unit, row_data["spawn_pathfind_morph"])

    def _targeting_visit(self, unit, entity):
        """The targeting component's visit with a fresh chain answer and outcome."""
        if _c_targeting_visit is not None and _c_targeting_visit(
                self, unit, entity, G.ADD_CHARACTER_RANGE_TO_RADIUS,
                G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER,
                G.EXTRA_SIGHT_RANGE_TO_BUILDING, G.EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS):
            # The optional C build of the lines below (crsim/_cext); False, with nothing
            # changed, for a visit it does not handle.
            return
        chain = unit.selection
        chain.begin_tick()
        chain.set_attack_timers_held(lambda: self.attack_timers_held)
        TargetingVisit.targeting_visit(unit.target, entity, unit.movement, chain, chain.outcome)
        if chain.outcome.resume_requested:
            # ResumeHelper.java:70-83: only a row with a movement component
            # (speed >= 1) may hold a route and resumes MOVING; a speed-0
            # row with hit points resumes STANDING.
            entity.state = (S.MOVING if unit.speed_config.speed > 0
                            else S.STANDING)
        if unit.underground:
            entity.state = S.SPAWN_PATHFIND

    def _movement_visit(self, unit, entity, attached):
        """The movement component's visit (route follower and push pass)."""
        if (_c_movement_visit is not None and not attached and _c_movement_visit(
                self, unit, entity, G.ADD_CHARACTER_RANGE_TO_RADIUS,
                G.LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER)):
            # The optional C build of the lines below (crsim/_cext); False, with nothing
            # changed, for a visit it does not handle.
            return
        if attached:
            # A rider is placed around its parent and nothing else
            # (MovementVisit.attachedPlacement); it neither routes nor pushes.
            riders.follow_parent(unit)
        elif unit.movement_config is not None and entity.state in (
                S.ATTACKING, S.STANDING):
            # crforge CharacterEntity.MovementComponent.visit gates only on
            # isMovementActive @ 1f4243c4, so an ATTACKING or STANDING unit is
            # visited too: its speed budget is zero (SPEED_ZERO_STATES) and
            # avoidance is gated off, but the push pass runs (PUSH_GATE_MASK
            # leaves both states out). Skipping it made attackers immovable, so
            # a swarm jammed behind its own front line (engagement #16); the
            # recordings displace attacking bodies on 15-50% of their attacking
            # ticks. Only the push is applied here: the charge stays with the
            # targeting component (the evo Battle Ram's recoil is an
            # instantaneous push in this port, not crforge's pushback flight
            # whose attack flag would keep the charge), and the route is left
            # for the next walking visit.
            # RouteFollower.follow returns before the push pass for NO_MOVE
            # (NO_MOVE_ALLOW_ATTRACT still takes it).
            if (entity.movement_active
                    and not has_flag(entity, "NO_MOVE")
                    and (unit.movement_queries.push_gate() & 1) != 0):
                unit.chain = MovementChain(
                    unit.movement, entity, self.grid, unit.movement_config,
                    self.movement_globals, None, [], unit.movement_queries,
                    neighbours=BattleNeighbours(self), with_markers=False)
                unit.chain.push_pass()
                movement = unit.movement
                if movement.push_count > 0:
                    charge = movement.charge_progress
                    reached = movement.waypoint_reached
                    unit.chain.displace(entity.x, entity.y, 0, 0, 1)
                    movement.charge_progress = charge
                    movement.waypoint_reached = reached
        elif unit.movement_config is not None:
            if entity.state == S.DEPLOYING:
                # Push only: displacing toward the entity's own position applies
                # the summed push vector without walking any route.
                unit.chain = MovementChain(
                    unit.movement, entity, self.grid, unit.movement_config,
                    self.movement_globals, None, [], unit.movement_queries,
                    neighbours=BattleNeighbours(self), with_markers=False)
                unit.chain.with_requests(UnitMovementRequests(unit))
                unit.chain.push_pass()
                unit.chain.displace(entity.x, entity.y, 0, 0, 0)
            else:
                reference = None
                if unit.target.reference is not None:
                    reference = ReferencePoint(unit.target.last_reference_x,
                                               unit.target.last_reference_y)
                unit.chain = MovementChain(
                    unit.movement, entity, self.grid, unit.movement_config,
                    self.movement_globals, reference, [], unit.movement_queries,
                    neighbours=BattleNeighbours(self), with_markers=False)
                unit.chain.with_requests(UnitMovementRequests(unit))
                MovementVisit.movement_visit(unit.movement, entity, None,
                                             unit.movement_config, None,
                                             unit.movement_queries, False, unit.chain)

    def _registration_visit(self, unit):
        """crforge EntityHolder.addRegistered's registration visit
        (BattleEntity.registrationVisit, BattleEntity.java:130-137 @ 1f4243c4):
        the component visits - targeting, then movement - on the tick the body
        is made, without the state visit (no elapsed step, no deploy step).
        CharacterSpawns.liveSpawn registers each spawner child this way, so a
        walking child takes one step in its spawn tick. Recorded
        (scripted_ladder): the hero tombstone's skeleton 5000014 is made at
        (3500, 11000) and first seen at (3529, 11086) on tick 211."""
        entity = unit.entity
        if unit.dead or unit.removed or entity.state in (
                S.DEPLOYING, S.WAITING_TO_DEPLOY, S.CASTING):
            return
        self._targeting_visit(unit, entity)
        self._movement_visit(unit, entity, False)

    def _morph_on_arrival(self, unit, morph_row, hit=True):
        """A tunnel's arrival morphs the dig into its row's building (Goblin Drill).

        Ported from crforge CharacterSpawns.morph / CharacterEntity.morphedFrom
        (CharacterSpawns.java:80-120, CharacterEntity.java:3462-3511 @ 1f4243c4):
        the new object stands on the dig's point at its level, side and share of
        hit points, enters DEPLOYING for its own row's deploy time, and the dig
        leaves at the closing cleanup without a death slot. The new object's
        OnStartingAction (GoblinDrillDamage -> AEO GoblinDrillDamageArea:
        radius 2000, ground, BaseDamage 33, TowerDamage 8, Pushback 1000 in
        data/tables/csv_logic__characters__goblindrilldig.toml) is the surfacing
        hit; crforge runs it on the next tick, here it lands as the building is
        made. Real game: the Goblin Drill tunnels from the King Tower, surfaces
        with an area hit and knock-back, and becomes a building that releases
        a Goblin every 3 s for its 10 s life and 2 more on death.
        """
        entity = unit.entity
        made = Unit(self, self._new_id(), unit.side, "building", entity.x, entity.y,
                    morph_row, level=unit.level, row_override=morph_row)
        if unit.hp is not None and made.hp is not None and unit.hp.maximum > 0:
            made.hp.hit_points = max(1, made.hp.maximum * unit.hp.hit_points // unit.hp.maximum)
        made.entity.pending_damage_amount = entity.pending_damage_amount
        made.entity.pending_damage_duration_ms = entity.pending_damage_duration_ms
        made.is_clone = unit.is_clone
        self._register(made)
        unit.dead = True
        unit.entity.alive = False
        unit.view.hit_points_present = False
        surfacing = MORPH_STARTING_AREAS.get(morph_row) if hit else None
        if surfacing and not made.is_clone:
            radius, base, tower_base, push = surfacing
            rarity = _rarity(morph_row)
            outcome = self.deal_area_damage(
                made, entity.x, entity.y, radius, _stat(base, made.level, rarity, 1),
                _stat(tower_base, made.level, rarity, 1), self._new_id(),
                hits_air=False, hits_ground=True)
            if push and outcome is not None:
                for victim in outcome.victims:
                    target = self.view_unit(victim)
                    if (target is not None and not target.dead
                            and target.kind not in ("king", "princess")
                            and target.entity.movement_component):
                        self._push_unit(target, entity.x, entity.y, push)
        return made

    # -- the Goblin Hut's life state ------------------------------------------

    def _hut_find(self, unit):
        """GoblinHutLifeState.find: the nearest valid enemy in the hut's reach."""
        entity = unit.entity
        reach = entity.collision_radius + unit.config.range
        best = None
        best_distance = 0x7FFFFFFF
        for other in self.units:
            if (other.side == unit.side or other.dead or other.removed
                    or not self._hut_valid(unit, other)):
                continue
            dx = entity.x - other.entity.x
            dy = entity.y - other.entity.y
            limit = reach + other.entity.collision_radius
            distance = dx * dx + dy * dy
            if distance >= limit * limit:
                continue
            if distance < best_distance:
                best = other
                best_distance = distance
        return best

    def _hut_valid(self, unit, other):
        """The hut's validator: an enemy it may take (alive, of a layer it attacks,
        not hidden, tunnelling or waiting to deploy)."""
        if other.hp is None or other.hp.hit_points <= 0:
            return False
        if other.entity.state in (S.SPAWN_PATHFIND, S.WAITING_TO_DEPLOY) or other.hidden:
            return False
        return ReferenceValidator.validate(unit.target, other.view, MODE_TAKE)

    def _hut_life_visit(self, unit):
        """The Goblin Hut's ActionGoblinHutLifeState, one visit.

        Ported from crforge GoblinHutLifeState.Run (begin/step/keep/spawnPoint @
        1f4243c4) with the shipped row ([ACTION.goblin_hut_life_time_controller]
        in data/tables/csv_logic__characters__goblin_hut_rework.toml): started
        by OnStartingAction 1000 ms after the hut is made, it sleeps until an
        enemy is within its reach (collision radius 1000 + Range 6000), spawns a
        SpearGoblin_Dummy (a Spear Goblin deploying 500 ms) 1200 units toward it
        at once, then one every SpawnInterval 2200 ms (spawn-speed scaled) while
        it keeps a target; a lost target is searched for again for one more
        interval before the hut goes back to sleep. Real game (2025 rework):
        the Goblin Hut releases a Spear Goblin every 2.2 s while an enemy is
        within 6 tiles.
        """
        life = unit.hut_life
        if not life[5]:
            life[0] += TICK_MS
            if life[0] < HUT_ACTION_DELAY_MS:
                return
            life[5] = True
            found = self._hut_find(unit)
            if found is not None:
                life[2] = found
                self._hut_spawn(unit)
            else:
                life[3] = False
                life[1] = 0
                life[2] = None
            return
        target = life[2]
        if target is not None and (target.dead or target.removed):
            # objectLeft: the kept target leaving marks it lost.
            life[3] = True
        if unit.stun_until_ms > self.time_ms:
            life[2] = None
            life[3] = True
            return
        if life[2] is None and not life[3]:
            found = self._hut_find(unit)
            if found is None:
                return
            life[2] = found
            self._hut_spawn(unit)
            return
        life[1] += unit.spawn_rate_percent() // 2
        if life[3]:
            found = self._hut_find(unit)
            if found is not None:
                life[3] = False
                life[2] = found
            elif life[1] >= HUT_SPAWN_INTERVAL_MS:
                life[3] = False
                life[1] = 0
                life[2] = None
                return
        else:
            target = life[2]
            reach = target.entity.collision_radius + unit.entity.collision_radius + unit.config.range
            squared = guarded_sum_of_squares(target.entity.x - unit.entity.x,
                                             target.entity.y - unit.entity.y)
            if squared > reach * reach or not self._hut_valid(unit, target):
                life[2] = None
                life[3] = True
                return
        if life[1] >= HUT_SPAWN_INTERVAL_MS:
            self._hut_spawn(unit)
            life[1] -= HUT_SPAWN_INTERVAL_MS

    def _hut_spawn(self, unit):
        """GoblinHutLifeState.spawn / spawnPoint for the row's one child."""
        life = unit.hut_life
        ox, oy = unit.entity.x, unit.entity.y
        target = life[2]
        vec = [target.entity.x - ox, target.entity.y - oy]
        normalize(vec, HUT_SPAWN_OFFSET)
        rotate1024(vec, 0)
        heading = angle_of_vector(vec[0], vec[1])
        sign = -1 if heading < 91 or heading >= 271 else 1
        angle = HUT_SINGLE_DEPLOY_OFFSET_ANGLE * sign
        rotate1024(vec, -angle if life[4] & 1 else angle)
        x = min(max(vec[0] + ox, 250), WIDTH * CELL_UNITS - 250)
        y = min(max(vec[1] + oy, 250), HEIGHT * CELL_UNITS - 250)
        packed = relocate_position(WIDTH, HEIGHT, x, y, -1, self.grid.water)
        x, y = packed & 0xFFFF, packed >> 16
        self._spawn(unit.side, HUT_SPAWN_ROW, x, y, level=unit.level,
                    deploy_ms=HUT_SPAWN_DEPLOY_MS)
        life[4] += 1

    def _hide_visit(self, unit, entity):
        """One step of a hiding row's hide counter (the Tesla).

        Ported from crforge HideHandler.visit / CharacterEntity.hideVisit
        (HideHandler.java, CharacterEntity.java:3646-3664 @ 1f4243c4): the
        counter is 0 while up; outside ATTACKING and DEPLOYING it climbs 50 a
        visit to HideTimeMs and stays there, and the body is hidden exactly
        there. Attacking, it climbs on through HideTimeMs + UpTimeMs and wraps to
        0; attacking part-way down, it turns back towards 0 through a negative
        count. The step is 50 scaled by the body's movement-speed buffs
        (CharacterEntity.hideVisit: getBuffs().speed(TICK_MS)), so Rage brings
        it down and up sooner, a slow later, and a stun that stops time steps it
        by 0. Real game: the Tesla hides
        underground while it has nothing to shoot - no troop can target it and
        only an area that reaches hidden units (Earthquake, Freeze) touches it -
        and pops up when an enemy enters its range.
        """
        hide_time = unit.hide_time_ms
        period = hide_time + unit.up_time_ms
        step = 0 if unit.stun_until_ms > self.time_ms else unit.speed_step(TICK_MS)
        counter = unit.hide_counter_ms
        if step:
            hide = entity.state not in (S.ATTACKING, S.DEPLOYING)
            start = stored = counter
            nxt = start + step
            result = None
            if start < 0 and nxt >= 0:
                start = 0
                nxt += period
                stored = 0
            if nxt < 0:
                if not hide:
                    result = nxt
                else:
                    nxt = -nxt
                    stored = max(nxt - step, 0)
                    result = self._hide_going_down(stored, nxt, period, hide_time)
            else:
                current = stored
                keeps_on = hide if (start < hide_time and current >= 1) else True
                if not keeps_on:
                    back = -nxt
                    current = max(back - step, -hide_time)
                    stored = current
                    if nxt != 0:
                        result = back
                if result is None:
                    if hide:
                        result = self._hide_going_down(stored, nxt, period, hide_time)
                    elif current == 0:
                        result = 0
                    elif nxt <= period:
                        result = nxt % period if period else nxt
                    else:
                        result = 0
            counter = result
            unit.hide_counter_ms = counter
        hidden = counter == hide_time
        if hidden != unit.hidden:
            unit.hidden = hidden
            bit = entity.flag_bits.hidden
            if hidden:
                entity.flags |= bit
                unit.view.hidden_countdown_ms = 1
            else:
                entity.flags &= ~bit
                unit.view.hidden_countdown_ms = 0

    @staticmethod
    def _hide_going_down(stored, nxt, period, hide_time):
        """HideHandler.goingDown: the counter stops at the hide time."""
        if nxt < hide_time or stored > hide_time:
            return nxt % period if period else nxt
        return hide_time

    def _tick_spawns(self):
        remaining = []
        for entry in self.pending_spawns:
            when, side, card, x, y, level, wait = entry[:7]
            deploy = entry[7] if len(entry) > 7 else None
            fly_from = entry[8] if len(entry) > 8 else None
            immune = entry[9] if len(entry) > 9 else False
            as_clone = entry[10] if len(entry) > 10 else False
            if self.time_ms >= when:
                before = len(self.units)
                self._spawn(side, card, x, y, level=level, wait_ms=wait,
                            deploy_ms=deploy, fly_from=fly_from, spawn_immune=immune)
                if len(entry) > 11:
                    for made in self.units[before:]:
                        made.played_card = entry[11]
                if as_clone:
                    # CharacterSpawns.cloneSpawn: the child of a clone, or of a
                    # row that spawns clones, is itself a clone of 1 hit point.
                    # The mark follows the child's own deploy setup, so a
                    # deploying child keeps its countdown.
                    for made in self.units[before:]:
                        self._mark_clone(made)
            else:
                remaining.append(entry)
        self.pending_spawns = remaining

    def _tick_spells(self):
        remaining = []
        for entry in self.pending_spells:
            when, side, card, x, y = entry[:5]
            if self.time_ms < when:
                remaining.append(entry)
                continue
            if card in CardEffects.CAST_ROWS:
                # Void, Vines and Goblin Curse run their own timed jobs
                # (card_effects); the generic instant path would deal 0.
                level = entry[5] if len(entry) > 5 else self._level(side, card)
                self.card_effects.cast(side, card, x, y, level)
                continue
            spell = ALL_SPELLS.get(card, {})
            # The spell scales by its own row's rarity, not always Common: an Epic
            # Freeze and a Legendary Log are worth more than a Common one.
            rarity = _rarity(card)
            # A Mirror's repeat carries its item's level as a sixth field.
            level = entry[5] if len(entry) > 5 else self._level(side, card)
            if self._evo_on and self.evolution.instant_cast(side, card, x, y, level, when):
                # An evolved instant spell its evolution casts instead (Evo Zap).
                continue
            damage = _stat(spell.get("damage", 0), level, rarity, 1)
            tower_damage = crown_tower_damage(spell.get("crown_tower_damage_percent", 0), damage)
            # The fallen king still sources its side's spell (see _spawn).
            attacker = self.find_king(side) or self._kings[side]
            bolts = BOLT_AREAS.get(card)
            if bolts is not None:
                # Lightning deals no damage of its own: its area effect drops
                # its bolts (_tick_bolt_areas).
                if attacker is not None:
                    self.bolt_areas.append({
                        "row": bolts, "side": side, "x": x, "y": y, "level": level,
                        "rarity": rarity, "owner": attacker, "born": self.tick,
                        "struck": set()})
                continue
            if attacker is not None:
                crowns_before = tuple(self.crowns_lost)
                # The spell can damage a dormant King himself as well as kill a
                # princess. Both must arm him on this tick without that tick
                # counting as one of his 66 decrements, so he is armed one tick
                # ahead (3350) and the unit loop's own visit this tick leaves the
                # full 3300. Snapshot his hit points before the pass applies the
                # area, since the hit lands before the loop.
                king_hp_before = []
                for tower_side in (0, 1):
                    king = self.find_king(tower_side)
                    king_hp_before.append(
                        (king, king.hp.hit_points
                         if king is not None and king.hp is not None else None))
                # A row with AffectsHidden (Freeze, Earthquake) reaches a hidden
                # Tesla, its damage and its stun alike (crforge
                # BattleAreaQueries.untouchable / reachesHidden). Real game
                # (Supercell, Season 9 balance changes, 3 Mar 2020): Freeze
                # already affected an underground Tesla.
                outcome = self.deal_area_damage(attacker, x, y, spell.get("radius", 0) or 0,
                                                damage, tower_damage, self._new_id(),
                                                spell.get("hits_air", True),
                                                spell.get("hits_ground", True),
                                                reaches_hidden=bool(spell.get("affects_hidden")))
                for king, hp_before in king_hp_before:
                    if king is None or king.hp is None or hp_before is None:
                        continue
                    # The same guard _tick_unit uses: only the first damage to a
                    # still-unarmed King starts the countdown.
                    if (king.hp.hit_points < hp_before and king.hold_fire
                            and king.activation_delay_ms < 0):
                        king.activation_delay_ms = 3300 + TICK_MS
                # A princess this pass kills arms her King in on_death, before the
                # unit loop runs. The loop would then spend one of the 66 50-ms
                # decrements on the arming tick and wake him at 3250 ms. crforge's
                # activating run is queued by the tick that sees the condition and
                # first runs on the next pending pass (TowerEntity.java:64-71,
                # TowerEntity.java:201-245 @ 1f4243c4aec474199ba83edc329b651686c350c6),
                # so the arming tick itself never counts. Give that decrement back
                # here: this is the only pass that can kill a princess before the
                # loop; a direct hit or a projectile lands after it and already
                # leaves the full 3300.
                for victim_side in (0, 1):
                    if self.crowns_lost[victim_side] == crowns_before[victim_side]:
                        continue
                    king = self.find_king(victim_side)
                    if (king is not None and king.hold_fire
                            and king.activation_delay_ms == 3300):
                        king.activation_delay_ms += TICK_MS
                # The instant path never applied buff_time, so Zap stung for its
                # damage but nothing was stunned. A projectile spell applies it in
                # _impact; an instant spell must do the same here. Only a full
                # -100 Freeze is a stun: Rage carries a buff_time too (2000) and an
                # unconditional stun made every rage victim unable to move.
                stun = spell.get("buff_time", 0) or 0
                buff_data = spell.get("buff_data") or {}
                freeze = buff_data.get("speed_multiplier", 0) or 0
                if stun and freeze <= -100 and outcome is not None:
                    for victim in outcome.victims:
                        unit = self.view_unit(victim)
                        if unit is not None:
                            unit.stun_until_ms = max(unit.stun_until_ms, self.time_ms + stun)
                # Poison, Tornado, Earthquake and Rage keep working after the
                # cast: their damage and buff are published on buff_data and their
                # life_duration is 1.05-8 seconds, not one tick. A Clone instead
                # makes its clones once, at the cast, and leaves no zone.
                if buff_data.get("clone"):
                    self._clone_zone(side, x, y, spell, level, rarity)
                elif card in ZONE_SPELLS:
                    self.zones.append(Zone(
                        side, card, x, y, spell, level, rarity,
                        attacker, self.time_ms))
                    if not spell.get("damage"):
                        # The shipped-table row of a cast already carries its
                        # SpawnAreaEffectObject's damage (Rage: RageDamage,
                        # 179 / crown 45 at level 11, dealt above); landing
                        # the object as well dealt it twice (486).
                        self._area_object_damage(attacker, x, y, spell, level, rarity)
                # A spell that names a child and a life duration emits them on a
                # cadence: Graveyard drops one Skeleton every spawn_interval, the
                # first one spawn_initial_delay after the cast, on the ring its
                # spawn_min_radius..radius publishes.
                child = spell.get("spawn_character")
                if child:
                    interval = spell.get("spawn_interval", 0) or 0
                    initial = spell.get("spawn_initial_delay", 0) or 0
                    life = spell.get("life_duration", 0) or 0
                    count = spell.get("spawn_number", 1) or 1
                    if interval > 0:
                        waves = 1 + max(0, life - initial) // interval
                    else:
                        waves = 1
                        initial = 0
                    inner = spell.get("spawn_min_radius", 0) or 0
                    outer = spell.get("radius", 0) or 0
                    for k in range(waves):
                        when = self.time_ms + initial + k * (interval or 0)
                        for _ in range(count):
                            px, py = self._spell_spawn_point(x, y, inner, outer)
                            # SpawnClones (SkeletonKingGraveyard's row) makes
                            # every child a 1-HP clone: CharacterSpawns.areaSpawn
                            # (CharacterSpawns.java:1386-1431 @
                            # 1f4243c4aec474199ba83edc329b651686c350c6) calls
                            # child.markClone(null) after the deploy setup.
                            self.pending_spawns.append(
                                (when, side, child, px, py,
                                 level, 0, None, None, False,
                                 bool(spell.get("spawn_clones"))))
        self.pending_spells = remaining

    def _spell_spawn_point(self, x, y, inner, outer):
        """A deterministic point in the ring ``inner..outer`` around a spell's centre."""
        if outer <= 0:
            return x, y
        inner = max(0, min(inner, outer))
        radius = inner + self.random.next(outer - inner) if outer > inner else outer
        angle = math.radians(self.random.next(3600) / 10.0)
        px = int(x + radius * math.cos(angle))
        py = int(y + radius * math.sin(angle))
        # CharacterSpawns.spawnPoint (CharacterSpawns.java:1440-1455 @
        # 1f4243c4aec474199ba83edc329b651686c350c6) relocates an area effect's
        # spawn point off the water and 250 inside the arena. Real game: a
        # Graveyard over the river raises its skeletons on the banks only
        # (docs/FUZZ.md F5).
        packed = relocate_position(WIDTH, HEIGHT, px, py, -1, self.grid.water)
        return packed & 0xFFFF, packed >> 16

    # -- persistent area spells -------------------------------------------------

    def _tick_bolt_areas(self):
        """One update of each HitBiggestTargets area effect (Lightning).

        Ported from crforge AreaEffectEntity.postHook / filterHitDue / filterHits
        (AreaEffectEntity.java:532-600, 619-627, 700-760 @ 1f4243c4): the area
        is admitted at the cleanup of the tick it is made on, so its first
        update is the next tick, at elapsed 0. It hits on the update whose
        start falls on HitSpeedOffset and every HitSpeed after, while its
        countdown has not gone below 0 (500, 1000 and 1500 ms: three hits). A
        hit lists the enemies in its circle (a building by its square, others
        by centre within radius + collision radius), nearest first, then the
        most hit points and shield first (stable), and takes the first one not
        struck before (OneHitPerTarget, MaximumTargets 1); it drops the row's
        projectile on it from its own point, which flies from the next tick
        (admitted at the closing cleanup) and lands at once: LighningSpell, 413
        base -> 1057 at level 11, -75% to a crown tower (265), and a ZapFreeze
        stun of 500 ms, which resets an Inferno's ramp. Real game: Lightning
        strikes the 3 highest-HP enemies in its radius, 0.5 s apart, 1057 each,
        stunning them (CR wiki).
        """
        live = []
        for area in self.bolt_areas:
            row = area["row"]
            # The creation tick is not an update; the next one starts at 0.
            step = self.tick - area["born"] - 1
            if step < 0:
                live.append(area)
                continue
            start = step * TICK_MS
            offset = row["hit_speed_offset"] // TICK_MS
            every = row["hit_speed"] // TICK_MS
            if step == offset or (every >= 1 and step > offset and (step - offset) % every == 0):
                self._bolt_area_hit(area)
            if start + TICK_MS <= row["life"]:
                live.append(area)
        self.bolt_areas = live

    def _bolt_area_hit(self, area):
        row = area["row"]
        side = area["side"]
        x = area["x"]
        y = area["y"]
        listed = []
        for unit in self.units:
            if unit.side == side or unit.dead or unit.removed or unit.hp is None:
                continue
            entity = unit.entity
            if has_flag(entity, "UNTARGETABLE") or has_flag(entity, "HIDDEN"):
                continue
            if not within_circle_shape(entity, x, y, row["radius"]):
                continue
            listed.append(unit)
        listed.sort(key=lambda u: guarded_sum_of_squares(u.entity.x - x, u.entity.y - y))
        listed.sort(key=lambda u: -(u.hp.hit_points + u.hp.shield))
        for unit in listed:
            if unit.id in area["struck"]:
                continue
            area["struck"].add(unit.id)
            bolt = Projectile(self._new_id(), area["owner"], row["projectile"],
                              unit.entity.x, unit.entity.y, unit.entity.x, unit.entity.y,
                              target=unit.view, level=area["level"], rarity=area["rarity"])
            bolt.homing = False
            bolt.side = side
            bolt.delay_ms = TICK_MS
            self.projectiles.append(bolt)
            break

    def _tick_zones(self):
        if self.pending_area_objects:
            waiting = []
            for entry in self.pending_area_objects:
                if entry[2] < self.tick:
                    self._spawn_area_object(entry[0], entry[1])
                else:
                    waiting.append(entry)
            self.pending_area_objects = waiting
        if self.bolt_areas:
            self._tick_bolt_areas()
        if not self.zones:
            return
        now = self.time_ms
        live = []
        for zone in self.zones:
            if now > max(zone.until_ms, zone.heal_until_ms):
                continue
            follow = getattr(zone, "follow_projectile", None)
            if follow is not None:
                zone.x, zone.y = follow.x, follow.y
                if follow.dead:
                    zone.follow_projectile = None
            zone.tick(self, now)
            live.append(zone)
        self.zones = live

    def _zone_targets(self, zone):
        """The live units a zone reaches, by side and the row's hit filters."""
        found = []
        for unit in self.units:
            if unit.dead or unit.removed:
                continue
            if zone.only_own:
                if unit.side != zone.side or unit.kind != "troop":
                    continue
            elif unit.side == zone.side:
                continue
            if unit.entity.air and not zone.hits_air:
                continue
            if not unit.entity.air and not zone.hits_ground:
                continue
            if not within_circle_shape(unit.entity, zone.x, zone.y, zone.radius):
                continue
            found.append(unit)
        return found

    def _zone_damage_tick(self, zone):
        if zone.damage <= 0:
            return
        outcome = self.deal_area_damage(
            zone.attacker, zone.x, zone.y, zone.radius, zone.damage,
            zone.tower_damage, self._new_id(), zone.hits_air, zone.hits_ground,
            reaches_hidden=zone.affects_hidden)
        # Earthquake's building share is not part of the area's common number:
        # every victim takes the base tick, a building then takes the rest of
        # the 350%. The extra is a second arrival so the common pass stays the
        # one place that filters and applies the crown-tower share.
        if zone.building_percent and outcome is not None:
            building_damage = zone.damage * zone.building_percent // 100
            extra = building_damage - zone.damage
            if extra > 0:
                for victim in outcome.victims:
                    unit = self.view_unit(victim)
                    if (unit is None or unit.dead or not unit.entity.building
                            or unit.entity.crown_tower):
                        continue
                    result = DamageApplication.damage(
                        unit.hp, extra, 0, 0, 0,
                        UnitDamageQueries(unit, zone.attacker, self._new_id(),
                                          passes_hidden=zone.affects_hidden))
                    if result.died:
                        self.on_death(unit)
        # The buff rides the same cadence as the tick, so Poison's 1000 ms slow
        # is refreshed every time it deals its 1 second of damage.
        if zone.speed_multiplier == 1.0 and zone.hit_speed_multiplier == 1.0:
            return
        until = self.time_ms + zone.buff_time
        for unit in self._zone_targets(zone):
            unit.apply_status(zone.buff_name, until, zone.speed_multiplier,
                              zone.hit_speed_multiplier,
                              stacking=zone.enable_stacking,
                              source=zone.source_key)

    def _zone_buff_tick(self, zone):
        """Rage refreshes its buff on its own cadence and deals no damage."""
        if zone.speed_multiplier == 1.0 and zone.hit_speed_multiplier == 1.0:
            return
        until = self.time_ms + zone.buff_time
        for unit in self._zone_targets(zone):
            unit.apply_status(zone.buff_name, until, zone.speed_multiplier,
                              zone.hit_speed_multiplier,
                              stacking=zone.enable_stacking,
                              source=zone.source_key)

    def _reflect(self, unit, attacker):
        """A hit on a reflecting unit (the Electro Giant) strikes back.

        Ported from crforge HitQueue.reflect / reflectHit / reflectedHitNow
        (core/src/main/java/org/crforge/core/battle/unit/HitQueue.java:656-790
        @ 1f4243c4aec474199ba83edc329b651686c350c6): nothing while the unit is
        stunned or without an attacking unit; the one struck must be of the
        other side, touchable, and stand strictly inside ReflectedAttackRadius
        plus both collision radii. It takes the ReflectedAttackBuff (ZapFreeze,
        a stun) for ReflectedAttackBuffDuration on every reflected hit, and the
        reflected damage once per attack of the one struck (its attack count),
        ReflectAttackCrownTowerDamage against a crown tower, at the unit's level.
        The damage is queued and dealt at the tick's drain after the hits
        before it.

        Real game (Electro Giant card page, level 11): Reflection 192 damage,
        97 to towers, Stun Duration 0.5 s.
        """
        if attacker is None or attacker.dead or attacker.removed:
            return
        if unit.stun_until_ms > self.time_ms:
            return
        if attacker.side == unit.side or untouchable(attacker.entity, True):
            return
        data = CARDS.get(unit.card) or ALL_CARDS.get(unit.row) or {}
        reach = ((data.get("reflected_attack_radius") or 0) + unit.entity.collision_radius
                 + attacker.entity.collision_radius)
        dx = unit.entity.x - attacker.entity.x
        dy = unit.entity.y - attacker.entity.y
        if (dx * dx + dy * dy) & 0xFFFFFFFF >= (reach * reach) & 0xFFFFFFFF:
            return
        stun_ms = data.get("reflected_attack_buff_duration") or 0
        if stun_ms > 0:
            attacker.stun_until_ms = max(attacker.stun_until_ms, self.time_ms + stun_ms)
        if attacker.hp is None:
            return
        keys = getattr(unit, "reflected_keys", None)
        if keys is None:
            keys = unit.reflected_keys = set()
        key = (attacker.attack_count, attacker.id)
        if key in keys:
            return
        keys.add(key)
        if attacker.kind in ("king", "princess"):
            base = data.get("reflect_attack_crown_tower_damage") or 0
        else:
            base = data.get("reflected_attack_damage") or 0
        damage = _stat(base, unit.level, _rarity(unit.row), 1)
        self.pending_reflects.append((unit, attacker, damage))

    def _drain_reflects(self):
        """Deals the queued reflected hits, the reflecting unit as attacker."""
        pending, self.pending_reflects = self.pending_reflects, []
        for unit, struck, damage in pending:
            if struck.dead or struck.removed or struck.hp is None:
                continue
            result = DamageApplication.damage(
                struck.hp, damage, 0, 0, 0,
                UnitDamageQueries(struck, unit, self._new_id()))
            if result.died:
                self.on_death(struck)

    def _heal_on_hit(self, unit):
        """The area effect a unit's direct hit makes where the unit stands.

        Ported from crforge WorldEntity.directHitDealt (WorldEntity.java:797-803),
        BattleWorld.areaEffectOnHit (BattleWorld.java:1161-1179) and the filter
        form's buff application (AreaEffectEntity.java:863-884) @
        1f4243c4aec474199ba83edc329b651686c350c6: the hit creates the row's
        AreaEffectOnHit at the attacker's point, for its side and level, and the
        effect's buff heals the own troops in its radius. The object is admitted
        at the tick's closing cleanup, so it first updates on the next tick; the
        zone's clock therefore starts one tick ahead of the hit.

        BattleHealerHeal publishes radius 4000, BuffTime 1000 and BattleHealerAll
        at 48 heal per second with a 250 ms hit frequency, so the buff heals four
        times for `heal_per_second * 250 / 1000` each, capped at max HP by
        allowed_over_heal_perc 0. A clone takes no heal buff (AreaEffectEntity
        .buffReaches). The BuffInstance cadence is the same one Zone already
        implements for the Heal spell, so the effect is a Zone rather than a
        second heal model.
        """
        row = unit.heal_on_hit_row
        if not row:
            return
        self.zones.append(Zone(
            unit.side, unit.heal_on_hit, unit.entity.x, unit.entity.y, row,
            unit.level, _rarity(unit.heal_on_hit), unit, self.time_ms + TICK_MS))

    def _zone_heal_tick(self, zone):
        """One heal of a zone's heal over time, on its buff's hit frequency.

        The targets are the row's own troops (friendly_troop_no_buildings), and
        a clone is refused a heal buff whose HealPerSecond is 1 or more
        (crforge AreaEffectEntity.java:379-392 @
        1f4243c4aec474199ba83edc329b651686c350c6).
        """
        if zone.heal <= 0:
            return
        targets = zone.fixed_targets if zone.fixed_targets is not None             else self._zone_targets(zone)
        for unit in targets:
            if unit.dead or unit.removed:
                continue
            if unit.is_clone:
                continue
            # A row's IgnoreBuff refuses the buff: the Battle Healer takes
            # neither BattleHealerAll nor BattleHealerSpawnBuff from any healer.
            if unit.ignore_buffs and zone.buff_name in unit.ignore_buffs:
                continue
            unit.take_heal(zone.heal, zone.over_heal)

    def _mark_clone(self, unit, original=None):
        """Turns ``unit`` into a clone: 1 hit point, no shield, both clone flags.

        Ported from crforge CharacterEntity.markClone
        (core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:
        1117-1149 @ 1f4243c4aec474199ba83edc329b651686c350c6): the unit flag
        and the view flag are set together, the hit points become 1 of 1 and
        the shield is dropped. A row without hit points keeps none: only its
        marks are set, and what it spawns as a clone is a clone too.

        Shield (CLONE_PRESERVE_SHIELD, true in the standard game,
        CharacterEntity.java:1035,1139-1149): a clone of an original whose
        shield is already broken gets shield 0 (its maximum 1 when the row has
        a shield); otherwise a clone whose row carries a shield keeps a shield
        of 1 of 1. The real game agrees: the Clone card page lists "Clone Shield
        Hitpoints 1" (real_game_stats.json, Clone).
        """
        unit.is_clone = True
        unit.entity.clone = True
        if unit.hp is None:
            return
        unit.hp.hit_points = 1
        unit.hp.maximum = 1
        unit.hp.team_pools = [1, 1]
        original_hp = getattr(original, "hp", None) if original is not None else None
        if original_hp is not None and original_hp.shield == 0:
            unit.hp.shield = 0
            unit.hp.shield_maximum = 1 if unit.hp.shield_maximum > 0 else 0
        else:
            kept = unit.hp.shield != 0
            unit.hp.shield = 1 if kept else 0
            unit.hp.shield_maximum = 1 if kept else 0
        unit.hp.decay_step = 0
        unit.hp.decay_carry = 0

    def _clone_zone(self, side, x, y, spell, level, rarity):
        """Makes one clone of every live own troop in the Clone's circle.

        Ported from crforge CharacterSpawns.makeClone and CharacterEntity.markClone
        (core/src/main/java/org/crforge/core/battle/unit/, commit
        1f4243c4aec474199ba83edc329b651686c350c6): a clone copies its
        original's row and point, carries the Clone spell's level, and has 1 hit
        point and no shield. It is itself a clone, so a later Clone passes it.
        A row marked IgnoreClone is passed by (CharacterEntity.mayBeCloned,
        CharacterEntity.java:1204-1213; AreaEffectEntity.onHitFilter,
        AreaEffectEntity.java:1155-1174), and a champion keeps its champion row
        and its ability charge (CharacterEntity.java:1104-1107), as the row
        override below rebuilds the hero form.
        """
        radius = spell.get("radius", 0) or 0
        clones = []
        for unit in list(self.units):
            if unit.dead or unit.removed or unit.is_clone:
                continue
            if unit.side != side or unit.kind != "troop":
                continue
            if riders.is_attached(unit):
                # An attached rider is cloned with its host, below.
                continue
            # An evolved body reads its evolved row: nearly all name the plain body as
            # their ClonedVersion, so their clones are not evolved.
            row = ((_evolution.evolved_row(unit.row) if unit.evolved else None)
                   or ALL_CARDS.get(unit.row) or CARDS.get(unit.card) or {})
            if row.get("ignore_clone"):
                continue
            if not within_circle_shape(unit.entity, x, y, radius):
                continue
            # cloneRow(): the unit's own row, or the row its row names as the
            # cloned version (CharacterEntity.java:1264-1267). Passing it as the
            # row override is what keeps a hero's form: Unit.hero_form reads a
            # row override, and the charge belongs to that body.
            clone_row = row.get("cloned_version") or unit.row
            if clone_row not in ALL_CARDS:
                clone_row = unit.row
            clone = self._clone_body(unit, clone_row, side, level)
            clones.append(clone)
            # CharacterSpawns.java:1712-1719: for a unit that carries riders,
            # each rider in its order is cloned the same way and its clone is
            # attached to the unit's clone on the rider's angle. The host's
            # clone never deploys, so it makes no riders of its own.
            carried = [r for r in getattr(unit, "riders", ())
                       if not (r.dead or r.removed)]
            if carried:
                rider_clones = []
                for rider in carried:
                    rider_clone = self._clone_body(rider, rider.row, side, level)
                    rider_clone.rider_share = rider.rider_share
                    rider_clones.append(rider_clone)
                    clones.append(rider_clone)
                riders.attach(clone, rider_clones)
        for clone in clones:
            self._register(clone)
            if clone.evolution is not None:
                clone.evolution.on_spawn(self.evolution, clone)

    def _clone_body(self, unit, clone_row, side, level):
        """One clone of ``unit`` on its point (CharacterSpawns.makeClone)."""
        if unit.evolved and clone_row == unit.row and _evolution.is_evolved_row(clone_row):
            # An evolved body's clone is built from its evolved row, as the original.
            clone = self.evolution.build_unit(unit.row, side, unit.entity.x, unit.entity.y,
                                              level, deploy_ms=0)
        else:
            clone = Unit(self, self._new_id(), side, "troop",
                         unit.entity.x, unit.entity.y, unit.card, level=level,
                         row_override=clone_row, deploy_ms=0)
        self._mark_clone(clone, unit)
        # The clone's form is its original's (CharacterEntity.java:1104-1107):
        # a champion's clone keeps the champion row, any other body is no hero.
        if not unit.hero_form:
            clone.hero_form = False
            clone.ability_charges = 0
        if riders.is_attached(unit):
            # A rider is never a hero body (riders.make_riders), its clone neither.
            clone.hero_form = False
            clone.ability_charges = 0
            riders._ride(clone, True)
        clone.entity.state = S.MOVING
        clone.deploy_countdown = 0
        return clone

    def _zone_pull_tick(self, zone):
        """Tornado drags its victims toward the centre, one pull per tick.

        Ported from crforge BuffPush.push (core/src/main/java/org/crforge/
        core/pathfinding/move/BuffPush.java @
        1f4243c4aec474199ba83edc329b651686c350c6): the radial share is
        AttractPercentage hundredths of a percent of the carrier's configured
        speed, scaled by PushSpeedFactor and weakened by a positive
        PushMassFactor; the vector points from the victim to the centre. The
        pull is direct displacement rather than a route request so the corridor
        logic is untouched. The min/max angles test the travel of a moving area
        effect; this zone does not move, so Tornado's 0/0 window excludes
        nobody (crforge's own static-area note at AreaEffectEntity.pull).
        BuffPush.java:117 @ 1f4243c4aec474199ba83edc329b651686c350c6 sets
        pushStuck to 0 for an air or hovering victim, so only a ground victim
        is clamped off the water; BuffPushTest pins that a flyer crosses.
        """
        for unit in self._zone_targets(zone):
            if (unit.entity.mass <= 0 or unit.entity.building
                    or unit.kind in ("king", "princess")):
                continue
            if unit.entity.state == getattr(S, "JUMPING", None):
                continue
            # BuffPush.java:117: air || hovering clears pushStuck, so a flying
            # or hovering victim may enter the river; the ground victim keeps
            # the port's water clamp because its push stays stuck. The mark is
            # written on every pull, the one on the centre itself included, and
            # the victim's next displacement reads it: its own walk and the crowd
            # pushes of that step are kept off the water too
            # (movement.displacement), not only the pull. Without it a crowd the
            # Tornado packs against a bank spills into the river (docs/FUZZ.md F4).
            row_data = ALL_CARDS.get(unit.row) or CARDS.get(unit.card) or {}
            floats = bool(unit.entity.air) or bool(row_data.get("hovering"))
            unit.movement.push_stuck = 0 if floats else 1
            dx = zone.x - unit.entity.x
            dy = zone.y - unit.entity.y
            distance = isqrt(guarded_sum_of_squares(dx, dy))
            if distance == 0:
                continue
            speed = unit.speed_config.speed
            attract = zone.attract_percentage
            lateral = zone.lateral_push_percentage
            if zone.push_speed_factor >= 1:
                attract = zone.push_speed_factor * attract * speed // 100
                lateral = zone.push_speed_factor * lateral * speed // 100
            if zone.push_mass_factor >= 1:
                weight = min(unit.entity.mass * zone.push_mass_factor, 1000)
                attract -= weight * attract // 1000
                lateral -= weight * lateral // 1000
            radial = attract // 100
            sideways = lateral // 100
            move_x = (radial * dx - sideways * dy) // distance
            move_y = (radial * dy + sideways * dx) // distance
            step = isqrt(guarded_sum_of_squares(move_x, move_y))
            if step <= 0:
                continue
            # Keep the victim on the centre instead of leaping past it: the
            # recorded Tornado battle ends on the centre point, and the port
            # has always stopped the last step there.
            if step > distance:
                move_x = move_x * distance // step
                move_y = move_y * distance // step
            nx, ny = self._inside_arena(unit.entity.x + move_x, unit.entity.y + move_y)
            col = nx // CELL_UNITS
            row = ny // CELL_UNITS
            if floats or not self.grid.water(col, row):
                unit.entity.x = nx
                unit.entity.y = ny

    # Placed building rows whose generated row has not (yet) gained the
    # `is_building` column (the shipped building table lists them).  Membership
    # keeps `kind`/`entity.building` right while the data lands; a row that does
    # publish `is_building` is classified by that column first.
    _BUILDING_FALLBACK = frozenset((
        "Cannon", "FirespiritHut", "GoblinDrill",
        "Tesla", "Xbow", "Mortar", "InfernoTower", "BombTower",
        "BarbarianHut", "GoblinHut", "GoblinHut_Rework", "GoblinPartyHut",
        "GoblinCage", "ElixirCollector", "BarbarianLauncher", "Tombstone",
    ))

    def _spawn(self, side, card, x, y, level=None, wait_ms=0, deploy_ms=None,
               fly_from=None, spawn_immune=False):
        """Makes one card's bodies at a point.

        ``spawn_immune`` marks every body this call makes as a death spawn's
        first-tick-immune child (BattleWorld.DEATH_SPAWN_IMMUNE_FIRST_TICK @
        1f4243c4aec474199ba83edc329b651686c350c6).
        """
        if ((card in _evolution.EVOLVED_BODY_ROWS and self.evolution.owns(card))
                or (card not in ALL_CARDS and card not in CARDS and card not in SPELL_CARDS
                    and card not in ALL_PROJECTILES and card not in PROJECTILES
                    and self.evolution.owns_ext(card))):
            # An evolved body (Knight_EV1, Cannon_EV1, ...): the runtime builds it
            # from its evolved row and calls its evolution's on_deploy.
            self.evolution.spawn_unit(side, card, x, y, level=level, wait_ms=wait_ms,
                                      deploy_ms=deploy_ms, fly_from=fly_from,
                                      spawn_immune=spawn_immune)
            return
        is_spell = card in SPELL_CARDS or card in ("FireballSpell", "LogProjectileRolling")
        spell = ALL_SPELLS.get(card, {}) if is_spell else {}
        if is_spell and (card in ("FireballSpell", "LogProjectileRolling") or spell.get("projectile")):
            # The casting side's King Tower is the spell's source (crforge
            # BattleWorld.castProjectiles). A play after that king has fallen
            # (a replay stepped with continue_after_end) kept a None owner,
            # and the area impact crashed reading owner.target; the fallen
            # king still answers for its side.
            king = self.find_king(side) or self._kings[side]
            start_x = king.entity.x if king else (9000 if side == 0 else 9000)
            start_y = king.entity.y if king else (3000 if side == 0 else 29000)
            if card in DROPPED_SPELL_DELAY_MS:
                # Dropped onto its own point (see DROPPED_SPELL_DELAY_MS).
                start_x, start_y = x, y
            projectile_name = spell.get("projectile") or card
            hero = self._hero_key(card, side) if self.heroes else None
            if hero in HERO_CARD_PROJECTILES:
                # SPELL_HERO.BarbLog_hero throws BarbLogHeroProjectile. The plain
                # card casts its throw's roll (BarbLogProjectileRolling) at once;
                # the hero card casts its own throw's roll the same way, the
                # throw row's SpawnProjectile BarbLogHeroProjectileRolling, which
                # leaves BarbLogBarbarianHero at its end instead of a Barbarian.
                throw = ALL_PROJECTILES.get(HERO_CARD_PROJECTILES[hero]) or {}
                projectile_name = throw.get("spawn_projectile") or projectile_name
            waves = spell.get("waves", 1) or 1
            row = ALL_PROJECTILES.get(projectile_name, {})
            # The play's level (a Mirror's repeat carries its item's), else the
            # card's own.
            spell_level = level if level is not None else self._level(side, card)
            spell_rarity = _rarity(card)
            base = spell.get("damage")
            if base is None:
                base = row.get("damage", 0)
            spell_damage = _stat(base, spell_level, spell_rarity,
                                 row.get("damage_mode", 1) or 1)
            # Arrows is a spell whose projectile row is a chain: castProjectiles
            # (core/src/main/java/org/crforge/core/battle/unit/BattleWorld.java:
            # 1985-2094 @ 1f4243c4aec474199ba83edc329b651686c350c6) places the
            # first arrow of every wave on the placed point plus the chain's
            # jitter - six tenths of the projectile's radius, turned by a battle
            # random - and the further arrows of the wave on the ring of the
            # spell's radius less that jitter. crforge casts MultipleProjectiles
            # arrows a wave (Arrows: ten, ProjectileChain's "wave of ten"): the
            # first on the placed point, the rest on that ring at
            # 360 / (count - 1) degrees apart. Each lands on its RING point
            # (ProjectileFlight.java:501-506); the jitter, kept within nine
            # tenths of the spell radius, only bends its flight. A wave shares
            # the chain circle (placed point, spell Radius 3500) and its hit
            # ids, so a victim is hit at most once a wave. ArrowsSpell's own
            # Radius (1400) is each arrow's impact circle.
            arrow_chain = projectile_name == "ArrowsSpell"
            arrow_jitter = (row.get("radius", 0) or 0) * 60 // 100
            per_wave = ARROWS_PER_WAVE if arrow_chain else 1
            chain_radius = spell.get("radius") or 0
            ring_radius = chain_radius - arrow_jitter
            r90 = chain_radius * 90 // 100
            step_ring = 360 // (per_wave - 1) if per_wave > 1 else 0
            chain = None
            for wave, arrow in [(w, i) for w in range(waves) for i in range(per_wave)]:
                target_x, target_y = x, y
                ring_x, ring_y = x, y
                if arrow_chain:
                    if arrow == 0:
                        chain = (x, y, chain_radius, [])
                    if arrow:
                        vec = [ring_radius, 0]
                        rotate1024(vec, step_ring * (arrow - 1))
                        ring_x, ring_y = x + vec[0], y + vec[1]
                    jitter = [0, arrow_jitter]
                    rotate1024(jitter, self.random.next(359))
                    jitter[0] += ring_x - x
                    jitter[1] += ring_y - y
                    if guarded_sum_of_squares(jitter[0], jitter[1]) > r90 * r90:
                        normalize(jitter, r90)
                    target_x = x + jitter[0]
                    target_y = y + jitter[1]
                projectile = Projectile(self.new_projectile_id(), king, projectile_name,
                                        start_x, start_y, target_x, target_y,
                                        level=spell_level, rarity=spell_rarity)
                projectile.homing = False
                projectile.cast = True
                # A dropped spell waits out its deploy where it will land.
                projectile.delay_ms = DROPPED_SPELL_DELAY_MS.get(card, 0)
                if arrow_chain:
                    projectile.arrow_chain = chain
                    projectile.ring_point = (ring_x, ring_y)
                # The card's own level and rarity scale its row whether the
                # number lives on the spell row or on the projectile row. The
                # deck's FireballSpell and LogProjectileRolling have no SPELLS
                # row, so this used to leave Projectile.__init__'s king level
                # as their damage.
                projectile.damage = spell_damage
                if spell.get("crown_tower_damage_percent") is not None:
                    projectile.crown_percent = spell["crown_tower_damage_percent"]
                if spell.get("radius") is not None and not arrow_chain:
                    projectile.radius = spell["radius"]
                if spell.get("speed") is not None:
                    projectile.speed = spell["speed"]
                if spell.get("rolling") or card == "LogProjectileRolling":
                    # The Log is dropped where it was cast and rolls straight up
                    # its lane, not from the king to the aim point. Its travel is
                    # the row's range; the slope is the arena's length axis.
                    projectile.rolling = True
                    direction = 1 if side == 0 else -1
                    travel = projectile.range or 10100
                    projectile.x = x
                    projectile.y = y
                    projectile.target_x = x
                    projectile.target_y = y + direction * travel
                # A spell projectile's impact can name children (crforge
                # ProjectileFlight.impact -> CharacterSpawns.impactSpawn). Keep
                # the card, side and level that made it so _impact can spawn them.
                projectile.spell_card = card
                projectile.spell_level = spell_level
                projectile.side = side
                self.projectiles.append(projectile)
            if self._evo_on:
                # An evolved projectile-spell play's cast (Evo Goblin Barrel):
                # its evolution's on_cast sees the projectiles in this tick.
                self.evolution.cast_made(side, card, x, y,
                                         self.projectiles[-(waves * per_wave):])
            return
        row_override = None
        if self.heroes:
            # A declared hero card plays its hero body (HERO_CARDS: Knight ->
            # KnightHero); the group and spell heroes are made above (the
            # children loop, the hero projectile). The hero barrel's barbarian
            # is named by the roll's spawn and is its own hero row.
            hero = self._hero_key(card, side)
            if hero is not None and hero not in HERO_GROUP_CARDS                     and hero not in HERO_CARD_PROJECTILES:
                row_override = HERO_CARDS[hero]
            elif card in _HERO_IMPACT_BODIES:
                row_override = card
        # crforge CardRecords.listed reads a hero card's SummonCharactersList, and
        # CardPlacement.java:183-231 places each listed character in list order, at
        # its own listed offset, after the card's groups.
        # data/tables/csv_logic__characters__hero_form__tombstone_hero_spell.toml
        # lists Tombstone_hero as the untargetable visual dummy, the hero building
        # and the passive monster, all at offset (0, 0); the recording shows them
        # as three consecutive ids made on the play tick. It is the only shipped
        # hero form whose spell names more than one character, so every other hero
        # still makes one body.
        hero_children = (("TombstoneHero_visual_dummy", "TombstoneHero",
                          "TombstoneHero_Monster_Passive")
                         if row_override == "TombstoneHero" else ())
        for child in hero_children:
            # The real hero keeps the played card as its card, as every single-body
            # hero does; the dummy and the monster are their own rows. This keeps
            # the card identity a play made (the spawn-speed audit reads it) while
            # unit.row names the body the recording shows. Only the hero keeps the
            # single-body path's "building" kind: the dummy and the monster are
            # untargetable scenery and must not reserve the deploy area the way a
            # real building does (the recording still places cards on their tile),
            # though the dummy's row still makes entity.building true.
            unit = Unit(
                self, self._new_id(), side,
                "building" if child == row_override else "troop",
                x, y, card if child == row_override else child,
                level=level if level is not None else self._level(side, card),
                row_override=child, wait_ms=wait_ms, deploy_ms=deploy_ms)
            if spawn_immune:
                # The same first-tick immunity as the single-body path below:
                # crforge's startSpawnImmunity is one setter for every child
                # (CharacterEntity.java:1024-1027), so the split bodies keep it
                # for the same span (+2 ticks of deadline, cleared by the cleanup
                # after the first tick).
                unit.spawn_immune = True
                unit.spawn_immune_until_ms = self.time_ms + 2 * TICK_MS
            self._register(unit)
            if child == row_override:
                tomb = unit
        if hero_children:
            from . import hero_abilities_more
            hero_abilities_more.tomb_placed(self, tomb, unit)
            return
        body_row = row_override or resolve_card_row(card)
        body_data = ALL_CARDS.get(body_row) or {}
        card_data = ALL_CARDS.get(card) if isinstance(card, str) else {}
        # The body row decides: the Goblin Drill card's name is also its
        # surfaced building's row, but the card makes the tunnelling dig
        # (GoblinDrillDig), a character that morphs into the building.
        building = (bool(body_data.get("is_building"))
                    or (not body_data and bool((card_data or {}).get("is_building")))
                    or body_row in self._BUILDING_FALLBACK
                    or (body_row == card and card in self._BUILDING_FALLBACK))
        # A SpawnAttach row's riders are made before it, so they take the lower
        # ids (crforge CharacterSpawns.attachRiders in a card play); a body that
        # waits its turn makes them when its wait runs out (_tick_unit).
        play_level = level if level is not None else self._level(side, card)
        rider_spec = riders.rider_spec(body_row)
        made_riders = (riders.make_riders(self, side, body_row, x, y, play_level, deploy_ms)
                       if rider_spec is not None and wait_ms <= 0 else [])
        unit = Unit(self, self._new_id(), side,
                    "building" if building else "troop",
                    x, y, card, level=play_level,
                    row_override=row_override, wait_ms=wait_ms, deploy_ms=deploy_ms)
        tunnelled = self._tunnel_from_king(unit, side, x, y)
        if fly_from is not None:
            # crforge CharacterEntity.flyBackFrom: the child is made on the dying
            # object and rides its own push budget to the ring point, 250 units a
            # tick, blocked for the ticks that flight takes.
            from_x, from_y = fly_from
            unit.entity.prev_x = from_x
            unit.entity.prev_y = from_y
            unit.entity.x = from_x
            unit.entity.y = from_y
            unit.movement.target_x = x
            unit.movement.target_y = y
            squared = guarded_sum_of_squares(x - from_x, y - from_y)
            unit.movement.block_countdown = isqrt(squared) // 250
            unit.movement.pushback_budget = 250
        if spawn_immune:
            # BattleWorld.DEATH_SPAWN_IMMUNE_FIRST_TICK (BattleWorld.java:242,
            # CharacterSpawns.java:805-807): the child refuses damage on the tick
            # it is made. The deadline covers that tick (the tick a caller sees
            # the body on) and the cleanup after it clears the flag, so the
            # immunity lasts one tick and is never permanent.
            unit.spawn_immune = True
            unit.spawn_immune_until_ms = self.time_ms + 2 * TICK_MS
        self._register(unit)
        if body_data.get("spawn_area_object"):
            # Made now, it is admitted at the closing cleanup and hits on its
            # first update, the next tick (crforge AreaEffectEntity).
            self.pending_area_objects.append((unit, body_data, self.tick))
        if made_riders:
            riders.attach(unit, made_riders)
        elif rider_spec is not None and wait_ms > 0:
            unit.riders_pending = True
        if tunnelled:
            self._start_tunnel(unit)

    def _tunnel_from_king(self, unit, side, x, y):
        """A tunnelling unit starts at its own king and travels underground to the
        point the card was played at before it surfaces. True when it tunnels."""
        if not unit.underground:
            return False
        own_king = self.find_king(side)
        if own_king is not None:
            unit.entity.x = own_king.entity.x
            unit.entity.y = own_king.entity.y
        unit.movement.explicit_x = x
        unit.movement.explicit_y = y
        return True

    def _start_tunnel(self, unit):
        # crforge Standard1v1Battle.tunnel adds the character with
        # addRegistered and starts it, so its registration visit runs on the
        # play tick in addition to the tick's normal entity visit. That is
        # the recorded first position (9197, 4276), one full budget past the
        # first visit's (9205, 3616).
        reference = None
        if unit.target.reference is not None:
            reference = ReferencePoint(unit.target.last_reference_x,
                                       unit.target.last_reference_y)
        unit.chain = MovementChain(
            unit.movement, unit.entity, self.grid, unit.movement_config,
            self.movement_globals, reference, [], unit.movement_queries,
            neighbours=BattleNeighbours(self), with_markers=False)
        unit.chain.with_requests(UnitMovementRequests(unit))
        MovementVisit.movement_visit(unit.movement, unit.entity, None,
                                     unit.movement_config, None,
                                     unit.movement_queries, False, unit.chain)

    def _tick_decay(self):
        if _c_units_undecayed is not None and _c_units_undecayed(self.units):
            return
        for unit in self.units:
            if unit.hp is None or unit.dead:
                continue
            entity = unit.entity
            if entity.flags & entity.flag_bits.dashing != 0:
                entity.pending_flags &= ~getattr(entity.flag_bits, "dashing", 0)

    def _cleanup(self):
        if _c_units_settled is not None and _c_units_settled(self.units):
            return
        for unit in self.units:
            # A death spawn's first-tick immunity lasts exactly the tick the body
            # is made; the next tick's cleanup clears it.
            if (getattr(unit, "spawn_immune", False)
                    and self.time_ms + TICK_MS >= unit.spawn_immune_until_ms):
                unit.spawn_immune = False
        for unit in list(self.units):
            if unit.dead or unit.entity.state in (S.DEPLOYING, S.WAITING_TO_DEPLOY):
                continue
            if unit.hp is not None and unit.hp.hit_points <= 0:
                self.on_death(unit)
            elif self._is_dead_token(unit):
                self.on_death(unit)
        for unit in self.units:
            if unit.dead and not unit.removed:
                self._retire(unit)
        self.units = [u for u in self.units if not u.removed]

    def _retire(self, unit):
        """Takes a dead unit off the roster's views and every selection chain."""
        unit.removed = True
        self.roster_version += 1
        unit.entity.alive = False
        self.views.pop(id(unit.entity), None)
        for chain in self._all_chains():
            chain.unregister(unit.entity)

    def crowns(self, side):
        """Crowns this side has taken: enemy princess towers destroyed."""
        return self.crowns_lost[1 - side]

    def crowns_equal(self):
        return self.crowns(0) == self.crowns(1)

    def lowest_tower(self):
        values = []
        for unit in self.units:
            if unit.kind in ("king", "princess") and unit.hp is not None:
                values.append(unit.hp.hit_points)
        return min(values) if values else 0

    @staticmethod
    def drain_step(lowest):
        if lowest < 21:
            return 1
        if lowest < 200:
            return 10
        if lowest < 500:
            return 20
        return 40 if lowest < 1000 else 50

    def _side_lowest_tower(self, side):
        """The lowest hit points of a side's standing towers (0 when none stand)."""
        values = [u.hp.hit_points for u in self.units
                  if u.side == side and u.kind in ("king", "princess") and u.hp
                  and not u.dead]
        return min(values) if values else 0

    def _tiebreaker_drain(self):
        # One drain step lands on every tower of both sides at once, and the
        # decision is taken only after the whole drain, so neither side is
        # drained "first". The tiebreaker is then decided as crforge's
        # LadderMatch.tiebreakStep (LadderMatch.java:618-640, drain 703-713,
        # lowestTied 745-747 @ 1f4243c4) decides it: once a tower is down
        # (lowest < 1) or both sides' lowest towers are equal, the match ends
        # by crowns, a draw (None) when they are equal. Real game: the side
        # whose weakest tower has the least HP loses; identical lowest towers
        # are a draw (CR wiki "Tiebreaker"). The port drained on until both
        # kings fell, so equal lowest towers with different other towers went
        # to whichever side kept more princesses.
        step = self.drain_step(self.lowest_tower())
        felled = []
        for unit in self.units:
            if unit.kind in ("king", "princess") and unit.hp and not unit.dead:
                unit.hp.hit_points = max(0, unit.hp.hit_points - step)
                if unit.hp.hit_points == 0:
                    felled.append(unit)
        for unit in felled:
            if not unit.dead:
                self.on_death(unit)
        if felled or self._side_lowest_tower(0) == self._side_lowest_tower(1):
            self.game_over = True
            c0, c1 = self.crowns(0), self.crowns(1)
            self.winner = None if c0 == c1 else (0 if c0 > c1 else 1)

    def _check_win(self):
        if _c_undecided is not None and _c_undecided(self):
            return
        c0 = self.crowns(0)
        c1 = self.crowns(1)
        # LadderMatch.decided() (LadderMatch.java:964-975) is true once either
        # king is dead; the match then ends with the winner by crowns
        # (end(): taken0 < taken1 ? 1 : taken0 > taken1 ? 0 : -1), unless the
        # crowns are equal (tiebreakerArmed). A fallen king gives the other side
        # 3 crowns, so one dead king is always a win for the other side. Both
        # kings falling on the same tick is 3-3: crforge runs its tiebreaker,
        # whose first drain step sees a tower below 1 and sets tiebreakDone, and
        # the match ends with equal crowns, winner -1: a draw, None here. (The
        # tiebreaker's clearing steps before that drain are not modelled, so
        # the end comes on the tick of the falls.) The port awarded side 1
        # because it checked side 0's king first.
        fallen = []
        for side in range(2):
            king = self.find_king(side)
            fallen.append(king is None or king.dead
                          or bool(king.hp and king.hp.hit_points < 1))
        if any(fallen):
            self.game_over = True
            if all(fallen):
                # crforge's crowns read the kings themselves: both dead is 3-3.
                self.winner = None
            else:
                # One fallen king: the other side wins (crforge's crowns give
                # it 3), whatever crowns_lost a caller has left behind.
                self.winner = 1 - fallen.index(True)
            return
        if c0 >= 3:
            self.game_over = True
            self.winner = 0
            return
        if c1 >= 3:
            self.game_over = True
            self.winner = 1
            return
        # 180s: unequal crowns end the match. Equal crowns enter overtime, which is
        # played to 300s. At 300s, equal crowns start the tiebreaker's drain rather
        # than ending the match on the clock.
        if self.time_ms >= 180000 and not self.crowns_equal():
            self.game_over = True
            self.winner = 0 if c0 > c1 else 1
            return
        if self.time_ms >= 300000:
            if not self.crowns_equal():
                self.game_over = True
                self.winner = 0 if c0 > c1 else 1
                return
            self.tiebreaker = True
            self.damage_held = True
            self.attack_timers_held = True
        if self.tiebreaker and not self.game_over:
            # A decided tiebreaker never drains again (continue_after_end keeps
            # the towers frozen, as crforge's ended match refuses every hit).
            self._tiebreaker_drain()


class BattleAreaQueries(AreaQueries):
    def __init__(self, battle, attacker, reflectable=False, reaches_hidden=False):
        self.battle = battle
        self.attacker = attacker
        # An area effect whose row sets AffectsHidden (Earthquake, Freeze)
        # reaches a hidden victim (WorldEntity.passedBy(reachesHidden)).
        self.reaches_hidden = reaches_hidden
        self.reflectable = reflectable

    def untouchable(self, victim):
        # A projectile's area passes a hidden victim by as it collects its
        # victims: crforge's caller answers passedByAreaCollection()
        # (WorldEntity.java:1399-1433, ProjectileFlight.java:665-677 @
        # 1f4243c4aec474199ba83edc329b651686c350c6), whose hidden test is
        # passedBy(false). The port answered False for every victim, so Fireball
        # (688) and Zap (192) damaged a hidden Knight; the rolling Log already
        # spared it in _tick_rolling.
        # It also passes an untouchable victim by (tunnelling, riding, under a
        # dash immunity): WorldEntity.passedBy reads untouchable(true).
        unit = self.battle.view_unit(victim)
        return unit is not None and ((not self.reaches_hidden and has_flag(unit.entity, "HIDDEN"))
                                     or untouchable(unit.entity, True))

    def damage(self, victim, damage, hit_id):
        unit = self.battle.view_unit(victim)
        if unit is None or unit.dead:
            return
        queries = UnitDamageQueries(unit, self.attacker, hit_id, self.reflectable,
                                    passes_hidden=self.reaches_hidden)
        result = DamageApplication.damage(unit.hp, damage, 0, 0, 0, queries)
        if result.died:
            self.battle.on_death(unit)

    def push(self, victim, x, y, distance):
        return False


class BattleValidatorQueries(ValidatorQueries):
    """The validator's questions about a target that only the battle can answer.

    Ported from crforge core/src/main/java/org/crforge/core/battle/unit/
    BattleValidatorQueries.java @ 1f4243c4aec474199ba83edc329b651686c350c6: the
    lethal test the pending-damage rule asks, the dash test that keeps a target
    about to dodge, and the row's full hit points for a healing target. Every
    other question keeps the standard one-against-one answer.
    """

    def __init__(self, battle):
        self.battle = battle

    def _unit(self, target):
        return self.battle.view_unit(target)

    def pending_damage_accepted(self, target, amount):
        """The lethal test (:48-75): a shield or dash immunity spares the target;
        otherwise the damage on its way must reach the hit points left."""
        unit = self._unit(target)
        if unit is None or unit.hp is None:
            return False
        if unit.hp.shield > 0:
            return False
        if untouchable(unit.entity, True) or (unit.entity.flags & unit.entity.flag_bits.untargetable != 0):
            return False
        return max(amount, 1) >= unit.hp.hit_points

    def committed_damage(self, target, key):
        """The target row's full hit points at its level (:123-134). The port
        already keeps that maximum on its HitPoints object, so the packed-level
        key is not re-derived here."""
        unit = self._unit(target)
        if unit is not None and unit.hp is not None:
            return unit.hp.maximum
        return target.hit_points

    def pending_damage_is_recent(self, target, duration):
        """The dash test (:77-90): the target's targeting slot is on, its
        wind-up is running, its row is immune while dashing, and the wind-up
        ends no later than the damage lands."""
        unit = self._unit(target)
        if unit is None or unit.target is None or not unit.target.targeting_component_active:
            return False
        windup = unit.target.dash_windup_ms
        if windup <= 0 or unit.config.dash_immune_to_damage_time < 1:
            return False
        return windup <= duration

    def unkillable(self, target):
        """A target holding the UNKILLABLE tag is spared the rule (:105-109)."""
        unit = self._unit(target)
        return unit is not None and (unit.entity.flags & unit.entity.flag_bits.unkillable != 0)
