"""Determinism of the simulation mechanics added for vision-bridge fidelity.

Every mechanic here is one the perception bridge has to fold from an event log:
the Graveyard's seeded ring scatter, the persistent Poison/Tornado/Earthquake/
Rage zones, Rage's buff, the LavaHound's death spawn that flies back to a ring,
the Skeleton Barrel's container, bomb death blasts, and the Miner's tunnel.

What this file measures:

1. Each mechanic run twice from the same seed produces the same full-state hash
   on every tick.  The hash covers every unit's id/kind/card/side/position/HP/
   state and live buff payload, every projectile's id/position/travel/flag,
   every zone's numbers (timers, damage, heal, attract/push and buff row), both
   crown counts and the clock.  The battle's random-source state is compared
   tick by tick as well, so a divergence cannot hide behind an unconsumed draw.
2. The Graveyard's scatter is a pure function of the seed: the same seed draws
   the same 12 ring points twice (15 before the 2026-12 Graveyard_rework row), a different seed draws different points.
3. `replay_from_seed` and `Bridge.fork` fold a log with zones, a death spawn and
   a Graveyard, and the parent and two folds agree tick by tick.  Mutating a
   fork's terrain, hand, units, views, selection chains, pending queues and RNG
   leaves the parent untouched.
4. `counterfactual` recovers the parent from a log with one edited event and
   consumes none of the parent's RNG.
5. `snapshot()` is stable across two calls and survives `json.dumps` /
   `json.loads` unchanged (the bridge's tower table has JSON-safe string keys
   and still answers legacy `(team, side)` tuple lookups).

The assertions are equalities, not pinned digest strings: the hash is only a
compact comparison, and literal digests are not stable guarantees across
interpreters.
"""

import hashlib
import json
import math
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from crsim import bridge as B  # noqa: E402
from crsim.battle import Battle  # noqa: E402

SEED = 0x51E3D
TICKS = 200


# ---------------------------------------------------------------------------
# state readers
# ---------------------------------------------------------------------------

def status_rows(unit):
    """A unit's live area-buff payload, without the object-identity source key.

    A stacking buff's dict key is `(name, Zone.source_key)`, and `source_key` is
    `id(zone)`, so the raw key differs between two otherwise identical battles
    in one process.  What the next tick actually reads is the name and the
    payload of every instance, so hash the sorted (name, until, multipliers)
    rows instead; the multiplicity stays visible.
    """
    rows = []
    for key, (until_ms, speed_multiplier, hit_speed_multiplier) in unit.status_buffs.items():
        name = key[0] if isinstance(key, tuple) else key
        rows.append((name, until_ms, speed_multiplier, hit_speed_multiplier))
    return tuple(sorted(rows, key=repr))


def unit_rows(battle):
    """Every unit in the battle, in id order: the fields a fold must reproduce."""
    rows = [
        (unit.id, unit.kind, unit.card, unit.side,
         unit.entity.x, unit.entity.y,
         unit.hp.hit_points if unit.hp is not None else 0,
         unit.hp.maximum if unit.hp is not None else 0,
         unit.entity.state, unit.stun_until_ms, unit.slow_until_ms,
         unit.slow_multiplier, unit.hit_speed_multiplier, status_rows(unit))
        for unit in battle.units
    ]
    return sorted(rows)


def projectile_rows(battle):
    rows = [(p.id, p.x, p.y, p.travelled, bool(p.dead)) for p in battle.projectiles]
    return sorted(rows)


def zone_rows(battle):
    """The numbers a persistent zone ticks on, in append (creation) order.

    The current Zone split the old single pull step into an attract/lateral push
    pair plus a heal tail, so the row hashes every field `Zone.tick` and its
    damage/buff/pull/heal helpers can read on the next tick.  `source_key` is
    deliberately absent: it is `id(self)` and only tags buff instances.
    """
    rows = []
    for zone in battle.zones:
        rows.append((
            zone.side, zone.card, zone.x, zone.y, zone.radius,
            zone.until_ms, zone.life_ms,
            zone.next_damage_ms, zone.next_buff_ms, zone.next_heal_ms,
            zone.heal_until_ms, zone.hit_frequency, zone.buff_period,
            zone.damage, zone.tower_damage, zone.building_percent,
            zone.heal, zone.over_heal,
            zone.speed_multiplier, zone.hit_speed_multiplier,
            zone.pulls, zone.attract_percentage, zone.lateral_push_percentage,
            zone.push_mass_factor, zone.push_speed_factor,
            zone.attract_min_angle, zone.attract_max_angle,
            zone.buff_name, zone.buff_time, zone.only_own,
            zone.hits_air, zone.hits_ground, zone.enable_stacking,
            zone.attacker.id if zone.attacker is not None else None,
        ))
    return tuple(rows)


def full_state(battle):
    return {
        "tick": battle.tick,
        "time_ms": battle.time_ms,
        "units": unit_rows(battle),
        "projectiles": projectile_rows(battle),
        "zones": zone_rows(battle),
        "crowns": (battle.crowns(0), battle.crowns(1)),
        "game_over": battle.game_over,
        "winner": battle.winner,
    }


def state_hash(battle):
    """SHA-256 over the full observable state.  Used for equality only."""
    payload = repr(full_state(battle)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def count_card(battle, card):
    return sum(1 for unit in battle.units if unit.card == card)


def eight(*cards):
    """Exactly eight deck cards, padded by repetition."""
    return tuple((cards * 8)[:8])


def arm(battle, side, card):
    """Give a side elixir and put a card in hand slot 0."""
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


# ---------------------------------------------------------------------------
# mechanic scenarios
#
# Each factory returns a fresh Battle positioned at the start of the scenario.
# Some have already taken one engine step or run a death hook; that is part of
# the scenario, and the deterministic run starts from that exact state.
# ---------------------------------------------------------------------------

def graveyard_battle(seed=SEED):
    battle = Battle(decks=(eight("Graveyard", "Knight"), eight("Knight")), seed=seed)
    arm(battle, 0, "Graveyard")
    assert battle.play_card(0, "Graveyard", 9500, 16500)  # a tile centre (deploy mask)
    return battle


def tornado_battle(seed=SEED):
    battle = Battle(decks=(eight("Tornado", "Knight"), eight("Knight")), seed=seed)
    # An enemy body inside the 5500-unit radius so the pull has something to drag.
    # The centre is on dry land (y = 18500), so the grid does not refuse the pull
    # into the river at y = 16000.  Cast on the tile centre (9500, 18500), where
    # play_card's deploy mask lands a spell (was (9000, 18000), Knight (9600,
    # 18600): the Knight keeps its (600, 600) offset from the centre).
    battle._spawn(1, "Knight", 10100, 19100)
    arm(battle, 0, "Tornado")
    assert battle.play_card(0, "Tornado", 9500, 18500)
    return battle


def zones_battle(seed=SEED):
    battle = Battle(decks=(eight("Poison", "Earthquake", "Knight", "Musketeer"),
                           eight("Knight")), seed=seed)
    battle._spawn(1, "Knight", 8600, 15600)
    battle._spawn(1, "Cannon", 9800, 16600)  # gives Earthquake its building share
    arm(battle, 0, "Poison")
    assert battle.play_card(0, "Poison", 9000, 16000)
    arm(battle, 0, "Earthquake")
    assert battle.play_card(0, "Earthquake", 9200, 16200)
    return battle


def rage_battle(seed=SEED):
    battle = Battle(decks=(eight("Rage", "Knight"), eight("Knight")), seed=seed)
    battle._spawn(0, "Knight", 9000, 17000)  # inside Rage's 3000-unit radius
    arm(battle, 0, "Rage")
    assert battle.play_card(0, "Rage", 9000, 16000)
    return battle


def lavahound_battle(seed=SEED):
    battle = Battle(decks=(eight("LavaHound", "Knight"), eight("Knight")), seed=seed)
    battle._spawn(0, "LavaHound", 9000, 16000)
    battle.step()
    hound = next(u for u in battle.units if u.card == "LavaHound")
    battle.on_death(hound)  # queues six LavaPups with a 2500-unit fly-back ring
    return battle


def barrel_battle(seed=SEED):
    battle = Battle(decks=(eight("SkeletonBalloon", "Knight"), eight("Knight")),
                    seed=seed)
    battle._spawn(0, "SkeletonBalloon", 9000, 16000)
    battle.step()
    balloon = next(u for u in battle.units if u.card == "SkeletonBalloon")
    battle.on_death(balloon)  # queues the SkeletonContainerNew token
    return battle


def bomb_battle(seed=SEED):
    battle = Battle(decks=(eight("GiantSkeletonBomb", "Knight"), eight("Knight")),
                    seed=seed)
    battle._spawn(0, "GiantSkeletonBomb", 9000, 16000)
    bomb = next(u for u in battle.units if u.card == "GiantSkeletonBomb")
    battle._spawn(1, "Knight", 9000, 17500)  # 1500 units: inside 3000
    battle._spawn(1, "Knight", 9000, 21000)  # 5000 units: outside
    battle.on_death(bomb)
    return battle


def miner_battle(seed=SEED):
    battle = Battle(decks=(eight("Miner", "Knight"), eight("Knight")), seed=seed)
    arm(battle, 0, "Miner")
    assert battle.play_card(0, "Miner", 9000, 14000)
    return battle


def run(factory, ticks=TICKS, probe=None):
    """Run a scenario, recording a state hash and the RNG state on every tick.

    The probe is called on the same cadence as the hash, before each step, so a
    scenario can assert that the mechanic it exercises actually happened.
    """
    battle = factory()
    hashes = []
    rng_states = []
    probes = []
    for _ in range(ticks):
        hashes.append(state_hash(battle))
        rng_states.append(battle.random.state)
        if probe is not None:
            probes.append(probe(battle))
        battle.step()
    hashes.append(state_hash(battle))
    rng_states.append(battle.random.state)
    if probe is not None:
        probes.append(probe(battle))
    return battle, hashes, rng_states, probes


# ---------------------------------------------------------------------------
# 1. per-mechanic determinism
# ---------------------------------------------------------------------------

class MechanicDeterminismTest(unittest.TestCase):
    """Same seed -> identical full state and RNG stream on every tick."""

    def assert_deterministic(self, factory, ticks=TICKS, probe=None):
        first, hashes_a, rng_a, probes_a = run(factory, ticks, probe)
        second, hashes_b, rng_b, probes_b = run(factory, ticks, probe)

        self.assertEqual(len(hashes_a), ticks + 1)
        self.assertEqual(hashes_a, hashes_b, "full state diverged between two seeded runs")
        self.assertEqual(rng_a, rng_b, "the RNG stream was consumed differently")
        self.assertEqual(probes_a, probes_b, "the scenario's own observations diverged")
        self.assertEqual(first.tick, second.tick)
        self.assertGreaterEqual(first.tick, ticks, "the run did not reach its horizon")
        # Guard against a vacuous pass where the arena never changed at all.
        self.assertGreater(len(set(hashes_a)), 1, "state never changed during the run")
        return first, probes_a

    def test_graveyard_ring_scatter_is_deterministic(self):
        def probe(battle):
            return tuple(sorted(u.id for u in battle.units if u.card == "Skeleton"))

        battle, observations = self.assert_deterministic(graveyard_battle, probe=probe)
        spawned = set()
        for ids in observations:
            spawned.update(ids)
        # 12 since 2026-12: AEO.Graveyard_rework (real game > crforge; was 15).
        self.assertGreaterEqual(len(spawned), 12,
                                "the Graveyard did not produce its twelve skeletons")

    def test_tornado_pull_is_deterministic(self):
        def probe(battle):
            cards = tuple(sorted(zone.card for zone in battle.zones))
            knight = next((u for u in battle.units
                           if u.card == "Knight" and u.side == 1), None)
            position = (knight.entity.x, knight.entity.y) if knight else None
            return cards, position

        battle, observations = self.assert_deterministic(tornado_battle, probe=probe)
        self.assertTrue(any("Tornado" in cards for cards, _ in observations),
                        "the Tornado zone never existed")
        start = next(pos for cards, pos in observations
                     if pos is not None and "Tornado" in cards)
        distances = [math.hypot(x - 9500, y - 18500)
                     for cards, (x, y) in observations
                     if (x, y) is not None]
        self.assertLess(min(distances), 300,
                        "the Tornado pull never brought its victim near the centre")
        self.assertLess(min(distances), math.hypot(start[0] - 9500, start[1] - 18500) - 100,
                        "the Tornado did not move its victim")

    def test_poison_and_earthquake_zones_are_deterministic(self):
        def probe(battle):
            zones = tuple(sorted(zone.card for zone in battle.zones))
            hps = {unit.id: (unit.card, unit.hp.hit_points, unit.hp.maximum)
                   for unit in battle.units
                   if unit.hp is not None and unit.card in ("Knight", "Cannon")}
            return zones, tuple(sorted(hps.items()))

        battle, observations = self.assert_deterministic(zones_battle, probe=probe,
                                                         ticks=200)
        seen_zones = {card for zones, _ in observations for card in zones}
        self.assertIn("Poison", seen_zones)
        self.assertIn("Earthquake", seen_zones)

        initial = dict(observations[0][1])
        lowest = {unit_id: hp for unit_id, (_, hp, _) in initial.items()}
        for _, hps in observations:
            for unit_id, (_, hp, _) in dict(hps).items():
                if unit_id in lowest:
                    lowest[unit_id] = min(lowest[unit_id], hp)
        self.assertTrue(any(lowest[unit_id] < hp
                            for unit_id, (_, hp, _) in initial.items()),
                        "no zone tick ever damaged a victim")

        # The building takes Earthquake's 350% share on top of the base tick, so
        # the in-radius Cannon must be damaged too.
        cannons = [unit_id for unit_id, (card, hp, _) in initial.items()
                   if card == "Cannon" and lowest[unit_id] < hp]
        self.assertTrue(cannons, "Earthquake never damaged the building in radius")

    def test_rage_zone_and_buff_are_deterministic(self):
        def probe(battle):
            cards = tuple(sorted(zone.card for zone in battle.zones))
            buffed = sorted(
                (unit.id, round(unit.slow_multiplier, 6),
                 round(unit.hit_speed_multiplier, 6))
                for unit in battle.units
                if unit.status_buffs
            )
            return cards, tuple(buffed)

        battle, observations = self.assert_deterministic(rage_battle, probe=probe,
                                                         ticks=160)
        self.assertTrue(any("Rage" in cards for cards, _ in observations),
                        "the Rage zone never existed")
        self.assertTrue(any(buffed for _, buffed in observations),
                        "Rage never buffed one of its own troops")
        multipliers = {value for _, buffed in observations for _, value, _ in buffed}
        # BUFF.Rage +30% since 2026-12 (real game > crforge; the 2023 row had +35%).
        self.assertIn(1.3, multipliers, "Rage's 130% movement buff never applied")

    def test_lavahound_death_spawn_and_fly_back_is_deterministic(self):
        def probe(battle):
            pups = {u.id: (u.entity.x, u.entity.y) for u in battle.units
                    if u.card == "LavaPups"}
            pending = sum(1 for entry in battle.pending_spawns
                          if entry[2] == "LavaPups")
            return pending, tuple(sorted(pups.items()))

        battle, observations = self.assert_deterministic(lavahound_battle,
                                                         probe=probe, ticks=120)
        self.assertTrue(any(pending >= 6 for pending, _ in observations),
                        "the LavaHound never queued six LavaPups")
        max_distance = 0.0
        for _, pups in observations:
            for _, (x, y) in pups:
                max_distance = max(max_distance, math.hypot(x - 9000, y - 16000))
        self.assertGreaterEqual(max_distance, 2000,
                                "the pups never flew back to the 2500-unit ring")

    def test_skeleton_barrel_container_is_deterministic(self):
        def probe(battle):
            containers = sum(1 for u in battle.units
                             if u.row == "SkeletonContainer")
            skeletons = count_card(battle, "Skeleton")
            pending = sum(1 for entry in battle.pending_spawns
                          if entry[2] == "Skeleton")
            return containers, skeletons, pending

        battle, observations = self.assert_deterministic(barrel_battle,
                                                         probe=probe, ticks=120)
        self.assertTrue(any(containers for containers, _, _ in observations),
                        "the Skeleton Barrel never created its container")
        self.assertTrue(any(pending >= 7 for _, _, pending in observations),
                        "the container never queued seven Skeletons")
        self.assertGreaterEqual(max(skeletons for _, skeletons, _ in observations), 7,
                                "the container never released seven Skeletons")

    def test_bomb_blast_is_deterministic(self):
        def probe(battle):
            units = tuple(sorted(
                (u.id, u.side, u.hp.hit_points if u.hp is not None else 0,
                 u.hp.maximum if u.hp is not None else 0,
                 u.entity.x, u.entity.y)
                for u in battle.units if u.card == "Knight"))
            return units

        battle, observations = self.assert_deterministic(bomb_battle, probe=probe,
                                                         ticks=80)
        initial = {row[0]: row for row in observations[0]}
        # The two controls are distinguished by where they start, before any
        # walking crosses the 20000 line.
        victim = next(row[0] for row in initial.values()
                      if row[1] == 1 and row[5] < 20000)
        far = next(row[0] for row in initial.values()
                   if row[1] == 1 and row[5] >= 20000)

        victim_hp = initial[victim][2]
        victim_max = initial[victim][3]
        far_hp = initial[far][2]
        far_max = initial[far][3]
        # AEO first level 269 since 2026-12-01 (was the 2023 334), level-scaled
        # since data-shipped: 688 at level 11 (wiki).
        self.assertEqual(victim_max - victim_hp, 688,
                         "the GiantSkeletonBomb blast was not 688 damage")
        self.assertEqual(far_hp, far_max,
                         "a victim outside the blast radius was damaged")

        # The blast pushes the victim 1800 units up its lane; it has already
        # happened before the first recorded tick, so compare with the spawn
        # point rather than with observations[0].
        furthest = max(row[5] for rows in observations for row in rows
                       if row[0] == victim)
        self.assertGreater(initial[victim][5], 17500,
                           "the blast never pushed its victim")
        self.assertGreaterEqual(furthest, initial[victim][5])

    def test_miner_tunnel_is_deterministic(self):
        def probe(battle):
            miner = next((u for u in battle.units if u.card == "Miner"), None)
            if miner is None:
                return None
            return (miner.entity.x, miner.entity.y, bool(miner.underground))

        battle, observations = self.assert_deterministic(miner_battle, probe=probe,
                                                         ticks=250)
        present = [obs for obs in observations if obs is not None]
        self.assertTrue(present, "the Miner never entered the arena")
        self.assertTrue(present[0][2], "the Miner did not start underground")
        self.assertFalse(present[-1][2], "the Miner never surfaced")
        self.assertGreaterEqual(present[-1][1], 14000,
                                "the Miner never travelled to its target lane")


# ---------------------------------------------------------------------------
# 2. the Graveyard's ring draws are a function of the seed
# ---------------------------------------------------------------------------

def battle_water(x, y):
    battle = graveyard_battle(SEED)
    return bool(battle.grid.water(x // 500, y // 500) & 1)


class GraveyardScatterSeedTest(unittest.TestCase):
    """The scatter points come from the battle's seeded xorshift, not a global RNG."""

    TICKS = 1  # the cast resolves on the first step and queues every wave at once

    def scatter(self, seed):
        battle = graveyard_battle(seed)
        for _ in range(self.TICKS):
            battle.step()
        points = [(entry[3], entry[4]) for entry in battle.pending_spawns
                  if entry[2] == "Skeleton"]
        return points, battle.random.state

    def test_the_same_seed_draws_the_same_twelve_points(self):
        first_points, first_rng = self.scatter(SEED)
        second_points, second_rng = self.scatter(SEED)

        self.assertEqual(len(first_points), 12,
                         "the Graveyard_rework schedule is 12 waves, so 12 points are queued")
        self.assertEqual(first_points, second_points)
        self.assertEqual(first_rng, second_rng)
        self.assertEqual(len(set(first_points)), len(first_points),
                         "two waves landed on the same pixel point")

        # Re-pinned 2026-12-01 (bounds-fix, docs/FUZZ.md F5): this Graveyard is centred on
        # the river, and a drawn point on water is now relocated to the nearest land
        # (CharacterSpawns.spawnPoint relocates it), which can move it up to a few cells
        # off the 3000..4000 ring (4367 here). The draw itself is unchanged; a point the
        # relocation left alone is still on the ring.
        for x, y in first_points:
            distance = math.hypot(x - 9500, y - 16500)
            self.assertFalse(battle_water(x, y), (x, y))
            self.assertGreaterEqual(distance, 2900 - 1500)
            self.assertLessEqual(distance, 4100 + 1500)

    def test_a_different_seed_draws_different_points(self):
        first_points, first_rng = self.scatter(SEED)
        other_points, other_rng = self.scatter(SEED + 1)

        self.assertNotEqual(first_points, other_points,
                            "a different seed repeated the Graveyard scatter")
        self.assertNotEqual(first_rng, other_rng)
        self.assertEqual(len(other_points), 12)


# ---------------------------------------------------------------------------
# 3. replay + fork: the parent and two folds, and deep isolation
# ---------------------------------------------------------------------------

FOLD_SEED = 0x5EED123

# One event log that forces every fold-relevant mechanic in a short horizon:
#   * a Graveyard (seeded scatter + a 9500 ms spawn schedule),
#   * a Tornado, Poison and Rage (three Zone kinds and a buff),
#   * a SkeletonContainerNew (the barrel's death spawn, seven children),
#   * a GiantSkeletonBomb (a death blast), and
#   * a LavaHound (a body that survives past the fold horizon).
# Playable cards use their shipped numeric ids (what a vision event carries);
# non-playable rows (container, bomb) use their row names.  Rage is deliberately
# passed as its id: `Bridge.inject` resolves the *row name* "Rage" to the
# RageBottle summon, which is recorded as an expected failure below.
def fold_log():
    return [
        {"tick": 0, "team": 0, "card": B.card_id("Graveyard"), "tile": (9000, 16000)},
        {"tick": 0, "team": 1, "card": B.card_id("Knight"), "tile": (9000, 17500)},
        {"tick": 2, "team": 0, "card": B.card_id("Tornado"), "tile": (9000, 16000)},
        {"tick": 4, "team": 0, "card": B.card_id("Poison"), "tile": (9000, 16000)},
        {"tick": 6, "team": 0, "card": B.card_id("Rage"), "tile": (9000, 15000)},
        {"tick": 10, "team": 0, "card": "SkeletonContainerNew", "tile": (9000, 16000)},
        {"tick": 20, "team": 0, "card": "GiantSkeletonBomb", "tile": (9000, 16000)},
        {"tick": 40, "team": 0, "card": B.card_id("LavaHound"), "tile": (9000, 14500)},
    ]


def folded():
    return B.replay_from_seed(fold_log(), seed=FOLD_SEED)


class FoldForkTest(unittest.TestCase):
    def test_the_fold_is_nontrivial(self):
        bridge = folded()
        cards = {unit.card for unit in bridge.battle.units}
        self.assertIn("Skeleton", cards, "the container death spawn never folded")
        self.assertIn("LavaHound", cards)
        self.assertIn("Poison", [zone.card for zone in bridge.battle.zones])
        self.assertIn("Rage", [zone.card for zone in bridge.battle.zones])
        self.assertTrue(bridge.battle.pending_spawns,
                        "the Graveyard schedule left no pending spawns to fold")

    def test_parent_and_two_forks_agree_on_every_tick(self):
        parent = folded()
        left, right = parent.fork(), parent.fork()

        expected = state_hash(parent.battle)
        self.assertEqual(state_hash(left.battle), expected)
        self.assertEqual(state_hash(right.battle), expected)
        self.assertEqual(left.battle.random.state, parent.battle.random.state)
        self.assertEqual(right.battle.random.state, parent.battle.random.state)

        for step in range(40):
            parent.step()
            left.step()
            right.step()
            hashes = (state_hash(parent.battle), state_hash(left.battle),
                      state_hash(right.battle))
            self.assertTrue(hashes[0] == hashes[1] == hashes[2],
                            "fold diverged at +%d ticks: %r" % (step + 1, hashes))
            rngs = (parent.battle.random.state, left.battle.random.state,
                    right.battle.random.state)
            self.assertTrue(rngs[0] == rngs[1] == rngs[2],
                            "RNG diverged at +%d ticks: %r" % (step + 1, rngs))

    def test_mutating_a_fork_does_not_touch_the_parent(self):
        parent = folded()
        fork = parent.fork()
        pb, fb = parent.battle, fork.battle

        before_hash = state_hash(pb)
        before_rng = pb.random.state
        before_hand = list(pb.sides[0].hand.slots)
        before_queue = list(pb.sides[0].hand.queue)
        before_elixir = pb.sides[0].elixir
        before_pending = (len(pb.pending_spawns), len(pb.pending_spells))
        before_terrain = (pb.tile_map.width, pb.tile_map.height,
                          pb.tile_map._bits[0], len(pb.tile_map._road_cells))
        before_views = set(pb.views)
        before_chain_owners = {unit.id: unit.selection.state.owner
                               for unit in pb.units}

        # -- units, views and selection chains ------------------------------
        victim = next(u for u in fb.units if u.card == "Skeleton")
        if victim.hp is not None:
            victim.hp.hit_points = 1
        victim.entity.x = 250
        victim.entity.y = 250
        victim.entity.state = 2
        victim.card = "MutatedSkeleton"
        victim.side = 1
        fb.units.append(fb.units[0])
        fb.views.clear()
        victim.selection.views.clear()
        victim.selection.registered_towers.clear()
        victim.selection.state.owner = None
        victim.selection.state.reference = None

        # -- hand, queue and elixir ----------------------------------------
        fb.sides[0].hand.slots[0] = 0
        fb.sides[0].hand.queue.clear()
        fb.sides[0].elixir = 0

        # -- pending queues -------------------------------------------------
        fb.pending_spawns.append((0, 0, "Skeleton", 250, 250, 11, 0))
        fb.pending_spells.append((0, 0, "Poison", 250, 250))

        # -- terrain and RNG ------------------------------------------------
        fb.tile_map._bits[0] ^= 0x7F
        fb.tile_map._road_cells.clear()
        fb.random.next(1000000)

        # The mutation was real: the fork no longer hashes like its parent.
        self.assertNotEqual(state_hash(fb), before_hash)

        # The parent is byte-for-byte where it was.
        self.assertEqual(state_hash(pb), before_hash)
        self.assertEqual(pb.random.state, before_rng)
        self.assertEqual(pb.sides[0].hand.slots, before_hand)
        self.assertEqual(pb.sides[0].hand.queue, before_queue)
        self.assertEqual(pb.sides[0].elixir, before_elixir)
        self.assertEqual((len(pb.pending_spawns), len(pb.pending_spells)),
                         before_pending)
        self.assertEqual((pb.tile_map.width, pb.tile_map.height,
                          pb.tile_map._bits[0], len(pb.tile_map._road_cells)),
                         before_terrain)
        self.assertIsNotNone(pb.grid)
        self.assertEqual(set(pb.views), before_views)

        # Deep isolation: no mutable object is shared between the two copies,
        # and the parent's views/chains still point at the parent's objects.
        self.assertIsNot(pb.units, fb.units)
        self.assertIsNot(pb.views, fb.views)
        self.assertIsNot(pb.random, fb.random)
        self.assertIsNot(pb.tile_map, fb.tile_map)
        self.assertIsNot(pb.grid, fb.grid)
        self.assertIsNot(pb.pending_spawns, fb.pending_spawns)
        self.assertIsNot(pb.pending_spells, fb.pending_spells)
        self.assertIsNot(pb.sides[0].hand, fb.sides[0].hand)
        self.assertIsNot(pb.sides[0].hand.slots, fb.sides[0].hand.slots)
        self.assertIsNot(pb.sides[0].hand.queue, fb.sides[0].hand.queue)
        for parent_unit, fork_unit in zip(pb.units, fb.units):
            self.assertIsNot(parent_unit, fork_unit)
            self.assertIsNot(parent_unit.entity, fork_unit.entity)
            self.assertIsNot(parent_unit.selection, fork_unit.selection)
            self.assertIsNot(parent_unit.movement_queries,
                             fork_unit.movement_queries)
        for unit in pb.units:
            self.assertIs(unit.selection.state.owner, unit.entity)
            self.assertEqual(unit.selection.state.owner, before_chain_owners[unit.id])
            self.assertIs(pb.views[id(unit.entity)], unit)

    def test_a_row_named_rage_folds_as_a_zone(self):
        """A row name in `SPELL_CARDS` is its own spell row, not its summon body.

        `Bridge.inject` now applies `Battle.play_card`'s rule, so "Rage" queues
        the Rage spell and creates its Zone instead of resolving to RageBottle.
        Used to be an expected failure; the string and numeric-id paths now agree.
        """
        bridge = B.replay_from_seed(
            [{"tick": 0, "team": 0, "card": "Rage", "tile": (9000, 15000)}],
            seed=FOLD_SEED)
        for _ in range(10):
            bridge.step()
        self.assertIn("Rage", [zone.card for zone in bridge.battle.zones])


# ---------------------------------------------------------------------------
# 4. counterfactual: restores the fold, consumes no parent RNG
# ---------------------------------------------------------------------------

class CounterfactualIsolationTest(unittest.TestCase):
    def test_the_true_edit_restores_the_parent_exactly(self):
        parent = folded()
        observed = parent.snapshot()
        parent_hash = state_hash(parent.battle)
        parent_rng = parent.battle.random.state

        events = [dict(event) for event in fold_log()]
        original = dict(events[3])  # the Poison cast
        wrong = [dict(event) for event in events]
        wrong[3] = dict(original, tile=(2000, 2000))

        alternatives = [(3, dict(original)),
                        (3, None),  # a control: delete the Poison entirely
                        (3, dict(original, tile=(15000, 15000)))]
        best, distance, results = B.counterfactual(
            observed, wrong, alternatives, seed=FOLD_SEED)

        self.assertEqual(best, (3, alternatives[0][1]))
        self.assertEqual(distance, 0.0,
                         "the true event did not reproduce the parent snapshot")
        self.assertEqual(len(results), 3)

        # Replaying the log with the recovered edit is the parent.
        restored_events = [dict(event) for event in wrong]
        restored_events[3] = dict(original)
        restored = B.replay_from_seed(restored_events, seed=FOLD_SEED)
        self.assertEqual(state_hash(restored.battle), parent_hash)
        self.assertEqual(restored.snapshot(), observed)
        self.assertEqual(B._snapshot_distance(observed, restored.snapshot()), 0.0)

        # The search is a pure function of (observed, log, seed); it never read
        # or advanced the parent battle's RNG.
        self.assertEqual(parent.battle.random.state, parent_rng)
        self.assertEqual(state_hash(parent.battle), parent_hash)
        self.assertEqual(parent.snapshot(), observed)

        best_again, distance_again, results_again = B.counterfactual(
            observed, wrong, alternatives, seed=FOLD_SEED)
        self.assertEqual((best_again, distance_again), (best, distance))
        self.assertEqual([row[2] for row in results_again],
                         [row[2] for row in results])


# ---------------------------------------------------------------------------
# 5. snapshot: stable, and JSON round-trip
# ---------------------------------------------------------------------------

def json_safe(value):
    """Tuple/int dict keys folded to strings so `json.dumps` can encode them."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if isinstance(key, str):
                safe_key = key
            elif isinstance(key, int):
                safe_key = str(key)
            else:
                safe_key = "|".join(str(part) for part in key)
            result[safe_key] = json_safe(item)
        return result
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


class SnapshotRoundTripTest(unittest.TestCase):
    def test_snapshot_is_stable_and_round_trips_through_json(self):
        bridge = folded()
        self.assertTrue(bridge.battle.zones, "the snapshot scenario has no zones")
        self.assertTrue(bridge.battle.pending_spawns,
                        "the snapshot scenario has no pending spawns")

        first = bridge.snapshot()
        second = bridge.snapshot()
        self.assertEqual(first, second, "two snapshot calls disagreed")

        encoded_a = json.dumps(json_safe(first), sort_keys=True)
        encoded_b = json.dumps(json_safe(second), sort_keys=True)
        self.assertEqual(encoded_a, encoded_b)
        self.assertEqual(json.loads(encoded_a), json_safe(first),
                         "the JSON round-trip was lossy")

    def test_snapshot_is_directly_json_serialisable(self):
        """The snapshot must survive `json.dumps` unchanged.

        `towers` uses a JSON-safe key type (the bridge's ``TowerTable``), and
        every value in the snapshot is plain data.  This test used to record a
        tuple-key failure as an expected failure; the bridge now normalises the
        key, so it is asserted directly.
        """
        snapshot = folded().snapshot()
        encoded = json.dumps(snapshot, sort_keys=True)
        self.assertIsInstance(encoded, str)
        decoded = json.loads(encoded)
        # Round-tripping through JSON preserves every value; the tower table
        # answers both its string and its legacy tuple key.
        self.assertEqual(decoded["tick"], snapshot["tick"])
        self.assertEqual(decoded["units"], json_safe(snapshot["units"]))
        self.assertEqual(len(decoded["towers"]), len(snapshot["towers"]))
        for team in (0, 1):
            for side in ("left", "right", "king"):
                self.assertEqual(decoded["towers"]["%d:%s" % (team, side)],
                                 json_safe(snapshot["towers"][(team, side)]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
