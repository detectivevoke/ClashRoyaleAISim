"""The one place the engine path builds a numpy random generator.

PERCEPTION_BRIDGE_REQUIREMENTS §2.8: every random path carries a seed. numpy's
``default_rng()`` / ``default_rng(None)`` draws OS entropy, so it is never
called with ``None`` here: an absent seed becomes ``DEFAULT_SEED``, and a run is
a pure function of the seeds it was given. ``test_determinism.UnseededEntropyTest``
scans the engine path for ``numpy.random`` and allows it only in this file.
"""

import numpy as np

#: The seed used when a caller passes none (an unseeded ``CrsimEnv.reset()``,
#: a space shim built without ``seed=``).
DEFAULT_SEED = 0


def rng(seed=None):
    """A ``numpy.random.Generator``; ``None`` means ``DEFAULT_SEED``, never OS entropy.

    ``seed`` may be anything ``default_rng`` accepts except ``None``: an int, a
    sequence of ints, or a ``SeedSequence``.
    """
    return np.random.default_rng(DEFAULT_SEED if seed is None else seed)


def spawn_seeds(seed, n):
    """``n`` independent 32-bit seeds derived from ``seed`` (``SeedSequence.spawn``)."""
    base = DEFAULT_SEED if seed is None else seed
    return [int(s.generate_state(1)[0]) for s in np.random.SeedSequence(base).spawn(n)]
