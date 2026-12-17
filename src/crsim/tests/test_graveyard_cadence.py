# Graveyard and the Skeleton King's graveyard, measured end to end at the
# engine's 50 ms tick. These are the two shipped rows that publish a *spawn
# schedule* on a spell:
#
#   row                   child                  interval  delay  life   ring      SpawnTime
#   --------------------  ---------------------  --------  -----  -----  --------  ---------
#   Graveyard             Skeleton               567       2200   9000   3000..4000 400
#
# Re-pinned 2026-12 (real game > crforge): the Graveyard card plays the shipped
# AEO.Graveyard_rework (9000 ms, 12 Skeletons at 2200..8200 ms from
# ACTION.Graveyard_rework_Group), which generate_card_data.py writes as the
# engine's fixed cadence 567 ms (the smallest interval giving 12 bodies). The
# 2023 row was 500 ms / 9500 ms / 15 bodies; the champion row is unchanged.
#   SkeletonKingGraveyard SkeletonKingSkeleton   250       250    10000  2500..3500 400
#
# Engine path: Battle._tick_spells (src/crsim/battle.py) schedules every wave
# when the spell resolves and Battle._spell_spawn_point draws the ring point;
# Battle._tick_spawns folds a due child into the battle. The measured arrival
# time below is battle.time_ms at the end of the step that first shows the id,
# so a firing at 2200 is observed at 2250; STATE.md's "ticks 45, 55, ... 185"
# is the same 1-based tick count.
#
# Reference path, at crforge 1f4243c4aec474199ba83edc329b651686c350c6
# (https://github.com/voonhous/crforge, also checked out in cr_reference/):
#   * core/src/main/java/org/crforge/core/battle/unit/AreaEffectEntity.java
#     spawn() at 1066-1090: due = max(0, (after - delay) / interval), total =
#     (lifetime - delay) / interval, spawn k takes a direction from a shuffled
#     permutation of `total`, and every spawn of one update shares that angle.
#   * core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java
#     spawnOrder() at 1347-1364 (50 pairs of draws per direction, at least one)
#     and areaSpawn() at 1386-1431: distance = SpawnMinRadius + random.next(
#     radius - childCollisionRadius - SpawnMinRadius), one draw per child; the
#     child deploys for SpawnTime.
#
# The measured differences from that reference arithmetic are pinned here and
# not silently "fixed":
#   * count: the engine uses 1 + (life - delay) // interval, so Graveyard
#     emits 12 (last created at 8450; the table's last is 8200) and the
#     champion 40 (last at 10000); the reference's total is
#     (life - delay) // interval: 11 (last at 7870) and 39 (last at 9750).
#   * ring: the engine draws SpawnMinRadius + random.next(radius - min) =
#     3000..3999 and a fresh angle per child; the reference draws
#     3000..3499 (the item's collision radius, 500, is subtracted) and reuses
#     one shuffled direction per update.
#   * deploy: the engine leaves the child's row deploy time (Skeleton 1000 ms)
#     in place; the reference deploys it for SpawnTime = 400 ms.
#   * reachability: Graveyard is a playable spell card; SkeletonKingGraveyard
#     is not in SPELL_CARDS, so play_card() refuses it and the test injects the
#     row into pending_spells the way the reference's ability_skeleton_king
#     would land the effect.
#
# Method: cast at (9500, 10500), a point on side 0's half clear of both enemy
# princess towers, so no child is shot before its deploy ends and the measured
# deploy is the engine's own. Walk one 50 ms step at a time, record each new
# child id once, then keep walking to 25 s to prove the schedule is finite.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.tests.hand_support import force_card
from crsim.battle import Battle
from crsim.card_data_all import CARDS, SPELLS, SPELL_CARDS

TICK_MS = 50
# A tile centre: play_card places through deploy_mask, which lands a spell on
# its tile centre (was (9000, 10000); every pinned child point is the old +500
# on both axes, measured: the ring draws are relative to the landing point).
CAST = (9500, 10500)
SEED = 0x12345678
ZONE_TICKS = 500          # 25 s, well past both rows' life_duration
CHILD = {"Graveyard": "Skeleton",
         "SkeletonKingGraveyard": "SkeletonKingSkeleton"}


def _battle(seed=SEED):
    return Battle(decks=(("Knight",) * 8, ("Knight",) * 8), seed=seed)


def _cast(battle, spell):
    """Plays Graveyard; injects the champion's row, which play_card refuses."""
    if spell in SPELL_CARDS:
        battle.sides[0].elixir = 100000
        force_card(battle, 0, spell, 0)
        assert battle.play_card(0, spell, *CAST), "play refused"
    else:
        battle.pending_spells.append((battle.time_ms, 0, spell, *CAST))


_MEASURED = {}


def _measure(spell, seed=SEED, ticks=ZONE_TICKS, fresh=False):
    """(battle, arrivals, moved) for one cast.

    arrivals: one dict per new child id, in arrival order, with the end-of-step
    clock, tick, position, ring distance from CAST and deploy countdown.
    moved: {child id: clock at the end of the step it first left DEPLOYING}.
    The run is cached by (spell, seed, ticks); fresh=True forces a new battle.
    """
    key = (spell, seed, ticks)
    if not fresh and key in _MEASURED:
        return _MEASURED[key]
    child = CHILD[spell]
    battle = _battle(seed)
    _cast(battle, spell)
    arrivals = []
    seen = set()
    moved = {}
    for _ in range(ticks):
        battle.step()
        now = battle.time_ms
        for unit in battle.units:
            if unit.card != child or unit.id in seen:
                continue
            seen.add(unit.id)
            entity = unit.entity
            arrivals.append({
                "tick": battle.tick,
                "t": now,
                "id": unit.id,
                "x": entity.x,
                "y": entity.y,
                "r": math.hypot(entity.x - CAST[0], entity.y - CAST[1]),
                "deploy": unit.deploy_countdown,
                "state": entity.state,
            })
        for unit in battle.units:
            if (unit.card == child and unit.id in seen
                    and unit.entity.state != S.DEPLOYING):
                moved.setdefault(unit.id, now)
    _MEASURED[key] = (battle, arrivals, moved)
    return _MEASURED[key]


def _reference_waves(row):
    return (row["life_duration"] - row["spawn_initial_delay"]) // row["spawn_interval"]


class GraveyardRowTest(unittest.TestCase):
    """The two rows' schedules and the reference arithmetic they disagree with."""

    def test_graveyard_row(self):
        row = SPELLS["Graveyard"]
        self.assertEqual(row["spawn_character"], "Skeleton")
        self.assertEqual(row["spawn_interval"], 567)    # was 500 (2023 row)
        self.assertEqual(row["spawn_initial_delay"], 2200)
        self.assertEqual(row["spawn_min_radius"], 3000)
        self.assertEqual(row["radius"], 4000)
        self.assertEqual(row["life_duration"], 9000)    # was 9500
        # The shipped rework's own 12 delays, kept on the row.
        self.assertEqual(row["spawn_delays"], [2200, 2700, 3300, 3800, 4400, 4900,
                                               5500, 6000, 6500, 7100, 7600, 8200])
        self.assertEqual(row["spawn_time"], 400)
        self.assertEqual(row["spawn_number"], 1)
        self.assertEqual(row["spawn_max_count"], 0)
        self.assertEqual(CARDS["Skeleton"]["deploy_time"], 1000)
        self.assertEqual(CARDS["Skeleton"]["collision_radius"], 500)
        # Reference: total = (life - delay) // interval, last at delay +
        # (total - 1) * interval.
        self.assertEqual(_reference_waves(row), 11)
        self.assertEqual(row["spawn_initial_delay"]
                         + (_reference_waves(row) - 1) * row["spawn_interval"],
                         7870)
        # Reference ring: min + next(radius - collision - min) has only 500
        # values of room, and the child deploys for SpawnTime.
        self.assertEqual(row["radius"] - CARDS["Skeleton"]["collision_radius"]
                         - row["spawn_min_radius"], 500)
        self.assertEqual(row["spawn_time"], 400)

    def test_skeleton_king_graveyard_row(self):
        row = SPELLS["SkeletonKingGraveyard"]
        self.assertEqual(row["spawn_character"], "SkeletonKingSkeleton")
        self.assertEqual(row["spawn_interval"], 250)
        self.assertEqual(row["spawn_initial_delay"], 250)
        # Shipped AEO ring 2500..3500 since 2026-12-01 (data-shipped; 2023: 3000..4000).
        self.assertEqual(row["spawn_min_radius"], 2500)
        self.assertEqual(row["radius"], 3500)
        self.assertEqual(row["life_duration"], 10000)
        self.assertEqual(row["spawn_time"], 400)
        self.assertEqual(row["spawn_number"], 1)
        self.assertEqual(row["spawn_max_count"], 0)
        self.assertEqual(CARDS["SkeletonKingSkeleton"]["deploy_time"], 1000)
        self.assertEqual(_reference_waves(row), 39)
        self.assertEqual(row["spawn_initial_delay"]
                         + (_reference_waves(row) - 1) * row["spawn_interval"],
                         9750)
        self.assertEqual(row["radius"]
                         - CARDS["SkeletonKingSkeleton"]["collision_radius"]
                         - row["spawn_min_radius"], 500)

    def test_the_champion_graveyard_is_reachable_only_as_a_row(self):
        # Not a card in a deck: _cost falls back to 99 and play_card refuses it.
        # The reference reaches it through ability_skeleton_king, which this
        # engine has no activation path for, so _measure injects the row.
        self.assertNotIn("SkeletonKingGraveyard", SPELL_CARDS)
        battle = Battle(decks=(("SkeletonKingGraveyard",) * 8,
                               ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        self.assertEqual(battle._cost("SkeletonKingGraveyard"), 99)
        self.assertFalse(battle.can_play(0, "SkeletonKingGraveyard"))
        self.assertFalse(battle.play_card(0, "SkeletonKingGraveyard", *CAST))


class GraveyardTimelineTest(unittest.TestCase):
    """Twelve Skeletons, first firing at 2200, a 567 ms cadence (2026-12 rework)."""

    # Observed end-of-step clocks: firing k is due at 2200 + 567 k and lands
    # on the 50 ms grid (the table's own delays are 2200..8200 ms, 500-600 ms
    # apart; the engine's fixed cadence reaches 8450).
    WAVES = [2250, 2850, 3400, 4000, 4550, 5100, 5700, 6250, 6800, 7400, 7950, 8500]

    def test_the_measured_timeline(self):
        battle, arrivals, moved = _measure("Graveyard")
        times = [a["t"] for a in arrivals]
        waves = sorted(set(times))
        self.assertEqual(len(arrivals), 12)
        self.assertEqual(len(waves), 12)
        self.assertEqual(waves, self.WAVES)
        self.assertEqual(times, waves)
        self.assertEqual([a["tick"] for a in arrivals],
                         [45, 57, 68, 80, 91, 102, 114, 125, 136, 148, 159, 170])
        self.assertEqual({b - a for a, b in zip(waves, waves[1:])}, {550, 600})
        self.assertEqual((min(waves), max(waves)), (2250, 8500))
        # Creation times, not observation times: 2200 .. 8450. The reference
        # total is one fewer and its last firing is 580 ms earlier.
        self.assertEqual(min(times) - TICK_MS, 2200)
        self.assertEqual(max(times) - TICK_MS, 8450)
        self.assertEqual(max(times) - TICK_MS
                         - (SPELLS["Graveyard"]["spawn_initial_delay"]
                            + (_reference_waves(SPELLS["Graveyard"]) - 1)
                            * SPELLS["Graveyard"]["spawn_interval"]), 580)

    def test_the_ring_radius_distribution(self):
        _, arrivals, _ = _measure("Graveyard", ticks=260)
        radii = [round(a["r"], 1) for a in arrivals]
        # Pinned in arrival order at SEED. The engine's arithmetic is
        # 3000 + next(1000), i.e. [3000, 3999); integer coordinate truncation
        # and same-tick body pushes move the measured value a few dozen units
        # either side (the reference subtracts the 500 collision radius, so its
        # own band is [3000, 3499)).
        # Re-pinned 2026-12 for the 12-body rework cadence: the draws are the
        # same sequence; the 5th and 11th differ by the same-tick pushes of a
        # different neighbour timing. 3663.8 -> 3663.5 with the cast on the
        # deploy-mask tile centre (+500, +500): the same draw, another push.
        self.assertEqual(radii, [
            3141.3, 3307.0, 3468.4, 3726.6, 3663.5, 3622.0, 3970.6,
            3047.9, 3372.0, 3900.5, 2913.5, 3699.1,
        ])
        # Re-pinned 2026-12-02 (data-shipped merged with main's replay-reds): the
        # same draws; main's facing seed at creation changes the same-tick pushes
        # between deploying Skeletons, so the 11th arrival moves 2902.5 -> 2913.5
        # (on main alone it moved 2987.6 -> 2994.4) and the mean 3485.1 -> 3486.0.
        self.assertAlmostEqual(min(radii), 2913.5, places=1)
        self.assertAlmostEqual(max(radii), 3970.6, places=1)
        self.assertAlmostEqual(sum(radii) / len(radii), 3486.0, places=1)
        for radius in radii:
            self.assertGreaterEqual(radius, 2800.0)
            self.assertLessEqual(radius, 4200.0)

    def test_every_skeleton_deploys_for_its_row_time(self):
        _, arrivals, moved = _measure("Graveyard")
        self.assertEqual({a["deploy"] for a in arrivals}, {950})
        self.assertEqual({a["state"] for a in arrivals}, {S.DEPLOYING})
        # The spawn tick itself is the first decrement, so the child appears at
        # 950 and walks 1000 ms after its creation. The reference would use
        # SpawnTime 400, not the Skeleton row's 1000.
        for arrival in arrivals:
            self.assertEqual(moved[arrival["id"]] - (arrival["t"] - TICK_MS),
                             1000)
            self.assertIsNotNone(moved[arrival["id"]])
        self.assertEqual(SPELLS["Graveyard"]["spawn_time"], 400)

    def test_the_schedule_stops_after_the_zone_life(self):
        battle, arrivals, _ = _measure("Graveyard")
        self.assertEqual(battle.time_ms, ZONE_TICKS * TICK_MS)
        self.assertEqual(len(arrivals), 12)          # no late child
        self.assertEqual(battle.pending_spawns, [])  # schedule drained
        self.assertEqual(battle.zones, [])           # this row makes no Zone
        self.assertLessEqual(max(a["t"] for a in arrivals) - TICK_MS,
                             SPELLS["Graveyard"]["life_duration"])
        # The last engine child is 550 ms inside the 9000 ms life (the table's
        # last, 8200, is 800 ms inside it).
        self.assertEqual(SPELLS["Graveyard"]["life_duration"]
                         - (max(a["t"] for a in arrivals) - TICK_MS), 550)


class SkeletonKingGraveyardTimelineTest(unittest.TestCase):
    """Forty SkeletonKingSkeletons, first firing at 250, 250 ms apart."""

    def test_the_measured_timeline(self):
        battle, arrivals, moved = _measure("SkeletonKingGraveyard")
        times = [a["t"] for a in arrivals]
        waves = sorted(set(times))
        self.assertEqual(len(arrivals), 40)
        self.assertEqual(len(waves), 40)
        self.assertEqual(waves, [300 + 250 * k for k in range(40)])
        self.assertEqual(times, waves)
        self.assertEqual([a["tick"] for a in arrivals],
                         [6 + 5 * k for k in range(40)])
        self.assertEqual([b - a for a, b in zip(waves, waves[1:])],
                         [250] * 39)
        self.assertEqual((min(waves), max(waves)), (300, 10050))
        self.assertEqual(min(times) - TICK_MS, 250)
        # The engine's last firing lands exactly on life_duration (10000); the
        # reference stops at 9750, because its total is (10000 - 250) // 250.
        self.assertEqual(max(times) - TICK_MS, 10000)
        self.assertEqual(max(times) - TICK_MS,
                         SPELLS["SkeletonKingGraveyard"]["life_duration"])
        self.assertEqual(_reference_waves(SPELLS["SkeletonKingGraveyard"]), 39)

    def test_the_ring_radius_distribution(self):
        _, arrivals, _ = _measure("SkeletonKingGraveyard", ticks=260)
        radii = [round(a["r"], 1) for a in arrivals]
        # Re-pinned 2026-11-30 (aa80902): SpawnClones makes every child a
        # clone (crforge CharacterSpawns.areaSpawn calls child.markClone,
        # CharacterSpawns.java:1428 @ 1f4243c4), and a DEPLOYING clone does not
        # collide (movement.collides, the crforge collision gate), so the
        # deploying champion skeletons no longer push each other off their ring
        # draw. The draws are unchanged: where the old pin and this one differ
        # the old value was a same-tick push (e.g. 3828.2 -> 3812.7, and 3970.6
        # / 3047.9 now equal the Graveyard's own unpushed draws at that seed).
        # Re-pinned 2026-12-01 (data-shipped): the shipped AEO.SkeletonKingGraveyard
        # ring is Radius 3500 / SpawnMinRadius 2500 (the 2023 row said 4000 /
        # 3000; the same 500-unit band after the 500 collision radius), so every
        # draw sits 500 further in where the band is reached.
        self.assertEqual(radii, [
            2641.0, 2807.0, 2968.5, 3226.8, 3312.3, 3121.7, 3470.6, 2548.0,
            2872.7, 3399.9, 2540.5, 3198.7, 3121.7, 3288.2, 3137.7, 3021.7,
            3474.4, 2810.9, 3349.2, 3029.2, 3398.0, 2588.4, 2875.0, 3084.3,
            3071.1, 2551.3, 3382.5, 2690.5, 3294.1, 3104.1, 3206.4, 2970.6,
            3080.3, 3273.9, 2613.3, 2577.3, 3049.4, 3064.7, 3474.0, 3070.8,
        ])
        self.assertAlmostEqual(min(radii), 2540.5, places=1)
        self.assertAlmostEqual(max(radii), 3474.4, places=1)
        self.assertAlmostEqual(sum(radii) / len(radii), 3044.0, places=1)
        for radius in radii:
            self.assertGreaterEqual(radius, 2300.0)
            self.assertLessEqual(radius, 3700.0)
        self.assertEqual(SPELLS["SkeletonKingGraveyard"]["spawn_time"], 400)

    def test_every_skeleton_deploys_for_its_row_time(self):
        _, arrivals, moved = _measure("SkeletonKingGraveyard")
        self.assertEqual({a["deploy"] for a in arrivals}, {950})
        self.assertEqual({a["state"] for a in arrivals}, {S.DEPLOYING})
        for arrival in arrivals:
            self.assertEqual(moved[arrival["id"]] - (arrival["t"] - TICK_MS),
                             1000)

    def test_the_schedule_stops_after_the_zone_life(self):
        battle, arrivals, _ = _measure("SkeletonKingGraveyard")
        self.assertEqual(battle.time_ms, ZONE_TICKS * TICK_MS)
        self.assertEqual(len(arrivals), 40)
        self.assertEqual(battle.pending_spawns, [])
        self.assertEqual(battle.zones, [])
        self.assertLessEqual(max(a["t"] for a in arrivals) - TICK_MS,
                             SPELLS["SkeletonKingGraveyard"]["life_duration"])
        self.assertEqual(SPELLS["SkeletonKingGraveyard"]["life_duration"]
                         - (max(a["t"] for a in arrivals) - TICK_MS), 0)


class SeedDeterminismTest(unittest.TestCase):
    """The ring draws are the battle's single RNG: same seed, same children."""

    FIRST = {
        # Graveyard re-pinned 2026-12: the rework cadence moves the clocks;
        # the ring draws are the same (the 6th seed-10 point differs by a
        # neighbour push, 5292/10785 -> 5284/10783). The points are the
        # deploy-mask tile centre's (+500 on each axis, main 2026-12-01).
        ("Graveyard", 9): [
            (2250, 6350, 9904), (2850, 8270, 7631), (3400, 12475, 12677),
            (4000, 10569, 14065), (4550, 10130, 13342), (5100, 9572, 13894),
        ],
        ("Graveyard", 10): [
            (2250, 9629, 7417), (2850, 9445, 13628), (3400, 7234, 7450),
            (4000, 5729, 11688), (4550, 11447, 13886), (5100, 5806, 11290),
        ],  # (5100, 5784, 11283) before main's facing seed at creation (2026-12-02 merge)
        # The champion's children are clones that do not collide while they
        # deploy (re-pinned 2026-11-30 after aa80902, see the radius test), so
        # from the fifth child on they keep their raw ring draw where the
        # Graveyard's ordinary Skeletons are pushed by their neighbours.
        # Re-pinned 2026-12-01 (data-shipped): the 2500..3500 ring (was
        # 3000..4000) moves every draw.
        ("SkeletonKingGraveyard", 9): [
            (300, 6842, 9997), (550, 8467, 8090), (800, 12071, 12382),
            (1050, 10426, 13587), (1300, 10091, 12984), (1550, 9651, 13289),
        ],
        ("SkeletonKingGraveyard", 10): [
            (300, 9608, 7917), (550, 9454, 13128), (800, 7533, 7851),
            (1050, 6206, 11538), (1300, 11198, 13453), (1550, 6234, 11308),
        ],
    }

    def test_same_seed_replays_every_point_and_tick(self):
        for spell in CHILD:
            with self.subTest(spell=spell):
                _, first, _ = _measure(spell, seed=9, ticks=260)
                _, second, _ = _measure(spell, seed=9, ticks=260, fresh=True)
                replay = [(a["t"], a["x"], a["y"]) for a in first]
                self.assertEqual(replay, [(a["t"], a["x"], a["y"])
                                          for a in second])
                self.assertEqual(replay[:6], self.FIRST[(spell, 9)])

    def test_another_seed_draws_another_ring(self):
        for spell in CHILD:
            with self.subTest(spell=spell):
                _, rows, _ = _measure(spell, seed=10, ticks=260)
                replay = [(a["t"], a["x"], a["y"]) for a in rows]
                self.assertEqual(replay[:6], self.FIRST[(spell, 10)])
                self.assertNotEqual(replay[:6], self.FIRST[(spell, 9)])
                # The tick schedule is a property of the row, not the seed.
                self.assertEqual([a["t"] for a in rows][:6],
                                 [t for t, _, _ in self.FIRST[(spell, 9)]])


if __name__ == "__main__":
    unittest.main()
