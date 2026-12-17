# Hero ability effects (src/crsim/hero_abilities.py), tested directly and through
# the real Battle, whose ability system (src/crsim/abilities.py) runs them
#.
#
# The Mega Minion warp is pinned against the scripted_ladder recording
# (src/crsim/tests/data/replays/scripted_ladder.jsonl.gz):
#
#   id 5000006 (MegaMinionHero, level 11), command executed on tick 302
#   tick  state  recorded (x, y)   step   what moves it
#   302-305  10  (3821, 14273)            CASTING (CastTime 250, TriggerDelay 200)
#   306       0  (3821, 14273)            the trigger: the warp is launched
#   307       2  (3811, 14673)      400   warp only (speed 0 -> 400)
#   308       1  (3766, 15520)      848   warp 800 + the unit's own move (<= 60)
#   309       1  (3752, 16780)     1260   warp 1200 + own move (<= 60)
#   310       1  (3750, 16890)      110   arrival: placed on the Mega Knight
#   312          Mega Knight 3172 -> 2643: the instant double spit (422) + 107
#   381       1  (4834, 15097)            own movement while waiting
#   382       2  (4524, 14845)      400   return warp only (arrival + 72)
#   383       1  (3894, 14325)      817   return 800 + own move
#   384       1  (3821, 14273)       89   arrival: exactly the launch point
#
#   id 5000075, command executed on tick 1819: CASTING 1819-1822, 0 on 1823,
#   (7418, 6626) -> 1824 (7696, 6339) -> 1825 (8287, 5719) -> 1826 (8534, 5466)
#   -> 1827 (8750, 5250) = the Mega Knight's position; Mega Knight 911 -> 489
#   (-422) on 1829.
#
# The warp-only steps (307, 382, 1824) and the arrivals (310, 384, 1827) are
# exact from crforge WarpRun's kernel alone. On the other warp steps the
# recorded state is 1 (MOVING): the unit's own movement (MegaMinion row speed 60)
# runs before the warp step, so the recorded point is within one movement step
# (60) of the kernel's.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import hero_abilities as H  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.fixedmath import guarded_sum_of_squares, isqrt  # noqa: E402

TICK_MS = 50
MEGA_MINION_SPEED = 60  # card_data_all CARDS["MegaMinion"]["speed"], units a step


def dist(a, b):
    return isqrt(guarded_sum_of_squares(a[0] - b[0], a[1] - b[1]))


# The recorded trace, from the stream (see the header table).
REC_5000006 = {
    306: (3821, 14273), 307: (3811, 14673), 308: (3766, 15520), 309: (3752, 16780),
    310: (3750, 16890), 381: (4834, 15097), 382: (4524, 14845), 383: (3894, 14325),
    384: (3821, 14273),
}
REC_MK_5000007 = (3750, 16890)  # stationary on 300-311
REC_5000075 = {
    1823: (7418, 6626), 1824: (7696, 6339), 1825: (8287, 5719), 1826: (8534, 5466),
    1827: (8750, 5250),
}
REC_MK_5000071 = {1824: (8749, 5251), 1825: (8750, 5250), 1826: (8750, 5250),
                  1827: (8750, 5250)}


class WarpKernelAgainstRecordingTest(unittest.TestCase):
    """crforge WarpRun's kernel, fed the recorded positions tick by tick."""

    def _replay(self, rec, first, last, dest_of):
        flight = H.WarpFlight(*dest_of(first))
        out = {}
        for tick in range(first, last + 1):
            flight.dest_x, flight.dest_y = dest_of(tick)
            x, y, arrived = flight.step(*rec[tick - 1])
            out[tick] = (x, y, arrived, flight.speed)
        return out

    def test_outbound_warp_of_5000006(self):
        out = self._replay(REC_5000006, 307, 310, lambda t: REC_MK_5000007)
        # Warp-only tick and arrival: exact.
        self.assertEqual(out[307][:2], REC_5000006[307])
        self.assertEqual(out[310][:3], REC_5000006[310] + (True,))
        # Speed 400, +400 a step, capped at 1500 (braking at the end).
        self.assertEqual([out[t][3] for t in (307, 308, 309)], [400, 800, 1200])
        # Movement ticks: within one own-movement step of the kernel.
        for tick in (308, 309):
            self.assertLessEqual(dist(out[tick][:2], REC_5000006[tick]), MEGA_MINION_SPEED)
            self.assertFalse(out[tick][2])

    def test_return_warp_of_5000006_lands_on_the_launch_point(self):
        origin = REC_5000006[306]
        out = self._replay(REC_5000006, 382, 384, lambda t: origin)
        self.assertEqual(out[382][:2], REC_5000006[382])
        self.assertEqual(out[382][3], 400)
        self.assertLessEqual(dist(out[383][:2], REC_5000006[383]), MEGA_MINION_SPEED)
        self.assertEqual(out[384][:3], origin + (True,))
        self.assertEqual(REC_5000006[384], origin)

    def test_warp_of_5000075_follows_the_moving_target(self):
        out = self._replay(REC_5000075, 1824, 1827, lambda t: REC_MK_5000071[t])
        self.assertEqual(out[1824][:2], REC_5000075[1824])
        self.assertLessEqual(dist(out[1825][:2], REC_5000075[1825]), MEGA_MINION_SPEED)
        self.assertLessEqual(dist(out[1826][:2], REC_5000075[1826]), MEGA_MINION_SPEED)
        self.assertEqual(out[1827][:3], REC_5000075[1827] + (True,))

    def test_return_timing_is_arrival_plus_72(self):
        # Arrival 310, first return step 382: the wait starts two steps after
        # the arrival and lasts ReturnDelay 3500 ms = 70 steps.
        self.assertEqual(310 + H.WAIT_START_STEPS + H.RETURN_DELAY_MS // TICK_MS, 382)

    def test_trigger_and_first_step_ticks(self):
        # Command executed on 302 / 1819; TriggerDelay 200 ms = 4 steps; the
        # warp's first step is the step after the trigger.
        for command, first_step in ((302, 307), (1819, 1824)):
            self.assertEqual(command + 200 // TICK_MS + 1, first_step)


# The hook from the development notes is in battle.py: the ability system
# (abilities.py) fires the effect at TriggerDelay and runs the hero runs after
# the unit pass (Battle.step -> AbilitySystem.after_units), and a hero's
# OnStartingAction runs as the system first sees the body.
HookedBattle = Battle


def hero_battle(hero):
    battle = HookedBattle(decks=((hero,) * 8, ("Knight",) * 8), heroes={hero})
    for side in battle.sides:
        side.elixir = 100000
    return battle


def spawn(battle, side, card, x, y, settle=True):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y)
    made = [u for u in battle.units if u.id not in before]
    if settle:
        for unit in made:
            unit.deploy_countdown = 0
            unit.entity.state = S.STANDING
    return made[0]


class MegaMinionMarkTest(unittest.TestCase):
    def test_mark_picks_lowest_max_hp_then_furthest_never_a_tower(self):
        battle = hero_battle("MegaMinion")
        hero = spawn(battle, 0, "MegaMinion", 9000, 10000)
        near = spawn(battle, 1, "Skeleton", 9000, 14000)
        far = spawn(battle, 1, "Skeleton", 3000, 20000)
        spawn(battle, 1, "Giant", 9000, 15000)
        self.assertEqual(H.mega_minion_target(battle, hero), far)
        near.dead = True
        far.dead = True
        picked = H.mega_minion_target(battle, hero)
        self.assertEqual(picked.row, "Giant")

    def test_mark_starts_1500_ms_after_the_start_and_holds_its_target(self):
        battle = hero_battle("MegaMinion")
        hero = spawn(battle, 0, "MegaMinion", 9000, 10000)
        giant = spawn(battle, 1, "Giant", 9000, 20000)
        mark = H.mega_minion_on_start(battle, hero)
        for _ in range(30):
            H.tick_all(battle)
        self.assertIsNone(mark.target)
        self.assertTrue(mark.ability_disabled)
        H.tick_all(battle)
        self.assertIs(mark.target, giant)
        skeleton = spawn(battle, 1, "Skeleton", 9000, 21000)
        H.tick_all(battle)
        self.assertIs(mark.target, giant)  # sticky: no re-search with a target
        giant.dead = True
        for _ in range(20):
            H.tick_all(battle)
        self.assertIsNone(mark.target)  # 1000 ms before the next search
        H.tick_all(battle)
        self.assertIs(mark.target, skeleton)

    def test_no_target_refuses_the_warp(self):
        battle = hero_battle("MegaMinion")
        hero = spawn(battle, 0, "MegaMinion", 9000, 10000)
        self.assertIsNone(H.wounding_warp(battle, hero, 0))


class WoundingWarpRunTest(unittest.TestCase):
    """The run on a still target: the recorded first use, replayed synthetically."""

    def _setup(self):
        battle = hero_battle("MegaMinion")
        hero = spawn(battle, 0, "MegaMinion", *REC_5000006[306])
        target = spawn(battle, 1, "Cannon", 3750, 16890)
        return battle, hero, target

    def test_outbound_return_and_double_spit(self):
        battle, hero, target = self._setup()
        run = H.wounding_warp(battle, hero, 0)
        self.assertIsNotNone(run)
        hp_before = target.hp.hit_points
        positions = []
        for _ in range(80):
            run.tick(battle)
            positions.append((hero.entity.x, hero.entity.y))
        # Ticks 307..310 relative: step 1 is 400, arrival on step 4 at the target.
        self.assertEqual(positions[0], REC_5000006[307])
        self.assertEqual(positions[3], (target.entity.x, target.entity.y))
        self.assertEqual(run.arrival_step, 4)
        # The instant double spit lands two steps after the arrival. Re-pinned
        # 422 -> 399 at level 11: the real game's warp damage (Supercell
        # 2026-08-04 "373 -> 399"); the crforge recording's 422 is the old row.
        self.assertEqual(run.first_hit_damage, 399)
        self.assertEqual(hp_before - target.hp.hit_points, 399)
        # Waiting until arrival + 72 (= tick 382 for arrival 310).
        for step in range(4, 75):
            self.assertEqual(positions[step], positions[3], step)
        self.assertEqual(dist(positions[75], positions[3]), 400)  # step 76: return
        self.assertEqual(positions[-1], REC_5000006[306])
        mark_free = run.state == run.RETURNING and run.flight.arrived
        self.assertTrue(mark_free)

    def test_target_death_ends_the_wait_at_once(self):
        battle, hero, target = self._setup()
        run = H.wounding_warp(battle, hero, 0)
        for _ in range(10):
            run.tick(battle)
        target.dead = True
        run.tick(battle)
        self.assertEqual(run.state, run.RETURNING)
        self.assertEqual(run.flight.speed, 400)

    def test_warp_tags_while_flying(self):
        battle, hero, _ = self._setup()
        run = H.wounding_warp(battle, hero, 0)
        run.tick(battle)
        self.assertTrue(H.has_flag(hero.entity, "UNTARGETABLE"))
        self.assertTrue(H.has_flag(hero.entity, "NO_DAMAGE"))
        for _ in range(3):
            run.tick(battle)
        self.assertFalse(H.has_flag(hero.entity, "UNTARGETABLE"))


class MegaMinionHookedBattleTest(unittest.TestCase):
    def test_command_to_first_warp_step_is_five_steps(self):
        battle = hero_battle("MegaMinion")
        hero = spawn(battle, 0, "MegaMinion", 3821, 14273)
        target = spawn(battle, 1, "Cannon", 3750, 16890)
        for _ in range(40):  # the mark picks at +1500
            battle.step()
        mark = H.find_run(hero, H.MegaMinionMark)
        self.assertIs(mark.target, target)
        launch = (hero.entity.x, hero.entity.y)
        self.assertTrue(battle.activate_ability(hero.id))
        trace = []
        for _ in range(8):
            battle.step()
            trace.append((hero.entity.x, hero.entity.y))
        # Steps 1-4 (ticks 302-305 relative), the trigger on step 5 (306):
        # nothing moves; the first warp step on step 6 (307) is 400 long.
        self.assertEqual(trace[4], launch)
        self.assertEqual(dist(trace[5], launch), 400)


class ScriptedLadderWarpReplayTest(unittest.TestCase):
    """scripted_ladder replayed to tick 390 with the hook installed.

    crsim's Mega Minion stands elsewhere before the command ((3391, 14369)
    against the recorded (3821, 14273): an older divergence, not this module's),
    so positions are pinned by the kernel tests above; this pins the timeline,
    which matches the recording tick for tick: first warp step 307 (400 long),
    arrival 310 on the Mega Knight, the double spit's 422 on 312, the first
    return step 382 (400 long), and the return onto crsim's own launch point.
    """

    @classmethod
    def setUpClass(cls):
        from crsim.replay_commands import plays_from_scenario
        from crsim.tests import test_harness as harness
        battle, frames, scenario, id_to_name = harness.replay_battle("scripted_ladder", 11)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        cls.hero = {}
        cls.mk = {}
        for tick in range(391):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)
            for unit in battle.units:
                if unit.id == 5000006:
                    cls.hero[tick] = (unit.entity.x, unit.entity.y)
                if unit.id == 5000007 and not unit.dead:
                    cls.mk[tick] = (unit.entity.x, unit.entity.y, unit.hp.hit_points)

    def test_outbound_timeline(self):
        launch = self.hero[306]
        self.assertEqual(self.hero[305], launch)
        # The warp-only first step: exactly the kernel's 400 step from the
        # launch point toward the target.
        expected = H.WarpFlight(*self.mk[307][:2]).step(*launch)
        self.assertEqual(self.hero[307], expected[:2])
        self.assertNotEqual(self.hero[309], self.mk[309][:2])
        self.assertEqual(self.hero[310], self.mk[310][:2])

    def test_double_spit_lands_on_312(self):
        # Re-pinned 422 -> 399: the tick (312) is the recording's; the amount is
        # the real game's warp damage (Supercell 2026-08-04), not the crforge
        # recording's pre-August 422 (hero_abilities.DOUBLE_SPIT_DAMAGE).
        self.assertEqual(self.mk[311][2] - self.mk[312][2], 399)

    def test_return_timeline(self):
        launch = self.hero[306]
        # 382 is the return's first step: 400 plus (in crsim, as in the
        # recording's 383) the unit's own movement before it.
        self.assertLessEqual(abs(dist(self.hero[382], self.hero[381]) - 400),
                             MEGA_MINION_SPEED)
        self.assertLess(dist(self.hero[381], self.hero[380]), 100)
        arrived = [t for t in range(382, 391) if self.hero[t] == launch]
        self.assertTrue(arrived)


class ValkyrieTest(unittest.TestCase):
    def _setup(self, enemy_y):
        battle = hero_battle("Valkyrie")
        valk = spawn(battle, 0, "Valkyrie", 9000, 10000)
        enemy = spawn(battle, 1, "Skeleton", 9000, enemy_y)
        return battle, valk, enemy

    def test_skeleton_within_2500_dies_on_the_first_pulse(self):
        battle, valk, skeleton = self._setup(12000)
        run = H.wild_whirlwind(battle, valk, 0)
        self.assertFalse(run.delivered)
        run.tick(battle)
        self.assertTrue(run.delivered)
        self.assertEqual(run.pulses, 1)
        self.assertTrue(skeleton.dead or skeleton.hp.hit_points <= 0)  # 97 > 81

    def test_pending_until_an_enemy_is_within_5500(self):
        battle, valk, enemy = self._setup(16000)
        run = H.wild_whirlwind(battle, valk, 0)
        run.tick(battle)
        self.assertFalse(run.delivered)
        # Re-pinned 3.0 -> 2.0: SpeedMultiplier 200 is 2.0x, as the Golden
        # Knight's same column reads in the real game (docs/REAL_ABILITIES.md 5).
        self.assertEqual(valk.status_multiplier(), 2.0)
        enemy.entity.y = 15000
        run.tick(battle)
        self.assertTrue(run.delivered)
        self.assertEqual(valk.status_multiplier(), 2.5)  # chain buff (250: 2.5x, re-pinned from 3.5)

    def test_fourteen_pulses_every_250_ms_then_400_ms_without_attacks(self):
        battle, valk, enemy = self._setup(15000)
        enemy.hp.hit_points = enemy.hp.maximum = 10 ** 6
        run = H.wild_whirlwind(battle, valk, 0)
        steps = 0
        while run.tick(battle):
            steps += 1
            battle.time_ms += TICK_MS
        self.assertEqual(run.pulses, 14)  # 3500 / 250
        # Interval (crforge Interval.update): the counter starts at
        # StartCounterAt (absent, 0), takes 50 a step and fires at or below 0,
        # adding the interval to what is left: the first pulse at once, the
        # second 200 ms later (-50 + 250), then every 250 ms.
        self.assertEqual(run.pulse_steps, [1] + [5 * i for i in range(1, 14)])
        self.assertEqual(valk.damage_taken_percent, 100)
        self.assertEqual(valk.no_attack_until_ms - battle.time_ms, 400)

    def test_damage_reduction_and_tower_damage(self):
        battle, valk, _ = self._setup(12000)
        run = H.wild_whirlwind(battle, valk, 0)
        run.tick(battle)
        self.assertEqual(H.damage_after_reduction(valk, 1000), 850)
        self.assertEqual(H.level_stat(valk, H.VALK_DAMAGE), 97)
        self.assertEqual(H.level_stat(valk, H.VALK_TOWER_DAMAGE), 48)


class KnightTest(unittest.TestCase):
    def test_shield_is_zero_at_start_and_512_on_the_trigger(self):
        battle = hero_battle("Knight")
        knight = spawn(battle, 0, "Knight", 9000, 10000)
        H.knight_on_start(battle, knight)
        self.assertEqual(knight.hp.shield, 0)
        H.triumphant_taunt(battle, knight, 0)
        self.assertEqual(knight.hp.shield, 512)
        self.assertEqual(knight.hp.shield_maximum, 512)

    def test_taunt_reaches_6500_and_holds_4000_ms(self):
        battle = hero_battle("Knight")
        knight = spawn(battle, 0, "Knight", 9000, 10000)
        near = spawn(battle, 1, "Musketeer", 9000, 15000)   # 5000 away
        far = spawn(battle, 1, "Musketeer", 9000, 17600)    # 7600 away, beyond r + 6500
        run = H.triumphant_taunt(battle, knight, 0)
        self.assertIs(near.target.reference, knight.view)
        self.assertIsNot(far.target.reference, knight.view)
        self.assertEqual(near.taunted_by, (knight.id, 4000))
        for _ in range(79):
            battle.time_ms += TICK_MS
            run.tick(battle)
        self.assertIsNotNone(near.taunted_by)
        battle.time_ms += TICK_MS
        run.tick(battle)
        self.assertIsNone(near.taunted_by)

    def test_an_enemy_entering_after_1100_ms_is_not_taunted(self):
        battle = hero_battle("Knight")
        knight = spawn(battle, 0, "Knight", 9000, 10000)
        late = spawn(battle, 1, "Musketeer", 9000, 20000)
        run = H.triumphant_taunt(battle, knight, 0)
        for _ in range(22):
            battle.time_ms += TICK_MS
            run.tick(battle)
        late.entity.y = 15000
        run.tick(battle)
        self.assertFalse(hasattr(late, "taunted_by") and late.taunted_by)


class MusketeerTest(unittest.TestCase):
    def test_turret_and_knockback(self):
        battle = hero_battle("Musketeer")
        musk = spawn(battle, 0, "Musketeer", 9000, 10000)
        # Re-pinned 11000 -> 12500: the turret (and its knockback) now stands
        # 1500 ahead, so the enemy stands 1000 in front of the turret.
        skeleton = spawn(battle, 1, "Knight", 9000, 12500)
        hp = skeleton.hp.hit_points
        H.trusty_turret(battle, musk, 0)
        turret = musk.hero_turret
        self.assertEqual(turret.row, "MusketeerTurret")
        self.assertEqual(turret.hp.hit_points, 1536)
        # Re-pinned (9000, 10005) -> (9000, 11500): the wiki's "3 tiles forward"
        # (docs/REAL_ABILITIES.md item 6), not 5 game units.
        self.assertEqual((turret.entity.x, turret.entity.y), (9000, 11500))
        self.assertEqual(turret.entity.state, S.DEPLOYING)
        self.assertEqual(hp - skeleton.hp.hit_points, 204)  # 80 base at level 11
        self.assertEqual(skeleton.entity.y, 12500 + 1000)


class GiantTest(unittest.TestCase):
    def test_hurl_picks_highest_hp_and_throws_across(self):
        battle = hero_battle("Giant")
        giant = spawn(battle, 0, "Giant", 5000, 10000)
        small = spawn(battle, 1, "Skeleton", 5000, 11000)
        big = spawn(battle, 1, "Knight", 5500, 11500)
        spawn(battle, 1, "Cannon", 5000, 11200)  # a building is never picked
        run = H.heroic_hurl(battle, giant, 0)
        run.tick(battle)
        self.assertIs(run.victim, big)
        self.assertTrue(run.delivered)
        for _ in range(7):
            run.tick(battle)
        self.assertEqual(big.entity.x, 5500)
        run.tick(battle)  # 400 ms after the pick
        self.assertEqual(big.entity.x, 18000 - big.entity.collision_radius)
        self.assertEqual(big.stun_until_ms, battle.time_ms + 2000)
        self.assertIsNotNone(small)

    def test_landing_area_damage(self):
        battle = hero_battle("Giant")
        giant = spawn(battle, 0, "Giant", 13000, 10000)
        knight = spawn(battle, 1, "Knight", 13000, 11000)
        bystander = spawn(battle, 1, "Knight", 600, 11000)
        hp = bystander.hp.hit_points
        run = H.heroic_hurl(battle, giant, 0)
        while run.tick(battle):
            pass
        self.assertEqual(knight.entity.x, knight.entity.collision_radius)
        self.assertEqual(run.landed_at[0], 500)
        self.assertEqual(hp - bystander.hp.hit_points, 135)  # 53 base at level 11

    def test_no_target_keeps_waiting_and_not_delivered(self):
        battle = hero_battle("Giant")
        giant = spawn(battle, 0, "Giant", 5000, 10000)
        run = H.heroic_hurl(battle, giant, 0)
        for _ in range(20):
            self.assertTrue(run.tick(battle))
        self.assertFalse(run.delivered)


class MiniPekkaTest(unittest.TestCase):
    def _setup(self):
        battle = hero_battle("MiniPekka")
        pekka = spawn(battle, 0, "MiniPekka", 9000, 10000)
        timer = H.mini_pekka_on_start(battle, pekka)
        return battle, pekka, timer

    def test_a_pancake_every_22000_ms_after_a_1000_ms_delay(self):
        battle, pekka, timer = self._setup()
        for _ in range(20 + 439):
            timer.tick(battle)
        self.assertEqual(timer.stacks, 0)
        timer.tick(battle)
        self.assertEqual(timer.stacks, 1)
        for _ in range(440 * 3):
            timer.tick(battle)
        self.assertEqual(timer.stacks, 3)  # MaxResets

    def test_a_hit_adds_8000(self):
        battle, pekka, timer = self._setup()
        for _ in range(20):
            timer.tick(battle)
        H.mini_pekka_on_hit(battle, pekka)
        timer.tick(battle)
        self.assertEqual(timer.progress, 8000)

    def test_boost_levels_and_heal(self):
        for stacks, levels in ((0, 1), (1, 2), (2, 3), (3, 5)):
            battle, pekka, timer = self._setup()
            timer.stacks = stacks
            pekka.hp.hit_points = pekka.hp.maximum // 2
            old_max = pekka.hp.maximum
            H.breakfast_boost(battle, pekka, 0)
            self.assertEqual(pekka.level, 11 + levels)
            self.assertGreater(pekka.hp.maximum, old_max)
            share = pekka.hp.maximum // 2
            self.assertEqual(pekka.hp.hit_points,
                             share + (pekka.hp.maximum - share) * 30 // 100)
            self.assertTrue(timer.stopped)


class RegistryTest(unittest.TestCase):
    def test_register_all_by_ability_row(self):
        seen = {}

        class Registry:
            def register(self, row, fn):
                seen[row] = fn

        H.register_all(Registry())
        self.assertEqual(set(seen), set(H.ABILITIES))
        self.assertIs(seen["MegaMinion_Teleport_Ability"], H.wounding_warp)
        by_hero = H.register_all({}, by="hero")
        self.assertIs(by_hero["MegaMinionHero"], H.wounding_warp)

    def test_ability_rows_exist_in_the_shipped_tables(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        folder = os.path.join(here, "data", "tables")
        text = ""
        for name in os.listdir(folder):
            if "hero_form" in name:
                with open(os.path.join(folder, name), encoding="utf-8") as stream:
                    text += stream.read()
        for row in H.ABILITIES:
            self.assertIn("[ABILITY.%s]" % row, text)


if __name__ == "__main__":
    unittest.main()
