# The play-line provenance check the fold never made (docs/CONTRACT.md D10).
#
# PERCEPTION_BRIDGE_REQUIREMENTS §1.1: a PlayEvent's ``source`` is one of
# "vision" | "human" | "inferred" and ``confidence`` is a probability.
# BRIDGE_API says every payload is validated before a tick is folded, and
# vision/harness/events.validate refuses anything else, but the fold never read
# either field, so ``source="camera"`` or ``conf=7`` folded silently and the two
# sides of the boundary disagreed on which lines are valid.
#
# The rules are vision's own, so one corpus gets one answer on both sides
# (events.validate, lines 571-579): a missing field takes the documented default
# ("vision", 1.0); the wire name ``conf`` wins over §1.1's ``confidence`` when
# both are present; a number is an int or a float but never a bool; NaN is not
# in [0, 1].
"""Refuse a play line whose ``source``/``confidence`` §1.1 does not allow."""

SOURCES = ("vision", "human", "inferred")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_play_provenance(event):
    """Raise ``ValueError`` for a play line outside §1.1's source/confidence.

    Returns ``(source, confidence)`` for a valid line, with the defaults filled.
    """
    source = event.get("source", "vision")
    if source not in SOURCES:
        raise ValueError("play event source must be one of %s, got %r"
                         % (", ".join(SOURCES), source))
    conf = event.get("conf", event.get("confidence", 1.0))
    if not _is_number(conf):
        raise ValueError("play event confidence must be a number in [0, 1], got %r"
                         % (conf,))
    if not 0.0 <= float(conf) <= 1.0:
        raise ValueError("play event confidence must be in [0, 1], got %r" % (conf,))
    return source, float(conf)
