# Dash (Assassin, GoldenKnight, MegaKnight) measured on the shipped rows and against
# crforge's dash path:
#   core/src/main/java/org/crforge/core/pathfinding/move/DashStart.java
#   core/src/main/java/org/crforge/core/pathfinding/move/RouteFollower.java (dashVisit)
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java (landDash)
#   core/src/main/java/org/crforge/core/pathfinding/GridStateSetter.java (enterDash)
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
#
# The dash uses the same movement state machine as the charge: the targeting visit
# winds up over DashCooldown while the reference is inside DashMin/MaxRange, then
# DashStart gives the unit a single-node route and the DASHING state. The movement
# visit walks it at JumpSpeed (for DashConstantTime, then times out), DashImmuneToDamage
# makes it untouchable for damage, and landDash pays DashDamage once - alone, or around
# DashRadius - and pushes by DashPushBack.
#
# Measured 2026-11-30 at battle level 11 (50 ms ticks, 1000 arena units/tile).

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, _rarity, _stat
from crsim.card_data_all import CARDS
from crsim.entity import has_flag, untouchable

LEVEL = 11


def spawned(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, deploy_ms=0, **kwargs)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def scaled_dash(unit, row):
    return _stat(CARDS[row]["dash_damage"], LEVEL, _rarity(unit.row), 1)


class DashRowTest(unittest.TestCase):
    """The three published dash rows and what the configs receive."""

    # Re-pinned 2026-12 (real game > crforge): DashDamage and the Bandit's
    # immunity window come from the shipped Common-rebased rows (13cfed7):
    # Bandit 152 / 150 ms (389 at level 11), Golden Knight 131 (335), Mega
    # Knight 210 (537, S7). The 2023 dump had 320 / 100, 310, 444.
    EXPECTED = {
        # dash_damage re-pinned to the shipped tables (2023 320/310/444 ->
        # 152/131/210; real level-11 389/335/537, test_troop_mech_b).
        # Assassin's immunity re-pinned 100 -> 150: the shipped assassin.toml
        # publishes DashImmuneToDamageTime = 150 (troop-mech-c).
        "Assassin": (152, 3500, 6000, 800, 0, 150),
        "GoldenKnight": (131, 0, 0, 0, 2000, 100),
        "MegaKnight": (210, 3500, 5000, 900, 1000, 0),
    }

    def test_published_columns(self):
        for card, expected in self.EXPECTED.items():
            row = CARDS[card]
            self.assertEqual((row["dash_damage"], row["dash_min_range"],
                              row["dash_max_range"], row["dash_cooldown"],
                              row["dash_push_back"], row["dash_immune_to_damage_time"]),
                             expected, card)
        self.assertEqual(CARDS["MegaKnight"]["dash_constant_time"], 800)
        self.assertEqual(CARDS["MegaKnight"]["dash_radius"], 2200)
        self.assertEqual(CARDS["Assassin"]["jump_speed"], 500)
        self.assertEqual(CARDS["GoldenKnight"]["dash_landing_time"], 200)

    def test_the_dash_columns_reach_the_config(self):
        for card in self.EXPECTED:
            battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
            unit = spawned(battle, 0, card, 9000, 14000)
            battle.step()
            cfg = unit.target.config
            self.assertEqual(cfg.dash_cooldown, CARDS[card]["dash_cooldown"], card)
            self.assertEqual(cfg.dash_min_range, CARDS[card]["dash_min_range"], card)
            self.assertEqual(cfg.dash_max_range, CARDS[card]["dash_max_range"], card)
            self.assertEqual(unit.movement_config.dash_constant_time,
                             CARDS[card]["dash_constant_time"], card)


class AssassinDashTest(unittest.TestCase):
    """A 500-a-tick dash from the published 3500-6000 ring, one hit and 150 ms immunity."""

    def battle(self):
        battle = Battle(decks=(("Assassin",) * 8, ("Knight",) * 8))
        assassin = spawned(battle, 0, "Assassin", 9000, 14000)
        victim = spawned(battle, 1, "Knight", 9000, 19000, wait_ms=100000)
        return battle, assassin, victim

    def test_trigger_dash_speed_damage_and_immunity(self):
        battle, assassin, victim = self.battle()
        windup = None
        dash_start = None
        dash_end = None
        positions = {}
        drop = 0
        previous = victim.hp.hit_points
        immune_during = set()
        for tick in range(1, 80):
            battle.step()
            distance = ((assassin.entity.x - victim.entity.x) ** 2
                        + (assassin.entity.y - victim.entity.y) ** 2) ** 0.5
            if windup is None and assassin.target.dash_windup_ms > 0:
                windup = (tick, distance)
            if assassin.entity.state == S.DASHING:
                if dash_start is None:
                    dash_start = tick
                positions[tick] = (assassin.entity.x, assassin.entity.y)
                dash_end = tick
                # Re-pinned (engine-dash D1): the immunity is the damage side's
                # untouchable test (CharacterEntity.java:3228-3234), not the
                # UNTARGETABLE tag, which crforge's enterDash never raises.
                immune_during.add((untouchable(assassin.entity),
                                   bool(has_flag(assassin.entity, "UNTARGETABLE"))))
            if drop == 0:
                drop = previous - victim.hp.hit_points
                previous = victim.hp.hit_points
        self.assertIsNotNone(windup)
        # The wind-up starts inside the published 3500-6000 ring.
        self.assertGreaterEqual(windup[1], 3400)
        self.assertLessEqual(windup[1], 6500)
        self.assertIsNotNone(dash_start)
        self.assertGreaterEqual(dash_end - dash_start + 1, 4)
        self.assertEqual(immune_during, {(True, False)})
        # 500 a tick (two 250-unit substeps) until the reference comes into range.
        first = positions[dash_start]
        last = positions[dash_end]
        travelled = ((last[0] - first[0]) ** 2 + (last[1] - first[1]) ** 2) ** 0.5
        self.assertGreater(travelled, 1000)
        self.assertEqual(drop, scaled_dash(assassin, "Assassin"))
        self.assertGreater(drop, assassin.damage)
        self.assertFalse(has_flag(assassin.entity, "DASHING"))
        # The 150 ms immunity runs after the landing and then clears.
        for _ in range(5):
            battle.step()
        self.assertFalse(untouchable(assassin.entity))
        self.assertEqual(assassin.movement.dash_immune_ms, 0)

    def test_a_stun_cancels_a_dash_in_flight(self):
        battle, assassin, victim = self.battle()
        while assassin.entity.state != S.DASHING:
            battle.step()
        hit_points = victim.hp.hit_points
        assassin.stun_until_ms = battle.time_ms + 1000
        battle.step()
        self.assertNotEqual(assassin.entity.state, S.DASHING)
        self.assertFalse(has_flag(assassin.entity, "DASHING"))
        self.assertEqual(victim.hp.hit_points, hit_points)

    def test_a_dead_reference_does_not_cancel_a_dash_in_flight(self):
        # Re-pinned (engine-dash D3): crforge lets the dash run to its point and
        # land (RouteFollower.dashVisit, CharacterEntity.landDash); the port used
        # to cancel it. The single-target landing finds no reference and deals
        # nothing.
        battle, assassin, victim = self.battle()
        while assassin.entity.state != S.DASHING:
            battle.step()
        battle.on_death(victim)
        battle.step()
        self.assertEqual(assassin.entity.state, S.DASHING)
        for _ in range(20):
            if assassin.entity.state != S.DASHING:
                break
            battle.step()
        self.assertNotEqual(assassin.entity.state, S.DASHING)
        self.assertFalse(has_flag(assassin.entity, "DASHING"))


class MegaKnightDashTest(unittest.TestCase):
    """An 800 ms dash at 250 a tick, hurting and pushing everything in its 2200 ring."""

    def battle(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "MegaKnight", 9000, 13000)
        target = spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
        bystander = spawned(battle, 1, "Knight", 10800, 18000, wait_ms=100000)
        return battle, knight, target, bystander

    def test_constant_time_dash_hits_area_and_pushes(self):
        battle, knight, target, bystander = self.battle()
        start = {id(target): (target.entity.x, target.entity.y),
                 id(bystander): (bystander.entity.x, bystander.entity.y)}
        dashes = 0
        previous = [target.hp.hit_points, bystander.hp.hit_points]
        drops = [0, 0]
        for _ in range(80):
            battle.step()
            if knight.entity.state == S.DASHING:
                dashes += 1
            drops = [previous[0] - target.hp.hit_points,
                     previous[1] - bystander.hp.hit_points]
            if drops[0] > 5:
                break
            previous = [target.hp.hit_points, bystander.hp.hit_points]
        damage = scaled_dash(knight, "MegaKnight")
        self.assertEqual(drops, [damage, damage])
        # 800 ms at 50 ms a visit.
        self.assertGreaterEqual(dashes, 12)
        self.assertLessEqual(dashes, 18)
        self.assertEqual(CARDS["MegaKnight"]["dash_radius"], 2200)
        # Both victims are pushed away from the landing point by 1000.
        for unit in (target, bystander):
            moved = ((unit.entity.x - start[id(unit)][0]) ** 2
                     + (unit.entity.y - start[id(unit)][1]) ** 2) ** 0.5
            self.assertGreater(moved, 500)
        # The 800 ms dash ends with the 300 ms landing hold.
        self.assertGreaterEqual(knight.movement.block_countdown, 1)


class GoldenKnightDashTest(unittest.TestCase):
    """No published range: the dash starts at contact; its landing pushes nothing.

    Re-pinned 2026-12-01 (real-mech): the Golden Knight has no DashCooldown, so no
    dasher (crforge CharacterEntity.java:790-791) and its ordinary attack does not
    dash (real game); the dash is its Dashing Dash chain, started here as the
    ability starts it (movement.start_dashing_attack_chain).
    """

    def test_contact_dash_pays_its_damage_and_pushes(self):
        from crsim.movement import start_dashing_attack_chain
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "GoldenKnight", 9000, 16000)
        victim = spawned(battle, 1, "Knight", 9000, 17200, wait_ms=100000)
        start = (victim.entity.x, victim.entity.y)
        previous = victim.hp.hit_points
        drop = 0
        battle.step()
        self.assertTrue(start_dashing_attack_chain(knight))
        for _ in range(20):
            battle.step()
            drop = previous - victim.hp.hit_points
            previous = victim.hp.hit_points
            if drop > 5:
                break
        # A contact dash can start and land inside one 50 ms visit, so the state after
        # the step is already MOVING; the dash damage and the landing hold are the
        # observable proof that the dash ran.
        self.assertEqual(drop, scaled_dash(knight, "GoldenKnight"))
        self.assertGreater(drop, knight.damage)
        self.assertEqual(CARDS["GoldenKnight"]["dash_push_back"], 2000)
        # Re-pinned (engine-dash D4): a landing without a dash radius hits the
        # reference alone and pushes nothing (CharacterEntity.landDash
        # :3304-3368); the port used to push it the row's 2000.
        self.assertEqual((victim.entity.x, victim.entity.y), start)
        # The published 100 ms immunity and 200 ms landing hold both apply.
        self.assertEqual(CARDS["GoldenKnight"]["dash_immune_to_damage_time"], 100)
        self.assertEqual(CARDS["GoldenKnight"]["dash_landing_time"], 200)
        self.assertGreaterEqual(knight.movement.block_countdown, 1)


if __name__ == "__main__":
    unittest.main()
