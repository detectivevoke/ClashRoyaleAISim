"""Optional C builds of the hottest engine loops, with the pure-Python code as fallback.

``tools/build_cext.py`` compiles ``speedups.c`` into ``_speedups`` (git-ignored). The
module is used only when all of these hold, otherwise every name below is None and
the engine runs its Python loops, with identical answers either way:

- it imports;
- its ``ABI_VERSION`` equals :data:`ABI_VERSION` here (bumped with every change to the
  C contract or to the Python loops it mirrors);
- its ``SOURCE_SHA256`` equals the SHA-256 of ``speedups.c`` as it is on disk now (line
  endings normalised), so a module compiled from an older copy of the source is refused
  rather than silently running old logic;
- the environment variable ``CRSIM_PURE_PYTHON`` is unset or empty.

:data:`STATUS` says which case applied.
"""

import hashlib
import os
import warnings

ABI_VERSION = 6

route_search = None
spatial_query = None
target_validate = None
target_scan = None
reference_in_range = None
default_target_xpos = None
index_rebuild = None
index_columns = None
index_views = None
box_query = None
movement_setup = None
movement_visit = None
targeting_setup = None
targeting_visit = None
step_setup = None
overlay_build = None
zero_list = None
units_tick = None
units_settled = None
units_undecayed = None
undecided = None
clock_advance = None
side_visit = None
fill_attributes = None
units_having = None
slot_offset = None
take_slots = None
fill_object = None
STATUS = "not loaded"


def source_sha256():
    """The hash the build embeds: SHA-256 of speedups.c with CRLF read as LF."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "speedups.c")
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def check(module):
    """"loaded" when ``module`` may be used, else why it is refused."""
    abi = getattr(module, "ABI_VERSION", None)
    if abi != ABI_VERSION:
        return "refused: ABI_VERSION %r, expected %d (rebuild with tools/build_cext.py)" % (
            abi, ABI_VERSION)
    try:
        expected = source_sha256()
    except OSError:
        return "refused: speedups.c not found to verify the build"
    if getattr(module, "SOURCE_SHA256", None) != expected:
        return "refused: built from another speedups.c (rebuild with tools/build_cext.py)"
    return "loaded"


def _load():
    global route_search, spatial_query, target_validate, target_scan, reference_in_range
    global default_target_xpos, index_rebuild, index_columns, index_views, box_query, STATUS
    global movement_setup, movement_visit, targeting_setup, targeting_visit
    global step_setup, overlay_build, zero_list, units_tick, units_settled
    global units_undecayed, undecided, clock_advance, side_visit, fill_attributes
    global units_having, slot_offset, take_slots, fill_object
    if os.environ.get("CRSIM_PURE_PYTHON"):
        STATUS = "disabled by CRSIM_PURE_PYTHON"
        return
    try:
        from . import _speedups
    except ImportError:
        STATUS = "not built (python tools/build_cext.py)"
        return
    STATUS = check(_speedups)
    if STATUS == "loaded":
        route_search = _speedups.route_search
        spatial_query = _speedups.spatial_query
        target_validate = _speedups.target_validate
        target_scan = _speedups.target_scan
        reference_in_range = _speedups.reference_in_range
        default_target_xpos = _speedups.default_target_xpos
        index_rebuild = _speedups.index_rebuild
        index_columns = _speedups.index_columns
        index_views = _speedups.index_views
        box_query = _speedups.box_query
        movement_setup = _speedups.movement_setup
        movement_visit = _speedups.movement_visit
        targeting_setup = _speedups.targeting_setup
        targeting_visit = _speedups.targeting_visit
        step_setup = _speedups.step_setup
        overlay_build = _speedups.overlay_build
        zero_list = _speedups.zero_list
        units_tick = _speedups.units_tick
        units_settled = _speedups.units_settled
        units_undecayed = _speedups.units_undecayed
        undecided = _speedups.undecided
        clock_advance = _speedups.clock_advance
        side_visit = _speedups.side_visit
        fill_attributes = _speedups.fill_attributes
        units_having = _speedups.units_having
        slot_offset = _speedups.slot_offset
        take_slots = _speedups.take_slots
        fill_object = _speedups.fill_object


_load()
if STATUS.startswith("refused"):
    warnings.warn("crsim._cext: " + STATUS + "; using the pure-Python loops", RuntimeWarning)
