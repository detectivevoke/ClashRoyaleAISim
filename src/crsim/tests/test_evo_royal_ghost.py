"""Evolved Royal Ghost: the first hit after an invisibility summons two souldiers 2000 to
either side of the target (across the Ghost->target line) on the next tick, and an 81-damage
(level 11) ground blast of radius 1000 lands on the target point. Rows:
data/tables/csv_logic__characters__ghost_ev1.toml; crforge GhostEvo.java."""

import unittest

from evo_test_support import evo_battle, MID_X, hold, spawn

from crsim.card_data_all import CARDS as ALL_CARDS
from crsim import shared_tables
from crsim.evolutions import royal_ghost as evo

# The evolved rows are added to the shared generated tables at run time
# (crsim/shared_tables.install_row); leave them as this module found them.
setUpModule, tearDownModule = shared_tables.module_fixture()


class RoyalGhostEvoRulesTest(unittest.TestCase):
    def tearDown(self):
        evo.remove_summon_rows()

    def test_constants(self):
        self.assertEqual((evo.CYCLES, evo.EVOLVED_ROW), (2, "Ghost_EV1"))
        self.assertEqual(evo.SUMMON_DISTANCE, 2000)
        self.assertEqual(evo.DAMAGE_AREA_DELAY_MS, 200)

    def test_summon_points_straight_ahead(self):
        # Ghost below the target on the same column: the souldiers stand beside it on x.
        # crforge's "left" is point - (dy, dx) * 2000 / |d| with dy = ghost.y - point.y.
        left, right = evo.summon_points(9000, 10000, 9000, 12000)
        self.assertEqual(left, (11000, 12000))
        self.assertEqual(right, (7000, 12000))

    def test_summon_points_are_2000_from_the_point(self):
        left, right = evo.summon_points(9000, 10000, 10500, 12000)
        for x, y in (left, right):
            d2 = (x - 10500) ** 2 + (y - 12000) ** 2
            self.assertAlmostEqual(d2 ** 0.5, 2000, delta=3)

    def test_souldier_stats_level_11(self):
        self.assertEqual(evo.souldier_stats(11), (81, 81))

    def test_summon_rows_built_from_the_ghost(self):
        evo.ensure_summon_rows()
        row = ALL_CARDS["Ghost_EV1_Summon_Left"]
        self.assertEqual((row["hitpoints"], row["damage"], row["hit_speed"], row["load_time"],
                          row["deploy_time"], row["mass"]), (32, 32, 1800, 900, 800, 1))
        self.assertEqual(row["range"], ALL_CARDS["Ghost"]["range"])


class RoyalGhostEvoBattleTest(unittest.TestCase):
    def tearDown(self):
        evo.remove_summon_rows()

    def _scene(self):
        battle = evo_battle()
        ghost = spawn(battle, 0, "Ghost", MID_X, 13000, level=11)
        battle.evolution.adopt(ghost, evo.CARD)
        giant = spawn(battle, 1, "Giant", MID_X, 15000, level=11)
        hold(giant)
        return battle, ghost, giant

    def test_first_hit_after_invisibility_summons_two_and_blasts(self):
        battle, ghost, giant = self._scene()
        hits = []
        original = ghost.hit_queries.area_damage

        def record(*args):
            hits.append((battle.time_ms, giant.hp.hit_points))
            original(*args)

        ghost.hit_queries.area_damage = record
        for _ in range(200):
            battle.step()
            if hits:
                break
        self.assertTrue(hits, "the Ghost hit")
        hit_ms = hits[0][0]
        hp_after_hit = giant.hp.hit_points
        battle.step()  # the areas' run: summons on the tick after the hit
        made = evo._state(ghost)["made"]
        self.assertEqual(sorted(u.card for u in made), list(evo.SUMMON_ROWS))
        xs = sorted(u.entity.x for u in made)
        point_x = giant.entity.x
        self.assertEqual(xs, [point_x - 2000, point_x + 2000])
        for unit in made:
            self.assertEqual(unit.hp.hit_points, 81)
            self.assertEqual(unit.side, 0)
        # The blast: 200 ms countdown then the area's 150 ms hit offset.
        while battle.time_ms < hit_ms + evo.DAMAGE_AREA_DELAY_MS + evo.DAMAGE_AREA_HIT_OFFSET_MS:
            battle.step()
        battle.step()
        self.assertLessEqual(giant.hp.hit_points, hp_after_hit - 81)

    def test_second_hit_while_visible_does_not_summon(self):
        battle, ghost, giant = self._scene()
        count = []
        orig = ghost.hit_queries.area_damage

        def record(*args):
            count.append(battle.time_ms)
            orig(*args)

        ghost.hit_queries.area_damage = record
        for _ in range(200):
            battle.step()
            if len(count) >= 2:
                break
        self.assertGreaterEqual(len(count), 2)
        for _ in range(3):
            battle.step()
        self.assertEqual(len(evo._state(ghost)["made"]), 2)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
