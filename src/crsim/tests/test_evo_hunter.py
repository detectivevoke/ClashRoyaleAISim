# Evolved Hunter (evo-g): the net on its own cooldown, the 3 s snare and the
# pull of an air troop to the ground, against the shipped 16.635.8 rows.
#
# Rows (src/crsim/data/tables/csv_logic__characters__hunter_ev1.toml):
#   Hunter_EV1_net_attack  ActionHunterNetAttack: InitialCooldown 1000,
#                          Cooldown 5000, Range 4000, TrapCastTime 200,
#                          ProjectileStartExtraRadius 200
#   Hunter_EV1_bear_trap_projectile  speed 600, homing, no damage
#   Hunter_EV1_apply_net   AirToGround (200 / 3000) + snare -100 for 3000 ms
#
# The battle is a test-local subclass installing the tick hook proposed in
# the development notes.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.tests.evo_test_support import evo_battle  # noqa: E402
from crsim.card_data_all import CARDS, PROJECTILES
from crsim.evolutions import hunter as evo


def _spawn(battle, side, card, x, y, **kwargs):
    before = len(battle.units)
    battle._spawn(side, card, x, y, **kwargs)
    return battle.units[before]


def _stand(battle, side, card, x, y):
    return _spawn(battle, side, card, x, y, deploy_ms=0, wait_ms=200000)


class FakeRegistry:
    def __init__(self):
        self.entries = {}

    def register(self, card, **hooks):
        self.entries[card] = hooks


def _timeline(battle, hunter, ticks):
    """(cast start ms, cast target, shot ms, net hit ms) of each net."""
    events = []
    shots = 0
    for _ in range(ticks):
        now = battle.time_ms
        battle.step()
        run = hunter.evo_hunter
        if run.cast_ms == evo.CAST_MS:
            events.append(["cast", now, run.target])
        if len(run.shots) != shots:
            shots = len(run.shots)
            events.append(["shot", now, run.shots[-1]])
    return events


class EvoHunterTest(unittest.TestCase):
    def test_rows(self):
        net = PROJECTILES["Hunter_EV1_bear_trap_projectile"]
        self.assertEqual(net["speed"], 600)
        self.assertTrue(net["homing"])
        self.assertNotIn("damage", net)
        base = CARDS["Hunter"]
        self.assertEqual((base["hitpoints"], base["range"], base["multiple_projectiles"]),
                         (346, 4000, 10))
        self.assertEqual(evo.CYCLES, 2)  # spells_evolved Hunter_EV1 DarkElixirCost
        self.assertEqual((evo.INITIAL_COOLDOWN_MS, evo.COOLDOWN_MS, evo.RANGE, evo.CAST_MS,
                          evo.SNARE_MS), (1000, 5000, 4000, 200, 3000))

    def test_net_cycle_snares_the_nearest_troop(self):
        battle = evo_battle()
        hunter = _spawn(battle, 0, "Hunter", 9000, 10000)
        battle.evolution.adopt(hunter, evo.CARD)
        # The near troop is a Golem: since the Hunter fires his ten-bullet volley
        # (special_attacks.py) a Knight dies to it before the second cast, which then
        # rightly takes the far Knight as the nearest troop left.
        near = _stand(battle, 1, "Golem", 10500, 13000)
        far = _stand(battle, 1, "Knight", 9000, 14300)
        events = _timeline(battle, hunter, 160)
        casts = [e for e in events if e[0] == "cast"]
        shots = [e for e in events if e[0] == "shot"]
        # The initial cooldown runs through the 1000 ms deploy: no cast before it.
        self.assertGreaterEqual(casts[0][1], 1000)
        # The nearest troop is taken, the farther one is left alone.
        self.assertIs(casts[0][2], near)
        # The cast lasts 200 ms, then the net leaves.
        self.assertEqual(shots[0][1], casts[0][1] + 200)
        self.assertIsNotNone(shots[0][2].hit_ms)
        # The snare is a 3000 ms -100 buff from the last net's hit on it.
        last_on_near = [s[2] for s in shots if s[2].target is near and s[2].hit_ms][-1]
        self.assertEqual(near.stun_until_ms, last_on_near.hit_ms + 3000)
        # The cooldown of 5000 ms from the shot, emptied by its last step, then a
        # new cast on the next step.
        self.assertEqual(casts[1][1], shots[0][1] + 5050)
        self.assertEqual(far.stun_until_ms, 0)

    def test_net_hit_sets_a_3000_ms_snare(self):
        battle = evo_battle()
        knight = _stand(battle, 1, "Knight", 9000, 14000)
        battle.step()
        evo.apply_net(battle, knight)
        self.assertEqual(knight.stun_until_ms, battle.time_ms + 3000)
        self.assertIsNone(getattr(knight, "evo_hunter_grounded", None))

    def test_air_unit_is_pulled_down_for_2600_ms(self):
        battle = evo_battle()
        minion = _stand(battle, 1, "Minions", 9000, 14000)
        self.assertTrue(minion.entity.air)
        flying = minion.entity.z
        start = battle.time_ms
        evo.apply_net(battle, minion)
        states = {}
        for _ in range(70):
            battle.step()
            states[battle.time_ms - 50 - start] = (minion.entity.air, minion.entity.z)
        # The grounding was made on the net's tick: its first update is the next.
        self.assertEqual(states[50], (True, flying * 150 // 200))
        self.assertEqual(states[200], (False, 0))
        self.assertEqual(states[2750], (False, 0))
        self.assertEqual(states[2800][0], True)
        self.assertEqual(states[3000], (True, flying))
        self.assertEqual(minion.stun_until_ms, start + 3000)

    def test_a_stun_holds_the_net_cooldown(self):
        battle = evo_battle()
        hunter = _spawn(battle, 0, "Hunter", 9000, 10000)
        battle.evolution.adopt(hunter, evo.CARD)
        battle.step()
        before = hunter.evo_hunter.cooldown_ms
        hunter.stun_until_ms = battle.time_ms + 500
        for _ in range(10):
            battle.step()
        self.assertEqual(hunter.evo_hunter.cooldown_ms, before)
        battle.step()
        self.assertEqual(hunter.evo_hunter.cooldown_ms, before - 50)

    def test_register(self):
        registry = FakeRegistry()
        evo.register(registry)
        entry = registry.entries["Hunter"]
        self.assertEqual((entry["evolved_row"], entry["cycles"]), ("Hunter_EV1", 2))
        self.assertIs(entry["on_tick"], evo.on_tick)


def tearDownModule():
    # Rows evolution modules added to the shared tables while these tests ran
    # (until the generator emits them): whole-table pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main()
