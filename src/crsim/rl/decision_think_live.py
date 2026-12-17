"""``decision_think`` against the clock: worker processes that never stop thinking.

``LivePlayer`` is the player for a game in real time (one env step = one 50 ms tick, as
tools/live_viewer.py plays). Its ``act`` never waits for the workers: it hands them the
board and takes the best move they have so far.

* Every decision has a landing time, ``ask`` ticks ahead. The workers simulate plays that
  land *then*, so the work stays valid while the ticks in between go by, and it is
  dropped only when the opponent plays (or we do).
* When the opponent plays, the nearest prepared reply lands on the next tick. Without one
  (or when the prepared answer is to wait, which a look at every option may improve on),
  the workers drop everything and the answer lands as soon as each option has been
  simulated once, ``react`` ticks later at the earliest.
* Once a decision has its first answer, ``share`` of the workers prepare replies and the
  others go on with the decision: more opponents, then the deeper look at the closest.

The game's thread only packs the battle (about 2 ms); the scheduler is a thread that
waits on the workers' pipes. Positions travel through shared memory, jobs through pipes,
and a worker looks for news every 5 simulated ticks (about 1.5 ms).

``decision.make_player("live")``, ``"live:workers=8,horizon=100"``: the settings of
``decision_think.ThinkConfig``, with other defaults (``DEFAULTS``).
"""

import atexit
import multiprocessing as mp
import os
import pickle
import threading
import time
from collections import deque
from multiprocessing import connection, shared_memory

from crsim import battle_snapshot, bridge as _bridge, env as _env
from crsim.rl import decision_think as T
from crsim.rl import lookahead_pool as P
from crsim.rl.experts import hog28 as H
from crsim.seeding import rng as _seeded_rng

DEFAULTS = "horizon=60,stages=60x1.8:60x3.4:60x8,deep=180,react=1,ponder=100,ties=1,spots=1,incoming=1,hold=1"
BLOCKS, BLOCK = 8, 4 << 20               # shared memory: the last few positions
NOW, NEXT = 0, 1                         # the board as it is; the opponent's next plays


class _Stale(Exception):
    """The job being run is about a board that is gone."""


# -- the worker ----------------------------------------------------------------------------

def _env_args(env):
    return dict(decks=env.decks, frame_skip=env.frame_skip, tile_size=env.tile_size, max_units=env.max_units,
                max_ticks=env.max_ticks, start_cooldown=env.start_cooldown, elixir_obs=env.elixir_obs)


def _worker(conn, memory_name):
    _bridge.Bridge()                     # loads what the engine loads on first use
    memory = shared_memory.SharedMemory(memory_name)
    inbox, known, envs, sims = deque(), {}, {}, {}
    table = current = None

    def hook():
        stale = False
        while conn.poll():
            message = conn.recv()
            inbox.append(message)
            stale |= message is None or (message[0] == "position" and current in message[2])
        if stale:
            raise _Stale

    def simulator(slot, number):
        held = sims.get(slot)
        if held is None or held[0] != number:
            raise _Stale
        if held[1] is None:
            at, size = held[2]
            blob = bytes(memory.buf[at:at + size])
            if int.from_bytes(blob[:8], "little") != number:
                raise _Stale                         # overwritten since: long out of date
            data, extern, position, cfg, args = pickle.loads(blob[8:])
            for described in extern:
                if described not in known:
                    known[described] = P._rebuild(described)
            key = repr(args)
            if key not in envs:
                envs[key] = _env.CrsimEnv(**args)
            start = battle_snapshot.Snapshot(data, [known[d] for d in extern], table)
            held = sims[slot] = number, T.Simulator(envs[key], start, position, cfg, hook), None
        return held[1]

    try:
        while True:
            message = inbox.popleft() if inbox else conn.recv()
            if message is None:
                return
            if message[0] == "table":
                objects = [P._resolve(path) for path, _ in message[1]]
                wrong = [p for o, (p, size) in zip(objects, message[1]) if P._size(o) != size]
                table = battle_snapshot.Table(objects)
                if wrong:
                    conn.send(("broken", "shared tables differ: %r" % wrong[:3], 0.0))
            elif message[0] == "position":           # the slots in message[2] are void from here
                _, where, slots, number = message
                for slot in slots:
                    sims.pop(slot, None)
                if where is not None:
                    sims[where[0]] = number, None, where[1:]
            else:
                _, current, number, job = message
                t0 = time.perf_counter()
                try:
                    status, result = "done", simulator(current, number).run(job)
                except _Stale:
                    status, result = "stale", None
                except Exception as error:           # shown by the player; the game goes on
                    status, result = "error", repr(error)
                conn.send((status, result, time.perf_counter() - t0))
                current = None
    except (EOFError, OSError, KeyboardInterrupt):
        return
    finally:
        sims.clear()
        memory.close()


# -- the scheduler ---------------------------------------------------------------------------

class _Task:
    """One position and what is being worked out about it."""

    def __init__(self, number, slot, work, width, started):
        self.number, self.slot, self.work = number, slot, work
        self.rounds = work.rounds(width)
        self.queue, self.out, self.batches, self.over = [], 0, 0, False
        self.started = started
        self.first_ms = self.best_ms = self.over_ms = None      # first answer, final answer, done
        self.best, self.sims = None, 0

    def ms(self):
        return 1000 * (time.perf_counter() - self.started)


class Thinker(P.LookaheadPool):
    """Worker processes and the thread that keeps them busy with the latest positions."""

    def __init__(self, workers=0):
        count = workers or max(1, (os.cpu_count() or 2) - 1)
        context = mp.get_context("spawn")
        self.memory = shared_memory.SharedMemory(create=True, size=BLOCKS * BLOCK)
        self.conns, self.procs = [], []
        self._shared = self._table = None
        for _ in range(count):
            ours, theirs = context.Pipe()
            proc = context.Process(target=_worker, args=(theirs, self.memory.name), daemon=True)
            proc.start()
            theirs.close()
            self.conns.append(ours)
            self.procs.append(proc)
        self.workers = count
        self.lock = threading.RLock()
        self._wake_in, self._wake_out = context.Pipe(duplex=False)
        self._letters = []                      # for every worker, in order
        self.running = {}                       # conn -> (task, job)
        self.idle = list(self.conns)
        self.ran = {conn: set() for conn in self.conns}      # lines a worker can run on from
        self.tasks = {NOW: None, NEXT: None}
        self.ready = None                       # the last finished preparation
        self.share, self.number = 0.6, 0
        self.busy_s, self.sims, self.ticks = 0.0, 0, 0
        self.prepare_ms = deque(maxlen=200)     # how long whole preparations took
        self.errors, self.last_error = 0, None
        self.closed = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        atexit.register(self.close)

    # -- called by the game's thread --

    def _sync_table(self):
        described = self._describe_table()
        if described is not None:
            self._letters.append(("table", described))

    def submit(self, slot, env, position, cfg, work, drop=(), started=None):
        """Starts on ``work`` (a Search or a Prepared) about the battle as it is now. The
        slots in ``drop`` are abandoned too. Returns the task."""
        started = started or time.perf_counter()
        with self.lock:
            start, extern = self._pack(env.bridge)
            self.number += 1
            blob = self.number.to_bytes(8, "little") + pickle.dumps(
                (start.data, extern, position, cfg, _env_args(env)), -1)
            if len(blob) > BLOCK:
                raise P.NotPortable("a position of %d bytes" % len(blob))
            at = self.number % BLOCKS * BLOCK
            self.memory.buf[at:at + len(blob)] = blob
            slots = {slot, *drop}
            self._letters.append(("position", (slot, at, len(blob)), slots, self.number))
            for s in slots:
                self.tasks[s] = None
            task = self.tasks[slot] = _Task(self.number, slot, work, self.workers, started)
        self._wake_out.send_bytes(b"x")
        return task

    def drop(self, *slots):
        with self.lock:
            self._letters.append(("position", None, set(slots), 0))
            for s in slots:
                self.tasks[s] = None
        self._wake_out.send_bytes(b"x")

    # -- the scheduler's thread --

    def _loop(self):
        while not self.closed:
            try:
                events = connection.wait(self.conns + [self._wake_in], 0.5)
            except OSError:
                return
            with self.lock:
                if self.closed:
                    return
                for conn in events:
                    try:
                        if conn is self._wake_in:
                            conn.recv_bytes()
                        else:
                            self._answer(conn, *conn.recv())
                    except (EOFError, OSError) as error:
                        self._lost(conn, error)
                self._post()
                while self.idle and self._dispatch(self.idle[-1]):
                    self.idle.pop()

    def _post(self):
        letters, self._letters = self._letters, []
        for letter in letters:
            for conn in list(self.conns):
                if letter[0] == "position":
                    self.ran[conn].clear()
                try:
                    conn.send(letter)
                except OSError as error:
                    self._lost(conn, error)

    def _lost(self, conn, error):
        if conn not in self.conns:
            return
        self.errors += 1
        self.last_error = "a worker died: %r" % error
        self.conns.remove(conn)
        self.workers = len(self.conns)
        if conn in self.idle:
            self.idle.remove(conn)
        task, job = self.running.pop(conn, (None, None))
        if task is not None:
            task.out -= 1
            task.queue.insert(0, job)

    def _answer(self, conn, status, result, seconds):
        if status == "broken":
            self.errors += 1
            self.last_error = result
            return
        task, job = self.running.pop(conn)
        self.idle.append(conn)
        self.busy_s += seconds
        live = self.tasks[task.slot] is task and not task.over
        task.out -= 1
        if status == "error":
            self.errors += 1
            self.last_error = result
            if live:                             # what was found before stays usable
                self._finish(task)
        elif status == "stale" and live:
            task.queue.insert(0, job)
        if status != "done":
            return
        if job.kind in "vrdw":
            self.sims += 1
            self.ticks += job.horizon
            task.sims += 1
            if live:
                self.ran[conn].add(job[1:4])
        if live:
            task.work.done[job] = result
            if not task.queue and not task.out:
                self._next_round(task)

    def _next_round(self, task):
        try:
            batch = next(task.rounds, None)      # also scores the round that is complete
        except Exception as error:               # this thread must outlive any one position
            self.errors += 1
            self.last_error = repr(error)
            batch = None
        task.queue = list(batch or ())
        task.batches += 1
        if task.slot == NOW and task.batches > 1:
            if task.first_ms is None:
                task.first_ms = task.ms()
            if task.work.ranking[0] != task.best:
                task.best, task.best_ms = task.work.ranking[0], task.ms()
        if batch is None:
            self._finish(task)

    def _finish(self, task):
        task.over, task.queue = True, []
        task.over_ms = task.ms()
        if task.slot == NEXT and task.work.cases:
            self.ready = task.work
            self.prepare_ms.append((task.over_ms, task.sims))

    def _dispatch(self, conn):
        """Gives one idle worker its next job; False if there is none."""
        now, nxt = self.tasks[NOW], self.tasks[NEXT]
        for task in (now, nxt):
            if task is not None and not task.over and not task.batches:
                self._next_round(task)
        preparing = sum(1 for t, _ in self.running.values() if t.slot == NEXT)
        order = [now, nxt]
        # Looking wider at what is coming comes before preparing for what may come.
        widening = now is not None and not now.over and now.work.wide
        if now is None or (now.first_ms is not None and not widening and preparing < self.share * self.workers):
            order = [nxt, now]
        for task in order:
            if task is None or not task.queue:
                continue
            ran = self.ran[conn]
            i = next((i for i, j in enumerate(task.queue[:64]) if j[1:4] in ran), 0) if ran else 0
            job = task.queue.pop(i)
            try:
                conn.send(("job", task.slot, task.number, job))
            except OSError as error:
                task.queue.insert(0, job)
                self._lost(conn, error)
                self.idle.append(conn)           # for the caller to pop
                return True
            task.out += 1
            self.running[conn] = (task, job)
            return True
        return False

    def close(self):
        if self.closed:
            return
        self.closed = True
        atexit.unregister(self.close)
        self._wake_out.send_bytes(b"x")
        self.thread.join(timeout=5)
        super().close()
        self.memory.close()
        self.memory.unlink()


# -- the player ----------------------------------------------------------------------------------

_SHARED = {}


def shared_thinker(workers):
    """One set of workers per process, kept from game to game: they take seconds to start."""
    thinker = _SHARED.get(workers)
    if thinker is None or thinker.closed or not thinker.conns:
        thinker = _SHARED[workers] = Thinker(workers)
    return thinker


class LivePlayer(_env.Policy):
    """Plays on the clock: call ``act`` once per 50 ms of real time. ``reports`` gets a dict
    per decision: how it was reached and how long it took."""

    deck = H.HOG_DECK
    name = "decision:live"

    def __init__(self, config=None, thinker=None):
        self.cfg = config or config_from_spec("")
        self.thinker = thinker or shared_thinker(self.cfg.workers)
        self.thinker.share = self.cfg.share
        self.expert = H.Hog28Expert()
        self.on_report = None                   # called with (report, options with outcomes)
        self.reset(None)

    def reset(self, seed=None):
        self.expert.reset(seed)
        self.rng = _seeded_rng(seed)
        self.thinker.drop(NOW, NEXT)
        self.thinker.ready = None
        self.task = None                        # what the workers think about for the next landing
        self.due = -1                           # its landing tick
        self.then = None                        # the second card of the play just made
        self.known = 0                          # opponent plays seen
        self.surprise = None                    # (time, how) of an opponent play not yet answered
        self.answer = None                      # (landing tick, options best first) of a prepared reply
        self.reactions, self.reports = {}, []
        self.act_ms = []

    @property
    def errors(self):
        return self.thinker.errors

    @property
    def last_error(self):
        return self.thinker.last_error

    def _position(self, env, team, freeze, delay, seed=None):
        tracker = self.expert.tracker
        if hasattr(tracker, "before"):          # rl.opponent's: its last look holds the units themselves
            plain, tracker = tracker, object.__new__(type(tracker))
            tracker.__dict__.update(plain.__dict__, before=(5.0, None, ()))
        return T.Position(team, int(self.rng.integers(2 ** 31)) if seed is None else seed, freeze, delay,
                          tracker, self.expert.level, env.bridge.battle.tick)

    def _think(self, obs, ctx, due, arrived, urgent=False):
        """Puts the workers on the board as it is, for a play landing at tick ``due``."""
        env, cfg = ctx._env, self.cfg
        before, self.task, self.due = self.task, None, due
        ahead = max(due - env.bridge.battle.tick, 0)
        found = T.start(self.expert, obs, ctx, cfg, self.rng, ahead)
        if found is None:
            self.thinker.drop(NOW, *((NEXT,) if urgent else ()))
            return
        search, seed = found
        if before is not None and not urgent:
            # Nothing happened: the last order is the best guess until the first round is in.
            rank = {a: i for i, a in enumerate(before.work.ranking)}
            search.ranking.sort(key=lambda a: rank.get(a, len(rank)))
        position = self._position(env, ctx.team, max(ahead - 1, 0), min(ahead, 1), seed)
        self.task = self.thinker.submit(NOW, env, position, cfg, search, (NEXT,) if urgent else (), arrived)

    def _prepare(self, env, team):
        task = self.thinker.tasks[NEXT]
        if self.cfg.ponder and (task is None or task.over):
            self.thinker.submit(NEXT, env, self._position(env, team, 0, 0), self.cfg,
                                T.Prepared(env.bridge.battle.tick, self.cfg))

    def _prepared(self, obs, ctx):
        """(our options best first, "hit"), or (None, why nothing prepared fits)."""
        play, why = T.Case(*self.expert.tracker.history[-1][1:]), "not ready"
        building = self.thinker.tasks[NEXT]
        for ready in (building and building.work, self.thinker.ready):
            if not ready or not ready.cases:
                continue
            options, why = ready.answer(play, obs, ctx, self.expert)
            if options:
                return options, why
        return None, why

    def _report(self, tick, how, action, since, task=None, shown=None):
        r = {"tick": tick, "how": how, "action": action, "ms": round(1000 * (time.perf_counter() - since), 1)}
        if task is not None:
            deep = task.work.deep_ranking
            r.update(first_ms=task.first_ms, best_ms=task.best_ms, over_ms=task.over_ms, sims=task.sims,
                     options=len(task.work.options), deep=deep[0] if deep else None, best=task.work.ranking[0],
                     changed=task.work.changed)
        self.reports.append(r)
        if self.on_report is not None:
            self.on_report(r, [o for o in shown or task.work.options.values() if o.outcome])

    def act(self, obs, mask, ctx):
        arrived = time.perf_counter()
        with self.thinker.lock:
            action = self._act(obs, mask, ctx, arrived)
        self.act_ms.append(1000 * (time.perf_counter() - arrived))
        return action

    def _act(self, obs, mask, ctx, arrived):
        env, cfg = ctx._env, self.cfg
        tick, playable = env.bridge.battle.tick, bool(mask[1:].any())
        T.watch(self.expert, ctx.team, cfg)
        self.expert._track(ctx)
        then, self.then = self.then, None
        if then and mask[then]:                  # the second card of a pair, right after the first
            return then
        plays = len(self.expert.tracker.history)
        if plays > self.known:
            self.known, self.answer = plays, None
            if playable:
                found, how = self._prepared(obs, ctx)
                if found and not found[0].action:
                    found, how = None, "prepared: wait"
                self.reactions[how] = self.reactions.get(how, 0) + 1
                self.surprise = arrived, how
                if found:
                    self.answer = tick + cfg.hit_delay, found
                self._think(obs, ctx, tick + (cfg.ask if found else cfg.react), arrived, urgent=True)
                if self.task is None:            # nothing on offer but waiting
                    self.surprise = self.answer = None
            else:
                self.task = self.surprise = None
                self.thinker.drop(NOW, NEXT)
            self.thinker.ready = None
        action = then = 0
        if self.answer is not None:
            if tick >= self.answer[0]:
                (_, shown), self.answer = self.answer, None
                action, then = shown[0].key
                action = action if mask[action] else 0
                self._report(tick, "hit", action, self.surprise[0], shown=shown)
                self.surprise = None
        elif (self.task is not None and tick >= self.due
              and not (self.task.work.wide and not self.task.over and tick < self.due + cfg.patience)):
            task = self.task
            if task.first_ms is not None or self.errors:
                action, then = task.work.options[task.work.ranking[0]].key
                action = action if mask[action] else 0
                how = "miss: " + self.surprise[1] if self.surprise else "decision"
                self._report(tick, how, action, task.started, task)
                self.surprise = None
                if not action:
                    self._think(obs, ctx, tick + cfg.ask, arrived)
        elif self.task is None and playable and tick > self.due:
            self._think(obs, ctx, tick + cfg.ask, arrived)
        if action:                               # the board changes now: start over on the next tick
            self.task, self.due, self.then = None, tick, then
            self.thinker.drop(NOW, NEXT)
            self.thinker.ready = None
        else:
            self._prepare(env, ctx.team)
        return action

    def close(self):
        self.thinker.close()


def config_from_spec(spec):
    return T.config_from_spec(DEFAULTS + "," + (spec or ""))


def make_player(spec):
    return LivePlayer(config_from_spec(spec))
