# A folded multi-unit play places the card's whole formation (docs/CONTRACT.md D3).
#
# VISION_PLAN §5.5 / vision/harness/events.MULTI_UNIT_CARDS: one log line is one
# card play, and a Skeleton Army play is 15 bodies.  BRIDGE_API §2.1's `inject`
# places exactly one body, and the fold called it for every play, so the board
# held one Skeleton where the camera saw an army.
#
# The formation is `Battle.play_card`'s (battle.py, the block after "spawn =
# (SPAWN.get(card) ..."), itself ported from crforge CardPlacement.java:173-215
# and Formation.java:66-157 @ 1f4243c4aec474199ba83edc329b651686c350c6.  The
# per-unit offset is formation.offset, the same function play_card calls;
# tests/test_bridge_contract.py pins it body-for-body against `play_card`.
"""Place a card play's formation through the bridge, without the deck."""

from . import state as S
from .battle import HEIGHT, TICK_MS, WIDTH, Unit
from .card_aliases import legacy_play_row, play_row, shipped_card
from .card_data import CARDS as CURATED
from .card_data import SPAWN
from .card_data_all import CARDS as ALL_CARDS
from .card_data_all import PROJECTILES, SPAWN_ALL, SPELL_CARDS, SPELLS
from .card_data_all import resolve as resolve_row
from .deploy import select as initial_delay
from .deploy_mask import OK as DEPLOY_OK
from .deploy_mask import board_from_battle as deploy_board
from .deploy_mask import place as deploy_place
from .formation import offset as formation_offset
from .lane import lane as assign_lane

# bridge.ARENA_WIDTH / ARENA_HEIGHT (bridge.TILE = 500 units per cell).
ARENA_WIDTH = WIDTH * 500
ARENA_HEIGHT = HEIGHT * 500


def spawn_spec(card):
    """The spawn entry a play of `card` uses, or None.

    `Battle.play_card` reads ``SPAWN.get(card) or SPAWN_ALL.get(card) or
    SPAWN.get(row) or SPAWN_ALL.get(row)``.  A vision key (``skeleton-army``)
    is in neither table and its row (``Skeleton``) is the *Skeletons* entry, so
    the shipped card name the key means is tried between the two.
    """
    if not isinstance(card, str):
        return None
    names = [card]
    shipped = shipped_card(card)
    if shipped is not None:
        names.append(shipped)
    try:
        names.append(play_row(card))
    except KeyError:
        pass
    for name in names:
        spec = SPAWN.get(name) or SPAWN_ALL.get(name)
        if spec:
            return spec
    return None


def body_count(spec):
    """How many bodies a spawn entry makes."""
    if not spec:
        return 0
    groups = spec.get("children")
    if groups is None:
        return spec.get("count", 1) or 1
    return sum(children for _name, children, _delay in groups)


def is_formation(card):
    """True when a play of `card` is more than one body (and not a spell)."""
    if not isinstance(card, str):
        return False
    try:
        row = play_row(card)
    except KeyError:
        return False
    if (row in SPELL_CARDS or row in PROJECTILES
            or row in ("FireballSpell", "LogProjectileRolling")):
        return False
    return body_count(spawn_spec(card)) > 1


def needs_caster(card):
    """True for a spell the engine fires as a projectile from its King."""
    try:
        row = card_name_row(card)
    except KeyError:
        return False
    if row in ("FireballSpell", "LogProjectileRolling") or row in PROJECTILES:
        return True
    return row in SPELL_CARDS and bool(SPELLS.get(row, {}).get("projectile"))


def card_name_row(card):
    """`play_row` for a spelling, the shipped row for an id."""
    if isinstance(card, int) and not isinstance(card, bool):
        return legacy_play_row(card)
    return play_row(card)


def deploy_point(battle, team, card, x, y):
    """``(x, y, interval)``: where `Battle.play_card` centres a play at (x, y).

    `play_card` runs the card's deploy mask (deploy_mask.place): the point is
    snapped onto the deploy grid and the ground bodies are clamped into the
    placed point's column interval.  `inject` bypasses the deployment rule,
    so both apply only where the seen point is inside the side's deploy area
    (the card-blind raw-point rule, `Battle.can_place_troop`); a camera point
    the engine would refuse or drag back across the river keeps every body
    around the seen point, unclamped.
    """
    if not battle.can_place_troop(team, x, y):
        return x, y, None
    try:
        placement = deploy_place(team, card, x, y, deploy_board(battle))
    except (KeyError, TypeError, ValueError):
        return x, y, None
    if placement.code != DEPLOY_OK:
        return x, y, None
    return placement.x, placement.y, placement.interval


def formation(battle, team, card, x, y):
    """``[(body_row, x, y, wait_ms), ...]`` for a play of `card` at `(x, y)`.

    Exactly `Battle.play_card`'s placement for the same spelling, with one
    difference: `inject` bypasses the deployment rule, so the deploy-column
    clamp (CardPlacement.java:210-212) applies only where `play_card` would
    have accepted the play.  A point outside the deploy area (a play the camera
    saw that the engine would refuse) keeps every body around the seen point.
    """
    spec = spawn_spec(card) or {"count": 1, "radius": 0, "delay": 0}
    body = card
    count = spec.get("count", 1) or 1
    radius = spec.get("radius", 0) or 0
    groups = spec.get("children")
    if groups is None:
        try:
            body = play_row(card)
        except KeyError:
            body = card
        groups = [(body, count, 0)]
    first_data = CURATED.get(groups[0][0]) or ALL_CARDS.get(groups[0][0]) or {}
    if not radius:
        radius = (first_data.get("spawn_radius", 0) or 0
                  or first_data.get("collision_radius", 0) or 0)
    spacing = spec.get("delay", 0) or 0
    second_spacing = spec.get("delay_second", 0) or 0
    width = spec.get("width", 0) or 0
    angle_shift = first_data.get("spawn_angle_shift", 0) or 0
    x, y, interval = deploy_point(battle, team, card, x, y)
    origin_lane = assign_lane(battle.tile_map, x, y, -1, 0)
    secondary = sum(children for _, children, _ in groups[1:]) if len(groups) > 1 else 0
    primary = groups[0][1] if groups else count
    placed = []
    offset = 0
    for name, children, _extra_delay in groups:
        child_data = CURATED.get(name) or ALL_CARDS.get(name) or {}
        flying = (child_data.get("flying_height", 0) or 0) > 0
        for i in range(children):
            index = offset + i
            dx, dy = formation_offset(index, primary, secondary, radius, width,
                                      team, origin_lane, angle_shift)
            px = x + dx
            py = y + dy
            if interval is not None and not flying:
                py = min(py, interval[1]) if py > interval[0] else interval[0]
            px = min(max(px, 250), WIDTH * 500 - 250)
            py = min(max(py, 250), HEIGHT * 500 - 250)
            _, wait_ms = initial_delay(
                index, primary, first_data.get("deploy_time", 0) or 0, spacing,
                second_spacing, bool(first_data.get("is_building", False)), 0)
            placed.append((name, px, py, wait_ms if wait_ms > 0 else 0))
        offset += children
    return placed


def _set_elapsed(bridge, unit, wait_ms, deploy_ticks, fresh):
    """Spend the observed elapsed time on the body's stagger, then its deploy."""
    elapsed_ms = deploy_ticks * TICK_MS
    left_wait = max(0, wait_ms - elapsed_ms)
    spent_on_deploy = max(0, elapsed_ms - wait_ms)
    bridge._set_deploy_elapsed(unit, spent_on_deploy // TICK_MS, fresh=fresh)
    if fresh and left_wait > 0:
        unit.wait_countdown = left_wait
        unit.entity.state = S.WAITING_TO_DEPLOY


def inject_play(bridge, team, card, x, y, deploy_ticks=0, evolved=False, body=None):
    """Fold one play: the card's formation, or `inject` for a one-body card.

    ``evolved`` (a play line's ``evolved: true``, docs/CONTRACT.md): the play is the
    card's evolution, folded as `Battle.play_card`'s evolved play places it - the
    formation's bodies become the evolved rows (Royal Recruits, Barbarians, Bats, ...),
    or the evolution makes the bodies itself (Skeleton Army's soldiers and general);
    a one-body card is `inject_evolved`.

    The card is resolved once, through `card_aliases.play_row`, so every
    spelling of one card folds to the same row(s).  Returns the list of unit
    ids placed or updated (``[]`` for a spell).  The checks, the level lookup
    and the §2.1 re-inject rule are `inject`'s: each body re-seen within one
    tile of a live body of its row that predates this play updates that body's
    deploy timer instead of making a second one.

    `bridge` is any `crsim.bridge.Bridge`; a one-body play calls its class's
    own `inject` (so a subclass must not route `inject` back here).

    `body` names the row every body of the formation takes instead of the
    card's own: `Bridge.inject_hero` folds hero Goblins as four `GoblinHero`
    on the Goblins formation (SPELL_HERO.Goblins_hero SummonCharacter, the
    same SummonNumber and radius), as `Battle.play_card` plays them.
    """
    if evolved:
        return inject_evolved_play(bridge, team, card, x, y, deploy_ticks)
    if not is_formation(card):
        # One canonical row per card (D2): `the-log` and `The Log` place the
        # same row.  An id keeps its own row, as `bridge.card_name` documents.
        spelling = card if isinstance(card, int) else play_row(card)
        # A projectile spell after its side's King fell in-sim (the fold can
        # diverge there; the real game would have ended) is still cast: the
        # engine keeps the fallen King as its side's caster (Battle._kings,
        # e282ea4), so the play is not lost.
        unit_id = type(bridge).inject(bridge, team, spelling, x, y, deploy_ticks)
        return [] if unit_id is None else [unit_id]
    # The refusals inject makes (team, finite point, arena, deploy_ticks),
    # word for word, before any body is made.
    _check_like_inject(team, x, y, deploy_ticks)
    point = (int(x), int(y))
    name = play_row(card)
    level = bridge._inject_level(team, card, name, resolve_row(name))
    before = {unit.id for unit in bridge.battle.units}
    played = shipped_card(card) or card
    ids = []
    for row, px, py, wait_ms in formation(bridge.battle, team, card, point[0], point[1]):
        made = body or row
        existing = bridge._find_live(team, made, px, py)
        if existing is not None and existing.id in before:
            _set_elapsed(bridge, existing, wait_ms, deploy_ticks, fresh=False)
            bridge._record_inject(team, made, (px, py), deploy_ticks, spell=False)
            ids.append(existing.id)
            continue
        data = ALL_CARDS.get(resolve_row(made)) or CURATED.get(made) or {}
        kind = "building" if data.get("is_building") else "troop"
        unit = Unit(bridge.battle, bridge.battle._new_id(), team, kind, px, py,
                    made, level=level)
        unit.played_card = played
        bridge.battle._register(unit)
        _set_elapsed(bridge, unit, wait_ms, deploy_ticks, fresh=True)
        bridge._record_inject(team, made, (px, py), deploy_ticks, spell=False)
        ids.append(unit.id)
    return ids


def inject_evolved_play(bridge, team, card, x, y, deploy_ticks=0):
    """Fold one evolved play (``evolved: true``): `inject_play`'s formation with the
    battle's evolved bodies, as `EvolutionRuntime.play_card` makes them from
    `Battle.play_card`'s queued entries.

    A one-body card, a spell, or a card with no live evolution is `inject_evolved`
    (one evolved body, or the plain play).  Returns the unit ids placed or updated.
    """
    from . import evolution as _evolution

    if not is_formation(card):
        unit_id = type(bridge).inject_evolved(bridge, team, card, x, y, deploy_ticks)
        return [] if unit_id is None else [unit_id]
    spell = _evolution.evolved_spell(shipped_card(card) or card)
    evolution = _evolution.registered(spell.card) if spell is not None else None
    if evolution is None:
        # No live evolution of the card: the line folds as the plain play.
        return inject_play(bridge, team, card, x, y, deploy_ticks)
    _check_like_inject(team, x, y, deploy_ticks)
    battle = bridge.battle
    runtime = battle.evolution
    point = (int(x), int(y))
    name = play_row(card)
    level = bridge._inject_level(team, card, name, resolve_row(name))
    before = {unit.id for unit in battle.units}
    played = shipped_card(card) or card
    on_play = getattr(evolution, "hooks", {}).get("on_play")
    if on_play is not None:
        # The evolution makes the play's bodies itself (Evo Skeleton Army): on the
        # point Battle.play_card places the play at, as HookEvolution.play_entries
        # schedules it.
        px, py, _interval = deploy_point(battle, team, card, point[0], point[1])
        made_from = len(battle.units)
        on_play(battle, team, px, py, level)
        runtime.activate()
        ids = []
        for unit in battle.units[made_from:]:
            unit.played_card = played
            _set_elapsed(bridge, unit, 0, deploy_ticks, fresh=True)
            bridge._record_inject(team, unit.card, (unit.entity.x, unit.entity.y),
                                  deploy_ticks, spell=False)
            ids.append(unit.id)
        return ids
    bodies = formation(battle, team, card, point[0], point[1])
    entries = [(battle.time_ms, team, body, px, py, level, wait_ms)
               for body, px, py, wait_ms in bodies]
    rewritten = evolution.play_entries(runtime, None, entries)
    ids = []
    for (body, _x, _y, _w), entry in zip(bodies, rewritten):
        row, px, py, wait_ms = entry[2], entry[3], entry[4], entry[6]
        existing = bridge._find_live(team, body, px, py)
        if existing is not None and existing.id in before:
            _set_elapsed(bridge, existing, wait_ms, deploy_ticks, fresh=False)
            bridge._record_inject(team, body, (px, py), deploy_ticks, spell=False)
            ids.append(existing.id)
            continue
        if runtime.owns(row):
            unit = runtime.spawn_unit(team, row, px, py, level=level)
        else:
            data = ALL_CARDS.get(resolve_row(row)) or CURATED.get(row) or {}
            kind = "building" if data.get("is_building") else "troop"
            unit = Unit(battle, battle._new_id(), team, kind, px, py, row, level=level)
            battle._register(unit)
        unit.played_card = played
        _set_elapsed(bridge, unit, wait_ms, deploy_ticks, fresh=True)
        bridge._record_inject(team, body, (px, py), deploy_ticks, spell=False)
        ids.append(unit.id)
    return ids


def _check_like_inject(team, x, y, deploy_ticks):
    """`Bridge.inject`'s argument refusals, word for word."""
    import math

    if team not in (0, 1):
        raise ValueError("team must be 0 or 1")
    try:
        finite = math.isfinite(x) and math.isfinite(y)
    except TypeError:
        finite = False
    if not finite:
        raise ValueError("(%r, %r) is not a finite point" % (x, y))
    if not (0 <= x < ARENA_WIDTH and 0 <= y < ARENA_HEIGHT):
        raise ValueError("(%r, %r) is outside the arena" % (x, y))
    if isinstance(deploy_ticks, bool) or not isinstance(deploy_ticks, int):
        raise ValueError("deploy_ticks must be a non-negative integer")
    if deploy_ticks < 0:
        raise ValueError("deploy_ticks must not be negative")
