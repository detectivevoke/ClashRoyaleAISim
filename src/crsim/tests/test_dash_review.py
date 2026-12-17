# Review findings on the charge/dash port (engine-dash), each pinned against crforge
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge):
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java
#   core/src/main/java/org/crforge/core/pathfinding/GridMovementQueries.java
#   core/src/main/java/org/crforge/core/pathfinding/move/RouteFollower.java
#   core/src/main/java/org/crforge/core/pathfinding/target/ReferenceSetter.java

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import CARDS
from crsim.targeting import reference_setter_set, TargetingOutcome


def spawned(battle, side, card, x, y, **kwargs):
    battle._spawn(side, card, x, y, deploy_ms=0, **kwargs)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def mega_knight_winding_up():
    battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
    knight = spawned(battle, 0, "MegaKnight", 9000, 13000)
    target = spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
    for _ in range(80):
        battle.step()
        if knight.target.dash_windup_ms > 0:
            break
    return battle, knight, target


class JumpHeightTest(unittest.TestCase):
    """D2: the targeting config carries the row's JumpHeight (CharacterEntity.java:2329)."""

    def test_the_targeting_config_carries_the_row_jump_height(self):
        battle, knight, _ = mega_knight_winding_up()
        self.assertEqual(knight.target.config.jump_height, CARDS["MegaKnight"]["jump_height"])

    def test_a_jumping_dasher_keeps_its_windup_when_its_reference_is_cleared(self):
        # ReferenceSetter.java:114-116: a row with a jump height keeps a running wind-up.
        battle, knight, _ = mega_knight_winding_up()
        windup = knight.target.dash_windup_ms
        self.assertGreater(windup, 0)
        reference_setter_set(knight.target, None, outcome=TargetingOutcome())
        self.assertEqual(knight.target.dash_windup_ms, windup)


class WindupHoldsTest(unittest.TestCase):
    """D9: a running wind-up zeroes the speed budget (SpeedBudget.java:66-73)."""

    def test_the_mega_knight_stands_through_its_windup(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        # Spawned 7500 short of the reference, it walks into the 3500-5000 ring.
        knight = spawned(battle, 0, "MegaKnight", 9000, 10500)
        spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
        walked = 0
        windup_ticks = 0
        for _ in range(120):
            before = (knight.entity.x, knight.entity.y)
            battle.step()
            if knight.entity.state == S.DASHING:
                break
            if knight.target.dash_windup_ms > 0:
                windup_ticks += 1
                walked += abs(knight.entity.x - before[0]) + abs(knight.entity.y - before[1])
        self.assertGreater(windup_ticks, 5)
        self.assertEqual(walked, 0)

    def test_the_queries_answer_the_targeting_state(self):
        battle, knight, _ = mega_knight_winding_up()
        queries = knight.movement_queries
        self.assertEqual(queries.dash_windup(), knight.target.dash_windup_ms)
        knight.target.resume_delay_ms = 150
        knight.target.special_load_pending = True
        self.assertEqual(queries.resume_delay_ms(), 150)
        self.assertEqual(queries.special_load_pending(), 1)
        knight.target.targeting_component_active = False
        self.assertEqual((queries.dash_windup(), queries.resume_delay_ms(),
                          queries.special_load_pending()), (0, 0, 0))


class NeighbourQueriesTest(unittest.TestCase):
    """D13: a neighbour's blend and special-load byte (GridMovementQueries.java:419-432)."""

    def test_a_neighbour_answers_its_own_blend_and_special_load(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        own = spawned(battle, 0, "Knight", 9000, 10000)
        other = spawned(battle, 0, "Knight", 9500, 10000)
        other.movement.avoidance_blend = -77
        other.target.special_load_pending = True
        queries = own.movement_queries
        self.assertEqual(queries.neighbour_avoidance_blend(other.entity), -77)
        self.assertEqual(queries.neighbour_special_load_pending(other.entity), 1)
        tower = [u for u in battle.units if u.kind == "princess"][0]
        self.assertEqual(queries.neighbour_avoidance_blend(tower.entity), 0)


class PhysicalInteractionTagTest(unittest.TestCase):
    """D10: DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS takes a body out of avoidance and
    the push pass (AvoidanceHandler.java:92,128; PushPass.java:98,130)."""

    @staticmethod
    def first_knight_after(neighbour, tagged):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        first = spawned(battle, 0, "Knight", 9000, 10000)
        if neighbour:
            other = spawned(battle, 0, "Knight", 9300, 10000)
            if tagged:
                bits = other.entity.flag_bits
                other.entity.flags |= bits.disable_physical_interactions_with_objects
        for _ in range(3):
            battle.step()
        return first.entity.x, first.entity.y

    def test_a_tagged_neighbour_neither_pushes_nor_is_avoided(self):
        alone = self.first_knight_after(False, False)
        self.assertNotEqual(self.first_knight_after(True, False), alone)
        self.assertEqual(self.first_knight_after(True, True), alone)


class SpawnPathfindRadiusTest(unittest.TestCase):
    """D12: the movement config carries SpawnPathfindSpeed (CharacterEntity.java:676), the
    reached radius of SPAWN_PATHFIND (Displacement.java:220-227)."""

    def test_the_miner_reaches_nodes_from_its_tunnel_speed_and_walks_650(self):
        battle = Battle(decks=(("Miner",) * 8, ("Knight",) * 8))
        battle._spawn(0, "Miner", 9000, 20000, deploy_ms=0)
        miner = [u for u in battle.units if u.card == "Miner"][0]
        battle.step()
        self.assertEqual(miner.movement_config.spawn_pathfind_speed, 650)
        for _ in range(4):
            battle.step()
        # On the straight leg up the lane: 650 a tick with the plain substep loop.
        steps = []
        for _ in range(4):
            before = miner.entity.y
            battle.step()
            steps.append(miner.entity.y - before)
        self.assertEqual(steps, [650] * 4)


class ChargeStrikeDropTest(unittest.TestCase):
    """D8: dropping a completed charge's strike byte without a reference is the full
    resetCharge (ChargeBookkeeping.resetCharge): the CHARGING tag goes with it."""

    def test_the_charging_tag_is_dropped_with_the_strike(self):
        from crsim.entity import has_flag
        from crsim.movement import set_flag_now
        from crsim.targeting import TargetingVisit
        battle = Battle(decks=(("Prince",) * 8, ("Knight",) * 8))
        prince = spawned(battle, 0, "Prince", 9000, 10000)
        battle.step()
        prince.movement.charge_progress = 10000
        prince.target.charge_strike = True
        set_flag_now(prince.entity, "CHARGING", True)
        prince.target.reference = None
        chain = prince.selection
        chain.begin_tick()
        TargetingVisit.targeting_visit(prince.target, prince.entity, prince.movement,
                                       chain, chain.outcome)
        self.assertFalse(prince.target.charge_strike)
        self.assertEqual(prince.movement.charge_progress, 0)
        self.assertFalse(has_flag(prince.entity, "CHARGING"))


class DashResetTest(unittest.TestCase):
    """D7: a dash_count row's dash end empties the hit list and gives up the reference
    (CharacterEntity.dashReset, :4352-4362, run by the setter's DashExit.end)."""

    def test_the_golden_knight_landing_resets_its_chain(self):
        # Re-pinned 2026-12-01 (real-mech): the ordinary attack no longer dashes
        # (no DashCooldown, no dasher); the dash is started as the Dashing Dash
        # ability starts it, and the chain's last landing (no next target) runs
        # DashExit.end.
        from crsim.movement import start_dashing_attack_chain
        battle = Battle(decks=(("GoldenKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "GoldenKnight", 9000, 16000)
        spawned(battle, 1, "Knight", 9000, 17200, wait_ms=100000)
        battle.step()
        self.assertTrue(start_dashing_attack_chain(knight))
        knight.target.hit_target_ids.append(424242)
        knight.target.dash_chain_count = 3
        landed = False
        for _ in range(10):
            hit_points = [u.hp.hit_points for u in battle.units if u.card == "Knight"]
            battle.step()
            if [u.hp.hit_points for u in battle.units if u.card == "Knight"] != hit_points:
                landed = True
                break
        self.assertTrue(landed)
        self.assertEqual(knight.target.hit_target_ids, [])
        self.assertEqual(knight.target.dash_chain_count, 0)
        self.assertIsNone(knight.target.reference)


class DashRangeGatesTest(unittest.TestCase):
    """D6: inDashRange answers no under a pulling buff and at a speed below 1
    (CharacterEntity.java:555-572)."""

    def assassin_in_range(self):
        battle = Battle(decks=(("Assassin",) * 8, ("Tornado",) * 8))
        assassin = spawned(battle, 0, "Assassin", 9000, 14000)
        victim = spawned(battle, 1, "Knight", 9000, 19000, wait_ms=100000)
        battle.step()
        assassin.target.dash_windup_ms = 0
        from crsim.movement import RowDasher
        dasher = RowDasher(assassin)
        self.assertTrue(dasher.in_dash_range(victim.view))
        return battle, assassin, victim, dasher

    def test_a_tornado_pull_holds_the_dash_back(self):
        battle, assassin, victim, dasher = self.assassin_in_range()
        battle.sides[1].elixir = 100000
        battle.sides[1].hand.slots[0] = battle._deck_index(1, "Tornado")
        self.assertTrue(battle.play_card(1, "Tornado", 9000, 14000))
        battle.step()
        assassin.target.dash_windup_ms = 300
        self.assertFalse(dasher.in_dash_range(victim.view))

    def test_a_freeze_holds_the_dash_back_but_not_a_running_windup(self):
        battle, assassin, victim, dasher = self.assassin_in_range()
        assassin.status_buffs["Freeze"] = (battle.time_ms + 5000, 0.0, 0.0)
        self.assertFalse(dasher.in_dash_range(victim.view))
        assassin.target.dash_windup_ms = 300
        self.assertTrue(dasher.in_dash_range(victim.view))


class DashImmunityIsDamageSideTest(unittest.TestCase):
    """D1: enterDash makes the dasher untouchable for damage only
    (CharacterEntity.untouchable :3228; BattleValidatorQueries.attackSequenceRejects
    :92-103). An ordinary attacker keeps its reference; damage is refused; an
    attack-sequence attacker lets go."""

    def dashing_assassin(self):
        battle = Battle(decks=(("Assassin",) * 8, ("Knight",) * 8))
        assassin = spawned(battle, 0, "Assassin", 9000, 14000)
        victim = spawned(battle, 1, "Knight", 9000, 19000, wait_ms=100000)
        while assassin.entity.state != S.DASHING:
            battle.step()
        return battle, assassin, victim

    def test_an_ordinary_attacker_may_keep_a_dashing_target(self):
        from crsim.targeting import MODE_TAKE, reference_validator_validate
        battle, assassin, victim = self.dashing_assassin()
        self.assertTrue(reference_validator_validate(
            victim.target, assassin.view, MODE_TAKE, victim.selection.validator_queries))

    def test_an_attack_sequence_attacker_lets_a_dashing_target_go(self):
        from crsim.targeting import MODE_TAKE, reference_validator_validate
        battle, assassin, victim = self.dashing_assassin()
        victim.target.config = victim.target.config.copy(attack_sequence_mode=1)
        self.assertFalse(reference_validator_validate(
            victim.target, assassin.view, MODE_TAKE, victim.selection.validator_queries))

    def test_damage_is_refused_while_dashing(self):
        battle, assassin, victim = self.dashing_assassin()
        hit_points = assassin.hp.hit_points
        battle.deal_area_damage(victim, assassin.entity.x, assassin.entity.y,
                                500, 100, 100, battle._new_id())
        self.assertEqual(assassin.hp.hit_points, hit_points)


class AreaLandingVictimsTest(unittest.TestCase):
    """D5: an area landing pushes the victims its AreaDamage reached
    (EntityDeaths.pushingArea :614-672), not every enemy mover by centre."""

    def test_a_flyer_the_mega_knight_cannot_hit_is_not_pushed(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "MegaKnight", 9000, 13000)
        target = spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
        minion = spawned(battle, 1, "Minion", 9600, 17600, wait_ms=100000)
        start = (minion.entity.x, minion.entity.y)
        hit_points = minion.hp.hit_points
        before = target.hp.hit_points
        for _ in range(80):
            battle.step()
            if target.hp.hit_points != before:
                break
        self.assertLess(target.hp.hit_points, before)
        self.assertEqual((minion.entity.x, minion.entity.y), start)
        self.assertEqual(minion.hp.hit_points, hit_points)


class DeadReferenceLandsTest(unittest.TestCase):
    """D3: a dash whose reference dies runs on and lands (dashVisit/landDash); a
    MegaKnight's area landing still hits what stands around the stop."""

    def test_the_mega_knight_lands_its_area_after_its_reference_dies(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "MegaKnight", 9000, 13000)
        target = spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
        bystander = spawned(battle, 1, "Knight", 10200, 18000, wait_ms=100000)
        while knight.entity.state != S.DASHING:
            battle.step()
        battle.on_death(target)
        hit_points = bystander.hp.hit_points
        battle.step()
        self.assertEqual(knight.entity.state, S.DASHING)
        for _ in range(30):
            if knight.entity.state != S.DASHING:
                break
            battle.step()
        self.assertNotEqual(knight.entity.state, S.DASHING)
        self.assertLess(bystander.hp.hit_points, hit_points)


class DashArcTest(unittest.TestCase):
    """D11: a constant-time dash writes its arc into z (RouteFollower.dashVisit
    :412-440): two thirds of JumpHeight by a quarter, the peak at half, 0 on landing."""

    def test_the_mega_knight_dash_arc(self):
        battle = Battle(decks=(("MegaKnight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "MegaKnight", 9000, 13000)
        spawned(battle, 1, "Knight", 9000, 18000, wait_ms=100000)
        heights = []
        for _ in range(60):
            battle.step()
            if knight.entity.state == S.DASHING:
                heights.append(knight.entity.z)
            elif heights:
                break
        self.assertEqual(heights, [0, 500, 1000, 1500, 2000, 2250, 2500, 2750, 3000,
                                   2750, 2500, 2250, 2000, 1500, 1000, 500])
        self.assertEqual(knight.entity.z, 0)


class RelocateAndPushbackVisitTest(unittest.TestCase):
    """D15: UnitMovementQueries.relocate hands relocation the grid's water callable
    (GridMovementQueries.java:250-254), and the in-flight pushback visit is
    pushbackVisit (MovementVisit.java:212-268): a ground body on water is moved off
    it before the flight's step."""

    def test_relocate_answers_a_packed_point_off_the_water(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "Knight", 9000, 12000)
        packed = knight.movement_queries.relocate(9250, 15750)
        x, y = packed & 0xFFFF, packed >> 16
        self.assertEqual(battle.grid.water(9250 // 500, 15750 // 500) & 1, 1)
        self.assertEqual(battle.grid.water(x // 500, y // 500) & 1, 0)

    def test_a_pushed_body_on_the_water_is_moved_off_it(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        knight = spawned(battle, 0, "Knight", 9000, 12000)
        battle.step()
        knight.entity.x, knight.entity.y = 9250, 15750
        knight.movement.pushback_in_flight = 1
        knight.movement.pushback_budget = 100
        knight.movement.target_x, knight.movement.target_y = 9250, 15750
        battle.step()
        cell = battle.grid.water(knight.entity.x // 500, knight.entity.y // 500)
        self.assertEqual(cell & 1, 0)


if __name__ == "__main__":
    unittest.main()
