# Ported from crforge core/src/main/java/org/crforge/core/battle/deploy/
#   DeployMask.java, MapCheck.java, PlacementSearch.java, MaskEntity.java,
#   CardPlacement.java (place/search/columnInterval) and the card columns of
#   DeployCard.java / data/CardRecords.java:100-300
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Where a played card may go, and where it lands: crforge's deploy legality.

A play runs two checks, in this order (CardPlacement.place, CardPlacement.java:105-121):

1. **Map check** on the raw requested point (MapCheck.check): a point left of
   ``x = -499``, above row 0, right of the last column or below the last row is
   refused with the command's code (0x0f..0x12), and so is a point whose 500-unit
   map cell is water (unless the card may be placed on water) or carries the
   not-placeable/blocked bits 0x50 (unless the card may be placed on buildings),
   code 0x13. A spell (a card with no unit) skips the map check.
2. **Placement search** (PlacementSearch.find) over the card's **deploy mask**
   (DeployMask.build): the point is clamped into the arena, snapped to a
   1000-unit tile, and the nearest legal tile on the first ring (0..30) that
   holds one is taken; no legal tile refuses the play with 0x17.

The mask is one flag per 1000-unit tile (18 x 32 on the 1v1 map). Every alive
building or king tower writes a closed box: an **enemy tower** closes its
no-deploy box (princess 11 x 21, king 18 x 16 tiles) unless the card may be
deployed on the enemy side, and every other building closes its own footprint
(its TileSizeOverride, else ``(collision_radius + 499) // 500 + 1`` tiles). The
towers' boxes are what keep a card to its own half; once a princess tower falls
its box no longer closes the **pocket** in front of it. A card whose row sets
``CanDeployOnEnemySide`` (Miner, GoblinDrill, the spells) is not held by the
enemy boxes at all, only by the towers' footprints.

**Real-game rule.** Both are real-game rules, not crforge artefacts:
docs/REAL_GAME_ENGAGEMENTS.md item 2 ("Pocket deploy after a Princess Tower
falls": the attacker may deploy troops in that lane on the enemy side) and item 10
("Miner deploys on the enemy side": anywhere on the arena), source S12 (Clash
Royale Wiki card pages), confidence H. The Goblin Drill, which also tunnels from
its king, follows the Miner's rule.

The landing point is the legal tile's centre (an even-footprint building snaps
to the tile edge), then the **symmetrical snap**: a ground, non-building unit
that does not tunnel takes 1 off x on the left half and 1 off y for side 1, so
the two sides stand mirrored (PlacementSearch.java:139-146). A spell searched for
no unit snaps to the tile centre of its clamped point and is not adjusted: that
is :func:`clamp_spell`.

Everything here is a pure function of the card, the side, the point and a
:class:`Board` (the tile map plus the characters as the mask reads them); nothing
reads or mutates a Battle. :func:`board_from_battle` is the one adapter.

**Card columns.** The card-level rows (spells_characters / spells_buildings /
spells_other: CanDeployOnEnemySide, CanPlaceOnBuildings, CanPlaceOnWater,
FullLaneDeploy, DeployWTileMargin, DeployStartY/EndY, SpellAsDeploy) are not in
this repository's generated tables for troop and building cards, so
:data:`CARD_COLUMNS` carries the values the reference pins, with the citation of
each; the spell rows read the generated ``SPELLS`` table where it has them.
"""

from collections import namedtuple

from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import PROJECTILES as ALL_PROJECTILES
from .card_data_all import SPELLS as ALL_SPELLS
from .card_data_all import SPELL_CARDS
from .card_data_all import resolve as resolve_card_row
from .fixedmath import div

try:
    from .card_data import CARDS as CURATED_CARDS
except ImportError:  # pragma: no cover - the curated table always ships
    CURATED_CARDS = {}

INT_MAX = 0x7FFFFFFF

# MapCheck.java:27-42: the command's codes.
OK = 0
CODE_LEFT = 0x0F
CODE_ABOVE = 0x10
CODE_RIGHT = 0x11
CODE_BELOW = 0x12
CODE_CELL = 0x13
# CardPlacement.java:91: no legal tile found.
NO_POSITION = 0x17

# MapCheck.java:33-36: the map cell bits the check reads.
WATER_BITS = 0x20
NOT_PLACEABLE_BITS = 0x50

# PlacementSearch.java:44.
RING_LIMIT = 30

# Standard1v1Battle.java:297.
SYMMETRICAL_DEPLOY_SNAP = True

# CardPlacement.java:213-214 (CREATION_INSET), as battle.py applies it.
CREATION_INSET = 250

# The towers' footprint overrides. ``tile_size_override`` is not a generated
# column of card_data_all; src/crsim/data/legacy/cards_stats_building.json sets
# TileSizeOverride = 2 for KingTower (UnitRecords.java:542 reads the column).
TILE_SIZE_OVERRIDE = {"KingTower": 2, "KingTowerMiddle": 2}

# Card-level deploy columns that the generated tables do not carry for troop and
# building cards. Every value not listed is the column's default (false / 0).
#   Miner CanDeployOnEnemySide      BattleRecordsTest.java:395
#   Barbarians (any troop) false    BattleRecordsTest.java:389
#   RoyalRecruits FullLaneDeploy    BattleRecordsTest.java:396
#   GoblinDrill CanDeployOnEnemySide (spells_buildings; it is the Miner's
#       building twin and the only other card that tunnels from its king),
#       SpellAsDeploy (src/crsim/data/legacy/gamedata.json items.spells)
#   ElectroWizard SpellAsDeploy     SpellCardTest.java:59
#   TriWizards SpellAsDeploy        src/crsim/data/legacy/gamedata.json
#   Heal (Heal Spirit) SpellAsDeploy src/crsim/data/legacy/gamedata.json; a troop
#       card since it names SummonCharacter HealSpirit (CardRecords.card), so it
#       takes the troop columns: own side only, like any troop
CARD_COLUMNS = {
    "Heal": {"spell_as_deploy": True},
    "Miner": {"enemy_ok": True},
    "GoblinDrill": {"enemy_ok": True, "spell_as_deploy": True},
    "RoyalRecruits": {"full_lane": True},
    "ElectroWizard": {"spell_as_deploy": True},
    "TriWizards": {"spell_as_deploy": True},
}

# Spell cards (spells_other). SpellCardTest.java:37 pins Fireball's
# CanDeployOnEnemySide true; the generated SPELLS rows that publish the columns
# (Zap, Rage, Freeze, Poison, Lightning, Graveyard, Tornado, Clone, Earthquake)
# set all three true. A spell row that publishes no column takes the spells'
# common values below; RoyalDelivery, The Log and Barbarian Barrel are own-side
# spells and are listed explicitly: their rows publish no column, and in the live
# game they deploy like a troop, on your own half only (the rolling spells roll
# into the enemy half from there). Without this a bot could roll a Barbarian
# Barrel from the back of the enemy's half. (Heal is no spell: its card plays the
# Heal Spirit troop.)
#
# Real-game sources (the benchmark): the Clash Royale Wiki card pages of The Log
# and Barbarian Barrel, "It can only be deployed on the player's own side."
# Like a troop's, their area is held back by the enemy princess boxes, so a
# fallen princess opens its lane's pocket to them too (docs/REAL_GAME_ENGAGEMENTS.md
# item 2). The Log's wiki history, Clan Wars update 25/4/2018: it may be placed
# on the river once a crown tower has been destroyed (Version History: spells
# may be cast on the river). SPELL_OWN_SIDE_ON_WATER lets the two rolling spells
# on water: with every princess standing the enemy boxes (rows 15..35 for
# side 0, -4..16 for side 1) close both river rows anyway, so the river opens
# exactly in a fallen princess's lane.
# On top of a building, your own towers included: recorded real games cast 12% of The
# Log, 11% of Barbarian Barrel and 7% of Royal Delivery plays on an own tower's tiles
# (troops about 0.1%; docs/AI.md).
SPELL_DEFAULT = {"enemy_ok": True, "on_buildings": True, "on_water": True}
SPELL_OWN_SIDE = {"RoyalDelivery", "Log", "BarbLog"}
SPELL_OWN_SIDE_ON_WATER = {"Log", "BarbLog"}
# src/crsim/data/legacy/gamedata.json items.spells: SpellAsDeploy spells.
SPELL_AS_DEPLOY = {"Log", "Tornado", "BarbLog", "RoyalDelivery"}

# A spell's projectile row -> the spell card that fires it (Fireball for
# FireballSpell, Log for LogProjectileRolling). battle.play_card accepts the
# projectile row as the card; the curated CARDS table also lists those two rows,
# so without this map they would be searched as ground troops.
PROJECTILE_SPELL = {}
for _spell_name, _spell_row in ALL_SPELLS.items():
    if _spell_row.get("projectile"):
        PROJECTILE_SPELL.setdefault(_spell_row["projectile"], _spell_name)


# DeployCard.java, the columns the placement reads. ``unit`` is the row dict of
# the unit the search is for (DeployCard.placementUnit), or None.
DeployRules = namedtuple("DeployRules", (
    "name", "spell", "unit_name", "unit", "enemy_ok", "on_buildings", "on_water",
    "full_lane", "touchdown", "margin", "start_y", "end_y", "spell_as_deploy"))

# MaskEntity.java.
MaskEntity = namedtuple("MaskEntity", (
    "alive", "side", "x", "y", "summoner_tower", "summoner", "building",
    "no_deploy_w", "no_deploy_h", "footprint"))

# The tile map and the characters the mask reads, the live list then the queued.
Board = namedtuple("Board", ("tile_map", "entities"))

# CardPlacement.Result, the part the deploy legality decides.
Placement = namedtuple("Placement", ("code", "x", "y", "interval"))


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------

def unit_row(name):
    """A character row: the generated table, else the curated one, else empty."""
    if name is None:
        return None
    return ALL_CARDS.get(name) or CURATED_CARDS.get(name) or {}


def _is_building(row):
    return bool(row.get("is_building"))


def footprint(name, row):
    """PlacementSearch.footprint: the override, or collision radius over 500 plus 1."""
    override = TILE_SIZE_OVERRIDE.get(name) or (row.get("tile_size_override") or 0)
    if override > 0:
        return override
    return div((row.get("collision_radius") or 0) + 499, 500) + 1


def _tunnel_morph(name):
    """CardRecords.tunnelMorph: the row a tunnelling unit surfaces as, or None."""
    morph = unit_row(name).get("spawn_pathfind_morph")
    return morph or None


def card_rules(card):
    """The deploy columns of a card, by its card name (or its unit row's name).

    A spell (a name in SPELL_CARDS) searches for its projectile's spawned
    character, or its morph, when it has one, else for no unit
    (CardRecords.java:236-260). A troop card searches for its summoned unit, or
    the row that unit morphs into as it surfaces (CardRecords.java:160): the
    GoblinDrill card summons GoblinDrillDig and is searched as GoblinDrill.
    """
    row_name = resolve_card_row(card)
    # A projectile or spell row played by its row name (FireballSpell,
    # LogProjectileRolling) is placed as the spell that fires it, even though
    # the curated table lists those rows; any other name with no character row
    # is placed as a spell too.
    spell_name = card
    if card not in SPELL_CARDS and row_name in PROJECTILE_SPELL and row_name not in ALL_CARDS:
        spell_name = PROJECTILE_SPELL[row_name]
    if (card in SPELL_CARDS or spell_name != card
            or (row_name not in ALL_CARDS and row_name not in CURATED_CARDS)):
        spell_row = ALL_SPELLS.get(spell_name, {})
        own_side = spell_name in SPELL_OWN_SIDE
        enemy_ok = spell_row.get("can_deploy_on_enemy_side",
                                 False if own_side else SPELL_DEFAULT["enemy_ok"])
        on_buildings = spell_row.get("can_place_on_buildings", SPELL_DEFAULT["on_buildings"])
        on_water = spell_row.get("can_place_on_water",
                                 (spell_name in SPELL_OWN_SIDE_ON_WATER) if own_side
                                 else SPELL_DEFAULT["on_water"])
        search = None
        projectile = spell_row.get("projectile")
        if projectile:
            spawned = (ALL_PROJECTILES.get(projectile) or {}).get("spawn_character")
            if spawned:
                search = _tunnel_morph(spawned) or spawned
        return DeployRules(
            card, True, search, unit_row(search), bool(enemy_ok), bool(on_buildings),
            bool(on_water), False, bool(spell_row.get("touchdown_limited_deploy", False)),
            0, 0, 0, bool(spell_row.get("spell_as_deploy", spell_name in SPELL_AS_DEPLOY)))
    columns = CARD_COLUMNS.get(card) or CARD_COLUMNS.get(row_name) or {}
    search = _tunnel_morph(row_name) or row_name
    return DeployRules(
        card, False, search, unit_row(search), columns.get("enemy_ok", False),
        columns.get("on_buildings", False), columns.get("on_water", False),
        columns.get("full_lane", False), False, columns.get("margin", 0),
        columns.get("start_y", 0), columns.get("end_y", 0),
        columns.get("spell_as_deploy", False))


def mask_entity(name, side, x, y, alive=True, kind=None):
    """PlacementSearch.maskEntity: a character as the mask reads it.

    ``kind`` is battle.py's unit kind; it marks the towers when the row name
    alone does not ("king" / "princess").
    """
    row = unit_row(name)
    king = kind == "king" or name == "KingTower"
    princess = kind == "princess" or bool(row.get("is_summoner_tower"))
    building = _is_building(row) or kind in ("king", "princess", "building")
    return MaskEntity(bool(alive), side, x, y, princess, king, building,
                      row.get("no_deploy_size_w") or 0, row.get("no_deploy_size_h") or 0,
                      footprint("KingTower" if king else name, row))


def board_from_battle(battle):
    """The board a battle's next play is placed against (Standard1v1Battle.maskEntities).

    The mask reads only alive buildings and king towers, so only those are
    collected. Pending spawns (crforge's queued list) that are buildings are
    included at their queued point.
    """
    entities = []
    for unit in battle.units:
        if unit.kind not in ("king", "princess", "building") or unit.dead:
            continue
        entities.append(mask_entity(unit.row, unit.side, unit.entity.x, unit.entity.y,
                                    True, unit.kind))
    for pending in getattr(battle, "pending_spawns", ()):
        name = pending[2]
        if _is_building(unit_row(name)):
            entities.append(mask_entity(name, pending[1], pending[3], pending[4], True))
    return Board(battle.tile_map, entities)


# ---------------------------------------------------------------------------
# DeployMask.java
# ---------------------------------------------------------------------------

def _team(entity):
    """MaskEntity.team: 2 for the neutral side, otherwise the side's lowest bit."""
    return 2 if entity.side == 100 else entity.side & 1


def reads(entity):
    """DeployMask.reads: an alive building or king tower."""
    return entity.alive and (entity.building or entity.summoner)


def _box(entity, own_team0, enemy_ok, on_buildings, touchdown, start_y, end_y):
    """DeployMask.box: (w, h) of the box one entity closes, or None."""
    if not reads(entity):
        return None
    same_rows = start_y == end_y
    enemy = (_team(entity) == 0) != own_team0
    if on_buildings:
        if entity.summoner:
            to_box = same_rows and enemy
        else:
            to_box = same_rows and enemy and entity.summoner_tower
        if to_box and not enemy_ok:
            return _no_deploy_box(entity, touchdown)
        if entity.building or entity.no_deploy_w > 0:
            return None
    if same_rows and enemy and entity.no_deploy_w >= 1 and not enemy_ok:
        return _no_deploy_box(entity, touchdown)
    return entity.footprint, entity.footprint


def _no_deploy_box(entity, touchdown):
    h = entity.no_deploy_h - 12 if touchdown else entity.no_deploy_h
    return entity.no_deploy_w, h


def _mark_box(grid, stride, rows, x, y, w, h):
    """DeployMask.markBox: closes a w x h tile box centred on a point (C divisions)."""
    if w == 0:
        return
    r0 = div(y - 500 * h, 1000)
    r1 = div(y + 500 * h, 1000)
    c0 = div(x - 500 * w, 1000)
    c1 = div(x + 500 * w, 1000)
    if r0 >= r1 or c0 >= c1:
        return
    for r in range(r0, r1):
        if r < 0 or r >= rows:
            continue
        for c in range(c0, c1):
            if 0 <= c < stride:
                grid[r * stride + c] = False


def build_mask(stride, rows, entities, own_team0, enemy_ok, on_buildings, touchdown,
               full_lane, start_y, end_y):
    """DeployMask.build: one flag per tile, row after row; True for open."""
    grid = [True] * max(stride * rows, 0)
    if end_y != start_y:
        if start_y >= 1 and stride >= 1:
            for r in range(min(start_y, rows)):
                grid[r * stride:(r + 1) * stride] = [False] * stride
        first = rows if end_y == 0 else end_y
        if rows - first > 0 and stride >= 1:
            for r in range(first, rows):
                grid[r * stride:(r + 1) * stride] = [False] * stride
    for entity in entities:
        box = _box(entity, own_team0, enemy_ok, on_buildings, touchdown, start_y, end_y)
        if box is not None:
            _mark_box(grid, stride, rows, entity.x, entity.y, box[0], box[1])
    if full_lane:
        for r in range(rows):
            if not all(grid[r * stride:(r + 1) * stride]):
                grid[r * stride:(r + 1) * stride] = [False] * stride
    return grid


def mask(tile_map, rules, side, entities, on_buildings=None, start_y=None, end_y=None):
    """PlacementSearch.mask: the deploy mask of a card for a side.

    The three overrides build CardPlacement's column mask (onBuildings off, no
    row limits, CardPlacement.java:129-168).
    """
    return build_mask(
        tile_map.width >> 1, tile_map.height >> 1, entities, (side & 1) == 0,
        rules.enemy_ok, rules.on_buildings if on_buildings is None else on_buildings,
        False, rules.full_lane,
        rules.start_y if start_y is None else start_y,
        rules.end_y if end_y is None else end_y)


# ---------------------------------------------------------------------------
# MapCheck.java
# ---------------------------------------------------------------------------

def cell_ok(tile_map, col, row, rules):
    """MapCheck.cellOk: whether one 500-unit map cell may take the card."""
    bits = tile_map.bits(col, row)
    if bits & WATER_BITS:
        return rules.on_water
    return (bits & NOT_PLACEABLE_BITS) == 0 or rules.on_buildings


def map_check(tile_map, rules, x, y):
    """MapCheck.check: OK or the command's refusal code, on the raw point."""
    if rules.spell:
        return OK
    if x < -499:
        return CODE_LEFT
    row = div(y, 500)
    if row < 0:
        return CODE_ABOVE
    col = div(x, 500)
    if col >= tile_map.width:
        return CODE_RIGHT
    if row >= tile_map.height:
        return CODE_BELOW
    return OK if cell_ok(tile_map, col, row, rules) else CODE_CELL


# ---------------------------------------------------------------------------
# PlacementSearch.java
# ---------------------------------------------------------------------------

def _character_snap(rules):
    """PlacementSearch.characterSnap."""
    return rules.unit is not None and not rules.spell_as_deploy


def _search_footprint(rules):
    """PlacementSearch.searchFootprint: a building's footprint, else one tile."""
    if _character_snap(rules) and _is_building(rules.unit):
        return footprint(rules.unit_name, rules.unit)
    return 1


def _snap(rules, v):
    """PlacementSearch.snapped / snap: to the unit, or to the tile centre."""
    t = div(v, 1000) * 1000
    if (_character_snap(rules) and _is_building(rules.unit)
            and (footprint(rules.unit_name, rules.unit) & 1) == 0):
        return t
    return t + 500


def squared_distance(ax, ay, bx, by):
    """PlacementSearch.squaredDistance with its int-overflow guard."""
    dx = bx - ax
    dy = by - ay
    if dx < -46340 or dx > 46340 or dy < -46340 or dy > 46340:
        return INT_MAX
    a = dx * dx
    b = dy * dy
    return a + b if b < INT_MAX - a else INT_MAX


def tile_legal(tile_map, rules, grid, px, py, fp=None):
    """PlacementSearch.legal: every tile of the footprint around a point may take the card."""
    hw = tile_map.width >> 1
    hh = tile_map.height >> 1
    if fp is None:
        fp = _search_footprint(rules)
    margin = rules.margin
    half = 500 * fp
    xlo = div(px - half, 1000)
    xhi = div(px + half, 1000)
    ylo = div(py - half, 1000)
    yhi = div(py + half, 1000)
    if xlo >= xhi:
        return True
    available = max(hh, ylo) - ylo
    for col in range(xlo, xhi):
        if ylo >= yhi:
            continue
        if col < margin or col >= hw - margin:
            return False
        if py - half < -999:
            return False
        left = available
        for row in range(ylo, yhi):
            if left == 0:
                return False
            if not grid[row * hw + col]:
                return False
            for dc, dr in ((0, 0), (1, 0), (0, 1), (1, 1)):
                if not cell_ok(tile_map, 2 * col + dc, 2 * row + dr, rules):
                    return False
            left -= 1
    return True


def find(tile_map, rules, x, y, side, grid, symmetrical_snap=SYMMETRICAL_DEPLOY_SNAP):
    """PlacementSearch.find: the point a card placed at (x, y) lands on, or None."""
    w = tile_map.width
    h = tile_map.height
    xmax = w * 500 - 1
    ymax = h * 500 - 1
    cx = min(x, xmax) if x > 0 else 0
    cy = min(y, ymax) if y > 0 else 0
    fp = _search_footprint(rules)
    sx = _snap(rules, cx)
    sy = _snap(rules, cy)
    best = INT_MAX
    bx = by = 0
    limit = RING_LIMIT
    r = 0
    while True:
        count = 1 if r == 0 else 2 * r
        for j in range(count):
            for k in range(1 if r == 0 else 4):
                if (k & 1) == 0:
                    dx, dy = j - r, -r
                else:
                    dx, dy = -r, r - j
                if k > 1:
                    dx, dy = -dx, -dy
                px = sx + dx * 1000
                py = sy + dy * 1000
                if not tile_legal(tile_map, rules, grid, px, py, fp):
                    continue
                d = squared_distance(px, py, cx, cy)
                if d < best:
                    best = d
                    bx = px
                    by = py
                    limit = 0
        if r >= limit:
            break
        r += 1
    if best == INT_MAX:
        return None
    unit = rules.unit
    if (symmetrical_snap and unit is not None
            and (unit.get("flying_height") or 0) <= 0
            and not _is_building(unit)
            and (unit.get("spawn_pathfind_speed") or 0) == 0):
        bx -= 1 if cx < w * 250 else 0
        by -= side & 1
    return bx, by


def landing_tiles(tile_map, rules, grid):
    """PlacementSearch.landingTiles: per tile, whether a drop at its centre lands unmoved."""
    hw = tile_map.width >> 1
    hh = tile_map.height >> 1
    fp = _search_footprint(rules)
    lands = [False] * (hw * hh)
    for row in range(hh):
        sy = _snap(rules, row * 1000 + 500)
        for col in range(hw):
            sx = _snap(rules, col * 1000 + 500)
            lands[row * hw + col] = tile_legal(tile_map, rules, grid, sx, sy, fp)
    return lands


# ---------------------------------------------------------------------------
# CardPlacement.java
# ---------------------------------------------------------------------------

def column_interval(grid, stride, rows, x, side, height_cells):
    """CardPlacement.columnInterval: the open span of the placed point's tile column."""
    col = div(x, 500) >> 1
    odd = (side & 1) != 0
    lo = None
    hi = None
    for r in range(rows):
        if grid[r * stride + col]:
            low = r * 1000 + (500 if odd else 0)
            high = r * 1000 + (0 if odd else 500)
            lo = low if lo is None else min(lo, low)
            hi = high if hi is None else max(hi, high)
    if lo is None:
        return None
    if odd:
        lo -= 1
    if hi - lo >= height_cells * 250:
        return None
    return lo, hi


def place(side, card, x, y, board, symmetrical_snap=SYMMETRICAL_DEPLOY_SNAP):
    """CardPlacement.place, the legality part: (code, x, y, interval).

    ``code`` is OK, a MapCheck code or NO_POSITION. ``interval`` is the column
    a troop's ground units are clamped into (None for none, or for a spell).
    """
    rules = card if isinstance(card, DeployRules) else card_rules(card)
    tile_map = board.tile_map
    code = map_check(tile_map, rules, x, y)
    if code != OK:
        return Placement(code, 0, 0, None)
    grid = mask(tile_map, rules, side, board.entities)
    found = find(tile_map, rules, x, y, side, grid, symmetrical_snap)
    if found is None:
        return Placement(NO_POSITION, 0, 0, None)
    px, py = found
    if rules.spell:
        return Placement(OK, px, py, None)
    column_grid = mask(tile_map, rules, side, board.entities, on_buildings=False,
                       start_y=0, end_y=0)
    interval = column_interval(column_grid, tile_map.width >> 1, tile_map.height >> 1,
                               px, side, tile_map.height)
    return Placement(OK, px, py, interval)


# ---------------------------------------------------------------------------
# the three entry points
# ---------------------------------------------------------------------------

def legal(side, card, x, y, board):
    """Whether a play of ``card`` by ``side`` at the raw point is accepted.

    crforge refuses a play only at the map check or when the search finds no
    tile; any other drop is accepted and moved (see :func:`relocate`).
    """
    return place(side, card, x, y, board).code == OK


def relocate(side, card, x, y, board):
    """The point a play lands on after the map check and the nearest-legal search.

    Returns ``(x, y)``, or None when the play is refused.
    """
    result = place(side, card, x, y, board)
    if result.code != OK:
        return None
    return result.x, result.y


def clamp_spell(x, y, tile_map):
    """A spell searched for no unit: the clamped point's tile centre.

    PlacementSearch.find clamps to [0, width*500-1] x [0, height*500-1] and
    snaps to ``v / 1000 * 1000 + 500``; with every tile open to a spell that may
    be placed on buildings and water, ring 0 is always legal, so this is where
    such a spell lands.
    """
    cx = min(x, tile_map.width * 500 - 1) if x > 0 else 0
    cy = min(y, tile_map.height * 500 - 1) if y > 0 else 0
    return div(cx, 1000) * 1000 + 500, div(cy, 1000) * 1000 + 500
