"""``decision.add_lookahead`` over several processes: options x guesses, same outcomes.

Each worker gets the battle itself, not a replayed replica: the bytes of a
``battle_snapshot`` whose shared objects (card rows, ...) are numbered by where they live
(module, name, keys), so the worker's own tables stand in for them. A function the battle
holds travels by name, or as its code when it was defined inside another function.

The parent works too, so ``LookaheadPool(3)`` is two extra processes. The opponent guesses
are drawn in the parent. A position that cannot travel, or a worker that fails, is played
out in the parent and counted in ``fallbacks``.

    pool = LookaheadPool(4)
    add_lookahead(env, team, expert, options, 60, seed, guesses=3, pool=pool)
    pool.close()

Workers see the source tables and globals: a table or a constant patched at run time in
the parent (evolution rows apart, which the battle carries) is not passed on.
"""

import importlib
import marshal
import multiprocessing as mp
import sys
import types

from crsim import abilities, battle_snapshot, bridge as _bridge, evolution, timeline
from crsim.rl import decision as D

_ATOMS = (int, float, str, bool, type(None), bytes)


class NotPortable(Exception):
    """The battle holds something that only means anything in this process."""


# -- shared objects, by where they live ---------------------------------------------------

def _roots():
    """(place, object) of the engine's shared constants, as bridge._shared_constants has them."""
    yield ("timeline",), vars(timeline.DEFAULT_TIMELINE)
    if abilities._LOADED is not None:
        yield ("abilities",), abilities._LOADED[0]
    for name, module in sorted(sys.modules.items()):
        # A battle never points into crsim.rl, whose modules are slow to import.
        if module is None or not (name == "crsim" or name.startswith("crsim.")) \
                or name.startswith(("crsim.rl", "crsim.tests")):
            continue
        for key, value in list(vars(module).items()):
            # Not the private ones: caches filled as the process runs differ per process.
            if key.isupper() and key[0] != "_" and not isinstance(value, (types.ModuleType, type)):
                yield (name, key), value


def _places(wanted):
    """[(object, path)] for the objects of ``wanted`` ({id: object}) reachable by key. Not the
    rows an evolution has added in this process: the battle carries those."""
    found, seen = [], {id(row) for row in evolution._held_rows().values()}
    stack = [(value, place) for place, value in _roots()]
    while stack:
        obj, path = stack.pop()
        if isinstance(obj, _ATOMS) or id(obj) in seen:
            continue
        seen.add(id(obj))
        if id(obj) in wanted:
            found.append((obj, path))
        if isinstance(obj, dict):
            stack.extend((value, path + (key,)) for key, value in obj.items())
        elif isinstance(obj, (list, tuple)):
            stack.extend((value, path + (i,)) for i, value in enumerate(obj))
    return found


def _size(obj):
    size = len(obj) if isinstance(obj, (dict, list, set, frozenset)) else 0
    for kind, rows in evolution._ROW_TABLES.items():
        if rows is obj:
            size -= sum(k == kind for k, _ in evolution._held_rows())
    return type(obj).__qualname__, size


def _resolve(path):
    if path[0] == "timeline":
        obj, keys = vars(timeline.DEFAULT_TIMELINE), path[1:]
    elif path[0] == "abilities":
        obj, keys = abilities._load()[0], path[1:]
    else:
        obj, keys = getattr(importlib.import_module(path[0]), path[1]), path[2:]
    for key in keys:
        obj = obj[key]
    return obj


# -- functions and modules ------------------------------------------------------------------

def _describe(obj):
    if isinstance(obj, types.ModuleType):
        return "module", obj.__name__
    if isinstance(obj, evolution.Evolution) and evolution._REGISTRY.get(obj.card) is obj:
        return "evolution", "crsim.evolution", obj.card          # one per process, without state
    if not isinstance(obj, types.FunctionType):
        raise NotPortable(repr(obj))
    if "<locals>" not in obj.__qualname__:
        try:
            found = sys.modules[obj.__module__]
            for part in obj.__qualname__.split("."):
                found = getattr(found, part)
        except (AttributeError, KeyError):
            found = None
        if found is obj:
            return "name", obj.__module__, obj.__qualname__
        if obj.__closure__ or obj.__defaults__ or obj.__kwdefaults__:
            raise NotPortable(repr(obj))
    # Only the code: a closure's cells and defaults are in the snapshot.
    return "code", obj.__globals__["__name__"], obj.__name__, obj.__qualname__, marshal.dumps(obj.__code__)


def _rebuild(described):
    kind, name = described[:2]
    module = importlib.import_module(name)
    if kind == "module":
        return module
    if kind == "evolution":
        module._ensure_builtin()
        return module._REGISTRY[described[2]]
    if kind == "name":
        for part in described[2].split("."):
            module = getattr(module, part)
        return module
    code = marshal.loads(described[4])
    # A template for battle_snapshot._closure; a function that binds nothing is used as is.
    fn = types.FunctionType(code, vars(module), described[2], None,
                            tuple(types.CellType() for _ in code.co_freevars) or None)
    fn.__qualname__ = described[3]
    return fn


class _Plays:
    """The part of the env that ``search._apply`` uses: what each action decodes to."""

    def __init__(self, decoded):
        self.decoded = decoded

    def decode_action(self, action, team):
        return self.decoded[action]


def _worker(conn):
    table, known = None, {}
    _bridge.Bridge()        # loads what the engine loads on first use (evolutions, ability rows)
    while True:
        try:
            message = conn.recv()
        except EOFError:
            return
        if message is None:
            return
        try:
            if message[0] == "table":
                objects = [_resolve(path) for path, _ in message[1]]
                wrong = [path for obj, (path, size) in zip(objects, message[1]) if _size(obj) != size]
                if wrong:
                    raise NotPortable("shared tables differ: %r" % wrong[:3])
                table = battle_snapshot.Table(objects)
                conn.send(("ok", None))
                continue
            _, data, extern, decoded, jobs, rest = message
            for described in extern:
                if described not in known:
                    known[described] = _rebuild(described)
            start = battle_snapshot.Snapshot(data, [known[d] for d in extern], table)
            conn.send(("ok", _run(_Plays(decoded), start, jobs, rest)))
        except Exception as error:  # reported; the parent plays the share out itself
            conn.send(("error", repr(error)))


def _run(env, start, jobs, rest):
    team, delay_ticks, horizon, base = rest
    return [D._play_out(env, start, team, guess, elixir, actions, delay_ticks, horizon, base)
            for guess, elixir, actions in jobs]


class LookaheadPool:
    def __init__(self, processes):
        context = mp.get_context("spawn")
        self.conns, self.procs = [], []
        self.fallbacks, self.last_error = 0, None
        self._shared = self._table = None
        for _ in range(processes - 1):
            ours, theirs = context.Pipe()
            proc = context.Process(target=_worker, args=(theirs,), daemon=True)
            proc.start()
            theirs.close()
            self.conns.append(ours)
            self.procs.append(proc)

    def _describe_table(self):
        """What the workers must look up to share our constants; None if they already do."""
        shared = _bridge._shared_constants()
        if shared is self._shared:
            return None
        tile_maps = {id(value) for obj in shared.values()
                     if isinstance(obj, battle_snapshot._tilemap.TileMap)
                     for value in (obj, *vars(obj).values())}
        placed = _places({key: obj for key, obj in shared.items() if key not in tile_maps})
        self._table = battle_snapshot.Table([obj for obj, _ in placed])
        self._shared = shared
        return [(path, _size(obj)) for obj, path in placed]

    def _sync_table(self):
        described = self._describe_table()
        if described is None:
            return
        for conn in self.conns:
            conn.send(("table", described))
        for conn in self.conns:
            status, error = conn.recv()
            if status != "ok":
                self._shared = None
                raise NotPortable(error)

    def _pack(self, bridge):
        self._sync_table()
        _bridge._evolution.sync_rows(bridge.battle)
        snap = battle_snapshot.snapshot(bridge, self._table, _bridge._root_state)
        return snap, [_describe(obj) for obj in snap.extern]

    def play_out(self, env, team, samples, actions, delay_ticks, horizon, base):
        """Per sample, ``decision._play_out`` of every action."""
        rest = (team, delay_ticks, horizon, base)
        cells = [(g, i) for g in range(len(samples)) for i in range(len(actions))]
        shares = len(self.conns) + 1
        cuts = [len(cells) * k // shares for k in range(shares + 1)]
        plans = []                       # per share: [(guess number, [action numbers])]
        for low, high in zip(cuts, cuts[1:]):
            plan = {}
            for g, i in cells[low:high]:
                plan.setdefault(g, []).append(i)
            plans.append(list(plan.items()))
        jobs = [[(*samples[g], [actions[i] for i in picked]) for g, picked in plan] for plan in plans]
        try:
            start, extern = self._pack(env.bridge)
            decoded = {a: env.decode_action(a, team) for a in actions if a}
        except (NotPortable, OSError, EOFError) as error:
            self._failed(error)
            start, extern = env.bridge.snapshot_state(), None
        sent = []
        if extern is not None:
            for k, conn in enumerate(self.conns):
                if jobs[k]:
                    try:
                        conn.send(("run", start.data, extern, decoded, jobs[k], rest))
                        sent.append(k)
                    except OSError as error:
                        self._failed(error)
        results = {shares - 1: _run(env, start, _fresh(jobs[-1]), rest)}
        for k in sent:
            try:
                status, answer = self.conns[k].recv()
            except (OSError, EOFError) as error:
                status, answer = "error", repr(error)
            if status == "ok":
                results[k] = answer
            else:
                self._failed(answer)
        ends = [[None] * len(actions) for _ in samples]
        for k, plan in enumerate(plans):
            if k not in results:
                results[k] = _run(env, start, _fresh(jobs[k]), rest)
            for (g, picked), outcomes in zip(plan, results[k]):
                for i, outcome in zip(picked, outcomes):
                    ends[g][i] = outcome
        return ends

    def _failed(self, error):
        self.fallbacks += 1
        self.last_error = str(error)

    def close(self):
        for conn in self.conns:
            try:
                conn.send(None)
            except OSError:
                pass
        for proc in self.procs:
            proc.join(timeout=5)
            if proc.is_alive():
                proc.terminate()


def _fresh(jobs):
    """The delay ticks advance a guess: each share run here gets its own copy."""
    return [(D.copy.deepcopy(guess), elixir, actions) for guess, elixir, actions in jobs]
