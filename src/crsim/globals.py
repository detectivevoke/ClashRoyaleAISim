# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/PathfindingGlobals.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Balance and pathfinding constants of the standard game, community-decoded game data.

Each constant keeps the published key as its name, so a value can be traced back to
the data it came from by name alone. Costs are the per-cell weights the route search
multiplies by its step factor; distances are game units; times are milliseconds.
"""

# --- Route search: per-cell costs -------------------------------------------------

# Cost of an ordinary cell that carries no road.
PATHFINDING_DEFAULT_COST = 8
# Cost of a cell carrying a road the unit is not assigned to.
PATHFINDING_ROAD_COST = 5
# Cost of a cell carrying the road the unit is assigned to.
PATHFINDING_MATCHINGROAD_COST = 5
# Cost of a water cell for a unit that is allowed to enter water.
PATHFINDING_WATER_COST = 7
# Cost of a cell the unit cannot cross at all.
PATHFINDING_BLOCKED_COST = 50
# Cost stamped over the cells a building occupies.
PATHFINDING_BUILDING_COST = 50

# --- Route search: heuristic and node handling ------------------------------------

# Which heuristic formula the search uses.
PATHFINDING_HEURISTIC_METHOD = 1
# Weight the heuristic is multiplied by before it is added to the accumulated cost.
PATHFINDING_DEFAULTHEURISTIC_COST = 5
# Whether a cheaper path to an already open node updates that node.
PATHFINDING_REFRESH_OPENNODES = True
# Whether a cheaper path to an already closed node reopens that node.
PATHFINDING_REOPEN_CLOSEDNODES = False
# Tolerance, in cells, below which a freshly searched route is treated as the existing one.
PATHFINDING_SAMEPATH_EPSILON = 3
# Whether the newer route search is in use.
NEW_PATHFINDING_CODE = True
# Whether route cell ids carry a lane id.
DISABLE_PATH_LINEID = True

# --- Dynamic occlusions (the per-match overlay stamped over building footprints) ---

# Whether buildings stamp their footprints into the cost overlay at all.
PATHFINDING_DYNAMIC_OCCLUSIONS = True
# Whether only friendly buildings occlude cells for a given unit.
PATHFINDING_FRIENDLYONLY_OCCLUSIONS = True

# --- Endpoint selection near the target --------------------------------------------

# Whether a flying unit's stopping cell avoids water.
KS_POS_TO_TARGET_FLYING_NO_WATER = True
# Whether a ground unit's stopping cell avoids occupied building cells.
KS_POS_TO_TARGET_GROUND_AVOID_BUILDINGS = True

# --- Sight and range ----------------------------------------------------------------

# Whether a unit's own collision radius is added to its attack and sight radii.
ADD_CHARACTER_RANGE_TO_RADIUS = True
# Extra sight range, in game units, toward buildings.
EXTRA_SIGHT_RANGE_TO_BUILDING = 0
# Extra sight range, in game units, toward crown towers.
EXTRA_SIGHT_RANGE_TO_CROWN_TOWERS = 2000
# Extra range, in game units, allowed before a unit gives up a target it already has.
LOGIC_RANGE_EXTENSION_TO_KEEP_TARGET = 25
# How much closer, in game units, a continuous-damage attacker moves toward its target.
LOGIC_CHARACTER_CONTINUOUS_DAMAGE_ATTACK_CLOSER = 500
# How long, in milliseconds, an entity counts as finishing an attack. The entity state
# visit adds one tick per visit and clears the latch on the first visit that carries the
# total past this, so the latch survives five ticks and clears on the sixth.
ATTACK_FINISH_TIME_MS = 250

# --- Movement and target selection rules ---------------------------------------------

# Whether a spawn-pathfinding unit's arrival radius is derived from its speed.
LOGIC_SPAWN_PATHFIND_REACHED_RADIUS_FROM_SPEED = True
# Whether a unit defending a touchdown lane is restricted to that side of the arena.
LOGIC_TOUCHDOWN_RESTRICTED_SIDE_MOVEMENT = True
# Whether a unit routing backwards first tries to keep the target it already has.
LOGIC_PATHFIND_BACKWARDS_TRY_KEEP_TARGET = True
# Whether default tower targeting compares x positions rather than lanes.
LOGIC_XPOS_BASED_TOWER_TARGETING = True
# Whether default target selection scores candidates by matching lane id.
LOGIC_DEFAULT_TARGET_USE_LANE_ID = False
# Whether princess towers are always preferred as the default target.
LOGIC_PRINCESS_TOWERS_ALWAYS_AS_DEFAULT_TARGET = True
