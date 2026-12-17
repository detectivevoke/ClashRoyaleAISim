"""Evo Skeleton Barrel against the 16.635.8 rows, level 11.

The battle is the real Battle: spawning ``SkeletonBalloon_EV1`` makes the evolved body through
the evolution runtime (``on_deploy``); ``on_tick`` runs at the start of each step and ``on_death``
in ``Battle.on_death`` (its True return replaces the base death columns;
the development notes).

Expected numbers (Common curve, level 11 = x2.56, truncated):
  evolved HP 260 -> 665 (base barrel 208 -> 532); 75% trigger at 665 -> 498 (75*665 >= 498*100);
  container damage 64 -> 163, radius 2000, push 1000, crown towers take the same 163;
  7 Skeletons (81 HP) per container; hit and spawn 13 ticks after the drop (LifeDuration 600 / 50 + 1).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle  # noqa: E402
from crsim.evolutions import skeleton_barrel as sb  # noqa: E402
from crsim.state import MOVING  # noqa: E402


def _battle():
    battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(11, 11))
    for unit in battle.units:  # silence every tower
        unit.target.targeting_component_active = False
        unit.hold_fire = False
    return battle


def _place(battle, card, x, y, side=0):
    battle._spawn(side, card, x, y)
    unit = [u for u in battle.units if card in (u.card, u.row)][-1]
    unit.deploy_countdown = 0
    unit.wait_countdown = 0
    unit.entity.state = MOVING
    unit.spawn_count = 0  # switch the live spawner off
    unit.target.targeting_component_active = False
    unit.speed_config.speed = 0
    return unit


def _evo_barrel(battle, x=9000, y=16000, side=0):
    barrel = _place(battle, sb.EVOLVED_ROW, x, y, side)  # on_deploy: two balloons
    return barrel


def _count(battle, card):
    return sum(1 for u in battle.units if u.card == card and not u.dead)


def _fired(battle):
    return getattr(battle, "evo_skeleton_barrel_fired", [])


class EvoSkeletonBarrelRows(unittest.TestCase):
    def test_cycles_and_hitpoints(self):
        self.assertEqual(sb.CYCLES, 2)
        self.assertEqual(sb.MANA_COST, 3)
        self.assertEqual(sb.evolved_hitpoints(11), 665)
        self.assertEqual(sb.container_damage(11), 163)
        battle = _battle()
        base = _place(battle, "SkeletonBalloon", 9000, 16000)
        self.assertEqual(base.hp.maximum, 532)
        evo = _evo_barrel(battle, 9000, 17000)
        self.assertEqual((evo.hp.maximum, evo.hp.hit_points), (665, 665))
        self.assertEqual(evo.card, "SkeletonBalloon")

    def test_container_points_turn_for_the_top_side(self):
        self.assertEqual(sb.container_point(0, 9000, 16000, 0), (8650, 16450))
        self.assertEqual(sb.container_point(0, 9000, 16000, 1), (9350, 16000))
        self.assertEqual(sb.container_point(1, 9000, 18000, 0), (8650, 17550))
        self.assertEqual(sb.container_point(1, 9000, 18000, 1), (9350, 18000))


class EvoSkeletonBarrelBattle(unittest.TestCase):
    def test_sb1_first_container_at_75_percent(self):
        battle = _battle()
        barrel = _evo_barrel(battle)
        knight = _place(battle, "Knight", 8650, 16950, side=1)  # 500 above container 0
        self.assertEqual(knight.hp.hit_points, 1766)
        barrel.hp.hit_points = 499  # above the threshold: nothing
        battle.step()
        self.assertEqual(sb._pending(battle), [])
        barrel.hp.hit_points = 498
        battle.step()
        drop_tick = battle.tick - 1
        pending = sb._pending(battle)
        self.assertEqual([(c["row"], c["x"], c["y"]) for c in pending],
                         [("SkeletonBalloonEvoDummyAeO_EXTRA", 8650, 16450)])
        self.assertEqual(pending[0]["fire_tick"], drop_tick + 13)
        # Nothing lands for 12 ticks.
        for _ in range(12):
            battle.step()
        self.assertEqual(knight.hp.hit_points, 1766)
        self.assertEqual(_fired(battle), [])
        battle.step()  # the 13th tick after the drop
        self.assertEqual(len(_fired(battle)), 1)
        self.assertEqual(knight.hp.hit_points, 1766 - 163)
        self.assertEqual((knight.entity.x, knight.entity.y), (8650, 16950 + 1000))
        battle.step()
        self.assertEqual(_count(battle, "Skeleton"), 7)
        self.assertEqual(sorted({u.hp.maximum for u in battle.units if u.card == "Skeleton"}), [81])
        self.assertFalse(barrel.dead)
        # The trigger never fires twice, healing or not.
        barrel.hp.hit_points = 100
        for _ in range(20):
            battle.step()
        self.assertEqual(len(_fired(battle)), 1)

    def test_sb2_second_container_on_death(self):
        battle = _battle()
        barrel = _evo_barrel(battle)
        barrel.hp.hit_points = 400
        battle.step()
        for _ in range(14):
            battle.step()
        self.assertEqual(len(_fired(battle)), 1)
        barrel.hp.hit_points = 0
        battle.step()  # dies in the cleanup, drops the last container
        self.assertTrue(barrel.dead)
        self.assertEqual([(c["row"], c["x"], c["y"]) for c in sb._pending(battle)],
                         [("SkeletonBalloonEvoDummyAeO_DEATH", 9350, 16000)])
        for _ in range(15):
            battle.step()
        self.assertEqual(len(_fired(battle)), 2)
        self.assertEqual(_count(battle, "Skeleton"), 14)
        # The base death spawn is replaced: no SkeletonContainerNew.
        self.assertEqual(_count(battle, "SkeletonContainerNew"), 0)
        self.assertEqual(_count(battle, "SkeletonContainer"), 0)

    def test_sb3_killed_at_full_hp_drops_both_in_the_death_tick(self):
        # crforge PopBalloons: with the owner dead every balloon left drops in turn
        # (BattleSkeletonBalloonEvoTest.aDeathWithBothBalloonsDropsBoth, tv_replay_008).
        battle = _battle()
        barrel = _evo_barrel(battle)
        knight = _place(battle, "Knight", 9000, 16200, side=1)  # inside both circles
        barrel.hp.hit_points = 0
        battle.step()
        pending = sb._pending(battle)
        self.assertEqual([(c["row"], c["x"], c["y"]) for c in pending],
                         [("SkeletonBalloonEvoDummyAeO_EXTRA", 8650, 16450),
                          ("SkeletonBalloonEvoDummyAeO_DEATH", 9350, 16000)])
        self.assertEqual(pending[0]["fire_tick"], pending[1]["fire_tick"])
        for _ in range(15):
            battle.step()
        self.assertEqual(knight.hp.hit_points, 1766 - 2 * 163)
        self.assertEqual(_count(battle, "Skeleton"), 14)

    def test_kamikaze_stops_the_health_trigger(self):
        battle = _battle()
        barrel = _evo_barrel(battle)
        barrel.target.hit_started = True  # the kamikaze hit has started
        barrel.hp.hit_points = 300
        battle.step()
        self.assertEqual(sb._pending(battle), [])
        barrel.hp.hit_points = 0
        battle.step()
        self.assertEqual(len(sb._pending(battle)), 2)  # both drop on the kamikaze death

    def test_container_hits_a_crown_tower_for_163(self):
        battle = _battle()
        tower = [u for u in battle.units if u.side == 1 and u.slot == "left"][0]
        before = tower.hp.hit_points
        barrel = _evo_barrel(battle, 3500 + 350, 25500 - 1200)  # DEATH container 1200 below it
        barrel.hp.hit_points = 0
        for _ in range(16):
            battle.step()
        self.assertEqual(len(_fired(battle)), 2)
        self.assertEqual(before - tower.hp.hit_points, 2 * 163)

    def test_container_hits_air_too(self):
        # CommonAreaDamageFilter: enemies, air and ground, though the barrel attacks ground only.
        battle = _battle()
        barrel = _evo_barrel(battle)
        minion = _place(battle, "Minion", 11500, 15500, side=1)  # DEATH circle only
        hp = minion.hp.hit_points
        barrel.hp.hit_points = 0
        for _ in range(15):
            battle.step()
        self.assertEqual(hp - minion.hp.hit_points, 163)

    def test_base_barrel_is_unchanged(self):
        battle = _battle()
        barrel = _place(battle, "SkeletonBalloon", 9000, 16000)
        barrel.hp.hit_points = 300
        battle.step()
        self.assertEqual(sb._pending(battle), [])
        barrel.hp.hit_points = 0
        battle.step()
        self.assertEqual([p[2] for p in battle.pending_spawns], ["SkeletonContainerNew"])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
