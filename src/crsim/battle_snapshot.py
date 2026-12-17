"""Fast, exact snapshots of a battle object graph (Bridge.fork / snapshot_state).

A snapshot is the graph pickled once by the C pickler; a restore unpickles it.
Both run almost entirely in C, which is what makes a fork several times cheaper
than ``copy.deepcopy`` (a Python call per object and per field). The result is the
same graph a deep copy gives (test_fork_fidelity compares the two):

* module-level read-only data (card rows, ability rows, tower troops, the default
  timeline, ...; bridge._shared_constants) is shared, not copied: those objects are
  pre-loaded into the pickler's and the unpickler's memo, so a reference to one is
  written as a memo index and read back as the very same object;
* the arena tile map is copied (a fork owns its terrain), as are the grid words;
* a closure over battle objects (``<locals>`` with cells or defaults) is rebuilt
  with the same code and globals and its cells / defaults restored through the
  pickle, so it acts on the restored objects; any other function, a module, a
  registered Evolution singleton and a class defined in a function are shared;
* the maps keyed by ``id(entity)`` (Battle.views, each SelectionChain's views,
  the spatial index's slots) are re-keyed to the restored entities;
* the route search's scratch buffers are replaced by fresh, empty ones.

Shared objects that cannot be pickled (functions, modules, ...) travel beside the
bytes in the snapshot's ``extern`` list. A snapshot is immutable: restoring it any
number of times gives independent graphs, and stepping the source afterwards does
not change it. It is valid only inside the process that made it.

Protocol 3 is used on purpose: protocols 4 and 5 number memo entries implicitly
(MEMOIZE), which does not survive a pre-loaded unpickler memo (CPython's
``Unpickler.memo`` setter does not carry the memo length), while protocol 3 writes
every index explicitly (BINPUT / LONG_BINPUT).
"""

from array import array
import gc
import io
import pickle
import struct
import sys
import threading
import types

from . import cell_grid as _cell_grid
from . import entity as _entity
from . import evolution as _evolution
from . import targeting as _targeting
from . import tilemap as _tilemap
from ._cext import fill_attributes as _c_fill_attributes
from ._cext import fill_object as _c_fill_object
from ._cext import slot_offset as _c_slot_offset
from ._cext import take_slots as _c_take_slots
from .route_search import _Buffers

PROTOCOL = 3

_LOCAL = threading.local()      # .extern of the restore in progress


class _Unbound:
    """Stands for an empty closure cell."""

    def __reduce__(self):
        return (_unbound, ())


_UNBOUND = _Unbound()


def _unbound():
    return _UNBOUND


def _extern(index):
    return _LOCAL.extern[index]


def _closure(index, cells):
    template = _LOCAL.extern[index]
    clone = types.FunctionType(template.__code__, template.__globals__, template.__name__,
                               None, tuple(types.CellType() for _ in range(cells))
                               if cells else None)
    clone.__qualname__ = template.__qualname__
    return clone


def _fill_closure(fn, state):
    contents, defaults, kwdefaults, attributes = state
    if defaults is not None:
        fn.__defaults__ = defaults
    if kwdefaults is not None:
        fn.__kwdefaults__ = kwdefaults
    if attributes:
        fn.__dict__.update(attributes)
    for cell, value in zip(fn.__closure__ or (), contents):
        if value is not _UNBOUND:
            cell.cell_contents = value


def _bind(fn, owner):
    return types.MethodType(fn, owner)


def _blank(cls):
    return cls.__new__(cls)


def _set_attributes(obj, attributes):
    # Interned names, as setattr and the pickle's own BUILD give: attribute reads
    # of a dict with plain string keys are slower.
    intern = sys.intern
    obj.__dict__.update({intern(key): value for key, value in attributes.items()})


if _c_fill_attributes is not None:
    _set_attributes = _c_fill_attributes            # noqa: F811 - the same, in C


def _fill_views(obj, state):
    attributes, pairs = state
    attributes["views"] = {id(key): value for key, value in pairs}
    _set_attributes(obj, attributes)


def _fill_root(obj, attributes):
    _set_attributes(obj, attributes)


def _fill_chain(obj, state):
    attributes, order = state
    _set_attributes(obj, attributes)
    _LOCAL.chains.append((obj, order))      # its views: after the load (restore)


def _fill_index(obj, state):
    attributes, slots, size, filled = state
    cells = [[] for _ in range(size)]
    for flat, bucket in filled:
        cells[flat] = bucket
    attributes["cells"] = cells
    entities = attributes["entities"]
    attributes["_slots"] = {id(entities[slot]): slot for slot in slots}
    _set_attributes(obj, attributes)


# Plain instances of this package's classes, with the C module: the slots as a tuple in
# the layout's order, the instance dict as a list of names (one per snapshot and set of
# names) and a tuple of values. Pickle's own form spells every name of every object.

_LAYOUTS = {}


def _layout(cls):
    """The offsets of ``cls``'s slots as int64 bytes, or None for a class with a say in its
    own pickling, or with a base outside the package."""
    if _c_fill_object is None or cls.__setattr__ is not object.__setattr__ or any(
            getattr(cls, name, None) is not getattr(object, name, None)
            for name in ("__reduce_ex__", "__reduce__", "__getstate__", "__setstate__",
                         "__new__", "__getnewargs__", "__getnewargs_ex__")):
        return None
    offsets = array("q")
    for base in cls.__mro__[:-1]:
        if type(base) is not type or not base.__module__.startswith("crsim"):
            return None
        offsets.extend(_c_slot_offset(member) for member in vars(base).values()
                       if type(member) is types.MemberDescriptorType)
    return None if -1 in offsets else offsets.tobytes()


def _fill_object(obj, state):
    cls = type(obj)
    try:
        offsets = _LAYOUTS[cls]
    except KeyError:
        offsets = _LAYOUTS[cls] = _layout(cls)
    _c_fill_object(obj, offsets, _UNBOUND, *state)


def _reduce_object(pickler, obj):
    cls = type(obj)
    attributes = getattr(obj, "__dict__", None)
    names = values = None
    if attributes:
        values = tuple(attributes.values())
        names = tuple(attributes)
        names = pickler.names.setdefault(names, list(names))
    return (_blank, (cls,), (_c_take_slots(obj, _LAYOUTS[cls], _UNBOUND), names, values),
            None, None, _fill_object)


# -- per-type reductions -------------------------------------------------------------
# An attribute that is rebuilt rather than stored leaves None in its place, so the
# restored object lists its attributes in the source's order.

def _reduce_chain(pickler, chain):
    # Every chain holds nearly every view, each in its own order: a chain stores only
    # positions in the snapshot's one list of views, which is pickled after the graph.
    attributes = dict(chain.__dict__)
    attributes["views"] = None
    number = pickler.view_number
    order = array("i", [number(view) for view in chain.views.values()]).tobytes()
    return (_blank, (type(chain),), (attributes, order), None, None, _fill_chain)


def _reduce_battle(pickler, battle):
    attributes = dict(battle.__dict__)
    pairs = [(unit.entity, unit) for unit in battle.views.values()]
    attributes["views"] = None
    return (_blank, (type(battle),), (attributes, pairs), None, None, _fill_views)


def _reduce_index(pickler, index):
    # The bucket grid is mostly empty lists: only the filled buckets are stored.
    # The per-column view is a cache the next query rebuilds from the buckets.
    attributes = dict(index.__dict__)
    slots = list(index._slots.values())
    cells = index.cells
    attributes["_slots"] = attributes["cells"] = attributes["_columns"] = None
    filled = [(flat, bucket) for flat, bucket in enumerate(cells) if bucket]
    return (_blank, (type(index),), (attributes, slots, len(cells), filled),
            None, None, _fill_index)


def _fill_packed(obj, state):
    attributes, packed = state
    for name in packed:
        words = array("q")
        words.frombytes(attributes[name])
        attributes[name] = words.tolist()
    _set_attributes(obj, attributes)


def _reduce_packed(names):
    """A reduction storing the int-list attributes ``names`` as int64 bytes (C
    speed both ways instead of one opcode per int); a list holding a value that
    does not fit stays a list."""
    def reduce(pickler, obj):
        attributes = dict(obj.__dict__)
        packed = []
        for name in names:
            words = attributes[name]
            if type(words) is list:
                try:
                    attributes[name] = array("q", words).tobytes()
                except (OverflowError, TypeError):
                    continue
                packed.append(name)
        return (_blank, (type(obj),), (attributes, tuple(packed)), None, None, _fill_packed)
    return reduce


_reduce_grid = _reduce_packed(("current", "previous"))
_reduce_tile_map = _reduce_packed(("_bits", "_road_cells"))


def _reduce_buffers(pickler, buffers):
    return (_Buffers, ())


def _reduce_shared(pickler, obj):
    return pickler.extern_ref(obj)


def _reduce_function(pickler, fn):
    if id(fn) in _HELPERS:
        return NotImplemented
    closure = fn.__closure__
    defaults = fn.__defaults__
    kwdefaults = fn.__kwdefaults__
    if not (closure or defaults or kwdefaults) or "<locals>" not in fn.__qualname__:
        return pickler.extern_ref(fn)
    contents = []
    for cell in closure or ():
        try:
            contents.append(cell.cell_contents)
        except ValueError:
            contents.append(_UNBOUND)
    return (_closure, (pickler.extern_index(fn), len(closure or ())),
            (tuple(contents), defaults, kwdefaults, fn.__dict__ or None),
            None, None, _fill_closure)


def _reduce_method(pickler, method):
    # Not pickle's own getattr(self, name): an instance attribute may shadow the name.
    return (_bind, (method.__func__, method.__self__))


def _reduce_type(pickler, cls):
    if "<locals>" in cls.__qualname__:
        return pickler.extern_ref(cls)
    return NotImplemented


_HELPERS = frozenset(id(fn) for fn in (_unbound, _extern, _closure, _fill_closure, _bind, _blank,
                                       _set_attributes, _fill_views, _fill_index,
                                       _fill_packed, _fill_chain, _fill_root,
                                       _fill_object))


def _handler_for(cls):
    if cls is types.FunctionType:
        return _reduce_function
    if cls is types.MethodType:
        return _reduce_method
    if cls is types.ModuleType:
        return _reduce_shared
    if cls is type:
        return _reduce_type
    if issubclass(cls, _targeting.SelectionChain):
        return _reduce_chain
    if issubclass(cls, _entity.SpatialIndex):
        return _reduce_index
    if cls is _Buffers:
        return _reduce_buffers
    if cls is _cell_grid.CellGrid:
        return _reduce_grid
    if cls is _tilemap.TileMap:
        return _reduce_tile_map
    if issubclass(cls, _evolution.Evolution):
        return _reduce_shared       # registered singletons (Evolution.__deepcopy__)
    from .battle import Battle
    if issubclass(cls, Battle):
        return _reduce_battle
    _LAYOUTS[cls] = _layout(cls)
    return None if _LAYOUTS[cls] is None else _reduce_object


_HANDLERS = {}


class _Pickler(pickle.Pickler):

    def __init__(self, stream, table, root, root_state):
        super().__init__(stream, PROTOCOL)
        self.memo = table.pickler_memo
        self.extern = []
        self._extern_at = {}
        self._root = root
        self._root_state = root_state
        self.view_pairs = []            # (entity, view) of every chain's views
        self._view_at = {}
        self.names = {}                 # the attribute names of an instance dict: one list

    def view_number(self, view):
        index = self._view_at.get(id(view))
        if index is None:
            index = self._view_at[id(view)] = len(self.view_pairs)
            self.view_pairs.append((view.entity, view))
        return index

    def extern_index(self, obj):
        index = self._extern_at.get(id(obj))
        if index is None:
            index = self._extern_at[id(obj)] = len(self.extern)
            self.extern.append(obj)
        return index

    def extern_ref(self, obj):
        return (_extern, (self.extern_index(obj),))

    def reducer_override(self, obj):
        if obj is self._root:
            return (_blank, (type(obj),), self._root_state(obj), None, None, _fill_root)
        cls = type(obj)
        try:
            handler = _HANDLERS[cls]
        except KeyError:
            handler = _HANDLERS[cls] = _handler_for(cls)
        if handler is None:
            return NotImplemented
        return handler(self, obj)


class _TableLoader(pickle.Unpickler):

    def __init__(self, stream, objects):
        super().__init__(stream)
        self._objects = objects

    def persistent_load(self, pid):
        return self._objects[pid]


class Table:
    """The shared objects, pre-loaded at indices 0..n-1 of both memos."""

    def __init__(self, objects):
        self.objects = objects
        pickler = pickle.Pickler(io.BytesIO(), PROTOCOL)
        pickler.memo = {id(obj): (index, obj) for index, obj in enumerate(objects)}
        self.pickler_memo = pickler.memo
        # Unpickler.memo cannot be set from a dict (CPython drops the entries), but
        # it copies another unpickler's memo: load a preamble that memoises each
        # shared object (a persistent id) at its index.
        preamble = bytearray(b"\x80\x03")
        for index in range(len(objects)):
            preamble += b"J" + struct.pack("<i", index) + b"Q"      # BININT, BINPERSID
            preamble += b"r" + struct.pack("<I", index) + b"0"      # LONG_BINPUT, POP
        preamble += b"N."
        loader = _TableLoader(io.BytesIO(bytes(preamble)), objects)
        loader.load()
        self._loader = loader
        self.unpickler_memo = loader.memo


_TABLE = {"source": None, "table": None}


def table_for(shared):
    """The Table for ``shared`` ({id: object}, bridge._shared_constants), built once
    per distinct mapping. Tile maps are left out: a snapshot copies its terrain."""
    if _TABLE["source"] is not shared:
        skip = set()
        for obj in shared.values():
            if isinstance(obj, _tilemap.TileMap):
                skip.add(id(obj))
                skip.update(id(value) for value in vars(obj).values())
        objects = [obj for key, obj in shared.items() if key not in skip]
        _TABLE["table"] = Table(objects)
        _TABLE["source"] = shared
    return _TABLE["table"]


class Snapshot:
    """An immutable, in-process image of an object graph (see the module doc)."""

    __slots__ = ("data", "extern", "table")

    def __init__(self, data, extern, table):
        self.data = data
        self.extern = extern
        self.table = table


def snapshot(root, table, root_state):
    """Snapshot of ``root``'s graph, with ``root_state(root)`` as root's own attributes."""
    stream = io.BytesIO()
    pickler = _Pickler(stream, table, root, root_state)
    pickler.dump(root)
    done, more = 0, True
    while more:                         # views may lead to further chains
        part = pickler.view_pairs[done:]
        pickler.dump(part)
        done += len(part)
        more = len(pickler.view_pairs) > done
        pickler.dump(more)
    return Snapshot(stream.getvalue(), pickler.extern, table)


def restore(snap):
    """A new graph from ``snap``."""
    previous = getattr(_LOCAL, "extern", None), getattr(_LOCAL, "chains", None)
    _LOCAL.extern, _LOCAL.chains = snap.extern, []
    # No collection while the graph is being built: nothing of it is garbage yet.
    collecting = gc.isenabled()
    gc.disable()
    try:
        # A peekable stream: the C unpickler then reads ahead in large blocks
        # instead of calling read() for every opcode.
        unpickler = pickle.Unpickler(io.BufferedReader(io.BytesIO(snap.data), 1 << 17))
        unpickler.memo = snap.table.unpickler_memo
        root = unpickler.load()
        items, more = [], True
        while more:
            items += [(id(entity), view) for entity, view in unpickler.load()]
            more = unpickler.load()
        for chain, order in _LOCAL.chains:
            chain.views = dict(map(items.__getitem__, memoryview(order).cast("i")))
        return root
    finally:
        _LOCAL.extern, _LOCAL.chains = previous
        if collecting:
            gc.enable()
