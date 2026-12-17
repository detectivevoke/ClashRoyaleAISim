"""Evolution behaviours, registered into ``crsim.evolution``'s registry.

``table`` carries the live ``spells_evolved`` rows; ``behaviours`` the generic column
behaviours (BuffWhenNotAttacking, BuffAfterHits, projectile impact spawns and chains,
attack sequences by range, attack-action area effects) that evolutions are built from;
``cheap`` registers the rows-plus-columns evolutions of the development notes section 1.2
(Knight, Barbarians, Bats, Skeletons, Mortar, Bomber, Archers, Royal Giant, Mirror).

A new evolution module defines an ``Evolution`` subclass (or combines the behaviours) and
calls ``crsim.evolution.register``; add its import to ``load_builtin`` so every battle
sees it.
"""


_SKIPPED = frozenset(("table", "behaviours"))


def load_builtin():
    """Imports every module of this package. A module that defines its own
    ``register(registry)`` function is handed ``crsim.evolution.REGISTRY``; one that
    registers at import (``cheap``, with the class decorator) needs nothing more."""
    import importlib
    import pkgutil

    from ..evolution import REGISTRY
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        if info.name in _SKIPPED or info.name.startswith("_"):
            continue
        module = importlib.import_module("%s.%s" % (__name__, info.name))
        hook = getattr(module, "register", None)
        if callable(hook) and getattr(hook, "__module__", None) == module.__name__:
            hook(REGISTRY)
