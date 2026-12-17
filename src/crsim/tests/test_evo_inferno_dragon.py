"""Evolved Inferno Dragon: hits 1-4 / 5-9 / 10-49 / 50+ deal 35 / 120 / 422 / 844 at level 11,
the count kept across targets, reset after 7000 ms without an attack or by a stun. Rows:
data/tables/csv_logic__characters__inferno_dragon_ev1.toml; crforge BattleInfernoDragonEvoTest."""

import unittest

from evo_test_support import evo_battle, MID_X, hold, spawn

from crsim.evolutions import inferno_dragon as evo

HIT_TICKS = 400 // 50


def _dragon(battle):
    dragon = spawn(battle, 0, "InfernoDragon", MID_X, 12000, level=11)
    battle.evolution.adopt(dragon, evo.CARD)
    hold(dragon)  # the state machine is driven by hand here
    dragon.stun_until_ms = 0
    return dragon


def _beam(battle, dragon, hits):
    """Deals `hits` beam hits one hit speed apart; answers the damage of each."""
    dealt = []
    for _ in range(hits):
        dealt.append(evo.stage_damage(dragon))
        evo.on_attack(battle, dragon)
        for _ in range(HIT_TICKS):
            battle.time_ms += 50
            evo.on_tick(battle, dragon)
    return dealt


class InfernoDragonEvoTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual((evo.CYCLES, evo.EVOLVED_ROW), (2, "InfernoDragon_EV1"))

    def test_stage_damage_level_11(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        self.assertEqual([evo.stage_damage(dragon, i) for i in range(4)], [35, 120, 422, 844])

    def test_hits_step_through_the_stages(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        dealt = _beam(battle, dragon, 52)
        self.assertEqual(dealt[:4], [35] * 4)
        self.assertEqual(dealt[4:9], [120] * 5)
        self.assertEqual(dealt[9:49], [422] * 40)
        self.assertEqual(dealt[49:], [844] * 3)
        self.assertEqual(evo._state(dragon)["count"], 50)  # capped

    def test_count_kept_across_a_retarget(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        _beam(battle, dragon, 12)
        # A new target: nothing in the evolved rules restarts the count.
        dealt = _beam(battle, dragon, 1)
        self.assertEqual(dealt, [422])

    def test_decays_after_7000_ms_without_an_attack(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        _beam(battle, dragon, 12)
        state = evo._state(dragon)
        # The last hit reset the counter to 7000 and _beam already ran HIT_TICKS ticks.
        remaining = 7000 // 50 - HIT_TICKS
        for _ in range(remaining - 1):
            battle.time_ms += 50
            evo.on_tick(battle, dragon)
        self.assertEqual(state["count"], 12)
        battle.time_ms += 50
        evo.on_tick(battle, dragon)
        self.assertEqual(state["count"], 0)
        battle.time_ms += 50
        evo.on_tick(battle, dragon)
        self.assertEqual(evo.stage_damage(dragon), 35)

    def test_low_count_never_decays(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        _beam(battle, dragon, 3)
        for _ in range(400):
            battle.time_ms += 50
            evo.on_tick(battle, dragon)
        self.assertEqual(evo._state(dragon)["count"], 3)

    def test_stun_resets_the_count(self):
        battle = evo_battle()
        dragon = _dragon(battle)
        _beam(battle, dragon, 20)
        dragon.stun_until_ms = battle.time_ms + 500
        evo.on_tick(battle, dragon)
        self.assertEqual(evo._state(dragon)["count"], 0)

    def test_real_battle_counts_landed_beam_hits(self):
        battle = evo_battle()
        dragon = spawn(battle, 0, "InfernoDragon", MID_X, 12000, level=11)
        battle.evolution.adopt(dragon, evo.CARD)
        golem = spawn(battle, 1, "Golem", MID_X, 14500, level=11)
        hold(golem)
        hits = []
        # The battle calls the module's on_attack itself; count the attack actions.
        attack = dragon.hit_queries.run_attack_action

        def counted(target):
            hits.append(battle.time_ms)
            attack(target)

        dragon.hit_queries.run_attack_action = counted
        for _ in range(200):
            battle.step()
        self.assertGreaterEqual(len(hits), 10)
        self.assertEqual(evo._state(dragon)["count"], min(50, len(hits)))
        self.assertEqual(evo._state(dragon)["index"], evo.stage_of(len(hits)))


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
