# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/
#   GridEntity.java, EntityFlags.java, index/SpatialIndex.java,
#   index/SpatialQuery.java, index/ShapeTests.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The entity-level state the routing, movement, targeting and spatial index passes read,
and the per-tick bucket index that answers "which entities are near this point".

Positions, radii and offsets are integer game units, 500 per routing cell. Countdowns are
milliseconds and advance 50 per tick at 20 ticks per second.
"""

import struct

from . import state as S
from ._cext import box_query as _c_box_query
from ._cext import index_columns as _c_index_columns
from ._cext import index_rebuild as _c_index_rebuild
from ._cext import spatial_query as _c_spatial_query
from .fixedmath import GUARD_LIMIT, INT_MAX, guarded_sum_of_squares, i32

# --- GridEntity flags ---------------------------------------------------------------

# A game tag's bit is its row's index in the game tags table (csv_logic/game_tags.csv).
FLAG_BITS = {
    "MOVING": 0,
    "JUMPING": 1,
    "DASHING": 2,
    "CHARGING": 3,
    "PATHFINDING": 4,
    "ATTACKING": 5,
    "NO_MOVE": 6,
    "NO_JUMP": 7,
    "NO_DASH": 8,
    "NO_CHARGE": 9,
    "NO_ATTACK": 10,
    "NO_TARGET": 11,
    "LOCK_TARGET": 12,
    "NO_SPAWNTIMER": 13,
    "NO_CHECKCOLLISIONS": 14,
    "NO_CHECKAVOIDANCE": 15,
    "NO_BUFFS": 16,
    "NO_PUSHED_BY_ENEMY": 17,
    "NO_SHADOW": 18,
    "STOP_FREEZE": 19,
    "INACTIVE": 20,
    "ACTIVATING": 21,
    "HAS_SHIELD": 22,
    "TAKING_DAMAGE": 23,
    "HIDDEN": 24,
    "ABILITY_DISABLED": 25,
    "BUILDING_DEATH_SPAWN_FIND_LOCATION": 26,
    "ABILITY_ACTIVATION": 27,
    "ABILITY_READY": 28,
    "ABILITY_POSTPONED": 29,
    "UNIT_CUSTOM_TAG_1": 30,
    "NO_SUMMON": 31,
    "SUPERKNIGHT_SHIELD_ON": 32,
    "SPAWNED_PEKKA": 33,
    "SPAWNED_MK": 34,
    "NO_SPECIAL_ATTACK": 35,
    "DEFLECTING_PROJECTILES": 36,
    "HAS_CAPTURE": 37,
    "COMBAT_DISABLED": 38,
    "FORCE_IS_GROUND": 39,
    "NO_PUSHBACK": 40,
    "NO_DAMAGE": 41,
    "GIANTBUFFER_ENCHANTMENT": 42,
    "NO_GIANTBUFFER_CHEF_ENCHANTMENT": 43,
    "FORCE_IS_AIR": 44,
    "CAPTURED": 45,
    "DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS": 46,
    "FURNACE_STOP_QUICK_SPAWN": 47,
}
# The later tags read by the passes, from the tail of the same table.
FLAG_BITS["UNTARGETABLE"] = 51
FLAG_BITS["NO_PUSHED_BY_ALLY"] = 52
FLAG_BITS["AVOIDANCE_AS_OBSTACLE"] = 53
FLAG_BITS["ABILITY_COOLDOWN_PAUSED"] = 54
FLAG_BITS["WARP"] = 55
FLAG_BITS["NO_CLONE"] = 56
FLAG_BITS["NO_MOVE_ALLOW_ATTRACT"] = 57
FLAG_BITS["UNKILLABLE"] = 60
FLAG_BITS["IGNORE_RANGE_EXTENSION_TO_KEEP_TARGET"] = 61


class EntityFlags:
    """The bit of each game tag a pass reads, as the loaded table numbers them."""

    __slots__ = tuple(name.lower() for name in FLAG_BITS)

    def __init__(self, bits=None):
        bits = bits or FLAG_BITS
        for name in FLAG_BITS:
            setattr(self, name.lower(), 1 << bits[name] if name in bits else 0)

    @classmethod
    def none(cls):
        """No tag has a bit: every test of a flag fails."""
        return cls({})


DEFAULT_FLAGS = EntityFlags()


# A tag name -> its EntityFlags attribute, so the hot flag tests do not lower()
# the same literal on every call.
_FLAG_ATTRS = {}


def _flag_attr(name):
    attr = _FLAG_ATTRS.get(name)
    if attr is None:
        attr = _FLAG_ATTRS[name] = name.lower()
    return attr


def _flag(entity, name):
    return entity.flags & getattr(entity.flag_bits, _flag_attr(name), 0) != 0


def has_flag(entity, name):
    """True when the entity holds the named game tag."""
    attr = _FLAG_ATTRS.get(name)
    if attr is None:
        attr = _flag_attr(name)
    return entity.flags & getattr(entity.flag_bits, attr, 0) != 0


def set_flag(entity, name, on=True):
    """Sets or clears the named game tag on the entity's pending flags."""
    bit = getattr(entity.flag_bits, name.lower(), 0)
    if on:
        entity.pending_flags |= bit
    else:
        entity.pending_flags &= ~bit


def untouchable(entity, dash_immunity=True):
    """crforge CharacterEntity.untouchable (CharacterEntity.java:3228-3234 @
    1f4243c4aec474199ba83edc329b651686c350c6): tunnelling, riding on a parent,
    dashing under a row with a dash immunity, and - when asked - while that
    immunity lasts after the dash. Damage refuses such an entity, and an
    attack-sequence attacker neither takes nor keeps it; an ordinary attacker
    keeps its reference through the dash.
    """
    if entity is None:
        return False
    if entity.state == S.SPAWN_PATHFIND or entity.attached:
        return True
    if entity.state == S.DASHING and entity.dash_immune_to_damage_time > 0:
        return True
    return dash_immunity and entity.dash_immunity_remaining_ms >= 1


class GridEntity:
    """The entity-level state one thing on the arena carries."""

    __slots__ = (
        "id", "name", "side", "type", "lane", "x", "y", "z", "height_offset",
        "dir_x", "dir_y", "prev_x", "prev_y", "prev_z", "state", "flags",
        "pending_flags", "flag_bits", "collision_radius", "mass", "crown_tower",
        "building", "air", "occludes", "occluder", "moved_since_copy", "alive",
        "deploy_countdown", "delay", "movement_active", "movement_component",
        "attached", "clone", "block_countdown_ms", "king_candidate", "targetable",
        "squared_distance_reduction", "pending_damage_amount",
        "pending_damage_duration_ms", "beside_another_building", "water_permission",
        "dash_immune_to_damage_time", "dash_immunity_remaining_ms",
    )

    def __init__(self):
        self.id = 0
        self.name = ""
        self.side = 0
        self.type = 5
        self.lane = 0
        self.x = 0
        self.y = 0
        self.z = 0
        self.height_offset = 0
        self.dir_x = 0
        self.dir_y = 0
        self.prev_x = 0
        self.prev_y = 0
        self.prev_z = 0
        self.state = S.STANDING
        self.flags = 0
        self.pending_flags = 0
        self.flag_bits = DEFAULT_FLAGS
        self.collision_radius = 0
        self.mass = 0
        self.crown_tower = False
        self.building = False
        self.air = False
        self.occludes = False
        self.occluder = False
        self.moved_since_copy = False
        self.alive = True
        self.deploy_countdown = 0
        self.delay = 0
        self.movement_active = False
        self.movement_component = False
        self.attached = False
        self.clone = False
        self.block_countdown_ms = 0
        self.king_candidate = 0
        self.targetable = 0
        self.squared_distance_reduction = 0
        self.pending_damage_amount = 0
        self.pending_damage_duration_ms = 0
        self.beside_another_building = False
        self.water_permission = False
        # The row's DashImmuneToDamageTime and the immunity left after a dash
        # (crforge UnitData.dashImmuneToDamageTimeMs, StateTimers.dashImmunityRemainingMs).
        self.dash_immune_to_damage_time = 0
        self.dash_immunity_remaining_ms = 0

    @property
    def z_total(self):
        return self.z + self.height_offset

    def occludes_cells(self):
        """Whether the entity stamps its footprint into the routing cost overlay now."""
        return self.occludes or (self.occluder and (not self.movement_component or not self.moved_since_copy))


# --- Spatial query ------------------------------------------------------------------

BUCKET_UNITS = 1024
BUCKET_SHIFT = 10
RESULT_LIST_POOL_SIZE = 10
MOVING_ENTITY_MARGIN = 250
NEUTRAL_SIDE = 100


class SpatialQuery:
    """One circle or box query against the spatial index."""

    __slots__ = ("x", "y", "radius", "half_height", "kings_last", "building_aware",
                 "type_mask", "exclude_team")

    def __init__(self, x, y, radius, half_height=0, kings_last=False, building_aware=False,
                 type_mask=0, exclude_team=-1):
        self.x = x
        self.y = y
        self.radius = radius
        self.half_height = half_height
        self.kings_last = kings_last
        self.building_aware = building_aware
        self.type_mask = type_mask
        self.exclude_team = exclude_team

    @staticmethod
    def target_candidates(x, y, radius):
        return SpatialQuery(x, y, radius, 0, True, False, 0, -1)

    @staticmethod
    def multi_target_candidates(x, y, radius):
        return SpatialQuery(x, y, radius, 0, False, False, 0, -1)


def team(entity):
    """A neutral entity forms team 2, everything else belongs to ``side & 1``."""
    return 2 if entity.side == NEUTRAL_SIDE else entity.side & 1


def within_circle(entity, x, y, radius):
    """The point is strictly closer than the entity's radius plus the query radius."""
    reach = entity.collision_radius + radius
    return guarded_sum_of_squares(x - entity.x, y - entity.y) < i32(reach * reach)


class SpatialIndex:
    """The per-tick bucket index built from the entity list in creation order.

    The buckets are a flat list (``cx * high + cy``) of slot lists. A query walks
    only the occupied buckets: per bucket column, the occupied ``(cy, slots)``
    pairs in ascending cy, built lazily after an insert. That is the same x
    outer, y inner order as scanning every key of the box, without the empty
    lookups or the per-key tuples.
    """

    def __init__(self, cells_wide, cells_high):
        self.width = (cells_wide * 500 + BUCKET_UNITS - 1) >> BUCKET_SHIFT
        self.high = (cells_high * 500 + BUCKET_UNITS - 1) >> BUCKET_SHIFT
        self.cells = [[] for _ in range(self.width * self.high)]
        # The flat ids of the non-empty buckets, each once, in first-fill order.
        self._touched = []
        # Per column, the occupied (cy, slots) pairs in ascending cy; None when stale.
        self._columns = None
        self.entities = []
        self._slots = {}
        self.free_result_lists = RESULT_LIST_POOL_SIZE
        self.populated = False
        # The optional C rebuild leaves the buckets empty and keeps here, per entity, the
        # buckets it belongs in (four int32: x first, last, y first, last); None once they
        # are filled.
        self._boxes = None

    def _fill_buckets(self):
        """Fills the buckets the C rebuild left empty, as ``insert`` would have then."""
        boxes, self._boxes = self._boxes, None
        high = self.high
        for slot, (x0, x1, y0, y1) in enumerate(struct.iter_unpack("=4i", boxes)):
            self._slots[id(self.entities[slot])] = slot
            for cx in range(x0, x1 + 1):
                for flat in range(cx * high + y0, cx * high + y1 + 1):
                    if not self.cells[flat]:
                        self._touched.append(flat)
                    self.cells[flat].append(slot)

    def insert(self, entity):
        if self._boxes is not None:
            self._fill_buckets()
        radius = entity.collision_radius
        if radius < 1:
            return
        slot = self._slots.get(id(entity))
        if slot is None:
            slot = len(self.entities)
            self.entities.append(entity)
            self._slots[id(entity)] = slot
        margin = radius + MOVING_ENTITY_MARGIN if entity.movement_active else radius
        x_low = (entity.x - margin) >> BUCKET_SHIFT
        x_high = (entity.x + margin) >> BUCKET_SHIFT
        y_low = (entity.y - margin) >> BUCKET_SHIFT
        y_high = (entity.y + margin) >> BUCKET_SHIFT
        if x_low <= x_high and y_low <= y_high:
            high = self.high
            cells = self.cells
            touched = self._touched
            for cx in range(max(x_low, 0), min(x_high, self.width - 1) + 1):
                base = cx * high
                for cy in range(max(y_low, 0), min(y_high, high - 1) + 1):
                    bucket = cells[base + cy]
                    if not bucket:
                        touched.append(base + cy)
                    bucket.append(slot)
        self._columns = None
        self.populated = True

    def clear(self):
        cells = self.cells
        for flat in self._touched:
            cells[flat] = []
        self._touched = []
        self._columns = None
        self.entities.clear()
        self._slots.clear()
        self._boxes = None
        self.populated = False

    def rebuild(self, entities):
        if _c_index_rebuild is not None and type(entities) is list and _c_index_rebuild(self, entities):
            # The optional C build of the two lines below (crsim/_cext); False, with
            # nothing changed, when an input is outside the range it handles.
            return
        self.clear()
        for entity in entities:
            self.insert(entity)

    def release(self, result):
        if result is not None:
            self.free_result_lists += 1

    def _bucket_bounds(self, x, y, radius):
        x_low = (x - radius) >> BUCKET_SHIFT
        x_high = (x + radius) >> BUCKET_SHIFT
        y_low = (y - radius) >> BUCKET_SHIFT
        y_high = (y + radius) >> BUCKET_SHIFT
        if x_low > x_high or y_low > y_high:
            return None
        return x_low, x_high, y_low, y_high

    def _build_columns(self):
        if self._boxes is not None:
            self._fill_buckets()
        if _c_index_columns is not None:
            # The optional C build of the lines below (crsim/_cext); None when an input
            # is outside the range it handles.
            columns = _c_index_columns(self.cells, self._touched, self.width, self.high)
            if columns is not None:
                self._columns = columns
                return columns
        high = self.high
        cells = self.cells
        columns = [[] for _ in range(self.width)]
        for flat in sorted(self._touched):
            columns[flat // high].append((flat % high, cells[flat]))
        self._columns = columns
        return columns

    def query(self, query):
        """Entities accepted by the query, in bucket order with x outer and y inner."""
        if self.free_result_lists <= 0:
            return None
        self.free_result_lists -= 1
        result = []
        qx = query.x
        qy = query.y
        radius = query.radius
        x_low = (qx - radius) >> BUCKET_SHIFT
        x_high = (qx + radius) >> BUCKET_SHIFT
        y_low = (qy - radius) >> BUCKET_SHIFT
        y_high = (qy + radius) >> BUCKET_SHIFT
        if x_low > x_high or y_low > y_high:
            return result
        if query.half_height != 0:
            return result  # box queries are handled by the area effects' own path
        x_first = x_low if x_low > 0 else 0
        x_last = min(x_high, self.width - 1)
        y_first = y_low if y_low > 0 else 0
        y_last = min(y_high, self.high - 1)
        if x_first > x_last or y_first > y_last:
            return result
        found = None
        if _c_box_query is not None and self._boxes is not None:
            # The walk below over the boxes of the C rebuild; None as _c_spatial_query.
            found = _c_box_query(self._boxes, self.entities, x_first, x_last, y_first, y_last,
                                 qx, qy, radius, query.type_mask, query.exclude_team)
        columns = self._columns
        if columns is None and found is None:
            columns = self._build_columns()
        if _c_spatial_query is not None and found is None:
            # The optional C build of the walk below (crsim/_cext); None when an input
            # is outside the range it handles exactly, and then the walk runs here.
            found = _c_spatial_query(columns, self.entities, x_first, x_last, y_first, y_last,
                                     qx, qy, radius, query.type_mask, query.exclude_team)
        if found is not None:
            result = found
        else:
            # The per-entity tests of team() and within_circle() inlined; the order of
            # the result (bucket order, x outer, y inner, first sighting) is unchanged.
            type_mask = query.type_mask
            exclude_team = query.exclude_team
            entities = self.entities
            append = result.append
            seen = set()
            add_seen = seen.add
            for cx in range(x_first, x_last + 1):
                for cy, slots in columns[cx]:
                    if cy < y_first:
                        continue
                    if cy > y_last:
                        break
                    for slot in slots:
                        if slot in seen:
                            continue
                        add_seen(slot)
                        entity = entities[slot]
                        if type_mask >= 1 and not ((type_mask >> entity.type) & 1):
                            continue
                        if exclude_team != -1:
                            side = entity.side
                            if (2 if side == NEUTRAL_SIDE else side & 1) == exclude_team:
                                continue
                        dx = qx - entity.x
                        dy = qy - entity.y
                        if -GUARD_LIMIT <= dx <= GUARD_LIMIT and -GUARD_LIMIT <= dy <= GUARD_LIMIT:
                            a = dx * dx
                            b = dy * dy
                            squared = a + b if b < INT_MAX - a else INT_MAX
                        else:
                            squared = INT_MAX
                        reach = entity.collision_radius + radius
                        reach_squared = reach * reach
                        if reach_squared > INT_MAX:
                            reach_squared = i32(reach_squared)
                        if squared < reach_squared:
                            append(entity)
        if result and query.kings_last:
            # Scanned from the last entry down, so crown towers keep their relative order
            # only when moved from the back; the reference's remove/append reverses them.
            for i in range(len(result) - 1, -1, -1):
                if result[i].crown_tower:
                    result.append(result.pop(i))
        return result

    def list_query(self, kings_last):
        """Every indexed entity once, bucket by bucket with x outer and y inner."""
        if self.free_result_lists <= 0:
            return None
        self.free_result_lists -= 1
        if self._boxes is not None:
            self._fill_buckets()
        result = []
        seen = set()
        for bucket in self.cells:
            for slot in bucket:
                if slot not in seen:
                    seen.add(slot)
                    result.append(self.entities[slot])
        if kings_last:
            partitioned = [e for e in result if not e.crown_tower]
            partitioned.extend(e for e in result if e.crown_tower)
            return partitioned
        return result
