"""The lifetime decay is gated on the entity state, as crforge's hit points visit is.

Reference
=========
``core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java`` at commit
``1f4243c4aec474199ba83edc329b651686c350c6``:

* ``HitPointsComponent.visit`` (5895-5900) returns before the decay while the
  hit points are spent or the state is ``DEPLOYING``, ``WAITING_TO_DEPLOY`` or
  ``SPAWN_PATHFIND``; only then does it call ``decay()`` (5901-5903);
* ``postHook`` (3877-3898) runs ``EntityStateVisit.stateVisit`` after the
  component passes, so the tick that ends a deploy countdown still shows
  ``DEPLOYING`` to the hit-points component and the first decay visit is the
  next tick.

The port's gate is in ``Battle._tick_unit`` (``src/crsim/battle.py``).

Measured on this tree (2026-11-30)
==================================
* ``scripted_ladder`` ticks 190-215: the Tombstone trio keeps 529/529 through
  tick 212 and first loses one point at 213, matching the recording exactly.
  Before the gate the hero decayed from tick 193 during its 20-tick deploy.
* Building removals move by the deploy window, because the decay visits start
  after it: Cannon 11 is removed on 622 (was 602; 20 deploy ticks), Xbow 11 on
  672 (was 602; 70 deploy ticks), Tombstone 11 on 622, Tesla 11 on 521.
  The earlier "around 621" estimate counted the deploy-ending tick as a decay
  visit; crforge's component order makes that visit a deployment tick, so the
  faithful tick is one later (622).
* A stun during the decay does not hold the timer: the hit-points visit has no
  stun gate, so a stunned Cannon loses the same points and carry per tick as an
  unstunned one.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.tests.hand_support import force_card
from crsim.battle import Battle, TICK_MS
from crsim.replay_commands import plays_from_scenario
from crsim.tests import test_harness as harness

CRFORGE_COMMIT = "1f4243c4aec474199ba83edc329b651686c350c6"

LEVEL = 11
TRIO = (5000011, 5000012, 5000013)


def play_building(card, level):
    """Plays a building near its own king and returns it once it has spawned."""
    battle = Battle(levels=(level, level), king_levels=(level, level))
    force_card(battle, 0, card, 0)
    battle.sides[0].elixir = 100000
    if not battle.play_card(0, card, 3500, 2000):
        raise AssertionError("could not play %s" % card)
    unit = None
    while unit is None:
        battle.step()
        found = [candidate for candidate in battle.units if candidate.card == card]
        if found:
            unit = found[0]
    return battle, unit


def life_span(card, level):
    """Run one building to removal and report the decay's first and last ticks."""
    battle, unit = play_building(card, level)
    spawn_tick = battle.tick
    deploy_end = first_decay = None
    previous = unit.hp.hit_points
    while not unit.removed:
        battle.step()
        if deploy_end is None and unit.entity.state != S.DEPLOYING:
            deploy_end = battle.tick
        if first_decay is None and unit.hp.hit_points < previous:
            first_decay = battle.tick
        previous = unit.hp.hit_points
        if battle.tick >= 2000:
            raise AssertionError("%s level %d never decays away" % (card, level))
    return {
        "spawn_tick": spawn_tick,
        "maximum": unit.hp.maximum,
        "deploy_end": deploy_end,
        "first_decay": first_decay,
        "removal": battle.tick,
        "hit_points": unit.hp.hit_points,
    }


class DeployGateTest(unittest.TestCase):
    """No decay step during the deploy countdown, the stagger or the tunnel."""

    def test_a_building_holds_its_full_hit_points_through_the_deploy_countdown(self):
        # CharacterEntity.java:5895-5900 @ CRFORGE_COMMIT.
        battle, cannon = play_building("Cannon", 11)
        self.assertEqual(cannon.entity.state, S.DEPLOYING)
        self.assertEqual(cannon.decay_step, 137)
        while cannon.entity.state == S.DEPLOYING:
            self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0),
                             "tick %d" % battle.tick)
            battle.step()
        self.assertEqual(battle.tick, 20, "the 1000 ms deploy ends on tick 20")
        # Re-pinned (was MOVING): ResumeHelper.java:70-83 @ CRFORGE_COMMIT
        # resumes a row that cannot hold a route (no movement component, speed
        # 0) as STANDING; the port's deploy end does the same (battle.py
        # _tick_unit) and the recording's Tombstones stand in state 0.
        self.assertEqual(cannon.entity.state, S.STANDING)
        # The step that ends the countdown still visits the hit points as
        # DEPLOYING: the state visit runs in postHook, after the components.
        battle.step()
        self.assertEqual((battle.tick, cannon.hp.hit_points, cannon.hp.decay_carry),
                         (21, 823, 37))

    def test_a_staggered_body_holds_its_decay_until_it_deploys(self):
        battle = Battle(levels=(LEVEL, LEVEL), king_levels=(LEVEL, LEVEL))
        battle._spawn(0, "Cannon", 3500, 2000, wait_ms=500)
        cannon = [unit for unit in battle.units if unit.card == "Cannon"][-1]
        self.assertEqual(cannon.entity.state, S.WAITING_TO_DEPLOY)
        for _ in range(5):
            battle.step()
            self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0),
                             "tick %d" % battle.tick)
        # The stagger ends inside this step and the deploy countdown starts.
        while cannon.entity.state == S.WAITING_TO_DEPLOY:
            battle.step()
        self.assertEqual(cannon.entity.state, S.DEPLOYING)
        self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry), (824, 0))

    def test_a_spawn_pathfinding_body_holds_its_decay(self):
        # No shipped building enters SPAWN_PATHFIND, so the gate is pinned by
        # putting a deployed Cannon in the state the tunneller uses.
        battle, cannon = play_building("Cannon", 11)
        while cannon.entity.state == S.DEPLOYING:
            battle.step()
        cannon.entity.state = S.SPAWN_PATHFIND
        before = (battle.tick, cannon.hp.hit_points, cannon.hp.decay_carry)
        for _ in range(5):
            battle.step()
            self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry),
                             (before[1], before[2]), "tick %d" % battle.tick)
        cannon.entity.state = S.MOVING
        battle.step()
        self.assertLess(cannon.hp.hit_points, before[1],
                        "the decay resumes once the state leaves SPAWN_PATHFIND")


class RemovalTickTest(unittest.TestCase):
    """The deploy window delays every removal by its own length."""

    # (card, level): (maximum, deploy-end tick, first HP loss, removal tick)
    BUILDINGS = {
        ("Cannon", 1): (322, 20, 22, 628),
        ("Cannon", 5): (470, 20, 22, 623),
        ("Cannon", 11): (824, 20, 21, 622),
        ("Cannon", 16): (1316, 20, 21, 621),
        ("Xbow", 1): (1000, 70, 71, 673),  # Re-pinned 2026-12-01: a level-1 side plays the card at its rarity's first level (Epic 6; was 625 / 671)
        ("Xbow", 11): (1600, 70, 71, 672),
        ("Tombstone", 1): (250, 20, 23, 630),  # Re-pinned 2026-12-01: a level-1 side plays the card at its rarity's first level (Rare 3; was 207 / 629)
        ("Tombstone", 11): (529, 20, 22, 622),
        ("Tesla", 11): (1182, 20, 21, 521),
    }

    def test_every_building_holds_through_deploy_then_decays_to_removal(self):
        for (card, level), expected in self.BUILDINGS.items():
            with self.subTest(card=card, level=level):
                span = life_span(card, level)
                self.assertEqual(
                    (span["maximum"], span["deploy_end"], span["first_decay"],
                     span["removal"]),
                    expected, "%s level %d" % (card, level))
                self.assertEqual(span["spawn_tick"], 1)
                self.assertEqual(span["hit_points"], 0)

    def test_a_building_decays_for_its_full_lifetime_after_deploy(self):
        # Cannon 11: 30,000 ms of lifetime is 600 decay visits of 50 ms, but the
        # carry rule kills it on visit 602 (HitPointsTest.java, HitPoints.decay).
        # The 1,000 ms deploy is 20 visits that take no step, so 21 + 601 = 622.
        span = life_span("Cannon", 11)
        self.assertEqual(span["deploy_end"] - span["spawn_tick"] + 1, 20)
        self.assertEqual(span["removal"] - span["spawn_tick"] + 1, 622)
        # The full-life building is only 20 points below its maximum when the
        # deploy ends, so the deploy window is worth exactly 20 decay visits.
        battle, cannon = play_building("Cannon", 11)
        while cannon.entity.state == S.DEPLOYING:
            battle.step()
        self.assertEqual(cannon.hp.hit_points, 824)

    def test_the_decay_arithmetic_is_unchanged_by_the_gate(self):
        # The gate delays the first visit; every visit still applies
        # decay_step and keeps the carry. Visit 1 of Cannon 11 removes one and
        # carries 37, visit 3 removes two and carries 11.
        battle, cannon = play_building("Cannon", 11)
        while cannon.entity.state == S.DEPLOYING:
            battle.step()
        expected = ((21, 823, 37), (22, 822, 74), (23, 820, 11), (24, 819, 48))
        for tick, hit_points, carry in expected:
            while battle.tick < tick:
                battle.step()
            self.assertEqual((cannon.hp.hit_points, cannon.hp.decay_carry),
                             (hit_points, carry), "tick %d" % tick)


class StunDuringDecayTest(unittest.TestCase):
    """A stun holds the spawner timer but not the hit-points decay."""

    def test_a_stunned_building_keeps_losing_hit_points_on_the_same_schedule(self):
        def run(stun):
            battle, cannon = play_building("Cannon", 11)
            while cannon.entity.state == S.DEPLOYING:
                battle.step()
            battle.step()
            battle.step()
            if stun:
                cannon.stun_until_ms = battle.time_ms + 5000
            samples = []
            for _ in range(8):
                battle.step()
                samples.append((battle.tick, cannon.hp.hit_points,
                                cannon.hp.decay_carry))
            return samples

        stunned = run(True)
        control = run(False)
        self.assertEqual(stunned, control)
        self.assertEqual([sample[1] for sample in stunned],
                         [820, 819, 818, 816, 815, 814, 812, 811])
        # The stun is really running while those decay steps land.
        self.assertTrue(all(sample[0] < 22 + 5000 // TICK_MS for sample in stunned))


class ScriptedLadderTrioTest(unittest.TestCase):
    """The recording's Tombstone trio holds 529 through tick 212 and decays at 213."""

    @classmethod
    def setUpClass(cls):
        battle, frames, scenario, id_to_name = harness.replay_battle("scripted_ladder", LEVEL)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        cls.boards = {}
        cls.recorded = {}
        for tick in range(216):
            for side, card, x, y in plays.get(tick, []):
                force_card(battle, side, card, 0)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)
            cls.boards[tick] = {
                unit.id: (unit.hp.hit_points if unit.hp else 0, unit.entity.state)
                for unit in battle.units if unit.id in TRIO}
            cls.recorded[tick] = {
                entity["id"]: (entity.get("hp"), entity.get("state"))
                for entity in frames[tick]["entities"] if entity.get("id") in TRIO}

    def test_the_trio_holds_529_through_212_and_first_decays_at_213(self):
        # CharacterEntity.java:5895-5900 and postHook (3877-3898) @ CRFORGE_COMMIT.
        for tick in range(192, 211):
            with self.subTest(tick=tick):
                self.assertEqual(self.boards[tick][5000012], (529, S.DEPLOYING))
                self.assertEqual(self.boards[tick][5000013], (529, S.DEPLOYING))
                self.assertEqual(self.boards[tick][5000011], (2559997, S.DEPLOYING))
        # The deploy ends on 211; the hit points still hold their maximum for
        # the two visits after it before the first decay step. Re-pinned (was
        # MOVING on 211): a speed-0 row resumes STANDING (ResumeHelper.java:
        # 70-83 @ CRFORGE_COMMIT), as the recording shows. The state on 212
        # onward is pinned by test_the_post_deploy_state_matches_the_recording.
        self.assertEqual(self.boards[211][5000012], (529, S.STANDING))
        self.assertEqual(self.boards[212][5000012][0], 529)
        self.assertEqual(self.recorded[212][5000012][0], 529)
        self.assertEqual(self.boards[213][5000012][0], 528)
        self.assertEqual(self.boards[213][5000013][0], 528)
        self.assertEqual(self.recorded[213][5000012][0], 528)
        self.assertEqual(self.recorded[213][5000013][0], 528)

    def test_the_trio_hp_matches_the_recording_at_every_tick_192_to_215(self):
        for tick in range(192, 216):
            with self.subTest(tick=tick):
                self.assertEqual(
                    [self.boards[tick][unit_id][0] for unit_id in TRIO],
                    [self.recorded[tick][unit_id][0] for unit_id in TRIO])

    def test_the_deploy_ending_tick_stands_as_the_recording_does(self):
        # Re-pinned (was the engine MOVING against the recording's 0): the
        # deploy end now resumes a speed-0 row STANDING, as crforge's
        # ResumeHelper.java:70-83 @ CRFORGE_COMMIT does.
        self.assertEqual(self.recorded[211][5000012], (529, S.STANDING))
        self.assertEqual(self.boards[211][5000012], (529, S.STANDING))
        self.assertEqual(
            [self.boards[tick][5000012][0] for tick in range(193, 213)],
            [529] * 20)

    # "resume-standing": Battle._tick_unit set S.MOVING on every targeting
    # resume request, but ResumeHelper.java:70-83 @ CRFORGE_COMMIT resumes a
    # row that cannot hold a route STANDING. Fixed: the trio now stands from
    # 212 as the recording does.
    def test_the_post_deploy_state_matches_the_recording(self):
        self.assertEqual(
            [[self.boards[tick][unit_id][1] for unit_id in TRIO]
             for tick in range(211, 216)],
            [[self.recorded[tick][unit_id][1] for unit_id in TRIO]
             for tick in range(211, 216)])


if __name__ == "__main__":
    unittest.main()
