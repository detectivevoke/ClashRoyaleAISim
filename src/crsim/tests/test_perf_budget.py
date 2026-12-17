"""Per-tick cost budget for ``Battle.step`` and the perception bridge.

These are *reporting* tests as much as regression tests: every test prints the
number it measured, and the assertions use a loose median budget so a gross
regression fails while a slow machine (or a noisy CI box) still passes.  The
budget is deliberately not an absolute wall-clock pin: the recorded snapshot is
here to document the checked-in engine, and the assertion is the measured value
with 3x headroom (never less than 2 ms per tick).

Measured on a development machine (Windows, CPython 3.12) on 2026-11-30 while the box was
shared with other work, so the absolute numbers are inflated (an empty board
alone measures ~3.5 ms).  ``median`` and ``p95`` are per `Battle.step` call in
milliseconds; the replay rows step the whole recording and time only the step
(command application is outside the timer).  Bridge rows time `Bridge.step(1)`
while applying each recording's plays.

    scenario                               ticks   median ms   p95 ms
    empty board                             1000       3.481      8.896
    20-unit fight                            400      10.687     32.804
    30 units + 4 zones                       400      15.201     78.468
    Graveyard cast                           400       3.532     39.737
    real_ladder Battle.step                 2429       4.125     11.854
    scripted_ladder Battle.step             3051       6.360    351.394
    real_ladder Bridge.step                 2430       5.240     22.214
    scripted_ladder Bridge.step             3052       4.971    341.400

End-to-end ``replay_from_seed`` on the same recordings (whole stream, plays only):

    real_ladder:     15.541 s
    scripted_ladder: 156.859 s

The scripted recording's p95 is dominated by a few spawn-wave ticks (its total is
why the fold budget is minutes, not seconds); the median is what the budget
asserts.  Growth ceiling measured over a 5000-tick churn board (up to 20 troops
fighting, all four zone spells every 250 ticks, one Graveyard wave, then a
1200-tick quiet tail):

    structure            max    quiet tail   after forced deaths
    units                 26        23              3
    views                 26        23              3
    projectiles            5         0              0
    zones                  4         0              0
    pending_spawns        15         0              0
    pending_spells         0         0              0
    selection chains      26        23              3
    chain views (total)  676       529              9
    chain views (max)     26        23              3

The budget is 50 ms median per tick: 3x the worst measured median rounded up.
It is deliberately loose enough for a loaded machine while still failing an
order-of-magnitude regression.  The profile (cProfile, 1000-tick 20-unit battle)
is printed with cumulative percentages by ``ProfileReportTest``; the snapshot is
machine-specific and is not asserted.
"""

import cProfile
import gzip
import json
import os
import pstats
import statistics
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim import bridge as B  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.replay_commands import plays_from_scenario  # noqa: E402
from crsim.scenario_levels import card_levels, hero_cards  # noqa: E402

REPLAY_DIR = os.path.join(_HERE, "data", "replays")
GAMEDATA_PATH = os.path.join(_SRC, "crsim", "data", "legacy", "gamedata.json")
REPLAY_ID_BASE = 4999999

# Cards used only to build a steady load.  They are all plain bodies (no death
# spawns and no summons), so the unit/views lists cannot grow behind our back.
LOAD_CARDS = ("Knight", "Musketeer", "Valkyrie", "MiniPekka")
ZONE_CARDS = ("Poison", "Tornado", "Earthquake", "Rage")

# The largest median per-tick cost we accept for any Battle or Bridge row.  This
# is intentionally loose: it is 3x the worst recorded median (~15.6 ms for the
# 30-unit + 4-zone board when this shared machine was busiest), rounded up, so
# it catches an order-of-magnitude regression without flaking on a slow or
# loaded machine.  An empty board already measures a few milliseconds here.
PER_TICK_BUDGET_MS = 50.0
# End-to-end fold budgets (seconds) for the two recordings, same 3x rule.  The
# scripted recording is dominated by a few very expensive spawn-wave ticks (its
# p95 is hundreds of milliseconds), so its total budget is deliberately large.
FOLD_BUDGET_S = {"real_ladder": 50.0, "scripted_ladder": 480.0}

# Growth ceilings measured on the churn board (see the class below), repeated
# twice with identical results.  A future change that leaks a unit, a view, a
# selection registration or a pending entry per spawn pushes one of these up;
# the quiet tail then has to shrink back.
GROWTH_CEILINGS = {
    "units": 26,
    "views": 26,
    # Was 5. 6336d02 (engine-dash, merged at 5b72e79: a neighbour's avoidance
    # blend) moves the churn's Musketeers so six shots are in flight at once on
    # one tick; measured 6 on 5b72e79 and a8c0077 (5 on b7371a4, its parent).
    # Not a leak: the quiet tail still ends with 0 projectiles.
    # 6 -> 7 with the push pass for ATTACKING/STANDING units (crforge runs the
    # movement visit in every state): attackers are now shoved by allies, so
    # the churn's ranged troops spread and seven shots are in flight on one
    # tick (measured 5 just before that change on the same merge, 7 after).
    # The quiet tail still ends with 0 projectiles.
    "projectiles": 7,
    "zones": 4,
    "pending_spawns": 15,
    "pending_spells": 0,
    "chains": 26,
    "chain_views_total": 676,
    "chain_views_max": 26,
    "chain_tower_regs_max": 3,
}

# The quiet tail must end with no transient objects at all, and at most the six
# starting crown towers in the unit/views lists.
FINAL_UNIT_CEILING = 6


def _load_frames(name):
    with gzip.open(os.path.join(REPLAY_DIR, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def _scenario_and_names(name):
    with open(os.path.join(REPLAY_DIR, name + "_scenario.json"), encoding="utf-8") as stream:
        scenario = json.load(stream)
    with open(GAMEDATA_PATH, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    id_to_name = {c["id"]: c["name"] for c in gamedata["items"]["spells"] if "id" in c}
    return scenario, gamedata, id_to_name


def _recording_decks(scenario, id_to_name):
    return tuple(tuple(id_to_name[e["d"]] for e in scenario["battle"]["deck%d" % side]["sp"])
                 for side in (0, 1))


def _replay_battle(name, level):
    """The same configured battle the replay harness drives, for step timing."""
    frames = _load_frames(name)
    scenario, gamedata, id_to_name = _scenario_and_names(name)
    battle = Battle(decks=_recording_decks(scenario, id_to_name),
                    levels=(level, level), king_levels=(level, level),
                    id_base=REPLAY_ID_BASE,
                    card_levels=card_levels(scenario, id_to_name, gamedata),
                    heroes=hero_cards(frames))
    for side in range(2):
        first = frames[0]["sides"][side]
        battle.sides[side].hand.slots = list(first["hand"])
        battle.sides[side].hand.queue = list(first["queue"])
    return battle, frames, scenario, id_to_name


def _percentile(sorted_values, fraction):
    if not sorted_values:
        raise ValueError("no samples")
    index = min(len(sorted_values) - 1,
                max(0, int(round(fraction * (len(sorted_values) - 1)))))
    return sorted_values[index]


def _summarise(samples):
    """(median, p95) in milliseconds from per-call perf_counter seconds."""
    ordered = sorted(samples)
    return statistics.median(ordered) * 1000.0, _percentile(ordered, 0.95) * 1000.0


def _top_up_units(battle, target, tick):
    """Keep ``target`` troops alive; the top-up itself is outside the timer."""
    alive = sum(1 for unit in battle.units
                if unit.kind not in ("king", "princess"))
    for k in range(target - alive):
        side = (k + tick) % 2
        card = LOAD_CARDS[(k + tick) % len(LOAD_CARDS)]
        x = 6000 + 300 * (k % 10)
        y = 15000 + 400 * (k // 10) + side * 600
        battle._spawn(side, card, x, y)


def _time_steps(battle, ticks, warmup=0, before=None, continue_after_end=True):
    """Time ``ticks`` calls of ``Battle.step``; ``before`` runs outside the timer."""
    for _ in range(warmup):
        battle.step(continue_after_end=continue_after_end)
    samples = []
    tick = warmup
    for _ in range(ticks):
        tick += 1
        if before is not None:
            before(battle, tick)
        started = time.perf_counter()
        battle.step(continue_after_end=continue_after_end)
        samples.append(time.perf_counter() - started)
    return _summarise(samples)


def _check_per_tick(testcase, label, median_ms, p95_ms, ticks):
    print("\nPERF %-34s ticks=%d median=%.3f ms p95=%.3f ms budget=%.1f ms"
          % (label, ticks, median_ms, p95_ms, PER_TICK_BUDGET_MS))
    testcase.assertGreater(ticks, 100, "not enough samples to be a median")
    testcase.assertLessEqual(
        median_ms, PER_TICK_BUDGET_MS,
        "%s: median %.3f ms/tick exceeds the %.1f ms budget (p95 %.3f)"
        % (label, median_ms, PER_TICK_BUDGET_MS, p95_ms))


class BattleStepCostTest(unittest.TestCase):
    """Per-tick cost of Battle.step under four synthetic loads and two replays."""

    def test_empty_board(self):
        battle = Battle()
        median_ms, p95_ms = _time_steps(battle, 1000, warmup=100)
        _check_per_tick(self, "empty board", median_ms, p95_ms, 1000)

    def test_twenty_unit_fight(self):
        battle = Battle()

        def before(b, tick):
            _top_up_units(b, 20, tick)

        median_ms, p95_ms = _time_steps(battle, 400, warmup=50, before=before)
        _check_per_tick(self, "20-unit fight", median_ms, p95_ms, 400)

    def test_thirty_units_and_four_zones(self):
        battle = Battle()

        def before(b, tick):
            _top_up_units(b, 30, tick)
            if len(b.zones) < len(ZONE_CARDS):
                card = ZONE_CARDS[len(b.zones) % len(ZONE_CARDS)]
                b.pending_spells.append((b.time_ms, 0, card, 9000, 16000))

        median_ms, p95_ms = _time_steps(battle, 400, warmup=50, before=before)
        _check_per_tick(self, "30 units + 4 zones", median_ms, p95_ms, 400)

    def test_graveyard_cast(self):
        battle = Battle()
        battle.pending_spells.append((battle.time_ms, 0, "Graveyard", 9000, 16000))
        battle.step(continue_after_end=True)
        self.assertTrue(battle.units, "the Graveyard must have produced a board")
        median_ms, p95_ms = _time_steps(battle, 400)
        _check_per_tick(self, "Graveyard cast", median_ms, p95_ms, 400)

    def _replay_steps(self, name, level):
        battle, frames, scenario, id_to_name = _replay_battle(name, level)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        samples = []
        for tick in range(len(frames)):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].elixir = 100000
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                started = time.perf_counter()
                battle.step(continue_after_end=True)
                samples.append(time.perf_counter() - started)
        median_ms, p95_ms = _summarise(samples)
        _check_per_tick(self, name + " Battle.step", median_ms, p95_ms, len(samples))

    def test_real_ladder_replay_step_cost(self):
        self._replay_steps("real_ladder", 16)

    def test_scripted_ladder_replay_step_cost(self):
        self._replay_steps("scripted_ladder", 11)


class BridgeCostTest(unittest.TestCase):
    """Bridge.step and the event-log fold, end to end, on both recordings."""

    def _bridge_steps(self, name, level):
        frames = _load_frames(name)
        scenario, _, id_to_name = _scenario_and_names(name)
        plays, _ = plays_from_scenario(frames, scenario, id_to_name)
        bridge = B.Bridge(decks=_recording_decks(scenario, id_to_name),
                          levels=(level, level), king_levels=(level, level))
        samples = []
        for tick in range(len(frames)):
            for side, card, x, y in plays.get(tick, []):
                bridge.inject(side, card, x, y, deploy_ticks=20)
            started = time.perf_counter()
            bridge.step(1)
            samples.append(time.perf_counter() - started)
        median_ms, p95_ms = _summarise(samples)
        _check_per_tick(self, name + " Bridge.step", median_ms, p95_ms, len(samples))

    def test_real_ladder_bridge_step(self):
        self._bridge_steps("real_ladder", 16)

    def test_scripted_ladder_bridge_step(self):
        self._bridge_steps("scripted_ladder", 11)

    def _fold(self, name, level):
        frames = _load_frames(name)
        scenario, _, id_to_name = _scenario_and_names(name)
        plays, _ = plays_from_scenario(frames, scenario, id_to_name)
        events = [{"tick": tick, "team": side, "card_id": card, "tile": (x, y)}
                  for tick, tick_plays in plays.items()
                  for side, card, x, y in tick_plays]
        started = time.perf_counter()
        folded = B.replay_from_seed(events, decks=_recording_decks(scenario, id_to_name),
                                    levels=(level, level), king_levels=(level, level),
                                    stop_tick=len(frames) - 1)
        elapsed = time.perf_counter() - started
        print("\nFOLD %-22s events=%d ticks=%d total=%.3f s budget=%.1f s"
              % (name, len(events), folded.battle.tick, elapsed, FOLD_BUDGET_S[name]))
        self.assertEqual(folded.battle.tick, len(frames) - 1)
        self.assertGreater(len(events), 0)
        self.assertLessEqual(elapsed, FOLD_BUDGET_S[name],
                             "%s fold took %.3f s, over the %.1f s budget"
                             % (name, elapsed, FOLD_BUDGET_S[name]))

    def test_replay_from_seed_real_ladder(self):
        self._fold("real_ladder", 16)

    def test_replay_from_seed_scripted_ladder(self):
        self._fold("scripted_ladder", 11)


class GrowthAndLeakTest(unittest.TestCase):
    """5000 ticks of churn must not grow the battle's bookkeeping.

    Up to 20 troops fight in the centre while all four zone spells are recast
    every 250 ticks and one Graveyard schedules its waves; spawning stops at tick
    3800 so the last 1200 ticks are quiet.  Dead units, expired zones, spent
    projectiles and resolved pending entries must all leave the lists, and every
    selection chain's view map must track the live set.  The maxima and the
    sizes on the quiet tail are printed, then pinned.
    """

    def _sizes(self, battle):
        chains = battle._all_chains()
        chain_views = [len(chain.views) for chain in chains]
        tower_regs = [len(chain.registered_towers) for chain in chains]
        return {
            "units": len(battle.units),
            "views": len(battle.views),
            "projectiles": len(battle.projectiles),
            "zones": len(battle.zones),
            "pending_spawns": len(battle.pending_spawns),
            "pending_spells": len(battle.pending_spells),
            "chains": len(chains),
            "chain_views_total": sum(chain_views),
            "chain_views_max": max(chain_views or [0]),
            "chain_tower_regs_max": max(tower_regs or [0]),
        }

    def test_structures_stay_bounded_over_5000_ticks(self):
        battle = Battle(decks=(("Knight", "Musketeer") * 4,) * 2)
        maxima = {key: 0 for key in
                  ("units", "views", "projectiles", "zones", "pending_spawns",
                   "pending_spells", "chains", "chain_views_total", "chain_views_max",
                   "chain_tower_regs_max")}
        for tick in range(5000):
            if tick % 20 == 0 and tick < 3800:
                alive = sum(1 for unit in battle.units
                            if unit.kind not in ("king", "princess"))
                for k in range(max(0, min(2, 20 - alive))):
                    side = k % 2
                    card = "Knight" if (tick // 20 + k) % 2 else "Musketeer"
                    battle._spawn(side, card, 6000 + 300 * k,
                                  15000 + 400 * k + side * 600)
            if tick % 250 == 0 and tick < 3800:
                for card in ZONE_CARDS:
                    battle.pending_spells.append((battle.time_ms, 0, card, 9000, 16000))
            if tick == 0:
                # One Graveyard: its scheduled waves exercise pending_spawns.
                battle.pending_spells.append((battle.time_ms, 0, "Graveyard", 9000, 16000))
            battle.step(continue_after_end=True)
            sizes = self._sizes(battle)
            for key in maxima:
                maxima[key] = max(maxima[key], sizes[key])

        final = self._sizes(battle)
        print("\nGROWTH maxima=%s" % (maxima,))
        print("GROWTH final =%s" % (final,))

        for key, ceiling in GROWTH_CEILINGS.items():
            self.assertLessEqual(maxima[key], ceiling,
                                 "%s grew to %d, over the pinned %d"
                                 % (key, maxima[key], ceiling))
        # The quiet tail (the last 1200 ticks spawn nothing): zones and projectiles
        # are gone, the view map is exactly the live unit set, and every chain's
        # view map is bounded by that same set.
        self.assertLessEqual(final["units"], GROWTH_CEILINGS["units"])
        self.assertEqual(final["views"], final["units"])
        for key in ("projectiles", "zones", "pending_spawns", "pending_spells"):
            self.assertEqual(final[key], 0, "%s did not drain on the quiet tail" % key)
        self.assertLessEqual(final["chains"], final["units"])
        self.assertLessEqual(final["chain_views_max"], final["units"])
        self.assertLessEqual(final["chain_views_total"], final["units"] ** 2)
        self.assertLessEqual(final["chain_tower_regs_max"], 3)

        # Finally drive every survivor through the engine's own death path: the
        # cleanup must drop the unit, its view, its selection chain and every
        # chain registration, leaving at most the six crown towers.
        for unit in list(battle.units):
            if unit.kind not in ("king", "princess"):
                battle.on_death(unit)
        battle.step(continue_after_end=True)
        after = self._sizes(battle)
        print("GROWTH after deaths=%s" % (after,))
        self.assertTrue(all(unit.kind in ("king", "princess")
                            for unit in battle.units))
        self.assertLessEqual(after["units"], FINAL_UNIT_CEILING)
        self.assertEqual(after["views"], after["units"])
        self.assertEqual(after["chains"], after["units"])
        self.assertEqual(after["chain_views_total"], after["units"] ** 2)
        for key in ("projectiles", "zones", "pending_spawns", "pending_spells"):
            self.assertEqual(after[key], 0)


class ProfileReportTest(unittest.TestCase):
    """cProfile one 1000-tick 20-unit battle and print the top ten functions."""

    def test_cprofile_top_ten_on_a_twenty_unit_battle(self):
        battle = Battle()
        state = {"tick": 0}

        def run():
            for _ in range(1000):
                state["tick"] += 1
                _top_up_units(battle, 20, state["tick"])
                battle.step(continue_after_end=True)

        profiler = cProfile.Profile()
        profiler.enable()
        run()
        profiler.disable()
        self.assertEqual(state["tick"], 1000)

        stats = pstats.Stats(profiler)
        total = stats.total_tt
        rows = []
        for func, (cc, nc, tt, ct, callers) in stats.stats.items():
            rows.append((ct, tt, func, nc))
        rows.sort(reverse=True)
        lines = ["%-46s %8s %8s %8s" % ("function", "ncalls", "self%", "cum%")]
        for ct, tt, func, nc in rows[:10]:
            name = "%s:%d(%s)" % (os.path.basename(func[0]), func[1], func[2])
            lines.append("%-46s %8d %7.2f%% %7.2f%%"
                         % (name[:46], nc, 100.0 * tt / total, 100.0 * ct / total))
        report = "\n".join(lines)
        print("\nPROFILE top 10 by cumulative time (1000 ticks, 20 units):\n" + report)
        # The profiler must have observed the battle, not just the harness.
        self.assertIn("battle.py", report)


if __name__ == "__main__":
    unittest.main()
