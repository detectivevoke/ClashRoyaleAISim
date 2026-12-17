# Ported from crforge core/src/main/java/org/crforge/core/pathfinding/grid/RouteSearch.java,
# RouteSearchHeap.java and RouteSearchResult.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The grid route search: a weighted best-first search over a row-major array of cell costs.

Cells are identified by their row-major id, ``row * width + column``. A cost of -1
rejects a cell outright; every other cost is a positive weight. Entering a cell costs
that cell's weight times the step factor, 10 for a cardinal step and 14 for a diagonal
one, so the search charges for the cell it moves into and never for the one it leaves.
Diagonals are taken without checking the two cardinal cells beside them, so a route
may cut a corner.

Neighbours are always examined in the same order - up, down, left, right, upper-left,
lower-left, lower-right, upper-right - and that order, together with the tie-breaking
of :class:`RouteSearchHeap`, is what makes the result reproducible.

Two details of the loop are easy to get wrong and both are deliberate: the start cell
is expanded before it is closed, and a node taken off the heap is expanded before the
"have we closed the goal" test, so the goal is always expanded exactly once.
"""

from ._cext import route_search as _c_search
from .fixedmath import i32, isqrt
from .route import Route

# Column step, row step and step factor of each neighbour, in the order they are examined:
# up, down, left, right, upper-left, lower-left, lower-right, upper-right.
NEIGHBOURS = (
    (0, -1, 10),
    (0, 1, 10),
    (-1, 0, 10),
    (1, 0, 10),
    (-1, -1, 14),
    (-1, 1, 14),
    (1, 1, 14),
    (1, -1, 14),
)

# A cell nothing has looked at yet.
UNVISITED = 0
# A cell that is on the heap waiting to be expanded.
OPEN = 1
# A cell that has been expanded.
CLOSED = 2

# The cost-array entry of a cell a search pricing cells on demand has not priced yet:
# never a cost, which is -1 or a positive weight.
UNPRICED = -2147483648


class RouteSearchResult:
    """What one run of the search produced."""

    NEW_NODES = 0
    REFRESHED_NODES = 1
    REOPENED_NODES = 2
    PEAK_OPEN_NODES = 3

    def __init__(self, route, counters, remaining_budget):
        self.route = route
        self.counters = counters
        self.remaining_budget = remaining_budget


class RouteSearchHeap:
    """The heap of open nodes, ordered by an external priority array read live.

    The standard game's heap breaks ties in a particular way and the route a search
    returns depends on it:

    - Insertion swaps a node past its parent only when its priority is strictly lower,
      so nodes that arrive with equal priorities keep the order they arrived in.
    - Removal looks at the right child first and the left child second, each replacing
      the current best only on a strict improvement. When both children tie at a lower
      priority than the parent, the right one is promoted.
    """

    def __init__(self, priority, capacity=16):
        self._priority = priority
        self._nodes = [0] * max(capacity, 1)
        self._size = 0

    def clear(self):
        self._size = 0

    def size(self):
        return self._size

    def is_empty(self):
        return self._size == 0

    def append(self, node):
        if self._size == len(self._nodes):
            self._nodes = self._nodes + list(self._nodes)
        self._nodes[self._size] = node
        self._size += 1

    def add(self, node):
        self.append(node)
        self.sift_up(self._size - 1)

    def sift_up(self, index):
        i = index
        p = self._priority
        nodes = self._nodes
        while i > 0:
            parent = (i - 1) // 2
            if p[nodes[i]] >= p[nodes[parent]]:
                break
            nodes[i], nodes[parent] = nodes[parent], nodes[i]
            i = parent

    def index_of(self, node):
        try:
            return self._nodes.index(node, 0, self._size)
        except ValueError:
            raise RuntimeError("node %d is not in the heap" % node) from None

    def pop(self):
        top = self._nodes[0]
        last = self._nodes[self._size - 1]
        self._size -= 1
        if self._size > 0:
            self._nodes[0] = last
            self._sift_down()
        return top

    def _sift_down(self):
        p = self._priority
        nodes = self._nodes
        i = 0
        while True:
            best = i
            right = 2 * i + 2
            left = 2 * i + 1
            if right < self._size and p[nodes[best]] > p[nodes[right]]:
                best = right
            if left < self._size and p[nodes[best]] > p[nodes[left]]:
                best = left
            if best == i:
                return
            nodes[i], nodes[best] = nodes[best], nodes[i]
            i = best

    def nodes(self):
        return list(self._nodes[: self._size])


class _Buffers:
    """The working arrays of a search, kept to serve the next one.

    The state, parent, carried cost and priority of every cell, the heap of open cells,
    and room for the cost field. A search clears them before it starts, so one set
    serves every search of a battle, one search at a time. Nothing of a search's
    answer refers to them.
    """

    def __init__(self):
        self._cells = -1
        self._states = None
        self._parents = None
        self._carried = None
        self._priority = None
        self._heap = None
        self._cost_field = None

    def prepare(self, cells):
        if self._cells != cells:
            self._cells = cells
            self._states = [0] * cells
            self._parents = [0] * cells
            self._carried = [0] * cells
            self._priority = [0] * cells
            self._heap = RouteSearchHeap(self._priority, 16)
            return
        zeros = [0] * cells
        for arr in (self._states, self._parents, self._carried, self._priority):
            arr[:] = zeros
        self._heap.clear()

    def cost_field(self, cells):
        if self._cost_field is None or len(self._cost_field) != cells:
            self._cost_field = [0] * cells
        return self._cost_field

    def unpriced_cost_field(self, cells):
        field = self.cost_field(cells)
        field[:] = [UNPRICED] * cells
        return field


def heuristic(dx, dy, method, accumulated_heuristic):
    """The estimated remaining cost from a cell to the goal, scaled the same way step costs are.

    Method 3 is ten times the straight-line cell distance. Methods 1 and 2 are ten
    times the longer axis plus four times the shorter one, an octile estimate.
    Method 0, and every method once the accumulated mode is on, is ten times the
    longer axis alone.
    """
    if method == 3 and not accumulated_heuristic:
        return 10 * isqrt(i32(i32(dx * dx) + i32(dy * dy)))
    ax = abs(dx)
    ay = abs(dy)
    if accumulated_heuristic or method == 0:
        return 10 * max(ax, ay)
    if method in (1, 2):
        return 10 * max(ax, ay) + 4 * min(ax, ay)
    raise ValueError("unknown heuristic method: %d" % method)


# (width, height) -> per cell, its in-bounds neighbours in NEIGHBOURS order as
# (cell id, step factor, column, row): the bounds tests of _expand, done once.
_NEIGHBOUR_TABLES = {}


def _neighbour_table(width, height):
    table = _NEIGHBOUR_TABLES.get((width, height))
    if table is None:
        table = []
        for node in range(width * height):
            col = node % width
            row = node // width
            entries = []
            for dc, dr, factor in NEIGHBOURS:
                next_col = col + dc
                next_row = row + dr
                if 0 <= next_col < width and 0 <= next_row < height:
                    entries.append((next_row * width + next_col, factor, next_col, next_row))
            table.append(tuple(entries))
        _NEIGHBOUR_TABLES[(width, height)] = table
    return table


class _Run:
    def __init__(self, width, height, costs, lookup, start, goal, method, weight,
                 accumulated_heuristic, refresh, reopen, buffers):
        cells = width * height
        if width <= 0 or height <= 0 or len(costs) != cells:
            raise ValueError("cost array of %d does not match a %dx%d map" % (len(costs), width, height))
        if start < 0 or start >= cells or goal < 0 or goal >= cells:
            raise ValueError("start %d or goal %d is off the map" % (start, goal))
        self._width = width
        self._height = height
        self._costs = costs
        self._lookup = lookup
        self._start = start
        self._goal = goal
        self._goal_col = goal % width
        self._goal_row = goal // width
        self._method = method
        self._weight = weight
        self._accumulated_heuristic = accumulated_heuristic
        self._refresh = refresh
        self._reopen = reopen
        buffers.prepare(cells)
        self._states = buffers._states
        self._parents = buffers._parents
        self._carried = buffers._carried
        self._priority = buffers._priority
        self._parents[start] = -1
        self._parents[goal] = -1
        self._heap = buffers._heap
        self._counters = [0, 0, 0, 0]

    def run(self, budget):
        # The start expansion, the heap's add / sift_up / pop / sift_down and the
        # neighbour bounds tests are inlined into one loop over local variables,
        # in the same order and with the same tie rules as RouteSearchHeap and
        # _expand (kept below for reference): a node enters with a
        # strict-improvement sift up, removal tests the right child before the
        # left, and only strict improvements move a node.
        remaining = budget
        width = self._width
        costs = self._costs
        lookup = self._lookup
        states = self._states
        parents = self._parents
        carried = self._carried
        priority = self._priority
        heap = self._heap
        nodes = heap._nodes
        size = heap._size
        reopen = self._reopen
        refresh = self._refresh
        weight = self._weight
        method = self._method
        accumulated_heuristic = self._accumulated_heuristic
        goal = self._goal
        goal_col = self._goal_col
        goal_row = self._goal_row
        octile = (not accumulated_heuristic) and method in (1, 2)
        chebyshev = accumulated_heuristic or method == 0
        table = _neighbour_table(width, self._height)
        counters = self._counters
        new_nodes = counters[RouteSearchResult.NEW_NODES]
        refreshed = counters[RouteSearchResult.REFRESHED_NODES]
        reopened = counters[RouteSearchResult.REOPENED_NODES]
        peak = counters[RouteSearchResult.PEAK_OPEN_NODES]
        start = self._start
        node = start
        expanding_start = True
        while True:
            carried_node = carried[node]
            for target, factor, next_col, next_row in table[node]:
                cost = costs[target]
                if cost == UNPRICED and lookup is not None:
                    cost = lookup(next_col, next_row)
                    costs[target] = cost
                if cost == -1:
                    continue
                state = states[target]
                if state == CLOSED and not reopen:
                    continue
                if state == OPEN and not refresh:
                    continue
                accumulated = (carried_node + cost * factor) & 0xFFFFFFFF
                if accumulated >= 0x80000000:
                    accumulated -= 0x100000000
                dx = goal_col - next_col
                dy = goal_row - next_row
                if octile:
                    ax = dx if dx >= 0 else -dx
                    ay = dy if dy >= 0 else -dy
                    estimate_h = (10 * ax + 4 * ay) if ax >= ay else (10 * ay + 4 * ax)
                elif chebyshev:
                    ax = dx if dx >= 0 else -dx
                    ay = dy if dy >= 0 else -dy
                    estimate_h = 10 * (ax if ax >= ay else ay)
                else:
                    estimate_h = heuristic(dx, dy, method, accumulated_heuristic)
                estimate = (accumulated + weight * estimate_h) & 0xFFFFFFFF
                if estimate >= 0x80000000:
                    estimate -= 0x100000000
                if state != UNVISITED and estimate >= priority[target]:
                    continue
                parents[target] = node
                carried[target] = estimate if accumulated_heuristic else accumulated
                priority[target] = estimate
                if state == OPEN:
                    try:
                        i = nodes.index(target, 0, size)
                    except ValueError:
                        raise RuntimeError("node %d is not in the heap" % target) from None
                    refreshed += 1
                else:
                    states[target] = OPEN
                    if size == len(nodes):
                        nodes.extend(nodes)
                    i = size
                    size += 1
                    if state == CLOSED:
                        reopened += 1
                    else:
                        new_nodes += 1
                    if size > peak:
                        peak = size
                # Sift up: past the parent only on a strictly lower priority.
                while i > 0:
                    parent = (i - 1) >> 1
                    parent_node = nodes[parent]
                    if estimate >= priority[parent_node]:
                        break
                    nodes[i] = parent_node
                    i = parent
                nodes[i] = target
            if expanding_start:
                # The start is expanded first and only then closed, so its own
                # neighbours see it open.
                expanding_start = False
                states[start] = CLOSED
                if size == 0:
                    # Nothing around the start could be entered: the start is the whole route.
                    route = Route.of(start)
                    break
            else:
                if remaining > 0:
                    remaining -= 1
                    if remaining == 0:
                        route = None
                        break
                # The goal is expanded before the termination test, so it is always expanded once.
                if states[goal] == CLOSED:
                    route = None
                    break
            if size == 0:
                route = None
                break
            # Pop: the last node replaces the root and sifts down, right child first.
            node = nodes[0]
            size -= 1
            if size > 0:
                moving = nodes[size]
                moving_priority = priority[moving]
                i = 0
                while True:
                    best = i
                    best_priority = moving_priority
                    right = 2 * i + 2
                    left = right - 1
                    if right < size:
                        right_priority = priority[nodes[right]]
                        if best_priority > right_priority:
                            best = right
                            best_priority = right_priority
                    if left < size and best_priority > priority[nodes[left]]:
                        best = left
                    if best == i:
                        break
                    nodes[i] = nodes[best]
                    i = best
                nodes[i] = moving
            states[node] = CLOSED
        heap._nodes = nodes
        heap._size = size
        counters[RouteSearchResult.NEW_NODES] = new_nodes
        counters[RouteSearchResult.REFRESHED_NODES] = refreshed
        counters[RouteSearchResult.REOPENED_NODES] = reopened
        counters[RouteSearchResult.PEAK_OPEN_NODES] = peak
        if route is None:
            route = self._build_route()
        return RouteSearchResult(route, counters, remaining)

    def _expand(self, node):
        # i32(i32(a) + i32(i32(b) * c)) == i32(a + b * c): 32-bit wrapping is
        # arithmetic mod 2**32, so the nested wraps collapse into one, inlined.
        width = self._width
        height = self._height
        col = node % width
        row = node // width
        costs = self._costs
        lookup = self._lookup
        states = self._states
        priority = self._priority
        reopen = self._reopen
        refresh = self._refresh
        carried_node = self._carried[node]
        weight = self._weight
        method = self._method
        accumulated_heuristic = self._accumulated_heuristic
        goal_col = self._goal_col
        goal_row = self._goal_row
        octile = (not accumulated_heuristic) and method in (1, 2)
        chebyshev = accumulated_heuristic or method == 0
        for dc, dr, factor in NEIGHBOURS:
            next_col = col + dc
            next_row = row + dr
            if next_col < 0 or next_col >= width or next_row < 0 or next_row >= height:
                continue
            target = next_row * width + next_col
            cost = costs[target]
            if cost == UNPRICED and lookup is not None:
                cost = lookup(next_col, next_row)
                costs[target] = cost
            if cost == -1:
                continue
            state = states[target]
            if state == CLOSED and not reopen:
                continue
            if state == OPEN and not refresh:
                continue
            accumulated = (carried_node + cost * factor) & 0xFFFFFFFF
            if accumulated >= 0x80000000:
                accumulated -= 0x100000000
            dx = goal_col - next_col
            dy = goal_row - next_row
            if octile:
                ax = dx if dx >= 0 else -dx
                ay = dy if dy >= 0 else -dy
                estimate_h = (10 * ax + 4 * ay) if ax >= ay else (10 * ay + 4 * ax)
            elif chebyshev:
                ax = dx if dx >= 0 else -dx
                ay = dy if dy >= 0 else -dy
                estimate_h = 10 * (ax if ax >= ay else ay)
            else:
                estimate_h = heuristic(dx, dy, method, accumulated_heuristic)
            estimate = (accumulated + weight * estimate_h) & 0xFFFFFFFF
            if estimate >= 0x80000000:
                estimate -= 0x100000000
            if state != UNVISITED and estimate >= priority[target]:
                continue
            self._parents[target] = node
            self._carried[target] = estimate if accumulated_heuristic else accumulated
            priority[target] = estimate
            if state == OPEN:
                self._heap.sift_up(self._heap.index_of(target))
                self._counters[RouteSearchResult.REFRESHED_NODES] += 1
            else:
                states[target] = OPEN
                self._heap.add(target)
                if state == CLOSED:
                    self._counters[RouteSearchResult.REOPENED_NODES] += 1
                else:
                    self._counters[RouteSearchResult.NEW_NODES] += 1
                if self._heap.size() > self._counters[RouteSearchResult.PEAK_OPEN_NODES]:
                    self._counters[RouteSearchResult.PEAK_OPEN_NODES] = self._heap.size()

    def _build_route(self):
        """Walks the parents back from the goal, giving a goal-first route that excludes the start."""
        route = Route()
        node = self._goal
        while self._parents[node] != -1:
            route.add(node)
            node = self._parents[node]
            if route.size() > len(self._states):
                raise RuntimeError("route search produced a cycle of parents")
        return route


def search(width, height, costs, start, goal, method, weight, accumulated_heuristic,
           refresh, reopen, budget, buffers=None):
    """Searches for a route from one cell to another.

    ``costs`` is a row-major list of per-cell costs, -1 for a rejected cell. Returns a
    :class:`RouteSearchResult`.
    """
    if buffers is None:
        buffers = _Buffers()
    return _Run(width, height, costs, None, start, goal, method, weight,
                accumulated_heuristic, refresh, reopen, buffers).run(budget)


def search_with_lookup(width, height, lookup, start, goal, method, weight,
                       accumulated_heuristic, refresh, reopen, budget, buffers):
    """The same search, pricing each cell from ``lookup`` the first time it reaches the cell.

    A search reads the cost of a cell only as a neighbour of one it expands, so it
    prices the cells around its route, not the map. The answer is the one over the
    whole field the lookup gives, as long as the lookup answers the same for a cell
    all through the search.
    """
    if _c_search is not None and (accumulated_heuristic or method in (0, 1, 2)):
        # The optional C build of _Run.run (crsim/_cext): the same loop, cells priced
        # through the same lookup, the same answer. Heuristic method 3 stays here.
        nodes, counters, remaining = _c_search(width, height, None, lookup, start, goal,
                                               method, weight, accumulated_heuristic,
                                               refresh, reopen, budget)
        route = Route()
        route._nodes = nodes
        return RouteSearchResult(route, counters, remaining)
    return _Run(width, height, buffers.unpriced_cost_field(width * height), lookup,
                start, goal, method, weight, accumulated_heuristic, refresh, reopen,
                buffers).run(budget)
