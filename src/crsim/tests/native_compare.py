"""Runs every C visit (crsim/_cext) beside the Python visit it replaces, on live battles.

Inside :func:`compare_movement` or :func:`compare_targeting` each visit the C build
takes is undone and run again in Python, and both must leave the same values; one it
declines must have changed nothing. The game goes on from the Python result.
"""

import contextlib
from collections import Counter

from crsim import battle as battle_module
from crsim.route import Route

# Bookkeeping of the Python visits that nothing reads for behaviour: the last movement
# chain, and the timer hook a Python targeting visit sets before it reads it.
IGNORED = frozenset(("chain", "_attack_timers_held"))


def _names(obj):
    names = [name for cls in type(obj).__mro__ for name in getattr(cls, "__slots__", ())
             if name not in ("__dict__", "__weakref__")]
    return names + list(getattr(obj, "__dict__", ()))


def _content(value):
    if type(value) is Route:
        return list(value._nodes)
    if type(value) in (list, dict, set):
        return type(value)(value)
    return None


def capture(objects):
    """Every attribute of ``objects``: {(position, name): (value, copied content)}."""
    return {(i, name): (value, _content(value))
            for i, obj in enumerate(objects) for name in _names(obj)
            if name not in IGNORED and hasattr(obj, name)
            for value in (getattr(obj, name),)}


def restore(objects, saved):
    for i, obj in enumerate(objects):
        for name in list(getattr(obj, "__dict__", ())):
            if name not in IGNORED and (i, name) not in saved:
                delattr(obj, name)
    for (i, name), (value, content) in saved.items():
        if getattr(objects[i], name, None) is not value:
            setattr(objects[i], name, value)
        if type(value) is Route:
            value._nodes[:] = content
        elif type(value) is list:
            value[:] = content
        elif content is not None and value != content:
            value.clear()
            value.update(content)


def differences(a, b):
    """The attributes whose value (or type of value) differs between two captures."""
    out = []
    for key in a.keys() | b.keys():
        (va, ca), (vb, cb) = a.get(key, (None, None)), b.get(key, (None, None))
        if ca is not None or cb is not None:
            same = type(va) is type(vb) and ca == cb
        else:
            same = va is vb or (type(va) is type(vb) and va == vb)
        if not same:
            out.append((key[1], va if ca is None else ca, vb if cb is None else cb))
    return out


@contextlib.contextmanager
def _compare(name, objects_of, run_python):
    """Yields a Counter of visits: "c" (equal to Python), "python" (declined)."""
    native = getattr(battle_module, name)
    if native is None:
        raise RuntimeError("the C build is not loaded")
    counts = Counter()

    def visit(battle, unit, entity, *globals_):
        objects = (entity, unit.movement, unit.target, unit) + objects_of(unit)
        before = capture(objects)
        done = native(battle, unit, entity, *globals_)
        after = capture(objects)
        if not done:
            changed = differences(before, after)
            if changed:
                # Expired buffs may be gone: the Python visit drops them too.
                restore(objects, before)
                unit._refresh_status()
                changed = differences(capture(objects), after)
            if changed:
                raise AssertionError("declined visit changed %r" % changed)
            counts["python"] += 1
            return False
        restore(objects, before)
        setattr(battle_module, name, None)
        try:
            run_python(battle, unit, entity)
        finally:
            setattr(battle_module, name, visit)
        wrong = differences(after, capture(objects))
        if wrong:
            raise AssertionError("%s at %d ms, state %d: (name, C, Python) %r" % (
                unit.card, battle.time_ms, before[0, "state"][0], wrong))
        counts["c"] += 1
        return True

    setattr(battle_module, name, visit)
    try:
        yield counts
    finally:
        setattr(battle_module, name, native)


def compare_movement():
    return _compare("_c_movement_visit", lambda unit: (),
                    lambda battle, unit, entity: battle._movement_visit(unit, entity, False))


def compare_targeting():
    return _compare(
        "_c_targeting_visit",
        lambda unit: (unit.selection, unit.selection.outcome, unit.target.config),
        lambda battle, unit, entity: battle._targeting_visit(unit, entity))
