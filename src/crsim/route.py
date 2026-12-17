# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/Route.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""A grid route as a growable list of row-major cell ids, stored destination first.

Element 0 is the goal cell and the last element is the next waypoint the unit walks
toward. Following a route therefore consumes it from the back: :meth:`Route.pop`
removes the next waypoint in constant time, and the route is exhausted once it is
empty. Nothing inverts or normalizes the order; code that wants the goal reads
``get(0)`` and code that wants the next waypoint reads :meth:`Route.last`.

A cell id is ``row * grid_width + column``, so a route is meaningful only together
with the width of the grid it was searched on.
"""


class Route:
    """A plain mutable container with no routing logic of its own. Not thread safe."""

    def __init__(self, initial_capacity=16):
        if initial_capacity < 0:
            raise ValueError("negative capacity: %d" % initial_capacity)
        self._nodes = []

    @staticmethod
    def of(*goal_first_nodes):
        route = Route()
        for node in goal_first_nodes:
            route.add(node)
        return route

    def __len__(self):
        return len(self._nodes)

    def size(self):
        """Number of cells still on the route."""
        return len(self._nodes)

    def is_empty(self):
        """True when no cells are left, which is how 'no route' is represented."""
        return not self._nodes

    def get(self, index):
        """The cell id at the given position, counted from the goal."""
        if index < 0 or index >= len(self._nodes):
            raise IndexError("index %d out of bounds for size %d" % (index, len(self._nodes)))
        return self._nodes[index]

    def last(self):
        """The next waypoint, which is the element furthest from the goal."""
        if not self._nodes:
            raise RuntimeError("route is empty")
        return self._nodes[-1]

    def set(self, index, node):
        if index < 0 or index >= len(self._nodes):
            raise IndexError("index %d out of bounds for size %d" % (index, len(self._nodes)))
        self._nodes[index] = node

    def add(self, node):
        """Appends a cell id; callers build a route goal first."""
        self._nodes.append(node)

    def pop(self):
        """Removes and returns the next waypoint, the element furthest from the goal."""
        if not self._nodes:
            raise RuntimeError("route is empty")
        return self._nodes.pop()

    def clear(self):
        self._nodes.clear()

    def copy(self):
        """Returns an independent copy, used where a route is kept aside and possibly restored."""
        return Route.of(*self._nodes) if self._nodes else Route()

    def copy_from(self, other):
        """Replaces this route's contents with another route's, leaving the other untouched."""
        self._nodes = list(other._nodes)

    def to_array(self):
        """The cell ids as a fresh list, goal first."""
        return list(self._nodes)

    def __eq__(self, other):
        return isinstance(other, Route) and self._nodes == other._nodes

    def __hash__(self):
        return hash(tuple(self._nodes))

    def __repr__(self):
        return "Route(goalFirst=%r)" % self._nodes
