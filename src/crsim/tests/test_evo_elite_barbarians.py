"""Evo Elite Barbarians (AngryBarbarians_EV1): spear, reload and rage trail.

The engine hooks are not in battle.py yet;
a test-local Battle subclass installs them. Numbers are level 11 from the
shipped 16.635.8 rows (crsim/evolutions/elite_barbarians.py has the sources).

Geometry: target_in_range measures centre distance against reach plus both
collision radii (500 + 500 here), so "beyond 3000" is a centre distance over
4000 and "within 5000" one up to 6000.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import TICK_MS, Battle, Unit
from crsim import shared_tables
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.evolutions import elite_barbarians as eb

# The evolved rows are added to the shared generated tables at run time
# (crsim/shared_tables.install_row); leave them as this module found them.
setUpModule, tearDownModule = shared_tables.module_fixture()

FREEZE_MS = 200000


def new_battle():
    return evo_battle(decks=(("EliteBarbarians",) * 8, ("Knight",) * 8))


def knight(battle, side, x, y, frozen=True):
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, "Knight", deploy_ms=0,
                wait_ms=FREEZE_MS if frozen else 0)
    battle._register(unit)
    return unit


def hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def spears(battle):
    return [p for p in battle.projectiles if p.name == eb.SPEAR]


def rage_areas(battle):
    return [z for z in battle.zones if z.card == eb.RAGE_AREA_CARD]


def drops_until(battle, unit, ticks, stop_dead=True):
    out = []
    last = hp(unit)
    for _ in range(ticks):
        battle.step()
        now = hp(unit)
        if now != last:
            out.append((battle.time_ms - TICK_MS, last - now))
        last = now
        if stop_dead and unit.dead:
            break
    return out


class ShippedNumbersTest(unittest.TestCase):
    def test_the_rows_publish_the_real_game_numbers(self):
        n = eb.shipped()
        self.assertEqual(eb.CYCLES, 1)
        self.assertEqual(n["bodies"], ("AngryBarbarian_EV1", "AngryBarbarian_EV1_2"))
        self.assertEqual(n["offsets_x"], (-700, 700))
        self.assertEqual(n["load_times"], (850, 900))
        self.assertEqual(n["min_range"], 3000)
        self.assertEqual(n["custom_range"], 4500)
        self.assertEqual((n["spear_damage_base"], n["spear_speed"]), (86, 600))
        self.assertEqual((n["reload_ms"], n["reload_start_ms"]), (5000, 5000))
        self.assertTrue(n["reload_follows_hit_speed"])
        self.assertEqual((n["trail_first_ms"], n["trail_interval_ms"]), (200, 160))
        self.assertEqual((n["rage_radius"], n["rage_life_ms"]), (1000, 2000))

    def test_the_bodies_have_the_base_stats_and_their_own_load_times(self):
        battle = new_battle()
        bodies = eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        self.assertEqual([u.row for u in bodies], list(eb.EVOLVED_ROWS))
        self.assertEqual([u.card for u in bodies], ["AngryBarbarian"] * 2)
        self.assertEqual([u.hp.hit_points for u in bodies], [1341, 1341])
        self.assertEqual([u.damage for u in bodies], [384, 384])
        self.assertEqual([u.config.load_time for u in bodies], [850, 900])
        self.assertEqual([u.entity.x for u in bodies], [8300, 9700])
        top = eb.spawn_bodies(battle, 1, 9000, 23000, deploy_ms=0)
        self.assertEqual([u.entity.x for u in top], [9700, 8300])
        self.assertTrue(all(eb.spear_state(battle, u).loaded for u in bodies + top))


class SpearTest(unittest.TestCase):
    def test_eb1_a_target_beyond_3000_takes_a_220_spear_from_each_body(self):
        battle = new_battle()
        enemy = knight(battle, 1, 9000, 14000)
        eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        drops = drops_until(battle, enemy, 200)
        self.assertEqual([d for _, d in drops[:2]], [220, 220])
        self.assertTrue(all(d == 384 for _, d in drops[2:-1]))

    def test_eb4_a_target_within_3000_is_hit_in_melee_for_384(self):
        battle = new_battle()
        # Out of both side-0 princess towers' reach (9000 from (3500|14500, 6500)).
        enemy = knight(battle, 1, 9000, 14500)
        bodies = eb.spawn_bodies(battle, 0, 9000, 11000, deploy_ms=0)
        # Centre distance about 3570 (inside 3000 + both radii): never ranged.
        drops = drops_until(battle, enemy, 200)
        self.assertTrue(drops)
        self.assertEqual({d for _, d in drops[:-1]}, {384})
        self.assertTrue(all(eb.spear_state(battle, u).loaded for u in bodies))

    def _reload_times(self, lay_rage=True):
        battle = new_battle()
        knight(battle, 1, 9000, 14000)
        bodies = eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        if not lay_rage:
            # The thrower walks into its own trail, and the Rage there shortens
            # the reload; without the areas the plain 5000 ms shows.
            original = eb._lay_rage
            eb._lay_rage = lambda *args: None
            self.addCleanup(setattr, eb, "_lay_rage", original)
        thrown = {}
        reloaded = {}
        launches = []
        seen = set()
        for _ in range(200):
            battle.step()
            now = battle.time_ms - TICK_MS
            for spear in spears(battle):
                if id(spear) not in seen:
                    seen.add(id(spear))
                    launches.append(now)
            for unit in bodies:
                state = eb.spear_state(battle, unit)
                if not state.loaded and unit.id not in thrown:
                    thrown[unit.id] = now
                if state.loaded and unit.id in thrown and unit.id not in reloaded:
                    reloaded[unit.id] = now
        # One spear each, then none until a body has reloaded (it may then throw
        # at the next target, here a tower).
        self.assertEqual(len([t for t in launches if t < min(reloaded.values())]), 2)
        return [reloaded[u.id] - thrown[u.id] for u in bodies]

    def test_eb2_no_second_spear_until_the_5000_ms_reload(self):
        # Counter 5000, minus 50 a step, fires on the step it reaches 0.
        self.assertEqual(self._reload_times(lay_rage=False), [5000, 5000])

    def test_the_own_rage_trail_shortens_the_thrower_s_reload(self):
        times = self._reload_times()
        self.assertTrue(all(3850 <= t < 5000 for t in times), times)

    def test_rage_shortens_the_reload(self):
        battle = new_battle()
        knight(battle, 1, 9000, 14000)
        bodies = eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        unit = bodies[1]
        thrown = reloaded = None
        for _ in range(200):
            unit.apply_status("Rage", battle.time_ms + 1000, 1.3, 1.3)
            battle.step()
            now = battle.time_ms - TICK_MS
            state = eb.spear_state(battle, unit)
            if not state.loaded and thrown is None:
                thrown = now
            if state.loaded and thrown is not None:
                reloaded = now
                break
        # 130% rate: 65 off the counter a step, ceil(5000 / 65) = 77 steps.
        self.assertEqual(reloaded - thrown, 77 * TICK_MS)

    def test_the_thrower_returns_to_melee_after_the_spear(self):
        battle = new_battle()
        knight(battle, 1, 9000, 14000)
        bodies = eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        ranged_seen = False
        for _ in range(30):
            battle.step()
            ranged_seen |= any(eb.spear_state(battle, u).ranged for u in bodies)
        self.assertTrue(ranged_seen)
        for unit in bodies:
            state = eb.spear_state(battle, unit)
            self.assertFalse(state.ranged)
            self.assertIsNone(unit.projectile)
            self.assertEqual(unit.target.config.range, state.melee_cfg.range)


class RageTrailTest(unittest.TestCase):
    def test_each_spear_lays_its_trail_and_one_area_where_it_lands(self):
        battle = new_battle()
        knight(battle, 1, 9000, 14000)
        eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        made = {}
        for _ in range(30):
            battle.step()
            for zone in rage_areas(battle):
                made.setdefault(id(zone), (battle.time_ms - TICK_MS, zone.x, zone.y, zone))
        # Each spear flies 350 ms here: one trail area 200 ms after the throw
        # (the next is due at 360 ms, after it has landed) and one at the impact.
        self.assertEqual(len(made), 4)
        for born, _, _, zone in made.values():
            self.assertEqual(zone.radius, 1000)
            self.assertEqual(zone.until_ms - born, 2000)
            self.assertEqual(zone.side, 0)

    def test_eb3_a_friend_on_the_spear_s_landing_point_is_raged_until_the_area_ends(self):
        battle = new_battle()
        enemy = knight(battle, 1, 9000, 14000)
        friend = knight(battle, 0, 9000, 13200)
        eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0)
        raged_at = None
        for _ in range(30):
            battle.step()
            if raged_at is None and "Rage" in friend.status_buffs:
                raged_at = battle.time_ms - TICK_MS
        self.assertIsNotNone(raged_at)
        self.assertAlmostEqual(friend.attack_multiplier(), 1.30)
        self.assertNotIn("Rage", enemy.status_buffs)
        last_area_end = max(z.until_ms for z in rage_areas(battle))
        while battle.time_ms <= last_area_end:
            battle.step()
        battle.step()
        self.assertEqual(friend.attack_multiplier(), 1.0)   # also drops lapsed buffs
        self.assertNotIn("Rage", friend.status_buffs)


class RangeCheckTest(unittest.TestCase):
    def test_target_in_range_adds_both_collision_radii(self):
        battle = new_battle()
        enemy = knight(battle, 1, 9000, 13000)
        body = eb.spawn_bodies(battle, 0, 9000, 9000, deploy_ms=0, wait_ms=FREEZE_MS)[0]
        body.entity.x = 9000
        body.target.reference = enemy.view
        self.assertTrue(eb.target_in_range(body, 3000))    # 4000 <= 3000 + 1000
        enemy.entity.y = 13001
        self.assertFalse(eb.target_in_range(body, 3000))
        self.assertTrue(eb.target_in_range(body, 5000))
        enemy.entity.y = 15001
        self.assertFalse(eb.target_in_range(body, 5000))
        body.target.reference = None
        self.assertFalse(eb.target_in_range(body, 5000))


class RegisterTest(unittest.TestCase):
    def test_register_names_the_card_rows_and_hooks(self):
        calls = []

        class Registry:
            def register(self, card, **info):
                calls.append((card, info))

        eb.register(Registry())
        card, info = calls[0]
        self.assertEqual(card, "AngryBarbarians")
        self.assertEqual(info["evolved_rows"], ("AngryBarbarian_EV1", "AngryBarbarian_EV1_2"))
        self.assertEqual(info["cycles"], 1)
        self.assertIs(info["on_attack"], eb.on_attack)
        self.assertIs(info["on_projectile_impact"], eb.on_projectile_impact)


if __name__ == "__main__":
    unittest.main()
