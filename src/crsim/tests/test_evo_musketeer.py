"""Evolved Musketeer: 550 ms after deploy a 3-round snipe run takes enemies in her lane
(side clip 1250 + radius, 1500 for the held one) beyond 6000 + her radius, up to 30000, never
crown towers; the snipe entry deals 180% (392 at level 11). Rows:
data/tables/csv_logic__characters__musketeer_ev1.toml; crforge MusketeerSnipe.java."""

import unittest

from evo_test_support import evo_battle, spawn

from crsim.evolutions import musketeer as evo

X = 9000


def _scene():
    battle = evo_battle()
    musketeer = spawn(battle, 0, "Musketeer", X, 8000, level=11)
    battle.evolution.adopt(musketeer, evo.CARD)
    return battle, musketeer


def _tick(battle, unit, ms=50):
    battle.time_ms += ms
    return evo.on_tick(battle, unit, targeting_on=True)


class MusketeerEvoRulesTest(unittest.TestCase):
    def test_constants_and_damage(self):
        battle, musketeer = _scene()
        self.assertEqual((evo.CYCLES, evo.EVOLVED_ROW, evo.AMMO), (2, "Musketeer_EV1", 3))
        self.assertEqual(evo.normal_damage(musketeer), 217)
        self.assertEqual(evo.snipe_damage(musketeer), 391)

    def test_waits_550_ms(self):
        battle, musketeer = _scene()
        spawn(battle, 1, "Knight", X + 500, 20000, level=11)
        self.assertIsNone(_tick(battle, musketeer, 500))
        self.assertIsNotNone(_tick(battle, musketeer, 50))

    def test_candidate_filter(self):
        battle, musketeer = _scene()
        in_lane = spawn(battle, 1, "Knight", X + 1000, 20000, level=11)
        spawn(battle, 1, "Knight", X + 3000, 18000, level=11)   # beyond the side clip
        spawn(battle, 1, "Knight", X, 12000, level=11)           # inside the minimum range
        spawn(battle, 0, "Knight", X, 19000, level=11)           # own side
        found = evo.candidates(battle, musketeer)
        self.assertEqual([u.id for u in found if evo._across(musketeer, u, None)], [in_lane.id])
        # Crown towers never: side 1's princess towers stand at x 3500 / 14500, out of the lane
        # anyway; put the Musketeer under one to check the filter itself.
        musketeer.entity.x = 14500
        self.assertTrue(all(u.kind not in ("king", "princess")
                            for u in evo.candidates(battle, musketeer)))

    def test_side_clip_counts_the_target_radius(self):
        battle, musketeer = _scene()
        knight = spawn(battle, 1, "Knight", X + 1250 + 500 - 1, 20000, level=11)  # r 500
        self.assertIs(evo.look(battle, musketeer), knight)
        knight.entity.x = X + 1250 + 500
        evo._state(musketeer)["candidate"] = None
        self.assertIsNone(evo.look(battle, musketeer))

    def test_nearest_first(self):
        battle, musketeer = _scene()
        spawn(battle, 1, "Knight", X, 22000, level=11)
        near = spawn(battle, 1, "Knight", X, 16000, level=11)
        self.assertIs(evo.look(battle, musketeer), near)

    def test_three_rounds_then_normal(self):
        battle, musketeer = _scene()
        knight = spawn(battle, 1, "Knight", X, 20000, level=11)
        state = evo._state(musketeer)
        _tick(battle, musketeer, 550)
        shots = 0
        for _ in range(200):
            taken = _tick(battle, musketeer)
            if taken is not None:
                self.assertIs(taken, knight)
                self.assertEqual(state["index"], evo.SNIPE)
                self.assertEqual(evo.attack_range(musketeer), 30000)
                if battle.time_ms % 1000 == 0:  # one shot a hit speed
                    evo.on_attack(battle, musketeer, knight)
                    shots += 1
            if state["finished"]:
                break
        self.assertEqual(shots, 3)
        self.assertEqual(state["rounds"], 0)
        self.assertTrue(state["finished"])
        self.assertEqual(state["index"], evo.NORMAL)
        self.assertEqual(evo.attack_range(musketeer), 6000)

    def test_reference_in_row_reach_is_kept(self):
        battle, musketeer = _scene()
        spawn(battle, 1, "Knight", X, 20000, level=11)
        close = spawn(battle, 1, "Knight", X + 2000, 12000, level=11)
        musketeer.target.reference = close.view
        _tick(battle, musketeer, 550)
        self.assertIsNone(_tick(battle, musketeer))
        self.assertEqual(evo._state(musketeer)["index"], evo.NORMAL)

    def test_stun_and_targeting_off_take_nothing(self):
        battle, musketeer = _scene()
        spawn(battle, 1, "Knight", X, 20000, level=11)
        battle.time_ms += 550
        self.assertIsNone(evo.on_tick(battle, musketeer, targeting_on=False))
        musketeer.stun_until_ms = battle.time_ms + 1000
        self.assertIsNone(_tick(battle, musketeer))

    def test_held_target_leaving_is_forgotten(self):
        battle, musketeer = _scene()
        knight = spawn(battle, 1, "Knight", X, 20000, level=11)
        _tick(battle, musketeer, 550)
        _tick(battle, musketeer)
        self.assertIs(evo._state(musketeer)["held"], knight)
        evo.on_object_left(battle, musketeer, knight)
        self.assertIsNone(evo._state(musketeer)["held"])


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
