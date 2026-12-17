# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/GridEntityState.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The seventeen states a grid entity can be in, and the state masks that gate movement.

A state is a small integer between 0 and 16. It decides whether the entity asks for
a route, how fast it may move this tick, whether it may turn to face its direction
of travel, and whether it takes part in pushing and avoidance. The gate masks are
indexed by state: bit ``n`` of a mask is set when state ``n`` is gated. They only
cover states 0..13, because no gate rejects the three states above that.
"""

# Holding position: no movement, but the entity may still attack from where it stands.
STANDING = 0
# Walking along a route.
MOVING = 1
# Attacking a target; the entity does not move while in this state.
ATTACKING = 2
# Running a dash.
DASHING = 3
# Counting down the deploy time after being placed; no component runs.
DEPLOYING = 4
# Following a jump arc, for example over the river.
JUMPING = 5
# Routing to a spawn destination, at the spawn pathfinding speed.
SPAWN_PATHFIND = 6
# Routing to a mid-match destination, at the in-game pathfinding speed.
INGAME_PATHFIND = 7
# Being set up as a clone; treated like a deploy countdown.
CLONE_SETUP = 8
# Morphing into another character; both component visits return immediately.
MORPHING = 9
# Casting an ability.
CASTING = 10
# Staggered before deployment starts; only the stagger countdown runs.
WAITING_TO_DEPLOY = 11
# Removed from play while following another entity's position.
FOLLOWING_REMOVED = 12
# The building form of FOLLOWING_REMOVED.
FOLLOWING_REMOVED_BUILDING = 13
# Components disabled; nothing on the routing paths reaches this state.
COMPONENTS_DISABLED = 14
# A second route-following state. It routes like MOVING but with the default cell cost
# and without a push gate; what puts an entity into it is not established.
ROUTE_FOLLOWING_ALTERNATE = 15
# Counting down the follow-up of an ability.
ABILITY_FOLLOW_UP = 16

# Highest state value that exists.
MAX_STATE = ABILITY_FOLLOW_UP

# States whose movement budget is zero: standing, attacking, deploying, casting and the
# two removed-and-following states.
SPEED_ZERO_STATES = 0x3415
# States in which displacement may not update the entity's facing: the speed-zero states
# plus clone setup.
FACING_GATE_MASK = 0x3515
# States in which the follower does not run the avoidance handler.
AVOIDANCE_GATE_MASK = 0x35ED
# States in which the follower does not run the push pass.
PUSH_GATE_MASK = 0x3140
# States in which the state visit accumulates into the deployment delay timer instead of
# the ordinary elapsed-time field: deploying, spawn pathfinding and waiting to deploy.
DELAY_SKIP_MASK = 0x850


def in_mask(state, mask):
    """True when the given state is selected by a gate mask; states above 13 are never selected."""
    return 0 <= state <= 13 and ((mask >> state) & 1) != 0
