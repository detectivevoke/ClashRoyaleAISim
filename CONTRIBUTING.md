# Contributing

Thanks for helping. Bug reports with a seed and the plays that reproduce them are the most
useful thing you can send: the engine is deterministic, so a seed plus a play log is an exact
repro (`Bridge.replay_from_seed`, docs/API.md).

The real game is the benchmark. A change to a card or a mechanic should say where the number
comes from (the game's tables, a recorded battle, a measured in-game test), not only that a
test now passes.

## The test gate

Before opening a pull request, from the repo root:

    python tools/run_suite.py --quick

It runs every `src/crsim/tests/test_*.py` module in parallel worker processes, longest first, and skips the slow tier
(recording replays, the long fold/perf/stress measurements; see `SLOW_PATTERNS` in the
script). The exit code is non-zero only for a **new** red: a failing or erroring test, an
unexpected success, or a crashed or timed-out module that `tools/known_red.txt` does not
list. Do not open a pull request while it says `RESULT: NEW RED`.

- If you changed battle / targeting / combat / movement, run the full suite instead:
  `python tools/run_suite.py` (adds test_replay, test_harness and the other slow modules).
- While iterating, run just the modules you touched: `python tools/run_suite.py test_battle test_bridge`.
- Default is 4 workers; `--jobs N` uses more.
- Logs of every module go to a temp dir printed at the end (`--log-dir` to choose one).

## The perf guard (after every engine change)

Every millisecond of `Battle.step` is paid millions of times in RL training. After any
change to battle / targeting / combat / movement / bridge / env, or any new hook in
`Battle.step` (champions, heroes, evolutions, tower troops, riders, card effects, special
attacks), also run from the repo root:

    python tools/perf_guard.py            # ~5 min; --quick skips the replays (3 runs)

It measures process CPU ms/tick (min of interleaved runs; wall time is noisy on a
busy machine) for the bench_engine battles and replays, a content-heavy battle, and
`Bridge.step`/`observation` and `CrsimEnv.step`, and compares with
`tools/perf_baseline.json`. It exits non-zero when a scenario is slower than the
tolerance (15%). Re-run once to rule out noise; a real regression is fixed, not
re-baselined. Only a deliberate, reviewed cost (new real-game behaviour that has to cost
something) is re-baselined with `--update`, committed alone with the numbers in the body.

`src/crsim/tests/test_zero_cost_hooks.py` (in the normal suite) fails when a battle
without special content calls into abilities / evolution(s) / tower_troops / riders /
card_effects / special_attacks while stepping. Guard a new hook in `Battle.step` with an
inline attribute check, not a function call that returns at once. See
the development notes ("Perf guard and zero-cost hooks").

## The known-red allowlist

`tools/known_red.txt` lists the reds main already has, each with a one-line reason
(`module::*` or `module::Class.test_method`), each with its reason.

- Fixed a known red? Delete its line in the same commit (the runner lists entries that
  went green as `STALE`).
- An expected failure that now passes is an unexpected success and gates as a red: remove
  the `@expectedFailure` marker (that is the point).
- Adding a line is only for a red you did not cause and cannot fix in your change, with
  the cause and owner in the reason. Never add one to get your own regression through.

## Shared card tables

`card_data_all` / `card_data` tables (CARDS, PROJECTILES, SPELLS, SPAWN_ALL, ...) are
module-level dicts every module holds by reference, so a row changed at run time leaks into
every later test of the same process. A row the engine needs belongs in the generator;
until it is there, add it with `crsim.shared_tables.install_row`. A test that changes a
table, or drives code that installs rows, restores it: `with shared_tables.isolated():`
or `setUpModule, tearDownModule = shared_tables.module_fixture()`.
`test_zz_shared_tables` (run last by `python -m unittest discover`) fails and names the
rows when anything is left changed. `python tools/single_process_suite.py [--quick]` runs
every module in one process (discover order), snapshots the tables around each module and
names the module that leaked; a red there that is green under `run_suite.py` is
order-dependent (fix it), a red that comes and goes under load is timing-flaky (list it in
`known_red.txt` with a reason starting `flaky`).

## Durations

`tools/suite_durations.json` drives longest-first scheduling. Refresh it after a full run
on an idle machine with `python tools/run_suite.py --record` and commit it alone.

## Commits

`[area] imperative summary` (for example `[engine] Fix Tornado pull on buildings`), and a body
with the evidence: what was measured, before and after.
