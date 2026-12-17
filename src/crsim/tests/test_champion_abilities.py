# The eight champion abilities (src/crsim/champion_abilities.py), the development notes
# item 8, section 2.3. Numbers are the shipped 16.635.8 rows at level 11 (Common
# curve: base x 2.56, truncated). Run through tests/ability_harness.AbilityBattle,
# the hooks the development notes adds to Battle.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ability_harness import (AbilityBattle, install_damage_hook,  # noqa: E402
                             remove_damage_hook, run, set_elixir, spawned)

from crsim import abilities  # noqa: E402
from crsim import champion_abilities as C  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.entity import has_flag  # noqa: E402

E = abilities.SCALE


def setUpModule():
    install_damage_hook()


def tearDownModule():
    remove_damage_hook()


def battle_with(card, x, y, foe=("Knight",) * 8, settle=1):
    battle = AbilityBattle(decks=((card,) * 8, foe))
    unit = spawned(battle, 0, card, x, y)
    run(battle, settle)
    set_elixir(battle, 0, 10)
    return battle, unit


class LevelElevenNumbersTest(unittest.TestCase):
    def test_row_values_at_level_eleven(self):
        self.assertEqual(C._stat(C.MM_DAMAGE, 11), 332)        # MightyMinerExplosion 130
        self.assertEqual(C._stat(C.GS_DAMAGE, 11), 94)         # TetherDamage 37
        self.assertEqual(C._stat(C.GS_CROWN_DAMAGE, 11), 23)   # TetherCrownTowerDamage 9
        self.assertEqual(C._stat(C.LP_CLEAVE_DAMAGE, 11), 320)  # PushBackDamage 125


class GoldenKnightTest(unittest.TestCase):
    """Dashing Dash: pending at +SpeedMultiplier 200 until a ground target is within 5000."""

    def test_a_ten_dash_chain_leaves_two_of_twelve_skeletons(self):
        battle, knight = battle_with("GoldenKnight", 9000, 10000)
        skeletons = [spawned(battle, 1, "Skeleton", 9000 + dx, 12000 + dy, wait_ms=10 ** 6)
                     for dy in (0, 1200, 2400, 3600) for dx in (-1200, 0, 1200)]
        self.assertTrue(battle.activate_ability(knight.id))
        most = 0
        for _ in range(60):
            battle.step()
            count = knight.target.dash_chain_count
            most = max(most, count)
            if most and count == 0 and not has_flag(knight.entity, "DASHING"):
                break
        self.assertEqual(most, 10)  # DashCount 10
        self.assertEqual(sum(s.dead for s in skeletons), 10)
        self.assertEqual(battle.sides[0].spent, 1 * E)
        self.assertFalse(battle.activate_ability(knight.id))

    def test_three_skeletons_are_each_dashed_once(self):
        battle, knight = battle_with("GoldenKnight", 9000, 10000)
        skeletons = [spawned(battle, 1, "Skeleton", 9000 + dx, 13000, wait_ms=10 ** 6)
                     for dx in (-1500, 0, 1500)]
        self.assertTrue(battle.activate_ability(knight.id))
        run(battle, 30)
        self.assertTrue(all(s.dead for s in skeletons))
        self.assertTrue(hasattr(knight, "gk_chain_started_ms"))

    def test_with_no_target_in_the_shape_he_runs_at_double_speed(self):
        def walked(use):
            battle, knight = battle_with("GoldenKnight", 3500, 10000, settle=5)
            if use:
                self.assertTrue(battle.activate_ability(knight.id))
            battle.step()
            y = knight.entity.y
            run(battle, 10)
            return knight.entity.y - y, knight

        plain, _ = walked(False)
        boosted, knight = walked(True)
        self.assertTrue(knight.ability_pending)
        self.assertAlmostEqual(boosted / plain, 2.0, delta=0.1)
        self.assertEqual(knight.status_multiplier(), 2.0)

    def test_the_dash_starts_the_step_a_target_enters_the_shape(self):
        battle, knight = battle_with("GoldenKnight", 3500, 10000, settle=5)
        self.assertTrue(battle.activate_ability(knight.id))
        run(battle, 3)
        self.assertFalse(hasattr(knight, "gk_chain_started_ms"))
        victim = spawned(battle, 1, "Knight", knight.entity.x, knight.entity.y + 4500,
                         wait_ms=10 ** 6)
        battle.step()
        self.assertEqual(knight.gk_chain_started_ms, battle.time_ms - 50)
        self.assertFalse(knight.ability_pending)
        self.assertEqual(knight.status_multiplier(), 1.0)
        self.assertIsNotNone(victim)


class ArcherQueenTest(unittest.TestCase):
    """Cloaking Cape: 3500 ms invisible, HitSpeedMultiplier 280, SpeedMultiplier -25."""

    def test_an_enemy_loses_her_while_she_is_invisible(self):
        battle, queen = battle_with("ArcherQueen", 9000, 10000)
        knight = spawned(battle, 1, "Knight", 9000, 13000)
        run(battle, 2)
        self.assertIs(battle.view_unit(knight.target.reference), queen)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(queen.id))
        run(battle, 6)  # past TriggerDelay 200
        self.assertIsNot(battle.view_unit(knight.target.reference), queen)
        self.assertFalse(queen.view.accepts_attacker(knight.entity, False))
        while battle.time_ms < used + 200 + 3500:
            battle.step()
        self.assertTrue(queen.view.accepts_attacker(knight.entity, False))

    def test_shots_come_every_1200_over_2_8_during_the_cape(self):
        def shots(use):
            battle, queen = battle_with("ArcherQueen", 9000, 10000)
            spawned(battle, 1, "Golem", 9000, 14000, wait_ms=10 ** 6)
            run(battle, 60)
            if use:
                self.assertTrue(battle.activate_ability(queen.id))
            seen, times = set(), []
            for _ in range(80):
                battle.step()
                for projectile in battle.projectiles:
                    if projectile.owner is queen and projectile.id not in seen:
                        seen.add(projectile.id)
                        times.append(battle.time_ms)
            return [b - a for a, b in zip(times, times[1:])]

        self.assertEqual(set(shots(False)), {1200})
        boosted = shots(True)[:5]
        # 1200 * 100 / 280 = 428.6 ms, on 50 ms steps.
        self.assertTrue(all(400 <= gap <= 450 for gap in boosted), boosted)

    def test_she_walks_at_three_quarters_speed(self):
        battle, queen = battle_with("ArcherQueen", 3500, 10000, foe=("Knight",) * 8)
        self.assertTrue(battle.activate_ability(queen.id))
        run(battle, 19 + 4)
        self.assertEqual(queen.status_multiplier(), 0.75)
        self.assertEqual(queen.attack_multiplier(), 2.8)


class SkeletonKingTest(unittest.TestCase):
    """Soul Summoning: min(16, 6 + souls) skeletons, one every 250 ms from trigger + 250."""

    def summon(self, deaths, ticks=110):
        battle, king = battle_with("SkeletonKing", 9000, 8000)
        for i in range(deaths):
            victim = spawned(battle, 1, "Knight", 3000 + (i % 10) * 1000,
                             20000 + (i // 10) * 1500, wait_ms=10 ** 6)
            battle.step()
            battle.on_death(victim)
        run(battle, 35)  # every soul's 1450 ms flight is over
        set_elixir(battle, 0, 10)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(king.id))
        times, count = [], 0
        for _ in range(ticks):
            battle.step()
            made = len(getattr(king, "sk_summoned", []))
            if made > count:
                times.append(battle.time_ms - 50 - used)
                count = made
        return battle, king, times

    def test_no_souls_six_skeletons(self):
        battle, king, times = self.summon(0)
        self.assertEqual(times, [500 + 250 * k for k in range(1, 7)])
        self.assertEqual(battle.sides[0].spent, 2 * E)
        for skeleton in king.sk_summoned:
            self.assertEqual(skeleton.row, "SkeletonKingSkeleton")
            self.assertTrue(skeleton.is_clone)  # SpawnClones = true
            self.assertTrue(2500 <= skeleton.sk_spawn_distance < 3000)

    def test_four_deaths_ten_skeletons(self):
        battle, king, times = self.summon(4)
        self.assertEqual(len(times), 10)
        self.assertEqual(king.sk_souls, 0)  # reset on use

    def test_twenty_deaths_capped_at_sixteen(self):
        battle, king, times = self.summon(20)
        self.assertEqual(len(times), 16)

    def test_a_soul_counts_only_after_its_flight(self):
        battle, king = battle_with("SkeletonKing", 9000, 8000)
        victim = spawned(battle, 1, "Knight", 3000, 20000, wait_ms=10 ** 6)
        battle.step()
        battle.on_death(victim)
        run(battle, 28)  # 1400 ms
        self.assertEqual(getattr(king, "sk_souls", 0), 0)
        run(battle, 2)
        self.assertEqual(king.sk_souls, 1)

    def test_the_summon_finishes_after_he_dies(self):
        battle, king = battle_with("SkeletonKing", 9000, 8000)
        self.assertTrue(battle.activate_ability(king.id))
        run(battle, 17)  # first skeleton at +750
        battle.on_death(king)
        run(battle, 40)
        self.assertEqual(len(king.sk_summoned), 6)  # StayAfterParentDies


class MightyMinerTest(unittest.TestCase):
    """Explosive Escape: x -> 18000 - x at the trigger; a bomb of 332, r 3000, push 1800."""

    def test_he_switches_lanes_and_the_bomb_hits_and_pushes(self):
        battle, miner = battle_with("MightyMiner", 3500, 14000, settle=0)
        knight = spawned(battle, 1, "Knight", 3500, 15500, wait_ms=10 ** 6)
        x, y = miner.entity.x, miner.entity.y
        used = battle.time_ms
        hp = knight.hp.hit_points
        self.assertTrue(battle.activate_ability(miner.id))
        hit_at = None
        while battle.time_ms <= used + 1600:
            battle.step()
            if battle.time_ms - 50 == used + 500:
                self.assertEqual((miner.entity.x, miner.entity.y), (18000 - x, y))
            if hit_at is None and knight.hp.hit_points < hp:
                hit_at = battle.time_ms - 50
        self.assertEqual(hit_at, used + 500 + 1000)
        self.assertEqual(hp - knight.hp.hit_points, 332)
        self.assertGreaterEqual(knight.entity.y - 15500, 1800)
        self.assertEqual(battle.sides[0].spent, 1 * E)
        self.assertFalse(battle.activate_ability(miner.id))


class MonkTest(unittest.TestCase):
    """Pensive Protection: from trigger 700 for 4000 ms, -65% damage, no pushback, deflect r 1500."""

    def protected_monk(self, x=9000, y=12000):
        battle, monk = battle_with("Monk", x, y)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(monk.id))
        while battle.time_ms <= used + 700:
            battle.step()
        return battle, monk, used

    def test_damage_taken_is_cut_to_35_percent(self):
        battle, monk, used = self.protected_monk()
        hp = monk.hp.hit_points
        C._hit(battle, battle.find_king(1), monk, 1000)
        self.assertEqual(hp - monk.hp.hit_points, 350)

    def test_the_reduction_ends_4000_ms_after_the_trigger(self):
        battle, monk, used = self.protected_monk()
        while battle.time_ms < used + 700 + 4000:
            battle.step()
        hp = monk.hp.hit_points
        C._hit(battle, battle.find_king(1), monk, 1000)
        self.assertEqual(hp - monk.hp.hit_points, 1000)

    def test_a_push_does_not_move_him(self):
        battle, monk, used = self.protected_monk()
        at = (monk.entity.x, monk.entity.y)
        battle._push_unit(monk, monk.entity.x, monk.entity.y - 1000, 2000)
        self.assertEqual((monk.entity.x, monk.entity.y), at)

    def test_a_reflected_tower_arrow_does_a_quarter_to_the_tower(self):
        battle, monk = battle_with("Monk", 3500, 19000)
        tower = min((u for u in battle.units if u.kind == "princess" and u.side == 1),
                    key=lambda u: u.entity.x)
        self.assertTrue(battle.activate_ability(monk.id))
        hp, losses = tower.hp.hit_points, set()
        for _ in range(70):
            battle.step()
            losses.add(hp - tower.hp.hit_points)
            hp = tower.hp.hit_points
        self.assertEqual(losses, {0, 27})    # 109 x 25%

    def test_a_musketeer_shot_is_reflected_onto_the_musketeer(self):
        battle, monk = battle_with("Monk", 9000, 12000)
        musketeer = spawned(battle, 1, "Musketeer", 9000, 17500)
        run(battle, 1)
        set_elixir(battle, 0, 10)
        self.assertTrue(battle.activate_ability(monk.id))
        run(battle, 15)
        monk_hp, musketeer_hp = monk.hp.hit_points, musketeer.hp.hit_points
        run(battle, 40)
        self.assertEqual(monk.hp.hit_points, monk_hp)
        self.assertLess(musketeer.hp.hit_points, musketeer_hp)


class BossBanditTest(unittest.TestCase):
    """Getaway Grenade: invisible 1000 ms from trigger 200, warp 6000 back at +700."""

    def test_she_warps_six_tiles_back(self):
        battle, bandit = battle_with("BossBandit", 9000, 12000)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 4)
        y = bandit.entity.y
        run(battle, 20)
        self.assertEqual(bandit.bb_warped_ms, used + 200 + 700)
        self.assertEqual(bandit.bb_warp, (y, y - 6000))

    def test_she_is_invisible_for_one_second(self):
        battle, bandit = battle_with("BossBandit", 9000, 12000)
        knight = spawned(battle, 1, "Knight", 9000, 14000)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 5)
        self.assertFalse(bandit.view.accepts_attacker(knight.entity, False))
        while battle.time_ms < used + 200 + 1000:
            battle.step()
        self.assertTrue(bandit.view.accepts_attacker(knight.entity, False))

    def test_a_side_one_bandit_warps_toward_its_own_side(self):
        battle = AbilityBattle(decks=(("Knight",) * 8, ("BossBandit",) * 8))
        bandit = spawned(battle, 1, "BossBandit", 9000, 18000)
        battle.step()
        set_elixir(battle, 1, 10)
        self.assertTrue(battle.activate_ability(bandit.id))
        run(battle, 4)
        y = bandit.entity.y
        run(battle, 20)
        self.assertEqual(bandit.bb_warp, (y, y + 6000))


class LittlePrinceTest(unittest.TestCase):
    """Royal Rescue: guard 2000 behind at trigger + 1500 + 850, charging 4000 ahead."""

    def test_the_guard_charges_hits_and_pushes(self):
        battle, prince = battle_with("LittlePrince", 9000, 10000)
        knight = spawned(battle, 1, "Knight", 9000, 12000, wait_ms=10 ** 6)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(prince.id))
        guard_at = None
        hits = []
        hp = knight.hp.hit_points
        guard_reach = None
        for _ in range(80):
            battle.step()
            guard = getattr(prince, "lp_guard", None)
            if guard is not None:
                guard_reach = max(guard_reach or guard.entity.y, guard.entity.y)
            if guard is not None and guard_at is None:
                guard_at = battle.time_ms - 50 - used
                point = prince.lp_guard_point
                self.assertEqual((guard.entity.x, guard.entity.y), (point[0], point[1] - 2000))
            if knight.hp.hit_points != hp:
                hits.append(hp - knight.hp.hit_points)
                hp = knight.hp.hit_points
        self.assertEqual(guard_at, 50 + 1500 + 850)
        self.assertIn(320, hits)
        guard = prince.lp_guard
        self.assertEqual(guard.row, "ChampionGuard")
        # The charge ends 4000 ahead, on the tick the guard starts attacking
        # the Knight it then overlaps; that tick's push pass (it runs in every
        # state, as crforge) already takes it back 148, so 13894 is the furthest
        # point seen, and the push settles it 823 short of the charge's end
        # (was exactly point + 4000 while attackers were never pushed).
        self.assertEqual(guard_reach, prince.lp_guard_point[1] + 4000 - 148)
        self.assertEqual(guard.entity.y, prince.lp_guard_point[1] + 4000 - 823)
        self.assertGreaterEqual(knight.entity.y, 12000 + 2000)
        self.assertEqual(battle.sides[0].spent, 3 * E)
        self.assertFalse(guard.dead)

    def test_he_holds_still_while_he_waits_for_the_guard(self):
        battle, prince = battle_with("LittlePrince", 3500, 10000, settle=3)
        self.assertTrue(battle.activate_ability(prince.id))
        run(battle, 20)
        y = prince.entity.y
        self.assertTrue(has_flag(prince.entity, "NO_MOVE"))
        run(battle, 10)
        self.assertEqual(prince.entity.y, y)
        run(battle, 5)
        self.assertFalse(has_flag(prince.entity, "NO_MOVE"))


class GoblinsteinTest(unittest.TestCase):
    """Lightning Link: from the cast's end, 3500 ms, a pass every 500 ms of 94 along the tether."""

    def play(self):
        battle = AbilityBattle(decks=(("Goblinstein",) * 8, ("Knight",) * 8))
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Goblinstein")
        battle.sides[0].elixir = 10 * E
        self.assertTrue(battle.play_card(0, "Goblinstein", 9000, 10000))
        run(battle, 22)
        doctor = [u for u in battle.units if u.row == "goblinstein_doctor"][0]
        return battle, doctor

    def test_the_doctor_is_tethered_to_its_monster(self):
        battle, doctor = self.play()
        self.assertEqual(doctor.gs_monster.row, "Goblinstein")
        self.assertEqual(doctor.gs_monster.side, doctor.side)

    def test_seven_passes_of_94_on_a_unit_on_the_tether(self):
        battle, doctor = self.play()
        monster = doctor.gs_monster
        golem = spawned(battle, 1, "Golem", doctor.entity.x,
                        (doctor.entity.y + monster.entity.y) // 2, wait_ms=10 ** 6)
        set_elixir(battle, 0, 10)
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(doctor.id))
        run(battle, 100)
        self.assertEqual(doctor.gs_tether_start_ms - used, 950)  # the cast (933) ends
        self.assertEqual([t - used for t, _ in doctor.gs_passes],
                         [950 + 500 * k for k in range(7)])
        for _, hits in doctor.gs_passes:
            self.assertIn((golem.id, 94), hits)

    def test_the_tether_width(self):
        class Body:
            def __init__(self, x, y, r, building=False):
                self.x, self.y, self.collision_radius, self.building = x, y, r, building

        # 2000 either side of the segment plus the body's radius.
        self.assertTrue(C.within_tether(Body(2500, 5000, 500), 0, 0, 0, 10000))
        self.assertFalse(C.within_tether(Body(2501, 5000, 500), 0, 0, 0, 10000))
        # Past the segment's end the end point is the nearest.
        self.assertFalse(C.within_tether(Body(0, 12600, 500), 0, 0, 0, 10000))
        self.assertTrue(C.within_tether(Body(0, 12500, 500), 0, 0, 0, 10000))


if __name__ == "__main__":
    unittest.main()
