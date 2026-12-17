"""Breadth audit of the Miner's and Goblin Drill's spawn-pathfind tunnel.

Method: the tunnel is started with ``Battle._spawn`` (which bypasses the
play-time deploy-area gate) at a point on the enemy side, then stepped at 50 ms.
The play-time gate is measured separately with ``can_place_troop``/``play_card``.
Every number below is measured from this tree at the tick shown, not derived
from the rows.

Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6
  * ``CardPlacement.java:176-222`` - a card whose first row has a non-zero
    SpawnPathfindSpeed gets ``start == null`` (``Unit.tunnels()``, :68-71), and
    its units are created with the placed point as their goal.
  * ``Standard1v1Battle.java:2017-2045`` - ``tunnel(...)`` makes and levels the
    body, finds its side's king and calls ``tunnelFrom``; it is added with
    ``addRegistered``, whose registration visit takes the first step.
  * ``CharacterEntity.java:982-1002`` - ``tunnelFrom`` sets MOVING, deploy
    countdown 0, x/y to the king, z to FlyingHeight, explicit x/y to the placed
    point, then SPAWN_PATHFIND.
  * ``CharacterEntity.java:3208-3234`` - ``tunnelling()`` is the
    SPAWN_PATHFIND state; ``hidden()`` and ``untouchable()`` both include it, and
    an area effect that reaches hidden units is refused (BattleTunnelTest).
  * ``EntityStateVisit.java:366-405`` - on arrival (empty route) the body is set
    to the explicit placed point, the explicit goal is cleared, and the state
    enters DEPLOYING (MOVING when the row's deploy time is 0) facing down/up for
    side 0/1; ``spawn_pathfind_morph`` then morphs the Goblin Drill's dig.
  * ``SpeedBudget.java:24-25,85-87`` - SPAWN_PATHFIND walks at
    SpawnPathfindSpeed, which is also its reached radius, and the follower
    divides the budget by 250 into substeps, so the Miner moves 650 a visit.

There is no ``handToTunnel`` method at this commit. The hand-over is the trio
``CardPlacement.Unit.tunnels()`` + ``Standard1v1Battle.tunnel`` +
``CharacterEntity.tunnelFrom``; the port's ``Unit.__init__`` (battle.py:418)
plays the same part.

Measured, Miner spawned at (9000, 20000), own king (9000, 3000):
  at _spawn  (9144, 3630) state 6, underground, UNTARGETABLE, budget 650
             (the registration visit's one-budget first step off the king)
  ticks 1-30 the underground path pinned below
  tick 31    (9000, 20000) state 4, deploy 1000, budget 0, not untargetable
  tick 51    (9000, 20000) state 1, deploy 0

Re-pinned 2026-12-01 (D12, engine-dash 9793ab8): the movement config now
carries the row's SpawnPathfindSpeed 650 as crforge's SPAWN_PATHFIND reached
radius (Displacement.java:220-227; CharacterEntity.java:676-677), so a node is
consumed from 650 out and the plain substep loop walks 650 a tick. The old pins
(first step (9206, 3618), 32 underground ticks, surfacing at tick 33, facing
(-182, 182), the right-princess scene surfacing at tick 37) came from a reached
radius of 0 plus a port-only distance compensation. Tick 1 (9197, 4276) is the
crforge-recorded first tunnel position (test_movement_specials.TunnelTest).
The arrival snap now matches crforge: the route ends on a cell centre but the
body is placed on the explicit point before DEPLOYING, and the countdown is the
row's deploy time rather than a hard-coded 1000.

Differences from crforge, all pinned below:
  1. (Fixed 2026-12-01) Arrival now clears the explicit goal and faces
     (0, 256) for side 0, as crforge does.
  2. The bare deploy gate refuses the enemy half for every card: measured
     through can_place_troop(side, x, y), which has no card-aware tunnel
     exception. crforge's DeployMask skips an enemy tower's no-deploy box when
     the card sets CanDeployOnEnemySide (DeployMask.java:134-137;
     BattleRecordsTest pins the Miner's true). The card-aware play path is
     tracked separately by test_miner_deploy.py.
  3. The Goblin Drill never tunnels here. The card row is the building (speed 0),
     where crforge reads the card's first character row; the played body is a
     building, so it never enters SPAWN_PATHFIND, and spawn_pathfind_morph is not
     read at all. A played drill appears as a DEPLOYING GoblinDrillDig building
     on the placed point instead of surfacing from the king and morphing into
     GoblinDrill.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import CARDS, resolve
from crsim.entity import has_flag

TICK_MS = 50
OWN_KING = (9000, 3000)
# A tile centre: play_card places through deploy_mask, which snaps a play to
# its tile centre (was (9000, 12000), which it moved to (9500, 12500)).
OWN_POINT = (9500, 12500)
ENEMY_POINT = (9000, 20000)
# The registration visit's first step, one 650 budget from the king.
# Was (9206, 3618) before D12 (9793ab8), see the module docstring.
FIRST_STEP = (9144, 3630)

# The measured underground path: one (x, y) after each of ticks 1..30
# (re-measured after D12, 9793ab8; was 32 ticks).
PATH = [
    (9197, 4276),
    (9226, 4924),
    (9237, 5574),
    (9242, 6224),
    (9243, 6874),
    (9244, 7524),
    (9245, 8174),
    (9245, 8824),
    (9245, 9474),
    (9245, 10124),
    (9508, 10714),
    (9885, 11241),
    (10306, 11732),
    (10740, 12210),
    (11188, 12676),
    (11642, 13135),
    (12097, 13594),
    (12552, 14052),
    (13010, 14510),
    (13421, 14999),
    (13606, 15615),
    (13617, 16249),
    (13329, 16807),
    (12752, 17082),
    (12212, 17441),
    (11716, 17857),
    (11242, 18294),
    (10775, 18740),
    (10314, 19193),
    (9855, 19648),
]
# The tick the route empties and the Miner surfaces on the played point.
SURFACE_TICK = len(PATH) + 1  # 31


def _deck(card):
    return (card,) * 8


def _battle(card="Miner"):
    return Battle(decks=(_deck(card), _deck("Knight")))


def _spawn_miner(battle, point=ENEMY_POINT):
    """Starts the tunnel directly, past the play-time deploy-area gate."""
    battle._spawn(0, "Miner", point[0], point[1], deploy_ms=0)
    return [u for u in battle.units if u.card == "Miner"][0]


class PlacementRuleTest(unittest.TestCase):
    """The play-time gate, and the drill's own row, before any tunnel runs."""

    def test_a_normal_troop_on_the_enemy_side_is_moved_to_its_own_half(self):
        # Re-pinned 2026-12-01 (deploy mask), was "is refused": play_card now
        # places through deploy_mask (crforge CardPlacement.place), which
        # accepts an enemy-half drop and moves it to the nearest legal own
        # tile, as the real client does (docs/DEPLOY_MASK.md).  The card-blind
        # can_place_troop still answers the raw half rule.
        battle = _battle("Knight")
        self.assertFalse(battle.can_place_troop(0, *ENEMY_POINT))
        self.assertTrue(battle.can_place_troop(0, *OWN_POINT))
        self.assertTrue(battle.play_card(0, "Knight", *ENEMY_POINT))
        # (9000, 20000) -> the own half's last row, 14500.
        self.assertEqual(battle.plays, [(0, 0, "Knight", 8500, 14500)])

    def test_the_miner_gate_uses_the_same_half_rule(self):
        # Called without a card, the gate has no tunnel exception: unlike
        # crforge's CanDeployOnEnemySide the Miner is refused. The tunnel
        # mechanism itself still accepts the point when _spawn is used, below;
        # the card-aware play path is covered by test_miner_deploy.py.
        battle = _battle("Miner")
        self.assertFalse(battle.can_place_troop(0, *ENEMY_POINT))
        self.assertTrue(battle.can_place_troop(0, *OWN_POINT))

    def test_the_drill_card_makes_the_tunnelling_dig(self):
        # The card row is the stationary building; the dig with the 300 speed
        # and the morph lives on another row, which the card makes
        # (CardPlacement.java:180 reads it as the card's first character).
        # It used to be made a building in place on the card row's flag; it
        # now tunnels from its King like the Miner and morphs on arrival.
        self.assertEqual(resolve("GoblinDrill"), "GoblinDrillDig")
        self.assertTrue(CARDS["GoblinDrill"]["is_building"])
        self.assertEqual(CARDS["GoblinDrill"]["spawn_pathfind_speed"], 0)
        self.assertEqual(CARDS["GoblinDrillDig"]["spawn_pathfind_speed"], 300)
        self.assertEqual(CARDS["GoblinDrillDig"]["spawn_pathfind_morph"], "GoblinDrill")

        battle = _battle("GoblinDrill")
        self.assertTrue(battle.play_card(0, "GoblinDrill", *OWN_POINT))
        battle.step()  # the body is created on the play tick's closed cleanup
        drill = [u for u in battle.units if u.card == "GoblinDrill"][0]
        self.assertEqual(drill.row, "GoblinDrillDig")
        self.assertEqual(drill.kind, "troop")
        self.assertTrue(drill.underground)
        self.assertTrue(has_flag(drill.entity, "UNTARGETABLE"))
        self.assertEqual(drill.entity.state, S.SPAWN_PATHFIND)
        for _ in range(200):
            battle.step()
            built = [u for u in battle.units if u.row == "GoblinDrill"]
            if built:
                break
        self.assertTrue(built)
        self.assertEqual(built[0].kind, "building")
        self.assertEqual(built[0].entity.state, S.DEPLOYING)


class MinerTunnelTest(unittest.TestCase):
    """The Miner's underground leg, tick by tick, and its surfacing."""

    def test_it_starts_one_budget_off_its_own_king_underground_and_untargetable(self):
        battle = _battle()
        miner = _spawn_miner(battle)
        # The registration visit already walked one 650 budget off the king.
        self.assertEqual((miner.entity.x, miner.entity.y), FIRST_STEP)
        dx = miner.entity.x - OWN_KING[0]
        dy = miner.entity.y - OWN_KING[1]
        self.assertGreaterEqual(dx * dx + dy * dy, 600 * 600)
        self.assertLessEqual(dx * dx + dy * dy, 660 * 660)
        self.assertEqual(miner.entity.state, S.SPAWN_PATHFIND)
        self.assertTrue(miner.underground)
        self.assertTrue(has_flag(miner.entity, "UNTARGETABLE"))
        self.assertEqual(miner.deploy_countdown, 0)
        self.assertEqual(miner.movement_queries.speed_budget(), 650)
        self.assertEqual((miner.movement.explicit_x, miner.movement.explicit_y),
                         ENEMY_POINT)
        self.assertEqual(miner.kind, "troop")
        self.assertEqual(miner.row, "Miner")
        self.assertEqual(miner.entity.z, 0)

    def test_tick_by_tick_path_to_the_played_point(self):
        battle = _battle()
        miner = _spawn_miner(battle)
        self.assertEqual((miner.entity.x, miner.entity.y), FIRST_STEP)
        for tick, expected in enumerate(PATH, start=1):
            battle.step()
            self.assertEqual((miner.entity.x, miner.entity.y), expected,
                             "tick %d" % tick)
            self.assertEqual(miner.entity.state, S.SPAWN_PATHFIND,
                             "tick %d" % tick)
            self.assertTrue(miner.underground, "tick %d" % tick)
            self.assertTrue(has_flag(miner.entity, "UNTARGETABLE"),
                            "tick %d" % tick)

        battle.step()  # SURFACE_TICK: the route empties and it surfaces on the point
        self.assertEqual((miner.entity.x, miner.entity.y), ENEMY_POINT)
        self.assertEqual(miner.entity.state, S.DEPLOYING)
        self.assertFalse(miner.underground)
        self.assertFalse(has_flag(miner.entity, "UNTARGETABLE"))
        self.assertEqual(miner.movement.route.size(), 0)
        self.assertEqual(miner.movement_queries.speed_budget(), 0)
        self.assertEqual(miner.deploy_countdown, 1000)

    def test_surfacing_snaps_to_the_played_point_clears_it_and_faces_forward(self):
        battle = _battle()
        miner = _spawn_miner(battle)
        for _ in range(SURFACE_TICK):
            battle.step()
        self.assertEqual(miner.entity.state, S.DEPLOYING)
        # Re-pinned 2026-12-01: the arrival now clears explicit_x/y and faces
        # (0, 256) for side 0, as crforge's EntityStateVisit.arrival does. The
        # port used to keep both (explicit ENEMY_POINT, facing (-181, 180)), so a
        # Miner surfaced on its own half kept routing back to the played point
        # and never reached its target.
        self.assertEqual((miner.entity.x, miner.entity.y), ENEMY_POINT)
        self.assertEqual((miner.movement.explicit_x, miner.movement.explicit_y), (-1, -1))
        self.assertEqual((miner.entity.dir_x, miner.entity.dir_y), (0, 256))

    def test_the_deploy_countdown_is_twenty_ticks_then_moving(self):
        battle = _battle()
        miner = _spawn_miner(battle)
        for _ in range(SURFACE_TICK):
            battle.step()
        self.assertEqual(miner.deploy_countdown, 1000)
        expected = 950
        for tick in range(SURFACE_TICK + 1, SURFACE_TICK + 20):
            battle.step()
            self.assertEqual(miner.deploy_countdown, expected, "tick %d" % tick)
            self.assertEqual(miner.entity.state, S.DEPLOYING, "tick %d" % tick)
            expected -= TICK_MS
        battle.step()  # SURFACE_TICK + 20 (51)
        self.assertEqual(miner.deploy_countdown, 0)
        self.assertEqual(miner.entity.state, S.MOVING)
        before = (miner.entity.x, miner.entity.y)
        battle.step()  # SURFACE_TICK + 21
        self.assertNotEqual((miner.entity.x, miner.entity.y), before)

    def test_towers_cannot_see_or_hit_it_underground(self):
        # (10500, 24000) surfaces inside the enemy right princess's range.
        # Re-measured after D12 (9793ab8): underground through tick 35,
        # surfaces at tick 36, first princess hit at tick 58 (was 36/37/59).
        battle = _battle()
        miner = _spawn_miner(battle, (10500, 24000))
        princess = [u for u in battle.units
                    if u.side == 1 and u.kind == "princess"][1]
        hp = miner.hp.hit_points
        for tick in range(1, 36):  # ticks 1..35
            battle.step()
            self.assertTrue(miner.underground, "tick %d" % tick)
            self.assertIsNot(princess.target.reference, miner.view,
                             "tick %d" % tick)
            self.assertEqual(battle.projectiles, [], "tick %d" % tick)
            self.assertEqual(miner.hp.hit_points, hp, "tick %d" % tick)

        battle.step()  # tick 36: surfaces, DEPLOYING
        self.assertFalse(miner.underground)
        self.assertEqual(miner.entity.state, S.DEPLOYING)
        battle.step()  # tick 37: now targetable, the princess acquires it
        self.assertIs(princess.target.reference, miner.view)

        # The deploy countdown is not protection: the princess may fire while
        # the body deploys, but the hit lands only after it starts moving.
        for tick in range(38, 58):
            battle.step()
            self.assertEqual(miner.hp.hit_points, hp, "tick %d" % tick)
        self.assertEqual(miner.entity.state, S.MOVING)
        battle.step()  # tick 58: the first projectile lands
        self.assertLess(miner.hp.hit_points, hp)


if __name__ == "__main__":
    unittest.main()
