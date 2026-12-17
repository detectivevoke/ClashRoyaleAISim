# Tests pinned to crforge's own expectations:
#   core/src/test/java/org/crforge/core/pathfinding/combat/DamageApplicationTest.java
#   core/src/test/java/org/crforge/core/pathfinding/combat/AreaDamageTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/DirectHitTest.java
#   core/src/test/java/org/crforge/core/pathfinding/target/HitApplicationTest.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.combat import (
    NO_CHARGE, Area, AreaDamage, AreaQueries, DamageApplication, DamageQueries, DirectHit,
    HitApplication, HitQueries, crown_tower_damage,
)
from crsim.entity import GridEntity
from crsim.hit_points import HitPoints
from crsim.targeting import TargetView, TargetingState
from crsim.targeting_config import TargetingConfig


def damage(hit_points, amount, queries=DamageQueries()):
    return DamageApplication.damage(hit_points, amount, 0, 0, 0, queries)


class DamageApplicationTest(unittest.TestCase):
    def setUp(self):
        self.hp = HitPoints(1000)

    def test_a_hit_lowers_the_hit_points(self):
        result = damage(self.hp, 202)
        self.assertEqual((result.landed, result.applied, result.died), (True, 202, False))
        self.assertEqual(self.hp.hit_points, 798)
        self.assertTrue(self.hp.alive())

    def test_a_killing_hit_clamps_to_zero(self):
        damage(self.hp, 900)
        result = DamageApplication.damage(self.hp, 500, 0, 0, -1000, DamageQueries())
        self.assertTrue(result.died)
        self.assertEqual(result.applied, 100)
        self.assertEqual(self.hp.hit_points, 0)
        self.assertFalse(self.hp.alive())
        self.assertNotEqual(self.hp.last_hit_heading, 0)

    def test_an_exact_killing_hit(self):
        result = damage(self.hp, 1000)
        self.assertEqual((result.landed, result.applied, result.died), (True, 1000, True))
        self.assertEqual(self.hp.hit_points, 0)

    def test_a_shield_takes_the_damage_first(self):
        self.hp.shield = 300
        self.assertEqual(damage(self.hp, 200).applied, 200)
        self.assertEqual(self.hp.shield, 100)
        self.assertEqual(self.hp.hit_points, 1000)
        self.assertEqual(damage(self.hp, 400).applied, 100)
        self.assertEqual(self.hp.shield, 0)
        self.assertEqual(self.hp.hit_points, 1000)

    def test_damage_below_one_lands_nothing(self):
        self.assertFalse(damage(self.hp, 0).landed)
        self.assertFalse(damage(self.hp, -5).landed)
        self.assertEqual(self.hp.hit_points, 1000)

    def test_guarded_targets_take_nothing(self):
        class Forbidden(DamageQueries):
            def damage_forbidden(self):
                return True

        class Immune(DamageQueries):
            def immune(self):
                return True

        class Untouchable(DamageQueries):
            def untouchable(self):
                return True

        for queries in (Forbidden(), Immune(), Untouchable()):
            self.assertFalse(DamageApplication.damage(self.hp, 202, 0, 0, 0, queries).landed)
        self.assertEqual(self.hp.hit_points, 1000)

    def test_a_held_and_an_ended_battle_stop_the_damage(self):
        class Held(DamageQueries):
            def damage_held(self):
                return True

        class Ended(DamageQueries):
            def battle_ended(self):
                return True

        self.assertFalse(DamageApplication.damage(self.hp, 202, 0, 0, 0, Held()).landed)
        result = DamageApplication.damage(self.hp, 202, 0, 0, 0, Ended())
        self.assertFalse(result.landed)
        self.assertTrue(result.accepted)
        self.assertEqual(self.hp.hit_points, 1000)

    def test_a_deduped_source_lands_once(self):
        class AtTick(DamageQueries):
            def battle_tick(self):
                return 7

        class Later(DamageQueries):
            def battle_tick(self):
                return 9

        self.assertTrue(DamageApplication.damage(self.hp, 202, 42, 0, 0, AtTick()).landed)
        self.assertEqual(self.hp.dedupe_ids, [42])
        self.assertEqual(self.hp.dedupe_tick(42), 7)
        self.assertFalse(DamageApplication.damage(self.hp, 202, 42, 0, 0, Later()).landed)
        self.assertEqual(self.hp.hit_points, 798)
        self.assertEqual(self.hp.dedupe_tick(42), 9)

    def test_the_attackers_percentages_scale(self):
        class Halved(DamageQueries):
            def attacker_damage_percent(self):
                return 50

            def attacker_crown_tower_percent(self):
                return 30

        class AgainstCrown(Halved):
            def crown_tower_target(self):
                return True

        self.assertEqual(DamageApplication.damage(self.hp, 201, 0, 0, 0, Halved()).applied, 100)
        self.assertEqual(
            DamageApplication.damage(HitPoints(1000), 201, 0, 0, 0, AgainstCrown()).applied, 30)

    def test_the_damage_is_floored_at_one(self):
        class NoDamage(DamageQueries):
            def modify_damage(self, damage):
                return 0

        self.assertEqual(damage(self.hp, 202, NoDamage()).applied, 1)
        self.assertEqual(self.hp.hit_points, 999)

    def test_a_targets_buffs_may_add_damage(self):
        class Extra(DamageQueries):
            def extra_damage(self):
                return 50

        self.assertEqual(damage(self.hp, 202, Extra()).applied, 252)

    def test_an_already_dead_object_loses_nothing(self):
        damage(self.hp, 1000)
        result = damage(self.hp, 202)
        self.assertTrue(result.landed)
        self.assertEqual(result.applied, 0)
        self.assertEqual(self.hp.hit_points, 0)

    def test_the_hit_is_counted_before_the_subtraction(self):
        counted = []

        def counting(held=False, untouchable=False):
            class C(DamageQueries):
                def hit_counted(self):
                    counted.append(hp.hit_points)

                def damage_held(self):
                    return held

                def untouchable(self):
                    return untouchable
            return C()

        hp = self.hp
        DamageApplication.damage(hp, 100, 7, 0, 0, counting())
        self.assertEqual(counted, [1000])
        DamageApplication.damage(hp, 100, 7, 0, 0, counting())
        DamageApplication.damage(hp, 100, 0, 0, 0, counting(held=True))
        DamageApplication.damage(hp, 100, 0, 0, 0, counting(untouchable=True))
        self.assertEqual(counted, [1000])
        DamageApplication.over_time(hp, 50, counting())
        DamageApplication.typed_hit(hp, 50, 9, 0, 0, counting())
        DamageApplication.kamikaze_drain(hp, 50, counting())
        DamageApplication.kill(hp, counting())
        self.assertEqual(counted, [1000, 900, 850, 800, 750])


class DirectHitTest(unittest.TestCase):
    def setUp(self):
        owner = GridEntity()
        owner.name = "owner"
        owner.x = 1000
        owner.y = 1000
        self.t = TargetingState()
        self.t.owner = owner
        self.t.config = TargetingConfig.for_unit(1200, 5500, 500, 1200, 700, True, False)
        self.t.last_reference_x = 1000
        self.t.last_reference_y = 3000
        entity = GridEntity()
        entity.name = "target"
        entity.x = 1000
        entity.y = 3000
        self.target = TargetView(entity, TargetingConfig.for_unit(0, 0, 0, 0, 0, True, True))
        self.dealt = []
        self.order = []
        self.counter = [0]

        class Queries(HitQueries):
            def damage(self):
                return 202

            def next_hit_id(self):
                self_outer.counter[0] += 1
                return self_outer.counter[0]

            def deal_damage(self, hit, damage, hit_id, direction_x, direction_y):
                self_outer.dealt.append("%d %d %d %d" % (damage, hit_id, direction_x, direction_y))
                self_outer.order.append("damage")

            def step_pushback(self, pushed):
                self_outer.order.append("pushback")

            def direct_hit_dealt(self):
                self_outer.order.append("dealt")

        self_outer = self
        self.queries = Queries()

    def resolve(self, damage=202, missed=False, target=True):
        DirectHit.resolve(self.t, self.target if target else None, damage, missed, self.queries)

    def test_an_ordinary_target_takes_the_plain_damage(self):
        self.resolve()
        self.assertEqual(self.dealt, ["202 1 0 2000"])

    def test_the_step_pushback_comes_before_the_damage(self):
        self.resolve()
        self.assertEqual(self.order, ["pushback", "damage", "dealt"])

    def test_a_crown_tower_takes_the_crown_tower_damage(self):
        self.t.config = self.t.config.copy(crown_tower_damage_percent=-70)
        self.target.crown_tower_target = True
        self.resolve()
        self.assertEqual(self.dealt, ["61 1 0 2000"])

    def test_an_ordinary_target_ignores_the_crown_tower_percentage(self):
        self.t.config = self.t.config.copy(crown_tower_damage_percent=-70)
        self.resolve()
        self.assertEqual(self.dealt, ["202 1 0 2000"])

    def test_a_cancelled_hit_counts_an_id_and_touches_nothing(self):
        self.resolve(missed=True)
        self.resolve(target=False)
        self.assertEqual(self.dealt, [])
        self.assertEqual(self.counter[0], 2)

    def test_the_crown_tower_rule_rounds_up(self):
        self.assertEqual(crown_tower_damage(0, 202), 202)
        self.assertEqual(crown_tower_damage(-70, 202), 61)
        self.assertEqual(crown_tower_damage(-100, 202), 0)
        self.assertEqual(crown_tower_damage(-250, 202), 0)

    # Engine patch proposal "crown-share-raise" (red-damage report): crforge's
    # DirectHit.crownTowerDamage is max(percent, -100) + 100 for EVERY sign, and
    # its own DirectHitTest pins crownTowerDamage(50, 202) == 303 "a raise is
    # allowed too" (core/src/test/.../pathfinding/target/DirectHitTest.java:129
    # @ 1f4243c4).  combat.crown_tower_damage reads a positive percent as an
    # absolute share since 52aaee9/9a93e55 and answered 101; the proposal
    # landed (engine-dash), so the marker is gone.
    def test_a_positive_percent_is_a_raise_as_in_crforge(self):
        self.assertEqual(crown_tower_damage(50, 202), 303)
        self.assertEqual(crown_tower_damage(100, 334), 668)


class HitApplicationTest(unittest.TestCase):
    def setUp(self):
        owner = GridEntity()
        owner.name = "owner"
        self.t = TargetingState()
        self.t.owner = owner
        self.t.config = TargetingConfig.for_unit(1200, 5500, 500, 1200, 700, True, False)
        self.t.load_timer_ms = 150
        self.target = self.target_at(2000)
        self.t.reference = self.target
        self.t.last_reference_y = 2000

        outer = self

        class RecordingQueries(HitQueries):
            def __init__(self):
                self.dealt = []
                self.order = []
                self.buffed = []
                self.allowed = 0
                self.forbidden = False
                self.hit_counter = 0
                self.charge = NO_CHARGE
                self.resets = 0

            def hit_allowed(self):
                self.allowed += 1

            def damage(self):
                return 202

            def charged_damage(self):
                return 783

            def charge_progress(self):
                return self.charge

            def reset_charge(self):
                self.resets += 1

            def attack_forbidden(self):
                return self.forbidden

            def next_hit_id(self):
                self.hit_counter += 1
                return self.hit_counter

            def deal_damage(self, hit, damage, hit_id, direction_x, direction_y):
                self.order.append("damage")
                self.dealt.append("%s %d %d %d %d" % (hit.name(), damage, hit_id,
                                                       direction_x, direction_y))

            def buff_on_damage(self, hit):
                self.buffed.append("none" if hit is None else hit.name())
                self.order.append("buff")

            def launch_projectiles(self, t, hit, sequence_index, special):
                self.order.append("launch")

            def run_attack_action(self, hit):
                self.order.append("attack action on " + ("none" if hit is None else hit.name()))

        self.queries = RecordingQueries()

    @staticmethod
    def target_at(y):
        entity = GridEntity()
        entity.name = "target"
        entity.y = y
        return TargetView(entity, TargetingConfig.for_unit(0, 0, 0, 0, 0, True, True))

    def apply(self, target=None):
        return HitApplication.apply(self.t, self.target if target is None else target,
                                    self.queries)

    def test_a_hit_is_recorded_and_lands(self):
        nothing = self.apply()
        self.assertFalse(nothing)
        self.assertTrue(self.t.hit_started)
        self.assertEqual(self.t.load_timer_ms, 700)
        self.assertEqual(self.t.special_charge_timer_ms, 1)
        self.assertEqual(self.t.attack_block_timer_ms, 0)
        self.assertFalse(self.t.special_load_pending)
        self.assertEqual(self.queries.dealt, ["target 202 1 0 2000"])

    def test_a_loaded_special_hit_clears_the_charge(self):
        self.t.special_load_pending = True
        self.t.special_charge_timer_ms = 3
        close = self.target_at(0)
        self.apply(close)
        self.assertEqual(self.t.special_charge_timer_ms, 0)
        self.assertFalse(self.t.special_load_pending)
        self.assertEqual(len(self.queries.dealt), 1)

    def test_a_stop_time_blocks_the_next_attack(self):
        self.t.config = self.t.config.copy(stop_time_after_attack=300)
        self.apply()
        self.assertEqual(self.t.attack_block_timer_ms, 300)

    def test_a_charging_unit_does_not_count_hits(self):
        self.t.config = self.t.config.copy(special_charge_time=2000)
        self.t.special_charge_timer_ms = 400
        self.apply()
        self.assertEqual(self.t.special_charge_timer_ms, 400)

    def test_a_target_too_far_away_is_missed(self):
        self.assertTrue(self.apply(self.target_at(3300)))
        self.assertEqual(self.queries.dealt, [])
        self.assertTrue(self.t.hit_started)
        self.assertEqual(self.t.load_timer_ms, 700)

    def test_the_buff_on_damage_follows_a_landed_direct_hit(self):
        self.apply()
        self.assertEqual(self.queries.buffed, ["target"])
        self.queries.buffed.clear()
        self.apply(self.target_at(3300))
        self.assertEqual(self.queries.buffed, [])
        self.t.config = self.t.config.copy(has_projectile=True)
        self.apply()
        self.assertEqual(self.queries.buffed, [])

    def test_the_attack_action_follows_every_hit_not_cancelled(self):
        self.apply()
        self.assertEqual(self.queries.order, ["damage", "buff", "attack action on target"])
        self.queries.order.clear()
        self.apply(self.target_at(3300))
        self.assertEqual(self.queries.order, [])
        self.queries.order.clear()
        HitApplication.apply(self.t, None, self.queries)
        self.assertEqual(self.queries.order, ["buff", "attack action on none"])
        self.t.config = self.t.config.copy(has_projectile=True)
        self.queries.order.clear()
        self.apply()
        self.assertEqual(self.queries.order, ["launch", "attack action on target"])

    def test_only_a_hit_not_cancelled_is_let_through(self):
        self.apply()
        self.assertEqual(self.queries.allowed, 1)
        self.apply(self.target_at(3300))
        self.assertEqual(self.queries.allowed, 1)
        HitApplication.apply(self.t, None, self.queries)
        self.assertEqual(self.queries.allowed, 2)
        self.t.config = self.t.config.copy(is_building=True)
        self.apply(self.target_at(30000))
        self.assertEqual(self.queries.allowed, 3)


class AreaDamageTest(unittest.TestCase):
    def test_an_area_damages_the_entities_in_its_circle(self):
        owner = TargetingState()
        owner.owner = GridEntity()
        owner.owner.x = 0
        owner.owner.y = 0
        owner.owner.side = 0
        owner.config = TargetingConfig.for_unit(0, 0, 100, 0, 0, True, True)

        entities = []
        for i, (x, y, side) in enumerate([(0, 0, 0), (500, 0, 1), (5000, 0, 1)]):
            e = GridEntity()
            e.id = i + 1
            e.name = "e%d" % i
            e.x = x
            e.y = y
            e.side = side
            e.collision_radius = 100
            e.targetable = 1
            entities.append(TargetView(e, TargetingConfig.for_unit(0, 0, 100, 0, 0, True, True)))
        area = Area(0, 0, 1000, 100, 100, 7, 0, False, True, True, False)

        class Queries(AreaQueries):
            def __init__(self):
                self.damaged = []

            def damage(self, victim, damage, hit_id):
                self.damaged.append((victim.id(), damage, hit_id))

            def push(self, victim, x, y, distance):
                return False

        queries = Queries()
        result = AreaDamage.damage(owner, entities, area, queries)
        self.assertEqual(result.victims, [entities[1]])
        self.assertEqual(queries.damaged, [(2, 100, 7)])

    def test_split_shares_the_damage_rounded_up(self):
        owner = TargetingState()
        owner.owner = GridEntity()
        owner.owner.side = 0
        owner.config = TargetingConfig.for_unit(0, 0, 100, 0, 0, True, True)
        entities = []
        for i in range(3):
            e = GridEntity()
            e.id = i + 1
            e.side = 1
            e.x = 0
            e.y = 0
            e.collision_radius = 100
            e.targetable = 1
            entities.append(TargetView(e, TargetingConfig.for_unit(0, 0, 100, 0, 0, True, True)))
        area = Area(0, 0, 1000, 100, 100, 7, 0, False, True, True, True)

        class Queries(AreaQueries):
            def __init__(self):
                self.damaged = []

            def damage(self, victim, damage, hit_id):
                self.damaged.append(damage)

            def push(self, victim, x, y, distance):
                return False

        queries = Queries()
        AreaDamage.damage(owner, entities, area, queries)
        self.assertEqual(queries.damaged, [34, 34, 34])


if __name__ == "__main__":
    unittest.main()
