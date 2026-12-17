"""The live decision step: vision fold -> screen tower HP -> latency projection -> obs.

``BridgeEncoder`` (``crsim.rl.obs``) turns any live crsim ``Bridge`` into the
policy's arrays. This module is what sits between the vision fold and that
encoder at play time:

1. **Tower HP from the screen** (:class:`TowerHpReconciler`). The fold
   simulates tower damage from the plays it saw; the HUD numerals
   (``FullState.tower_hp()``, CRBAB ``NumberDetector``) read the real value.
   Confirmed screen readings are pushed into the fold's engine with
   ``Bridge.set_tower_hp``, so the observation *and* every tick simulated from
   it start from the screen's HP. The rule is below.
2. **Latency compensation** (:class:`LiveObserver`). A frame is
   ``latency_ms`` old by the time its action lands. The observer folds the log,
   reconciles the towers **at the frame's tick** (the reading and the engine
   describe the same instant), then steps the fold's engine forward to
   ``frame_tick + ceil(latency_ms / 50)`` and encodes *that* board. Plays the
   camera has not confirmed yet are unknown, so they are not in the projection;
   everything already on the board moves, fights and deals damage as the engine
   says it will.

Tower HP reconciliation rule
----------------------------
Per tower, each decision, given a HUD reading (absolute HP, or ``None``):

* **Unreadable** (``None``, ``<= 0``): ignored. A fallen tower is the fold's
  ``tower_destroyed`` line, never a zero write (``set_tower_hp`` refuses 0).
* **Debounce.** A reading is *confirmed* once ``confirm`` (default 2)
  consecutive readings agree within ``read_tol`` (1% of the maximum). One
  misread frame changes nothing (VISION_PLAN §6.1 "two agreeing frames").
* **Maximum.** ``max_hp[(team, side)]`` when given (the tower level is known);
  otherwise the first confirmed reading, which at match start is full HP.
  ``fraction = reading / maximum``, clamped to (0, 1].
* **Never heals** (VISION_PLAN §11.3). A confirmed reading above the last
  accepted one by more than ``read_tol`` is a misread: rejected and counted in
  ``stats["rejected_rise"]``.
* **The screen wins.** When the accepted screen fraction and the engine's
  fraction at the frame tick differ by more than ``tolerance`` (default 0.02 of
  the maximum, about one princess-tower shot at level 11) in **either**
  direction, ``set_tower_hp`` writes the screen value. Below the tolerance the
  engine is kept: its HP is exact between readings and moves every tick.
* **Engine tower already down** while the screen still reads HP: nothing can be
  resurrected; counted in ``stats["dead_in_engine"]`` (it means the fold saw a
  ``tower_destroyed`` the screen disagrees with, or simulated damage it should
  not have).

Every accepted correction is a ``tower_hp`` log line (docs/CONTRACT.md,
``{"t": "tower_hp", "kind": "tower_hp", "tick", "team", "side", "fraction"}``)
at the frame tick, not a bare write into the fold's live engine. The observer
keeps the lines (``LiveObserver.tower_events``), hands each to
``CrsimBridge.record`` (applied to the cursor in place, at the tick it stands
on) and passes them back after the vision log on every ``fold``. A backfilled
play that makes the cursor restore an older checkpoint, or a full re-fold,
therefore replays the write at its tick, in the fold's usual
``(tick, order, line)`` order, instead of losing it until the next decision.
"""

import math
import time

from crsim.rl.obs import BridgeEncoder

TICK_MS = 50

#: ``FullState.tower_hp()`` keys -> (team, side). Team 0 is the camera owner;
#: "L"/"R" are screen left/right, which is the engine's left/right for both
#: teams in the vision frame (team 0's view, no rotation; harness/arena.py).
HUD_TOWER_KEYS = {
    "ally L": (0, "left"), "ally R": (0, "right"), "ally K": (0, "king"),
    "enemy L": (1, "left"), "enemy R": (1, "right"), "enemy K": (1, "king"),
}

#: Default frame-to-action latency: the shipped live loop's capture -> sim-predict
#: p95 is 74.8-90.1 ms, plus
#: ~1-2 ms of policy forward, rounded up to whole 50 ms ticks.
DEFAULT_LATENCY_MS = 100


def latency_ticks(latency_ms):
    return max(0, int(math.ceil(float(latency_ms) / TICK_MS - 1e-9)))


def _tower_key(key):
    if isinstance(key, tuple):
        team, side = key
        return int(team), side
    if key in HUD_TOWER_KEYS:
        return HUD_TOWER_KEYS[key]
    raise KeyError("unknown tower key %r (use (team, side) or %s)"
                   % (key, sorted(HUD_TOWER_KEYS)))


class TowerHpReconciler:
    """The rule in the module docstring. One instance per match (``reset()``)."""

    def __init__(self, tolerance=0.02, confirm=2, read_tol=0.01, max_hp=None):
        if confirm < 1:
            raise ValueError("confirm must be >= 1")
        self.tolerance = float(tolerance)
        self.confirm = int(confirm)
        self.read_tol = float(read_tol)
        self.max_hp = {_tower_key(k): float(v) for k, v in (max_hp or {}).items()}
        self.reset()

    def reset(self):
        self._pending = {}       # key -> (hp, count)
        self._maximum = {}       # key -> learned maximum
        self._accepted = {}      # key -> accepted screen HP (absolute)
        self.stats = {"confirmed": 0, "rejected_rise": 0, "pushes": 0,
                      "dead_in_engine": 0}

    def observe(self, readings):
        """Feed one frame's HUD readings ``{key: hp or None}``; returns the
        accepted screen fraction per tower key ``(team, side)``."""
        for key, hp in (readings or {}).items():
            key = _tower_key(key)
            if hp is None or hp <= 0:
                continue
            hp = float(hp)
            maximum = self.max_hp.get(key) or self._maximum.get(key)
            tol = self.read_tol * (maximum or hp)
            last, count = self._pending.get(key, (None, 0))
            count = count + 1 if last is not None and abs(hp - last) <= tol else 1
            self._pending[key] = (hp, count)
            if count < self.confirm:
                continue
            if maximum is None:
                self._maximum[key] = maximum = hp
            prev = self._accepted.get(key)
            if prev is not None and hp > prev + self.read_tol * maximum:
                self.stats["rejected_rise"] += 1
                continue
            if prev != hp:
                self.stats["confirmed"] += 1
            self._accepted[key] = hp
        return self.fractions()

    def fractions(self):
        out = {}
        for key, hp in self._accepted.items():
            maximum = self.max_hp.get(key) or self._maximum[key]
            out[key] = min(1.0, max(1e-6, hp / maximum))
        return out

    def push(self, bridge, tick=None, sink=None):
        """Write the accepted screen fractions the engine disagrees with.

        With ``sink``, each correction is handed to it as a ``tower_hp`` event
        (:func:`tower_hp_event` at ``tick``, default the engine's tick) instead
        of being written with ``set_tower_hp``; the sink folds it.

        Returns ``[(team, side, engine_fraction, screen_fraction)]`` per write.
        """
        writes = []
        for (team, side), screen in sorted(self.fractions().items()):
            tower = bridge._tower(team, side)
            if tower is None or tower.hp is None:
                self.stats["dead_in_engine"] += 1
                continue
            engine = tower.hp.hit_points / tower.hp.maximum
            if abs(engine - screen) > self.tolerance:
                if sink is None:
                    bridge.set_tower_hp(team, side, screen)
                else:
                    at = bridge.battle.tick if tick is None else int(tick)
                    sink(tower_hp_event(at, team, side, screen))
                self.stats["pushes"] += 1
                writes.append((team, side, engine, screen))
        return writes


def tower_hp_event(tick, team, side, fraction):
    """The ``tower_hp`` log line for one accepted correction (CONTRACT §1.1)."""
    return {"t": "tower_hp", "tick": int(tick), "kind": "tower_hp",
            "team": int(team), "side": side, "fraction": float(fraction)}


class LiveObserver:
    """One decision's observation from the vision fold.

    ``fold`` is a ``CrsimBridge`` (vision/harness/sim_bridge.py) or anything with
    ``fold(events)``, ``predict(tick)`` and the engine bridge in ``_cursor``.

    ``observe(events, frame_tick, ...)`` returns ``(feat, cards, mask)`` for the
    board at ``frame_tick + latency_ticks`` and fills ``self.last`` with the
    tower writes and the wall time of each part (``predict_ms`` is the cost of
    the latency projection alone).

    Accepted tower corrections are ``tower_hp`` lines in ``self.tower_events``
    (the new ones also in ``self.last["tower_events"]``, for a caller that
    persists them). They are folded after ``events`` on every call, so pass the
    vision log alone; a caller that writes them into its own log must not also
    keep them here (``reset()`` clears them).

    While the projection is shorter than the decision step (``decision_ticks``,
    5 = the env's 250 ms), it advances the fold's own cursor: the next frame's
    tick is past the projected one, so nothing is re-stepped and the projection
    costs only its ``L`` ticks. A longer projection would put the cursor past the
    next frame and force a checkpoint restore (and, measured on real_ladder at
    300 ms, full re-folds: 6.4 s p95 per decision), so it steps a ``fork()`` of
    the cursor instead (one deep copy, ~12-45 ms) and leaves the cursor at the
    frame tick.
    """

    def __init__(self, fold, latency_ms=DEFAULT_LATENCY_MS, team=0, reconciler=None,
                 encoder=None, decision_ticks=5, **env_kwargs):
        self.fold = fold
        self.latency_ms = float(latency_ms)
        self.ticks_ahead = latency_ticks(latency_ms)
        self.decision_ticks = int(decision_ticks)
        self.team = int(team)
        self.reconciler = reconciler if reconciler is not None else TowerHpReconciler()
        self.encoder = encoder if encoder is not None else BridgeEncoder(**env_kwargs)
        self.tower_events = []
        self.last = {}

    def reset(self):
        self.reconciler.reset()
        self.tower_events = []
        reset = getattr(self.fold, "reset", None)
        if callable(reset):
            reset()

    def observe(self, events, frame_tick, elixir=None, hand=None, tower_hp=None, evo=None):
        """``evo``: the HUD's evolution readiness (``BridgeEncoder``), passed through;
        a play inside the latency window cannot change it (no play is projected)."""
        t0 = time.perf_counter()
        if events is not None:
            if self.tower_events:
                events = list(events) + self.tower_events
            self.fold.fold(events)
        self.fold.predict(int(frame_tick))
        t1 = time.perf_counter()
        writes = []
        emitted = []
        if tower_hp is not None:
            self.reconciler.observe(tower_hp)
            writes = self.reconciler.push(self.fold._cursor, tick=int(frame_tick),
                                          sink=emitted.append)
            for line in emitted:
                self._record(line)
        target = int(frame_tick) + self.ticks_ahead
        t2 = time.perf_counter()
        if self.ticks_ahead < self.decision_ticks:
            self.fold.predict(target)
            bridge = self.fold._cursor
        else:
            bridge = self.fold._cursor.fork()
            bridge.step(self.ticks_ahead)
        t3 = time.perf_counter()
        out = self.encoder.encode(bridge, team=self.team,
                                  elixir=self._projected_elixir(bridge, elixir),
                                  hand=hand, evo=evo)
        t4 = time.perf_counter()
        self.last = {"frame_tick": int(frame_tick), "target_tick": target,
                     "forked": self.ticks_ahead >= self.decision_ticks,
                     "tower_writes": writes, "tower_events": emitted,
                     "fold_ms": (t1 - t0) * 1e3,
                     "predict_ms": (t3 - t2) * 1e3, "encode_ms": (t4 - t3) * 1e3,
                     "total_ms": (t4 - t0) * 1e3}
        return out

    def _record(self, line):
        """Keep one ``tower_hp`` line and fold it now, at the cursor's tick."""
        self.tower_events.append(line)
        record = getattr(self.fold, "record", None)
        if callable(record):
            record(line)
        else:   # a fold without a log API: the bare write (lost on a restore)
            self.fold._cursor.set_tower_hp(line["team"], line["side"], line["fraction"])

    def _projected_elixir(self, bridge, elixir):
        """The HUD elixir carried over the latency at the engine's current rate.

        The HUD figure is the frame's; by the target tick the bar has refilled
        ``ticks_ahead`` ticks more (at the phase's rate, which the engine's clock
        knows). Kept whole-elixir-safe: the projection only adds what the bar
        regenerates, capped at 10.
        """
        if elixir is None or not self.ticks_ahead:
            return elixir
        return min(10.0, float(elixir) + elixir_per_tick(bridge.phase()) * self.ticks_ahead)


def elixir_per_tick(phase):
    """Elixir per 50 ms tick in elixir phase 1/2/3: one per 2.8 s, 1.4 s, 0.93 s."""
    return {2: 2.0, 3: 3.0}.get(int(phase), 1.0) * TICK_MS / 2800.0
